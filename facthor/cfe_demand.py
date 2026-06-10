"""
cfe_demand.py
=============
Rolling demand calculation engine for CFE billing simulation.

Computes 15-minute rolling demand (kW) from a 5-minute energy profile (kWh)
using the CFE formula:

    kW_rolada_i = 4 * (kWh_i + kWh_{i-1} + kWh_{i-2})

The factor 4 converts three consecutive 5-minute intervals (15 min total)
into an average kW reading:
    kW_average = kWh_in_15_min / (15/60) = kWh_in_15_min * 4

Supports tariffs: GDMTH, DIST, DIT
"""

from __future__ import annotations

from typing import Dict

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Standalone utility function
# ---------------------------------------------------------------------------

def calcular_demanda_rolada_serie(serie_kwh: pd.Series) -> pd.Series:
    """
    Compute 15-minute rolling demand (kW) from a 5-minute kWh Series.

    Formula: kW_rolada_i = 4 * (kWh_i + kWh_{i-1} + kWh_{i-2})

    The first two positions use forward-padding with the first available value
    so that the result has no NaN entries and is the same length as the input.

    Parameters
    ----------
    serie_kwh : pd.Series
        5-minute energy readings in kWh.  Must be ordered chronologically.

    Returns
    -------
    pd.Series
        Rolling demand in kW, same index as *serie_kwh*.
    """
    values = serie_kwh.to_numpy(dtype=float)
    n = len(values)
    result = np.empty(n, dtype=float)

    if n == 0:
        return pd.Series(result, index=serie_kwh.index, name="kW_rolada")

    # Pad missing history at the start with the first available value
    v0 = values[0]
    result[0] = 4.0 * (values[0] + v0 + v0)
    if n >= 2:
        result[1] = 4.0 * (values[1] + values[0] + v0)
    for i in range(2, n):
        result[i] = 4.0 * (values[i] + values[i - 1] + values[i - 2])

    return pd.Series(result, index=serie_kwh.index, name="kW_rolada")


# ---------------------------------------------------------------------------
# Main class
# ---------------------------------------------------------------------------

class MotorDemanda:
    """
    Calcula demanda rolada de 15 minutos a partir de perfil 5-minutal en kWh.

    All methods expect a DataFrame whose rows represent consecutive 5-minute
    intervals.  The DataFrame should already carry a ``Periodo_Tarifario``
    column (produced by :class:`~facthor.cfe_periods.CFETariffClassifier`)
    and a ``Timestamp_ajustado`` column.

    Supported tariffs for :meth:`calcular_demanda_facturable`:
        ``'GDMTH'``, ``'DIST'``, ``'DIT'``
    """

    _VALID_TARIFAS = {"GDMTH", "DIST", "DIT"}
    _ALL_PERIODS   = ("BASE", "INTERMEDIO", "PUNTA", "SEMIPUNTA")

    # ------------------------------------------------------------------
    # Basic interval conversion
    # ------------------------------------------------------------------

    @staticmethod
    def calcular_kw_intervalo(kwh: float) -> float:
        """
        Convert a single 5-minute kWh reading to average kW.

        Formula: kW = kWh * 12   (60 min / 5 min = 12)

        Parameters
        ----------
        kwh : float
            Energy consumed in one 5-minute interval (kWh).

        Returns
        -------
        float
            Average power in kW over that interval.
        """
        return float(kwh) * 12.0

    # ------------------------------------------------------------------
    # Core rolling demand
    # ------------------------------------------------------------------

    def calcular_demanda_rolada(
        self,
        df: pd.DataFrame,
        col_kwh: str,
    ) -> pd.Series:
        """
        Compute 15-minute rolling demand (kW) for every row in *df*.

        Delegates to the module-level :func:`calcular_demanda_rolada_serie`.

        Parameters
        ----------
        df      : DataFrame with a 5-minute kWh column.
        col_kwh : Name of the kWh column.

        Returns
        -------
        pd.Series (float) indexed like *df*, values in kW.
        """
        self._validate_col(df, col_kwh)
        return calcular_demanda_rolada_serie(df[col_kwh])

    # ------------------------------------------------------------------
    # Demand per tariff period (single slice)
    # ------------------------------------------------------------------

    def calcular_demandas_por_periodo(
        self,
        df: pd.DataFrame,
        col_kwh: str,
        col_periodo: str = "Periodo_Tarifario",
    ) -> Dict[str, float]:
        """
        Return the maximum rolling demand for each tariff period.

        Parameters
        ----------
        df          : DataFrame with kWh and period classification columns.
        col_kwh     : Name of the kWh column.
        col_periodo : Name of the tariff-period column
                      (default ``'Periodo_Tarifario'``).

        Returns
        -------
        dict
            Keys: ``'BASE'``, ``'INTERMEDIO'``, ``'PUNTA'``, ``'SEMIPUNTA'``.
            Values: maximum rolling demand in kW (0.0 if the period is absent).
        """
        self._validate_col(df, col_kwh)
        self._validate_col(df, col_periodo)

        kw_rolada = self.calcular_demanda_rolada(df, col_kwh)
        result: Dict[str, float] = {}

        for periodo in self._ALL_PERIODS:
            mask = df[col_periodo].str.upper() == periodo
            if mask.any():
                val = kw_rolada[mask].max()
                result[periodo] = 0.0 if pd.isna(val) else float(val)
            else:
                result[periodo] = 0.0

        return result

    # ------------------------------------------------------------------
    # Monthly maximum demands
    # ------------------------------------------------------------------

    def calcular_demandas_mensuales(
        self,
        df: pd.DataFrame,
        col_kwh: str,
        col_periodo: str = "Periodo_Tarifario",
        col_timestamp: str = "Timestamp_ajustado",
    ) -> pd.DataFrame:
        """
        Return monthly maximum rolling demands per tariff period.

        Parameters
        ----------
        df            : DataFrame with kWh, period, and timestamp columns.
        col_kwh       : Name of the kWh column.
        col_periodo   : Name of the tariff-period column.
        col_timestamp : Name of the datetime column (used to extract year/month).

        Returns
        -------
        pd.DataFrame
            Index: ``(anio, mes)``.
            Columns: ``kW_BASE``, ``kW_INTERMEDIO``, ``kW_PUNTA``,
            ``kW_SEMIPUNTA``, ``kW_maximo``.
        """
        self._validate_col(df, col_kwh)
        self._validate_col(df, col_periodo)
        self._validate_col(df, col_timestamp)

        work = df.copy()
        ts = pd.to_datetime(work[col_timestamp])
        work["_anio"] = ts.dt.year.astype(int)
        work["_mes"]  = ts.dt.month.astype(int)
        work["_kw_rolada"] = self.calcular_demanda_rolada(df, col_kwh).values

        rows = []
        for (anio, mes), grupo in work.groupby(["_anio", "_mes"]):
            row: Dict = {"anio": int(anio), "mes": int(mes)}
            for periodo in self._ALL_PERIODS:
                mask = grupo[col_periodo].str.upper() == periodo
                if mask.any():
                    val = grupo.loc[mask, "_kw_rolada"].max()
                    row[f"kW_{periodo}"] = 0.0 if pd.isna(val) else float(val)
                else:
                    row[f"kW_{periodo}"] = 0.0
            overall = grupo["_kw_rolada"].max()
            row["kW_maximo"] = 0.0 if pd.isna(overall) else float(overall)
            rows.append(row)

        if not rows:
            cols = ["anio", "mes"] + [f"kW_{p}" for p in self._ALL_PERIODS] + ["kW_maximo"]
            return pd.DataFrame(columns=cols).set_index(["anio", "mes"])

        return pd.DataFrame(rows).set_index(["anio", "mes"])

    # ------------------------------------------------------------------
    # Global maximum demand
    # ------------------------------------------------------------------

    def calcular_kw_maximo(
        self,
        df: pd.DataFrame,
        col_kwh: str,
    ) -> float:
        """
        Return the global maximum rolling demand across the entire DataFrame.

        Parameters
        ----------
        df      : DataFrame with 5-minute kWh readings.
        col_kwh : Name of the kWh column.

        Returns
        -------
        float
            Maximum rolling demand in kW (0.0 if DataFrame is empty).
        """
        self._validate_col(df, col_kwh)
        kw_rolada = self.calcular_demanda_rolada(df, col_kwh)
        val = kw_rolada.max()
        return 0.0 if pd.isna(val) else float(val)

    # ------------------------------------------------------------------
    # Billable demand per tariff type
    # ------------------------------------------------------------------

    def calcular_demanda_facturable(
        self,
        df: pd.DataFrame,
        col_kwh: str,
        tarifa: str,
        col_periodo: str = "Periodo_Tarifario",
    ) -> Dict[str, float]:
        """
        Return billable demand figures according to CFE tariff conventions.

        Tariff rules
        ------------
        **GDMTH**
            - ``kW_maximo``       – global max rolling demand
            - ``kW_punta``        – max demand during PUNTA hours
            - ``kW_distribucion`` – max demand during BASE + INTERMEDIO hours
            - ``kW_capacidad``    – same as ``kW_maximo`` (CFE capacity charge basis)
            - ``kW_semipunta``    – 0.0 (not a separate billed concept in GDMTH)

        **DIST**
            - ``kW_maximo``       – global max rolling demand
            - ``kW_punta``        – max demand during PUNTA hours
            - ``kW_distribucion`` – max demand during BASE + INTERMEDIO + SEMIPUNTA
            - ``kW_capacidad``    – same as ``kW_maximo``
            - ``kW_semipunta``    – max demand during SEMIPUNTA hours (informational)

        **DIT**
            Same structure as DIST.

        Parameters
        ----------
        df          : DataFrame with kWh and period columns.
        col_kwh     : Name of the kWh column.
        tarifa      : ``'GDMTH'``, ``'DIST'``, or ``'DIT'`` (case-insensitive).
        col_periodo : Name of the tariff-period column.

        Returns
        -------
        dict
            Keys: ``kW_maximo``, ``kW_punta``, ``kW_distribucion``,
            ``kW_capacidad``, ``kW_semipunta``.
        """
        tarifa_key = tarifa.upper().strip()
        if tarifa_key not in self._VALID_TARIFAS:
            raise ValueError(
                f"Tarifa '{tarifa}' no reconocida. "
                f"Opciones válidas: {sorted(self._VALID_TARIFAS)}"
            )

        self._validate_col(df, col_kwh)
        self._validate_col(df, col_periodo)

        kw_rolada = self.calcular_demanda_rolada(df, col_kwh)
        periodo_upper = df[col_periodo].str.upper()

        def _max_periods(*periods: str) -> float:
            mask = periodo_upper.isin(periods)
            if not mask.any():
                return 0.0
            val = kw_rolada[mask].max()
            return 0.0 if pd.isna(val) else float(val)

        kw_maximo = self.calcular_kw_maximo(df, col_kwh)
        kw_punta  = _max_periods("PUNTA")

        if tarifa_key == "GDMTH":
            kw_distribucion = _max_periods("BASE", "INTERMEDIO")
            kw_semipunta    = 0.0
        else:
            # DIST / DIT: distribución spans all non-punta periods
            kw_distribucion = _max_periods("BASE", "INTERMEDIO", "SEMIPUNTA")
            kw_semipunta    = _max_periods("SEMIPUNTA")

        return {
            "kW_maximo":       kw_maximo,
            "kW_punta":        kw_punta,
            "kW_distribucion": kw_distribucion,
            "kW_capacidad":    kw_maximo,
            "kW_semipunta":    kw_semipunta,
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_col(df: pd.DataFrame, col: str) -> None:
        """Raise KeyError if *col* is not a column in *df*."""
        if col not in df.columns:
            raise KeyError(
                f"Column '{col}' not found in DataFrame. "
                f"Available columns: {list(df.columns)}"
            )
