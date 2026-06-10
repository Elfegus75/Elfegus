#!/usr/bin/env python3
"""
BESS-CFE Simulator
Sistema de simulación y evaluación económica de almacenamiento con baterías
bajo facturación CFE (GDMTH, DIST, DIT)
"""

import argparse
import sys
import os
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from facthor.data_loader import CargadorPerfil
from facthor.cfe_periods import CFETariffClassifier
from facthor.cfe_billing import CalculadorFacturacion
from facthor.cfe_tariffs import TarifasCFE
from bess.bess_dispatch import SimuladorBESS
from bess.economic_engine import MotorEconomico
from bess.scenario_engine import MotorEscenarios
from bess.bess_reports import GeneradorReporteExcel
from bess.sizing_engine import DimensionadorBESS
from config import DEFAULT_BESS_PARAMS, DEFAULT_ECONOMIC_PARAMS, CFE_CONFIG, PATHS


def _ensure_output_dirs():
    """Create output directories if they do not exist."""
    for key, path in PATHS.items():
        Path(path).mkdir(parents=True, exist_ok=True)


def cmd_simular(args):
    """Run full BESS simulation from CLI."""
    _ensure_output_dirs()

    print(f"\n{'='*60}")
    print("  BESS-CFE Simulator — Simulación completa")
    print(f"{'='*60}")

    # 1. Load profile
    print(f"\n[1/7] Cargando perfil: {args.perfil}")
    cargador = CargadorPerfil()
    df = cargador.cargar_csv(args.perfil)

    # 2. Validate
    col_ts = _detectar_timestamp(df)
    print(f"      Columna timestamp: {col_ts}")
    validacion = cargador.validar_perfil(df, col_ts)
    if not validacion['valido']:
        print(f"\n[ERROR] Perfil inválido:")
        for err in validacion['errores']:
            print(f"  - {err}")
        sys.exit(1)
    if validacion['advertencias']:
        print(f"      Advertencias:")
        for adv in validacion['advertencias']:
            print(f"        ! {adv}")

    # Verify empresa column exists
    if args.empresa not in df.columns:
        empresas = cargador.detectar_empresas(df)
        print(f"\n[ERROR] Columna '{args.empresa}' no encontrada.")
        print(f"        Columnas numéricas disponibles: {empresas}")
        sys.exit(1)

    df = cargador.normalizar(df, col_ts)
    col_ts_norm = 'Timestamp_ajustado'

    print(f"      Registros: {validacion['n_registros']:,}")
    print(f"      Período: {validacion['periodo_inicio']} → {validacion['periodo_fin']}")
    print(f"      Empresa/columna: {args.empresa}")

    # 3. Classify CFE periods
    print(f"\n[2/7] Clasificando períodos CFE ({args.tarifa}, Región {args.region}, {args.division})")
    clf = CFETariffClassifier(args.tarifa, args.region, args.division)
    df = clf.clasificar_dataframe(df, col_ts_norm)
    dist_periodos = df['Periodo_Tarifario'].value_counts().to_dict()
    for periodo, cnt in sorted(dist_periodos.items()):
        print(f"      {periodo}: {cnt:,} intervalos")

    # 4. Calculate original billing
    print(f"\n[3/7] Calculando factura CFE original")
    calc = CalculadorFacturacion(args.tarifa, args.region, args.division)
    df_facturas_orig = calc.calcular_factura_anual(df, args.empresa,
                                                    col_timestamp=col_ts_norm)
    total_original = df_facturas_orig['total'].sum()
    print(f"      Factura total anual (sin BESS): ${total_original:,.2f} MXN")
    print(f"      Meses facturados: {len(df_facturas_orig)}")

    # 5. Run BESS scenarios
    print(f"\n[4/7] Ejecutando escenarios BESS (modo {args.modo})")
    bess_params = dict(DEFAULT_BESS_PARAMS)
    bess_params['eficiencia_rt'] = args.eficiencia
    bess_params['dod'] = args.dod

    motor_esc = MotorEscenarios(
        tarifa=args.tarifa,
        region=args.region,
        division=args.division,
        modo=args.modo,
        params_bess=bess_params,
    )

    # Ensure df has 'Año_Mes' column expected by MotorEscenarios
    if 'Año_Mes' not in df.columns and 'Anio_Mes' in df.columns:
        df['Año_Mes'] = df['Anio_Mes']
    elif 'Año_Mes' not in df.columns:
        df['Año_Mes'] = df[col_ts_norm].dt.strftime('%Y-%m')

    df_escenarios = motor_esc.ejecutar_escenarios(df, col_kwh=args.empresa,
                                                   empresa=args.empresa,
                                                   col_mes='Año_Mes')
    df_resumen = motor_esc.resumen_escenarios(df_escenarios)
    optimo = motor_esc.escenario_optimo(df_escenarios)
    print(f"      Escenarios evaluados: {df_escenarios['escenario_pct'].nunique()}")
    if optimo:
        print(f"      Escenario óptimo: {optimo['escenario_pct']:.0%} reducción")
        print(f"      Ahorro bruto estimado: ${optimo.get('ahorro_bruto', 0):,.2f} MXN/año")

    # 6. Economic evaluation
    print(f"\n[5/7] Evaluación económica")
    motor_econ = MotorEconomico(**DEFAULT_ECONOMIC_PARAMS)

    eco_results = []
    for _, row in df_resumen.iterrows():
        if row.get('kwh_nominal_bess', 0) > 0:
            capex = motor_econ.calcular_capex(
                e_nominal_kwh=float(row['kwh_nominal_bess']),
                p_kw=float(row.get('kw_bess_descarga', row.get('kw_punta_original_max', 100))),
            )
            ahorro_anual = float(row.get('ahorro_bruto', 0))
            payback = motor_econ.calcular_payback(capex, ahorro_anual)
            vpn = motor_econ.calcular_vpn(capex, ahorro_anual)
            tir = motor_econ.calcular_tir(capex, ahorro_anual)
            eco_results.append({
                'escenario_pct': row['escenario_pct'],
                'capex_total_mxn': capex['capex_total_mxn'],
                'ahorro_anual_mxn': ahorro_anual,
                'payback_anios': payback,
                'vpn_mxn': vpn,
                'tir_pct': tir * 100 if tir is not None else None,
            })

    if eco_results:
        # Print top 3 by VPN
        import pandas as pd
        df_eco = pd.DataFrame(eco_results).sort_values('vpn_mxn', ascending=False).head(3)
        print(f"\n      Top 3 escenarios por VPN:")
        print(f"      {'Escenario':>10}  {'CAPEX (MXN)':>14}  {'Ahorro/año':>12}  "
              f"{'Payback':>9}  {'VPN':>14}  {'TIR':>8}")
        for _, r in df_eco.iterrows():
            tir_str = f"{r['tir_pct']:.1f}%" if r['tir_pct'] is not None else "N/A"
            print(f"      {r['escenario_pct']:>9.0%}  "
                  f"${r['capex_total_mxn']:>13,.0f}  "
                  f"${r['ahorro_anual_mxn']:>11,.0f}  "
                  f"{r['payback_anios']:>8.1f}a  "
                  f"${r['vpn_mxn']:>13,.0f}  "
                  f"{tir_str:>8}")

    # 7. Generate Excel report
    print(f"\n[6/7] Generando reporte Excel")
    if args.salida:
        ruta_salida = str(Path(args.salida).parent)
        ruta_excel = args.salida
    else:
        empresa_safe = args.empresa.replace(' ', '_')
        ruta_salida = PATHS['reportes']
        ruta_excel = None  # GeneradorReporteExcel builds the name

    Path(ruta_salida).mkdir(parents=True, exist_ok=True)

    # Get best simulated profile for operation sheet
    optimo_pct = optimo.get('escenario_pct', 0.3) if optimo else 0.3
    sim = SimuladorBESS(**bess_params)
    df_perfil_bess = sim.simular_peak_shaving_demanda(
        df, args.empresa, 'Periodo_Tarifario', float(optimo_pct)
    )
    sizing_dim = DimensionadorBESS().dimensionar(df_perfil_bess)

    # Economic evaluation for best scenario
    best_row = df_resumen[df_resumen['escenario_pct'] == optimo_pct].iloc[0] if not df_resumen.empty else None
    if best_row is not None and float(best_row.get('kwh_nominal_bess', 0)) > 0:
        motor_econ2 = MotorEconomico(**DEFAULT_ECONOMIC_PARAMS)
        eval_econ = motor_econ2.evaluar_escenario(
            e_nominal_kwh=float(best_row['kwh_nominal_bess']),
            p_kw=float(best_row.get('kw_bess_descarga', 100)),
            ahorro_mensual_mxn=float(best_row.get('ahorro_bruto', 0)),
            e_mensual_kwh=float(best_row.get('kwh_descargados', 0)),
        )
    else:
        eval_econ = {}

    gen = GeneradorReporteExcel(ruta_salida=ruta_salida)
    factura_orig_dict = df_facturas_orig.iloc[0].to_dict() if not df_facturas_orig.empty else {}
    ruta_excel = gen.generar_reporte(
        empresa=args.empresa,
        tarifa=args.tarifa,
        region=args.region,
        df_perfil_original=df,
        col_kwh=args.empresa,
        factura_original=factura_orig_dict,
        df_escenarios=df_escenarios,
        df_perfil_bess=df_perfil_bess,
        sizing=sizing_dim,
        evaluacion_economica=eval_econ,
        params_bess=bess_params,
    )
    print(f"      Reporte guardado en: {ruta_excel}")

    # 8. Print summary
    print(f"\n[7/7] Resumen ejecutivo")
    print(f"{'─'*60}")
    print(f"  Empresa         : {args.empresa}")
    print(f"  Tarifa          : {args.tarifa}  Región: {args.region}  División: {args.division}")
    print(f"  Factura original: ${total_original:,.2f} MXN/año")
    if optimo:
        ahorro = optimo.get('ahorro_bruto', 0)
        pct = ahorro / total_original * 100 if total_original > 0 else 0
        print(f"  Mejor ahorro    : ${ahorro:,.2f} MXN/año ({pct:.1f}%)")
        print(f"  Escenario óptimo: {optimo['escenario_pct']:.0%} reducción de demanda")
        print(f"  Capacidad BESS  : {optimo.get('kwh_nominal_bess', 0):.1f} kWh")
    print(f"{'─'*60}\n")


def cmd_facturar(args):
    """Calculate CFE billing only (no BESS)."""
    print(f"\n{'='*60}")
    print("  BESS-CFE Simulator — Facturación CFE")
    print(f"{'='*60}\n")

    cargador = CargadorPerfil()
    df = cargador.cargar_csv(args.perfil)
    col_ts = _detectar_timestamp(df)

    validacion = cargador.validar_perfil(df, col_ts)
    if not validacion['valido']:
        print("[ERROR] Perfil inválido:")
        for err in validacion['errores']:
            print(f"  - {err}")
        sys.exit(1)

    df = cargador.normalizar(df, col_ts)
    col_ts_norm = 'Timestamp_ajustado'

    if args.empresa not in df.columns:
        empresas = cargador.detectar_empresas(df)
        print(f"[ERROR] Columna '{args.empresa}' no encontrada.")
        print(f"        Columnas numéricas: {empresas}")
        sys.exit(1)

    clf = CFETariffClassifier(args.tarifa, args.region, args.division)
    df = clf.clasificar_dataframe(df, col_ts_norm)

    calc = CalculadorFacturacion(args.tarifa, args.region, args.division)
    df_facturas = calc.calcular_factura_anual(df, args.empresa,
                                               col_timestamp=col_ts_norm)

    print(f"  Empresa : {args.empresa}")
    print(f"  Tarifa  : {args.tarifa}  Región: {args.region}  División: {args.division}")
    print()
    print(f"  {'Mes':>6}  {'kWh Total':>12}  {'kW Punta':>10}  "
          f"{'Energía':>12}  {'Demanda':>12}  {'Total':>14}")
    print(f"  {'─'*6}  {'─'*12}  {'─'*10}  {'─'*12}  {'─'*12}  {'─'*14}")

    total_acum = 0.0
    for _, row in df_facturas.iterrows():
        mes_str = f"{int(row['anio'])}-{int(row['mes']):02d}"
        total_acum += row['total']
        print(f"  {mes_str:>6}  {row['kwh_total']:>12,.1f}  {row['kw_punta']:>10.1f}  "
              f"${row['subtotal_energia']:>11,.2f}  ${row['subtotal_demanda']:>11,.2f}  "
              f"${row['total']:>13,.2f}")

    print(f"  {'─'*6}  {'─'*12}  {'─'*10}  {'─'*12}  {'─'*12}  {'─'*14}")
    print(f"  {'TOTAL':>6}  {df_facturas['kwh_total'].sum():>12,.1f}  "
          f"{'':>10}  {'':>12}  {'':>12}  ${total_acum:>13,.2f}")
    print(f"\n  Precio medio: ${df_facturas['precio_medio_kwh'].mean():.4f} MXN/kWh\n")


def cmd_generar_ejemplo(args):
    """Generate example profile CSV for testing."""
    _ensure_output_dirs()

    print(f"\n  Generando perfil de ejemplo...")
    print(f"  Empresa  : {args.empresa}")
    print(f"  Días     : {args.dias}")

    cargador = CargadorPerfil()
    df = cargador.generar_perfil_ejemplo(n_dias=args.dias, empresa=args.empresa)

    salida = args.salida
    Path(salida).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(salida, index=False)

    n_kwh = df[args.empresa].sum()
    kw_max = df[args.empresa].max() * 12  # kW from kWh per 5min
    print(f"  Registros: {len(df):,}")
    print(f"  kWh total: {n_kwh:,.1f}")
    print(f"  kW máx aprox: {kw_max:.1f}")
    print(f"  Guardado en: {salida}\n")


def cmd_info_tarifas(args):
    """Print available tariffs and rates."""
    print(f"\n{'='*60}")
    print("  BESS-CFE Simulator — Tarifas disponibles")
    print(f"{'='*60}\n")

    print(f"  Tarifas    : {', '.join(CFE_CONFIG['tarifas_disponibles'])}")
    print(f"  Regiones   : {CFE_CONFIG['regiones_disponibles']}")
    print(f"  Divisiones : {', '.join(CFE_CONFIG['divisiones'])}")
    print(f"  IVA        : {CFE_CONFIG['iva']*100:.0f}%")
    print(f"  Intervalo  : {CFE_CONFIG['intervalo_minutos']} min\n")

    print("  Períodos tarifarios:")
    print("    BASE        – Horas de menor demanda (madrugada/noche)")
    print("    INTERMEDIO  – Horas intermedias (mañana/tarde)")
    print("    PUNTA       – Horas de máxima demanda (generalmente 18-21 h)")
    print("    SEMIPUNTA   – Período intermedio (solo DIST/DIT)\n")

    print("  Tasas de ejemplo (GDMTH, Región 1, Verano):")
    try:
        rates = TarifasCFE.get_tariff('GDMTH', 1, 'verano')
        campos_energia = ['cargo_energia_base', 'cargo_energia_intermedio', 'cargo_energia_punta']
        campos_demanda = ['cargo_demanda_maxima', 'cargo_demanda_punta', 'cargo_demanda_distribucion']
        for campo in campos_energia:
            if campo in rates:
                label = campo.replace('cargo_energia_', '').upper()
                print(f"    Energía {label:12}: ${rates[campo]:.4f}/kWh")
        for campo in campos_demanda:
            if campo in rates:
                label = campo.replace('cargo_demanda_', '').upper()
                print(f"    Demanda {label:12}: ${rates[campo]:.4f}/kW")
        if 'cargo_fijo' in rates:
            print(f"    Cargo fijo        : ${rates['cargo_fijo']:.2f}/mes")
    except Exception as exc:
        print(f"    (No se pudieron cargar tasas: {exc})")

    print()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _detectar_timestamp(df) -> str:
    """Return the first timestamp-like column name found in df."""
    hints = ('timestamp', 'fecha', 'date', 'datetime', 'time', 'hora')
    for col in df.columns:
        for hint in hints:
            if hint in col.lower():
                return col
    # fallback: first column
    return df.columns[0]


def _generar_excel_reporte(ruta, df_facturas_orig, df_escenarios,
                            df_resumen, eco_results, args):
    """Write a multi-sheet Excel workbook with all results."""
    import pandas as pd
    try:
        import openpyxl
    except ImportError:
        print("      [AVISO] openpyxl no instalado. No se generó el Excel.")
        return

    with pd.ExcelWriter(ruta, engine='openpyxl') as writer:
        # Sheet 1: Original billing
        if not df_facturas_orig.empty:
            df_facturas_orig.to_excel(writer, sheet_name='Factura_Original', index=False)

        # Sheet 2: Scenario results (monthly)
        if not df_escenarios.empty:
            df_escenarios.to_excel(writer, sheet_name='Escenarios_Mensual', index=False)

        # Sheet 3: Annual scenario summary
        if not df_resumen.empty:
            df_resumen.to_excel(writer, sheet_name='Escenarios_Anual', index=False)

        # Sheet 4: Economic evaluation
        if eco_results:
            df_eco = pd.DataFrame(eco_results)
            df_eco.to_excel(writer, sheet_name='Evaluacion_Economica', index=False)

        # Sheet 5: Parameters used
        params_data = {
            'Parámetro': ['Empresa', 'Tarifa', 'Región', 'División', 'Modo',
                          'Eficiencia RT', 'DoD'],
            'Valor': [args.empresa, args.tarifa, str(args.region), args.division,
                      args.modo, str(args.eficiencia), str(args.dod)],
        }
        pd.DataFrame(params_data).to_excel(writer, sheet_name='Parametros', index=False)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description='BESS-CFE Simulator - Simulación de almacenamiento con baterías',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  # Generar perfil de ejemplo
  python main.py ejemplo --dias 30 --empresa MiEmpresa

  # Simular con perfil CSV
  python main.py simular --perfil datos.csv --empresa Col1 --tarifa GDMTH --region 1

  # Solo facturación CFE
  python main.py facturar --perfil datos.csv --empresa Col1 --tarifa GDMTH --region 1
        """
    )

    subparsers = parser.add_subparsers(dest='comando')

    # simular command
    p_sim = subparsers.add_parser('simular', help='Simular BESS y generar reporte')
    p_sim.add_argument('--perfil', required=True, help='Ruta al CSV con perfil 5-minutal')
    p_sim.add_argument('--empresa', required=True, help='Columna de empresa (kWh)')
    p_sim.add_argument('--tarifa', default='GDMTH', choices=['GDMTH', 'DIST', 'DIT'])
    p_sim.add_argument('--region', type=int, default=1, choices=[1, 2, 3])
    p_sim.add_argument('--division', default='NORTE')
    p_sim.add_argument('--modo', default='DEMANDA', choices=['DEMANDA', 'ENERGIA'])
    p_sim.add_argument('--eficiencia', type=float, default=0.88)
    p_sim.add_argument('--dod', type=float, default=0.90)
    p_sim.add_argument('--salida', default=None, help='Ruta de salida del Excel')

    # facturar command
    p_fac = subparsers.add_parser('facturar', help='Calcular factura CFE')
    p_fac.add_argument('--perfil', required=True)
    p_fac.add_argument('--empresa', required=True)
    p_fac.add_argument('--tarifa', default='GDMTH', choices=['GDMTH', 'DIST', 'DIT'])
    p_fac.add_argument('--region', type=int, default=1)
    p_fac.add_argument('--division', default='NORTE')

    # ejemplo command
    p_ej = subparsers.add_parser('ejemplo', help='Generar perfil de ejemplo')
    p_ej.add_argument('--dias', type=int, default=30)
    p_ej.add_argument('--empresa', default='Empresa_1')
    p_ej.add_argument('--salida', default='data/perfiles/perfil_ejemplo.csv')

    # info command
    subparsers.add_parser('info', help='Ver tarifas disponibles')

    args = parser.parse_args()

    if args.comando == 'simular':
        cmd_simular(args)
    elif args.comando == 'facturar':
        cmd_facturar(args)
    elif args.comando == 'ejemplo':
        cmd_generar_ejemplo(args)
    elif args.comando == 'info':
        cmd_info_tarifas(args)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
