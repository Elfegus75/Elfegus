# BESS-CFE Simulator

Sistema de simulación, dimensionamiento y evaluación económica de almacenamiento con baterías (BESS) bajo facturación CFE para tarifas GDMTH, DIST y DIT.

## Características

- Análisis de perfiles de consumo eléctrico en kWh cada 5 minutos
- Clasificación automática de períodos CFE (BASE, INTERMEDIO, PUNTA, SEMIPUNTA)
- Facturación CFE para tarifas GDMTH, DIST y DIT (regiones 1, 2 y 3)
- Simulación BESS por rasurado de demanda punta (Modo A) o reducción de energía punta (Modo B)
- Escenarios de reducción del 10% al 100%
- Dimensionamiento técnico: kW, kWh, duración, ciclos, vida útil
- Evaluación económica: CAPEX, OPEX, Payback, VPN, TIR, LCOE
- Reporte Excel profesional con 10 hojas y gráficas
- Interfaz gráfica Tkinter
- CLI completo

## Instalación

```bash
pip install -r requirements.txt
```

## Uso rápido

```bash
# Generar perfil de ejemplo
python main.py ejemplo --dias 30 --empresa MiEmpresa

# Simular BESS completo
python main.py simular --perfil datos.csv --empresa MiEmpresa --tarifa GDMTH --region 1

# Solo facturación CFE
python main.py facturar --perfil datos.csv --empresa MiEmpresa --tarifa GDMTH --region 1

# Ver tarifas disponibles
python main.py info

# Interfaz gráfica
python ui.py
```

## Estructura

```
BESS_CFE_SIMULATOR/
├── main.py                    # CLI principal
├── ui.py                      # Interfaz gráfica Tkinter
├── config.py                  # Configuración global
├── requirements.txt
│
├── facthor/                   # Motor CFE
│   ├── cfe_tariffs.py         # Tarifas CFE (GDMTH, DIST, DIT)
│   ├── cfe_periods.py         # Clasificación BASE/INTERMEDIO/PUNTA
│   ├── cfe_demand.py          # Demanda rolada 15 min
│   ├── cfe_billing.py         # Facturación CFE
│   └── data_loader.py         # Carga y validación de perfiles
│
├── bess/                      # Motor BESS
│   ├── bess_dispatch.py       # Simulador BESS (corazón)
│   ├── scenario_engine.py     # Motor de escenarios 10%-100%
│   ├── sizing_engine.py       # Dimensionamiento técnico
│   ├── economic_engine.py     # Evaluación económica
│   └── bess_reports.py        # Reporte Excel profesional
│
├── data/perfiles/             # Perfiles CSV de entrada
├── output/reportes_excel/     # Reportes generados
└── tests/                     # Pruebas unitarias
```

## Fórmulas clave

```
kW_rolada_i = 4 × (kWh_i + kWh_{i-1} + kWh_{i-2})   # Demanda rolada 15 min
kWh_neto    = kWh_original + kWh_carga - kWh_descarga  # Balance energético
E_carga     = E_descarga / η_rt                         # Recarga con eficiencia
E_nominal   = E_util / (DoD × Factor_EOL)               # Capacidad nominal BESS
```

## Parámetros BESS por defecto

| Parámetro | Valor |
|-----------|-------|
| Eficiencia RT | 88% |
| DoD | 90% |
| Factor EOL | 80% |
| SOC mín/máx | 10% / 90% |
| Carga en PUNTA | Bloqueada |

## Pruebas

```bash
pytest tests/ -v
```
