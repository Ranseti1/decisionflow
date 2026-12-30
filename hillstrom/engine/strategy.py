"""冻结策略价值、预算模拟、边际收益、盈亏平衡与模型投入评估（真实数据计算）。

沿用 Phase 6.1 / 7.1 口径：DR 主评价模型 M4-P_A_spend，敏感性模型 M7-A_TwoPart，
IPW 分配概率 e=1/3；仅开放已评价预算档位 10/20/30/50/100%。
统计推断严格采用研究预注册分族（engine/inference.py），不临时重算 Holm。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from . import config as C
from . import decision as DEC
from . import inference as INF
from .duckdb_store import query_df

E_PROB = 1 / 3
Z95 = 1.96  # 与研究 Phase 6.1 / 7.1 报告的 95% CI 口径一致
BUDGET_NAMES = ["B0", "B1", "B2", "B3", "B4-A", "B4-B", "B4-C"]
FULL_NAMES = ["P0", "P1", "P2", "P3", "P5__M4-P_A_spend", "P5__M7-A_TwoPart", "P5__M6-L_A_spend"]
MODEL_STRATEGIES = ["B4-A", "B4-B", "B4-C"]
# 业务中文策略名（前端与接口共享，技术编号仅作辅助展示）
STRATEGY_BUSINESS_LABELS = {
    "P0": "不发送",
    "P1": "全量发送男士商品邮件",
    "B0": "随机触达",
    "B1": "历史消费排序",
    "B2": "自然购买概率排序",
    "B3": "邮件后购买概率排序",
    "B4-A": "收入增量模型 A",
    "B4-B": "收入增量模型 B",
    "B4-C": "收入增量模型 C",
}
STRATEGY_TECHNICAL_NAMES = {
    "P0": "P0（不发送）",
    "P1": "P1（全量男士邮件）",
    "B0": "B0（解析随机期望）",
    "B1": "B1（history Top-q）",
    "B2": "B2（conv_p0 Top-q）",
    "B3": "B3（conv_p1 Top-q）",
    "B4-A": "B4-A（M4-P_A_spend）",
    "B4-B": "B4-B（M7-A_TwoPart）",
    "B4-C": "B4-C（M6-L_A_spend）",
}


@dataclass
class HoldoutData:
    n: int
    t: np.ndarray
    y: np.ndarray
    mu_main: np.ndarray
    mu_sens: np.ndarray
    actions: pd.DataFrame
    pred: pd.DataFrame


_cache: dict[str, HoldoutData] = {}


def get_holdout_data() -> HoldoutData:
    if "data" not in _cache:
        pred = query_df("SELECT * FROM fact_predictions ORDER BY row_id")
        actions = query_df("SELECT * FROM fact_policy_actions ORDER BY row_id")
        exp = query_df("""
            SELECT e.t, e.spend AS y
            FROM fact_experiment e JOIN dim_customers d USING(row_id)
            WHERE d.split = 'test'
            ORDER BY e.row_id
        """)
        n = len(pred)
        assert n == len(actions) == len(exp) == C.N_TEST
        assert (pred["row_id"].to_numpy() == actions["row_id"].to_numpy()).all()
        _cache["data"] = HoldoutData(
            n=n,
            t=exp["t"].to_numpy(dtype=int),
            y=exp["y"].to_numpy(dtype=float),
            mu_main=np.column_stack([pred[f"m4p_mu{k}"].to_numpy(float) for k in (0, 1, 2)]),
            mu_sens=np.column_stack([pred[f"m7a_mu{k}"].to_numpy(float) for k in (0, 1, 2)]),
            actions=actions,
            pred=pred,
        )
    return _cache["data"]


def dr_components(t: np.ndarray, y: np.ndarray, mu: np.ndarray, pi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    idx = np.arange(len(t))
    matched = (t == pi)
    mu_pi = mu[idx, pi]
    mu_t = mu[idx, t]
    ipw_i = np.where(matched, y / E_PROB, 0.0)
    dr_i = mu_pi + np.where(matched, (y - mu_t) / E_PROB, 0.0)
    return ipw_i, dr_i


def _paired(d: np.ndarray) -> dict[str, float | None]:
    n = len(d)
    mean = float(np.mean(d))
    se = float(np.std(d, ddof=1) / np.sqrt(n))
    p = float(2 * stats.norm.sf(abs(mean / se))) if se > 0 else 1.0
    return {"diff": mean, "se": se, "ci_low": mean - Z95 * se,
            "ci_high": mean + Z95 * se, "p": p}


def _apply_assumptions(gross_margin: float, send_cost_usd: float) -> dict[str, Any]:
    return {
        "gross_margin": gross_margin,
        "send_cost_usd": send_cost_usd,
        "currency": "USD",
        "label": C.ASSUMPTION_LABEL,
        "note": "情景假设，不是企业真实经营成本；原始数据集仅含销售额 spend。",
    }


def validate_budget_share(share: float) -> float:
    rounded = round(float(share), 4)
    if rounded not in C.SUPPORTED_BUDGET_SHARES:
        raise ValueError(
            f"仅支持已评价预算档位 {list(C.SUPPORTED_BUDGET_SHARES)}，收到 {share}"
        )
    return rounded


def allowed_strategies(budget_share: float) -> list[str]:
    """已评价档位下可用策略；100% 时所有发送策略仍可按名调用，但全部等价于 P1。"""
    q = validate_budget_share(budget_share)
    return ["P0", "P1"] + BUDGET_NAMES


def effective_strategy(name: str, budget_share: float) -> str:
    """100% 覆盖时除 P0 外的所有策略均归并为 P1。"""
    return "P0" if name == "P0" else ("P1" if budget_share == 1.0 else name)


def _action_vector(D: HoldoutData, name: str, budget_share: float) -> tuple[np.ndarray | None, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """返回 (pi, dr_main_i, dr_sens_i, ipw_i, b0_ic)。

    100% 覆盖时所有发送策略（含 B0/B1/B2/B3/B4-*）在数学上均等价于 P1，
    B0 的解析基准也必须是 P1 的 DR 影响函数，不得退化为 P0。
    """
    n = D.n
    q = budget_share
    ones = np.ones(n, dtype=int)
    zeros = np.zeros(n, dtype=int)
    if q == 1.0:
        ipw1, dr1 = dr_components(D.t, D.y, D.mu_main, ones)
        _, drs1 = dr_components(D.t, D.y, D.mu_sens, ones)
        if name == "P0":
            ipw0, dr0 = dr_components(D.t, D.y, D.mu_main, zeros)
            _, drs0 = dr_components(D.t, D.y, D.mu_sens, zeros)
            return zeros, dr0, drs0, ipw0, dr1
        return ones, dr1, drs1, ipw1, dr1

    q_code = int(round(q * 100))
    if name == "B0":
        _, dr1 = dr_components(D.t, D.y, D.mu_main, ones)
        _, dr0 = dr_components(D.t, D.y, D.mu_main, zeros)
        ipw1, _ = dr_components(D.t, D.y, D.mu_main, ones)
        ipw0, _ = dr_components(D.t, D.y, D.mu_main, zeros)
        _, drs1 = dr_components(D.t, D.y, D.mu_sens, ones)
        _, drs0 = dr_components(D.t, D.y, D.mu_sens, zeros)
        b0 = q * dr1 + (1 - q) * dr0
        return None, b0, q * drs1 + (1 - q) * drs0, q * ipw1 + (1 - q) * ipw0, b0
    if name.startswith("B"):
        sel = D.actions[f"sel__{name}__q{q_code}"].to_numpy(dtype=int)
        pi = np.where(sel == 1, 1, 0).astype(int)
    else:
        pi = D.actions[name].to_numpy(dtype=int)
    ipw, dr = dr_components(D.t, D.y, D.mu_main, pi)
    _, drs = dr_components(D.t, D.y, D.mu_sens, pi)
    _, dr1 = dr_components(D.t, D.y, D.mu_main, ones)
    _, dr0 = dr_components(D.t, D.y, D.mu_main, zeros)
    return pi, dr, drs, ipw, q * dr1 + (1 - q) * dr0


def _identical_influence(dr_a: np.ndarray, dr_b: np.ndarray) -> bool:
    return bool(np.max(np.abs(dr_a - dr_b)) < 1e-12)


def _changed_diagnostics(D: HoldoutData, pi_a: np.ndarray | None,
                         pi_b: np.ndarray | None) -> dict[str, Any] | None:
    """策略变化人数与相关购买事件数；解析随机策略无确定性动作向量，返回 None。"""
    if pi_a is None or pi_b is None:
        return None
    changed = (pi_a != pi_b)
    y_pos = (D.y > 0)
    relevant = changed & ((D.t == pi_a) | (D.t == pi_b)) & y_pos
    return {
        "n_changed_decisions": int(changed.sum()),
        "n_changed_purchases_all": int((changed & y_pos).sum()),
        "n_changed_purchases_relevant": int(relevant.sum()),
        "n_changed_purchases_policy_a": int((changed & (D.t == pi_a) & y_pos).sum()),
        "n_changed_purchases_policy_b": int((changed & (D.t == pi_b) & y_pos).sum()),
        "n_changed_purchases_other_arm": int((changed & (D.t != pi_a) & (D.t != pi_b) & y_pos).sum()),
    }


def _comparison_block(D: HoldoutData, a: str, b: str, q: float,
                      dr_a: np.ndarray, dr_b: np.ndarray,
                      pi_a: np.ndarray | None, pi_b: np.ndarray | None,
                      gross_margin: float, send_cost_usd: float,
                      qa: float, qb: float) -> dict[str, Any]:
    """统一的策略差异经济与统计推断块。"""
    stat = _paired(dr_a - dr_b)
    identical = _identical_influence(dr_a, dr_b)
    delta_q = qa - qb
    delta_cost = send_cost_usd * delta_q
    delta_profit = gross_margin * stat["diff"] - delta_cost
    inf = INF.inference_block(
        a, b, q, stat["diff"], stat["se"], stat["ci_low"], stat["ci_high"],
        stat["p"], identical, _changed_diagnostics(D, pi_a, pi_b),
    )
    roi = (delta_profit / delta_cost) if (delta_q > 0 and delta_cost > 0) else None
    delta_revenue = 0.0 if identical else stat["diff"]
    incremental_revenue_total = D.n * delta_revenue
    incremental_gross_margin_total = D.n * gross_margin * delta_revenue
    variable_send_cost_delta_total = D.n * delta_cost
    block = {
        "delta_revenue_usd": delta_revenue,
        "se": 0.0 if identical else stat["se"],
        "ci_low": 0.0 if identical else stat["ci_low"],
        "ci_high": 0.0 if identical else stat["ci_high"],
        "delta_send_share": delta_q,
        "delta_cost_per_customer_usd": delta_cost,
        "delta_profit_per_customer_usd": 0.0 if identical else delta_profit,
        "profit_ci_low_usd": 0.0 if identical else gross_margin * stat["ci_low"] - delta_cost,
        "profit_ci_high_usd": 0.0 if identical else gross_margin * stat["ci_high"] - delta_cost,
        "total_delta_profit_usd": 0.0 if identical else D.n * delta_profit,
        # 经济拆解（总额口径）：新增收入 → 新增毛利 → 触达变动成本差 → 贡献利润差
        "incremental_revenue_total_usd": incremental_revenue_total,
        "incremental_gross_margin_total_usd": incremental_gross_margin_total,
        "variable_send_cost_delta_total_usd": variable_send_cost_delta_total,
        # 成本单位与实际覆盖率：单封 / 人均 / 总触达成本、百分点与相对触达量变化
        "send_share_a": qa,
        "send_share_b": qb,
        "delta_send_share_pp": delta_q * 100.0,
        "relative_send_volume_change": (delta_q / qb) if qb > 0 else None,
        "unit_send_cost_usd": send_cost_usd,
        "cost_per_customer_a_usd": qa * send_cost_usd,
        "cost_per_customer_b_usd": qb * send_cost_usd,
        "total_cost_delta_usd": variable_send_cost_delta_total,
        "incremental_roi": None if identical else roi,
        "incremental_roi_note": None if (not identical and roi is not None)
        else ("恒等策略比较，成本与利润差均为 0，不输出增量 ROI" if identical
              else "同预算比较成本差为 0，不输出增量 ROI"),
        "label_a": STRATEGY_BUSINESS_LABELS.get(a, a),
        "label_b": STRATEGY_BUSINESS_LABELS.get(b, b),
        "budget_share": q,
        "n_holdout": D.n,
        "n_targeted_a": int(round(D.n * qa)),
        "n_targeted_b": int(round(D.n * qb)),
        "cost_a_usd": D.n * qa * send_cost_usd,
        "cost_b_usd": D.n * qb * send_cost_usd,
        "assumptions": _apply_assumptions(gross_margin, send_cost_usd),
        **inf,
        "p": inf["p_raw"],  # 兼容旧字段；新字段以 p_raw / p_adjusted 为准
    }
    block.update(DEC.explain(block))
    return block


def _policy_row(D: HoldoutData, name: str, budget_share: float,
                gross_margin: float, send_cost_usd: float) -> dict[str, Any]:
    pi, dr_i, drs_i, ipw_i, b0_i = _action_vector(D, name, budget_share)
    pi0, p0_i, _, _, _ = _action_vector(D, "P0", budget_share)
    pi1, p1_i, _, _, _ = _action_vector(D, "P1", budget_share)
    pi_b1, b1_i, _, _, _ = _action_vector(D, "B1", budget_share)

    q = budget_share
    send_share = float(np.mean(pi == 1)) if pi is not None else q
    if name == "B0":
        send_share = q
    comparisons = {}
    for base_name, base_i, base_pi, base_q in [
        ("P0", p0_i, pi0, 0.0),
        ("B0", b0_i, None, q),
        ("B1", b1_i, pi_b1, float(np.mean(pi_b1 == 1))),
    ]:
        comparisons[base_name] = _comparison_block(
            D, name, base_name, q, dr_i, base_i, pi, base_pi,
            gross_margin, send_cost_usd, send_share, base_q,
        )
    return {
        "strategy": name,
        "label": STRATEGY_BUSINESS_LABELS.get(name, name),
        "technical_name": STRATEGY_TECHNICAL_NAMES.get(name, name),
        "budget_share": q,
        "n_targeted": int(round(D.n * send_share)),
        "send_share": send_share,
        "v_dr_usd": float(np.mean(dr_i)),
        "v_ipw_usd": float(np.mean(ipw_i)),
        "v_dr_sensitivity_usd": float(np.mean(drs_i)),
        "dr_eval_model": "analytic_B0" if name == "B0" else "M4-P_A_spend",
        "comparisons": comparisons,
    }


def holdout_strategy_baselines() -> dict[str, float]:
    """20% 预算 DR 人均收入回归基准（历史实验回放核心数值）。"""
    D = get_holdout_data()
    _, p0, _, _, _ = _action_vector(D, "P0", 0.20)
    _, p1, _, _, _ = _action_vector(D, "P1", 0.20)
    out = {"P0": float(np.mean(p0)), "P1": float(np.mean(p1))}
    for name in BUDGET_NAMES:
        _, dr, _, _, _ = _action_vector(D, name, 0.20)
        out[name] = float(np.mean(dr))
    return out


def simulate(budget_share: float = 0.20, gross_margin: float = C.DEFAULT_GROSS_MARGIN,
             send_cost_usd: float = C.DEFAULT_SEND_COST_USD) -> dict[str, Any]:
    q = validate_budget_share(budget_share)
    D = get_holdout_data()
    names = BUDGET_NAMES if q < 1.0 else ["P1"]
    rows = [_policy_row(D, name, q, gross_margin, send_cost_usd) for name in names]
    baseline = "B0" if q < 1.0 else "P0"
    best = max(rows, key=lambda r: r["v_dr_usd"])
    return {
        "scenario": "historical_experiment_replay",
        "budget_share": q,
        "n_holdout": D.n,
        "strategies": rows,
        "allowed_strategies": allowed_strategies(q),
        "full_coverage_equivalence": ("100% 覆盖时 B0/B1/B2/B3/B4-A/B4-B/B4-C 与 P1 等价，"
                                      "仅展示一行 P1；自由比较仍可按原名调用并返回零差")
        if q == 1.0 else None,
        "strategy_labels": STRATEGY_BUSINESS_LABELS,
        "strategy_technical_names": STRATEGY_TECHNICAL_NAMES,
        "top_strategy_by_dr_point_estimate": best["strategy"],
        "top_strategy_note": "仅为人均收入点估计最高，不代表已达到上线条件或统计优效。",
        "comparison_baseline": baseline,
        "evidence_summary": [
            {"strategy": r["strategy"], **{k: r["comparisons"][baseline][k]
                for k in ("p_raw", "p_adjusted", "adjustment_method", "comparison_family",
                          "evidence_type", "evidence_level", "effect_direction",
                          "confidence_interval", "identical_policy", "statistical_evidence_sufficient",
                          "preregistered_direction", "direction_matches_research", "evidence_note")},
             **{k: r["comparisons"][baseline][k]
                for k in ("evidence_strength", "economic_assessment", "decision_category",
                          "decision_summary", "decision_reason", "recommended_next_step",
                          "next_experiment_recommended")}}
            for r in rows
        ],
        "assumptions": _apply_assumptions(gross_margin, send_cost_usd),
        "statistical_caveats": [
            "仅开放 10/20/30/50% 已评价档位；100% 时全部发送策略等价并归并为 P1。",
            "同预算比较不输出增量 ROI（成本差为 0）；恒等策略比较不作为统计证据。",
            "统计推断沿用研究预注册多重比较分族与 Holm 校正，不针对当前勾选临时重算。",
            "Holm 校正显著不等于建议上线；不显著不能解释为等效；决策须结合成本与经营目标。",
            "收入增量 CI 跨零时，点估计为正不等同于已证盈利。",
            "全部结果基于冻结保留样本 12,800 人、115 次购买，非另一次独立随机实验。",
        ],
        "limitations": C.RISK_NOTES,
    }


def compare(strategy_a: str, strategy_b: str, budget_share: float = 0.20,
            gross_margin: float = C.DEFAULT_GROSS_MARGIN,
            send_cost_usd: float = C.DEFAULT_SEND_COST_USD) -> dict[str, Any]:
    q = validate_budget_share(budget_share)
    D = get_holdout_data()
    allowed = allowed_strategies(q)
    if strategy_a not in allowed or strategy_b not in allowed:
        raise ValueError(f"预算 {q:.0%} 下可用策略: {sorted(allowed)}")
    row_a = _policy_row(D, strategy_a, q, gross_margin, send_cost_usd)
    row_b = _policy_row(D, strategy_b, q, gross_margin, send_cost_usd)
    pi_a, dr_a, _, _, _ = _action_vector(D, strategy_a, q)
    pi_b, dr_b, _, _, _ = _action_vector(D, strategy_b, q)
    block = _comparison_block(
        D, strategy_a, strategy_b, q, dr_a, dr_b, pi_a, pi_b,
        gross_margin, send_cost_usd, row_a["send_share"], row_b["send_share"],
    )
    out = {
        "scenario": "historical_experiment_replay",
        "budget_share": q,
        "strategy_a": strategy_a,
        "strategy_b": strategy_b,
        "effective_strategy_a": effective_strategy(strategy_a, q),
        "effective_strategy_b": effective_strategy(strategy_b, q),
        "label_a": STRATEGY_BUSINESS_LABELS.get(strategy_a, strategy_a),
        "label_b": STRATEGY_BUSINESS_LABELS.get(strategy_b, strategy_b),
        "technical_name_a": STRATEGY_TECHNICAL_NAMES.get(strategy_a, strategy_a),
        "technical_name_b": STRATEGY_TECHNICAL_NAMES.get(strategy_b, strategy_b),
        "n_holdout": D.n,
        "n_targeted_a": row_a["n_targeted"],
        "n_targeted_b": row_b["n_targeted"],
        "v_dr_a_usd": row_a["v_dr_usd"],
        "v_dr_b_usd": row_b["v_dr_usd"],
        "v_dr_sensitivity_a_usd": row_a["v_dr_sensitivity_usd"],
        "v_dr_sensitivity_b_usd": row_b["v_dr_sensitivity_usd"],
        **{k: v for k, v in block.items() if k != "delta_send_share"},
        "delta_send_share": block["delta_send_share"],
        "cost_a_usd": row_a["send_share"] * D.n * send_cost_usd,
        "cost_b_usd": row_b["send_share"] * D.n * send_cost_usd,
        "assumptions": _apply_assumptions(gross_margin, send_cost_usd),
        "limitations": C.RISK_NOTES,
    }
    return out


def marginal(gross_margin: float = C.DEFAULT_GROSS_MARGIN,
             send_cost_usd: float = C.DEFAULT_SEND_COST_USD) -> dict[str, Any]:
    """B1 历史消费排序在已评价档位间的边际收益与边际利润。"""
    D = get_holdout_data()
    shares = [s for s in C.SUPPORTED_BUDGET_SHARES if s < 1.0]
    rows = []
    for q_from, q_to in zip(shares[:-1], shares[1:]):
        _, dr_from, _, _, _ = _action_vector(D, "B1", q_from)
        _, dr_to, _, _, _ = _action_vector(D, "B1", q_to)
        stat = _paired(dr_to - dr_from)
        added_sends = int(round(D.n * (q_to - q_from)))
        marginal_rev = stat["diff"] / (q_to - q_from)
        marginal_profit = gross_margin * marginal_rev - send_cost_usd
        rows.append({
            "from_share": q_from, "to_share": q_to,
            "added_sends": added_sends,
            "delta_revenue_per_customer_usd": stat["diff"],
            "se": stat["se"],
            "ci_low": stat["ci_low"], "ci_high": stat["ci_high"], "p": stat["p"],
            "ci_crosses_zero": bool(stat["ci_low"] < 0 < stat["ci_high"]),
            "marginal_revenue_per_send_usd": marginal_rev,
            "marginal_revenue_ci_low_usd": stat["ci_low"] / (q_to - q_from),
            "marginal_revenue_ci_high_usd": stat["ci_high"] / (q_to - q_from),
            "marginal_profit_per_send_usd": marginal_profit,
            "total_marginal_profit_usd": D.n * (gross_margin * stat["diff"] - send_cost_usd * (q_to - q_from)),
            "exploratory": True,
        })
    return {
        "scenario": "historical_experiment_replay",
        "strategy": "B1",
        "method": "基于冻结 DR 影响函数的相邻已评价档位差；探索性分析，非预注册检验",
        "intervals": rows,
        "optimal_budget_claim": False,
        "budget_claim_note": (
            "沿历史消费排序扩张时，边际收入点估计总体下降；覆盖率超过 20% 后各扩张区间"
            "估计不确定性较大，尚不足以确定最优触达比例（−$0.2167 → −$0.1603 非严格单调递减）。"
        ),
        "assumptions": _apply_assumptions(gross_margin, send_cost_usd),
        "limitations": C.RISK_NOTES,
    }


def break_even(strategy_a: str, strategy_b: str = "P0",
               budget_share: float = 1.0,
               gross_margin: float = C.DEFAULT_GROSS_MARGIN) -> dict[str, Any]:
    """单封盈亏平衡成本 c* = g·ΔR/(q_A−q_B)，完整继承 Phase 7.1 口径。

    交换 A/B 后分子分母同时变号，临界成本保持一致，不等号方向翻转，
    CI 端点按分母符号正确排序；同预算下成本抵消，不输出有限临界点。
    """
    q = validate_budget_share(budget_share)
    D = get_holdout_data()
    allowed = allowed_strategies(q)
    if strategy_a not in allowed or strategy_b not in allowed:
        raise ValueError(f"预算 {q:.0%} 下可用策略: {sorted(allowed)}")
    pi_a, dr_a, _, _, _ = _action_vector(D, strategy_a, q)
    pi_b, dr_b, _, _, _ = _action_vector(D, strategy_b, q)
    stat = _paired(dr_a - dr_b)
    qa = float(np.mean(pi_a == 1)) if pi_a is not None else q
    qb = float(np.mean(pi_b == 1)) if pi_b is not None else q
    if strategy_a == "B0":
        qa = q
    if strategy_b == "B0":
        qb = q
    dr, lo, hi = stat["diff"], stat["ci_low"], stat["ci_high"]
    dq = qa - qb
    ci_crosses_zero = bool(lo < 0 < hi)
    applicable = abs(dq) >= 1e-12

    c_star = c_lo = c_hi = None
    if applicable:
        c_star = float(gross_margin * dr / dq)
        a_, b_ = gross_margin * lo / dq, gross_margin * hi / dq
        c_lo, c_hi = float(min(a_, b_)), float(max(a_, b_))
        if dr > 0 and dq > 0:
            state = "存在非负成本临界点（c < c* 时 A 占优）"
            if gross_margin == 0:
                reason = "毛利率为 0，临界点 c* = 0；任何正单封成本下 A 均不占优"
            else:
                reason = "q_A − q_B > 0 且收入增量为正，c* = gΔR/(q_A−q_B) > 0，c < c* 时 A 占优"
            if ci_crosses_zero:
                reason += "；收入增量 CI 跨零，临界点位置不稳定"
        elif dr < 0 and dq < 0:
            state = "存在非负成本临界点（c > c* 时 A 占优）"
            reason = "q_A − q_B < 0 且收入增量为负，需单封成本高于 c* 才值得缩减触达"
            if ci_crosses_zero:
                reason += "；收入增量 CI 跨零，临界点位置不稳定"
        elif abs(dr) < 1e-12:
            state = "c*=0 时持平，任何正成本下 A 劣势" if dq > 0 else "c=0 时持平，任何正成本下 A 占优"
            reason = "收入增量点估计为零，成本差决定利润差方向"
        else:
            state = "非负成本范围内不存在交点（代数临界点为负）"
            reason = (
                "非负成本范围内不存在交点：代数临界点 c* < 0；因收入增量为正且 A 发送更少，"
                "在任意非负单封成本下 A 的点估计均占优" if dq < 0 else
                "非负成本范围内不存在交点：代数临界点 c* < 0；因收入增量为负且 A 发送更多，"
                "在任意非负单封成本下 A 的点估计均不占优"
            )
            if ci_crosses_zero:
                reason += "；收入增量 CI 跨零，结论不具统计显著性"
        inequality = ("c < c* 时 A 占优" if dq > 0 else "c > c* 时 A 占优") if c_star >= 0 else "N/A（非负成本无交点）"
    else:
        if abs(dr) < 1e-12:
            state = "所有成本下持平"
            reason = "相同触达比例且收入点估计相同（含策略自身比较/100%预算退化），ΔΠ=0 对任意统一 c 成立"
        elif dr > 0:
            state = "始终占优（点估计）"
            reason = "相同触达比例下发送成本完全抵消，ΔΠ = gΔR 与单封成本无关；毛利率临界点与盈亏平衡成本均不适用"
        else:
            state = "始终处于劣势（点估计）"
            reason = "相同触达比例下发送成本完全抵消，ΔΠ = gΔR 与单封成本无关；毛利率临界点与盈亏平衡成本均不适用"
        inequality = "N/A（成本抵消）"

    return {
        "scenario": "historical_experiment_replay",
        "strategy_a": strategy_a,
        "strategy_b": strategy_b,
        "label_a": STRATEGY_BUSINESS_LABELS.get(strategy_a, strategy_a),
        "label_b": STRATEGY_BUSINESS_LABELS.get(strategy_b, strategy_b),
        "budget_share": q,
        "q_a": qa, "q_b": qb, "delta_q": dq,
        "delta_revenue_usd": dr,
        "ci_low_revenue_usd": lo,
        "ci_high_revenue_usd": hi,
        "ci_crosses_zero": ci_crosses_zero,
        "statistical_evidence_sufficient": bool(not ci_crosses_zero and abs(dr) > 1e-12),
        "gross_margin": gross_margin,
        "threshold_applicable": bool(applicable),
        "point_estimate_state": state,
        "inequality_direction": inequality,
        "breakeven_send_cost_usd": c_star,
        "breakeven_cost_ci_low_usd": c_lo,
        "breakeven_cost_ci_high_usd": c_hi,
        "state": state,  # 兼容旧字段
        "reason": reason,
        "interpretation": state + ("；收入增量 CI 跨零，证据不足" if ci_crosses_zero else ""),
        "assumptions": {
            "gross_margin": gross_margin,
            "label": C.ASSUMPTION_LABEL,
            "note": "毛利率为情景假设；成本临界点不是企业真实成本。",
        },
        "limitations": C.RISK_NOTES,
    }


def model_investment(strategy_a: str, budget_share: float = 0.20,
                     gross_margin: float = C.DEFAULT_GROSS_MARGIN,
                     send_cost_usd: float = C.DEFAULT_SEND_COST_USD,
                     extra_fixed_cost_usd: float = 0.0) -> dict[str, Any]:
    """模型相对 B1 历史消费排序的经济价值与投入上限（Phase 7.1 F* 口径）。

    F* = N × ΔΠ(A, B1) 为带符号的预计贡献利润差；
    affordable_fixed_cost_point = max(0, F*) 为可承担的非负额外固定投入上限。
    """
    q = validate_budget_share(budget_share)
    if q >= 1.0:
        raise ValueError("投入评估仅在 10/20/30/50% 预算档位有意义（100% 下全部策略等价）")
    if strategy_a not in MODEL_STRATEGIES:
        raise ValueError(f"投入评估仅支持模型策略 {MODEL_STRATEGIES}，收到 {strategy_a}")
    if extra_fixed_cost_usd < 0:
        raise ValueError("额外固定成本不可为负")
    D = get_holdout_data()
    cmp = compare(strategy_a, "B1", q, gross_margin, send_cost_usd)
    f_star = float(cmp["total_delta_profit_usd"])
    f_lo = float(D.n * cmp["profit_ci_low_usd"])
    f_hi = float(D.n * cmp["profit_ci_high_usd"])
    affordable = max(0.0, f_star)
    net = f_star - extra_fixed_cost_usd
    ci_excludes_zero = bool(cmp["ci_low"] > 0 or cmp["ci_high"] < 0)
    supports = bool(f_star > 0 and ci_excludes_zero)
    decision = DEC.explain(cmp, extra_fixed_cost_usd=extra_fixed_cost_usd)
    if f_star <= 0:
        verdict = ("模型相对历史消费排序存在预计贡献利润缺口，可承担的非负额外固定投入为 $0；"
                   "当前保留样本的收益点估计尚不足以支持新增模型投入")
    elif not ci_excludes_zero:
        verdict = "点估计为正但置信区间跨零，不足以单独支持投入决策"
    else:
        verdict = "点估计与置信区间均为正，但仍建议开展新一轮线上实验验证后再决定投入"
    return {
        "scenario": "historical_experiment_replay",
        "strategy": strategy_a,
        "label": STRATEGY_BUSINESS_LABELS[strategy_a],
        "baseline": "B1",
        "baseline_label": STRATEGY_BUSINESS_LABELS["B1"],
        "budget_share": q,
        "n_holdout": D.n,
        "delta_revenue_per_customer_usd": cmp["delta_revenue_usd"],
        "delta_profit_per_customer_usd": cmp["delta_profit_per_customer_usd"],
        "f_star_total": f_star,
        "f_star_ci_low": f_lo,
        "f_star_ci_high": f_hi,
        "affordable_fixed_cost_point": affordable,
        "extra_fixed_cost_usd": extra_fixed_cost_usd,
        "net_delta_after_investment_usd": net,
        "point_estimate_supports_investment": bool(f_star > 0),
        "evidence_supports_investment": supports,
        "next_experiment_recommended": decision["next_experiment_recommended"],
        "decision_summary": decision["decision_summary"],
        "decision_reason": decision["decision_reason"],
        "recommended_next_step": decision["recommended_next_step"],
        "decision_category": decision["decision_category"],
        "verdict": verdict,
        "evidence_type": cmp["evidence_type"],
        "p_adjusted": cmp["p_adjusted"],
        "assumptions": _apply_assumptions(gross_margin, send_cost_usd),
        "limitations": C.RISK_NOTES,
    }
