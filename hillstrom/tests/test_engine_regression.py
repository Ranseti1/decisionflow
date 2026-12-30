"""H0/H1 回归基准、模型一致性与策略模拟数值断言。"""
from __future__ import annotations

import pytest

from engine import analytics as A
from engine import service as SVC
from engine import strategy as STRAT
from engine.validation import compute_registered_quality

BENCHMARK_20PCT = {
    "P0": 0.8471423790846595,
    "P1": 1.3183658857653793,
    "B0": 0.9413870804208034,
    "B1": 1.3439284158379463,
    "B2": 1.107535,
    "B3": 1.158260,
    "B4-A": 1.128558,
    "B4-B": 1.158377,
    "B4-C": 0.809926,
}


def test_h0_quality_regression():
    q = compute_registered_quality(A.load_frame())
    assert q["n_rows"] == 64000 and q["n_cols"] == 12
    assert q["missing_cells"] == 0
    assert q["duplicate_full_rows"] == 6562
    assert q["srm"]["p"] == pytest.approx(0.9036929575604196, abs=1e-9)
    assert q["balance"]["max_abs_smd"] == pytest.approx(0.016899120365944938, abs=1e-9)
    assert q["balance"]["n_features_compared"] == 18
    assert q["consistency"]["spend_positive_equals_conversion"]
    assert q["consistency"]["conversion_le_visit"]


def test_h1_group_rpu_and_ate_regression():
    gm = A.group_metrics(A.load_frame())
    assert gm["No E-Mail"]["rpu_usd"] == pytest.approx(0.6527893551112363, abs=1e-9)
    assert gm["Mens E-Mail"]["rpu_usd"] == pytest.approx(1.422616511005773, abs=1e-9)
    assert gm["Womens E-Mail"]["rpu_usd"] == pytest.approx(1.0772015710478329, abs=1e-9)
    eff = A.experiment_effects(A.load_frame())
    rpu_mens = [r for r in eff if r["treatment"] == "Mens E-Mail"
                and r["control"] == "No E-Mail" and r["field"] == "spend"][0]
    assert rpu_mens["ate"] == pytest.approx(0.7698271558945367, abs=1e-9)
    assert rpu_mens["ci_low"] == pytest.approx(0.4851397325684075, abs=1e-9)
    assert rpu_mens["p_holm"] == pytest.approx(5.81907484112743e-07, rel=1e-6)


def test_h1_preference_matching_regression():
    rows = A.preference_matching(A.load_frame())
    did = [r for r in rows if r["quantity"] == "DID (D_M - D_W)" and r["metric"] == "Visit"][0]
    assert did["estimate"] == pytest.approx(0.05927722389293335, abs=1e-8)
    assert did["se"] == pytest.approx(0.008228916314352781, abs=1e-8)
    assert did["significant_holm"] is True
    rpu = [r for r in rows if r["quantity"] == "DID (D_M - D_W)" and r["metric"] == "RPU"][0]
    assert rpu["significant_holm"] is False


def test_holdout_20pct_strategy_baselines():
    b = STRAT.holdout_strategy_baselines()
    for name, expected in BENCHMARK_20PCT.items():
        assert b[name] == pytest.approx(expected, abs=1e-6), name


def test_frozen_model_consistency():
    v = SVC.uplift_validation()
    assert v["consistent"] is True
    assert v["max_abs_diff"] < 1e-9
    assert v["compared_columns"] == 18
    assert all(v["checks"].values())


def test_strategy_budget_and_profit_rules():
    s = STRAT.simulate(0.20, 0.40, 0.05)
    b1 = [r for r in s["strategies"] if r["strategy"] == "B1"][0]
    assert b1["comparisons"]["B0"]["p"] == pytest.approx(0.00745, abs=1e-4)
    assert b1["comparisons"]["B1"]["incremental_roi"] is None
    assert b1["comparisons"]["P0"]["delta_profit_per_customer_usd"] == pytest.approx(0.188747, abs=1e-3)
    with pytest.raises(ValueError, match="仅支持已评价预算档位"):
        STRAT.simulate(0.25)


def test_break_even_regression():
    be = STRAT.break_even("P1", "P0", 1.0, 0.40)
    assert be["breakeven_send_cost_usd"] == pytest.approx(0.18848940267228792, abs=1e-9)
    assert be["breakeven_cost_ci_low_usd"] == pytest.approx(-0.07890736753273432, abs=1e-9)
    same = STRAT.break_even("B1", "B4-A", 0.20, 0.40)
    assert same["breakeven_send_cost_usd"] is None
