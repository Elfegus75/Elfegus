"""
ui.py
=====
BESS-CFE Simulator - Tkinter GUI Application
"""

from __future__ import annotations

import sys
import os
import threading
import traceback
from pathlib import Path

# Ensure local modules are importable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------------------
# Optional dependency checks
# ---------------------------------------------------------------------------
_missing_deps = []
try:
    import pandas as pd
except ImportError:
    _missing_deps.append("pandas")

try:
    import numpy as np
except ImportError:
    _missing_deps.append("numpy")

try:
    import matplotlib
    matplotlib.use("TkAgg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    _HAS_MATPLOTLIB = True
except ImportError:
    _HAS_MATPLOTLIB = False

# ---------------------------------------------------------------------------
# Tkinter imports
# ---------------------------------------------------------------------------
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# ---------------------------------------------------------------------------
# Local module imports (with graceful failure)
# ---------------------------------------------------------------------------
_import_errors = []

try:
    from facthor.data_loader import CargadorPerfil
except Exception as e:
    _import_errors.append(f"facthor.data_loader: {e}")
    CargadorPerfil = None

try:
    from facthor.cfe_periods import CFETariffClassifier
except Exception as e:
    _import_errors.append(f"facthor.cfe_periods: {e}")
    CFETariffClassifier = None

try:
    from facthor.cfe_billing import CalculadorFacturacion
except Exception as e:
    _import_errors.append(f"facthor.cfe_billing: {e}")
    CalculadorFacturacion = None

try:
    from bess.bess_dispatch import SimuladorBESS
except Exception as e:
    _import_errors.append(f"bess.bess_dispatch: {e}")
    SimuladorBESS = None

try:
    from bess.scenario_engine import MotorEscenarios
except Exception as e:
    _import_errors.append(f"bess.scenario_engine: {e}")
    MotorEscenarios = None

try:
    from bess.economic_engine import MotorEconomico
except Exception as e:
    _import_errors.append(f"bess.economic_engine: {e}")
    MotorEconomico = None

try:
    from config import DEFAULT_BESS_PARAMS, DEFAULT_ECONOMIC_PARAMS, CFE_CONFIG
except Exception as e:
    _import_errors.append(f"config: {e}")
    DEFAULT_BESS_PARAMS = {
        'eficiencia_rt': 0.88, 'dod': 0.90, 'factor_eol': 0.80,
        'soc_inicial': 0.50, 'soc_min': 0.10, 'soc_max': 0.90,
        'permitir_carga_punta': False,
    }
    DEFAULT_ECONOMIC_PARAMS = {
        'costo_bateria_usd_kwh': 280.0, 'costo_pcs_usd_kw': 120.0,
        'costos_fijos_usd': 5000.0, 'tipo_cambio': 17.5,
        'opex_anual_pct': 2.0, 'inflacion_tarifa_anual': 6.0,
        'tasa_descuento': 12.0, 'vida_util_anios': 15,
        'degradacion_anual': 2.0,
    }
    CFE_CONFIG = {
        'tarifas_disponibles': ['GDMTH', 'DIST', 'DIT'],
        'regiones_disponibles': [1, 2, 3],
        'divisiones': ['NORTE', 'NORESTE', 'NOROESTE', 'BAJIO', 'JALISCO',
                       'CENTRO', 'ORIENTE', 'SUR', 'PENINSULAR'],
    }

# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------
_BG_MAIN = "#f0f4f8"
_BG_FRAME = "#e8edf2"
_COLOR_GREEN = "#27ae60"
_COLOR_RED = "#e74c3c"
_COLOR_YELLOW = "#f39c12"
_COLOR_BLUE = "#2980b9"
_COLOR_HEADER = "#2c3e50"
_FONT_TITLE = ("Segoe UI", 11, "bold")
_FONT_LABEL = ("Segoe UI", 9)
_FONT_MONO = ("Consolas", 9)


# ===========================================================================
# Helper: labelled entry
# ===========================================================================

def _make_entry(parent, row, label, default="", col=0, width=14):
    ttk.Label(parent, text=label).grid(row=row, column=col, sticky="e",
                                       padx=4, pady=3)
    var = tk.StringVar(value=str(default))
    ent = ttk.Entry(parent, textvariable=var, width=width)
    ent.grid(row=row, column=col + 1, sticky="w", padx=4, pady=3)
    return var


# ===========================================================================
# Main application class
# ===========================================================================

class AplicacionBESSCFE:
    """Main BESS-CFE Simulator application window."""

    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("BESS-CFE Simulator v1.0")
        root.geometry("1200x800")
        root.configure(bg=_BG_MAIN)

        # ---- Application state ----
        self.df_perfil = None           # raw loaded DataFrame
        self.df_normalizado = None      # normalised with time meta-cols
        self.df_clasificado = None      # with CFE period columns
        self.col_timestamp = None       # detected timestamp column
        self.col_empresa = None         # selected company column
        self.factura_original = None    # pd.DataFrame – monthly billing
        self.df_escenarios = None       # scenario sweep results
        self.df_resumen_escenarios = None
        self.resultado_economico = None

        # ---- Show import warnings if any ----
        if _missing_deps:
            messagebox.showwarning(
                "Dependencias faltantes",
                "Los siguientes paquetes no están instalados:\n"
                + "\n".join(f"  • {d}" for d in _missing_deps)
                + "\n\nInstale con: pip install " + " ".join(_missing_deps),
            )
        if _import_errors:
            messagebox.showwarning(
                "Errores de importación",
                "No se pudieron importar algunos módulos:\n"
                + "\n".join(f"  • {e}" for e in _import_errors),
            )

        self._build_ui()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        """Build the full notebook interface."""
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TNotebook", background=_BG_MAIN)
        style.configure("TNotebook.Tab", padding=[12, 6], font=_FONT_LABEL)
        style.configure("TFrame", background=_BG_MAIN)
        style.configure("TLabel", background=_BG_MAIN, font=_FONT_LABEL)
        style.configure("TButton", font=_FONT_LABEL, padding=4)
        style.configure("TLabelframe", background=_BG_FRAME)
        style.configure("TLabelframe.Label", background=_BG_FRAME,
                        font=_FONT_TITLE)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=8)

        self._build_tab_carga()
        self._build_tab_factura()
        self._build_tab_bess()
        self._build_tab_economico()
        self._build_tab_reportes()

    # ===================================================================
    # TAB 1: Carga de Datos
    # ===================================================================

    def _build_tab_carga(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  Carga de Datos  ")

        # ---- File selection ----
        frm_file = ttk.LabelFrame(tab, text="Archivo de Perfil")
        frm_file.pack(fill="x", padx=12, pady=8)

        ttk.Button(frm_file, text="Seleccionar CSV...",
                   command=self._seleccionar_archivo).grid(
            row=0, column=0, padx=8, pady=6)
        self._lbl_archivo = ttk.Label(frm_file, text="(ningún archivo seleccionado)",
                                      foreground="gray")
        self._lbl_archivo.grid(row=0, column=1, sticky="w", padx=4)

        # ---- Configuration dropdowns ----
        frm_cfg = ttk.LabelFrame(tab, text="Configuración")
        frm_cfg.pack(fill="x", padx=12, pady=4)

        ttk.Label(frm_cfg, text="Columna empresa:").grid(
            row=0, column=0, sticky="e", padx=6, pady=4)
        self._cb_empresa = ttk.Combobox(frm_cfg, state="disabled", width=22)
        self._cb_empresa.grid(row=0, column=1, sticky="w", padx=4)

        ttk.Label(frm_cfg, text="Tarifa:").grid(
            row=0, column=2, sticky="e", padx=6)
        self._cb_tarifa = ttk.Combobox(
            frm_cfg,
            values=CFE_CONFIG.get("tarifas_disponibles", ["GDMTH", "DIST", "DIT"]),
            state="readonly", width=10,
        )
        self._cb_tarifa.set("GDMTH")
        self._cb_tarifa.grid(row=0, column=3, sticky="w", padx=4)

        ttk.Label(frm_cfg, text="Región:").grid(
            row=0, column=4, sticky="e", padx=6)
        self._cb_region = ttk.Combobox(
            frm_cfg,
            values=[str(r) for r in CFE_CONFIG.get("regiones_disponibles", [1, 2, 3])],
            state="readonly", width=5,
        )
        self._cb_region.set("1")
        self._cb_region.grid(row=0, column=5, sticky="w", padx=4)

        ttk.Label(frm_cfg, text="División:").grid(
            row=1, column=0, sticky="e", padx=6, pady=4)
        self._cb_division = ttk.Combobox(
            frm_cfg,
            values=CFE_CONFIG.get("divisiones", ["NORTE", "NORESTE", "NOROESTE",
                                                   "BAJIO", "JALISCO", "CENTRO",
                                                   "ORIENTE", "SUR", "PENINSULAR"]),
            state="readonly", width=14,
        )
        self._cb_division.set("NORTE")
        self._cb_division.grid(row=1, column=1, sticky="w", padx=4)

        # ---- Action buttons ----
        frm_btn = ttk.Frame(tab)
        frm_btn.pack(fill="x", padx=12, pady=4)
        ttk.Button(frm_btn, text="Cargar y Validar",
                   command=self._cargar_validar).pack(side="left", padx=4)
        ttk.Button(frm_btn, text="Ver Perfil",
                   command=self._abrir_grafica_perfil).pack(side="left", padx=4)

        # ---- Validation results ----
        frm_val = ttk.LabelFrame(tab, text="Resultados de Validación")
        frm_val.pack(fill="both", expand=True, padx=12, pady=6)

        self._txt_validacion = tk.Text(frm_val, height=18, font=_FONT_MONO,
                                       bg="#1e1e2e", fg="#cdd6f4",
                                       insertbackground="white", wrap="word")
        sb = ttk.Scrollbar(frm_val, command=self._txt_validacion.yview)
        self._txt_validacion.configure(yscrollcommand=sb.set)
        self._txt_validacion.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        sb.pack(side="right", fill="y")

    # ===================================================================
    # TAB 2: Factura Original
    # ===================================================================

    def _build_tab_factura(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  Factura Original  ")

        frm_top = ttk.Frame(tab)
        frm_top.pack(fill="x", padx=12, pady=8)
        ttk.Button(frm_top, text="Calcular Factura Original",
                   command=self._calcular_factura_original).pack(side="left", padx=4)
        ttk.Button(frm_top, text="Exportar Factura a Excel",
                   command=self._exportar_factura_excel).pack(side="left", padx=4)

        # ---- Treeview table ----
        cols_factura = ("Mes", "kWh_Base", "kWh_Intermedio", "kWh_Punta",
                        "kW_Máximo", "kW_Punta", "Subtotal", "IVA", "Total")
        frm_tree = ttk.LabelFrame(tab, text="Factura Mensual")
        frm_tree.pack(fill="both", expand=True, padx=12, pady=4)

        self._tree_factura = ttk.Treeview(frm_tree, columns=cols_factura,
                                          show="headings", height=14)
        for c in cols_factura:
            self._tree_factura.heading(c, text=c)
            w = 110 if c == "Mes" else 100
            self._tree_factura.column(c, width=w, anchor="center")

        vsb = ttk.Scrollbar(frm_tree, orient="vertical",
                             command=self._tree_factura.yview)
        hsb = ttk.Scrollbar(frm_tree, orient="horizontal",
                             command=self._tree_factura.xview)
        self._tree_factura.configure(yscrollcommand=vsb.set,
                                     xscrollcommand=hsb.set)
        self._tree_factura.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        frm_tree.rowconfigure(0, weight=1)
        frm_tree.columnconfigure(0, weight=1)

        # ---- Summary ----
        frm_sum = ttk.Frame(tab)
        frm_sum.pack(fill="x", padx=12, pady=4)
        ttk.Label(frm_sum, text="Total anual:", font=_FONT_TITLE).pack(
            side="left", padx=6)
        self._lbl_total_anual = ttk.Label(frm_sum, text="—",
                                          foreground=_COLOR_BLUE,
                                          font=_FONT_TITLE)
        self._lbl_total_anual.pack(side="left", padx=4)

        ttk.Label(frm_sum, text="   Precio medio $/kWh:", font=_FONT_TITLE).pack(
            side="left", padx=6)
        self._lbl_precio_medio = ttk.Label(frm_sum, text="—",
                                           foreground=_COLOR_BLUE,
                                           font=_FONT_TITLE)
        self._lbl_precio_medio.pack(side="left", padx=4)

    # ===================================================================
    # TAB 3: Simulación BESS
    # ===================================================================

    def _build_tab_bess(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  Simulación BESS  ")

        left = ttk.Frame(tab)
        left.pack(side="left", fill="y", padx=6, pady=6)
        right = ttk.Frame(tab)
        right.pack(side="left", fill="both", expand=True, padx=6, pady=6)

        # ---- BESS params ----
        frm_bess = ttk.LabelFrame(left, text="Parámetros BESS")
        frm_bess.pack(fill="x", padx=4, pady=4)

        self._v_eficiencia = _make_entry(frm_bess, 0, "Eficiencia RT:",
                                         DEFAULT_BESS_PARAMS.get("eficiencia_rt", 0.88))
        self._v_dod = _make_entry(frm_bess, 1, "DoD:",
                                  DEFAULT_BESS_PARAMS.get("dod", 0.90))
        self._v_factor_eol = _make_entry(frm_bess, 2, "Factor EOL:",
                                         DEFAULT_BESS_PARAMS.get("factor_eol", 0.80))
        self._v_soc_inicial = _make_entry(frm_bess, 3, "SOC Inicial:",
                                          DEFAULT_BESS_PARAMS.get("soc_inicial", 0.50))
        self._v_soc_min = _make_entry(frm_bess, 4, "SOC Mínimo:",
                                      DEFAULT_BESS_PARAMS.get("soc_min", 0.10))
        self._v_soc_max = _make_entry(frm_bess, 5, "SOC Máximo:",
                                      DEFAULT_BESS_PARAMS.get("soc_max", 0.90))

        ttk.Label(frm_bess, text="Modo:").grid(
            row=6, column=0, sticky="e", padx=4, pady=3)
        self._v_modo = tk.StringVar(value="DEMANDA")
        frm_modo = ttk.Frame(frm_bess)
        frm_modo.grid(row=6, column=1, sticky="w")
        ttk.Radiobutton(frm_modo, text="DEMANDA", variable=self._v_modo,
                        value="DEMANDA").pack(side="left")
        ttk.Radiobutton(frm_modo, text="ENERGÍA", variable=self._v_modo,
                        value="ENERGIA").pack(side="left")

        self._v_carga_punta = tk.BooleanVar(value=False)
        ttk.Checkbutton(frm_bess, text="Permitir carga en punta",
                        variable=self._v_carga_punta).grid(
            row=7, column=0, columnspan=2, sticky="w", padx=4, pady=3)

        # ---- Scenario params ----
        frm_esc = ttk.LabelFrame(left, text="Parámetros de Escenarios")
        frm_esc.pack(fill="x", padx=4, pady=8)

        self._v_red_min = _make_entry(frm_esc, 0, "Reducción mínima %:", 10)
        self._v_red_max = _make_entry(frm_esc, 1, "Reducción máxima %:", 100)
        self._v_paso = _make_entry(frm_esc, 2, "Paso %:", 10)

        # ---- Action button + progress ----
        frm_act = ttk.Frame(left)
        frm_act.pack(fill="x", padx=4, pady=4)
        ttk.Button(frm_act, text="Simular BESS",
                   command=self._simular_bess).pack(pady=4, fill="x")
        self._pb_bess = ttk.Progressbar(frm_act, mode="indeterminate")
        self._pb_bess.pack(fill="x", pady=2)

        # ---- Results Treeview ----
        cols_esc = ("Escenario%", "kW_BESS", "kWh_BESS", "Duración_h",
                    "Factura_Original", "Factura_BESS", "Ahorro_$",
                    "Ahorro_%", "Factible")
        frm_res = ttk.LabelFrame(right, text="Resultados de Escenarios")
        frm_res.pack(fill="both", expand=True, padx=4, pady=4)

        self._tree_escenarios = ttk.Treeview(frm_res, columns=cols_esc,
                                              show="headings", height=22)
        col_widths = [80, 80, 85, 85, 120, 110, 90, 80, 70]
        for c, w in zip(cols_esc, col_widths):
            self._tree_escenarios.heading(c, text=c)
            self._tree_escenarios.column(c, width=w, anchor="center")

        self._tree_escenarios.tag_configure("factible", background="#d5f5e3")
        self._tree_escenarios.tag_configure("no_factible", background="#fadbd8")
        self._tree_escenarios.tag_configure("optimo", background="#fef9e7")

        vsb2 = ttk.Scrollbar(frm_res, orient="vertical",
                              command=self._tree_escenarios.yview)
        hsb2 = ttk.Scrollbar(frm_res, orient="horizontal",
                              command=self._tree_escenarios.xview)
        self._tree_escenarios.configure(yscrollcommand=vsb2.set,
                                        xscrollcommand=hsb2.set)
        self._tree_escenarios.grid(row=0, column=0, sticky="nsew")
        vsb2.grid(row=0, column=1, sticky="ns")
        hsb2.grid(row=1, column=0, sticky="ew")
        frm_res.rowconfigure(0, weight=1)
        frm_res.columnconfigure(0, weight=1)

    # ===================================================================
    # TAB 4: Evaluación Económica
    # ===================================================================

    def _build_tab_economico(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  Evaluación Económica  ")

        left = ttk.Frame(tab)
        left.pack(side="left", fill="y", padx=6, pady=6)
        right = ttk.Frame(tab)
        right.pack(side="left", fill="both", expand=True, padx=6, pady=6)

        # ---- CAPEX / OPEX params ----
        frm_capex = ttk.LabelFrame(left, text="Costos CAPEX / OPEX")
        frm_capex.pack(fill="x", padx=4, pady=4)

        self._v_costo_bat = _make_entry(frm_capex, 0, "Costo batería USD/kWh:",
                                        DEFAULT_ECONOMIC_PARAMS.get("costo_bateria_usd_kwh", 280))
        self._v_costo_pcs = _make_entry(frm_capex, 1, "Costo PCS USD/kW:",
                                        DEFAULT_ECONOMIC_PARAMS.get("costo_pcs_usd_kw", 120))
        self._v_costos_fijos = _make_entry(frm_capex, 2, "Costos fijos USD:",
                                           DEFAULT_ECONOMIC_PARAMS.get("costos_fijos_usd", 5000))
        self._v_tipo_cambio = _make_entry(frm_capex, 3, "Tipo cambio MXN/USD:",
                                          DEFAULT_ECONOMIC_PARAMS.get("tipo_cambio", 17.5))
        self._v_opex = _make_entry(frm_capex, 4, "OPEX anual %:",
                                   DEFAULT_ECONOMIC_PARAMS.get("opex_anual_pct", 2.0))
        self._v_vida_util = _make_entry(frm_capex, 5, "Vida útil años:",
                                        DEFAULT_ECONOMIC_PARAMS.get("vida_util_anios", 15))
        self._v_inflacion = _make_entry(frm_capex, 6, "Inflación tarifa %:",
                                        DEFAULT_ECONOMIC_PARAMS.get("inflacion_tarifa_anual", 6.0))
        self._v_descuento = _make_entry(frm_capex, 7, "Tasa de descuento %:",
                                        DEFAULT_ECONOMIC_PARAMS.get("tasa_descuento", 12.0))
        self._v_degradacion = _make_entry(frm_capex, 8, "Degradación anual %:",
                                          DEFAULT_ECONOMIC_PARAMS.get("degradacion_anual", 2.0))

        # ---- Scenario selector ----
        frm_esc_sel = ttk.LabelFrame(left, text="Escenario a Evaluar")
        frm_esc_sel.pack(fill="x", padx=4, pady=6)

        self._cb_escenario_econ = ttk.Combobox(frm_esc_sel, state="readonly",
                                               width=24)
        self._cb_escenario_econ.pack(padx=6, pady=4)

        ttk.Button(frm_esc_sel, text="Evaluar Económicamente",
                   command=self._evaluar_economico).pack(padx=4, pady=4, fill="x")

        # ---- KPI labels ----
        frm_kpi = ttk.LabelFrame(left, text="Indicadores")
        frm_kpi.pack(fill="x", padx=4, pady=4)

        kpis = [("CAPEX total:", "_lbl_capex"),
                ("Payback (años):", "_lbl_payback"),
                ("VPN (MXN):", "_lbl_vpn"),
                ("TIR (%):", "_lbl_tir"),
                ("LCOE ($/kWh):", "_lbl_lcoe")]
        for i, (lbl, attr) in enumerate(kpis):
            ttk.Label(frm_kpi, text=lbl).grid(row=i, column=0, sticky="e",
                                              padx=4, pady=2)
            lbl_val = ttk.Label(frm_kpi, text="—",
                                foreground=_COLOR_BLUE, font=_FONT_TITLE)
            lbl_val.grid(row=i, column=1, sticky="w", padx=4)
            setattr(self, attr, lbl_val)

        # ---- Recommendation ----
        self._lbl_recomendacion = tk.Label(left, text="",
                                           font=("Segoe UI", 10, "bold"),
                                           wraplength=260, justify="center",
                                           relief="groove", padx=8, pady=6)
        self._lbl_recomendacion.pack(fill="x", padx=4, pady=6)

        # ---- Cash flow Treeview ----
        cols_cf = ("Año", "Ahorro_bruto", "OPEX", "Flujo_neto",
                   "Flujo_acumulado")
        frm_cf = ttk.LabelFrame(right, text="Flujo de Caja")
        frm_cf.pack(fill="both", expand=True, padx=4, pady=4)

        self._tree_flujo = ttk.Treeview(frm_cf, columns=cols_cf,
                                        show="headings", height=22)
        for c in cols_cf:
            self._tree_flujo.heading(c, text=c)
            self._tree_flujo.column(c, width=120, anchor="center")

        vsb3 = ttk.Scrollbar(frm_cf, orient="vertical",
                              command=self._tree_flujo.yview)
        self._tree_flujo.configure(yscrollcommand=vsb3.set)
        self._tree_flujo.grid(row=0, column=0, sticky="nsew")
        vsb3.grid(row=0, column=1, sticky="ns")
        frm_cf.rowconfigure(0, weight=1)
        frm_cf.columnconfigure(0, weight=1)

    # ===================================================================
    # TAB 5: Reportes
    # ===================================================================

    def _build_tab_reportes(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  Reportes  ")

        frm_btns = ttk.LabelFrame(tab, text="Acciones")
        frm_btns.pack(fill="x", padx=12, pady=8)

        ttk.Button(frm_btns, text="Generar Reporte Excel Completo",
                   command=self._generar_reporte_excel).pack(
            side="left", padx=6, pady=6)
        ttk.Button(frm_btns, text="Exportar Perfil BESS (CSV)",
                   command=self._exportar_perfil_bess).pack(
            side="left", padx=6, pady=6)
        ttk.Button(frm_btns, text="Ver Gráficas",
                   command=self._abrir_graficas_bess).pack(
            side="left", padx=6, pady=6)

        self._pb_reportes = ttk.Progressbar(tab, mode="indeterminate")
        self._pb_reportes.pack(fill="x", padx=12, pady=2)

        frm_log = ttk.LabelFrame(tab, text="Log de Generación")
        frm_log.pack(fill="both", expand=True, padx=12, pady=6)

        self._txt_log = tk.Text(frm_log, height=20, font=_FONT_MONO,
                                bg="#1e1e2e", fg="#cdd6f4",
                                insertbackground="white", wrap="word")
        sb4 = ttk.Scrollbar(frm_log, command=self._txt_log.yview)
        self._txt_log.configure(yscrollcommand=sb4.set)
        self._txt_log.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        sb4.pack(side="right", fill="y")

    # ==================================================================
    # Tab 1 – actions
    # ==================================================================

    def _seleccionar_archivo(self):
        ruta = filedialog.askopenfilename(
            title="Seleccionar perfil CSV",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if ruta:
            self._ruta_csv = ruta
            self._lbl_archivo.config(text=ruta, foreground="black")

    def _cargar_validar(self):
        ruta = getattr(self, "_ruta_csv", None)
        if not ruta:
            self._mostrar_error("Primero seleccione un archivo CSV.")
            return
        if CargadorPerfil is None:
            self._mostrar_error("Módulo CargadorPerfil no disponible.")
            return

        def _run():
            try:
                cargador = CargadorPerfil()
                df = cargador.cargar_csv(ruta)
                empresas = cargador.detectar_empresas(df)
                ts_col = None
                for hint in ("Timestamp", "timestamp", "Fecha", "fecha"):
                    if hint in df.columns:
                        ts_col = hint
                        break
                if ts_col is None:
                    # first non-numeric col
                    for c in df.columns:
                        if c not in empresas:
                            ts_col = c
                            break
                resultado = cargador.validar_perfil(df, ts_col)
                df_norm = cargador.normalizar(df, ts_col)

                # Classify periods
                tarifa = self._cb_tarifa.get()
                region = int(self._cb_region.get())
                division = self._cb_division.get()

                if CFETariffClassifier is not None:
                    clf = CFETariffClassifier(tarifa=tarifa, region=region,
                                             division=division)
                    # Use Timestamp_ajustado if available else ts_col
                    ts_for_clf = "Timestamp_ajustado" if "Timestamp_ajustado" in df_norm.columns else ts_col
                    df_cls = clf.clasificar_dataframe(df_norm, col_timestamp=ts_for_clf)
                else:
                    df_cls = df_norm

                self.df_perfil = df
                self.df_normalizado = df_norm
                self.df_clasificado = df_cls
                self.col_timestamp = ts_col

                # Update company dropdown
                self.root.after(0, lambda: self._actualizar_empresas(empresas))

                # Build validation message
                lines = []
                lines.append("=" * 50)
                lines.append("RESULTADO DE VALIDACIÓN")
                lines.append("=" * 50)
                lines.append(f"Válido: {'SÍ ✓' if resultado['valido'] else 'NO ✗'}")
                lines.append(f"Registros: {resultado['n_registros']:,}")
                lines.append(f"Período: {resultado['periodo_inicio']} → {resultado['periodo_fin']}")
                lines.append(f"Intervalo: {resultado['intervalo_minutos']} min")
                lines.append(f"Meses completos: {resultado['meses_completos']}")
                lines.append(f"% Vacíos: {resultado['pct_vacios']}")
                lines.append(f"Empresas detectadas: {resultado['empresas']}")

                if resultado["errores"]:
                    lines.append("\nERRORES:")
                    for e in resultado["errores"]:
                        lines.append(f"  ✗ {e}")
                if resultado["advertencias"]:
                    lines.append("\nADVERTENCIAS:")
                    for w in resultado["advertencias"]:
                        lines.append(f"  ⚠ {w}")

                lines.append("\n" + "=" * 50)
                lines.append("Perfil normalizado y clasificado exitosamente.")

                msg = "\n".join(lines)
                self.root.after(0, lambda: self._actualizar_texto(
                    self._txt_validacion, msg))
                self.root.after(0, lambda: self._log_reportes(
                    "Perfil cargado y validado.\n"))

            except Exception as exc:
                tb = traceback.format_exc()
                self.root.after(0, lambda: self._mostrar_error(
                    f"Error al cargar: {exc}"))
                self.root.after(0, lambda: self._actualizar_texto(
                    self._txt_validacion, f"ERROR:\n{tb}"))

        threading.Thread(target=_run, daemon=True).start()

    def _actualizar_empresas(self, empresas):
        self._cb_empresa.configure(state="readonly", values=empresas)
        if empresas:
            self._cb_empresa.set(empresas[0])
            self.col_empresa = empresas[0]
        self._cb_empresa.bind("<<ComboboxSelected>>",
                              lambda e: setattr(self, "col_empresa",
                                               self._cb_empresa.get()))

    # ==================================================================
    # Tab 2 – Factura Original
    # ==================================================================

    def _calcular_factura_original(self):
        if self.df_clasificado is None:
            self._mostrar_error("Primero cargue y valide un perfil.")
            return
        if CalculadorFacturacion is None:
            self._mostrar_error("Módulo CalculadorFacturacion no disponible.")
            return

        col_empresa = getattr(self, "col_empresa", None)
        if not col_empresa:
            self._mostrar_error("Seleccione la columna de empresa.")
            return

        def _run():
            try:
                tarifa = self._cb_tarifa.get()
                region = int(self._cb_region.get())
                division = self._cb_division.get()

                calc = CalculadorFacturacion(tarifa=tarifa, region=region,
                                            division=division)
                ts_col = ("Timestamp_ajustado"
                          if "Timestamp_ajustado" in self.df_clasificado.columns
                          else self.col_timestamp)
                df_fact = calc.calcular_factura_anual(
                    self.df_clasificado,
                    col_kwh=col_empresa,
                    col_timestamp=ts_col,
                )
                self.factura_original = df_fact
                self.root.after(0, lambda: self._mostrar_tabla_factura(df_fact))
                self.root.after(0, lambda: self._log_reportes(
                    "Factura original calculada.\n"))
            except Exception as exc:
                tb = traceback.format_exc()
                self.root.after(0, lambda: self._mostrar_error(
                    f"Error al calcular factura: {exc}\n\n{tb}"))

        threading.Thread(target=_run, daemon=True).start()

    def _mostrar_tabla_factura(self, df_fact):
        # Clear
        for item in self._tree_factura.get_children():
            self._tree_factura.delete(item)

        import calendar
        month_names = {i: calendar.month_abbr[i] for i in range(1, 13)}

        for _, row in df_fact.iterrows():
            mes_str = f"{month_names.get(int(row['mes']), row['mes'])}/{int(row['anio'])}"
            values = (
                mes_str,
                f"{row['kwh_base']:,.0f}",
                f"{row['kwh_intermedio']:,.0f}",
                f"{row['kwh_punta']:,.0f}",
                f"{row['kw_maximo']:,.1f}",
                f"{row['kw_punta']:,.1f}",
                f"${row['subtotal']:,.2f}",
                f"${row['iva']:,.2f}",
                f"${row['total']:,.2f}",
            )
            self._tree_factura.insert("", "end", values=values)

        total_anual = df_fact["total"].sum()
        kwh_total = df_fact["kwh_total"].sum() if "kwh_total" in df_fact else 1
        precio_medio = total_anual / kwh_total if kwh_total > 0 else 0

        self._lbl_total_anual.config(text=f"${total_anual:,.2f} MXN")
        self._lbl_precio_medio.config(text=f"${precio_medio:.4f}/kWh")

    def _exportar_factura_excel(self):
        if self.factura_original is None:
            self._mostrar_error("Primero calcule la factura original.")
            return
        ruta = filedialog.asksaveasfilename(
            defaultextension=".xlsx",
            filetypes=[("Excel", "*.xlsx")],
            title="Guardar factura como...",
        )
        if ruta:
            try:
                self.factura_original.to_excel(ruta, index=False)
                self._mostrar_info(f"Factura exportada a:\n{ruta}")
                self._log_reportes(f"Factura exportada: {ruta}\n")
            except Exception as exc:
                self._mostrar_error(f"Error al exportar: {exc}")

    # ==================================================================
    # Tab 3 – Simulación BESS
    # ==================================================================

    def _simular_bess(self):
        if self.df_clasificado is None:
            self._mostrar_error("Primero cargue y valide un perfil.")
            return
        if MotorEscenarios is None:
            self._mostrar_error("Módulo MotorEscenarios no disponible.")
            return
        col_empresa = getattr(self, "col_empresa", None)
        if not col_empresa:
            self._mostrar_error("Seleccione la columna de empresa.")
            return

        def _run():
            self.root.after(0, self._pb_bess.start)
            try:
                tarifa = self._cb_tarifa.get()
                region = int(self._cb_region.get())
                division = self._cb_division.get()
                modo = self._v_modo.get()

                red_min = float(self._v_red_min.get()) / 100.0
                red_max = float(self._v_red_max.get()) / 100.0
                paso = float(self._v_paso.get()) / 100.0

                params_bess = {
                    "eficiencia_rt": float(self._v_eficiencia.get()),
                    "dod": float(self._v_dod.get()),
                    "factor_eol": float(self._v_factor_eol.get()),
                    "soc_inicial": float(self._v_soc_inicial.get()),
                    "soc_min": float(self._v_soc_min.get()),
                    "soc_max": float(self._v_soc_max.get()),
                    "permitir_carga_punta": self._v_carga_punta.get(),
                }

                motor = MotorEscenarios(
                    tarifa=tarifa,
                    region=region,
                    division=division,
                    modo=modo,
                    paso_pct=paso,
                    params_bess=params_bess,
                )

                # Use Anio_Mes column that data_loader creates
                col_mes = "Anio_Mes" if "Anio_Mes" in self.df_clasificado.columns else "Año_Mes"
                if col_mes not in self.df_clasificado.columns:
                    # Try to create it
                    ts_col = ("Timestamp_ajustado"
                              if "Timestamp_ajustado" in self.df_clasificado.columns
                              else self.col_timestamp)
                    self.df_clasificado["Anio_Mes"] = (
                        self.df_clasificado[ts_col].dt.strftime("%Y-%m")
                    )
                    col_mes = "Anio_Mes"

                df_esc = motor.ejecutar_escenarios(
                    self.df_clasificado,
                    col_kwh=col_empresa,
                    empresa=col_empresa,
                    col_mes=col_mes,
                )
                self.df_escenarios = df_esc
                df_res = motor.resumen_escenarios(df_esc)
                self.df_resumen_escenarios = df_res

                self.root.after(0, lambda: self._mostrar_tabla_escenarios(df_res))
                self.root.after(0, lambda: self._actualizar_escenarios_economico(df_res))
                self.root.after(0, lambda: self._log_reportes(
                    f"Simulación BESS completada: {len(df_res)} escenarios.\n"))

            except Exception as exc:
                tb = traceback.format_exc()
                self.root.after(0, lambda: self._mostrar_error(
                    f"Error en simulación BESS: {exc}\n\n{tb}"))
            finally:
                self.root.after(0, self._pb_bess.stop)

        threading.Thread(target=_run, daemon=True).start()

    def _mostrar_tabla_escenarios(self, df_res):
        for item in self._tree_escenarios.get_children():
            self._tree_escenarios.delete(item)

        if df_res is None or df_res.empty:
            return

        # Find best scenario (max ahorro_bruto)
        idx_best = df_res["ahorro_bruto"].idxmax() if "ahorro_bruto" in df_res.columns else -1

        for idx, row in df_res.iterrows():
            factible = bool(row.get("meses_factibles", 0) > 0)
            pct = float(row.get("escenario_pct", 0)) * 100

            kw_bess = row.get("kw_punta_neto_max", row.get("kw_bess_descarga", 0))
            kwh_bess = row.get("kwh_nominal_bess", 0)
            dur = row.get("duracion_h", 0)
            fact_orig = row.get("factura_original", 0)
            fact_bess = row.get("factura_con_bess", 0)
            ahorro = row.get("ahorro_bruto", 0)
            ahorro_pct = row.get("ahorro_porcentual_promedio", 0) * 100

            values = (
                f"{pct:.0f}%",
                f"{kw_bess:,.1f}",
                f"{kwh_bess:,.1f}",
                f"{dur:.2f}",
                f"${fact_orig:,.0f}",
                f"${fact_bess:,.0f}",
                f"${ahorro:,.0f}",
                f"{ahorro_pct:.1f}%",
                "Sí" if factible else "No",
            )
            if idx == idx_best:
                tag = "optimo"
            elif factible:
                tag = "factible"
            else:
                tag = "no_factible"

            self._tree_escenarios.insert("", "end", values=values, tags=(tag,))

    def _actualizar_escenarios_economico(self, df_res):
        if df_res is None or df_res.empty:
            return
        opciones = [f"{float(r['escenario_pct'])*100:.0f}%"
                    for _, r in df_res.iterrows()]
        self._cb_escenario_econ.configure(values=opciones)
        if opciones:
            self._cb_escenario_econ.set(opciones[0])

    # ==================================================================
    # Tab 4 – Evaluación Económica
    # ==================================================================

    def _evaluar_economico(self):
        if self.df_resumen_escenarios is None or self.df_resumen_escenarios.empty:
            self._mostrar_error("Primero ejecute la simulación BESS.")
            return
        if MotorEconomico is None:
            self._mostrar_error("Módulo MotorEconomico no disponible.")
            return

        esc_str = self._cb_escenario_econ.get()
        if not esc_str:
            self._mostrar_error("Seleccione un escenario.")
            return

        def _run():
            try:
                pct_val = float(esc_str.replace("%", "").strip()) / 100.0
                df_res = self.df_resumen_escenarios
                row = df_res[abs(df_res["escenario_pct"] - pct_val) < 1e-4]
                if row.empty:
                    self.root.after(0, lambda: self._mostrar_error(
                        f"Escenario {esc_str} no encontrado."))
                    return
                row = row.iloc[0]

                opex_pct = float(self._v_opex.get()) / 100.0
                inflacion = float(self._v_inflacion.get()) / 100.0
                descuento = float(self._v_descuento.get()) / 100.0
                degradacion = float(self._v_degradacion.get()) / 100.0

                motor_econ = MotorEconomico(
                    costo_bateria_usd_kwh=float(self._v_costo_bat.get()),
                    costo_pcs_usd_kw=float(self._v_costo_pcs.get()),
                    costos_fijos_usd=float(self._v_costos_fijos.get()),
                    tipo_cambio=float(self._v_tipo_cambio.get()),
                    opex_anual_pct=opex_pct,
                    inflacion_tarifa_anual=inflacion,
                    tasa_descuento=descuento,
                    vida_util_anios=int(self._v_vida_util.get()),
                    degradacion_anual=degradacion,
                )

                e_nominal = float(row.get("kwh_nominal_bess", 100))
                p_kw = float(row.get("kw_punta_original_max", 50))
                ahorro_mensual = float(row.get("ahorro_bruto", 0)) / max(
                    int(row.get("meses_totales", 12)), 1)
                kwh_mes = float(row.get("kwh_descargados", 0)) / max(
                    int(row.get("meses_totales", 12)), 1)

                if e_nominal <= 0 or p_kw <= 0:
                    self.root.after(0, lambda: self._mostrar_error(
                        "Capacidad BESS o potencia cero. Verifique el escenario."))
                    return

                resultado = motor_econ.evaluar_escenario(
                    e_nominal_kwh=e_nominal,
                    p_kw=p_kw,
                    ahorro_mensual_mxn=ahorro_mensual,
                    e_mensual_kwh=kwh_mes if kwh_mes > 0 else 1.0,
                )
                self.resultado_economico = resultado
                self.root.after(0, lambda: self._mostrar_resultado_economico(resultado))
                self.root.after(0, lambda: self._log_reportes(
                    f"Evaluación económica: escenario {esc_str}\n"))

            except Exception as exc:
                tb = traceback.format_exc()
                self.root.after(0, lambda: self._mostrar_error(
                    f"Error en evaluación económica: {exc}\n\n{tb}"))

        threading.Thread(target=_run, daemon=True).start()

    def _mostrar_resultado_economico(self, resultado):
        capex = resultado["capex"]
        self._lbl_capex.config(text=f"${capex['capex_total_mxn']:,.0f} MXN "
                                    f"(${capex['capex_total_usd']:,.0f} USD)")

        payback = resultado["payback_anios"]
        pb_str = f"{payback:.1f}" if payback != float("inf") else "∞"
        self._lbl_payback.config(text=pb_str)
        self._lbl_vpn.config(text=f"${resultado['vpn_mxn']:,.2f}")
        tir = resultado["tir_pct"]
        import math
        tir_str = f"{tir:.1f}%" if not (isinstance(tir, float) and math.isnan(tir)) else "N/D"
        self._lbl_tir.config(text=tir_str)
        self._lbl_lcoe.config(text=f"${resultado['lcoe_storage_mxn_kwh']:.4f}")

        viable = resultado["viable"]
        if viable:
            self._lbl_recomendacion.config(
                text="PROYECTO VIABLE\nInversión recomendada",
                bg=_COLOR_GREEN, fg="white",
            )
        else:
            self._lbl_recomendacion.config(
                text="PROYECTO NO VIABLE\nRevisar parámetros o escenario",
                bg=_COLOR_RED, fg="white",
            )

        # Fill cash flow table
        for item in self._tree_flujo.get_children():
            self._tree_flujo.delete(item)

        df_cf = resultado["flujo_caja"]
        for _, row in df_cf.iterrows():
            values = (
                int(row["anio"]),
                f"${row['ahorro_bruto']:,.0f}",
                f"${row['opex']:,.0f}",
                f"${row['flujo_neto']:,.0f}",
                f"${row['flujo_acumulado']:,.0f}",
            )
            tag = "pos" if row["flujo_acumulado"] >= 0 else "neg"
            self._tree_flujo.insert("", "end", values=values, tags=(tag,))

        self._tree_flujo.tag_configure("pos", foreground=_COLOR_GREEN)
        self._tree_flujo.tag_configure("neg", foreground=_COLOR_RED)

    # ==================================================================
    # Tab 5 – Reportes
    # ==================================================================

    def _generar_reporte_excel(self):
        if self.factura_original is None and self.df_resumen_escenarios is None:
            self._mostrar_error("No hay datos para exportar. "
                                "Calcule la factura y/o la simulación BESS.")
            return

        ruta = filedialog.asksaveasfilename(
            defaultextension=".xlsx",
            filetypes=[("Excel", "*.xlsx")],
            title="Guardar reporte como...",
        )
        if not ruta:
            return

        def _run():
            self.root.after(0, self._pb_reportes.start)
            try:
                with pd.ExcelWriter(ruta, engine="openpyxl") as writer:
                    if self.factura_original is not None:
                        self.factura_original.to_excel(
                            writer, sheet_name="Factura_Original", index=False)
                    if self.df_resumen_escenarios is not None:
                        self.df_resumen_escenarios.to_excel(
                            writer, sheet_name="Resumen_Escenarios", index=False)
                    if self.df_escenarios is not None:
                        self.df_escenarios.to_excel(
                            writer, sheet_name="Detalle_Escenarios", index=False)
                    if self.resultado_economico is not None:
                        self.resultado_economico["flujo_caja"].to_excel(
                            writer, sheet_name="Flujo_Caja", index=False)

                msg = f"Reporte exportado a:\n{ruta}"
                self.root.after(0, lambda: self._mostrar_info(msg))
                self.root.after(0, lambda: self._log_reportes(
                    f"Reporte Excel generado: {ruta}\n"))
            except Exception as exc:
                self.root.after(0, lambda: self._mostrar_error(
                    f"Error al generar reporte: {exc}"))
            finally:
                self.root.after(0, self._pb_reportes.stop)

        threading.Thread(target=_run, daemon=True).start()

    def _exportar_perfil_bess(self):
        if self.df_clasificado is None:
            self._mostrar_error("No hay perfil BESS disponible.")
            return

        ruta = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            title="Guardar perfil BESS como...",
        )
        if ruta:
            try:
                self.df_clasificado.to_csv(ruta, index=False)
                self._mostrar_info(f"Perfil exportado a:\n{ruta}")
                self._log_reportes(f"Perfil BESS exportado: {ruta}\n")
            except Exception as exc:
                self._mostrar_error(f"Error al exportar: {exc}")

    # ==================================================================
    # Matplotlib charts
    # ==================================================================

    def _abrir_grafica_perfil(self):
        """Open a matplotlib window showing the original consumption profile."""
        if not _HAS_MATPLOTLIB:
            self._mostrar_error("matplotlib no está instalado.")
            return
        if self.df_clasificado is None:
            self._mostrar_error("Primero cargue un perfil.")
            return

        col_empresa = getattr(self, "col_empresa", None)
        if not col_empresa or col_empresa not in self.df_clasificado.columns:
            self._mostrar_error("Seleccione la columna de empresa.")
            return

        try:
            df = self.df_clasificado.copy()
            ts_col = ("Timestamp_ajustado"
                      if "Timestamp_ajustado" in df.columns
                      else self.col_timestamp)
            ts = pd.to_datetime(df[ts_col])
            vals = df[col_empresa].values

            win = tk.Toplevel(self.root)
            win.title("Perfil de Consumo")
            win.geometry("1000x600")

            fig, axes = plt.subplots(2, 1, figsize=(12, 7), sharex=True)

            # ---- Top: raw profile with period colouring ----
            ax1 = axes[0]
            ax1.plot(ts, vals, linewidth=0.6, color="#2980b9", alpha=0.8,
                     label="kWh por intervalo")

            # Color bands for periods
            if "Periodo_Tarifario" in df.columns:
                period_colors = {
                    "BASE": "#aed6f1",
                    "INTERMEDIO": "#a9dfbf",
                    "PUNTA": "#f1948a",
                    "SEMIPUNTA": "#f9e79f",
                }
                period_col = df["Periodo_Tarifario"].values
                for i in range(len(ts)):
                    p = period_col[i] if i < len(period_col) else "BASE"
                    c = period_colors.get(p, "#cccccc")
                    ax1.axvspan(ts.iloc[i], ts.iloc[min(i + 1, len(ts) - 1)],
                                alpha=0.12, color=c, linewidth=0)

            ax1.set_ylabel("kWh / intervalo")
            ax1.set_title(f"Perfil de Consumo – {col_empresa}")
            ax1.legend(loc="upper right", fontsize=8)
            ax1.grid(True, alpha=0.3)

            # ---- Bottom: rolling 15-min demand ----
            ax2 = axes[1]
            rolling_kw = vals * 12  # kWh × (12 intervals/h) ≈ kW
            window = 3  # 15-min rolling
            rolling_kw_smooth = pd.Series(rolling_kw).rolling(window, min_periods=1).mean()
            ax2.plot(ts, rolling_kw_smooth, linewidth=0.8, color="#e74c3c",
                     label="Demanda rolada 15 min (kW)")
            ax2.set_xlabel("Fecha")
            ax2.set_ylabel("kW")
            ax2.legend(loc="upper right", fontsize=8)
            ax2.grid(True, alpha=0.3)

            plt.tight_layout()

            canvas = FigureCanvasTkAgg(fig, master=win)
            canvas.draw()
            canvas.get_tk_widget().pack(fill="both", expand=True)

            def _on_close():
                plt.close(fig)
                win.destroy()

            win.protocol("WM_DELETE_WINDOW", _on_close)

        except Exception as exc:
            self._mostrar_error(f"Error al generar gráfica: {exc}")

    def _abrir_graficas_bess(self):
        """Open a 2×2 matplotlib window with BESS analysis charts."""
        if not _HAS_MATPLOTLIB:
            self._mostrar_error("matplotlib no está instalado.")
            return
        if self.df_resumen_escenarios is None:
            self._mostrar_error("Primero ejecute la simulación BESS.")
            return

        try:
            df_res = self.df_resumen_escenarios
            col_empresa = getattr(self, "col_empresa", None)

            win = tk.Toplevel(self.root)
            win.title("Gráficas BESS")
            win.geometry("1100x780")

            fig, axes = plt.subplots(2, 2, figsize=(13, 9))
            fig.suptitle("Análisis de Escenarios BESS", fontsize=13, fontweight="bold")

            escenarios_pct = df_res["escenario_pct"].values * 100

            # ---- 1: Perfil original vs. mejor escenario ----
            ax1 = axes[0][0]
            if self.df_clasificado is not None and col_empresa:
                ts_col = ("Timestamp_ajustado"
                          if "Timestamp_ajustado" in self.df_clasificado.columns
                          else self.col_timestamp)
                ts = pd.to_datetime(self.df_clasificado[ts_col])
                vals = self.df_clasificado[col_empresa].values
                # Downsample for performance
                step = max(1, len(ts) // 2000)
                ax1.plot(ts[::step], vals[::step], linewidth=0.6,
                         color="#2980b9", alpha=0.7, label="Original")
                ax1.set_title("Perfil de Consumo Original")
                ax1.set_ylabel("kWh / intervalo")
                ax1.legend(fontsize=7)
                ax1.grid(True, alpha=0.3)
                ax1.tick_params(axis="x", rotation=30, labelsize=7)
            else:
                ax1.text(0.5, 0.5, "Sin datos de perfil", ha="center", va="center")

            # ---- 2: Savings by scenario ----
            ax2 = axes[0][1]
            ahorros = df_res["ahorro_bruto"].values / 1000  # kMXN
            colors = [_COLOR_GREEN if r > 0 else _COLOR_RED for r in ahorros]
            ax2.bar(escenarios_pct, ahorros, color=colors, alpha=0.8, edgecolor="white")
            ax2.set_title("Ahorro Anual por Escenario")
            ax2.set_xlabel("Reducción (%)")
            ax2.set_ylabel("Ahorro (k MXN)")
            ax2.grid(True, alpha=0.3, axis="y")
            ax2.axhline(0, color="black", linewidth=0.8)

            # ---- 3: BESS kWh by scenario ----
            ax3 = axes[1][0]
            kwh_bess = df_res["kwh_nominal_bess"].values if "kwh_nominal_bess" in df_res.columns else df_res["kwh_descargados"].values
            ax3.plot(escenarios_pct, kwh_bess, "o-", color="#8e44ad", linewidth=1.5,
                     markersize=5)
            ax3.set_title("Capacidad BESS Requerida")
            ax3.set_xlabel("Reducción (%)")
            ax3.set_ylabel("kWh nominal")
            ax3.grid(True, alpha=0.3)

            # ---- 4: Ahorro % by scenario ----
            ax4 = axes[1][1]
            ahorro_pct = df_res["ahorro_porcentual_promedio"].values * 100 \
                if "ahorro_porcentual_promedio" in df_res.columns \
                else df_res.get("ahorro_porcentual", pd.Series(0)).values
            ax4.plot(escenarios_pct, ahorro_pct, "s-", color="#e67e22",
                     linewidth=1.5, markersize=5)
            ax4.set_title("Ahorro Porcentual por Escenario")
            ax4.set_xlabel("Reducción (%)")
            ax4.set_ylabel("Ahorro (%)")
            ax4.grid(True, alpha=0.3)

            plt.tight_layout()

            canvas = FigureCanvasTkAgg(fig, master=win)
            canvas.draw()
            canvas.get_tk_widget().pack(fill="both", expand=True)

            def _on_close():
                plt.close(fig)
                win.destroy()

            win.protocol("WM_DELETE_WINDOW", _on_close)

        except Exception as exc:
            tb = traceback.format_exc()
            self._mostrar_error(f"Error al generar gráficas: {exc}\n\n{tb}")

    # ==================================================================
    # Helper methods
    # ==================================================================

    def _ejecutar_en_hilo(self, func):
        """Run *func* in a daemon thread."""
        threading.Thread(target=func, daemon=True).start()

    def _mostrar_error(self, msg: str):
        messagebox.showerror("Error", msg, parent=self.root)

    def _mostrar_info(self, msg: str):
        messagebox.showinfo("Información", msg, parent=self.root)

    def _actualizar_texto(self, widget: tk.Text, texto: str):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", texto)
        widget.see("end")
        widget.configure(state="disabled")

    def _log_reportes(self, msg: str):
        self._txt_log.configure(state="normal")
        self._txt_log.insert("end", msg)
        self._txt_log.see("end")
        self._txt_log.configure(state="disabled")


# ===========================================================================
# Entry point
# ===========================================================================

def main():
    # Diagnose Tkinter availability before creating root window
    try:
        import tkinter as _tk_test
        _tk_test.Tk().destroy()
    except Exception as e:
        msg = (
            f"No se pudo iniciar la interfaz gráfica (Tkinter).\n\n"
            f"Error: {e}\n\n"
            "Soluciones en Windows:\n"
            "  1. Reinstalar Python desde python.org marcando la opción\n"
            "     'tcl/tk and IDLE' durante la instalación.\n"
            "  2. O instalar con: py -m pip install tk\n\n"
            "Alternativa — usar la línea de comandos:\n"
            "  python main.py ejemplo --dias 30 --empresa MiEmpresa\n"
            "  python main.py simular --perfil datos.csv --empresa Col1\n"
            "  python main.py facturar --perfil datos.csv --empresa Col1"
        )
        print(msg)
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, msg, "BESS-CFE Simulator - Error de inicio", 0x10)
        except Exception:
            pass
        sys.exit(1)

    # Check for missing Python dependencies
    if _missing_deps:
        print(f"[AVISO] Dependencias faltantes: {', '.join(_missing_deps)}")
        print(f"Instalar con: pip install {' '.join(_missing_deps)}")

    root = tk.Tk()

    # Windows DPI awareness for crisp rendering
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    # Apply a clean theme
    style = ttk.Style(root)
    for theme in ("vista", "winnative", "clam", "alt", "default"):
        if theme in style.theme_names():
            style.theme_use(theme)
            break

    app = AplicacionBESSCFE(root)
    root.mainloop()


if __name__ == "__main__":
    main()
