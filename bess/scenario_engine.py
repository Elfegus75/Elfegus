"""
scenario_engine.py
==================
BESS scenario sweep engine for CFE tariff optimisation.

Runs BESS simulations for all demand-reduction scenarios from 10 % to 100 %
(in configurable steps), calculates the resulting CFE bill for each scenario,
and compares it against the original (no-BESS) baseline to produce a
per-scenario, per-month comparison table.

Typical usage
-------------
::

    from bess.scenario_engine import MotorEscenarios

    motor = MotorEscenarios(tarifa='GDMTH', region=1, division='NORTE')
    df_escenarios = motor.ejecutar_escenarios(df_classified, col_kwh='kWh')
    df_resumen    = motor.resumen_escenarios(df_escenarios)
    optimo        = motor.escenario_optimo(df_escenarios)
"""

from __future__ import annotations

import sys
import os
import warnings
from typing import Optional

import pandas as pd
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bess.bess_dispatch import SimuladorBESS
from facthor.cfe_billing import CalculadorFacturacion
from facthor.cfe_periods import CFETariffClassifier
from facthor.cfe_demand import MotorDemanda


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_VALID_MODOS = {"DEMANDA", "ENERGIA"}
_COL_MES_DEFAULT = "Anio_Mes"
_COL_PERIODO_DEFAULT = "Periodo_Tarifario"

# Column names produced by SimuladorBESS.simular_peak_shaving_demanda /
# simular_reduccion_energia_punta
_COL_KWH_NETO = "kWh_neto"
_COL_KWH_CARGA = "kWh_carga_BESS"
_COL_KWH_DESCARGA = "kWh_descarga_BESS"
_COL_KW_ROLADA_NETA = "kW_rolada_neta"


class MotorEscenarios:
    """
    Runs BESS simulations for all scenarios from 10 % to 100 % reduction.

    Integrates :class:`SimuladorBESS` with :class:`CalculadorFacturacion` to
    produce a comparison table with one row per (scenario, month).

    Parameters
    ----------
    tarifa : str
        CFE tariff key: ``'GDMTH'``, ``'DIST'``, or ``'DIT'``.
    region : int
        CFE region (1, 2, or 3).
    division : str
        CFE division name (informational, forwarded to billing calculator).
    modo : str
        Dispatch mode:
        ``'DEMANDA'`` – demand shaving via
        :meth:`SimuladorBESS.simular_peak_shaving_demanda`;
        ``'ENERGIA'`` – energy shifting via
        :meth:`SimuladorBESS.simular_reduccion_energia_punta`.
    paso_pct : float
        Step size for scenario sweep (0 < paso_pct ≤ 1).  E.g. ``0.10``
        produces 10 %, 20 %, …, 100 % scenarios.
    params_bess : dict or None
        Extra keyword arguments forwarded to :class:`SimuladorBESS`
        (e.g. ``eficiencia_rt``, ``dod``, ``factor_eol``,
        ``p_descarga_maxima_kw``, ``p_carga_maxima_kw``).
    """

    def __init__(
        self,
        tarifa: str = "GDMTH",
        region: int = 1,
        division: str = "NORTE",
        modo: str = "DEMANDA",
        paso_pct: float = 0.10,
        params_bess: Optional[dict] = None,
    ) -> None:
        self.tarifa = tarifa.upper().strip()
        self.region = int(region)
        self.division = division.upper().strip()
        self.modo = modo.upper().strip()
        self.paso_pct = float(paso_pct)

        if self.modo not in _VALID_MODOS:
            raise ValueError(
                f"modo debe ser 'DEMANDA' o 'ENERGIA', recibido: {modo!r}"
            )
        if not (0.0 < self.paso_pct <= 1.0):
            raise ValueError(
                f"paso_pct debe estar en (0, 1], recibido: {paso_pct}"
            )

        self._params_bess: dict = dict(params_bess) if params_bess else {}

        self._calculador = CalculadorFacturacion(
            tarifa=self.tarifa,
            region=self.region,
            division=self.division,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def ejecutar_escenarios(
        self,
        df: pd.DataFrame,
        col_kwh: str,
        empresa: str = "Empresa",
        col_mes: str = _COL_MES_DEFAULT,
        col_periodo: str = _COL_PERIODO_DEFAULT,
    ) -> pd.DataFrame:
        """
        Run the full scenario sweep and return a per-(scenario, month) table.

        For each scenario percentage (10 %, 20 %, …, 100 %):

        1. Build a :class:`SimuladorBESS` instance with the current
           ``params_bess`` configuration.
        2. Run the simulation on the complete classified profile.
        3. Re-calculate the CFE bill on the modified (net) profile.
        4. Compare vs. the original (no-BESS) baseline bill.
        5. Collect BESS sizing from
           :meth:`SimuladorBESS.calcular_dimensionamiento`.

        Parameters
        ----------
        df : pd.DataFrame
            5-minute interval profile, already classified.  Must contain at
            least ``col_kwh``, ``col_periodo``, and ``col_mes``.
            A datetime column (``'Timestamp'``, ``'Timestamp_ajustado'``, etc.)
            is required for billing; if absent, one is synthesised from
            ``col_mes`` (format ``'YYYY-MM'`` or ``'ANIO-MES'``).
        col_kwh : str
            Column with kWh per 5-minute interval.
        empresa : str
            Company / site label written into every output row.
        col_mes : str
            Column containing the month key (default ``'Año_Mes'``).
        col_periodo : str
            Column with tariff-period labels (default ``'Periodo_Tarifario'``).

        Returns
        -------
        pd.DataFrame with columns:

        ``escenario_pct, empresa, mes, anio, tarifa, region,
        kwh_punta_original, kwh_punta_neto,
        kw_punta_original, kw_punta_neto, kw_objetivo,
        kw_bess_descarga, kw_bess_carga,
        kwh_descargados, kwh_cargados, kwh_nominal_bess,
        duracion_h, factura_original, factura_con_bess,
        ahorro_bruto, ahorro_porcentual, factible, motivo_no_factible``
        """
        # ---- Input validation ----
        for col in (col_kwh, col_mes, col_periodo):
            if col not in df.columns:
                raise KeyError(
                    f"Columna requerida '{col}' no encontrada. "
                    f"Columnas disponibles: {list(df.columns)}"
                )

        df = df.copy()

        # Ensure a timestamp column exists for billing
        col_ts = self._detectar_col_timestamp(df, col_mes)

        # ---- Baseline billing (no BESS) ----
        df_fact_orig = self._calculador.calcular_factura_anual(
            df,
            col_kwh=col_kwh,
            col_timestamp=col_ts,
            col_periodo=col_periodo,
        )

        # Build (anio, mes) → value lookup maps
        fact_orig_map: dict[tuple, float] = {
            (int(r["anio"]), int(r["mes"])): float(r["total"])
            for r in df_fact_orig.to_dict(orient="records")
        }
        kw_punta_orig_map: dict[tuple, float] = {
            (int(r["anio"]), int(r["mes"])): float(r["kw_punta"])
            for r in df_fact_orig.to_dict(orient="records")
        }
        kwh_punta_orig_map: dict[tuple, float] = {
            (int(r["anio"]), int(r["mes"])): float(r["kwh_punta"])
            for r in df_fact_orig.to_dict(orient="records")
        }

        # ---- Scenario sweep ----
        escenarios_pct = np.arange(
            self.paso_pct, 1.0 + self.paso_pct / 2.0, self.paso_pct
        )
        escenarios_pct = np.clip(np.round(escenarios_pct, 10), 0.0, 1.0)

        all_rows: list[dict] = []

        for pct in escenarios_pct:
            pct_round = float(round(pct, 4))

            # ---- Build simulator ----
            simulador = SimuladorBESS(**self._params_bess)

            # ---- Run simulation ----
            try:
                if self.modo == "DEMANDA":
                    df_sim = simulador.simular_peak_shaving_demanda(
                        df,
                        col_kwh=col_kwh,
                        col_periodo=col_periodo,
                        reduccion_pct=pct_round,
                    )
                else:  # ENERGIA
                    df_sim = simulador.simular_reduccion_energia_punta(
                        df,
                        col_kwh=col_kwh,
                        col_periodo=col_periodo,
                        reduccion_pct=pct_round,
                    )
            except Exception as exc:
                warnings.warn(
                    f"Escenario {pct_round:.0%}: fallo en simulación – {exc}",
                    RuntimeWarning,
                    stacklevel=2,
                )
                continue

            # ---- BESS sizing from simulation ----
            sizing = simulador.calcular_dimensionamiento(df_sim)

            # ---- Modified billing on net profile ----
            try:
                df_fact_neto = self._calculador.calcular_factura_anual(
                    df_sim,
                    col_kwh=_COL_KWH_NETO,
                    col_timestamp=col_ts,
                    col_periodo=col_periodo,
                )
                fact_neto_map: dict[tuple, float] = {
                    (int(r["anio"]), int(r["mes"])): float(r["total"])
                    for r in df_fact_neto.to_dict(orient="records")
                }
                kw_punta_neto_map: dict[tuple, float] = {
                    (int(r["anio"]), int(r["mes"])): float(r["kw_punta"])
                    for r in df_fact_neto.to_dict(orient="records")
                }
                kwh_punta_neto_map: dict[tuple, float] = {
                    (int(r["anio"]), int(r["mes"])): float(r["kwh_punta"])
                    for r in df_fact_neto.to_dict(orient="records")
                }
            except Exception as exc:
                warnings.warn(
                    f"Escenario {pct_round:.0%}: fallo en facturación neta – {exc}",
                    RuntimeWarning,
                    stacklevel=2,
                )
                # Fall back to original billing so rows still appear
                fact_neto_map = dict(fact_orig_map)
                kw_punta_neto_map = dict(kw_punta_orig_map)
                kwh_punta_neto_map = dict(kwh_punta_orig_map)

            # ---- Per-month aggregation of simulation results ----
            # Attach month key for grouping
            ts_series = pd.to_datetime(df_sim[col_ts])
            df_sim = df_sim.copy()
            df_sim["_anio_sim"] = ts_series.dt.year.astype(int)
            df_sim["_mes_sim"] = ts_series.dt.month.astype(int)

            monthly_sim: dict[tuple, dict] = {}
            for (anio_s, mes_s), grp in df_sim.groupby(["_anio_sim", "_mes_sim"]):
                mask_punta = grp[col_periodo].str.upper() == "PUNTA"
                monthly_sim[(int(anio_s), int(mes_s))] = {
                    "kwh_descargados": float(grp[_COL_KWH_DESCARGA].sum()),
                    "kwh_cargados": float(grp[_COL_KWH_CARGA].sum()),
                }

            # ---- Build output rows ----
            for mes_key in sorted(df[col_mes].unique()):
                try:
                    anio = int(str(mes_key).split("-")[0])
                    mes_num = int(str(mes_key).split("-")[1])
                except (IndexError, ValueError):
                    anio = 0
                    mes_num = 0

                key = (anio, mes_num)
                sim_row = monthly_sim.get(key, {})
                factura_orig = fact_orig_map.get(key, 0.0)
                factura_neto = fact_neto_map.get(key, 0.0)
                kw_orig = kw_punta_orig_map.get(key, 0.0)
                kw_neto = kw_punta_neto_map.get(key, 0.0)
                kwh_punta_orig_val = kwh_punta_orig_map.get(key, 0.0)
                kwh_punta_neto_val = kwh_punta_neto_map.get(key, 0.0)
                kwh_descargados = sim_row.get("kwh_descargados", 0.0)
                kwh_cargados = sim_row.get("kwh_cargados", 0.0)

                kw_objetivo = (
                    kw_orig * (1.0 - pct_round) if self.modo == "DEMANDA" else 0.0
                )
                ahorro_bruto = factura_orig - factura_neto
                ahorro_porcentual = (
                    (ahorro_bruto / factura_orig * 100.0)
                    if factura_orig > 0.0 else 0.0
                )

                factible = bool(sizing.get("factible", kwh_descargados > 0.0))
                motivo_no_factible = str(sizing.get("motivo_no_factible", ""))

                all_rows.append(
                    {
                        "escenario_pct": pct_round,
                        "empresa": empresa,
                        "mes": mes_num,
                        "anio": anio,
                        "tarifa": self.tarifa,
                        "region": self.region,
                        "kwh_punta_original": round(kwh_punta_orig_val, 3),
                        "kwh_punta_neto": round(kwh_punta_neto_val, 3),
                        "kw_punta_original": round(kw_orig, 3),
                        "kw_punta_neto": round(kw_neto, 3),
                        "kw_objetivo": round(kw_objetivo, 3),
                        "kw_bess_descarga": round(sizing.get("p_descarga_kw", 0.0), 3),
                        "kw_bess_carga": round(sizing.get("p_carga_kw", 0.0), 3),
                        "kwh_descargados": round(kwh_descargados, 3),
                        "kwh_cargados": round(kwh_cargados, 3),
                        "kwh_nominal_bess": round(sizing.get("e_nominal_kwh", 0.0), 3),
                        "duracion_h": round(sizing.get("duracion_h", 0.0), 4),
                        "factura_original": round(factura_orig, 2),
                        "factura_con_bess": round(factura_neto, 2),
                        "ahorro_bruto": round(ahorro_bruto, 2),
                        "ahorro_porcentual": round(ahorro_porcentual, 4),
                        "factible": factible,
                        "motivo_no_factible": motivo_no_factible,
                    }
                )

        if not all_rows:
            return pd.DataFrame(
                columns=[
                    "escenario_pct", "empresa", "mes", "anio", "tarifa", "region",
                    "kwh_punta_original", "kwh_punta_neto",
                    "kw_punta_original", "kw_punta_neto", "kw_objetivo",
                    "kw_bess_descarga", "kw_bess_carga",
                    "kwh_descargados", "kwh_cargados", "kwh_nominal_bess",
                    "duracion_h", "factura_original", "factura_con_bess",
                    "ahorro_bruto", "ahorro_porcentual", "factible",
                    "motivo_no_factible",
                ]
            )

        return pd.DataFrame(all_rows).reset_index(drop=True)

    # ------------------------------------------------------------------

    def resumen_escenarios(self, df_escenarios: pd.DataFrame) -> pd.DataFrame:
        """
        Aggregate monthly scenario results to an annual view per scenario.

        Parameters
        ----------
        df_escenarios : pd.DataFrame
            Output of :meth:`ejecutar_escenarios`.

        Returns
        -------
        pd.DataFrame with one row per (escenario_pct, anio) and columns:

        ``escenario_pct, anio, empresa, tarifa, region,
        kwh_punta_original, kwh_punta_neto,
        kw_punta_original_max, kw_punta_neto_max,
        kwh_descargados, kwh_cargados, kwh_nominal_bess,
        duracion_h, factura_original, factura_con_bess,
        ahorro_bruto, ahorro_porcentual_promedio,
        meses_factibles, meses_totales``
        """
        if df_escenarios.empty:
            return pd.DataFrame()

        rows = []
        group_cols = ["escenario_pct", "anio"]

        for (pct, anio), grp in df_escenarios.groupby(group_cols):
            factibles = int(grp["factible"].sum())
            total_meses = len(grp)

            rows.append(
                {
                    "escenario_pct": pct,
                    "anio": anio,
                    "empresa": grp["empresa"].iloc[0],
                    "tarifa": grp["tarifa"].iloc[0],
                    "region": grp["region"].iloc[0],
                    "kwh_punta_original": round(grp["kwh_punta_original"].sum(), 3),
                    "kwh_punta_neto": round(grp["kwh_punta_neto"].sum(), 3),
                    "kw_punta_original_max": round(grp["kw_punta_original"].max(), 3),
                    "kw_punta_neto_max": round(grp["kw_punta_neto"].max(), 3),
                    "kwh_descargados": round(grp["kwh_descargados"].sum(), 3),
                    "kwh_cargados": round(grp["kwh_cargados"].sum(), 3),
                    "kwh_nominal_bess": round(grp["kwh_nominal_bess"].max(), 3),
                    "duracion_h": round(grp["duracion_h"].max(), 4),
                    "factura_original": round(grp["factura_original"].sum(), 2),
                    "factura_con_bess": round(grp["factura_con_bess"].sum(), 2),
                    "ahorro_bruto": round(grp["ahorro_bruto"].sum(), 2),
                    "ahorro_porcentual_promedio": round(
                        grp["ahorro_porcentual"].mean(), 4
                    ),
                    "meses_factibles": factibles,
                    "meses_totales": total_meses,
                }
            )

        return pd.DataFrame(rows).reset_index(drop=True)

    # ------------------------------------------------------------------

    def escenario_optimo(
        self,
        df_escenarios: pd.DataFrame,
        criterio: str = "ahorro_bruto",
    ) -> dict:
        """
        Return the optimal scenario based on a ranking criterion.

        The method aggregates to annual totals via :meth:`resumen_escenarios`
        and selects the row that maximises *criterio*.

        Parameters
        ----------
        df_escenarios : pd.DataFrame
            Output of :meth:`ejecutar_escenarios`.
        criterio : str
            Column to maximise.  Common options:

            * ``'ahorro_bruto'``                  – total annual savings (MXN).
            * ``'ahorro_porcentual_promedio'``     – avg monthly saving %.
            * ``'kwh_descargados'``               – energy discharged from BESS.

        Returns
        -------
        dict
            Row of :meth:`resumen_escenarios` for the optimal scenario, plus
            key ``'criterio_usado'``.  Returns ``{}`` on empty input.
        """
        if df_escenarios.empty:
            return {}

        df_resumen = self.resumen_escenarios(df_escenarios)

        if criterio not in df_resumen.columns:
            raise ValueError(
                f"Criterio '{criterio}' no encontrado. "
                f"Columnas disponibles: {list(df_resumen.columns)}"
            )

        idx_max = df_resumen[criterio].idxmax()
        optimo = df_resumen.loc[idx_max].to_dict()
        optimo["criterio_usado"] = criterio
        return optimo

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _detectar_col_timestamp(df: pd.DataFrame, col_mes: str) -> str:
        """
        Return the name of a usable timestamp column for
        :meth:`CalculadorFacturacion.calcular_factura_anual`.

        Strategy:
        1. Look for existing datetime-typed columns with preferred names.
        2. Try to coerce preferred non-datetime columns to datetime.
        3. If ``col_mes`` holds 'YYYY-MM' strings, synthesise a
           ``'_ts_sintetico'`` column (DataFrame mutated in place).
        4. Raise ``KeyError`` if nothing works.

        Parameters
        ----------
        df : pd.DataFrame
            Profile DataFrame (may be mutated to add ``'_ts_sintetico'``).
        col_mes : str
            Month-key column (expected format ``'YYYY-MM'``).

        Returns
        -------
        str – column name suitable for ``col_timestamp``.
        """
        preferred = [
            "Timestamp_ajustado", "Timestamp", "timestamp",
            "fecha", "datetime", "Fecha", "DateTime",
        ]
        # 1. Already datetime
        for name in preferred:
            if name in df.columns and pd.api.types.is_datetime64_any_dtype(df[name]):
                return name
        # Any datetime column
        for col in df.columns:
            if pd.api.types.is_datetime64_any_dtype(df[col]):
                return col
        # 2. Coercible
        for name in preferred:
            if name in df.columns:
                try:
                    df[name] = pd.to_datetime(df[name])
                    return name
                except Exception:
                    pass
        # 3. Synthesise from col_mes
        if col_mes in df.columns:
            try:
                df["_ts_sintetico"] = pd.to_datetime(
                    df[col_mes].astype(str) + "-01"
                )
                return "_ts_sintetico"
            except Exception:
                pass

        raise KeyError(
            "No se encontró una columna de timestamp utilizable en el DataFrame. "
            "Incluya una columna 'Timestamp', 'Timestamp_ajustado', o similar con "
            "valores datetime, o asegúrese de que col_mes tenga formato 'YYYY-MM'."
        )

    # ------------------------------------------------------------------
    # Repr
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"MotorEscenarios("
            f"tarifa={self.tarifa!r}, "
            f"region={self.region}, "
            f"division={self.division!r}, "
            f"modo={self.modo!r}, "
            f"paso_pct={self.paso_pct:.0%})"
        )
