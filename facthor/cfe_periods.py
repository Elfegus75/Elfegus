"""
cfe_periods.py
==============
CFE (Comisión Federal de Electricidad) billing period classifier.

Classifies each 5-minute (or arbitrary) timestamp into the appropriate
CFE tariff period: BASE, INTERMEDIO, PUNTA, or SEMIPUNTA.

Supports tariffs: GDMTH, DIST, DIT
Regions: 1, 2, 3
Divisions: NORTE, NORESTE, BAJIO, OCCIDENTAL, CENTRAL, ORIENTE, SUR, PENINSULAR

Season logic (standard CFE rule):
    VERANO  = April (4) – October (10)
    INVIERNO = November (11) – March (3)

Mexican federal holiday list covers 2023-2026 (Ley Federal del Trabajo Art. 74).
"""

from __future__ import annotations

import datetime
from typing import Dict, List, Optional, Set

import pandas as pd


# ---------------------------------------------------------------------------
# Mexican Federal Holidays 2023-2026
# ---------------------------------------------------------------------------
_FESTIVOS_FEDERALES: Set[datetime.date] = {
    # 2023
    datetime.date(2023, 1, 1),   # Año Nuevo
    datetime.date(2023, 2, 6),   # Constitución (1er lunes feb)
    datetime.date(2023, 3, 20),  # Natalicio Benito Juárez (3er lunes mar)
    datetime.date(2023, 5, 1),   # Día del Trabajo
    datetime.date(2023, 9, 16),  # Independencia
    datetime.date(2023, 11, 20), # Revolución (3er lunes nov)
    datetime.date(2023, 12, 25), # Navidad
    # 2024
    datetime.date(2024, 1, 1),   # Año Nuevo
    datetime.date(2024, 2, 5),   # Constitución (1er lunes feb)
    datetime.date(2024, 3, 18),  # Natalicio Benito Juárez (3er lunes mar)
    datetime.date(2024, 5, 1),   # Día del Trabajo
    datetime.date(2024, 9, 16),  # Independencia
    datetime.date(2024, 11, 18), # Revolución (3er lunes nov)
    datetime.date(2024, 12, 25), # Navidad
    # 2025
    datetime.date(2025, 1, 1),   # Año Nuevo
    datetime.date(2025, 2, 3),   # Constitución (1er lunes feb)
    datetime.date(2025, 3, 17),  # Natalicio Benito Juárez (3er lunes mar)
    datetime.date(2025, 5, 1),   # Día del Trabajo
    datetime.date(2025, 9, 16),  # Independencia
    datetime.date(2025, 11, 17), # Revolución (3er lunes nov)
    datetime.date(2025, 12, 25), # Navidad
    # 2026
    datetime.date(2026, 1, 1),   # Año Nuevo
    datetime.date(2026, 2, 2),   # Constitución (1er lunes feb)
    datetime.date(2026, 3, 16),  # Natalicio Benito Juárez (3er lunes mar)
    datetime.date(2026, 5, 1),   # Día del Trabajo
    datetime.date(2026, 9, 16),  # Independencia
    datetime.date(2026, 11, 16), # Revolución (3er lunes nov)
    datetime.date(2026, 12, 25), # Navidad
}

# Day-of-week names in Spanish (Monday=0 … Sunday=6)
_DIAS_SEMANA = [
    "LUNES", "MARTES", "MIÉRCOLES", "JUEVES",
    "VIERNES", "SÁBADO", "DOMINGO",
]

# ---------------------------------------------------------------------------
# Schedule definitions
# ---------------------------------------------------------------------------
# Each entry is a tuple: (start_hour_inclusive, end_hour_exclusive, period_name)
# Hours are integers (0-23).  end == 24 means midnight of the next day.
#
# Rules are evaluated in order; the first matching rule wins.
# A "weekday non-holiday" guard is applied before consulting these tables.
#
# For weekend / holiday timestamps, the period is always BASE regardless of
# the table, except for DIST/DIT which may have INTERMEDIO on weekends.
# ---------------------------------------------------------------------------

# GDMTH weekday schedule per (region, season).
# key: (region, temporada)  value: list of (start, end, periodo)
_GDMTH_WEEKDAY_SCHEDULE: Dict[tuple, List[tuple]] = {
    # Region 1 – verano
    (1, "verano"): [
        (18, 21, "PUNTA"),
        (10, 18, "INTERMEDIO"),
        (21, 22, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    # Region 1 – invierno
    (1, "invierno"): [
        (18, 21, "PUNTA"),
        (10, 18, "INTERMEDIO"),
        (21, 22, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    # Region 2 – verano  (PUNTA shifts to 20:00-22:00)
    (2, "verano"): [
        (20, 22, "PUNTA"),
        (10, 20, "INTERMEDIO"),
        (22, 23, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    # Region 2 – invierno
    (2, "invierno"): [
        (18, 21, "PUNTA"),
        (10, 18, "INTERMEDIO"),
        (21, 22, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    # Region 3 – verano
    (3, "verano"): [
        (19, 22, "PUNTA"),
        (10, 19, "INTERMEDIO"),
        (22, 23, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    # Region 3 – invierno
    (3, "invierno"): [
        (18, 21, "PUNTA"),
        (10, 18, "INTERMEDIO"),
        (21, 22, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
}

# DIST weekday schedule.  Includes SEMIPUNTA.
_DIST_WEEKDAY_SCHEDULE: Dict[tuple, List[tuple]] = {
    (1, "verano"): [
        (18, 21, "PUNTA"),
        (15, 18, "SEMIPUNTA"),
        (21, 22, "SEMIPUNTA"),
        (8,  15, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    (1, "invierno"): [
        (18, 21, "PUNTA"),
        (15, 18, "SEMIPUNTA"),
        (21, 22, "SEMIPUNTA"),
        (8,  15, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    (2, "verano"): [
        (20, 22, "PUNTA"),
        (17, 20, "SEMIPUNTA"),
        (22, 23, "SEMIPUNTA"),
        (8,  17, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    (2, "invierno"): [
        (18, 21, "PUNTA"),
        (15, 18, "SEMIPUNTA"),
        (21, 22, "SEMIPUNTA"),
        (8,  15, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    (3, "verano"): [
        (19, 22, "PUNTA"),
        (16, 19, "SEMIPUNTA"),
        (22, 23, "SEMIPUNTA"),
        (8,  16, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    (3, "invierno"): [
        (18, 21, "PUNTA"),
        (15, 18, "SEMIPUNTA"),
        (21, 22, "SEMIPUNTA"),
        (8,  15, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
}

# DIT weekday schedule.  Same structure as DIST but slightly shifted.
_DIT_WEEKDAY_SCHEDULE: Dict[tuple, List[tuple]] = {
    (1, "verano"): [
        (18, 21, "PUNTA"),
        (14, 18, "SEMIPUNTA"),
        (21, 22, "SEMIPUNTA"),
        (7,  14, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    (1, "invierno"): [
        (18, 21, "PUNTA"),
        (14, 18, "SEMIPUNTA"),
        (21, 22, "SEMIPUNTA"),
        (7,  14, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    (2, "verano"): [
        (20, 22, "PUNTA"),
        (16, 20, "SEMIPUNTA"),
        (22, 23, "SEMIPUNTA"),
        (7,  16, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    (2, "invierno"): [
        (18, 21, "PUNTA"),
        (14, 18, "SEMIPUNTA"),
        (21, 22, "SEMIPUNTA"),
        (7,  14, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    (3, "verano"): [
        (19, 22, "PUNTA"),
        (15, 19, "SEMIPUNTA"),
        (22, 23, "SEMIPUNTA"),
        (7,  15, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
    (3, "invierno"): [
        (18, 21, "PUNTA"),
        (14, 18, "SEMIPUNTA"),
        (21, 22, "SEMIPUNTA"),
        (7,  14, "INTERMEDIO"),
        (0,  24, "BASE"),
    ],
}

# Weekend / holiday schedules per tariff.
# GDMTH: everything is BASE on non-weekdays.
# DIST / DIT: allow INTERMEDIO during daytime on Saturdays (not Sundays/holidays).
_GDMTH_WEEKEND_SCHEDULE: List[tuple] = [
    (0, 24, "BASE"),
]

_DIST_SATURDAY_SCHEDULE: List[tuple] = [
    (8, 18, "INTERMEDIO"),
    (0, 24, "BASE"),
]

_DIST_SUNDAY_HOLIDAY_SCHEDULE: List[tuple] = [
    (0, 24, "BASE"),
]

_DIT_SATURDAY_SCHEDULE: List[tuple] = [
    (7, 18, "INTERMEDIO"),
    (0, 24, "BASE"),
]

_DIT_SUNDAY_HOLIDAY_SCHEDULE: List[tuple] = [
    (0, 24, "BASE"),
]


def _apply_schedule(hour: int, schedule: List[tuple]) -> str:
    """
    Evaluate an ordered schedule list and return the matching period name.

    Parameters
    ----------
    hour     : integer hour (0-23)
    schedule : list of (start_inclusive, end_exclusive, period_name)
               Use end=24 to cover through 23:59.

    Returns
    -------
    Period name string; raises RuntimeError if no rule matches.
    """
    for start, end, periodo in schedule:
        end_cmp = 24 if end == 24 else end
        if start <= hour < end_cmp:
            return periodo
    # Fallback – should not happen with a well-formed schedule ending in (0,24,…)
    raise RuntimeError(
        f"No matching period found for hour={hour} in schedule={schedule}"
    )


def _hour_block_label(hour: int, schedule: List[tuple]) -> str:
    """
    Return a human-readable time-block label like '18:00-21:00' for the
    schedule entry that covers *hour*.
    """
    for start, end, _ in schedule:
        end_cmp = 24 if end == 24 else end
        if start <= hour < end_cmp:
            end_label = "00:00" if end == 24 else f"{end:02d}:00"
            return f"{start:02d}:00-{end_label}"
    return f"{hour:02d}:00-{hour + 1:02d}:00"


# ---------------------------------------------------------------------------
# Main classifier class
# ---------------------------------------------------------------------------

class CFETariffClassifier:
    """
    Classifies timestamps into CFE billing periods.

    Parameters
    ----------
    tarifa   : 'GDMTH', 'DIST', or 'DIT'
    region   : 1, 2, or 3
    division : CFE division name (informational; affects region lookup if needed)
    """

    _VALID_TARIFAS = {"GDMTH", "DIST", "DIT"}
    _VALID_REGIONES = {1, 2, 3}

    def __init__(
        self,
        tarifa: str = "GDMTH",
        region: int = 1,
        division: str = "NORTE",
    ) -> None:
        tarifa_key = tarifa.upper().strip()
        if tarifa_key not in self._VALID_TARIFAS:
            raise ValueError(
                f"Tarifa '{tarifa}' no válida. "
                f"Opciones: {sorted(self._VALID_TARIFAS)}"
            )
        if region not in self._VALID_REGIONES:
            raise ValueError(
                f"Región '{region}' no válida. "
                f"Opciones: {sorted(self._VALID_REGIONES)}"
            )

        self.tarifa: str = tarifa_key
        self.region: int = region
        self.division: str = division.upper().strip()

        # Select the correct schedule tables for this tariff
        if self.tarifa == "GDMTH":
            self._weekday_schedules = _GDMTH_WEEKDAY_SCHEDULE
        elif self.tarifa == "DIST":
            self._weekday_schedules = _DIST_WEEKDAY_SCHEDULE
        else:  # DIT
            self._weekday_schedules = _DIT_WEEKDAY_SCHEDULE

    # ------------------------------------------------------------------
    # Season helpers
    # ------------------------------------------------------------------

    @staticmethod
    def es_verano(mes: int) -> bool:
        """
        Return True if *mes* (1-12) falls within the VERANO season.
        VERANO = April (4) through October (10).
        INVIERNO = November (11) through March (3).
        """
        if not 1 <= mes <= 12:
            raise ValueError(f"Mes '{mes}' fuera de rango 1-12.")
        return 4 <= mes <= 10

    def _temporada(self, mes: int) -> str:
        return "verano" if self.es_verano(mes) else "invierno"

    # ------------------------------------------------------------------
    # Holiday / weekday helpers
    # ------------------------------------------------------------------

    @staticmethod
    def es_festivo(fecha: datetime.date) -> bool:
        """Return True if *fecha* is a Mexican federal holiday."""
        return fecha in _FESTIVOS_FEDERALES

    @staticmethod
    def _is_working_weekday(fecha: datetime.date) -> bool:
        """Return True if *fecha* is a Monday-Friday AND not a federal holiday."""
        return fecha.weekday() < 5 and fecha not in _FESTIVOS_FEDERALES

    # ------------------------------------------------------------------
    # Core classification
    # ------------------------------------------------------------------

    def clasificar_timestamp(self, dt: datetime.datetime) -> Dict:
        """
        Classify a single timestamp into its CFE billing period.

        Parameters
        ----------
        dt : datetime.datetime (timezone-naive assumed to be local Mexico time)

        Returns
        -------
        dict with keys:
            periodo         : 'BASE' | 'INTERMEDIO' | 'PUNTA' | 'SEMIPUNTA'
            temporalidad    : 'VERANO' | 'INVIERNO'
            es_festivo      : bool
            dia_semana      : str  ('LUNES' … 'DOMINGO')
            bloque_horario  : str  e.g. '18:00-21:00'
        """
        fecha: datetime.date = dt.date()
        hora: int = dt.hour
        mes: int = dt.month
        dow: int = dt.weekday()  # 0=Monday … 6=Sunday

        temporada_key = self._temporada(mes)
        temporalidad_label = temporada_key.upper()
        festivo = self.es_festivo(fecha)
        dia_semana_label = _DIAS_SEMANA[dow]

        sched_key = (self.region, temporada_key)

        # Determine which schedule to use
        if self._is_working_weekday(fecha):
            schedule = self._weekday_schedules[sched_key]
        else:
            # Non-working day
            if self.tarifa == "GDMTH":
                schedule = _GDMTH_WEEKEND_SCHEDULE
            elif self.tarifa == "DIST":
                if dow == 5 and not festivo:  # Saturday, non-holiday
                    schedule = _DIST_SATURDAY_SCHEDULE
                else:
                    schedule = _DIST_SUNDAY_HOLIDAY_SCHEDULE
            else:  # DIT
                if dow == 5 and not festivo:
                    schedule = _DIT_SATURDAY_SCHEDULE
                else:
                    schedule = _DIT_SUNDAY_HOLIDAY_SCHEDULE

        periodo = _apply_schedule(hora, schedule)
        bloque = _hour_block_label(hora, schedule)

        return {
            "periodo": periodo,
            "temporalidad": temporalidad_label,
            "es_festivo": festivo,
            "dia_semana": dia_semana_label,
            "bloque_horario": bloque,
        }

    # ------------------------------------------------------------------
    # DataFrame classification
    # ------------------------------------------------------------------

    def clasificar_dataframe(
        self,
        df: pd.DataFrame,
        col_timestamp: str = "Timestamp",
    ) -> pd.DataFrame:
        """
        Add CFE billing period columns to a copy of *df*.

        The column *col_timestamp* must contain datetime-like values.
        If the column is not already datetime dtype, it will be coerced
        with ``pd.to_datetime``.

        New columns added
        -----------------
        Periodo_Tarifario   : str  – 'BASE' | 'INTERMEDIO' | 'PUNTA' | 'SEMIPUNTA'
        Temporalidad        : str  – 'VERANO' | 'INVIERNO'
        Es_Festivo          : bool
        Dia_Semana          : str  – 'LUNES' … 'DOMINGO'
        Bloque_Horario      : str  – e.g. '18:00-21:00'

        Parameters
        ----------
        df            : input DataFrame (not modified in place)
        col_timestamp : name of the timestamp column (default 'Timestamp')

        Returns
        -------
        New DataFrame with the five additional columns appended.
        """
        if col_timestamp not in df.columns:
            raise KeyError(
                f"Column '{col_timestamp}' not found in DataFrame. "
                f"Available columns: {list(df.columns)}"
            )

        result = df.copy()

        # Ensure datetime type
        if not pd.api.types.is_datetime64_any_dtype(result[col_timestamp]):
            result[col_timestamp] = pd.to_datetime(result[col_timestamp])

        ts_series: pd.Series = result[col_timestamp]

        # Pre-extract components as numpy arrays for speed
        months = ts_series.dt.month.to_numpy()
        hours = ts_series.dt.hour.to_numpy()
        weekdays = ts_series.dt.dayofweek.to_numpy()  # 0=Mon … 6=Sun
        dates = ts_series.dt.date.tolist()

        n = len(result)
        periodos = [""] * n
        temporalidades = [""] * n
        festivos = [False] * n
        dias = [""] * n
        bloques = [""] * n

        tarifa = self.tarifa
        region = self.region
        weekday_schedules = self._weekday_schedules

        for i in range(n):
            mes = int(months[i])
            hora = int(hours[i])
            dow = int(weekdays[i])
            fecha = dates[i]

            temporada_key = "verano" if 4 <= mes <= 10 else "invierno"
            festivo = fecha in _FESTIVOS_FEDERALES
            sched_key = (region, temporada_key)

            working = dow < 5 and not festivo

            if working:
                schedule = weekday_schedules[sched_key]
            else:
                if tarifa == "GDMTH":
                    schedule = _GDMTH_WEEKEND_SCHEDULE
                elif tarifa == "DIST":
                    schedule = (
                        _DIST_SATURDAY_SCHEDULE
                        if dow == 5 and not festivo
                        else _DIST_SUNDAY_HOLIDAY_SCHEDULE
                    )
                else:
                    schedule = (
                        _DIT_SATURDAY_SCHEDULE
                        if dow == 5 and not festivo
                        else _DIT_SUNDAY_HOLIDAY_SCHEDULE
                    )

            periodo = _apply_schedule(hora, schedule)
            bloque = _hour_block_label(hora, schedule)

            periodos[i] = periodo
            temporalidades[i] = temporada_key.upper()
            festivos[i] = festivo
            dias[i] = _DIAS_SEMANA[dow]
            bloques[i] = bloque

        result["Periodo_Tarifario"] = periodos
        result["Temporalidad"] = temporalidades
        result["Es_Festivo"] = festivos
        result["Dia_Semana"] = dias
        result["Bloque_Horario"] = bloques

        return result

    # ------------------------------------------------------------------
    # Convenience / introspection
    # ------------------------------------------------------------------

    def get_schedule(self, temporada: str) -> Dict[str, List[tuple]]:
        """
        Return the weekday and non-weekday schedules for the configured
        tariff/region and the requested season.

        Parameters
        ----------
        temporada : 'verano' or 'invierno'

        Returns
        -------
        dict with keys 'weekday', 'saturday', 'sunday_holiday'
        """
        temporada_key = temporada.lower().strip()
        if temporada_key not in ("verano", "invierno"):
            raise ValueError(
                f"Temporada '{temporada}' no válida. "
                "Opciones: 'verano', 'invierno'"
            )
        sched_key = (self.region, temporada_key)
        weekday = self._weekday_schedules[sched_key]

        if self.tarifa == "GDMTH":
            saturday = _GDMTH_WEEKEND_SCHEDULE
            sunday_holiday = _GDMTH_WEEKEND_SCHEDULE
        elif self.tarifa == "DIST":
            saturday = _DIST_SATURDAY_SCHEDULE
            sunday_holiday = _DIST_SUNDAY_HOLIDAY_SCHEDULE
        else:
            saturday = _DIT_SATURDAY_SCHEDULE
            sunday_holiday = _DIT_SUNDAY_HOLIDAY_SCHEDULE

        return {
            "weekday": weekday,
            "saturday": saturday,
            "sunday_holiday": sunday_holiday,
        }

    def __repr__(self) -> str:
        return (
            f"CFETariffClassifier("
            f"tarifa={self.tarifa!r}, "
            f"region={self.region}, "
            f"division={self.division!r})"
        )
