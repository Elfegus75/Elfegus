"""
economic_engine.py
==================
Financial evaluation of BESS (Battery Energy Storage System) investment.

Uses numpy for NPV / IRR calculations.  All monetary amounts are in MXN
unless the variable name carries the suffix ``_usd``.
"""

from __future__ import annotations

import logging
from typing import Optional

import numpy as np
import pandas as pd
from numpy_financial import irr as _np_irr, npv as _np_npv

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Fallback if numpy_financial is not installed — use numpy's built-in
# (numpy >= 1.17 removed financial functions, but keep backward compat)
# ---------------------------------------------------------------------------
try:
    from numpy_financial import irr as _np_irr, npv as _np_npv  # noqa: F811
except ImportError:
    try:
        _np_irr = np.irr  # type: ignore[attr-defined]
        _np_npv = np.npv  # type: ignore[attr-defined]
    except AttributeError:
        # Last resort: pure-numpy implementations
        def _np_npv(rate: float, values) -> float:  # type: ignore[misc]
            values = np.asarray(values, dtype=float)
            t = np.arange(len(values))
            return float(np.sum(values / (1.0 + rate) ** t))

        def _np_irr(values) -> float:  # type: ignore[misc]
            """Solve for IRR using Newton-Raphson."""
            values = np.asarray(values, dtype=float)
            # Initial guess: 10%
            rate = 0.10
            for _ in range(1000):
                npv_val = _np_npv(rate, values)
                # Derivative of NPV with respect to rate
                t = np.arange(len(values))
                dnpv = float(np.sum(-t * values / (1.0 + rate) ** (t + 1)))
                if abs(dnpv) < 1e-12:
                    break
                rate_new = rate - npv_val / dnpv
                if abs(rate_new - rate) < 1e-8:
                    rate = rate_new
                    break
                rate = rate_new
            return float(rate)


# ---------------------------------------------------------------------------
# Main class
# ---------------------------------------------------------------------------

class MotorEconomico:
    """Financial evaluation of BESS investment."""

    def __init__(
        self,
        costo_bateria_usd_kwh: float = 280.0,
        costo_pcs_usd_kw: float = 120.0,
        costos_fijos_usd: float = 5_000.0,
        tipo_cambio: float = 17.5,
        opex_anual_pct: float = 0.02,
        inflacion_tarifa_anual: float = 0.06,
        tasa_descuento: float = 0.12,
        vida_util_anios: int = 15,
        degradacion_anual: float = 0.02,
        impuesto_isr: float = 0.30,
    ) -> None:
        """
        Parameters
        ----------
        costo_bateria_usd_kwh:
            Battery cell + BMS cost in USD per kWh of nominal capacity.
        costo_pcs_usd_kw:
            Power Conversion System (inverter + transformer) cost in USD/kW.
        costos_fijos_usd:
            One-time installation, commissioning and civil works in USD.
        tipo_cambio:
            MXN per USD exchange rate.
        opex_anual_pct:
            Annual O&M cost as a fraction of total CAPEX (e.g. 0.02 = 2%).
        inflacion_tarifa_anual:
            Annual growth rate of electricity tariffs (nominal).
        tasa_descuento:
            Nominal discount rate used for NPV / IRR (e.g. 0.12 = 12%).
        vida_util_anios:
            Project economic life in years.
        degradacion_anual:
            Annual capacity / savings degradation factor (e.g. 0.02 = 2%).
        impuesto_isr:
            Corporate income tax rate applied to net savings (0.30 = 30%).
        """
        if costo_bateria_usd_kwh <= 0:
            raise ValueError("costo_bateria_usd_kwh debe ser positivo.")
        if costo_pcs_usd_kw < 0:
            raise ValueError("costo_pcs_usd_kw no puede ser negativo.")
        if not (0 < tipo_cambio):
            raise ValueError("tipo_cambio debe ser positivo.")
        if not (0 <= opex_anual_pct < 1):
            raise ValueError("opex_anual_pct debe estar en [0, 1).")
        if not (0 <= degradacion_anual < 1):
            raise ValueError("degradacion_anual debe estar en [0, 1).")
        if vida_util_anios <= 0:
            raise ValueError("vida_util_anios debe ser un entero positivo.")

        self.costo_bateria_usd_kwh   = costo_bateria_usd_kwh
        self.costo_pcs_usd_kw        = costo_pcs_usd_kw
        self.costos_fijos_usd        = costos_fijos_usd
        self.tipo_cambio             = tipo_cambio
        self.opex_anual_pct          = opex_anual_pct
        self.inflacion_tarifa_anual  = inflacion_tarifa_anual
        self.tasa_descuento          = tasa_descuento
        self.vida_util_anios         = vida_util_anios
        self.degradacion_anual       = degradacion_anual
        self.impuesto_isr            = impuesto_isr

    # ------------------------------------------------------------------
    # CAPEX
    # ------------------------------------------------------------------

    def calcular_capex(self, e_nominal_kwh: float, p_kw: float) -> dict:
        """
        Calculate capital expenditure breakdown.

        Parameters
        ----------
        e_nominal_kwh:
            Nominal battery energy capacity in kWh.
        p_kw:
            Rated power of the BESS in kW.

        Returns
        -------
        dict with keys:
            costo_bateria_usd, costo_pcs_usd, costos_fijos_usd,
            capex_total_usd, capex_total_mxn.
        """
        if e_nominal_kwh <= 0:
            raise ValueError("e_nominal_kwh debe ser positivo.")
        if p_kw <= 0:
            raise ValueError("p_kw debe ser positivo.")

        costo_bateria_usd = self.costo_bateria_usd_kwh * e_nominal_kwh
        costo_pcs_usd     = self.costo_pcs_usd_kw * p_kw
        costos_fijos_usd  = self.costos_fijos_usd
        capex_total_usd   = costo_bateria_usd + costo_pcs_usd + costos_fijos_usd
        capex_total_mxn   = capex_total_usd * self.tipo_cambio

        return {
            "costo_bateria_usd": round(costo_bateria_usd, 2),
            "costo_pcs_usd":     round(costo_pcs_usd, 2),
            "costos_fijos_usd":  round(costos_fijos_usd, 2),
            "capex_total_usd":   round(capex_total_usd, 2),
            "capex_total_mxn":   round(capex_total_mxn, 2),
        }

    # ------------------------------------------------------------------
    # Cash-flow
    # ------------------------------------------------------------------

    def calcular_flujo_caja(
        self, capex: dict, ahorro_anual_mxn: float
    ) -> pd.DataFrame:
        """
        Build a year-by-year cash-flow table over *vida_util_anios*.

        The model accounts for:
        * Annual tariff inflation applied to gross savings.
        * Annual capacity/performance degradation.
        * OPEX escalated at the same rate as tariff inflation.
        * Income tax (ISR) on the net annual benefit.

        Parameters
        ----------
        capex:
            Output of :meth:`calcular_capex`.
        ahorro_anual_mxn:
            Year-0 gross annual savings in MXN (pre-tax, pre-degradation).

        Returns
        -------
        pd.DataFrame with columns:
            anio, ahorro_bruto, degradacion_factor, ahorro_ajustado,
            opex, flujo_neto, flujo_acumulado.
        """
        capex_total_mxn = capex["capex_total_mxn"]
        opex_base       = capex_total_mxn * self.opex_anual_pct

        rows = []
        flujo_acumulado = -capex_total_mxn  # year-0 outlay

        for anio in range(1, self.vida_util_anios + 1):
            # Savings inflate with tariff each year
            inflacion_factor  = (1.0 + self.inflacion_tarifa_anual) ** anio
            # Capacity degrades each year
            degradacion_factor = (1.0 - self.degradacion_anual) ** (anio - 1)

            ahorro_bruto    = ahorro_anual_mxn * inflacion_factor
            ahorro_ajustado = ahorro_bruto * degradacion_factor

            # OPEX also inflates
            opex = opex_base * inflacion_factor

            # Net saving before tax
            beneficio_neto_pretax = ahorro_ajustado - opex

            # Tax on positive benefit only
            isr = max(0.0, beneficio_neto_pretax) * self.impuesto_isr
            flujo_neto = beneficio_neto_pretax - isr

            flujo_acumulado += flujo_neto

            rows.append(
                {
                    "anio":               anio,
                    "ahorro_bruto":       round(ahorro_bruto, 2),
                    "degradacion_factor": round(degradacion_factor, 6),
                    "ahorro_ajustado":    round(ahorro_ajustado, 2),
                    "opex":               round(opex, 2),
                    "isr":                round(isr, 2),
                    "flujo_neto":         round(flujo_neto, 2),
                    "flujo_acumulado":    round(flujo_acumulado, 2),
                }
            )

        return pd.DataFrame(rows)

    # ------------------------------------------------------------------
    # Payback
    # ------------------------------------------------------------------

    def calcular_payback(self, capex: dict, ahorro_anual_mxn: float) -> float:
        """
        Simple (undiscounted) payback period in years.

        Interpolates fractional years when the break-even falls between two
        annual periods.

        Returns
        -------
        float
            Payback in years, or ``float('inf')`` if the project never
            recovers the CAPEX within *vida_util_anios*.
        """
        df = self.calcular_flujo_caja(capex, ahorro_anual_mxn)

        capex_total_mxn = capex["capex_total_mxn"]

        # Walk through cumulative cash flows (year-0 = -CAPEX)
        acum_prev = -capex_total_mxn
        for _, row in df.iterrows():
            acum_curr = row["flujo_acumulado"]
            if acum_curr >= 0.0:
                # Interpolate
                flujo_neto = row["flujo_neto"]
                if flujo_neto <= 0:
                    return float("inf")
                fraccion = -acum_prev / flujo_neto
                return float(row["anio"] - 1 + fraccion)
            acum_prev = acum_curr

        return float("inf")

    # ------------------------------------------------------------------
    # NPV
    # ------------------------------------------------------------------

    def calcular_vpn(self, capex: dict, ahorro_anual_mxn: float) -> float:
        """
        Net Present Value in MXN.

        Uses the after-tax net annual cash flows from
        :meth:`calcular_flujo_caja`.  Year-0 cash flow is ``-CAPEX``.

        Returns
        -------
        float
            NPV in MXN.
        """
        df = self.calcular_flujo_caja(capex, ahorro_anual_mxn)
        cash_flows = np.concatenate(
            [[-capex["capex_total_mxn"]], df["flujo_neto"].values]
        )
        return float(_np_npv(self.tasa_descuento, cash_flows))

    # ------------------------------------------------------------------
    # IRR
    # ------------------------------------------------------------------

    def calcular_tir(self, capex: dict, ahorro_anual_mxn: float) -> float:
        """
        Internal Rate of Return as a decimal (e.g. 0.18 = 18%).

        Returns
        -------
        float
            IRR, or ``float('nan')`` if the solver does not converge or the
            project has no sign change in cash flows.
        """
        df = self.calcular_flujo_caja(capex, ahorro_anual_mxn)
        cash_flows = np.concatenate(
            [[-capex["capex_total_mxn"]], df["flujo_neto"].values]
        )

        # IRR requires at least one sign change
        signs = np.sign(cash_flows)
        if len(set(signs[signs != 0])) < 2:
            logger.warning("No hay cambio de signo en los flujos; TIR no definida.")
            return float("nan")

        try:
            result = _np_irr(cash_flows)
            return float(result) if result is not None else float("nan")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Error calculando TIR: %s", exc)
            return float("nan")

    # ------------------------------------------------------------------
    # LCOS
    # ------------------------------------------------------------------

    def calcular_lcoe_storage(self, capex: dict, e_anual_kwh: float) -> float:
        """
        Levelized Cost of Storage (LCOS) in MXN/kWh.

        LCOS = (CAPEX + PV of OPEX) / PV of total throughput energy.

        Parameters
        ----------
        capex:
            Output of :meth:`calcular_capex`.
        e_anual_kwh:
            Annual energy throughput (dispatched) in kWh, year-0 basis.

        Returns
        -------
        float
            LCOS in MXN/kWh, or ``float('inf')`` if throughput is zero.
        """
        if e_anual_kwh <= 0:
            raise ValueError("e_anual_kwh debe ser positivo.")

        r  = self.tasa_descuento
        n  = self.vida_util_anios
        opex_base_mxn = capex["capex_total_mxn"] * self.opex_anual_pct

        pv_opex      = 0.0
        pv_throughput = 0.0

        for t in range(1, n + 1):
            # OPEX inflates with tariff
            opex_t  = opex_base_mxn * (1.0 + self.inflacion_tarifa_anual) ** t
            # Throughput degrades
            e_t     = e_anual_kwh * (1.0 - self.degradacion_anual) ** (t - 1)
            df_t    = 1.0 / (1.0 + r) ** t

            pv_opex       += opex_t * df_t
            pv_throughput += e_t * df_t

        total_cost = capex["capex_total_mxn"] + pv_opex

        if pv_throughput <= 0:
            return float("inf")

        return round(total_cost / pv_throughput, 4)

    # ------------------------------------------------------------------
    # Full scenario evaluation
    # ------------------------------------------------------------------

    def evaluar_escenario(
        self,
        e_nominal_kwh: float,
        p_kw: float,
        ahorro_mensual_mxn: float,
        e_mensual_kwh: float,
    ) -> dict:
        """
        Run a complete economic evaluation for a single BESS scenario.

        Parameters
        ----------
        e_nominal_kwh:
            Nominal battery energy capacity in kWh.
        p_kw:
            Rated power in kW.
        ahorro_mensual_mxn:
            Average monthly gross savings in MXN (pre-tax).
        e_mensual_kwh:
            Average monthly energy throughput in kWh.

        Returns
        -------
        dict with keys:
            capex, opex_anual_mxn, ahorro_anual_bruto_mxn,
            ahorro_anual_neto_mxn, payback_anios, vpn_mxn, tir_pct,
            lcoe_storage_mxn_kwh, viable, flujo_caja.
        """
        capex              = self.calcular_capex(e_nominal_kwh, p_kw)
        ahorro_anual_bruto = ahorro_mensual_mxn * 12.0
        e_anual_kwh        = e_mensual_kwh * 12.0

        opex_anual_mxn = capex["capex_total_mxn"] * self.opex_anual_pct

        # After-tax annual net saving (year-0, before degradation/inflation)
        beneficio_pretax  = ahorro_anual_bruto - opex_anual_mxn
        isr_anual         = max(0.0, beneficio_pretax) * self.impuesto_isr
        ahorro_anual_neto = beneficio_pretax - isr_anual

        payback = self.calcular_payback(capex, ahorro_anual_bruto)
        vpn     = self.calcular_vpn(capex, ahorro_anual_bruto)
        tir     = self.calcular_tir(capex, ahorro_anual_bruto)
        lcos    = self.calcular_lcoe_storage(capex, e_anual_kwh)
        flujo   = self.calcular_flujo_caja(capex, ahorro_anual_bruto)

        viable = (payback < self.vida_util_anios) and (vpn > 0)

        return {
            "capex":                   capex,
            "opex_anual_mxn":          round(opex_anual_mxn, 2),
            "ahorro_anual_bruto_mxn":  round(ahorro_anual_bruto, 2),
            "ahorro_anual_neto_mxn":   round(ahorro_anual_neto, 2),
            "payback_anios":           round(payback, 2) if payback != float("inf") else float("inf"),
            "vpn_mxn":                 round(vpn, 2),
            "tir_pct":                 round(tir * 100, 2) if not np.isnan(tir) else float("nan"),
            "lcoe_storage_mxn_kwh":    lcos,
            "viable":                  viable,
            "flujo_caja":              flujo,
        }

    # ------------------------------------------------------------------
    # Scenario comparison
    # ------------------------------------------------------------------

    def comparar_escenarios(self, escenarios: list[dict]) -> pd.DataFrame:
        """
        Evaluate and rank multiple BESS scenarios.

        Parameters
        ----------
        escenarios:
            List of dicts, each with keys:
            ``nombre`` (str, optional),
            ``e_nominal_kwh``, ``p_kw``,
            ``ahorro_mensual_mxn``, ``e_mensual_kwh``.

        Returns
        -------
        pd.DataFrame
            One row per scenario, sorted by VPN descending.  Columns:
            nombre, e_nominal_kwh, p_kw, capex_total_mxn,
            opex_anual_mxn, ahorro_anual_bruto_mxn, ahorro_anual_neto_mxn,
            payback_anios, vpn_mxn, tir_pct, lcoe_storage_mxn_kwh, viable.
        """
        if not escenarios:
            raise ValueError("La lista de escenarios está vacía.")

        rows = []
        for i, esc in enumerate(escenarios):
            nombre = esc.get("nombre", f"Escenario_{i + 1}")
            try:
                resultado = self.evaluar_escenario(
                    e_nominal_kwh      = float(esc["e_nominal_kwh"]),
                    p_kw               = float(esc["p_kw"]),
                    ahorro_mensual_mxn = float(esc["ahorro_mensual_mxn"]),
                    e_mensual_kwh      = float(esc["e_mensual_kwh"]),
                )
                rows.append(
                    {
                        "nombre":                  nombre,
                        "e_nominal_kwh":           esc["e_nominal_kwh"],
                        "p_kw":                    esc["p_kw"],
                        "capex_total_mxn":         resultado["capex"]["capex_total_mxn"],
                        "opex_anual_mxn":          resultado["opex_anual_mxn"],
                        "ahorro_anual_bruto_mxn":  resultado["ahorro_anual_bruto_mxn"],
                        "ahorro_anual_neto_mxn":   resultado["ahorro_anual_neto_mxn"],
                        "payback_anios":           resultado["payback_anios"],
                        "vpn_mxn":                 resultado["vpn_mxn"],
                        "tir_pct":                 resultado["tir_pct"],
                        "lcoe_storage_mxn_kwh":    resultado["lcoe_storage_mxn_kwh"],
                        "viable":                  resultado["viable"],
                    }
                )
            except Exception as exc:  # noqa: BLE001
                logger.error("Error evaluando escenario '%s': %s", nombre, exc)
                rows.append(
                    {
                        "nombre":                  nombre,
                        "e_nominal_kwh":           esc.get("e_nominal_kwh"),
                        "p_kw":                    esc.get("p_kw"),
                        "capex_total_mxn":         None,
                        "opex_anual_mxn":          None,
                        "ahorro_anual_bruto_mxn":  None,
                        "ahorro_anual_neto_mxn":   None,
                        "payback_anios":           None,
                        "vpn_mxn":                 None,
                        "tir_pct":                 None,
                        "lcoe_storage_mxn_kwh":    None,
                        "viable":                  False,
                    }
                )

        df = pd.DataFrame(rows)
        # Sort: viable first, then by VPN descending
        df = df.sort_values(
            ["viable", "vpn_mxn"],
            ascending=[False, False],
        ).reset_index(drop=True)
        return df
