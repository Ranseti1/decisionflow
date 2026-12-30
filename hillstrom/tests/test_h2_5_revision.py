"""H2.5 专项修订回归测试：100% 策略等价、盈亏平衡、统计推断口径、投入评估。"""
from __future__ import annotations

import pytest

from engine import strategy as S

P = "/api/v1/hillstrom"


# ---------- 任务一：100% 预算策略等价性 ----------
@pytest.mark.parametrize("name", ["B0", "B1", "B2", "B3", "B4-A", "B4-B", "B4-C"])
def test_full_coverage_all_strategies_equivalent_to_p1(name):
    c = S.compare("P1", name, 1.0)
    assert c["delta_revenue_usd"] == pytest.approx(0.0, abs=1e-12)
    assert c["se"] == pytest.approx(0.0, abs=1e-12)
    assert c["delta_cost_per_customer_usd"] == pytest.approx(0.0, abs=1e-12)
    assert c["delta_profit_per_customer_usd"] == pytest.approx(0.0, abs=1e-12)
    assert c["ci_low"] == pytest.approx(0.0, abs=1e-12)
    assert c["ci_high"] == pytest.approx(0.0, abs=1e-12)
    assert c["identical_policy"] is True
    assert c["evidence_type"] == "identical_policy"
    assert c["p_adjusted"] is None
    assert c["effective_strategy_a"] == c["effective_strategy_b"] == "P1"


def test_full_coverage_p1_vs_p0_and_simulate():
    c = S.compare("P1", "P0", 1.0, 0.40, 0.05)
    assert c["delta_revenue_usd"] == pytest.approx(0.4712235066807197, abs=1e-9)
    assert c["identical_policy"] is False
    s = S.simulate(1.0)
    assert [r["strategy"] for r in s["strategies"]] == ["P1"]
    assert "release_reached" not in s
    assert s["full_coverage_equivalence"]


# ---------- 任务二：盈亏平衡 ----------
def test_breakeven_symmetry_and_ci_ordering():
    a = S.break_even("P1", "B0", 0.20, 0.40)
    b = S.break_even("B0", "P1", 0.20, 0.40)
    for x in (a, b):
        assert x["threshold_applicable"] is True
        assert x["breakeven_send_cost_usd"] == pytest.approx(0.18848940267228792, abs=1e-9)
        assert x["breakeven_cost_ci_low_usd"] == pytest.approx(-0.0789073675327343, abs=1e-9)
        assert x["breakeven_cost_ci_high_usd"] == pytest.approx(0.45588617287731015, abs=1e-9)
        assert x["breakeven_cost_ci_low_usd"] <= x["breakeven_cost_ci_high_usd"]
    assert a["inequality_direction"] == "c < c* 时 A 占优"
    assert b["inequality_direction"] == "c > c* 时 A 占优"


def test_breakeven_same_budget_and_negative_threshold():
    same = S.break_even("B1", "B0", 0.20, 0.40)
    assert same["threshold_applicable"] is False
    assert same["breakeven_send_cost_usd"] is None
    assert same["breakeven_cost_ci_low_usd"] is None
    assert same["point_estimate_state"] == "始终占优（点估计）"
    assert same["inequality_direction"] == "N/A（成本抵消）"

    self_cmp = S.break_even("B1", "B1", 0.20, 0.40)
    assert self_cmp["point_estimate_state"] == "所有成本下持平"
    assert self_cmp["threshold_applicable"] is False

    b1_p1 = S.break_even("B1", "P1", 0.20, 0.40)
    assert b1_p1["breakeven_send_cost_usd"] < 0
    assert "不存在交点" in b1_p1["point_estimate_state"]
    assert "占优" in b1_p1["reason"]
    assert b1_p1["ci_crosses_zero"] is True
    assert b1_p1["statistical_evidence_sufficient"] is False


def test_breakeven_zero_margin_and_zero_delta_q():
    g0 = S.break_even("P1", "P0", 1.0, 0.0)
    assert g0["breakeven_send_cost_usd"] == pytest.approx(0.0, abs=1e-12)
    assert g0["breakeven_cost_ci_low_usd"] == pytest.approx(0.0, abs=1e-12)
    assert g0["breakeven_cost_ci_high_usd"] == pytest.approx(0.0, abs=1e-12)
    assert "毛利率为 0" in g0["reason"]


# ---------- 任务三：统计推断纪律 ----------
def test_preregistered_holm_and_exploratory():
    c1 = S.compare("B1", "B0", 0.20)
    assert c1["delta_revenue_usd"] == pytest.approx(0.4025413354, abs=1e-6)
    assert c1["p_raw"] == pytest.approx(0.0074451767, abs=1e-6)
    assert c1["p_adjusted"] == pytest.approx(0.0446710604, abs=1e-6)
    assert c1["adjustment_method"] == "Holm (pre-registered family)"
    assert c1["comparison_family"] == "B_secondary_vs_B0"
    assert c1["evidence_type"] == "secondary"
    assert c1["pre_registered"] is True
    assert c1["confidence_interval"]["low"] == pytest.approx(0.107733, abs=1e-5)
    assert c1["confidence_interval"]["high"] == pytest.approx(0.697350, abs=1e-5)
    assert c1["changed_diagnostics_applicable"] is False  # 解析随机策略
    assert c1["n_changed_decisions"] is None

    c2 = S.compare("B4-C", "B1", 0.20)
    assert c2["delta_revenue_usd"] == pytest.approx(-0.5340028157, abs=1e-6)
    assert c2["p_raw"] == pytest.approx(0.0026543695, abs=1e-6)
    assert c2["p_adjusted"] == pytest.approx(0.0079631085, abs=1e-6)
    assert c2["evidence_type"] == "primary"
    assert c2["comparison_family"] == "B_primary_B4_vs_B1"
    assert c2["effect_direction"] == "negative"
    assert c2["n_changed_decisions"] == 4996
    assert c2["n_changed_purchases_relevant"] == 32

    # H2.6：交换方向仍继承同一预注册分族与 Holm 值，仅方向标识与差值反向
    c3 = S.compare("B1", "B4-C", 0.20)
    assert c3["delta_revenue_usd"] == pytest.approx(0.5340028157, abs=1e-6)
    assert c3["p_adjusted"] == pytest.approx(0.0079631085, abs=1e-6)
    assert c3["evidence_type"] == "primary"
    assert c3["preregistered_direction"] == "reversed"
    assert c3["direction_matches_research"] is False
    assert "展示顺序与研究登记顺序相反" in c3["evidence_note"]

    # simulate 不再给出自动上线判断
    s = S.simulate(0.20)
    assert "release_reached" not in s
    for e in s["evidence_summary"]:
        assert "evidence_type" in e and "confidence_interval" in e


# ---------- 任务五 5.4：投入评估 Phase 7.1 F* 口径 ----------
def test_model_investment_f_star():
    inv = S.model_investment("B4-C", 0.20, 0.40, 0.05, 500.0)
    assert inv["f_star_total"] == pytest.approx(-2734.094416217226, abs=1e-6)
    assert inv["f_star_ci_low"] == pytest.approx(-4517.299443722756, abs=1e-6)
    assert inv["f_star_ci_high"] == pytest.approx(-950.8893887116955, abs=1e-6)
    assert inv["affordable_fixed_cost_point"] == pytest.approx(0.0, abs=1e-12)
    assert inv["net_delta_after_investment_usd"] == pytest.approx(-3234.094416217226, abs=1e-6)
    assert inv["evidence_supports_investment"] is False
    assert "贡献利润缺口" in inv["verdict"]
    with pytest.raises(ValueError):
        S.model_investment("B1", 0.20)


def test_api_investment_and_evidence_contract(client):
    r = client.post(P + "/strategy/investment", json={"strategy": "B4-A", "budget_share": 0.20,
                                                      "extra_fixed_cost_usd": 200})
    assert r.status_code == 200
    assert "affordable_fixed_cost_point" in r.json()
    assert "release_reached" not in client.get(P + "/strategy/simulate").json()
    r2 = client.post(P + "/strategy/compare", json={"strategy_a": "P1", "strategy_b": "B0",
                                                    "budget_share": 1.0})
    assert r2.status_code == 200
    assert r2.json()["identical_policy"] is True
