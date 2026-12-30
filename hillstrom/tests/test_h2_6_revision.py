"""H2.6 专项回归：预注册比较双向一致性 + 规则式业务决策解释。"""
from __future__ import annotations

import numpy as np
import pytest

from engine import decision as DEC
from engine import strategy as S
from engine.duckdb_store import get_reference_table
from engine.inference import lookup_preregistered


def _to_product(key: str, q: float) -> str | None:
    if "__q" in key:
        name, qstr = key.rsplit("__q", 1)
        return name if abs(int(qstr) / 100 - q) < 1e-9 else None
    return key if key in ("P0", "P1") else None


def _preregistered_product_pairs():
    ref = get_reference_table("ref_phase6_comparisons")
    pairs = []
    for row in ref.to_dict("records"):
        q = 1.0 if row["budget_share"] is None or np.isnan(row["budget_share"]) else float(row["budget_share"])
        a, b = _to_product(str(row["strategy_a"]), q), _to_product(str(row["strategy_b"]), q)
        if a is None or b is None:
            continue
        if q < 1.0 and (a not in S.BUDGET_NAMES or b not in S.BUDGET_NAMES):
            continue
        pairs.append((a, b, q, float(row["p_holm"]), str(row["family"])))
    return pairs


def test_all_preregistered_comparisons_are_direction_symmetric():
    pairs = _preregistered_product_pairs()
    assert len(pairs) >= 25
    for a, b, q, p_holm, family in pairs:
        fwd, rev = S.compare(a, b, q), S.compare(b, a, q)
        assert fwd["p_adjusted"] == pytest.approx(p_holm, abs=1e-9), (a, b, q)
        assert rev["p_adjusted"] == pytest.approx(p_holm, abs=1e-9), (b, a, q)
        assert fwd["p_raw"] == pytest.approx(rev["p_raw"], abs=1e-9)
        assert fwd["delta_revenue_usd"] == pytest.approx(-rev["delta_revenue_usd"], abs=1e-9)
        assert fwd["delta_profit_per_customer_usd"] == pytest.approx(-rev["delta_profit_per_customer_usd"], abs=1e-9)
        assert fwd["total_delta_profit_usd"] == pytest.approx(-rev["total_delta_profit_usd"], abs=1e-7)
        assert fwd["ci_low"] == pytest.approx(-rev["ci_high"], abs=1e-9)
        assert fwd["ci_high"] == pytest.approx(-rev["ci_low"], abs=1e-9)
        assert fwd["confidence_interval_research"]["low"] == pytest.approx(
            -rev["confidence_interval_research"]["high"], abs=1e-9)
        assert fwd["comparison_family"] == rev["comparison_family"] == family
        assert fwd["evidence_type"] == rev["evidence_type"]
        assert fwd["statistical_evidence_sufficient"] == rev["statistical_evidence_sufficient"]
        assert {fwd["preregistered_direction"], rev["preregistered_direction"]} == {"original", "reversed"}
        assert fwd["direction_matches_research"] is not rev["direction_matches_research"]
        # 诊断信息按 A/B 方向互换
        for k in ("n_changed_decisions", "n_changed_purchases_all", "n_changed_purchases_relevant"):
            assert fwd[k] == rev[k]
        assert fwd.get("n_changed_purchases_policy_a") == rev.get("n_changed_purchases_policy_b")
        assert fwd.get("n_changed_purchases_policy_b") == rev.get("n_changed_purchases_policy_a")


@pytest.mark.parametrize("a,b,q,delta,hilm", [
    ("B4-C", "B1", 0.20, -0.534003, 0.007963),
    ("B1", "B4-C", 0.20, 0.534003, 0.007963),
    ("B1", "B0", 0.20, 0.402541, 0.044671),
    ("B0", "B1", 0.20, -0.402541, 0.044671),
])
def test_task1_acceptance_values(a, b, q, delta, hilm):
    c = S.compare(a, b, q)
    assert c["delta_revenue_usd"] == pytest.approx(delta, abs=1e-6)
    assert c["p_adjusted"] == pytest.approx(hilm, abs=1e-6)
    assert c["pre_registered"] is True


def test_unregistered_pair_remains_exploratory():
    # P1 vs B0 在 20% 预算下无预注册登记，双向均为探索性
    assert lookup_preregistered("P1", "B0", 0.20) is None
    assert lookup_preregistered("B0", "P1", 0.20) is None
    c = S.compare("P1", "B0", 0.20)
    assert c["evidence_type"] == "exploratory"
    assert c["p_adjusted"] is None
    assert c["preregistered_direction"] is None


def test_decision_explanation_rules_cover_all_categories():
    c_b1_b0 = S.compare("B1", "B0", 0.20)
    assert c_b1_b0["decision_category"] == "preregistered_significant_positive"
    assert c_b1_b0["next_experiment_recommended"] is True
    assert c_b1_b0["decision_tags"] == ["同预算对比"]
    assert "优先验证历史消费排序" in c_b1_b0["decision_summary"]
    assert "线上随机实验" in c_b1_b0["recommended_next_step"]
    assert "统计判断、经济判断" not in c_b1_b0["decision_reason"]

    c_b4c_b1 = S.compare("B4-C", "B1", 0.20)
    assert c_b4c_b1["decision_category"] == "preregistered_significant_negative"
    assert c_b4c_b1["next_experiment_recommended"] is False
    assert "保留历史消费排序" in c_b4c_b1["decision_summary"]
    assert "排查" in c_b4c_b1["recommended_next_step"]

    c_b4a_b1 = S.compare("B4-A", "B1", 0.20)
    assert c_b4a_b1["decision_category"] == "preregistered_inconclusive_negative"
    assert c_b4a_b1["next_experiment_recommended"] is False
    assert "暂缓追加投入" in c_b4a_b1["decision_summary"]

    c_b1_p1 = S.compare("B1", "P1", 0.20)
    assert c_b1_p1["decision_category"] == "exploratory_potential_value"
    assert "不同预算对比" in c_b1_p1["decision_tags"]
    assert c_b1_p1["ci_crosses_zero"] is True
    assert "80%" in c_b1_p1["decision_reason"]
    assert "非劣" in c_b1_p1["decision_reason"]
    assert c_b1_p1["next_experiment_recommended"] is True

    c_identical = S.compare("P1", "B0", 1.0)
    assert c_identical["decision_category"] == "identical_policy"
    assert c_identical["next_experiment_recommended"] is False
    assert "不重复解释为独立证据" in c_identical["decision_summary"]

    # 正向但 CI 跨零（预注册）
    c_pos_uncertain = S.compare("B4-A", "P0", 0.20)
    assert c_pos_uncertain["decision_category"] in (
        "preregistered_inconclusive_positive", "exploratory_potential_value")


def test_decision_dimensions_and_prohibited_phrases():
    c = S.compare("B1", "B0", 0.20)
    assert set(("收益方向", "证据强度", "经济判断", "后续行动")) <= set(c["decision_dimensions"])
    all_text = " ".join(str(c[k]) for k in (
        "decision_summary", "decision_reason", "recommended_next_step", "evidence_note"))
    for forbidden in ("确定盈利", "证明等效", "确认上线", "建议上线", "release_reached"):
        assert forbidden not in all_text


def test_decision_with_zero_margin_and_excess_fixed_cost():
    c_zero = S.compare("B1", "B0", 0.20, gross_margin=0.0, send_cost_usd=0.05)
    assert "毛利率为零" in c_zero["decision_tags"]
    assert "毛利率为 0" in c_zero["economic_assessment"]

    c_cost = S.compare("B1", "B0", 0.20)
    d = DEC.explain(c_cost, extra_fixed_cost_usd=999999.0)
    assert "固定投入超过预计收益" in d["decision_tags"]
    assert d["next_experiment_recommended"] is False
    assert "暂缓投入" in d["decision_summary"]

    c_zero_cost = S.compare("B1", "B0", 0.20, gross_margin=0.4, send_cost_usd=0.0)
    assert c_zero_cost["cost_a_usd"] == 0.0
    assert c_zero_cost["cost_b_usd"] == 0.0
