"""研究预注册多重比较分族与统计证据口径（继承 Phase 6 / 6.1 / 7.1）。

关键纪律：
- Holm 校正是研究阶段按预注册分族一次性完成的，运行时只按固定分族查表，
  绝不针对用户当前勾选的几个策略临时重算确认性 Holm 校正。
- 预注册双侧检验与用户展示顺序无关：交换 A/B 后收入差、利润差、成本差反号，
  置信区间反向并交换上下界，原始 P 值与 Holm 校正 P 值保持不变，
  涉及 A/B 两侧的购买事件诊断同步交换；仅当双向均无登记时才按探索性处理。
- 恒等策略比较不作为统计证据；不显著不能解释为等效；显著不等于建议上线。
- 本模块只负责统计证据，不给出上线或实验推荐（见 engine/decision.py）。
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np

from . import config as C
from .duckdb_store import get_reference_table

BUDGET_STRATEGIES = ("B0", "B1", "B2", "B3", "B4-A", "B4-B", "B4-C")
FULL_STRATEGIES = ("P0", "P1")

EVIDENCE_LEVEL_LABELS = {
    "primary": "主要预注册比较",
    "secondary": "次要预注册比较",
    "exploratory": "探索性比较（非预注册）",
    "identical_policy": "恒等策略（不作为统计证据）",
}

# 研究表中与 A/B 顺序相关的诊断字段（反向查询时需要互换）
_AB_SWAP_DIAGNOSTICS = (
    ("n_changed_purchases_policy_a", "n_changed_purchases_policy_b"),
    ("n_matched_conv_a", "n_matched_conv_b"),
)
# 研究表中与 A/B 顺序无关的对称诊断字段
_SYMMETRIC_DIAGNOSTICS = (
    "n_changed_decisions",
    "n_changed_purchases_all",
    "n_changed_purchases_relevant",
    "n_changed_purchase_events",
)
_DIAGNOSTIC_FIELDS = tuple(
    list(_SYMMETRIC_DIAGNOSTICS)
    + [f for pair in _AB_SWAP_DIAGNOSTICS for f in pair]
)


def research_key(name: str, budget_share: float) -> str:
    """产品策略名 -> 研究机器产物中的策略键。"""
    if budget_share < 1.0 and name in BUDGET_STRATEGIES:
        return f"{name}__q{int(round(budget_share * 100))}"
    return name


@lru_cache(maxsize=1)
def comparison_index() -> dict[tuple[str, str, float | None], dict[str, Any]]:
    """构建期固化到独立 DuckDB 的 38 项预注册比较索引。"""
    df = get_reference_table("ref_phase6_comparisons")
    out: dict[tuple[str, str, float | None], dict[str, Any]] = {}
    for row in df.to_dict("records"):
        q = row.get("budget_share")
        q = None if q is None or (isinstance(q, float) and np.isnan(q)) else round(float(q), 4)
        key = (str(row["strategy_a"]), str(row["strategy_b"]), q)
        out[key] = row
    return out


def lookup_preregistered(a: str, b: str, budget_share: float) -> tuple[dict[str, Any], str] | None:
    """按 (策略A, 策略B, 预算档位) 查找预注册比较，返回 (研究记录, 方向)。

    处理顺序：
    1. 同预算档位下先查原始方向，再查反向登记；
    2. 未找到时再查全量策略组合（budget_share 为空的研究行）的原始/反向；
    3. 双向均无登记时返回 None，由调用方按探索性比较处理。
    方向取值为 ``original``（与研究登记一致）或 ``reversed``（用户交换了 A/B）。
    """
    index = comparison_index()
    ka, kb = research_key(a, budget_share), research_key(b, budget_share)
    q_key = budget_share if (a in BUDGET_STRATEGIES or b in BUDGET_STRATEGIES) else None
    candidate_qs = [q_key, None] if q_key is not None else [None]
    for q in candidate_qs:
        row = index.get((ka, kb, q))
        if row is not None:
            return row, "original"
        row = index.get((kb, ka, q))
        if row is not None:
            return row, "reversed"
    return None


def _effect_direction(diff: float) -> str:
    if abs(diff) < 1e-12:
        return "zero"
    return "positive" if diff > 0 else "negative"


def _finite_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, float) and np.isnan(val):
        return None
    return float(val)


def _directed_diagnostics(ref: dict[str, Any], direction: str) -> dict[str, Any]:
    """按用户选择的 A/B 方向映射研究表中的策略变化与购买事件诊断。"""
    out: dict[str, Any] = {}
    for field in _DIAGNOSTIC_FIELDS:
        val = _finite_float(ref.get(field))
        if val is None:
            continue
        if direction == "reversed":
            for src, dst in _AB_SWAP_DIAGNOSTICS:
                if field == src:
                    out[dst] = val
                    break
                if field == dst:
                    out[src] = val
                    break
            else:
                out[field] = int(val) if field == "n_changed_decisions" else val
        else:
            out[field] = int(val) if field == "n_changed_decisions" else val
    return out


def inference_block(
    a: str,
    b: str,
    budget_share: float,
    diff: float,
    se: float,
    ci_low: float,
    ci_high: float,
    p_raw_recomputed: float,
    identical_policy: bool,
    changed_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """生成统一的统计证据字段块（不含业务行动判断）。

    Parameters
    ----------
    diff / se / ci_low / ci_high / p_raw_recomputed: 产品实时计算的成对 DR 差值统计
    identical_policy: 两条策略影响函数逐点一致（如 100% 预算下全部策略归并为 P1）
    changed_stats: 策略变化人数与相关购买事件诊断（解析随机策略为 None）
    """
    ci_crosses_zero = bool(ci_low < 0 < ci_high)
    direction = _effect_direction(diff)
    base = {
        "p_raw": 1.0 if identical_policy else float(p_raw_recomputed),
        "p_raw_recomputed": float(p_raw_recomputed),
        "p_adjusted": None,
        "p_holm": None,
        "adjustment_method": "not_applicable_identical_policy" if identical_policy
        else "none (exploratory, not pre-registered)",
        "comparison_family": "identical_policy" if identical_policy
        else "exploratory_user_defined",
        "evidence_type": "identical_policy" if identical_policy else "exploratory",
        "evidence_level": EVIDENCE_LEVEL_LABELS["identical_policy" if identical_policy else "exploratory"],
        "pre_registered": False,
        "effect_direction": direction,
        "confidence_interval": {"level": 0.95, "low": float(ci_low), "high": float(ci_high)},
        "ci_crosses_zero": ci_crosses_zero,
        "identical_policy": bool(identical_policy),
        "statistical_evidence_sufficient": False,
        "preregistered_direction": None,
        "direction_matches_research": None,
        "research_registered_order": None,
        "n_changed_decisions": None,
        "n_changed_purchases_all": None,
        "n_changed_purchases_relevant": None,
        "changed_diagnostics_applicable": changed_stats is not None,
        "equivalent_policy_group": None,
        "contains_random_strategy": None,
    }
    if changed_stats:
        base.update(changed_stats)

    if identical_policy:
        base["evidence_note"] = (
            "两条策略在保留样本上产生完全相同的推荐动作与 DR 影响函数，"
            "收入差、成本差、利润差与标准误均为 0；恒等比较不作为统计证据。"
        )
        return base

    found = lookup_preregistered(a, b, budget_share)
    if found is not None:
        ref, match_direction = found
        primary = bool(ref["primary"])
        p_adj = _finite_float(ref.get("p_holm"))
        evidence_type = "primary" if primary else "secondary"
        # 双侧检验：统计显著性只看校正 P 值与 CI 是否排斥 0，与 A/B 方向无关
        significant = p_adj is not None and p_adj < 0.05 and (ci_low > 0 or ci_high < 0)
        # 研究表登记的 CI 按用户方向反向并交换上下界
        ref_lo, ref_hi = _finite_float(ref.get("ci_low")), _finite_float(ref.get("ci_high"))
        if ref_lo is not None and ref_hi is not None:
            research_ci = {
                "level": 0.95,
                "low": -ref_hi if match_direction == "reversed" else ref_lo,
                "high": -ref_lo if match_direction == "reversed" else ref_hi,
            }
        else:
            research_ci = None
        base.update({
            "p_raw": float(p_raw_recomputed),
            "p_raw_research": _finite_float(ref.get("p_raw")),
            "p_adjusted": p_adj,
            "p_holm": p_adj,
            "adjustment_method": "Holm (pre-registered family)",
            "comparison_family": str(ref["family"]),
            "evidence_type": evidence_type,
            "evidence_level": EVIDENCE_LEVEL_LABELS[evidence_type],
            "pre_registered": True,
            "statistical_evidence_sufficient": bool(significant),
            "preregistered_direction": match_direction,
            "direction_matches_research": match_direction == "original",
            "research_registered_order": {
                "strategy_a": str(ref["strategy_a"]),
                "strategy_b": str(ref["strategy_b"]),
            },
            "confidence_interval_research": research_ci,
            "equivalent_policy_group": ref.get("equivalent_policy_group"),
            "contains_random_strategy": bool(ref.get("contains_random_strategy")),
        })
        if changed_stats is None and not base["contains_random_strategy"]:
            base.update(_directed_diagnostics(ref, match_direction))
        if base["contains_random_strategy"]:
            base["changed_diagnostics_applicable"] = False
            base["changed_diagnostics_note"] = "含解析随机策略，无确定性推荐动作，策略变化人数与相关购买事件不适用"
        direction_note = (
            "" if match_direction == "original"
            else "（当前展示顺序与研究登记顺序相反，已按双侧检验继承相同分族与校正结果并反向差值与区间）"
        )
        if not significant:
            base["evidence_note"] = (
                f"属于研究预注册{base['evidence_level']}（{ref['family']}），"
                f"Holm 校正 P={p_adj:.6f}；未达到统计证据阈值，不能据此解释为等效或建议上线。"
                if p_adj is not None else "预注册比较缺少 Holm 校正值，不做统计推断。"
            ) + direction_note
        else:
            base["evidence_note"] = (
                f"属于研究预注册{base['evidence_level']}（{ref['family']}），"
                f"Holm 校正 P={p_adj:.6f}；统计证据仍来自历史实验保留样本离线评价，"
                "建议开展新一轮线上实验验证，不直接等同于上线决定。"
            ) + direction_note
        return base

    # 探索性自由比较（双向均无预注册登记）
    exploratory_significant = p_raw_recomputed < 0.05 and (ci_low > 0 or ci_high < 0)
    base["statistical_evidence_sufficient"] = bool(exploratory_significant)
    base["evidence_note"] = (
        "该比较未在研究预注册多重比较分族中，标记为探索性；"
        "仅提供原始 P 值与 95% 置信区间，不提供确认性 Holm 校正，"
        "不得作为上线依据，也不得将不显著解释为等效。"
    )
    return base
