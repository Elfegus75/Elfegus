"""
cfe_billing.py
==============
CFE electricity billing engine for tariffs GDMTH, DIST, and DIT.

Computes monthly electricity bills from a 5-minute interval energy profile
that has already been classified with CFETariffClassifier.  The input
DataFrame is expected to carry (at minimum) the following columns:

    - Timestamp_ajustado   : datetime  – 5-min interval timestamp
    - Periodo_Tarifario    : str       – 'BASE' | 'INTERMEDIO' | 'PUNTA' | 'SEMIPUNTA'
    - Temporalidad         : str       – 'VERANO' | 'INVIERNO'
    - <col_kwh>            : float     – energy consumed in the interval (kWh)

Bill components
---------------
1. Cargo por Energía     – kWh per period × rate ($/kWh)
2. Cargo por Demanda     – Peak rolling-demand charges:
                               GDMTH: máxima, punta, distribución, capacidad
                               DIST/DIT: same + semipunta
3. Cargo Fijo            – Fixed monthly charge ($/month)
4. Subtotal              – Energy + Demand + Fixed
5. IVA (16 %)            – VAT on the subtotal
6. Total                 – Subtotal + IVA

All monetary values in MXN.
IVA = 16 %.
"""

from __future__ import annotations

import sys
import os
from typing import Dict, List, Optional

import pandas as pd

# ---------------------------------------------------------------------------
# Local imports  (works whether the package is installed or run from the repo)
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from facthor.cfe_tariffs import TarifasCFE
from facthor.cfe_demand import MotorDemanda
from facthor.cfe_periods import CFETariffClassifier

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_IVA_RATE = 0.16


class CalculadorFacturacion:
    """
    Monthly CFE bill calculator.

    Parameters
    ----------
    tarifa   : ``'GDMTH'``, ``'DIST'``, or ``'DIT'`` (case-insensitive).
    region   : 1, 2, or 3.
    division : CFE division name (informational; default ``'NORTE'``).

    Examples
    --------
    >>> calc = CalculadorFacturacion(tarifa='GDMTH', region=1)
    >>> factura = calc.calcular_factura(df, col_kwh='kWh')
    >>> print(factura['total'])
    """

    _VALID_TARIFAS = {"GDMTH", "DIST", "DIT"}

    def __init__(
        self,
        tarifa: str,
        region: int,
        division: str = "NORTE",
    ) -> None:
        tarifa_key = tarifa.upper().strip()
        if tarifa_key not in self._VALID_TARIFAS:
            raise ValueError(
                f"Tarifa '{tarifa}' no válida. "
                f"Opciones: {sorted(self._VALID_TARIFAS)}"
            )
        if region not in TarifasCFE.list_regiones():
            raise ValueError(
                f"Región '{region}' no válida. "
                f"Opciones: {TarifasCFE.list_regiones()}"
            )

        self.tarifa   = tarifa_key
        self.region   = region
        self.division = division.upper().strip()

        self._motor   = MotorDemanda()

    # ------------------------------------------------------------------
    # Main billing method
    # ------------------------------------------------------------------

    def calcular_factura(
        self,
        df: pd.DataFrame,
        col_kwh: str,
        mes: Optional[int] = None,
        anio: Optional[int] = None,
        col_timestamp: str = "Timestamp_ajustado",
        col_periodo:   str = "Periodo_Tarifario",
        col_temporalidad: str = "Temporalidad",
    ) -> Dict:
        """
        Calculate the CFE electricity bill for the data in *df*.

        The DataFrame should represent a single billing month.  If *mes* and
        *anio* are not supplied they are inferred from ``col_timestamp``.

        Parameters
        ----------
        df               : DataFrame with 5-min intervals, already classified.
        col_kwh          : Column name with kWh per 5-min interval.
        mes              : Billing month (1-12). Inferred if None.
        anio             : Billing year (e.g. 2024). Inferred if None.
        col_timestamp    : Datetime column (default ``'Timestamp_ajustado'``).
        col_periodo      : Period column (default ``'Periodo_Tarifario'``).
        col_temporalidad : Season column (default ``'Temporalidad'``).

        Returns
        -------
        dict
            Full bill breakdown.  Keys:

            *Identification*
                ``mes``, ``anio``, ``tarifa``, ``region``, ``temporada``

            *Energy (kWh)*
                ``kwh_base``, ``kwh_intermedio``, ``kwh_punta``,
                ``kwh_semipunta``, ``kwh_total``

            *Energy charges (MXN)*
                ``cargo_energia_base``, ``cargo_energia_intermedio``,
                ``cargo_energia_punta``, ``cargo_energia_semipunta``,
                ``cargo_energia_total``

            *Demand (kW)*
                ``kw_maximo``, ``kw_punta``, ``kw_distribucion``,
                ``kw_capacidad``, ``kw_semipunta``

            *Demand charges (MXN)*
                ``cargo_demanda_maxima``, ``cargo_demanda_punta``,
                ``cargo_demanda_distribucion``, ``cargo_demanda_capacidad``,
                ``cargo_demanda_semipunta``

            *Totals (MXN)*
                ``subtotal_energia``, ``subtotal_demanda``, ``cargo_fijo``,
                ``subtotal``, ``iva``, ``total``, ``precio_medio_kwh``
        """
        if df.empty:
            raise ValueError("El DataFrame de entrada está vacío.")

        # ---- Infer month / year from data if not provided ----
        if mes is None or anio is None:
            if col_timestamp in df.columns:
                ts = pd.to_datetime(df[col_timestamp])
                if mes is None:
                    mes = int(ts.dt.month.mode()[0])
                if anio is None:
                    anio = int(ts.dt.year.mode()[0])
            else:
                raise ValueError(
                    "No se proporcionaron 'mes'/'anio' y la columna "
                    f"'{col_timestamp}' no está en el DataFrame."
                )

        # ---- Determine season ----
        if col_temporalidad in df.columns:
            temporada_raw = df[col_temporalidad].mode()[0].lower()
            temporada = "verano" if "verano" in temporada_raw else "invierno"
        else:
            temporada = "verano" if CFETariffClassifier.es_verano(mes) else "invierno"

        # ---- Fetch rates ----
        rates = TarifasCFE.get_tariff(self.tarifa, self.region, temporada)

        # ---- Energy sums per period ----
        periodo_up = df[col_periodo].str.upper()

        kwh_base       = float(df.loc[periodo_up == "BASE",       col_kwh].sum())
        kwh_intermedio = float(df.loc[periodo_up == "INTERMEDIO", col_kwh].sum())
        kwh_punta      = float(df.loc[periodo_up == "PUNTA",      col_kwh].sum())
        kwh_semipunta  = float(df.loc[periodo_up == "SEMIPUNTA",  col_kwh].sum())
        kwh_total      = kwh_base + kwh_intermedio + kwh_punta + kwh_semipunta

        # ---- Energy charges ----
        cargo_energia_base       = kwh_base       * rates["cargo_energia_base"]
        cargo_energia_intermedio = kwh_intermedio * rates["cargo_energia_intermedio"]
        cargo_energia_punta      = kwh_punta      * rates["cargo_energia_punta"]
        cargo_energia_semipunta  = kwh_semipunta  * rates["cargo_energia_semipunta"]
        cargo_energia_total = (
            cargo_energia_base
            + cargo_energia_intermedio
            + cargo_energia_punta
            + cargo_energia_semipunta
        )

        # ---- Demand figures ----
        demandas = self._motor.calcular_demanda_facturable(
            df, col_kwh, self.tarifa, col_periodo
        )
        kw_maximo       = demandas["kW_maximo"]
        kw_punta        = demandas["kW_punta"]
        kw_distribucion = demandas["kW_distribucion"]
        kw_capacidad    = demandas["kW_capacidad"]
        kw_semipunta    = demandas["kW_semipunta"]

        # ---- Demand charges ----
        cargo_demanda_maxima       = kw_maximo       * rates["cargo_demanda_maxima"]
        cargo_demanda_punta        = kw_punta        * rates["cargo_demanda_punta"]
        cargo_demanda_distribucion = kw_distribucion * rates["cargo_demanda_distribucion"]
        cargo_demanda_capacidad    = kw_capacidad    * rates["cargo_capacidad"]

        # SEMIPUNTA demand charge: only explicitly billed in DIST / DIT
        if self.tarifa in {"DIST", "DIT"}:
            # CFE does not have a separate "cargo_demanda_semipunta" rate key;
            # semipunta demand is already captured inside distribución.
            # We record it as informational (zero charge) to keep the dict complete.
            cargo_demanda_semipunta = 0.0
        else:
            cargo_demanda_semipunta = 0.0

        subtotal_demanda = (
            cargo_demanda_maxima
            + cargo_demanda_punta
            + cargo_demanda_distribucion
            + cargo_demanda_capacidad
            + cargo_demanda_semipunta
        )

        # ---- Fixed charge ----
        cargo_fijo = rates["cargo_fijo"]

        # ---- Totals ----
        subtotal_energia = cargo_energia_total
        subtotal         = subtotal_energia + subtotal_demanda + cargo_fijo
        iva              = subtotal * _IVA_RATE
        total            = subtotal + iva
        precio_medio_kwh = total / kwh_total if kwh_total > 0 else 0.0

        return {
            # Identification
            "mes":    mes,
            "anio":   anio,
            "tarifa": self.tarifa,
            "region": self.region,
            "temporada": temporada,
            # Energy (kWh)
            "kwh_base":       round(kwh_base,       4),
            "kwh_intermedio": round(kwh_intermedio,  4),
            "kwh_punta":      round(kwh_punta,       4),
            "kwh_semipunta":  round(kwh_semipunta,   4),
            "kwh_total":      round(kwh_total,        4),
            # Energy charges (MXN)
            "cargo_energia_base":       round(cargo_energia_base,       2),
            "cargo_energia_intermedio": round(cargo_energia_intermedio, 2),
            "cargo_energia_punta":      round(cargo_energia_punta,      2),
            "cargo_energia_semipunta":  round(cargo_energia_semipunta,  2),
            "cargo_energia_total":      round(cargo_energia_total,      2),
            # Demand (kW)
            "kw_maximo":       round(kw_maximo,       4),
            "kw_punta":        round(kw_punta,         4),
            "kw_distribucion": round(kw_distribucion,  4),
            "kw_capacidad":    round(kw_capacidad,     4),
            "kw_semipunta":    round(kw_semipunta,     4),
            # Demand charges (MXN)
            "cargo_demanda_maxima":       round(cargo_demanda_maxima,       2),
            "cargo_demanda_punta":        round(cargo_demanda_punta,        2),
            "cargo_demanda_distribucion": round(cargo_demanda_distribucion, 2),
            "cargo_demanda_capacidad":    round(cargo_demanda_capacidad,    2),
            "cargo_demanda_semipunta":    round(cargo_demanda_semipunta,    2),
            # Totals (MXN)
            "subtotal_energia": round(subtotal_energia, 2),
            "subtotal_demanda": round(subtotal_demanda, 2),
            "cargo_fijo":       round(cargo_fijo,       2),
            "subtotal":         round(subtotal,         2),
            "iva":              round(iva,              2),
            "total":            round(total,            2),
            "precio_medio_kwh": round(precio_medio_kwh, 6),
        }

    # ------------------------------------------------------------------
    # Annual billing
    # ------------------------------------------------------------------

    def calcular_factura_anual(
        self,
        df: pd.DataFrame,
        col_kwh: str,
        col_timestamp: str    = "Timestamp_ajustado",
        col_periodo:   str    = "Periodo_Tarifario",
        col_temporalidad: str = "Temporalidad",
    ) -> pd.DataFrame:
        """
        Calculate the electricity bill for each calendar month present in *df*.

        Parameters
        ----------
        df               : Full-year (or multi-month) DataFrame.
        col_kwh          : Column name with kWh per 5-min interval.
        col_timestamp    : Datetime column (default ``'Timestamp_ajustado'``).
        col_periodo      : Period column (default ``'Periodo_Tarifario'``).
        col_temporalidad : Season column (default ``'Temporalidad'``).

        Returns
        -------
        pd.DataFrame
            One row per month, columns identical to the keys returned by
            :meth:`calcular_factura`.  Sorted ascending by (anio, mes).
        """
        if df.empty:
            return pd.DataFrame()

        ts = pd.to_datetime(df[col_timestamp])
        work = df.copy()
        work["_anio"] = ts.dt.year.astype(int)
        work["_mes"]  = ts.dt.month.astype(int)

        rows: List[Dict] = []
        for (anio, mes), grupo in work.groupby(["_anio", "_mes"]):
            grupo = grupo.drop(columns=["_anio", "_mes"])
            factura = self.calcular_factura(
                grupo,
                col_kwh=col_kwh,
                mes=int(mes),
                anio=int(anio),
                col_timestamp=col_timestamp,
                col_periodo=col_periodo,
                col_temporalidad=col_temporalidad,
            )
            rows.append(factura)

        if not rows:
            return pd.DataFrame()

        result = pd.DataFrame(rows)
        return result.sort_values(["anio", "mes"]).reset_index(drop=True)

    # ------------------------------------------------------------------
    # Bill comparison (baseline vs. BESS scenario)
    # ------------------------------------------------------------------

    def comparar_facturas(
        self,
        factura_original: Dict,
        factura_bess: Dict,
    ) -> Dict:
        """
        Compute savings between an original bill and a BESS-optimised bill.

        Parameters
        ----------
        factura_original : dict returned by :meth:`calcular_factura` for the
                           baseline (without BESS).
        factura_bess     : dict returned by :meth:`calcular_factura` for the
                           BESS scenario.

        Returns
        -------
        dict
            Contains all keys from *factura_bess* plus:

            ``ahorro_energia``     – reduction in energy charges (MXN)
            ``ahorro_demanda``     – reduction in demand charges (MXN)
            ``ahorro_subtotal``    – reduction in subtotal (MXN)
            ``ahorro_iva``         – reduction in IVA (MXN)
            ``ahorro_total``       – reduction in total bill (MXN)
            ``ahorro_pct``         – % reduction in total (0-100)
            ``reduccion_kw_punta`` – kW reduction in punta demand
            ``reduccion_kw_maximo``– kW reduction in maximum demand
        """
        ahorro_energia  = factura_original["cargo_energia_total"] - factura_bess["cargo_energia_total"]
        ahorro_demanda  = factura_original["subtotal_demanda"]    - factura_bess["subtotal_demanda"]
        ahorro_subtotal = factura_original["subtotal"]            - factura_bess["subtotal"]
        ahorro_iva      = factura_original["iva"]                 - factura_bess["iva"]
        ahorro_total    = factura_original["total"]               - factura_bess["total"]

        base_total = factura_original["total"]
        ahorro_pct = (ahorro_total / base_total * 100.0) if base_total != 0 else 0.0

        reduccion_kw_punta  = factura_original["kw_punta"]  - factura_bess["kw_punta"]
        reduccion_kw_maximo = factura_original["kw_maximo"] - factura_bess["kw_maximo"]

        comparison = dict(factura_bess)
        comparison.update(
            {
                "ahorro_energia":      round(ahorro_energia,      2),
                "ahorro_demanda":      round(ahorro_demanda,      2),
                "ahorro_subtotal":     round(ahorro_subtotal,     2),
                "ahorro_iva":          round(ahorro_iva,          2),
                "ahorro_total":        round(ahorro_total,        2),
                "ahorro_pct":          round(ahorro_pct,          4),
                "reduccion_kw_punta":  round(reduccion_kw_punta,  4),
                "reduccion_kw_maximo": round(reduccion_kw_maximo, 4),
            }
        )
        return comparison

    # ------------------------------------------------------------------
    # Convenience
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"CalculadorFacturacion("
            f"tarifa={self.tarifa!r}, "
            f"region={self.region}, "
            f"division={self.division!r})"
        )
