"""Tests for rolling demand calculation."""
import pytest
import pandas as pd
import numpy as np
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from facthor.cfe_demand import MotorDemanda, calcular_demanda_rolada_serie


def test_formula_basica():
    """kW_rolada = 4 * (kWh_i + kWh_i-1 + kWh_i-2)"""
    serie = pd.Series([10.0, 10.0, 10.0])
    resultado = calcular_demanda_rolada_serie(serie)
    assert resultado.iloc[2] == 120.0, f"Expected 120, got {resultado.iloc[2]}"


def test_primeros_intervalos():
    """First two intervals handled correctly."""
    serie = pd.Series([10.0, 10.0, 10.0, 10.0])
    resultado = calcular_demanda_rolada_serie(serie)
    assert len(resultado) == 4
    assert not resultado.isnull().any()


def test_cero_consumo():
    serie = pd.Series([0.0, 0.0, 0.0])
    resultado = calcular_demanda_rolada_serie(serie)
    assert (resultado == 0).all()


def test_valores_variables():
    serie = pd.Series([5.0, 10.0, 15.0])
    resultado = calcular_demanda_rolada_serie(serie)
    assert resultado.iloc[2] == 4 * (15 + 10 + 5)
