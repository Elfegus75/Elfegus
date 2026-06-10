"""Tests for BESS simulation engine."""
import pytest
import pandas as pd
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bess.bess_dispatch import SimuladorBESS
from facthor.cfe_periods import CFETariffClassifier
from facthor.data_loader import CargadorPerfil

def make_classified_df():
    cargador = CargadorPerfil()
    df = cargador.generar_perfil_ejemplo(n_dias=30)
    clf = CFETariffClassifier('GDMTH', 1, 'NORTE')
    return clf.clasificar_dataframe(df, 'Timestamp')

def test_kwh_neto_no_negativo():
    df = make_classified_df()
    sim = SimuladorBESS()
    df_sim = sim.simular_peak_shaving_demanda(df, 'Empresa_1', 'Periodo_Tarifario', 0.20)
    assert (df_sim['kWh_neto'] >= -1e-6).all(), "kWh_neto should not be negative"

def test_no_carga_en_punta():
    df = make_classified_df()
    sim = SimuladorBESS(permitir_carga_punta=False)
    df_sim = sim.simular_peak_shaving_demanda(df, 'Empresa_1', 'Periodo_Tarifario', 0.20)
    punta_mask = df_sim['Periodo_Tarifario'] == 'PUNTA'
    assert (df_sim.loc[punta_mask, 'kWh_carga_BESS'] == 0).all()

def test_soc_dentro_limites():
    df = make_classified_df()
    sim = SimuladorBESS(soc_min=0.10, soc_max=0.90)
    df_sim = sim.simular_peak_shaving_demanda(df, 'Empresa_1', 'Periodo_Tarifario', 0.30)
    assert (df_sim['SOC'] >= sim.soc_min - 1e-6).all()
    assert (df_sim['SOC'] <= sim.soc_max + 1e-6).all()

def test_no_simultaneidad():
    df = make_classified_df()
    sim = SimuladorBESS()
    df_sim = sim.simular_peak_shaving_demanda(df, 'Empresa_1', 'Periodo_Tarifario', 0.20)
    mask = (df_sim['kWh_carga_BESS'] > 0) & (df_sim['kWh_descarga_BESS'] > 0)
    assert not mask.any(), "BESS cannot charge and discharge simultaneously"
