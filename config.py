# config.py
# Global configuration constants for BESS-CFE Simulator

# Default BESS parameters
DEFAULT_BESS_PARAMS = {
    'eficiencia_rt': 0.88,
    'dod': 0.90,
    'factor_eol': 0.80,
    'soc_inicial': 0.50,
    'soc_min': 0.10,
    'soc_max': 0.90,
    'permitir_carga_punta': False,
    'permitir_predescarga': True,
}

# Default economic parameters
DEFAULT_ECONOMIC_PARAMS = {
    'costo_bateria_usd_kwh': 280.0,
    'costo_pcs_usd_kw': 120.0,
    'costos_fijos_usd': 5000.0,
    'tipo_cambio': 17.5,
    'opex_anual_pct': 0.02,
    'inflacion_tarifa_anual': 0.06,
    'tasa_descuento': 0.12,
    'vida_util_anios': 15,
    'degradacion_anual': 0.02,
}

# CFE configuration
CFE_CONFIG = {
    'tarifas_disponibles': ['GDMTH', 'DIST', 'DIT'],
    'regiones_disponibles': [1, 2, 3],
    'divisiones': ['NORTE', 'NORESTE', 'NOROESTE', 'BAJIO', 'JALISCO', 'CENTRO', 'ORIENTE', 'SUR', 'PENINSULAR'],
    'iva': 0.16,
    'intervalo_minutos': 5,
}

# Output paths
PATHS = {
    'perfiles': 'data/perfiles/',
    'tarifas': 'data/tarifas/',
    'plantillas': 'data/plantillas/',
    'reportes': 'output/reportes_excel/',
    'perfiles_bess': 'output/perfiles_bess/',
    'logs': 'output/logs/',
}
