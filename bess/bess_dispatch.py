"""
bess_dispatch.py
================
Battery Energy Storage System (BESS) dispatch simulator for CFE billing
optimisation.

Operating modes
---------------
A – DEMANDA  : Peak rolling demand reduction (peak shaving) during PUNTA.
               The BESS discharges to keep the 15-min rolling demand below
               a target and recharges during BASE (priority 1) then
               INTERMEDIO (priority 2).

B – ENERGIA  : Total kWh reduction in PUNTA by a fixed percentage.
               The BESS discharges proportionally to original PUNTA load and
               recharges during BASE / INTERMEDIO.

Both modes process data month-by-month so that each billing cycle starts
with the same initial SOC and the sizing reflects monthly cycle counts.

Key formulas
------------
    kW_rolada_i   = 4 * (kWh_i + kWh_{i-1} + kWh_{i-2})
    kWh_neto_i    = kWh_orig_i + kWh_carga_i - kWh_descarga_i
    SOC_i         = SOC_{i-1} + kWh_carga_i * eta_c - kWh_descarga_i / eta_d
    E_carga_total = E_descarga_total / eta_rt
"""

from __future__ import annotations

import warnings
from typing import Optional, List

import numpy as np
import pandas as pd

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from facthor.cfe_demand import MotorDemanda, calcular_demanda_rolada_serie as _calcular_rolada_serie


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_DT_H: float = 5.0 / 60.0          # interval duration in hours (5 min)
_PUNTA = "PUNTA"
_BASE = "BASE"
_INTERMEDIO = "INTERMEDIO"

# Classification thresholds for BESS duration
_DURACION_POTENCIA_H = 0.5          # < 0.5 h  → POTENCIA
_DURACION_RASURADO_CORTO_H = 1.5   # 0.5–1.5 h → RASURADO_CORTO
_DURACION_RASURADO_ENERGIA_H = 4.0  # 1.5–4 h  → RASURADO_ENERGIA
                                    # >= 4 h    → DESPLAZAMIENTO


# ---------------------------------------------------------------------------
# SimuladorBESS
# ---------------------------------------------------------------------------

class SimuladorBESS:
    """
    BESS dispatch simulator for CFE tariff optimisation.

    Parameters
    ----------
    eficiencia_rt : float
        Round-trip efficiency (0–1). Applied asymmetrically:
        eta_c = sqrt(eta_rt), eta_d = sqrt(eta_rt).
    dod : float
        Depth of discharge (0–1).  SOC never drops below soc_min.
    factor_eol : float
        End-of-life capacity factor applied in nominal sizing.
    soc_inicial : float
        Initial SOC as fraction of usable capacity at start of each month.
    soc_min : float
        Minimum SOC limit (fraction of nominal).
    soc_max : float
        Maximum SOC limit (fraction of nominal).
    permitir_carga_punta : bool
        If True, the BESS may also charge during PUNTA intervals (unusual;
        default False).
    permitir_predescarga : bool
        If True, the BESS may discharge during INTERMEDIO just before a
        PUNTA block to pre-position SOC (default True, currently reserved
        for future use – has no effect in the current interval-by-interval
        model).
    p_carga_maxima_kw : float or None
        Hard cap on charge power (kW). None = derive from sizing.
    p_descarga_maxima_kw : float or None
        Hard cap on discharge power (kW). None = unlimited (bounded only
        by SOC and interval energy).
    """

    def __init__(
        self,
        eficiencia_rt: float = 0.88,
        dod: float = 0.90,
        factor_eol: float = 0.80,
        soc_inicial: float = 0.50,
        soc_min: float = 0.10,
        soc_max: float = 0.90,
        permitir_carga_punta: bool = False,
        permitir_predescarga: bool = True,
        p_carga_maxima_kw: Optional[float] = None,
        p_descarga_maxima_kw: Optional[float] = None,
    ) -> None:
        if not 0.0 < eficiencia_rt <= 1.0:
            raise ValueError(f"eficiencia_rt debe estar en (0, 1], recibido: {eficiencia_rt}")
        if not 0.0 < dod <= 1.0:
            raise ValueError(f"dod debe estar en (0, 1], recibido: {dod}")
        if not 0.0 < factor_eol <= 1.0:
            raise ValueError(f"factor_eol debe estar en (0, 1], recibido: {factor_eol}")
        if not 0.0 <= soc_min < soc_max <= 1.0:
            raise ValueError(
                f"Se requiere 0 <= soc_min < soc_max <= 1, "
                f"recibido soc_min={soc_min}, soc_max={soc_max}"
            )

        self.eficiencia_rt = float(eficiencia_rt)
        self.dod = float(dod)
        self.factor_eol = float(factor_eol)
        self.soc_inicial = float(soc_inicial)
        self.soc_min = float(soc_min)
        self.soc_max = float(soc_max)
        self.permitir_carga_punta = bool(permitir_carga_punta)
        self.permitir_predescarga = bool(permitir_predescarga)
        self.p_carga_maxima_kw = float(p_carga_maxima_kw) if p_carga_maxima_kw is not None else None
        self.p_descarga_maxima_kw = float(p_descarga_maxima_kw) if p_descarga_maxima_kw is not None else None

        # Symmetric per-leg efficiencies
        self._eta_c: float = float(np.sqrt(eficiencia_rt))  # charge: kWh stored per kWh consumed
        self._eta_d: float = float(np.sqrt(eficiencia_rt))  # discharge: kWh delivered per kWh removed

        # Use the module-level function directly for rolling demand
        self._calcular_rolada = _calcular_rolada_serie

    # ------------------------------------------------------------------
    # Public API – simulation modes
    # ------------------------------------------------------------------

    def simular_peak_shaving_demanda(
        self,
        df: pd.DataFrame,
        col_kwh: str,
        col_periodo: str,
        reduccion_pct: float,
    ) -> pd.DataFrame:
        """
        MODE A – Reduce peak rolling demand during PUNTA by *reduccion_pct*.

        For each calendar month:
          1. Compute D_punta_original = max rolling 15-min demand in PUNTA.
          2. Set D_objetivo = D_punta_original * (1 - reduccion_pct).
          3. At each PUNTA interval where rolling demand > D_objetivo,
             discharge the BESS to bring it down.
          4. Recharge during BASE (priority 1) then INTERMEDIO (priority 2).
          5. Carry SOC continuously across the month; reset at month boundary.

        Parameters
        ----------
        df          : interval DataFrame (must be time-ordered within a month)
        col_kwh     : column with kWh per 5-min interval
        col_periodo : column with period label (PUNTA / BASE / INTERMEDIO …)
        reduccion_pct : target reduction fraction (0.10 – 1.00)

        Returns
        -------
        Copy of df with added columns:
            kWh_carga_BESS, kWh_descarga_BESS, kWh_neto,
            SOC, kW_rolada_neta
        """
        reduccion_pct = float(np.clip(reduccion_pct, 0.0, 1.0))
        df = df.copy().reset_index(drop=True)
        self._validate_input_columns(df, col_kwh, col_periodo)

        result_chunks: List[pd.DataFrame] = []
        for _mes, grp in self._iter_months(df):
            chunk = self._simular_modo_demanda(
                grp.copy().reset_index(drop=True),
                col_kwh,
                col_periodo,
                reduccion_pct,
            )
            result_chunks.append(chunk)

        out = pd.concat(result_chunks, ignore_index=True)
        # Restore original index order
        out.index = df.index
        return out

    def simular_reduccion_energia_punta(
        self,
        df: pd.DataFrame,
        col_kwh: str,
        col_periodo: str,
        reduccion_pct: float,
    ) -> pd.DataFrame:
        """
        MODE B – Reduce kWh consumed during PUNTA by *reduccion_pct*.

        For each PUNTA interval:
            kWh_descarga_i = kWh_orig_i * reduccion_pct
        Recharge during BASE / INTERMEDIO to replenish the energy displaced.

        Parameters
        ----------
        Same as simular_peak_shaving_demanda.

        Returns
        -------
        Copy of df with added columns:
            kWh_carga_BESS, kWh_descarga_BESS, kWh_neto,
            SOC, kW_rolada_neta
        """
        reduccion_pct = float(np.clip(reduccion_pct, 0.0, 1.0))
        df = df.copy().reset_index(drop=True)
        self._validate_input_columns(df, col_kwh, col_periodo)

        result_chunks: List[pd.DataFrame] = []
        for _mes, grp in self._iter_months(df):
            chunk = self._simular_modo_energia(
                grp.copy().reset_index(drop=True),
                col_kwh,
                col_periodo,
                reduccion_pct,
            )
            result_chunks.append(chunk)

        out = pd.concat(result_chunks, ignore_index=True)
        out.index = df.index
        return out

    # ------------------------------------------------------------------
    # Sizing calculation
    # ------------------------------------------------------------------

    def calcular_dimensionamiento(self, df_simulado: pd.DataFrame) -> dict:
        """
        Derive BESS hardware sizing from a simulated DataFrame.

        Parameters
        ----------
        df_simulado : output of simular_peak_shaving_demanda or
                      simular_reduccion_energia_punta.

        Returns
        -------
        dict with keys:
            p_descarga_kw        – peak discharge power observed (kW)
            p_carga_kw           – peak charge power observed (kW)
            e_descarga_util_kwh  – total energy discharged across all months
            e_carga_kwh          – total energy charged across all months
            e_nominal_kwh        – required nominal capacity
            duracion_h           – e_nominal / p_descarga
            ciclos_equivalentes  – e_descarga_util / e_nominal
            clasificacion        – 'POTENCIA'|'RASURADO_CORTO'|
                                   'RASURADO_ENERGIA'|'DESPLAZAMIENTO'
            factible             – bool
            motivo_no_factible   – str (empty string if feasible)
        """
        _req_cols = {"kWh_carga_BESS", "kWh_descarga_BESS"}
        _missing = _req_cols - set(df_simulado.columns)
        if _missing:
            raise KeyError(
                f"Columnas requeridas no encontradas en df_simulado: {_missing}. "
                "Ejecute primero simular_peak_shaving_demanda o "
                "simular_reduccion_energia_punta."
            )

        e_desc_util = float(df_simulado["kWh_descarga_BESS"].sum())
        e_carga = float(df_simulado["kWh_carga_BESS"].sum())

        # Peak powers
        p_descarga_kw = float(df_simulado["kWh_descarga_BESS"].max() / _DT_H)
        p_carga_kw = float(df_simulado["kWh_carga_BESS"].max() / _DT_H)

        # Nominal capacity: worst-case month's daily discharged energy
        # scaled up for DoD and end-of-life
        if e_desc_util <= 0.0:
            e_nominal = 0.0
            duracion = 0.0
            ciclos = 0.0
            factible = False
            motivo = "No se realizó ninguna descarga; verifique parámetros y datos."
            clasificacion = "POTENCIA"
        else:
            # Use max single-month discharge as the sizing reference
            if "kWh_descarga_BESS" in df_simulado.columns:
                # Try to get per-month max discharge day if month info available
                e_util_ref = e_desc_util  # full period for cycle counting
            else:
                e_util_ref = e_desc_util

            e_nominal = e_desc_util / (self.dod * self.factor_eol) if e_desc_util > 0 else 0.0

            # Prefer peak single-interval stack: size by max concurrent discharge
            # But also consider total monthly energy – use whichever is larger
            e_nominal_power_based = (
                p_descarga_kw * _DT_H / (self.dod * self.factor_eol)
                if p_descarga_kw > 0 else 0.0
            )
            # e_nominal is the capacity needed to supply the TOTAL discharge
            # across the worst month. Re-derive from month-level max.
            e_nominal_monthly = self._max_monthly_discharge(df_simulado)
            e_nominal = max(
                e_nominal_monthly / (self.dod * self.factor_eol),
                e_nominal_power_based,
            )

            duracion = e_nominal / p_descarga_kw if p_descarga_kw > 0 else 0.0
            ciclos = e_desc_util / e_nominal if e_nominal > 0 else 0.0

            # Classify by duration
            if duracion < _DURACION_POTENCIA_H:
                clasificacion = "POTENCIA"
            elif duracion < _DURACION_RASURADO_CORTO_H:
                clasificacion = "RASURADO_CORTO"
            elif duracion < _DURACION_RASURADO_ENERGIA_H:
                clasificacion = "RASURADO_ENERGIA"
            else:
                clasificacion = "DESPLAZAMIENTO"

            factible = True
            motivo = ""

            # Feasibility checks
            if p_descarga_kw <= 0:
                factible = False
                motivo = "Potencia de descarga cero – sin demanda de reducción."
            elif self.p_descarga_maxima_kw is not None and p_descarga_kw > self.p_descarga_maxima_kw:
                factible = False
                motivo = (
                    f"Potencia de descarga requerida ({p_descarga_kw:.1f} kW) "
                    f"excede el límite configurado ({self.p_descarga_maxima_kw:.1f} kW)."
                )

        return {
            "p_descarga_kw": round(p_descarga_kw, 3),
            "p_carga_kw": round(p_carga_kw, 3),
            "e_descarga_util_kwh": round(e_desc_util, 3),
            "e_carga_kwh": round(e_carga, 3),
            "e_nominal_kwh": round(e_nominal, 3),
            "duracion_h": round(duracion, 3),
            "ciclos_equivalentes": round(ciclos, 3),
            "clasificacion": clasificacion,
            "factible": factible,
            "motivo_no_factible": motivo,
        }

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validar_simulacion(self, df_simulado: pd.DataFrame) -> dict:
        """
        Validate the integrity of a simulated DataFrame.

        Checks
        ------
        1. SOC never below soc_min or above soc_max.
        2. kWh_neto never negative.
        3. No simultaneous charge and discharge in the same interval.
        4. Approximate energy balance: sum(carga)*eta_rt ≈ sum(descarga).

        Parameters
        ----------
        df_simulado : output of one of the simulation methods.

        Returns
        -------
        dict { 'valido': bool, 'alertas': list[str] }
        """
        alertas: List[str] = []

        required = {"kWh_carga_BESS", "kWh_descarga_BESS", "kWh_neto", "SOC"}
        missing = required - set(df_simulado.columns)
        if missing:
            return {
                "valido": False,
                "alertas": [f"Columnas faltantes: {missing}"],
            }

        soc = df_simulado["SOC"].to_numpy(dtype=float)
        carga = df_simulado["kWh_carga_BESS"].to_numpy(dtype=float)
        descarga = df_simulado["kWh_descarga_BESS"].to_numpy(dtype=float)
        neto = df_simulado["kWh_neto"].to_numpy(dtype=float)

        # Check 1: SOC bounds
        n_soc_bajo = int((soc < self.soc_min - 1e-6).sum())
        n_soc_alto = int((soc > self.soc_max + 1e-6).sum())
        if n_soc_bajo:
            alertas.append(
                f"SOC por debajo de soc_min ({self.soc_min}) en {n_soc_bajo} intervalos."
            )
        if n_soc_alto:
            alertas.append(
                f"SOC por encima de soc_max ({self.soc_max}) en {n_soc_alto} intervalos."
            )

        # Check 2: kWh_neto non-negative
        n_neg = int((neto < -1e-6).sum())
        if n_neg:
            alertas.append(
                f"kWh_neto negativo en {n_neg} intervalos "
                f"(min={neto.min():.4f} kWh)."
            )

        # Check 3: No simultaneous charge and discharge
        n_simul = int(((carga > 1e-9) & (descarga > 1e-9)).sum())
        if n_simul:
            alertas.append(
                f"Carga y descarga simultáneas detectadas en {n_simul} intervalos."
            )

        # Check 4: Energy balance
        total_carga = float(carga.sum())
        total_descarga = float(descarga.sum())
        if total_carga > 1e-6:
            balance_esperado = total_carga * self.eficiencia_rt
            desviacion_pct = abs(balance_esperado - total_descarga) / balance_esperado * 100
            if desviacion_pct > 5.0:
                alertas.append(
                    f"Desbalance energético: cargado={total_carga:.2f} kWh × "
                    f"eta_rt={self.eficiencia_rt} = {balance_esperado:.2f} kWh esperado, "
                    f"descargado={total_descarga:.2f} kWh "
                    f"(desviación {desviacion_pct:.1f}%)."
                )

        return {
            "valido": len(alertas) == 0,
            "alertas": alertas,
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _validate_input_columns(
        self, df: pd.DataFrame, col_kwh: str, col_periodo: str
    ) -> None:
        for col in (col_kwh, col_periodo):
            if col not in df.columns:
                raise KeyError(
                    f"Columna '{col}' no encontrada. "
                    f"Columnas disponibles: {list(df.columns)}"
                )

    def _iter_months(self, df: pd.DataFrame):
        """
        Yield (year_month_str, sub_dataframe) groups in chronological order.

        Attempts to detect a timestamp column for grouping; falls back to
        a positional block of 8928 rows (~31 days × 24 h × 12 intervals/h).
        """
        ts_col = None
        for candidate in ("Timestamp_ajustado", "Timestamp", "timestamp"):
            if candidate in df.columns:
                ts_col = candidate
                break

        if ts_col is not None:
            ts = pd.to_datetime(df[ts_col])
            ym = ts.dt.to_period("M").astype(str)
            for mes, idx in ym.groupby(ym):
                yield mes, df.loc[idx.index]
        else:
            # Fallback: chunk into blocks of ~31 days
            block = int(31 * 24 * 60 / 5)
            n = len(df)
            start = 0
            k = 0
            while start < n:
                end = min(start + block, n)
                yield str(k), df.iloc[start:end]
                start = end
                k += 1

    def _simular_modo_demanda(
        self,
        grp: pd.DataFrame,
        col_kwh: str,
        col_periodo: str,
        reduccion_pct: float,
    ) -> pd.DataFrame:
        """
        Core dispatch loop for MODE A (peak shaving by demand).

        Operates on a single month's data (grp already a copy with
        reset integer index 0…N-1).
        """
        kwh_orig = grp[col_kwh].to_numpy(dtype=float)
        periodos = grp[col_periodo].str.upper().to_numpy()
        n = len(grp)

        # Pre-compute original rolling demand for the month
        kw_rolada_orig = self._calcular_rolada(
            grp[col_kwh]
        ).to_numpy(dtype=float)

        # Target demand in PUNTA
        mask_punta = periodos == _PUNTA
        if mask_punta.any():
            d_punta_max = kw_rolada_orig[mask_punta].max()
        else:
            d_punta_max = 0.0
        d_objetivo = d_punta_max * (1.0 - reduccion_pct)

        # First pass: determine how much discharge is needed per interval
        # to bring the (original) rolling demand down to d_objetivo.
        # We iteratively update the rolling demand using the net kWh array
        # so that earlier discharges reduce later rolling values.
        kwh_neto = kwh_orig.copy()
        kWh_carga = np.zeros(n, dtype=float)
        kWh_descarga = np.zeros(n, dtype=float)

        # ---- Determine energy needed to charge (total per month) ----
        # We will do a two-pass approach:
        # Pass 1: determine discharge schedule (ignoring SOC for now)
        # Pass 2: place charges greedily, then enforce SOC

        # Pass 1: discharge schedule
        descarga_requerida = np.zeros(n, dtype=float)
        kwh_neto_tmp = kwh_orig.copy()
        for i in range(n):
            if not mask_punta[i]:
                continue
            # Recompute rolling demand at i using current net profile
            kw_rol_i = self._rolling_demand_at(kwh_neto_tmp, i)
            if kw_rol_i <= d_objetivo + 1e-6:
                continue
            # How much to discharge to hit target?
            # kW_rol_i - kW_desc * 4 * _DT_H * 3 ... simplified:
            # rolling demand uses 3 intervals; only the current interval
            # discharge directly reduces it: delta_kW = 4 * delta_kWh (for this slot)
            # A full reduction of the rolling: delta_kW_rol = 4 * kWh_des_i / 1
            # (since kWh_des_i appears once in the window sum for interval i)
            # but also i-1 and i-2 windows are affected for i+1, i+2.
            # For a single-interval look-ahead, target = kW_rol_i - d_objetivo
            delta_kw = kw_rol_i - d_objetivo
            # kWh to discharge this interval to reduce by delta_kw:
            # delta_kw = 4 * kWh_des  =>  kWh_des = delta_kw / 4
            kwh_des_i = delta_kw / 4.0
            # Cap by original consumption (can't inject more than consumed)
            kwh_des_i = min(kwh_des_i, kwh_orig[i])
            # Cap by discharge power limit
            if self.p_descarga_maxima_kw is not None:
                kwh_des_i = min(kwh_des_i, self.p_descarga_maxima_kw * _DT_H)
            kwh_des_i = max(kwh_des_i, 0.0)
            descarga_requerida[i] = kwh_des_i
            kwh_neto_tmp[i] = kwh_orig[i] - kwh_des_i

        # Pass 2: apply SOC constraints and build charge schedule
        energia_a_cargar = float(descarga_requerida.sum()) / self.eficiencia_rt
        kWh_carga = self._distribuir_carga(
            grp, energia_a_cargar, col_periodo, kwh_orig
        )

        # Pass 3: simulate SOC sequentially and enforce limits
        kWh_carga, kWh_descarga = self._aplicar_soc(
            kwh_orig, periodos, descarga_requerida, kWh_carga
        )

        # Compute final columns
        kwh_neto = kwh_orig + kWh_carga - kWh_descarga
        soc = self._calcular_soc_serie_array(kWh_carga, kWh_descarga)

        # Net rolling demand
        neto_series = pd.Series(kwh_neto, index=grp.index)
        kw_rolada_neta = self._calcular_rolada(
            neto_series
        ).to_numpy(dtype=float)

        grp["kWh_carga_BESS"] = kWh_carga
        grp["kWh_descarga_BESS"] = kWh_descarga
        grp["kWh_neto"] = kwh_neto
        grp["SOC"] = soc
        grp["kW_rolada_neta"] = kw_rolada_neta
        return grp

    def _simular_modo_energia(
        self,
        grp: pd.DataFrame,
        col_kwh: str,
        col_periodo: str,
        reduccion_pct: float,
    ) -> pd.DataFrame:
        """
        Core dispatch loop for MODE B (energy shift out of PUNTA).

        Operates on a single month's data.
        """
        kwh_orig = grp[col_kwh].to_numpy(dtype=float)
        periodos = grp[col_periodo].str.upper().to_numpy()
        n = len(grp)

        mask_punta = periodos == _PUNTA

        # Desired discharge per PUNTA interval = reduccion_pct * kWh_orig
        descarga_requerida = np.where(
            mask_punta, kwh_orig * reduccion_pct, 0.0
        ).astype(float)

        # Cap by power limit
        if self.p_descarga_maxima_kw is not None:
            max_kwh = self.p_descarga_maxima_kw * _DT_H
            descarga_requerida = np.minimum(descarga_requerida, max_kwh)

        # Distribute recharge energy across BASE / INTERMEDIO
        energia_a_cargar = float(descarga_requerida.sum()) / self.eficiencia_rt
        kWh_carga = self._distribuir_carga(
            grp, energia_a_cargar, col_periodo, kwh_orig
        )

        # Enforce SOC constraints
        kWh_carga, kWh_descarga = self._aplicar_soc(
            kwh_orig, periodos, descarga_requerida, kWh_carga
        )

        kwh_neto = kwh_orig + kWh_carga - kWh_descarga
        soc = self._calcular_soc_serie_array(kWh_carga, kWh_descarga)

        neto_series = pd.Series(kwh_neto, index=grp.index)
        kw_rolada_neta = self._calcular_rolada(
            neto_series
        ).to_numpy(dtype=float)

        grp["kWh_carga_BESS"] = kWh_carga
        grp["kWh_descarga_BESS"] = kWh_descarga
        grp["kWh_neto"] = kwh_neto
        grp["SOC"] = soc
        grp["kW_rolada_neta"] = kw_rolada_neta
        return grp

    def _distribuir_carga(
        self,
        df: pd.DataFrame,
        energia_a_cargar: float,
        col_periodo: str,
        kwh_orig: np.ndarray,
    ) -> np.ndarray:
        """
        Spread *energia_a_cargar* (kWh consumed from grid) uniformly across
        BASE intervals (priority 1), then INTERMEDIO (priority 2), and
        optionally PUNTA if permitir_carga_punta is True.

        Power cap (p_carga_maxima_kw) is respected per interval.
        Returns kWh_carga array (grid consumption added per interval).
        """
        n = len(df)
        periodos = df[col_periodo].str.upper().to_numpy()
        kWh_carga = np.zeros(n, dtype=float)

        if energia_a_cargar <= 0.0:
            return kWh_carga

        # Maximum kWh chargeable per interval from the grid
        max_kwh_per_interval = (
            self.p_carga_maxima_kw * _DT_H
            if self.p_carga_maxima_kw is not None
            else np.inf
        )

        def _fill_period(mask_arr: np.ndarray, remaining: float) -> float:
            if remaining <= 0.0:
                return remaining
            idx = np.where(mask_arr)[0]
            if len(idx) == 0:
                return remaining
            # Distribute evenly, cap per interval
            per_interval = remaining / len(idx)
            for i in idx:
                alloc = min(per_interval, max_kwh_per_interval)
                kWh_carga[i] += alloc
                remaining -= alloc
                if remaining <= 1e-9:
                    break
            # If still remaining after first pass (due to caps), do another pass
            if remaining > 1e-9:
                for i in idx:
                    headroom = max_kwh_per_interval - kWh_carga[i]
                    if headroom > 1e-9:
                        alloc = min(headroom, remaining)
                        kWh_carga[i] += alloc
                        remaining -= alloc
                    if remaining <= 1e-9:
                        break
            return max(remaining, 0.0)

        remaining = energia_a_cargar

        # Priority 1: BASE
        remaining = _fill_period(periodos == _BASE, remaining)

        # Priority 2: INTERMEDIO
        if remaining > 1e-6:
            remaining = _fill_period(periodos == _INTERMEDIO, remaining)

        # Priority 3 (optional): PUNTA
        if remaining > 1e-6 and self.permitir_carga_punta:
            remaining = _fill_period(periodos == _PUNTA, remaining)

        if remaining > 1e-3:
            warnings.warn(
                f"No hay suficiente capacidad de carga en BASE/INTERMEDIO para "
                f"reponer {energia_a_cargar:.2f} kWh; quedan {remaining:.2f} kWh "
                "sin programar. Considere ampliar el período de carga.",
                RuntimeWarning,
                stacklevel=4,
            )

        return kWh_carga

    def _aplicar_soc(
        self,
        kwh_orig: np.ndarray,
        periodos: np.ndarray,
        descarga_requerida: np.ndarray,
        kWh_carga_propuesta: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        """
        Simulate interval-by-interval SOC evolution, enforcing:
          - soc_min ≤ SOC ≤ soc_max
          - kWh_neto_i ≥ 0 (cannot inject into grid)
          - No simultaneous charge and discharge
          - Power caps (p_descarga_maxima_kw, p_carga_maxima_kw)

        Returns adjusted (kWh_carga, kWh_descarga) arrays.
        """
        n = len(kwh_orig)
        kWh_carga = np.zeros(n, dtype=float)
        kWh_descarga = np.zeros(n, dtype=float)

        # We don't know e_nominal yet — derive a working estimate from
        # the total discharge needed divided by usable fraction.
        total_descarga_req = float(descarga_requerida.sum())
        usable_fraction = self.dod * self.factor_eol
        if total_descarga_req > 0:
            # Minimum nominal capacity to perform all discharges
            e_nominal_est = total_descarga_req / (self._eta_d * usable_fraction)
        else:
            e_nominal_est = 1.0  # degenerate case

        e_nominal = e_nominal_est
        e_max = self.soc_max * e_nominal
        e_min = self.soc_min * e_nominal

        # Initial stored energy
        e_stored = self.soc_inicial * (self.soc_max - self.soc_min) * e_nominal + e_min
        e_stored = float(np.clip(e_stored, e_min, e_max))

        for i in range(n):
            period = periodos[i]
            is_punta = period == _PUNTA
            is_base_or_inter = period in (_BASE, _INTERMEDIO)
            can_charge = (
                is_base_or_inter
                or (self.permitir_carga_punta and is_punta)
            )

            d_req = descarga_requerida[i]
            c_prop = kWh_carga_propuesta[i]

            # Resolve conflict: if both are set (shouldn't happen normally), prefer discharge
            if d_req > 1e-9 and c_prop > 1e-9:
                c_prop = 0.0

            if d_req > 1e-9:
                # --- Discharge ---
                # Cap by available stored energy (accounting for discharge efficiency)
                kwh_available = (e_stored - e_min) * self._eta_d
                kwh_des = min(d_req, kwh_available)
                # Cap by consumption (can't net-inject)
                kwh_des = min(kwh_des, kwh_orig[i])
                # Cap by power limit
                if self.p_descarga_maxima_kw is not None:
                    kwh_des = min(kwh_des, self.p_descarga_maxima_kw * _DT_H)
                kwh_des = max(kwh_des, 0.0)

                # Energy removed from storage
                kwh_removed = kwh_des / self._eta_d
                e_stored -= kwh_removed
                e_stored = max(e_stored, e_min)  # clamp rounding errors

                kWh_descarga[i] = kwh_des

            elif c_prop > 1e-9 and can_charge:
                # --- Charge ---
                # Cap by headroom in storage (accounting for charge efficiency)
                headroom_storage = e_max - e_stored
                # kWh from grid needed to fill headroom_storage
                kwh_from_grid_max = headroom_storage / self._eta_c if headroom_storage > 0 else 0.0
                kwh_chg = min(c_prop, kwh_from_grid_max)
                # Cap by power limit
                if self.p_carga_maxima_kw is not None:
                    kwh_chg = min(kwh_chg, self.p_carga_maxima_kw * _DT_H)
                kwh_chg = max(kwh_chg, 0.0)

                # Energy stored
                kwh_stored = kwh_chg * self._eta_c
                e_stored += kwh_stored
                e_stored = min(e_stored, e_max)  # clamp rounding errors

                kWh_carga[i] = kwh_chg

        return kWh_carga, kWh_descarga

    def _calcular_soc_serie(self, df: pd.DataFrame) -> pd.Series:
        """
        Compute SOC column from kWh_carga_BESS and kWh_descarga_BESS columns
        in a simulated DataFrame.  Returns a pd.Series aligned to df.index.
        """
        carga = df["kWh_carga_BESS"].to_numpy(dtype=float)
        descarga = df["kWh_descarga_BESS"].to_numpy(dtype=float)
        soc = self._calcular_soc_serie_array(carga, descarga)
        return pd.Series(soc, index=df.index)

    def _calcular_soc_serie_array(
        self,
        kWh_carga: np.ndarray,
        kWh_descarga: np.ndarray,
    ) -> np.ndarray:
        """
        Compute the SOC array given charge and discharge kWh arrays.

        Uses the same e_nominal estimate as _aplicar_soc.
        SOC_i = SOC_{i-1} + kWh_carga_i * eta_c / e_nom
                           - kWh_descarga_i / (eta_d * e_nom)
        Clamped to [soc_min, soc_max].
        """
        n = len(kWh_carga)
        soc = np.zeros(n, dtype=float)

        total_desc = float(kWh_descarga.sum())
        usable = self.dod * self.factor_eol
        e_nominal = total_desc / (self._eta_d * usable) if total_desc > 0 else 1.0

        e_max = self.soc_max * e_nominal
        e_min = self.soc_min * e_nominal
        e_stored = self.soc_inicial * (e_max - e_min) + e_min
        e_stored = float(np.clip(e_stored, e_min, e_max))

        for i in range(n):
            e_stored += kWh_carga[i] * self._eta_c
            e_stored -= kWh_descarga[i] / self._eta_d
            e_stored = float(np.clip(e_stored, e_min, e_max))
            soc[i] = e_stored / e_nominal

        return soc

    @staticmethod
    def _rolling_demand_at(kwh_arr: np.ndarray, i: int) -> float:
        """
        Compute the 15-min rolling demand at index *i* given the current
        net kWh array (with edge padding mirroring MotorDemanda logic).
        """
        if i == 0:
            return 4.0 * (kwh_arr[0] * 3.0)
        elif i == 1:
            return 4.0 * (kwh_arr[1] + kwh_arr[0] + kwh_arr[0])
        else:
            return 4.0 * (kwh_arr[i] + kwh_arr[i - 1] + kwh_arr[i - 2])

    @staticmethod
    def _max_monthly_discharge(df_sim: pd.DataFrame) -> float:
        """
        Return the maximum total discharge kWh in any single month.
        Looks for a Timestamp-type column to group by; falls back to the
        entire dataset if none is found.
        """
        ts_col = None
        for c in ("Timestamp_ajustado", "Timestamp", "timestamp"):
            if c in df_sim.columns:
                ts_col = c
                break

        if ts_col is not None:
            ts = pd.to_datetime(df_sim[ts_col])
            ym = ts.dt.to_period("M")
            return float(
                df_sim.groupby(ym)["kWh_descarga_BESS"].sum().max()
            )
        return float(df_sim["kWh_descarga_BESS"].sum())

    # ------------------------------------------------------------------
    # Repr
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"SimuladorBESS("
            f"eta_rt={self.eficiencia_rt}, "
            f"dod={self.dod}, "
            f"factor_eol={self.factor_eol}, "
            f"soc_min={self.soc_min}, soc_max={self.soc_max})"
        )
