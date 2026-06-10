"""
data_loader.py
==============
Loads, validates and normalises 5-minute kWh consumption profiles.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
INTERVALO_MINUTOS = 5
REGISTROS_POR_HORA = 60 // INTERVALO_MINUTOS          # 12
REGISTROS_POR_DIA  = REGISTROS_POR_HORA * 24           # 288
REGISTROS_MES_MIN  = REGISTROS_POR_DIA * 28            # shortest month
REGISTROS_MES_MAX  = REGISTROS_POR_DIA * 31

# Candidate timestamp column name fragments (lower-case)
_TIMESTAMP_HINTS = (
    "timestamp", "fecha", "date", "datetime", "time", "hora", "periodo",
    "fh", "dt",
)


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _detectar_columna_timestamp(df: pd.DataFrame) -> Optional[str]:
    """Return the first column whose name contains a timestamp hint."""
    for col in df.columns:
        for hint in _TIMESTAMP_HINTS:
            if hint in col.lower():
                return col
    # Fallback: first column that can be parsed as datetime
    for col in df.columns:
        try:
            pd.to_datetime(df[col].dropna().iloc[:5])
            return col
        except Exception:
            continue
    return None


def _calcular_intervalo_minutos(timestamps: pd.Series) -> int:
    """Infer the most common interval (in minutes) from a datetime Series."""
    diffs = timestamps.sort_values().diff().dropna()
    if diffs.empty:
        return INTERVALO_MINUTOS
    mediana = diffs.median()
    return max(1, int(round(mediana.total_seconds() / 60)))


# ---------------------------------------------------------------------------
# Main class
# ---------------------------------------------------------------------------

class CargadorPerfil:
    """Loads, validates and normalises 5-min kWh consumption profiles."""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def cargar_csv(
        self,
        ruta: str,
        col_timestamp: Optional[str] = None,
        encoding: str = "utf-8",
    ) -> pd.DataFrame:
        """
        Load a CSV file and return a cleaned DataFrame.

        Parameters
        ----------
        ruta:
            Path to the CSV file.
        col_timestamp:
            Name of the timestamp column.  When *None* the method tries to
            auto-detect it.
        encoding:
            File encoding (default ``'utf-8'``).

        Returns
        -------
        pd.DataFrame
            DataFrame with the timestamp column parsed as ``datetime64``,
            sorted chronologically and with the index reset.

        Raises
        ------
        FileNotFoundError
            If *ruta* does not point to an existing file.
        ValueError
            If no timestamp column can be identified.
        """
        path = Path(ruta)
        if not path.is_file():
            raise FileNotFoundError(f"No se encontró el archivo: {ruta}")

        # Try UTF-8 first; fall back to latin-1 which handles most Spanish files
        for enc in (encoding, "latin-1", "utf-8-sig"):
            try:
                df = pd.read_csv(path, encoding=enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError(f"No se pudo leer el archivo con los encodings intentados: {ruta}")

        # Strip whitespace from column names
        df.columns = [c.strip() for c in df.columns]

        # Detect timestamp column
        if col_timestamp is None:
            col_timestamp = _detectar_columna_timestamp(df)
            if col_timestamp is None:
                raise ValueError(
                    "No se pudo detectar la columna de timestamp. "
                    "Especifique 'col_timestamp' explícitamente."
                )
            logger.info("Columna timestamp detectada automáticamente: '%s'", col_timestamp)

        # Parse timestamp
        df[col_timestamp] = pd.to_datetime(df[col_timestamp], errors="coerce")
        n_nulos_ts = df[col_timestamp].isna().sum()
        if n_nulos_ts:
            logger.warning(
                "%d filas eliminadas por timestamp no parseable.", n_nulos_ts
            )
            df = df.dropna(subset=[col_timestamp])

        # Sort and reset index
        df = df.sort_values(col_timestamp).reset_index(drop=True)

        # Coerce numeric columns
        empresas = self.detectar_empresas(df)
        for col in empresas:
            df[col] = pd.to_numeric(df[col], errors="coerce")

        logger.info(
            "CSV cargado: %d registros, %d columnas numéricas.", len(df), len(empresas)
        )
        return df

    # ------------------------------------------------------------------

    def validar_perfil(self, df: pd.DataFrame, col_timestamp: str) -> dict:
        """
        Validate a consumption profile DataFrame.

        Returns
        -------
        dict with keys:
            valido, errores, advertencias, n_registros, periodo_inicio,
            periodo_fin, intervalo_minutos, empresas, meses_completos,
            pct_vacios.
        """
        errores: list[str] = []
        advertencias: list[str] = []

        if col_timestamp not in df.columns:
            errores.append(f"Columna '{col_timestamp}' no existe en el DataFrame.")
            return {
                "valido": False,
                "errores": errores,
                "advertencias": advertencias,
                "n_registros": 0,
                "periodo_inicio": None,
                "periodo_fin": None,
                "intervalo_minutos": None,
                "empresas": [],
                "meses_completos": 0,
                "pct_vacios": None,
            }

        ts = pd.to_datetime(df[col_timestamp], errors="coerce")

        # --- Timestamp issues ---
        n_ts_nulos = ts.isna().sum()
        if n_ts_nulos:
            errores.append(f"{n_ts_nulos} timestamps no válidos (NaT).")

        ts_validos = ts.dropna().sort_values()
        n_registros = len(ts_validos)

        if n_registros == 0:
            errores.append("No hay registros con timestamp válido.")
            return {
                "valido": False,
                "errores": errores,
                "advertencias": advertencias,
                "n_registros": 0,
                "periodo_inicio": None,
                "periodo_fin": None,
                "intervalo_minutos": None,
                "empresas": [],
                "meses_completos": 0,
                "pct_vacios": None,
            }

        periodo_inicio = ts_validos.iloc[0].to_pydatetime()
        periodo_fin = ts_validos.iloc[-1].to_pydatetime()

        # --- Interval ---
        intervalo = _calcular_intervalo_minutos(ts_validos)
        if intervalo != INTERVALO_MINUTOS:
            advertencias.append(
                f"Intervalo detectado: {intervalo} min (se esperaban {INTERVALO_MINUTOS} min)."
            )

        # --- Duplicates ---
        n_dup = ts_validos.duplicated().sum()
        if n_dup:
            advertencias.append(f"{n_dup} timestamps duplicados.")

        # --- Gap detection ---
        diffs = ts_validos.diff().dropna()
        expected_delta = pd.Timedelta(minutes=INTERVALO_MINUTOS)
        gaps = diffs[diffs > expected_delta * 1.5]
        if not gaps.empty:
            advertencias.append(
                f"{len(gaps)} salto(s) temporal(es) detectado(s) "
                f"(mayor a {int(INTERVALO_MINUTOS * 1.5)} min)."
            )

        # --- Numeric / empresa columns ---
        empresas = self.detectar_empresas(df)
        if not empresas:
            errores.append("No se encontraron columnas numéricas (empresas).")

        # --- Missing values ---
        if empresas:
            total_celdas = len(df) * len(empresas)
            total_vacios = df[empresas].isna().sum().sum()
            pct_vacios = round(100.0 * total_vacios / max(total_celdas, 1), 2)
            if pct_vacios > 10:
                advertencias.append(
                    f"Alto porcentaje de valores vacíos: {pct_vacios:.1f}%."
                )
        else:
            pct_vacios = None

        # --- Negative values ---
        if empresas:
            neg = (df[empresas] < 0).any().any()
            if neg:
                advertencias.append("Se detectaron valores negativos de consumo.")

        # --- Complete months ---
        meses_completos = self._contar_meses_completos(ts_validos)

        if meses_completos == 0:
            advertencias.append(
                "No se encontró ningún mes calendario completo en los datos."
            )

        return {
            "valido": len(errores) == 0,
            "errores": errores,
            "advertencias": advertencias,
            "n_registros": n_registros,
            "periodo_inicio": periodo_inicio,
            "periodo_fin": periodo_fin,
            "intervalo_minutos": intervalo,
            "empresas": empresas,
            "meses_completos": meses_completos,
            "pct_vacios": pct_vacios,
        }

    # ------------------------------------------------------------------

    def normalizar(self, df: pd.DataFrame, col_timestamp: str) -> pd.DataFrame:
        """
        Return a normalised DataFrame with derived time columns added.

        Added columns
        -------------
        Timestamp_original   – original parsed datetime
        Timestamp_ajustado   – rounded to nearest 5-min boundary
        Anio                 – int year
        Mes                  – int month (1-12)
        Anio_Mes             – str "YYYY-MM"
        Dia_Semana           – int 0 (Mon) … 6 (Sun)
        All original numeric columns are preserved unchanged.
        """
        out = df.copy()
        out["Timestamp_original"] = pd.to_datetime(out[col_timestamp], errors="coerce")

        # Round to nearest 5-minute boundary
        freq = f"{INTERVALO_MINUTOS}min"
        out["Timestamp_ajustado"] = (
            out["Timestamp_original"]
            .dt.round(freq)
        )

        out["Anio"]       = out["Timestamp_ajustado"].dt.year
        out["Mes"]        = out["Timestamp_ajustado"].dt.month
        out["Anio_Mes"]   = out["Timestamp_ajustado"].dt.strftime("%Y-%m")
        out["Dia_Semana"] = out["Timestamp_ajustado"].dt.dayofweek  # 0=Mon … 6=Sun

        # Keep original timestamp column plus new meta columns first
        meta_cols = [
            col_timestamp,
            "Timestamp_original",
            "Timestamp_ajustado",
            "Anio",
            "Mes",
            "Anio_Mes",
            "Dia_Semana",
        ]
        empresas = self.detectar_empresas(df)
        col_order = meta_cols + [c for c in empresas if c not in meta_cols]
        extra = [c for c in out.columns if c not in col_order]
        out = out[col_order + extra]

        return out.reset_index(drop=True)

    # ------------------------------------------------------------------

    def detectar_empresas(self, df: pd.DataFrame) -> list[str]:
        """Return list of numeric columns (assumed to be company load columns)."""
        return [
            col for col in df.columns
            if pd.api.types.is_numeric_dtype(df[col])
        ]

    # ------------------------------------------------------------------

    def imputar_vacios(
        self,
        df: pd.DataFrame,
        cols: list[str],
        metodo: str = "interpolacion",
    ) -> pd.DataFrame:
        """
        Fill NaN values in *cols*.

        Parameters
        ----------
        metodo:
            ``'interpolacion'`` – linear interpolation (default).
            ``'ffill'``         – forward-fill (last valid observation carried forward).
        """
        out = df.copy()
        metodo = metodo.lower().strip()

        for col in cols:
            if col not in out.columns:
                logger.warning("Columna '%s' no encontrada para imputar.", col)
                continue

            n_antes = out[col].isna().sum()
            if n_antes == 0:
                continue

            if metodo in ("interpolacion", "interpolacion_lineal", "linear"):
                out[col] = out[col].interpolate(method="linear", limit_direction="both")
            elif metodo in ("ffill", "forward_fill", "relleno_adelante"):
                out[col] = out[col].ffill().bfill()
            else:
                raise ValueError(
                    f"Método de imputación desconocido: '{metodo}'. "
                    "Use 'interpolacion' o 'ffill'."
                )

            n_despues = out[col].isna().sum()
            logger.info(
                "Columna '%s': %d NaN → %d NaN (método=%s).",
                col, n_antes, n_despues, metodo,
            )

        return out

    # ------------------------------------------------------------------

    def generar_perfil_ejemplo(
        self,
        n_dias: int = 30,
        empresa: str = "Empresa_1",
    ) -> pd.DataFrame:
        """
        Generate a synthetic 5-minute kWh profile for testing.

        Consumption model
        -----------------
        * Base load:      ~20 kWh per interval
        * Business hours (08:00–18:00): +60% above base
        * Peak period  (18:00–21:00): +90% above base (highest demand)
        * Night         (21:00–08:00): base only
        * Weekends:      30% reduction on top of schedule
        * Random noise:  ±10%

        Returns
        -------
        pd.DataFrame with columns [Timestamp, empresa].
        """
        rng = np.random.default_rng(seed=42)

        # Build timestamp index
        inicio = pd.Timestamp("2024-01-01 00:00:00")
        n_intervalos = n_dias * REGISTROS_POR_DIA
        timestamps = pd.date_range(start=inicio, periods=n_intervalos, freq=f"{INTERVALO_MINUTOS}min")

        base_kwh   = 20.0   # kWh per 5-min interval at base load
        consumos: list[float] = []

        for ts in timestamps:
            hora     = ts.hour + ts.minute / 60.0
            es_finde = ts.dayofweek >= 5  # Sat/Sun

            # Hourly multiplier
            if 8.0 <= hora < 18.0:
                mult = 1.60
            elif 18.0 <= hora < 21.0:
                mult = 1.90   # peak period
            else:
                mult = 1.00   # night / early morning

            # Weekend reduction
            if es_finde:
                mult *= 0.70

            # Random noise ±10%
            ruido = 1.0 + rng.uniform(-0.10, 0.10)

            consumos.append(round(base_kwh * mult * ruido, 4))

        df = pd.DataFrame({"Timestamp": timestamps, empresa: consumos})
        return df

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _contar_meses_completos(ts_series: pd.Series) -> int:
        """Count how many calendar months are fully covered by *ts_series*."""
        if ts_series.empty:
            return 0

        ts = ts_series.sort_values()
        conteo = 0

        for (anio, mes), grupo in ts.groupby([ts.dt.year, ts.dt.month]):
            # Expected number of 5-min intervals in this month
            dias_en_mes = pd.Timestamp(anio, mes, 1).days_in_month
            esperados   = dias_en_mes * REGISTROS_POR_DIA
            # Allow 1% tolerance (e.g. daylight-saving transitions)
            if len(grupo) >= math.floor(esperados * 0.99):
                conteo += 1

        return conteo
