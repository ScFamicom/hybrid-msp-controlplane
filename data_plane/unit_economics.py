"""MSP Unit Economics simulator — Thèse 3 (CAIO), exact Decimal arithmetic.

Model:
* one-off software setup: **1 950 EUR HT** (hardware financed separately via
  client leasing → zero editor treasury advance on hardware);
* MRR network plan (PME): **490 EUR HT / month**;
* recurring MSP retrocession: **25 %** = 122.50 EUR/month → editor net 367.50 EUR/month (75 %);
* indirect CAC via MSP < 350 EUR (vs 1 500–2 000 EUR in direct sales);
* LTV over 36 months and LTV/CAC ratio (> 30 required).
"""
from __future__ import annotations

from decimal import Decimal

SETUP_FEE_EUR_HT = Decimal("1950.00")
MRR_RESEAU_EUR = Decimal("490.00")
MRR_MONOPOSTE_EUR = Decimal("89.00")
MSP_COMMISSION_RATE = Decimal("0.25")          # 25 %
EDITOR_NET_RATE = Decimal("1") - MSP_COMMISSION_RATE  # 75 %
CAC_MSP_MAX_EUR = Decimal("350.00")            # indirect CAC via MSP must stay < 350 EUR
CAC_DIRECT_RANGE_EUR = (Decimal("1500.00"), Decimal("2000.00"))
LTV_HORIZON_MONTHS = 36
MIN_LTV_CAC_RATIO = Decimal("30")

# Hardware is financed by a client-side leasing contract: the editor's cash
# outlay for hardware is exactly zero.
EDITOR_HARDWARE_CASH_OUTLAY_EUR = Decimal("0.00")


def _q2(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"))


def msp_commission(mrr: Decimal = MRR_RESEAU_EUR) -> Decimal:
    """25 % retrocession, e.g. 122.50 EUR on a 490 EUR plan."""
    return _q2(mrr * MSP_COMMISSION_RATE)


def net_editor_revenue(mrr: Decimal = MRR_RESEAU_EUR) -> Decimal:
    """75 % net after MSP commission, e.g. 367.50 EUR on a 490 EUR plan."""
    return _q2(mrr - msp_commission(mrr))


def ltv(mrr: Decimal = MRR_RESEAU_EUR, months: int = LTV_HORIZON_MONTHS) -> Decimal:
    """Lifetime value = net editor revenue × horizon (36 months)."""
    return _q2(net_editor_revenue(mrr) * months)


def ltv_cac_ratio(cac: Decimal = CAC_MSP_MAX_EUR) -> Decimal:
    return _q2(ltv() / cac)


def summary() -> dict:
    commission = msp_commission(MRR_RESEAU_EUR)
    net = net_editor_revenue(MRR_RESEAU_EUR)
    cac = CAC_MSP_MAX_EUR
    ratio = ltv_cac_ratio(cac)
    return {
        "setup_fee_eur_ht": str(SETUP_FEE_EUR_HT),
        "mrr_reseau_eur_ht": str(MRR_RESEAU_EUR),
        "mrr_monoposte_eur_ht": str(MRR_MONOPOSTE_EUR),
        "msp_commission_rate": str(MSP_COMMISSION_RATE),
        "msp_commission_eur_per_month_on_490": str(commission),   # 122.50
        "editor_net_rate": str(EDITOR_NET_RATE),                    # 0.75
        "editor_net_eur_per_month_on_490": str(net),                # 367.50
        "cac_msp_max_eur": str(cac),                                # 350.00
        "cac_direct_range_eur": [str(CAC_DIRECT_RANGE_EUR[0]), str(CAC_DIRECT_RANGE_EUR[1])],
        "ltv_36m_eur": str(ltv()),
        "ltv_cac_ratio_at_350_cac": str(ratio),
        "ltv_cac_ratio_gt_30": ratio > MIN_LTV_CAC_RATIO,
        "editor_hardware_cash_outlay_eur": str(EDITOR_HARDWARE_CASH_OUTLAY_EUR),
        "hardware_model": "client-side leasing, dissociated from software setup (1 950 EUR HT)",
    }


if __name__ == "__main__":
    import json

    print(json.dumps(summary(), indent=2))
