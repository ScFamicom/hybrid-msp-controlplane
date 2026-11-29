"""MSP Unit Economics tests — exact Decimal verification (Thèse 3 CAIO)."""
from __future__ import annotations

from decimal import Decimal

from data_plane import unit_economics as ue


def test_setup_fee_dissociated_from_hardware_leasing():
    assert ue.SETUP_FEE_EUR_HT == Decimal("1950.00")
    # hardware is financed via client leasing: zero editor cash outlay on hardware
    assert ue.EDITOR_HARDWARE_CASH_OUTLAY_EUR == Decimal("0.00")


def test_mrr_and_25_percent_commission_exact():
    assert ue.MRR_RESEAU_EUR == Decimal("490.00")
    commission = ue.msp_commission(Decimal("490.00"))
    assert commission == Decimal("122.50")          # exactly 25 % of 490
    net = ue.net_editor_revenue(Decimal("490.00"))
    assert net == Decimal("367.50")                  # exactly 75 %
    assert commission + net == Decimal("490.00")


def test_monoposte_plan_unit_economics():
    assert ue.MRR_MONOPOSTE_EUR == Decimal("89.00")
    assert ue.msp_commission(Decimal("89.00")) == Decimal("22.25")
    assert ue.net_editor_revenue(Decimal("89.00")) == Decimal("66.75")


def test_ltv_cac_ratio_above_30():
    cac = Decimal("350.00")                          # indirect CAC via MSP < 350
    assert cac < ue.CAC_MSP_MAX_EUR or cac == ue.CAC_MSP_MAX_EUR
    ltv36 = ue.ltv(Decimal("490.00"), 36)
    assert ltv36 == Decimal("13230.00")              # 367.50 × 36
    ratio = ue.ltv_cac_ratio(Decimal("350.00"))
    assert ratio == Decimal("37.80")
    assert ratio > ue.MIN_LTV_CAC_RATIO              # > 30 ✓
    # direct-sales CAC would give a much worse ratio: 13230 / 2000 = 6.615
    assert ue.ltv_cac_ratio(Decimal("2000.00")) < ue.MIN_LTV_CAC_RATIO


def test_summary_dict_consistent():
    s = ue.summary()
    assert s["msp_commission_eur_per_month_on_490"] == "122.50"
    assert s["editor_net_eur_per_month_on_490"] == "367.50"
    assert s["ltv_cac_ratio_gt_30"] is True
    assert s["editor_hardware_cash_outlay_eur"] == "0.00"
