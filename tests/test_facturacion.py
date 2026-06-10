"""Tests for CFE billing calculation."""
import pytest
import pandas as pd
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from facthor.cfe_billing import CalculadorFacturacion
from facthor.cfe_periods import CFETariffClassifier
from facthor.data_loader import CargadorPerfil

def make_test_df(dias=30):
    cargador = CargadorPerfil()
    return cargador.generar_perfil_ejemplo(n_dias=dias)

def test_factura_no_negativa():
    df = make_test_df()
    clf = CFETariffClassifier('GDMTH', 1, 'NORTE')
    df = clf.clasificar_dataframe(df, 'Timestamp')
    calc = CalculadorFacturacion('GDMTH', 1, 'NORTE')
    factura = calc.calcular_factura(df, 'Empresa_1', col_timestamp='Timestamp')
    assert factura['total'] > 0

def test_iva_correcto():
    df = make_test_df()
    clf = CFETariffClassifier('GDMTH', 1, 'NORTE')
    df = clf.clasificar_dataframe(df, 'Timestamp')
    calc = CalculadorFacturacion('GDMTH', 1, 'NORTE')
    factura = calc.calcular_factura(df, 'Empresa_1', col_timestamp='Timestamp')
    assert abs(factura['iva'] - factura['subtotal'] * 0.16) < 0.01

def test_kwh_suma_correcta():
    df = make_test_df()
    clf = CFETariffClassifier('GDMTH', 1, 'NORTE')
    df = clf.clasificar_dataframe(df, 'Timestamp')
    calc = CalculadorFacturacion('GDMTH', 1, 'NORTE')
    factura = calc.calcular_factura(df, 'Empresa_1', col_timestamp='Timestamp')
    kwh_sum = factura['kwh_base'] + factura['kwh_intermedio'] + factura['kwh_punta']
    assert abs(kwh_sum - factura['kwh_total']) < 0.01
