"""
cfe_tariffs.py
==============
CFE (Comisión Federal de Electricidad) tariff rates for 2024.
Covers GDMTH, DIST, and DIT tariffs across regions 1-3 and both seasons.

All monetary values are in MXN (Mexican Pesos).
Energy rates in $/kWh, demand/capacity rates in $/kW, fixed charge in $/month.
"""

from __future__ import annotations
from typing import Dict, List, Optional


class TarifasCFE:
    """
    Static repository of CFE tariff rates for 2024.

    Tariff structures:
    - GDMTH: Gran Demanda Media Tensión Horaria
    - DIST:  Distribución (Medium Voltage Distribution)
    - DIT:   Distribución Interconectada de Transmisión

    Each rate dictionary contains:
        cargo_energia_base        ($/kWh)
        cargo_energia_intermedio  ($/kWh)
        cargo_energia_punta       ($/kWh)
        cargo_energia_semipunta   ($/kWh)  -- only DIT
        cargo_demanda_maxima      ($/kW/month)
        cargo_demanda_punta       ($/kW/month)
        cargo_demanda_distribucion($/kW/month)
        cargo_capacidad           ($/kW/month)
        cargo_fijo                ($/month)
    """

    # ------------------------------------------------------------------
    # GDMTH rates
    # ------------------------------------------------------------------
    _GDMTH: Dict[int, Dict[str, Dict[str, float]]] = {
        1: {
            "verano": {
                "cargo_energia_base":         0.850,
                "cargo_energia_intermedio":   1.120,
                "cargo_energia_punta":        3.450,
                "cargo_energia_semipunta":    0.000,   # not used in GDMTH
                "cargo_demanda_maxima":      85.00,
                "cargo_demanda_punta":      165.00,
                "cargo_demanda_distribucion": 42.00,
                "cargo_capacidad":            28.00,
                "cargo_fijo":               850.00,
            },
            "invierno": {
                "cargo_energia_base":         0.808,
                "cargo_energia_intermedio":   1.064,
                "cargo_energia_punta":        3.278,
                "cargo_energia_semipunta":    0.000,
                "cargo_demanda_maxima":      80.75,
                "cargo_demanda_punta":      156.75,
                "cargo_demanda_distribucion": 39.90,
                "cargo_capacidad":            26.60,
                "cargo_fijo":               850.00,
            },
        },
        2: {
            "verano": {
                "cargo_energia_base":         0.875,
                "cargo_energia_intermedio":   1.145,
                "cargo_energia_punta":        3.520,
                "cargo_energia_semipunta":    0.000,
                "cargo_demanda_maxima":      87.50,
                "cargo_demanda_punta":      170.00,
                "cargo_demanda_distribucion": 43.50,
                "cargo_capacidad":            29.00,
                "cargo_fijo":               870.00,
            },
            "invierno": {
                "cargo_energia_base":         0.831,
                "cargo_energia_intermedio":   1.088,
                "cargo_energia_punta":        3.344,
                "cargo_energia_semipunta":    0.000,
                "cargo_demanda_maxima":      83.13,
                "cargo_demanda_punta":      161.50,
                "cargo_demanda_distribucion": 41.33,
                "cargo_capacidad":            27.55,
                "cargo_fijo":               870.00,
            },
        },
        3: {
            "verano": {
                "cargo_energia_base":         0.895,
                "cargo_energia_intermedio":   1.175,
                "cargo_energia_punta":        3.610,
                "cargo_energia_semipunta":    0.000,
                "cargo_demanda_maxima":      90.00,
                "cargo_demanda_punta":      175.00,
                "cargo_demanda_distribucion": 44.50,
                "cargo_capacidad":            30.00,
                "cargo_fijo":               900.00,
            },
            "invierno": {
                "cargo_energia_base":         0.850,
                "cargo_energia_intermedio":   1.116,
                "cargo_energia_punta":        3.430,
                "cargo_energia_semipunta":    0.000,
                "cargo_demanda_maxima":      85.50,
                "cargo_demanda_punta":      166.25,
                "cargo_demanda_distribucion": 42.28,
                "cargo_capacidad":            28.50,
                "cargo_fijo":               900.00,
            },
        },
    }

    # ------------------------------------------------------------------
    # DIST rates  (medium-voltage distribution, includes semipunta)
    # ------------------------------------------------------------------
    _DIST: Dict[int, Dict[str, Dict[str, float]]] = {
        1: {
            "verano": {
                "cargo_energia_base":         0.780,
                "cargo_energia_intermedio":   1.050,
                "cargo_energia_semipunta":    1.280,
                "cargo_energia_punta":        3.180,
                "cargo_demanda_maxima":      78.00,
                "cargo_demanda_punta":      155.00,
                "cargo_demanda_distribucion": 38.00,
                "cargo_capacidad":            25.00,
                "cargo_fijo":               780.00,
            },
            "invierno": {
                "cargo_energia_base":         0.741,
                "cargo_energia_intermedio":   0.998,
                "cargo_energia_semipunta":    1.216,
                "cargo_energia_punta":        3.021,
                "cargo_demanda_maxima":      74.10,
                "cargo_demanda_punta":      147.25,
                "cargo_demanda_distribucion": 36.10,
                "cargo_capacidad":            23.75,
                "cargo_fijo":               780.00,
            },
        },
        2: {
            "verano": {
                "cargo_energia_base":         0.800,
                "cargo_energia_intermedio":   1.075,
                "cargo_energia_semipunta":    1.310,
                "cargo_energia_punta":        3.250,
                "cargo_demanda_maxima":      80.00,
                "cargo_demanda_punta":      158.00,
                "cargo_demanda_distribucion": 39.00,
                "cargo_capacidad":            26.00,
                "cargo_fijo":               800.00,
            },
            "invierno": {
                "cargo_energia_base":         0.760,
                "cargo_energia_intermedio":   1.021,
                "cargo_energia_semipunta":    1.245,
                "cargo_energia_punta":        3.088,
                "cargo_demanda_maxima":      76.00,
                "cargo_demanda_punta":      150.10,
                "cargo_demanda_distribucion": 37.05,
                "cargo_capacidad":            24.70,
                "cargo_fijo":               800.00,
            },
        },
        3: {
            "verano": {
                "cargo_energia_base":         0.820,
                "cargo_energia_intermedio":   1.100,
                "cargo_energia_semipunta":    1.340,
                "cargo_energia_punta":        3.320,
                "cargo_demanda_maxima":      82.00,
                "cargo_demanda_punta":      162.00,
                "cargo_demanda_distribucion": 40.00,
                "cargo_capacidad":            27.00,
                "cargo_fijo":               820.00,
            },
            "invierno": {
                "cargo_energia_base":         0.779,
                "cargo_energia_intermedio":   1.045,
                "cargo_energia_semipunta":    1.273,
                "cargo_energia_punta":        3.154,
                "cargo_demanda_maxima":      77.90,
                "cargo_demanda_punta":      153.90,
                "cargo_demanda_distribucion": 38.00,
                "cargo_capacidad":            25.65,
                "cargo_fijo":               820.00,
            },
        },
    }

    # ------------------------------------------------------------------
    # DIT rates  (Distribución Interconectada de Transmisión)
    # DIT operates at transmission voltage and has a semipunta period.
    # ------------------------------------------------------------------
    _DIT: Dict[int, Dict[str, Dict[str, float]]] = {
        1: {
            "verano": {
                "cargo_energia_base":         0.720,
                "cargo_energia_intermedio":   0.980,
                "cargo_energia_semipunta":    1.200,
                "cargo_energia_punta":        2.950,
                "cargo_demanda_maxima":      72.00,
                "cargo_demanda_punta":      145.00,
                "cargo_demanda_distribucion": 35.00,
                "cargo_capacidad":            22.00,
                "cargo_fijo":               720.00,
            },
            "invierno": {
                "cargo_energia_base":         0.684,
                "cargo_energia_intermedio":   0.931,
                "cargo_energia_semipunta":    1.140,
                "cargo_energia_punta":        2.803,
                "cargo_demanda_maxima":      68.40,
                "cargo_demanda_punta":      137.75,
                "cargo_demanda_distribucion": 33.25,
                "cargo_capacidad":            20.90,
                "cargo_fijo":               720.00,
            },
        },
        2: {
            "verano": {
                "cargo_energia_base":         0.740,
                "cargo_energia_intermedio":   1.005,
                "cargo_energia_semipunta":    1.230,
                "cargo_energia_punta":        3.020,
                "cargo_demanda_maxima":      74.00,
                "cargo_demanda_punta":      148.00,
                "cargo_demanda_distribucion": 36.00,
                "cargo_capacidad":            23.00,
                "cargo_fijo":               740.00,
            },
            "invierno": {
                "cargo_energia_base":         0.703,
                "cargo_energia_intermedio":   0.955,
                "cargo_energia_semipunta":    1.169,
                "cargo_energia_punta":        2.869,
                "cargo_demanda_maxima":      70.30,
                "cargo_demanda_punta":      140.60,
                "cargo_demanda_distribucion": 34.20,
                "cargo_capacidad":            21.85,
                "cargo_fijo":               740.00,
            },
        },
        3: {
            "verano": {
                "cargo_energia_base":         0.760,
                "cargo_energia_intermedio":   1.030,
                "cargo_energia_semipunta":    1.260,
                "cargo_energia_punta":        3.090,
                "cargo_demanda_maxima":      76.00,
                "cargo_demanda_punta":      151.00,
                "cargo_demanda_distribucion": 37.00,
                "cargo_capacidad":            24.00,
                "cargo_fijo":               760.00,
            },
            "invierno": {
                "cargo_energia_base":         0.722,
                "cargo_energia_intermedio":   0.979,
                "cargo_energia_semipunta":    1.197,
                "cargo_energia_punta":        2.936,
                "cargo_demanda_maxima":      72.20,
                "cargo_demanda_punta":      143.45,
                "cargo_demanda_distribucion": 35.15,
                "cargo_capacidad":            22.80,
                "cargo_fijo":               760.00,
            },
        },
    }

    # Lookup map: tariff name -> internal data dict
    _TARIFF_MAP: Dict[str, Dict] = {}  # populated after class body

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @classmethod
    def get_tariff(
        cls,
        tarifa: str,
        region: int,
        temporada: str,
    ) -> Dict[str, float]:
        """
        Return the rate dictionary for the requested tariff.

        Parameters
        ----------
        tarifa    : 'GDMTH', 'DIST', or 'DIT'  (case-insensitive)
        region    : 1, 2, or 3
        temporada : 'verano' or 'invierno'  (case-insensitive)

        Returns
        -------
        dict with keys:
            cargo_energia_base, cargo_energia_intermedio,
            cargo_energia_punta, cargo_energia_semipunta,
            cargo_demanda_maxima, cargo_demanda_punta,
            cargo_demanda_distribucion, cargo_capacidad, cargo_fijo

        Raises
        ------
        ValueError if any argument is invalid.
        """
        tarifa_key = tarifa.upper().strip()
        temporada_key = temporada.lower().strip()

        valid_tarifas = cls.list_tarifas()
        if tarifa_key not in valid_tarifas:
            raise ValueError(
                f"Tarifa '{tarifa}' no reconocida. "
                f"Opciones válidas: {valid_tarifas}"
            )

        valid_regiones = cls.list_regiones()
        if region not in valid_regiones:
            raise ValueError(
                f"Región '{region}' no válida. "
                f"Opciones válidas: {valid_regiones}"
            )

        valid_temporadas = ["verano", "invierno"]
        if temporada_key not in valid_temporadas:
            raise ValueError(
                f"Temporada '{temporada}' no válida. "
                f"Opciones válidas: {valid_temporadas}"
            )

        data_map = {
            "GDMTH": cls._GDMTH,
            "DIST":  cls._DIST,
            "DIT":   cls._DIT,
        }
        rates = data_map[tarifa_key][region][temporada_key]
        return dict(rates)  # return a copy

    @classmethod
    def list_tarifas(cls) -> List[str]:
        """Return a list of available tariff names."""
        return ["GDMTH", "DIST", "DIT"]

    @classmethod
    def list_regiones(cls) -> List[int]:
        """Return a list of available region numbers."""
        return [1, 2, 3]

    @classmethod
    def list_temporadas(cls) -> List[str]:
        """Return a list of available season names."""
        return ["verano", "invierno"]

    @classmethod
    def describe_tariff(cls, tarifa: str) -> str:
        """Return a human-readable description of a tariff."""
        descriptions = {
            "GDMTH": (
                "Gran Demanda Media Tensión Horaria: "
                "Applies to large consumers connected at medium voltage. "
                "Differentiates BASE, INTERMEDIO, and PUNTA energy periods."
            ),
            "DIST": (
                "Distribución: "
                "Medium-voltage distribution tariff. "
                "Includes BASE, INTERMEDIO, SEMIPUNTA, and PUNTA periods."
            ),
            "DIT": (
                "Distribución Interconectada de Transmisión: "
                "Transmission-voltage interconnection tariff. "
                "Lowest energy rates but highest demand charges. "
                "Includes BASE, INTERMEDIO, SEMIPUNTA, and PUNTA periods."
            ),
        }
        key = tarifa.upper().strip()
        if key not in descriptions:
            raise ValueError(f"Tarifa '{tarifa}' no reconocida.")
        return descriptions[key]
