"""
bess_reports.py
===============
Professional Excel report generator for BESS-CFE simulation results.

Uses openpyxl exclusively.  No matplotlib dependency.

Typical usage
-------------
::

    from bess.bess_reports import GeneradorReporteExcel

    gen = GeneradorReporteExcel(ruta_salida='output/reportes_excel/')
    ruta = gen.generar_reporte(
        empresa='Empresa SA de CV',
        tarifa='GDMTH',
        region=1,
        df_perfil_original=df_clasificado,
        col_kwh='kWh',
        factura_original=factura,
        df_escenarios=df_escenarios,
        df_perfil_bess=df_bess,
        sizing=sizing,
        evaluacion_economica=evaluacion,
        params_bess=params,
    )
    print(f'Reporte guardado en: {ruta}')
"""

from __future__ import annotations

import os
import math
from datetime import datetime
from typing import Optional

import pandas as pd

from openpyxl import Workbook
from openpyxl.styles import (
    PatternFill, Font, Alignment, Border, Side, numbers as xl_numbers
)
from openpyxl.utils import get_column_letter
from openpyxl.utils.dataframe import dataframe_to_rows
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.series import SeriesLabel
from openpyxl.formatting.rule import ColorScaleRule, CellIsRule, FormulaRule
from openpyxl.styles.fills import PatternFill


# ---------------------------------------------------------------------------
# Colour / style constants
# ---------------------------------------------------------------------------
_DARK_BLUE   = "1F4E79"
_MED_BLUE    = "2E75B6"
_LIGHT_BLUE  = "D6E4F0"
_ALT_ROW     = "EAF2FB"
_WHITE       = "FFFFFF"
_GREEN_FILL  = "C6EFCE"
_RED_FILL    = "FFC7CE"
_GREEN_FONT  = "276221"
_RED_FONT    = "9C0006"
_GOLD        = "FFC000"
_LIGHT_GREY  = "F2F2F2"

_BORDER_THIN = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)
_BORDER_MEDIUM = Border(
    left=Side(style="medium"),
    right=Side(style="medium"),
    top=Side(style="medium"),
    bottom=Side(style="medium"),
)

_FMT_PESO  = '#,##0.00'
_FMT_PCT   = '0.00%'
_FMT_DEC2  = '#,##0.00'
_FMT_INT   = '#,##0'
_FMT_KWH   = '#,##0.000'
_FMT_DATE  = 'DD/MM/YYYY HH:MM'


def _fill(hex_color: str) -> PatternFill:
    return PatternFill(fill_type="solid", fgColor=hex_color)


def _font(bold: bool = False, color: str = "000000", size: int = 11) -> Font:
    return Font(bold=bold, color=color, size=size)


def _center() -> Alignment:
    return Alignment(horizontal="center", vertical="center", wrap_text=True)


def _left() -> Alignment:
    return Alignment(horizontal="left", vertical="center", wrap_text=True)


def _right() -> Alignment:
    return Alignment(horizontal="right", vertical="center")


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _autofit_columns(ws, min_width: int = 8, max_width: int = 50) -> None:
    """Estimate and set column widths based on content."""
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            if cell.value is not None:
                try:
                    cell_len = len(str(cell.value))
                except Exception:
                    cell_len = 10
                if cell_len > max_len:
                    max_len = cell_len
        adjusted = max(min_width, min(max_len + 2, max_width))
        ws.column_dimensions[col_letter].width = adjusted


def _style_header_row(ws, row: int, col_start: int, col_end: int,
                      bg: str = _DARK_BLUE, fg: str = _WHITE,
                      height: float = 18.0) -> None:
    """Apply header styling to a row range."""
    for col in range(col_start, col_end + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = _fill(bg)
        cell.font = _font(bold=True, color=fg, size=11)
        cell.alignment = _center()
        cell.border = _BORDER_THIN
    ws.row_dimensions[row].height = height


def _style_subheader_row(ws, row: int, col_start: int, col_end: int) -> None:
    """Apply sub-header styling."""
    for col in range(col_start, col_end + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = _fill(_MED_BLUE)
        cell.font = _font(bold=True, color=_WHITE, size=10)
        cell.alignment = _center()
        cell.border = _BORDER_THIN


def _zebra_row(ws, row: int, col_start: int, col_end: int, is_odd: bool) -> None:
    """Apply alternating row fill."""
    bg = _ALT_ROW if is_odd else _WHITE
    for col in range(col_start, col_end + 1):
        cell = ws.cell(row=row, column=col)
        if cell.fill.fgColor.rgb in (_GREEN_FILL, _RED_FILL, _GOLD):
            continue
        cell.fill = _fill(bg)


def _write_kv_block(ws, start_row: int, start_col: int,
                    items: list[tuple[str, object]],
                    label_width: int = 35) -> int:
    """
    Write a key-value block.  Returns the row after the last written row.
    """
    row = start_row
    for label, value in items:
        lbl_cell = ws.cell(row=row, column=start_col, value=label)
        lbl_cell.font = _font(bold=True)
        lbl_cell.alignment = _left()
        lbl_cell.fill = _fill(_LIGHT_GREY)
        lbl_cell.border = _BORDER_THIN

        val_cell = ws.cell(row=row, column=start_col + 1, value=value)
        val_cell.alignment = _right()
        val_cell.border = _BORDER_THIN
        row += 1
    return row


def _safe(val, default=0.0):
    """Return val if not None/NaN, else default."""
    if val is None:
        return default
    try:
        if math.isnan(float(val)):
            return default
    except (TypeError, ValueError):
        pass
    return val


# ---------------------------------------------------------------------------
# Main class
# ---------------------------------------------------------------------------

class GeneradorReporteExcel:
    """Generates professional Excel reports for BESS-CFE simulation results."""

    def __init__(self, ruta_salida: str = 'output/reportes_excel/') -> None:
        self.ruta_salida = ruta_salida
        os.makedirs(ruta_salida, exist_ok=True)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generar_reporte(
        self,
        empresa: str,
        tarifa: str,
        region: int,
        df_perfil_original: pd.DataFrame,
        col_kwh: str,
        factura_original: dict,
        df_escenarios: pd.DataFrame,
        df_perfil_bess: pd.DataFrame,
        sizing: dict,
        evaluacion_economica: dict,
        params_bess: Optional[dict] = None,
    ) -> str:
        """
        Generate a complete multi-sheet Excel report.

        Parameters
        ----------
        empresa              : Company / site name.
        tarifa               : CFE tariff key ('GDMTH', 'DIST', 'DIT').
        region               : CFE region (1, 2, or 3).
        df_perfil_original   : 5-min classified profile (Periodo_Tarifario, kWh …).
        col_kwh              : Column name for kWh values in the profile.
        factura_original     : dict returned by CalculadorFacturacion.calcular_factura().
        df_escenarios        : DataFrame from MotorEscenarios.ejecutar_escenarios().
        df_perfil_bess       : Simulated profile for the best/selected scenario.
        sizing               : dict from DimensionadorBESS.dimensionar() or
                               SimuladorBESS.calcular_dimensionamiento().
        evaluacion_economica : dict from MotorEconomico.evaluar_escenario().
        params_bess          : Optional dict with BESS constructor parameters.

        Returns
        -------
        str
            Absolute path to the generated .xlsx file.
        """
        wb = Workbook()
        # Remove default sheet
        wb.remove(wb.active)

        # ---- Derive best scenario label ----
        mejor_escenario_pct = self._mejor_escenario_pct(df_escenarios)

        # ---- Build sheets ----
        self._sheet_resumen(wb, empresa, tarifa, region, factura_original,
                            df_escenarios, sizing, evaluacion_economica,
                            mejor_escenario_pct)
        self._sheet_parametros(wb, tarifa, region, params_bess,
                               evaluacion_economica)
        self._sheet_perfil_original(wb, df_perfil_original, col_kwh)
        self._sheet_factura_original(wb, factura_original)
        self._sheet_escenarios(wb, df_escenarios)
        self._sheet_dimensionamiento(wb, df_escenarios, sizing,
                                     mejor_escenario_pct)
        self._sheet_operacion_5min(wb, df_perfil_bess, col_kwh)
        self._sheet_evaluacion_economica(wb, evaluacion_economica)
        self._sheet_validaciones(wb, df_perfil_bess, df_escenarios)
        self._sheet_graficas(wb, df_escenarios)

        # ---- Save ----
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        empresa_slug = "".join(c if c.isalnum() else "_" for c in empresa)[:30]
        filename = f"BESS_CFE_{empresa_slug}_{tarifa}_R{region}_{ts}.xlsx"
        filepath = os.path.join(self.ruta_salida, filename)
        wb.save(filepath)
        return os.path.abspath(filepath)

    # ------------------------------------------------------------------
    # Sheet builders
    # ------------------------------------------------------------------

    # ---- 00_RESUMEN ----
    def _sheet_resumen(self, wb: Workbook, empresa: str, tarifa: str,
                       region: int, factura_original: dict,
                       df_escenarios: pd.DataFrame, sizing: dict,
                       evaluacion_economica: dict,
                       mejor_escenario_pct: float) -> None:
        ws = wb.create_sheet("00_RESUMEN")
        ws.sheet_view.showGridLines = False
        ws.column_dimensions['A'].width = 4  # left margin

        row = 1
        # ---- Title block ----
        ws.merge_cells(f'B{row}:J{row}')
        title = ws.cell(row=row, column=2,
                        value="REPORTE DE SIMULACIÓN BESS-CFE")
        title.font = Font(bold=True, color=_WHITE, size=16)
        title.fill = _fill(_DARK_BLUE)
        title.alignment = _center()
        ws.row_dimensions[row].height = 30
        row += 1

        ws.merge_cells(f'B{row}:J{row}')
        sub = ws.cell(row=row, column=2, value=empresa)
        sub.font = Font(bold=True, color=_WHITE, size=13)
        sub.fill = _fill(_MED_BLUE)
        sub.alignment = _center()
        ws.row_dimensions[row].height = 22
        row += 1

        # Metadata row
        meta_items = [
            ("Tarifa CFE", tarifa),
            ("Región", region),
            ("Fecha generación", datetime.now().strftime("%d/%m/%Y %H:%M")),
        ]
        for i, (k, v) in enumerate(meta_items):
            col_lbl = 2 + i * 3
            lbl = ws.cell(row=row, column=col_lbl, value=k)
            lbl.font = _font(bold=True, color=_WHITE)
            lbl.fill = _fill(_MED_BLUE)
            lbl.alignment = _center()
            ws.merge_cells(
                start_row=row, end_row=row,
                start_column=col_lbl, end_column=col_lbl + 1
            )
            val = ws.cell(row=row, column=col_lbl + 2, value=v)
            val.alignment = _center()
            val.fill = _fill(_LIGHT_BLUE)
            val.font = _font(bold=True)
        ws.row_dimensions[row].height = 18
        row += 2

        # ---- Best scenario summary box ----
        ws.merge_cells(f'B{row}:J{row}')
        sec = ws.cell(row=row, column=2,
                      value=f"RESUMEN – ESCENARIO RECOMENDADO ({mejor_escenario_pct:.0%} REDUCCIÓN)")
        sec.font = Font(bold=True, color=_WHITE, size=12)
        sec.fill = _fill(_MED_BLUE)
        sec.alignment = _center()
        ws.row_dimensions[row].height = 20
        row += 1

        # Pull aggregate values from df_escenarios for best scenario
        ahorro_anual = 0.0
        factura_bess = 0.0
        if not df_escenarios.empty:
            mask = abs(df_escenarios['escenario_pct'] - mejor_escenario_pct) < 0.001
            df_best = df_escenarios[mask]
            if not df_best.empty:
                ahorro_anual = float(df_best['ahorro_bruto'].sum())
                factura_bess = float(df_best['factura_con_bess'].sum())

        factura_orig_total = _safe(factura_original.get('total', 0.0)) * 12
        ahorro_pct_anual = (ahorro_anual / factura_orig_total * 100) if factura_orig_total else 0.0

        payback = _safe(evaluacion_economica.get('payback_anios', float('inf')))
        vpn = _safe(evaluacion_economica.get('vpn_mxn', 0.0))
        tir = _safe(evaluacion_economica.get('tir_pct', 0.0))
        capex = evaluacion_economica.get('capex', {})
        capex_total_mxn = _safe(capex.get('capex_total_mxn', 0.0)) if capex else 0.0

        kpi_items = [
            ("Potencia BESS (kW)",        f"{_safe(sizing.get('p_descarga_kw', 0.0)):,.1f} kW"),
            ("Capacidad BESS (kWh)",       f"{_safe(sizing.get('e_nominal_kwh', 0.0)):,.1f} kWh"),
            ("Duración (h)",               f"{_safe(sizing.get('duracion_h', 0.0)):,.2f} h"),
            ("Clasificación",              sizing.get('clasificacion', 'N/D')),
            ("Factura Original (anual)",   f"${factura_orig_total:,.0f} MXN"),
            ("Factura c/BESS (anual)",     f"${factura_bess:,.0f} MXN"),
            ("Ahorro Anual Estimado",      f"${ahorro_anual:,.0f} MXN"),
            ("Ahorro (%)",                 f"{ahorro_pct_anual:.1f}%"),
            ("CAPEX Total",                f"${capex_total_mxn:,.0f} MXN"),
            ("Payback Simple",             f"{payback:.1f} años" if payback != float('inf') else "No recupera"),
            ("VPN",                        f"${vpn:,.0f} MXN"),
            ("TIR",                        f"{tir:.1f}%" if tir and not math.isnan(float(tir)) else "N/D"),
        ]

        # Two-column KPI layout
        pairs = [(kpi_items[i], kpi_items[i + 1] if i + 1 < len(kpi_items) else None)
                 for i in range(0, len(kpi_items), 2)]
        for pair in pairs:
            (lbl1, val1), pair_b = pair[0], pair[1]
            l1 = ws.cell(row=row, column=2, value=lbl1)
            l1.font = _font(bold=True)
            l1.fill = _fill(_LIGHT_GREY)
            l1.border = _BORDER_THIN
            l1.alignment = _left()
            ws.merge_cells(start_row=row, end_row=row, start_column=2, end_column=3)

            v1 = ws.cell(row=row, column=4, value=val1)
            v1.alignment = _right()
            v1.border = _BORDER_THIN
            v1.fill = _fill(_LIGHT_BLUE)
            v1.font = _font(bold=True)
            ws.merge_cells(start_row=row, end_row=row, start_column=4, end_column=5)

            if pair_b:
                lbl2, val2 = pair_b
                l2 = ws.cell(row=row, column=7, value=lbl2)
                l2.font = _font(bold=True)
                l2.fill = _fill(_LIGHT_GREY)
                l2.border = _BORDER_THIN
                l2.alignment = _left()
                ws.merge_cells(start_row=row, end_row=row, start_column=7, end_column=8)

                v2 = ws.cell(row=row, column=9, value=val2)
                v2.alignment = _right()
                v2.border = _BORDER_THIN
                v2.fill = _fill(_LIGHT_BLUE)
                v2.font = _font(bold=True)
                ws.merge_cells(start_row=row, end_row=row, start_column=9, end_column=10)

            ws.row_dimensions[row].height = 18
            row += 1

        row += 1

        # ---- Recommendation text ----
        ws.merge_cells(f'B{row}:J{row}')
        rec_title = ws.cell(row=row, column=2, value="RECOMENDACIÓN")
        rec_title.font = Font(bold=True, color=_WHITE, size=11)
        rec_title.fill = _fill(_DARK_BLUE)
        rec_title.alignment = _center()
        ws.row_dimensions[row].height = 18
        row += 1

        viable = evaluacion_economica.get('viable', False)
        if viable:
            rec_text = (
                f"Se recomienda instalar un sistema BESS de "
                f"{_safe(sizing.get('p_descarga_kw', 0)):,.1f} kW / "
                f"{_safe(sizing.get('e_nominal_kwh', 0)):,.1f} kWh "
                f"({sizing.get('clasificacion', '')}) para la tarifa {tarifa} Región {region}. "
                f"El proyecto genera ahorros anuales estimados de ${ahorro_anual:,.0f} MXN "
                f"con un periodo de recuperación de {payback:.1f} años, "
                f"VPN de ${vpn:,.0f} MXN y TIR del {tir:.1f}%. "
                f"El proyecto ES VIABLE bajo los supuestos económicos utilizados."
            )
            rec_bg = _GREEN_FILL
        else:
            rec_text = (
                f"Bajo los supuestos económicos actuales (CAPEX ${capex_total_mxn:,.0f} MXN), "
                f"el proyecto de BESS {_safe(sizing.get('p_descarga_kw', 0)):,.1f} kW / "
                f"{_safe(sizing.get('e_nominal_kwh', 0)):,.1f} kWh "
                f"NO alcanza viabilidad económica en el horizonte de análisis. "
                f"Considere revisar los supuestos de CAPEX, tarifa o escenario de operación."
            )
            rec_bg = _RED_FILL

        ws.merge_cells(f'B{row}:J{row + 2}')
        rec_cell = ws.cell(row=row, column=2, value=rec_text)
        rec_cell.alignment = Alignment(horizontal="left", vertical="center",
                                       wrap_text=True)
        rec_cell.fill = _fill(rec_bg)
        rec_cell.border = _BORDER_THIN
        rec_cell.font = Font(size=10)
        ws.row_dimensions[row].height = 50
        row += 4

        # ---- Scenarios mini-summary table ----
        if not df_escenarios.empty:
            ws.merge_cells(f'B{row}:J{row}')
            tbl_title = ws.cell(row=row, column=2,
                                value="TABLA COMPARATIVA DE ESCENARIOS (VISTA RÁPIDA)")
            tbl_title.font = Font(bold=True, color=_WHITE, size=11)
            tbl_title.fill = _fill(_MED_BLUE)
            tbl_title.alignment = _center()
            ws.row_dimensions[row].height = 18
            row += 1

            # Aggregate to scenario level
            grp = df_escenarios.groupby('escenario_pct', as_index=False).agg(
                factura_original=('factura_original', 'sum'),
                factura_con_bess=('factura_con_bess', 'sum'),
                ahorro_bruto=('ahorro_bruto', 'sum'),
                ahorro_porcentual=('ahorro_porcentual', 'mean'),
                kwh_nominal_bess=('kwh_nominal_bess', 'max'),
                kw_bess_descarga=('kw_bess_descarga', 'max'),
                duracion_h=('duracion_h', 'max'),
                factible=('factible', 'all'),
            )

            mini_headers = ["Escenario %", "kW BESS", "kWh BESS", "Duración h",
                            "Factura Original", "Factura BESS", "Ahorro $", "Ahorro %", "Factible"]
            for ci, hdr in enumerate(mini_headers):
                c = ws.cell(row=row, column=2 + ci, value=hdr)
                c.font = _font(bold=True, color=_WHITE)
                c.fill = _fill(_DARK_BLUE)
                c.alignment = _center()
                c.border = _BORDER_THIN
            ws.row_dimensions[row].height = 16
            row += 1

            for ri, r_data in grp.iterrows():
                is_best = abs(float(r_data['escenario_pct']) - mejor_escenario_pct) < 0.001
                row_bg = _GOLD if is_best else (_ALT_ROW if ri % 2 == 0 else _WHITE)
                factible = bool(r_data['factible'])
                fact_bg = _GREEN_FILL if factible else _RED_FILL

                vals = [
                    f"{float(r_data['escenario_pct']):.0%}",
                    round(float(r_data['kw_bess_descarga']), 1),
                    round(float(r_data['kwh_nominal_bess']), 1),
                    round(float(r_data['duracion_h']), 2),
                    round(float(r_data['factura_original']), 2),
                    round(float(r_data['factura_con_bess']), 2),
                    round(float(r_data['ahorro_bruto']), 2),
                    f"{float(r_data['ahorro_porcentual']):.2f}%",
                    "SI" if factible else "NO",
                ]
                for ci, v in enumerate(vals):
                    c = ws.cell(row=row, column=2 + ci, value=v)
                    c.alignment = _center()
                    c.border = _BORDER_THIN
                    if ci == 8:
                        c.fill = _fill(fact_bg)
                    else:
                        c.fill = _fill(row_bg)
                    if ci in (4, 5, 6) and isinstance(v, float):
                        c.number_format = _FMT_PESO
                ws.row_dimensions[row].height = 15
                row += 1

        _autofit_columns(ws)

    # ---- 01_PARAMETROS ----
    def _sheet_parametros(self, wb: Workbook, tarifa: str, region: int,
                           params_bess: Optional[dict],
                           evaluacion_economica: dict) -> None:
        ws = wb.create_sheet("01_PARAMETROS")
        ws.sheet_view.showGridLines = False

        row = 1
        # Title
        ws.merge_cells(f'A{row}:D{row}')
        t = ws.cell(row=row, column=1, value="PARÁMETROS DE SIMULACIÓN")
        t.font = Font(bold=True, color=_WHITE, size=13)
        t.fill = _fill(_DARK_BLUE)
        t.alignment = _center()
        ws.row_dimensions[row].height = 25
        row += 2

        # ---- BESS technical parameters ----
        ws.merge_cells(f'A{row}:D{row}')
        s = ws.cell(row=row, column=1, value="Parámetros Técnicos BESS")
        s.font = Font(bold=True, color=_WHITE, size=11)
        s.fill = _fill(_MED_BLUE)
        s.alignment = _center()
        row += 1

        bess_defaults = {
            'eficiencia_rt': 0.88, 'dod': 0.90, 'factor_eol': 0.80,
            'soc_inicial': 0.50, 'soc_min': 0.10, 'soc_max': 0.90,
        }
        pb = dict(bess_defaults)
        if params_bess:
            pb.update(params_bess)

        bess_items = [
            ("Eficiencia Round-Trip (η_rt)",   f"{_safe(pb.get('eficiencia_rt', 0.88)) * 100:.1f}%"),
            ("Profundidad de Descarga (DoD)",   f"{_safe(pb.get('dod', 0.90)) * 100:.1f}%"),
            ("Factor Fin de Vida (EoL)",        f"{_safe(pb.get('factor_eol', 0.80)) * 100:.1f}%"),
            ("SOC Inicial",                     f"{_safe(pb.get('soc_inicial', 0.50)) * 100:.1f}%"),
            ("SOC Mínimo",                      f"{_safe(pb.get('soc_min', 0.10)) * 100:.1f}%"),
            ("SOC Máximo",                      f"{_safe(pb.get('soc_max', 0.90)) * 100:.1f}%"),
            ("Modo de operación",               str(pb.get('modo', 'DEMANDA'))),
            ("Carga durante PUNTA",             "Sí" if pb.get('permitir_carga_punta', False) else "No"),
        ]
        for lbl, val in bess_items:
            _write_kv_block(ws, row, 1, [(lbl, val)])
            row += 1
        row += 1

        # ---- Tariff parameters ----
        ws.merge_cells(f'A{row}:D{row}')
        s2 = ws.cell(row=row, column=1, value="Parámetros Tarifarios")
        s2.font = Font(bold=True, color=_WHITE, size=11)
        s2.fill = _fill(_MED_BLUE)
        s2.alignment = _center()
        row += 1
        tariff_items = [
            ("Tarifa CFE",           tarifa),
            ("Región",               region),
            ("IVA aplicable",        "16%"),
            ("Periodos tarifarios",  "BASE / INTERMEDIO / PUNTA" + (" / SEMIPUNTA" if tarifa in ("DIST", "DIT") else "")),
        ]
        for lbl, val in tariff_items:
            _write_kv_block(ws, row, 1, [(lbl, val)])
            row += 1
        row += 1

        # ---- Economic parameters ----
        ws.merge_cells(f'A{row}:D{row}')
        s3 = ws.cell(row=row, column=1, value="Parámetros Económicos")
        s3.font = Font(bold=True, color=_WHITE, size=11)
        s3.fill = _fill(_MED_BLUE)
        s3.alignment = _center()
        row += 1

        capex = evaluacion_economica.get('capex', {}) or {}
        eco_items = [
            ("CAPEX Total (USD)",             f"${_safe(capex.get('capex_total_usd', 0.0)):,.2f}"),
            ("CAPEX Total (MXN)",             f"${_safe(capex.get('capex_total_mxn', 0.0)):,.2f}"),
            ("Costo batería (USD/kWh)",       f"${_safe(capex.get('costo_bateria_usd', 0.0)):,.2f}"),
            ("Costo PCS (USD)",               f"${_safe(capex.get('costo_pcs_usd', 0.0)):,.2f}"),
            ("Costos fijos instalación (USD)", f"${_safe(capex.get('costos_fijos_usd', 0.0)):,.2f}"),
            ("OPEX anual (MXN)",              f"${_safe(evaluacion_economica.get('opex_anual_mxn', 0.0)):,.2f}"),
            ("Payback simple (años)",         f"{_safe(evaluacion_economica.get('payback_anios', 0.0)):,.2f}"),
            ("VPN (MXN)",                     f"${_safe(evaluacion_economica.get('vpn_mxn', 0.0)):,.2f}"),
            ("TIR (%)",                       f"{_safe(evaluacion_economica.get('tir_pct', 0.0)):,.2f}%"),
        ]
        for lbl, val in eco_items:
            _write_kv_block(ws, row, 1, [(lbl, val)])
            row += 1

        ws.column_dimensions['A'].width = 38
        ws.column_dimensions['B'].width = 22
        ws.column_dimensions['C'].width = 38
        ws.column_dimensions['D'].width = 22
        ws.freeze_panes = 'A2'

    # ---- 02_PERFIL_ORIGINAL ----
    def _sheet_perfil_original(self, wb: Workbook,
                                df: pd.DataFrame, col_kwh: str) -> None:
        ws = wb.create_sheet("02_PERFIL_ORIGINAL")
        ws.sheet_view.showGridLines = False

        # Identify timestamp column
        ts_col = self._find_ts_col(df)
        periodo_col = 'Periodo_Tarifario' if 'Periodo_Tarifario' in df.columns else None

        # ---- Summary stats per period ----
        row = 1
        ws.merge_cells(f'A{row}:F{row}')
        t = ws.cell(row=row, column=1, value="PERFIL DE CONSUMO ORIGINAL – ESTADÍSTICAS POR PERÍODO")
        t.font = Font(bold=True, color=_WHITE, size=12)
        t.fill = _fill(_DARK_BLUE)
        t.alignment = _center()
        ws.row_dimensions[row].height = 22
        row += 1

        stat_headers = ["Período", "kWh Total", "kWh Promedio/intervalo",
                        "kW Máximo", "kW Promedio", "# Intervalos"]
        _style_header_row(ws, row, 1, len(stat_headers))
        for ci, h in enumerate(stat_headers):
            ws.cell(row=row, column=1 + ci, value=h)
        row += 1

        if periodo_col and col_kwh in df.columns:
            dt_h = 5.0 / 60.0
            for pid, pdata in df.groupby(periodo_col):
                kwh_vals = pdata[col_kwh].dropna()
                kw_vals = kwh_vals / dt_h
                stats = [
                    pid,
                    round(float(kwh_vals.sum()), 3),
                    round(float(kwh_vals.mean()), 4),
                    round(float(kw_vals.max()), 2),
                    round(float(kw_vals.mean()), 2),
                    int(len(kwh_vals)),
                ]
                for ci, v in enumerate(stats):
                    c = ws.cell(row=row, column=1 + ci, value=v)
                    c.alignment = _center()
                    c.border = _BORDER_THIN
                    c.fill = _fill(_ALT_ROW if row % 2 == 0 else _WHITE)
                    if ci in (1, 2):
                        c.number_format = _FMT_KWH
                    elif ci in (3, 4):
                        c.number_format = _FMT_DEC2
                row += 1

            # Totals row
            totals = [
                "TOTAL",
                round(float(df[col_kwh].sum()), 3),
                round(float(df[col_kwh].mean()), 4),
                round(float((df[col_kwh] / dt_h).max()), 2),
                round(float((df[col_kwh] / dt_h).mean()), 2),
                int(len(df)),
            ]
            for ci, v in enumerate(totals):
                c = ws.cell(row=row, column=1 + ci, value=v)
                c.fill = _fill(_LIGHT_BLUE)
                c.font = _font(bold=True)
                c.alignment = _center()
                c.border = _BORDER_THIN
            row += 2

        # ---- Data table ----
        ws.merge_cells(f'A{row}:H{row}')
        t2 = ws.cell(row=row, column=1, value="TABLA DE INTERVALOS (5 MIN)")
        t2.font = Font(bold=True, color=_WHITE, size=11)
        t2.fill = _fill(_MED_BLUE)
        t2.alignment = _center()
        row += 1

        # Build display columns
        display_cols = []
        if ts_col:
            display_cols.append(ts_col)
        if col_kwh in df.columns:
            display_cols.append(col_kwh)
        # kW_intervalo derived
        if 'kW_rolada' in df.columns:
            display_cols.append('kW_rolada')
        if 'kW_rolada_15min' in df.columns:
            display_cols.append('kW_rolada_15min')
        if periodo_col:
            display_cols.append(periodo_col)
        if 'Temporalidad' in df.columns:
            display_cols.append('Temporalidad')

        # Add any remaining columns up to a limit
        for c in df.columns:
            if c not in display_cols:
                display_cols.append(c)
        display_cols = display_cols[:12]  # cap width

        header_row = row
        for ci, col_name in enumerate(display_cols):
            c = ws.cell(row=header_row, column=1 + ci, value=col_name)
            c.font = _font(bold=True, color=_WHITE)
            c.fill = _fill(_DARK_BLUE)
            c.alignment = _center()
            c.border = _BORDER_THIN
        ws.row_dimensions[header_row].height = 16
        ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
        row += 1

        dt_h = 5.0 / 60.0
        for ri, (_, df_row) in enumerate(df.iterrows()):
            for ci, col_name in enumerate(display_cols):
                val = df_row.get(col_name)
                if isinstance(val, float) and math.isnan(val):
                    val = None
                c = ws.cell(row=row, column=1 + ci, value=val)
                c.alignment = _center()
                c.border = _BORDER_THIN
                c.fill = _fill(_ALT_ROW if ri % 2 == 0 else _WHITE)
                if col_name == col_kwh:
                    c.number_format = _FMT_KWH
                elif 'kW' in col_name:
                    c.number_format = _FMT_DEC2
                elif ts_col and col_name == ts_col:
                    c.number_format = _FMT_DATE
            row += 1
            if ri >= 9999:  # safety cap – 5-min × 10k = ~35 days
                ws.cell(row=row, column=1,
                        value="[Filas truncadas a 10 000 por rendimiento]")
                break

        _autofit_columns(ws)

    # ---- 03_FACTURA_ORIGINAL ----
    def _sheet_factura_original(self, wb: Workbook,
                                 factura: dict) -> None:
        ws = wb.create_sheet("03_FACTURA_ORIGINAL")
        ws.sheet_view.showGridLines = False

        row = 1
        ws.merge_cells(f'A{row}:C{row}')
        t = ws.cell(row=row, column=1, value="FACTURA CFE – DESGLOSE ORIGINAL")
        t.font = Font(bold=True, color=_WHITE, size=12)
        t.fill = _fill(_DARK_BLUE)
        t.alignment = _center()
        ws.row_dimensions[row].height = 22
        row += 2

        def section(label):
            nonlocal row
            ws.merge_cells(f'A{row}:C{row}')
            c = ws.cell(row=row, column=1, value=label)
            c.font = Font(bold=True, color=_WHITE, size=10)
            c.fill = _fill(_MED_BLUE)
            c.alignment = _center()
            ws.row_dimensions[row].height = 16
            row += 1

        def item(label, val, fmt=_FMT_PESO, highlight=False):
            nonlocal row
            lbl_c = ws.cell(row=row, column=1, value=label)
            lbl_c.font = _font(bold=highlight)
            lbl_c.fill = _fill(_LIGHT_BLUE if highlight else (_ALT_ROW if row % 2 == 0 else _WHITE))
            lbl_c.border = _BORDER_THIN
            lbl_c.alignment = _left()

            val_c = ws.cell(row=row, column=2, value=val)
            val_c.number_format = fmt
            val_c.border = _BORDER_THIN
            val_c.alignment = _right()
            val_c.fill = _fill(_LIGHT_BLUE if highlight else (_ALT_ROW if row % 2 == 0 else _WHITE))
            if highlight:
                val_c.font = _font(bold=True)
            row += 1

        # Identification
        section("Identificación")
        item("Tarifa",        factura.get('tarifa', ''))
        item("Región",        factura.get('region', ''))
        item("Mes",           factura.get('mes', ''))
        item("Año",           factura.get('anio', ''))
        item("Temporada",     factura.get('temporada', ''))
        row += 1

        # Energy kWh
        section("Consumo de Energía (kWh)")
        item("kWh Base",          factura.get('kwh_base', 0.0),      _FMT_KWH)
        item("kWh Intermedio",    factura.get('kwh_intermedio', 0.0), _FMT_KWH)
        item("kWh Semipunta",     factura.get('kwh_semipunta', 0.0),  _FMT_KWH)
        item("kWh Punta",         factura.get('kwh_punta', 0.0),      _FMT_KWH)
        item("kWh Total",         factura.get('kwh_total', 0.0),      _FMT_KWH, True)
        row += 1

        # Energy charges
        section("Cargos por Energía (MXN)")
        item("Cargo Energía Base",         factura.get('cargo_energia_base', 0.0))
        item("Cargo Energía Intermedio",   factura.get('cargo_energia_intermedio', 0.0))
        item("Cargo Energía Semipunta",    factura.get('cargo_energia_semipunta', 0.0))
        item("Cargo Energía Punta",        factura.get('cargo_energia_punta', 0.0))
        item("Subtotal Energía",           factura.get('cargo_energia_total', 0.0), _FMT_PESO, True)
        row += 1

        # Demand kW
        section("Demandas Facturables (kW)")
        item("kW Máximo",          factura.get('kw_maximo', 0.0),       _FMT_DEC2)
        item("kW Punta",           factura.get('kw_punta', 0.0),         _FMT_DEC2)
        item("kW Distribución",    factura.get('kw_distribucion', 0.0),  _FMT_DEC2)
        item("kW Capacidad",       factura.get('kw_capacidad', 0.0),     _FMT_DEC2)
        item("kW Semipunta",       factura.get('kw_semipunta', 0.0),     _FMT_DEC2)
        row += 1

        # Demand charges
        section("Cargos por Demanda (MXN)")
        item("Cargo Demanda Máxima",        factura.get('cargo_demanda_maxima', 0.0))
        item("Cargo Demanda Punta",         factura.get('cargo_demanda_punta', 0.0))
        item("Cargo Demanda Distribución",  factura.get('cargo_demanda_distribucion', 0.0))
        item("Cargo Demanda Capacidad",     factura.get('cargo_demanda_capacidad', 0.0))
        item("Cargo Demanda Semipunta",     factura.get('cargo_demanda_semipunta', 0.0))
        item("Subtotal Demanda",            factura.get('subtotal_demanda', 0.0), _FMT_PESO, True)
        row += 1

        # Totals
        section("Resumen de Totales (MXN)")
        item("Subtotal Energía",    factura.get('subtotal_energia', 0.0))
        item("Subtotal Demanda",    factura.get('subtotal_demanda', 0.0))
        item("Cargo Fijo",          factura.get('cargo_fijo', 0.0))
        item("Subtotal",            factura.get('subtotal', 0.0))
        item("IVA (16%)",           factura.get('iva', 0.0))
        item("TOTAL A PAGAR",       factura.get('total', 0.0), _FMT_PESO, True)
        item("Precio Medio ($/kWh)",factura.get('precio_medio_kwh', 0.0), '#,##0.0000')

        ws.column_dimensions['A'].width = 36
        ws.column_dimensions['B'].width = 18
        ws.column_dimensions['C'].width = 5

    # ---- 04_ESCENARIOS ----
    def _sheet_escenarios(self, wb: Workbook,
                           df_escenarios: pd.DataFrame) -> None:
        ws = wb.create_sheet("04_ESCENARIOS")
        ws.sheet_view.showGridLines = False

        row = 1
        ws.merge_cells(f'A{row}:S{row}')
        t = ws.cell(row=row, column=1,
                    value="TABLA DE ESCENARIOS BESS (10% – 100% REDUCCIÓN)")
        t.font = Font(bold=True, color=_WHITE, size=12)
        t.fill = _fill(_DARK_BLUE)
        t.alignment = _center()
        ws.row_dimensions[row].height = 22
        row += 1

        if df_escenarios.empty:
            ws.cell(row=row, column=1, value="Sin datos de escenarios.")
            return

        # Column mapping for display
        col_map = [
            ("Escenario %",          "escenario_pct",        "0%",          True),
            ("Empresa",              "empresa",               "@",           False),
            ("Mes",                  "mes",                   _FMT_INT,     False),
            ("Año",                  "anio",                  _FMT_INT,     False),
            ("Tarifa",               "tarifa",                "@",           False),
            ("Región",               "region",                _FMT_INT,     False),
            ("kWh Punta Original",   "kwh_punta_original",    _FMT_KWH,    False),
            ("kWh Punta c/BESS",     "kwh_punta_neto",        _FMT_KWH,    False),
            ("kW Punta Original",    "kw_punta_original",     _FMT_DEC2,   False),
            ("kW Punta c/BESS",      "kw_punta_neto",         _FMT_DEC2,   False),
            ("kW BESS (desc.)",      "kw_bess_descarga",      _FMT_DEC2,   False),
            ("kWh BESS Nominal",     "kwh_nominal_bess",      _FMT_KWH,    False),
            ("Duración h",           "duracion_h",            _FMT_DEC2,   False),
            ("Factura Original $",   "factura_original",      _FMT_PESO,   False),
            ("Factura c/BESS $",     "factura_con_bess",      _FMT_PESO,   False),
            ("Ahorro $ (bruto)",     "ahorro_bruto",          _FMT_PESO,   False),
            ("Ahorro %",             "ahorro_porcentual",     "0.00%",      False),
            ("Factible",             "factible",              "@",          True),
            ("Motivo no factible",   "motivo_no_factible",    "@",          False),
        ]

        # Header
        for ci, (hdr, _, _, _bold) in enumerate(col_map):
            c = ws.cell(row=row, column=1 + ci, value=hdr)
            c.font = _font(bold=True, color=_WHITE)
            c.fill = _fill(_DARK_BLUE)
            c.alignment = _center()
            c.border = _BORDER_THIN
        ws.row_dimensions[row].height = 16
        ws.freeze_panes = ws.cell(row=row + 1, column=1)
        hdr_row = row
        row += 1

        # Data rows
        for ri, (_, df_r) in enumerate(df_escenarios.iterrows()):
            factible = bool(df_r.get('factible', False))
            for ci, (_, col_key, fmt, is_special) in enumerate(col_map):
                val = df_r.get(col_key)
                if col_key == 'factible':
                    val = "SI" if factible else "NO"
                elif col_key == 'ahorro_porcentual' and val is not None:
                    val = float(val) / 100.0  # convert to fraction for % format
                elif isinstance(val, float) and math.isnan(val):
                    val = None

                c = ws.cell(row=row, column=1 + ci, value=val)
                c.alignment = _center()
                c.border = _BORDER_THIN
                c.number_format = fmt

                # Conditional formatting for factible column
                if col_key == 'factible':
                    c.fill = _fill(_GREEN_FILL if factible else _RED_FILL)
                    c.font = _font(bold=True,
                                   color=_GREEN_FONT if factible else _RED_FONT)
                else:
                    c.fill = _fill(_ALT_ROW if ri % 2 == 0 else _WHITE)
            ws.row_dimensions[row].height = 15
            row += 1

        _autofit_columns(ws)

    # ---- 05_DIMENSIONAMIENTO ----
    def _sheet_dimensionamiento(self, wb: Workbook,
                                  df_escenarios: pd.DataFrame,
                                  sizing: dict,
                                  mejor_escenario_pct: float) -> None:
        ws = wb.create_sheet("05_DIMENSIONAMIENTO")
        ws.sheet_view.showGridLines = False

        row = 1
        ws.merge_cells(f'A{row}:G{row}')
        t = ws.cell(row=row, column=1, value="DIMENSIONAMIENTO BESS POR ESCENARIO")
        t.font = Font(bold=True, color=_WHITE, size=12)
        t.fill = _fill(_DARK_BLUE)
        t.alignment = _center()
        ws.row_dimensions[row].height = 22
        row += 2

        # ---- Recommended sizing block ----
        ws.merge_cells(f'A{row}:G{row}')
        rs = ws.cell(row=row, column=1,
                     value=f"ESCENARIO RECOMENDADO: {mejor_escenario_pct:.0%} REDUCCIÓN")
        rs.font = Font(bold=True, color=_WHITE, size=11)
        rs.fill = _fill(_MED_BLUE)
        rs.alignment = _center()
        ws.row_dimensions[row].height = 18
        row += 1

        rec_items = [
            ("Potencia descarga (kW)",          _safe(sizing.get('p_descarga_kw', 0.0))),
            ("Potencia carga (kW)",             _safe(sizing.get('p_carga_kw', 0.0))),
            ("Energía útil (kWh)",              _safe(sizing.get('e_util_kwh', sizing.get('e_descarga_util_kwh', 0.0)))),
            ("Energía nominal (kWh)",           _safe(sizing.get('e_nominal_kwh', 0.0))),
            ("Duración (h)",                    _safe(sizing.get('duracion_h', 0.0))),
            ("Clasificación",                   sizing.get('clasificacion', 'N/D')),
            ("Ciclos diarios prom.",            _safe(sizing.get('ciclos_diarios_promedio', sizing.get('ciclos_equivalentes', 0.0)))),
            ("Ciclos anuales",                  _safe(sizing.get('ciclos_anuales', 0.0))),
            ("Vida útil estimada (años)",       _safe(sizing.get('vida_util_estimada_anios', 0.0))),
            ("Factor utilización",              _safe(sizing.get('factor_utilizacion', 0.0))),
        ]
        for lbl, val in rec_items:
            lbl_c = ws.cell(row=row, column=1, value=lbl)
            lbl_c.font = _font(bold=True)
            lbl_c.fill = _fill(_LIGHT_BLUE)
            lbl_c.border = _BORDER_THIN
            lbl_c.alignment = _left()
            ws.merge_cells(start_row=row, end_row=row,
                           start_column=1, end_column=3)

            val_c = ws.cell(row=row, column=4, value=val)
            val_c.alignment = _right()
            val_c.border = _BORDER_THIN
            val_c.fill = _fill(_LIGHT_BLUE)
            if isinstance(val, float):
                val_c.number_format = _FMT_DEC2
            ws.merge_cells(start_row=row, end_row=row,
                           start_column=4, end_column=7)
            row += 1

        row += 2

        # ---- Per-scenario sizing table from df_escenarios ----
        if df_escenarios.empty:
            return

        ws.merge_cells(f'A{row}:G{row}')
        t2 = ws.cell(row=row, column=1, value="DIMENSIONAMIENTO POR ESCENARIO (AGREGADO ANUAL)")
        t2.font = Font(bold=True, color=_WHITE, size=11)
        t2.fill = _fill(_MED_BLUE)
        t2.alignment = _center()
        row += 1

        grp = df_escenarios.groupby('escenario_pct', as_index=False).agg(
            kw_bess_descarga=('kw_bess_descarga', 'max'),
            kw_bess_carga=('kw_bess_carga', 'max'),
            kwh_nominal_bess=('kwh_nominal_bess', 'max'),
            duracion_h=('duracion_h', 'max'),
            kwh_descargados=('kwh_descargados', 'sum'),
            kwh_cargados=('kwh_cargados', 'sum'),
            factible=('factible', 'all'),
        )

        headers = ["Escenario %", "kW Desc.", "kW Carga",
                   "kWh Nominal", "Duración h", "kWh Descargados",
                   "Factible"]
        for ci, h in enumerate(headers):
            c = ws.cell(row=row, column=1 + ci, value=h)
            c.font = _font(bold=True, color=_WHITE)
            c.fill = _fill(_DARK_BLUE)
            c.alignment = _center()
            c.border = _BORDER_THIN
        ws.freeze_panes = ws.cell(row=row + 1, column=1)
        row += 1

        for ri, (_, r_data) in enumerate(grp.iterrows()):
            pct = float(r_data['escenario_pct'])
            is_best = abs(pct - mejor_escenario_pct) < 0.001
            factible = bool(r_data['factible'])
            row_bg = _GOLD if is_best else (_ALT_ROW if ri % 2 == 0 else _WHITE)

            vals = [
                f"{pct:.0%}",
                round(float(r_data['kw_bess_descarga']), 1),
                round(float(r_data['kw_bess_carga']), 1),
                round(float(r_data['kwh_nominal_bess']), 1),
                round(float(r_data['duracion_h']), 2),
                round(float(r_data['kwh_descargados']), 1),
                "SI" if factible else "NO",
            ]
            for ci, v in enumerate(vals):
                c = ws.cell(row=row, column=1 + ci, value=v)
                c.alignment = _center()
                c.border = _BORDER_THIN
                if ci == 6:
                    c.fill = _fill(_GREEN_FILL if factible else _RED_FILL)
                    c.font = _font(bold=True,
                                   color=_GREEN_FONT if factible else _RED_FONT)
                else:
                    c.fill = _fill(row_bg)
                if is_best:
                    c.font = _font(bold=True)
            row += 1

        _autofit_columns(ws)

    # ---- 06_OPERACION_5MIN ----
    def _sheet_operacion_5min(self, wb: Workbook,
                               df_bess: pd.DataFrame, col_kwh: str) -> None:
        ws = wb.create_sheet("06_OPERACION_5MIN")
        ws.sheet_view.showGridLines = False

        row = 1
        ws.merge_cells(f'A{row}:J{row}')
        t = ws.cell(row=row, column=1,
                    value="OPERACIÓN BESS – MEJOR ESCENARIO (PERFIL 5 MINUTOS)")
        t.font = Font(bold=True, color=_WHITE, size=12)
        t.fill = _fill(_DARK_BLUE)
        t.alignment = _center()
        ws.row_dimensions[row].height = 22
        row += 1

        if df_bess.empty:
            ws.cell(row=row, column=1, value="Sin datos de operación BESS.")
            return

        ts_col = self._find_ts_col(df_bess)
        periodo_col = 'Periodo_Tarifario' if 'Periodo_Tarifario' in df_bess.columns else None

        # Columns to show
        show_map = [
            ("Timestamp",          ts_col),
            ("kWh Original",       col_kwh),
            ("kWh Carga BESS",     "kWh_carga_BESS"),
            ("kWh Descarga BESS",  "kWh_descarga_BESS"),
            ("kWh Neto",           "kWh_neto"),
            ("SOC",                "SOC"),
            ("kW Rolada Original", "kW_rolada"),
            ("kW Rolada Neta",     "kW_rolada_neta"),
            ("Período Tarifario",  periodo_col),
        ]
        show_map = [(lbl, c) for lbl, c in show_map if c and c in df_bess.columns]

        # Header
        for ci, (hdr, _) in enumerate(show_map):
            c = ws.cell(row=row, column=1 + ci, value=hdr)
            c.font = _font(bold=True, color=_WHITE)
            c.fill = _fill(_DARK_BLUE)
            c.alignment = _center()
            c.border = _BORDER_THIN
        ws.row_dimensions[row].height = 16
        ws.freeze_panes = ws.cell(row=row + 1, column=1)
        row += 1

        for ri, (_, df_r) in enumerate(df_bess.iterrows()):
            for ci, (_, col_name) in enumerate(show_map):
                val = df_r.get(col_name)
                if isinstance(val, float) and math.isnan(val):
                    val = None
                c = ws.cell(row=row, column=1 + ci, value=val)
                c.alignment = _center()
                c.border = _BORDER_THIN
                c.fill = _fill(_ALT_ROW if ri % 2 == 0 else _WHITE)

                if col_name in ('kWh_carga_BESS', 'kWh_descarga_BESS',
                                'kWh_neto', col_kwh):
                    c.number_format = _FMT_KWH
                elif col_name == 'SOC':
                    c.number_format = '0.000'
                elif 'kW' in col_name:
                    c.number_format = _FMT_DEC2
                elif ts_col and col_name == ts_col:
                    c.number_format = _FMT_DATE
            row += 1
            if ri >= 9999:
                ws.cell(row=row, column=1,
                        value="[Filas truncadas a 10 000]")
                break

        _autofit_columns(ws)

    # ---- 07_EVALUACION_ECONOMICA ----
    def _sheet_evaluacion_economica(self, wb: Workbook,
                                     evaluacion: dict) -> None:
        ws = wb.create_sheet("07_EVALUACION_ECONOMICA")
        ws.sheet_view.showGridLines = False

        row = 1
        ws.merge_cells(f'A{row}:E{row}')
        t = ws.cell(row=row, column=1, value="EVALUACIÓN ECONÓMICA BESS")
        t.font = Font(bold=True, color=_WHITE, size=13)
        t.fill = _fill(_DARK_BLUE)
        t.alignment = _center()
        ws.row_dimensions[row].height = 25
        row += 2

        # ---- CAPEX breakdown ----
        ws.merge_cells(f'A{row}:E{row}')
        s1 = ws.cell(row=row, column=1, value="DESGLOSE DE CAPEX")
        s1.font = Font(bold=True, color=_WHITE)
        s1.fill = _fill(_MED_BLUE)
        s1.alignment = _center()
        row += 1

        capex = evaluacion.get('capex', {}) or {}
        capex_items = [
            ("Costo Batería (USD)",           _safe(capex.get('costo_bateria_usd', 0.0))),
            ("Costo PCS / Inversores (USD)",  _safe(capex.get('costo_pcs_usd', 0.0))),
            ("Costos Fijos / Civil (USD)",    _safe(capex.get('costos_fijos_usd', 0.0))),
            ("CAPEX Total (USD)",             _safe(capex.get('capex_total_usd', 0.0))),
            ("CAPEX Total (MXN)",             _safe(capex.get('capex_total_mxn', 0.0))),
        ]
        for i, (lbl, val) in enumerate(capex_items):
            lbl_c = ws.cell(row=row, column=1, value=lbl)
            lbl_c.font = _font(bold=(i == len(capex_items) - 1))
            lbl_c.fill = _fill(_LIGHT_BLUE if i == len(capex_items) - 1 else
                               (_ALT_ROW if i % 2 == 0 else _WHITE))
            lbl_c.border = _BORDER_THIN
            lbl_c.alignment = _left()
            ws.merge_cells(start_row=row, end_row=row, start_column=1, end_column=3)

            val_c = ws.cell(row=row, column=4, value=val)
            val_c.number_format = _FMT_PESO
            val_c.border = _BORDER_THIN
            val_c.alignment = _right()
            val_c.fill = _fill(_LIGHT_BLUE if i == len(capex_items) - 1 else
                               (_ALT_ROW if i % 2 == 0 else _WHITE))
            if i == len(capex_items) - 1:
                val_c.font = _font(bold=True)
            ws.merge_cells(start_row=row, end_row=row, start_column=4, end_column=5)
            row += 1
        row += 1

        # ---- Key metrics ----
        ws.merge_cells(f'A{row}:E{row}')
        s2 = ws.cell(row=row, column=1, value="MÉTRICAS CLAVE DE LA INVERSIÓN")
        s2.font = Font(bold=True, color=_WHITE)
        s2.fill = _fill(_MED_BLUE)
        s2.alignment = _center()
        row += 1

        viable = evaluacion.get('viable', False)
        payback = _safe(evaluacion.get('payback_anios', float('inf')))
        tir = _safe(evaluacion.get('tir_pct', float('nan')))
        metrics = [
            ("Ahorro Anual Bruto (MXN)",        _safe(evaluacion.get('ahorro_anual_bruto_mxn', 0.0))),
            ("Ahorro Anual Neto post-ISR (MXN)", _safe(evaluacion.get('ahorro_anual_neto_mxn', 0.0))),
            ("OPEX Anual (MXN)",                 _safe(evaluacion.get('opex_anual_mxn', 0.0))),
            ("Payback Simple (años)",            payback if payback != float('inf') else "No recupera"),
            ("VPN / NPV (MXN)",                  _safe(evaluacion.get('vpn_mxn', 0.0))),
            ("TIR / IRR (%)",                    tir if not (isinstance(tir, float) and math.isnan(tir)) else "N/D"),
            ("LCOE Storage (MXN/kWh)",           _safe(evaluacion.get('lcoe_storage_mxn_kwh', 0.0))),
            ("¿Proyecto Viable?",                "SÍ ✔" if viable else "NO ✗"),
        ]
        for i, (lbl, val) in enumerate(metrics):
            is_viable_row = (lbl == "¿Proyecto Viable?")
            bg = (_GREEN_FILL if (is_viable_row and viable) else
                  _RED_FILL if is_viable_row else
                  (_LIGHT_BLUE if lbl in ("VPN / NPV (MXN)", "Payback Simple (años)") else
                   (_ALT_ROW if i % 2 == 0 else _WHITE)))

            lbl_c = ws.cell(row=row, column=1, value=lbl)
            lbl_c.font = _font(bold=is_viable_row)
            lbl_c.fill = _fill(bg)
            lbl_c.border = _BORDER_THIN
            lbl_c.alignment = _left()
            ws.merge_cells(start_row=row, end_row=row, start_column=1, end_column=3)

            val_c = ws.cell(row=row, column=4, value=val)
            val_c.border = _BORDER_THIN
            val_c.alignment = _right()
            val_c.fill = _fill(bg)
            val_c.font = _font(bold=is_viable_row)
            if isinstance(val, float):
                val_c.number_format = _FMT_PESO
            ws.merge_cells(start_row=row, end_row=row, start_column=4, end_column=5)
            row += 1
        row += 2

        # ---- Cash flow table ----
        ws.merge_cells(f'A{row}:H{row}')
        s3 = ws.cell(row=row, column=1, value="FLUJO DE CAJA ANUAL")
        s3.font = Font(bold=True, color=_WHITE)
        s3.fill = _fill(_MED_BLUE)
        s3.alignment = _center()
        row += 1

        flujo_caja = evaluacion.get('flujo_caja')
        if flujo_caja is not None and not flujo_caja.empty:
            cf_headers = ["Año", "Ahorro Bruto", "Factor Degradación",
                          "Ahorro Ajustado", "OPEX", "ISR", "Flujo Neto",
                          "Flujo Acumulado"]
            for ci, hdr in enumerate(cf_headers):
                c = ws.cell(row=row, column=1 + ci, value=hdr)
                c.font = _font(bold=True, color=_WHITE)
                c.fill = _fill(_DARK_BLUE)
                c.alignment = _center()
                c.border = _BORDER_THIN
            ws.freeze_panes = ws.cell(row=row + 1, column=1)
            row += 1

            cf_cols = ["anio", "ahorro_bruto", "degradacion_factor",
                       "ahorro_ajustado", "opex", "isr",
                       "flujo_neto", "flujo_acumulado"]
            cf_fmts = [_FMT_INT, _FMT_PESO, '0.0000',
                       _FMT_PESO, _FMT_PESO, _FMT_PESO,
                       _FMT_PESO, _FMT_PESO]
            for ri, (_, cf_r) in enumerate(flujo_caja.iterrows()):
                flujo_acum = float(cf_r.get('flujo_acumulado', 0.0))
                row_bg = _GREEN_FILL if flujo_acum >= 0 else _ALT_ROW if ri % 2 == 0 else _WHITE
                for ci, (col_name, fmt) in enumerate(zip(cf_cols, cf_fmts)):
                    val = cf_r.get(col_name)
                    if isinstance(val, float) and math.isnan(val):
                        val = None
                    c = ws.cell(row=row, column=1 + ci, value=val)
                    c.number_format = fmt
                    c.alignment = _center()
                    c.border = _BORDER_THIN
                    c.fill = _fill(row_bg)
                row += 1

        ws.column_dimensions['A'].width = 30
        for col_letter in ['B', 'C', 'D', 'E', 'F', 'G', 'H']:
            ws.column_dimensions[col_letter].width = 18

    # ---- 08_VALIDACIONES ----
    def _sheet_validaciones(self, wb: Workbook,
                             df_bess: pd.DataFrame,
                             df_escenarios: pd.DataFrame) -> None:
        ws = wb.create_sheet("08_VALIDACIONES")
        ws.sheet_view.showGridLines = False

        row = 1
        ws.merge_cells(f'A{row}:D{row}')
        t = ws.cell(row=row, column=1, value="VALIDACIONES Y ALERTAS DE SIMULACIÓN")
        t.font = Font(bold=True, color=_WHITE, size=12)
        t.fill = _fill(_DARK_BLUE)
        t.alignment = _center()
        ws.row_dimensions[row].height = 22
        row += 2

        # ---- Data validation on bess profile ----
        ws.merge_cells(f'A{row}:D{row}')
        s1 = ws.cell(row=row, column=1, value="Validación del Perfil BESS Simulado")
        s1.font = Font(bold=True, color=_WHITE)
        s1.fill = _fill(_MED_BLUE)
        s1.alignment = _center()
        row += 1

        if df_bess.empty:
            ws.cell(row=row, column=1, value="Sin datos de perfil BESS simulado.")
            row += 2
        else:
            checks = self._run_bess_checks(df_bess)
            for chk_name, passed, detail in checks:
                status = "OK ✔" if passed else "ALERTA ✗"
                bg = _GREEN_FILL if passed else _RED_FILL
                fg = _GREEN_FONT if passed else _RED_FONT

                c1 = ws.cell(row=row, column=1, value=chk_name)
                c1.font = _font(bold=True)
                c1.fill = _fill(bg)
                c1.border = _BORDER_THIN
                c1.alignment = _left()

                c2 = ws.cell(row=row, column=2, value=status)
                c2.font = Font(bold=True, color=fg)
                c2.fill = _fill(bg)
                c2.border = _BORDER_THIN
                c2.alignment = _center()

                c3 = ws.cell(row=row, column=3, value=detail)
                c3.fill = _fill(_ALT_ROW)
                c3.border = _BORDER_THIN
                c3.alignment = _left()
                ws.merge_cells(start_row=row, end_row=row,
                               start_column=3, end_column=4)
                row += 1

        row += 1

        # ---- Non-feasible scenario reasons ----
        ws.merge_cells(f'A{row}:D{row}')
        s2 = ws.cell(row=row, column=1, value="Escenarios No Factibles – Razones")
        s2.font = Font(bold=True, color=_WHITE)
        s2.fill = _fill(_MED_BLUE)
        s2.alignment = _center()
        row += 1

        if not df_escenarios.empty:
            no_factible = df_escenarios[~df_escenarios['factible'].astype(bool)]
            if no_factible.empty:
                c = ws.cell(row=row, column=1,
                            value="Todos los escenarios son factibles.")
                c.fill = _fill(_GREEN_FILL)
                c.border = _BORDER_THIN
                row += 1
            else:
                hdrs = ["Escenario %", "Mes", "Año", "Motivo"]
                for ci, h in enumerate(hdrs):
                    c = ws.cell(row=row, column=1 + ci, value=h)
                    c.font = _font(bold=True, color=_WHITE)
                    c.fill = _fill(_DARK_BLUE)
                    c.border = _BORDER_THIN
                    c.alignment = _center()
                row += 1
                for ri, (_, r) in enumerate(no_factible.iterrows()):
                    vals = [
                        f"{float(r.get('escenario_pct', 0)):.0%}",
                        r.get('mes', ''),
                        r.get('anio', ''),
                        r.get('motivo_no_factible', ''),
                    ]
                    for ci, v in enumerate(vals):
                        c = ws.cell(row=row, column=1 + ci, value=v)
                        c.fill = _fill(_RED_FILL)
                        c.border = _BORDER_THIN
                        c.alignment = _left()
                    row += 1

        ws.column_dimensions['A'].width = 30
        ws.column_dimensions['B'].width = 14
        ws.column_dimensions['C'].width = 14
        ws.column_dimensions['D'].width = 55

    # ---- 09_GRAFICAS ----
    def _sheet_graficas(self, wb: Workbook,
                         df_escenarios: pd.DataFrame) -> None:
        ws = wb.create_sheet("09_GRAFICAS")
        ws.sheet_view.showGridLines = False

        row = 1
        ws.merge_cells(f'A{row}:M{row}')
        t = ws.cell(row=row, column=1, value="GRÁFICAS COMPARATIVAS DE ESCENARIOS")
        t.font = Font(bold=True, color=_WHITE, size=12)
        t.fill = _fill(_DARK_BLUE)
        t.alignment = _center()
        ws.row_dimensions[row].height = 22
        row += 2

        if df_escenarios.empty:
            ws.cell(row=row, column=1, value="Sin datos de escenarios para graficar.")
            return

        # Aggregate by escenario
        grp = df_escenarios.groupby('escenario_pct', as_index=False).agg(
            ahorro_porcentual=('ahorro_porcentual', 'mean'),
            kwh_nominal_bess=('kwh_nominal_bess', 'max'),
            kw_bess_descarga=('kw_bess_descarga', 'max'),
            ahorro_bruto=('ahorro_bruto', 'sum'),
            factura_original=('factura_original', 'sum'),
        )
        grp['payback_est'] = grp.apply(
            lambda r: (
                _safe(r['kwh_nominal_bess']) * 280 * 17.5
                / max(_safe(r['ahorro_bruto']) * 12, 1.0)
            ) if _safe(r['ahorro_bruto']) > 0 else 99,
            axis=1,
        )

        # ---- Data table for charts (hidden rows) ----
        data_start_row = row
        labels = [f"{float(v):.0%}" for v in grp['escenario_pct']]
        ahorros_pct = [float(v) for v in grp['ahorro_porcentual']]
        kwh_bess = [float(v) for v in grp['kwh_nominal_bess']]
        paybacks = [min(float(v), 30.0) for v in grp['payback_est']]

        # Write data table
        ws.cell(row=row, column=1, value="Escenario")
        ws.cell(row=row, column=2, value="Ahorro %")
        ws.cell(row=row, column=3, value="kWh BESS")
        ws.cell(row=row, column=4, value="Payback (est.)")
        for c_idx in range(1, 5):
            cell = ws.cell(row=row, column=c_idx)
            cell.font = _font(bold=True, color=_WHITE)
            cell.fill = _fill(_DARK_BLUE)
            cell.border = _BORDER_THIN
        row += 1

        for i, (lbl, ap, kb, pb) in enumerate(zip(labels, ahorros_pct, kwh_bess, paybacks)):
            ws.cell(row=row + i, column=1, value=lbl)
            ws.cell(row=row + i, column=2, value=ap)
            ws.cell(row=row + i, column=3, value=kb)
            ws.cell(row=row + i, column=4, value=pb)
            for c_idx in range(1, 5):
                ws.cell(row=row + i, column=c_idx).border = _BORDER_THIN
                ws.cell(row=row + i, column=c_idx).alignment = _center()

        data_end_row = row + len(labels) - 1
        row = data_end_row + 2

        n = len(labels)

        # ---- Chart 1: Ahorro % por escenario (bar) ----
        chart1 = BarChart()
        chart1.type = "col"
        chart1.title = "Ahorro Porcentual por Escenario (%)"
        chart1.style = 10
        chart1.y_axis.title = "Ahorro (%)"
        chart1.x_axis.title = "Escenario de Reducción"
        chart1.shape = 4
        chart1.width = 18
        chart1.height = 12

        data_ref1 = Reference(ws,
                              min_col=2, max_col=2,
                              min_row=data_start_row,
                              max_row=data_start_row + n)
        cats1 = Reference(ws,
                          min_col=1,
                          min_row=data_start_row + 1,
                          max_row=data_start_row + n)
        chart1.add_data(data_ref1, titles_from_data=True)
        chart1.set_categories(cats1)
        chart1.series[0].graphicalProperties.solidFill = _MED_BLUE

        ws.add_chart(chart1, f"F{data_start_row}")

        # ---- Chart 2: kWh BESS requerido (bar) ----
        chart2 = BarChart()
        chart2.type = "col"
        chart2.title = "Capacidad BESS Requerida por Escenario (kWh)"
        chart2.style = 10
        chart2.y_axis.title = "kWh Nominal"
        chart2.x_axis.title = "Escenario de Reducción"
        chart2.width = 18
        chart2.height = 12

        data_ref2 = Reference(ws,
                              min_col=3, max_col=3,
                              min_row=data_start_row,
                              max_row=data_start_row + n)
        chart2.add_data(data_ref2, titles_from_data=True)
        chart2.set_categories(cats1)
        chart2.series[0].graphicalProperties.solidFill = _DARK_BLUE

        ws.add_chart(chart2, f"F{data_start_row + 22}")

        # ---- Chart 3: Payback estimado (line) ----
        chart3 = LineChart()
        chart3.title = "Payback Estimado por Escenario (años)"
        chart3.style = 10
        chart3.y_axis.title = "Años de Recuperación"
        chart3.x_axis.title = "Escenario de Reducción"
        chart3.width = 18
        chart3.height = 12

        data_ref3 = Reference(ws,
                              min_col=4, max_col=4,
                              min_row=data_start_row,
                              max_row=data_start_row + n)
        chart3.add_data(data_ref3, titles_from_data=True)
        chart3.set_categories(cats1)
        chart3.series[0].graphicalProperties.line.solidFill = _DARK_BLUE

        ws.add_chart(chart3, f"F{data_start_row + 44}")

        _autofit_columns(ws, max_width=20)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _find_ts_col(df: pd.DataFrame) -> Optional[str]:
        for candidate in ('Timestamp_ajustado', 'Timestamp', 'timestamp',
                          'fecha', 'Fecha'):
            if candidate in df.columns:
                return candidate
        return None

    @staticmethod
    def _mejor_escenario_pct(df_escenarios: pd.DataFrame) -> float:
        """Return the escenario_pct with maximum total ahorro_bruto."""
        if df_escenarios.empty or 'escenario_pct' not in df_escenarios.columns:
            return 0.50
        grp = (df_escenarios[df_escenarios['factible'].astype(bool)]
               .groupby('escenario_pct')['ahorro_bruto'].sum())
        if grp.empty:
            return 0.50
        return float(grp.idxmax())

    @staticmethod
    def _run_bess_checks(df_bess: pd.DataFrame) -> list:
        """
        Run integrity checks on the simulated BESS profile.
        Returns list of (check_name, passed: bool, detail: str).
        """
        results = []

        # Check 1: kWh_neto non-negative
        if 'kWh_neto' in df_bess.columns:
            neg_mask = df_bess['kWh_neto'] < -1e-6
            n_neg = int(neg_mask.sum())
            results.append((
                "kWh_neto nunca negativo",
                n_neg == 0,
                f"{n_neg} intervalos con kWh_neto negativo" if n_neg else
                "Todos los intervalos tienen kWh_neto ≥ 0",
            ))

        # Check 2: SOC bounds
        if 'SOC' in df_bess.columns:
            soc = df_bess['SOC']
            n_low = int((soc < 0.05).sum())
            n_high = int((soc > 1.0 + 1e-6).sum())
            passed = (n_low == 0 and n_high == 0)
            results.append((
                "SOC dentro de límites [0.05, 1.0]",
                passed,
                f"SOC < 5% en {n_low} int.; SOC > 100% en {n_high} int." if not passed
                else f"SOC OK – min={float(soc.min()):.3f}, max={float(soc.max()):.3f}",
            ))

        # Check 3: No simultaneous charge and discharge
        if 'kWh_carga_BESS' in df_bess.columns and 'kWh_descarga_BESS' in df_bess.columns:
            simul = (
                (df_bess['kWh_carga_BESS'] > 1e-9) &
                (df_bess['kWh_descarga_BESS'] > 1e-9)
            ).sum()
            results.append((
                "Sin carga y descarga simultáneas",
                simul == 0,
                f"{simul} intervalos con carga y descarga simultáneas" if simul
                else "Sin conflictos detectados",
            ))

        # Check 4: Energy balance
        if 'kWh_carga_BESS' in df_bess.columns and 'kWh_descarga_BESS' in df_bess.columns:
            total_c = float(df_bess['kWh_carga_BESS'].sum())
            total_d = float(df_bess['kWh_descarga_BESS'].sum())
            if total_c > 1e-6:
                ratio = total_d / total_c
                in_range = 0.70 <= ratio <= 1.0
                results.append((
                    "Balance energético (desc/carga ∈ [0.70, 1.0])",
                    in_range,
                    f"Ratio desc/carga = {ratio:.3f} "
                    f"(cargado={total_c:.1f} kWh, descargado={total_d:.1f} kWh)",
                ))

        # Check 5: Data completeness
        req_cols = {'kWh_carga_BESS', 'kWh_descarga_BESS', 'kWh_neto', 'SOC'}
        missing = req_cols - set(df_bess.columns)
        results.append((
            "Columnas requeridas presentes",
            len(missing) == 0,
            "Todas presentes" if not missing else f"Faltantes: {sorted(missing)}",
        ))

        return results
