"""
sizing_engine.py
================
Technical BESS sizing calculator for CFE tariff optimisation projects.

Takes the interval-level simulation output from :class:`SimuladorBESS` and
derives the definitive equipment sizing: power ratings, energy capacity,
operating duration, expected cycle life, and a human-readable technical
summary.

This class is a thin, stateless wrapper around
:meth:`SimuladorBESS.calcular_dimensionamiento` that adds cycle-life
analytics and duration classification not provided by the lower-level method.

Typical usage
-------------
::

    from bess.sizing_engine import DimensionadorBESS

    dim    = DimensionadorBESS()
    sizing = dim.dimensionar(df_simulado, dod=0.90, factor_eol=0.80, eta_rt=0.88)
    print(dim.resumen_tecnico(sizing))
"""

from __future__ import annotations

import sys
import os
from typing import Optional

import pandas as pd
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bess.bess_dispatch import SimuladorBESS
from facthor.cfe_billing import CalculadorFacturacion
from facthor.cfe_periods import CFETariffClassifier
from facthor.cfe_demand import MotorDemanda


# ---------------------------------------------------------------------------
# Duration thresholds for application classification
# (these are the thresholds used by the standalone DimensionadorBESS; the
#  internal SimuladorBESS thresholds may differ slightly)
# ---------------------------------------------------------------------------
_DURACION_POTENCIA_MAX_H       = 1.0   # < 1 h  → POTENCIA
_DURACION_RASURADO_CORTO_MAX_H = 2.0   # 1–2 h  → RASURADO_CORTO
_DURACION_RASURADO_ENERGIA_MAX_H = 4.0 # 2–4 h  → RASURADO_ENERGIA
                                        # > 4 h  → DESPLAZAMIENTO

# Assumed operating days per year used for cycle-life estimation
_DIAS_OPERACION_ANIO = 250

# Column names produced by SimuladorBESS simulation methods
_COL_KWH_DESCARGA = "kWh_descarga_BESS"
_COL_KWH_CARGA    = "kWh_carga_BESS"


class DimensionadorBESS:
    """
    Technical BESS sizing calculator.

    Takes the interval-level simulation results produced by
    :class:`~bess.bess_dispatch.SimuladorBESS` and calculates definitive
    equipment sizing parameters including cycle-life estimates and
    application classification.

    No constructor arguments are required; all inputs are passed to
    :meth:`dimensionar` at call time.
    """

    # ------------------------------------------------------------------
    # Main public method
    # ------------------------------------------------------------------

    def dimensionar(
        self,
        df_simulado: pd.DataFrame,
        dod: float = 0.90,
        factor_eol: float = 0.80,
        eta_rt: float = 0.88,
        ciclos_maximos: int = 4000,
    ) -> dict:
        """
        Derive the complete BESS sizing from a simulation result DataFrame.

        The DataFrame must contain the columns produced by
        :meth:`SimuladorBESS.simular_peak_shaving_demanda` or
        :meth:`SimuladorBESS.simular_reduccion_energia_punta`:
        ``kWh_descarga_BESS`` and ``kWh_carga_BESS``.

        The method delegates the core sizing calculation to
        :meth:`SimuladorBESS.calcular_dimensionamiento` (using a temporary
        simulator configured with the supplied ``dod`` / ``factor_eol`` /
        ``eta_rt`` values) and then augments the result with cycle-life
        analytics.

        Parameters
        ----------
        df_simulado : pd.DataFrame
            Interval-level simulation output (all months combined).
        dod : float
            Depth of discharge (0–1).
        factor_eol : float
            End-of-life capacity factor (0–1).
        eta_rt : float
            Round-trip efficiency (0–1).
        ciclos_maximos : int
            Maximum full-cycle count for the chosen cell chemistry.
            Default 4 000 (typical LFP).

        Returns
        -------
        dict with keys:

        ``p_descarga_kw``
            Maximum discharge power observed in simulation (kW).
        ``p_carga_kw``
            Maximum charge power observed in simulation (kW).
        ``e_util_kwh``
            Usable energy dispatched (equivalent to ``e_descarga_util_kwh``
            from the base sizing).
        ``e_nominal_kwh``
            Nominal installed capacity after applying DoD and EoL factors (kWh).
        ``e_carga_total_kwh``
            Total energy drawn from the grid for charging (kWh).
        ``duracion_h``
            Storage duration: ``e_nominal_kwh / p_descarga_kw`` (hours).
        ``clasificacion``
            Application class: ``'POTENCIA'``, ``'RASURADO_CORTO'``,
            ``'RASURADO_ENERGIA'``, or ``'DESPLAZAMIENTO'``.
        ``ciclos_diarios_promedio``
            Average equivalent full discharge cycles per operating day.
        ``ciclos_anuales``
            Annualised equivalent full cycles.
        ``vida_util_estimada_anios``
            Estimated useful life in years.
        ``factor_utilizacion``
            Ratio of total energy discharged to nominal capacity times
            equivalent cycles (dimensionless utilisation metric).
        """
        # ---- Input validation ----
        required_cols = {_COL_KWH_DESCARGA, _COL_KWH_CARGA}
        missing = required_cols - set(df_simulado.columns)
        if missing:
            raise KeyError(
                f"Columnas requeridas no encontradas en df_simulado: {sorted(missing)}. "
                "Asegúrese de pasar la salida de "
                "SimuladorBESS.simular_peak_shaving_demanda() o "
                "simular_reduccion_energia_punta()."
            )

        dod = float(np.clip(dod, 0.01, 1.0))
        factor_eol = float(np.clip(factor_eol, 0.01, 1.0))
        eta_rt = float(np.clip(eta_rt, 0.01, 1.0))

        # ---- Delegate core sizing to SimuladorBESS ----
        # Build a temporary simulator configured with the supplied parameters
        # so that calcular_dimensionamiento uses the correct dod / factor_eol.
        _sim = SimuladorBESS(
            eficiencia_rt=eta_rt,
            dod=dod,
            factor_eol=factor_eol,
        )
        base_sizing = _sim.calcular_dimensionamiento(df_simulado)

        p_descarga_kw  = float(base_sizing.get("p_descarga_kw", 0.0))
        p_carga_kw     = float(base_sizing.get("p_carga_kw", 0.0))
        e_util_kwh     = float(base_sizing.get("e_descarga_util_kwh", 0.0))
        e_nominal_kwh  = float(base_sizing.get("e_nominal_kwh", 0.0))
        e_carga_total  = float(df_simulado[_COL_KWH_CARGA].sum())
        duracion_h     = float(base_sizing.get("duracion_h", 0.0))

        # Use DimensionadorBESS classification thresholds (may differ from
        # SimuladorBESS internal thresholds)
        clasificacion = self.clasificar_duracion(duracion_h)

        # ---- Cycle statistics ----
        kwh_descargados_total = float(df_simulado[_COL_KWH_DESCARGA].sum())

        # Estimate number of operating days from the interval count
        # (288 five-minute intervals per day)
        n_dias_simulados = max(len(df_simulado) / (24.0 * 12.0), 1.0)

        ciclos_equivalentes_total = (
            kwh_descargados_total / e_nominal_kwh
            if e_nominal_kwh > 0 else 0.0
        )
        ciclos_diarios_promedio = ciclos_equivalentes_total / n_dias_simulados
        ciclos_anuales = ciclos_diarios_promedio * _DIAS_OPERACION_ANIO

        # ---- Useful life ----
        vida_util_estimada_anios = self.calcular_vida_util(
            ciclos_anuales, ciclos_maximos=ciclos_maximos
        )

        # ---- Utilisation factor ----
        # Defined as: actual_energy_discharged / (nominal_capacity × cycles)
        capacidad_teorica = e_nominal_kwh * ciclos_equivalentes_total
        factor_utilizacion = (
            kwh_descargados_total / capacidad_teorica
            if capacidad_teorica > 0 else 0.0
        )

        return {
            "p_descarga_kw":             round(p_descarga_kw, 3),
            "p_carga_kw":                round(p_carga_kw, 3),
            "e_util_kwh":                round(e_util_kwh, 3),
            "e_nominal_kwh":             round(e_nominal_kwh, 3),
            "e_carga_total_kwh":         round(e_carga_total, 3),
            "duracion_h":                round(duracion_h, 4),
            "clasificacion":             clasificacion,
            "ciclos_diarios_promedio":   round(ciclos_diarios_promedio, 4),
            "ciclos_anuales":            round(ciclos_anuales, 2),
            "vida_util_estimada_anios":  round(vida_util_estimada_anios, 2)
                                         if vida_util_estimada_anios != float("inf")
                                         else float("inf"),
            "factor_utilizacion":        round(factor_utilizacion, 4),
        }

    # ------------------------------------------------------------------
    # Classification helpers
    # ------------------------------------------------------------------

    @staticmethod
    def clasificar_duracion(duracion_h: float) -> str:
        """
        Classify BESS application type by storage duration.

        Parameters
        ----------
        duracion_h : float
            Storage duration in hours (``e_nominal_kwh / p_descarga_kw``).

        Returns
        -------
        str
            One of:

            * ``'POTENCIA'``          – duration < 1 h
            * ``'RASURADO_CORTO'``    – 1 h ≤ duration < 2 h
            * ``'RASURADO_ENERGIA'``  – 2 h ≤ duration < 4 h
            * ``'DESPLAZAMIENTO'``    – duration ≥ 4 h
        """
        h = float(duracion_h)
        if h < _DURACION_POTENCIA_MAX_H:
            return "POTENCIA"
        elif h < _DURACION_RASURADO_CORTO_MAX_H:
            return "RASURADO_CORTO"
        elif h < _DURACION_RASURADO_ENERGIA_MAX_H:
            return "RASURADO_ENERGIA"
        else:
            return "DESPLAZAMIENTO"

    # ------------------------------------------------------------------

    @staticmethod
    def calcular_vida_util(
        ciclos_anuales: float,
        ciclos_maximos: int = 4000,
    ) -> float:
        """
        Estimate useful life in years.

        Formula: ``vida_util = ciclos_maximos / ciclos_anuales``

        Parameters
        ----------
        ciclos_anuales : float
            Annualised equivalent full discharge cycles.
        ciclos_maximos : int
            Total cycle count at end of life.  Default 4 000 (LFP chemistry).

        Returns
        -------
        float
            Estimated useful life in years.  Returns ``float('inf')`` when
            ``ciclos_anuales`` is zero or negative.
        """
        if ciclos_anuales <= 0.0:
            return float("inf")
        return float(ciclos_maximos) / float(ciclos_anuales)

    # ------------------------------------------------------------------
    # Human-readable summary
    # ------------------------------------------------------------------

    def resumen_tecnico(self, sizing: dict) -> str:
        """
        Produce a human-readable technical summary string from a sizing dict.

        Parameters
        ----------
        sizing : dict
            Output of :meth:`dimensionar`.

        Returns
        -------
        str
            Multi-line summary suitable for printing to a terminal or
            embedding in a report.
        """
        vida = sizing.get("vida_util_estimada_anios", 0.0)
        vida_str = (
            "sin ciclos (infinita)"
            if vida == float("inf")
            else f"{vida:.1f} años"
        )

        lines = [
            "=" * 58,
            "  DIMENSIONAMIENTO TÉCNICO BESS",
            "=" * 58,
            f"  Clasificación       : {sizing.get('clasificacion', 'N/D')}",
            f"  Potencia descarga   : {sizing.get('p_descarga_kw', 0.0):>10.1f} kW",
            f"  Potencia carga      : {sizing.get('p_carga_kw', 0.0):>10.1f} kW",
            f"  Energía útil        : {sizing.get('e_util_kwh', 0.0):>10.1f} kWh",
            f"  Energía nominal     : {sizing.get('e_nominal_kwh', 0.0):>10.1f} kWh",
            f"  Duración            : {sizing.get('duracion_h', 0.0):>10.2f} h",
            "-" * 58,
            f"  Carga total (sim.)  : {sizing.get('e_carga_total_kwh', 0.0):>10.1f} kWh",
            f"  Ciclos/día (prom.)  : {sizing.get('ciclos_diarios_promedio', 0.0):>10.3f}",
            f"  Ciclos/año          : {sizing.get('ciclos_anuales', 0.0):>10.1f}",
            f"  Vida útil estimada  : {vida_str}",
            f"  Factor utilización  : {sizing.get('factor_utilizacion', 0.0):>10.2%}",
            "=" * 58,
        ]
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Repr
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return "DimensionadorBESS()"
