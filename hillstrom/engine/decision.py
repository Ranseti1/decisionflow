"""确定性规则式业务决策解释（统计判断、经济判断、后续行动三层分离）。

设计原则：
- 不使用单一统计显著性直接推导「是否建议下一轮实验」或「是否上线」。
- 收益方向、证据强度、经济价值、业务行动分别计算，再由确定性规则合成解释。
- 统计证据（收入增量）与经济价值（贡献利润）独立判断，收入目标与利润目标分别说明。
- 明确区分新增收入、新增毛利、触达变动成本、新增固定投入与扣除固定投入后的净差额；
  仅在确实存在额外固定投入时才进入固定投入解释。
- 明确区分单封触达成本、人均触达成本、总触达成本、触达人数、触达率差（百分点）
  与相对触达量变化（百分比），并按方案实际覆盖率解释跨预算比较。
- 禁止确定性上线、确定盈利、证明等效等措辞；所有结论限定为历史实验保留样本离线评价。
"""
from __future__ import annotations

from typing import Any

EFFECT_LABELS = {
    "positive": "预计收益增加",
    "negative": "预计收益减少",
    "zero": "预计基本持平",
}

CATEGORY_LABELS = {
    "identical_policy": "策略等价，不重复解释为独立证据",
    "preregistered_significant_positive": "预注册校正后显著正向",
    "preregistered_significant_negative": "预注册校正后显著负向",
    "preregistered_inconclusive_positive": "正向但证据不足",
    "preregistered_inconclusive_negative": "负向且证据不足",
    "exploratory_potential_value": "探索性正向，具备验证价值",
    "exploratory_not_supported": "探索性证据不足，暂缓投入",
    "exploratory_adverse": "探索性负向，暂缓投入",
}


def _money(x: float | None) -> str:
    if x is None:
        return "N/A"
    return f"${x:,.2f}"


def _signed_money(x: float | None) -> str:
    if x is None:
        return "N/A"
    return f"{'+' if x > 0 else '-' if x < 0 else ''}${abs(x):,.2f}"


def _fmt_p(p: float | None) -> str:
    return "无确认性校正值" if p is None else f"{p:.4f}"


def explain(context: dict[str, Any], extra_fixed_cost_usd: float = 0.0) -> dict[str, Any]:
    """由策略对比结果生成三维度决策解释。

    Parameters
    ----------
    context: compare() 的结果字典（至少包含经济差额与统计证据字段）。
    extra_fixed_cost_usd: 若用户设定了新增模型固定投入，纳入经济判断。
    """
    a = str(context.get("label_a") or context.get("strategy_a") or "方案 A")
    b = str(context.get("label_b") or context.get("strategy_b") or "方案 B")
    q = float(context.get("budget_share", 0.2))
    n = int(context.get("n_holdout", 12800))
    n_a = int(context.get("n_targeted_a", 0))
    n_b = int(context.get("n_targeted_b", 0))
    qa = float(context.get("send_share_a", n_a / n if n else q))
    qb = float(context.get("send_share_b", n_b / n if n else q))
    delta_r = float(context.get("delta_revenue_usd", 0.0))
    ci_low = float(context.get("ci_low", 0.0))
    ci_high = float(context.get("ci_high", 0.0))
    delta_profit = float(context.get("delta_profit_per_customer_usd", 0.0))
    total_profit = float(context.get("total_delta_profit_usd", 0.0))
    delta_send_share = float(context.get("delta_send_share", qa - qb))
    delta_cost = float(context.get("delta_cost_per_customer_usd", 0.0))
    cost_a = float(context.get("cost_a_usd", 0.0))
    cost_b = float(context.get("cost_b_usd", 0.0))
    cost_per_customer_a = float(context.get("cost_per_customer_a_usd", qa * context.get("assumptions", {}).get("send_cost_usd", 0.05)))
    cost_per_customer_b = float(context.get("cost_per_customer_b_usd", qb * context.get("assumptions", {}).get("send_cost_usd", 0.05)))
    total_cost_delta = float(context.get("total_cost_delta_usd", cost_a - cost_b))
    delta_send_share_pp = float(context.get("delta_send_share_pp", delta_send_share * 100.0))
    relative_send_volume = context.get("relative_send_volume_change", (delta_send_share / qb) if qb > 0 else None)
    assumptions = context.get("assumptions") or {}
    gross_margin = float(assumptions.get("gross_margin", 0.4))
    send_cost = float(assumptions.get("send_cost_usd", 0.05))
    incremental_revenue_total = float(context.get("incremental_revenue_total_usd", n * delta_r))
    incremental_gross_margin_total = float(context.get(
        "incremental_gross_margin_total_usd", n * gross_margin * delta_r))

    evidence_type = str(context.get("evidence_type", "exploratory"))
    evidence_level = str(context.get("evidence_level", "探索性比较（非预注册）"))
    p_adj = context.get("p_adjusted")
    p_raw = context.get("p_raw")
    identical = bool(context.get("identical_policy", False))
    pre_registered = bool(context.get("pre_registered", False))
    ci_crosses = bool(context.get("ci_crosses_zero", ci_low < 0 < ci_high))
    direction = str(context.get("effect_direction", "zero"))
    direction_matches = context.get("direction_matches_research")

    # 1. 统计维度（仅收入方向证据，不推断经济价值）
    if identical:
        evidence_strength = "无统计证据（恒等策略）"
        statistical_verdict = "两方案在保留样本上动作完全一致，不做显著性检验"
    elif pre_registered:
        if p_adj is not None and p_adj < 0.05 and not ci_crosses:
            evidence_strength = "预注册多重校正后显著"
            statistical_verdict = f"通过{evidence_level}的多重比较校正（Holm P={p_adj:.6f}），95% 置信区间不含零"
        else:
            evidence_strength = "预注册比较未达证据阈值"
            p_str = f"{p_adj:.6f}" if p_adj is not None else _fmt_p(p_adj)
            statistical_verdict = (
                f"属于{evidence_level}，Holm P={p_str}，"
                + ("置信区间跨零，证据强度不足以支持方向性结论" if ci_crosses else "未达显著阈值")
                + "；不能据此解释为等效"
            )
    else:
        evidence_strength = "探索性（无确认性校正）"
        statistical_verdict = (
            f"该比较不在预注册分族内，仅参考原始 P={_fmt_p(p_raw)} 与 95% 置信区间，"
            "不得作为确认性结论"
        )

    # 2. 经济维度（与统计显著性独立计算）
    tags: list[str] = []
    same_budget = abs(delta_send_share) < 1e-12
    if same_budget:
        tags.append("同预算对比")
        econ_budget = (
            f"两方案实际触达比例均为 {qa:.0%}（各约 {n_a:,} 人），单封触达成本均为 {_money(send_cost)}，"
            f"人均触达成本均为 {_money(cost_per_customer_a)}、总触达支出各约 {_money(cost_a)}，"
            f"触达成本差 {_money(total_cost_delta)}；同预算下变动成本抵消，贡献利润差由毛利率 × 人均收入差决定"
        )
    else:
        tags.append("不同预算对比")
        rel_txt = (
            "不适用（方案 B 触达量为 0）" if relative_send_volume is None else
            f"{'减少' if relative_send_volume < 0 else '增加'} {abs(float(relative_send_volume)):.0%}（相对方案 B 触达量）"
        )
        unit_cost_diff = 0.0  # 两方案使用同一单封触达成本情景假设
        econ_budget = (
            f"方案 A 实际触达 {qa:.0%}（{n_a:,} 人，人均触达成本 {_money(cost_per_customer_a)}，"
            f"总触达支出约 {_money(cost_a)}）；方案 B 实际触达 {qb:.0%}（{n_b:,} 人，"
            f"人均触达成本 {_money(cost_per_customer_b)}，总触达支出约 {_money(cost_b)}）。"
            f"单封触达成本均为 {_money(send_cost)}（单封成本差 {_money(unit_cost_diff)}）；"
            f"人均触达成本差 {_signed_money(delta_cost)}，总触达成本差 {_signed_money(total_cost_delta)}，"
            f"触达人数差 {n_a - n_b:,} 人，触达率差 {delta_send_share_pp:+.0f} 个百分点，相对触达量变化 {rel_txt}"
        )
    econ_value = (
        f"人均收入差 {_signed_money(delta_r)}（95% 区间 {_signed_money(ci_low)} 至 {_signed_money(ci_high)}），"
        f"对应新增收入 {_signed_money(incremental_revenue_total)}、按毛利率 {gross_margin:.0%} 估算新增毛利 "
        f"{_signed_money(incremental_gross_margin_total)}，扣除触达变动成本差 {_signed_money(total_cost_delta)} 后"
        f"预计总贡献利润差 {_signed_money(total_profit)}"
    )
    if gross_margin == 0.0:
        tags.append("毛利率为零")
        if abs(total_profit) < 1e-9:
            tags.append("零贡献利润")
        if same_budget:
            econ_margin = (
                "毛利率为 0，收入差不转化为贡献利润；同预算下触达成本抵消，贡献利润差为 $0.00。"
                "若以贡献利润为目标，暂无经济依据优先切换方案；若以收入为目标，可单独解读收入增量证据"
            )
        else:
            econ_margin = (
                "毛利率为 0，收入差不转化为贡献利润；贡献利润差仅由触达变动成本差决定"
                + (f"（{_signed_money(total_cost_delta)}，新增毛利不足以覆盖触达成本）" if total_profit < 0 else "")
            )
    elif extra_fixed_cost_usd > 0:
        net_after = total_profit - extra_fixed_cost_usd
        if total_profit < 0:
            econ_margin = (
                f"当前新增毛利 {_signed_money(incremental_gross_margin_total)} 不足以覆盖触达变动成本差 "
                f"{_signed_money(total_cost_delta)}，预计贡献利润差为 {_signed_money(total_profit)}；"
                f"叠加新增固定投入 {_money(extra_fixed_cost_usd)} 后净差额 {_signed_money(net_after)}；"
                "首要问题是毛利不足以覆盖触达成本，其次才是固定投入"
            )
        elif extra_fixed_cost_usd > total_profit:
            tags.append("固定投入超过预计收益")
            econ_margin = (
                f"新增固定投入 {_money(extra_fixed_cost_usd)} 超过预计总贡献利润差 "
                f"{_money(total_profit)}，扣投入后净差额 {_signed_money(net_after)}"
            )
        else:
            econ_margin = (
                f"扣除新增固定投入 {_money(extra_fixed_cost_usd)} 后净差额 {_signed_money(net_after)}"
            )
    elif total_profit < 0:
        tags.append("负贡献利润")
        econ_margin = (
            f"新增毛利 {_signed_money(incremental_gross_margin_total)} 不足以覆盖触达变动成本差 "
            f"{_signed_money(total_cost_delta)}，预计贡献利润减少 {_money(abs(total_profit))}；"
            "建议评估降低触达成本或缩小覆盖范围。亏损归因于触达变动成本；"
            "该金额为情景假设下的离线估算，不是企业实际经营利润"
        )
    elif abs(total_profit) < 1e-9:
        tags.append("零贡献利润")
        econ_margin = (
            "预计贡献利润差为零；该金额为情景假设下的离线估算，不是企业实际经营利润"
        )
    else:
        econ_margin = (
            "新增毛利高于触达变动成本差，预计贡献利润差为正；"
            "该金额为情景假设下的离线估算，不是企业实际经营利润"
        )
    economic_assessment = f"{econ_budget}；{econ_value}；{econ_margin}。"

    # 3. 行动维度（统计 + 经济联合规则，不以单一显著性决策）
    if same_budget:
        coverage_context = (
            f"在 {qa:.0%} 覆盖率、毛利率 {gross_margin:.0%}、单封成本 {_money(send_cost)} 的情景下，"
        )
    else:
        coverage_context = (
            f"方案 A 实际覆盖 {qa:.0%}、方案 B 实际覆盖 {qb:.0%}"
            f"（当前情景预算档位 {q:.0%}，该档位参考触达支出 {_money(n * q * send_cost)}），"
            f"毛利率 {gross_margin:.0%}、单封成本 {_money(send_cost)} 的情景下，"
        )
    base_reason = (
        f"{coverage_context}{a} 相对 {b} {EFFECT_LABELS.get(direction, '预计基本持平')}，"
        f"预计总贡献利润差 {_signed_money(total_profit)}。{statistical_verdict}。"
    )
    if direction_matches is False:
        base_reason += "当前展示顺序与研究登记顺序相反，已按双侧检验继承相同分族与校正结果。"
    base_reason += "结果来自历史实验保留样本离线评价，仍需通过新的线上随机实验验证。"

    if identical:
        category = "identical_policy"
        summary = f"{a} 与 {b} 在当前预算下策略等价，不重复解释为独立证据"
        next_step = "无需为两方案分别安排验证；改用真实差异化的方案进行比较"
        reason = (
            f"当前预算下两方案产生完全相同的推荐动作，收入差、成本差、利润差与标准误均为 0。"
            f"{econ_budget}。恒等比较不构成统计证据，也不代表已证明策略等效。"
        )
        next_experiment = False
    elif pre_registered and p_adj is not None and p_adj < 0.05 and not ci_crosses and direction == "positive":
        category = "preregistered_significant_positive"
        if total_profit <= 0:
            if gross_margin == 0.0 and same_budget:
                summary = (
                    f"{a}具有收入增量证据，但当前毛利率假设下无法产生额外贡献利润；"
                    "若以贡献利润为目标，暂无经济依据优先切换方案"
                )
                next_step = (
                    f"若业务目标是收入增量，可将{a}纳入下一轮线上随机实验验证；"
                    "若以贡献利润为目标，需先明确毛利率或成本假设，再决定是否切换方案"
                )
                reason = (
                    base_reason + "统计上存在正向收入增量证据，但当前毛利率假设下收入优势未转化为贡献利润；"
                    "收入目标与利润目标须分别解读，离线评价不构成上线结论。"
                )
            else:
                summary = f"{a}具有收入增量证据，但当前成本假设下预计贡献利润为负，暂无经济依据优先切换方案"
                next_step = (
                    "建议先评估降低单封触达成本或缩小覆盖范围；若以收入为目标，再设计线上实验验证"
                )
                reason = (
                    base_reason + "统计上存在正向收入增量证据，但新增毛利不足以覆盖触达变动成本，"
                    "收入目标与利润目标须分别解读，离线评价不构成上线结论。"
                )
            next_experiment = False
        else:
            summary = f"优先验证{a}"
            next_step = f"可优先将{a}纳入下一轮线上随机实验，验证其相对{b}的收益是否稳定复现"
            reason = base_reason + "方向性证据与正向经济点估计一致，但离线评价不构成上线结论。"
            next_experiment = True
    elif pre_registered and p_adj is not None and p_adj < 0.05 and not ci_crosses and direction == "negative":
        category = "preregistered_significant_negative"
        summary = f"保留{b}，暂缓为{a}追加投入"
        next_step = (
            f"建议保留{b}等简单规则，并在追加{a}的开发与维护投入前排查排序或模型失效原因；"
            "若仍有业务假设，可先做小范围诊断性实验"
        )
        reason = base_reason + "显著负向结果不支持以该方案替代当前基准。"
        next_experiment = False
    elif pre_registered and direction == "positive":
        category = "preregistered_inconclusive_positive"
        summary = (
            f"{a}具有正向收入潜力，但证据不足且当前假设下无正向贡献利润"
            if total_profit <= 0 else f"{a}具有正向潜力，但当前证据不足"
        )
        next_step = (
            f"若{a}的预计贡献利润差具备业务价值，可设计下一轮线上实验获取更充分证据；"
            "暂不建议据此直接切换策略"
        )
        reason = base_reason
        next_experiment = total_profit > 0
    elif pre_registered:
        category = "preregistered_inconclusive_negative"
        summary = f"未发现{a}优于{b}的充分证据，暂缓追加投入"
        next_step = (
            f"考虑开发与维护成本，暂不建议为{a}追加投入；"
            "若需重新评估，应先通过新一轮线上实验而非离线回放"
        )
        reason = base_reason
        next_experiment = False
    elif direction == "positive" and (total_profit > 0 or delta_send_share < 0):
        category = "exploratory_potential_value"
        budget_note = (
            f"同时减少约 {abs(delta_send_share):.0%} 触达量，收入差置信区间跨零，尚不能证明非劣"
            if delta_send_share < 0 and ci_crosses else
            ("收入差为正但置信区间跨零，尚不能确认收益" if ci_crosses else "探索性正向，未经多重校正")
        )
        summary = f"{a}具备潜在经济价值，建议进一步验证"
        next_step = (
            f"可设计针对{a}与{b}的下一轮线上随机实验；"
            "在获得确认性证据前，不将其视为已验证方案"
        )
        reason = base_reason + budget_note + "。"
        next_experiment = True
    elif direction == "negative":
        category = "exploratory_adverse"
        summary = f"{a}点估计低于{b}，暂不建议追加投入"
        next_step = f"保留{b}；仅当存在明确成本节约或新假设时，再设计小范围诊断实验"
        reason = base_reason
        next_experiment = False
    else:
        category = "exploratory_not_supported"
        summary = "当前证据不足以支持切换方案"
        next_step = "保留当前基准方案；如需比较需通过新一轮预注册在线实验"
        reason = base_reason
        next_experiment = False

    # 负利润归因：触达变动成本（而非零固定投入）导致的亏损
    if total_profit < 0 and not identical and category not in (
        "preregistered_significant_negative", "preregistered_inconclusive_negative",
        "exploratory_adverse",
    ):
        summary = f"当前毛利率与触达成本假设下{a}预计减少贡献利润，暂缓采用"
        next_step = f"建议评估降低单封触达成本或缩小覆盖范围；在收入目标与利润目标分别明确前，不优先采用{a}"
        reason += (
            f" 新增毛利 {_signed_money(incremental_gross_margin_total)} 不足以覆盖触达变动成本差 "
            f"{_signed_money(total_cost_delta)}，预计贡献利润减少 {_money(abs(total_profit))}；"
            "新增收入产生的毛利不足以覆盖触达成本，建议评估降低触达成本或缩小覆盖范围。"
        )
        next_experiment = False

    # 仅当实际存在额外固定投入时，才进入固定投入相关解释
    if extra_fixed_cost_usd > 0 and extra_fixed_cost_usd > total_profit and category in (
        "preregistered_significant_positive", "preregistered_inconclusive_positive",
        "exploratory_potential_value",
    ):
        net_after = total_profit - extra_fixed_cost_usd
        tags.append("固定投入超过预计收益")
        if total_profit < 0:
            reason += (
                f" 新增固定投入 {_money(extra_fixed_cost_usd)} 使扣除固定投入后净差额进一步降至 "
                f"{_signed_money(net_after)}，但当前亏损首先源于新增毛利不足以覆盖触达成本。"
            )
        else:
            summary = f"预计收益不足以覆盖新增固定投入，暂缓投入{a}"
            next_step = "在降低新增固定投入或取得更强在线证据前，暂缓追加模型投入"
            reason += f" 新增固定投入 {_money(extra_fixed_cost_usd)} 高于预计总贡献利润差 {_money(total_profit)}。"
        next_experiment = False

    return {
        "effect_direction": direction,
        "effect_direction_label": EFFECT_LABELS.get(direction, "预计基本持平"),
        "evidence_type": evidence_type,
        "evidence_strength": evidence_strength,
        "economic_assessment": economic_assessment,
        "decision_category": category,
        "decision_category_label": CATEGORY_LABELS.get(category, category),
        "decision_summary": summary,
        "decision_reason": reason,
        "recommended_next_step": next_step,
        "next_experiment_recommended": bool(next_experiment),
        "decision_tags": tags,
        "cost_breakdown": {
            "新增收入总额": _signed_money(incremental_revenue_total),
            "新增毛利总额": _signed_money(incremental_gross_margin_total),
            "触达变动成本差": _signed_money(total_cost_delta),
            "预计贡献利润差": _signed_money(total_profit),
            "新增固定投入": _money(extra_fixed_cost_usd),
            "扣固定投入后净差额": _signed_money(total_profit - extra_fixed_cost_usd),
        },
        "coverage_clarification": (
            f"方案 A 实际覆盖 {qa:.0%}、方案 B 实际覆盖 {qb:.0%}"
            + (f"；顶部 {_money(n * q * send_cost)} 为当前 {q:.0%} 预算档位的参考触达支出，"
               "不等同于本次对比两方案的实际支出" if not same_budget else "")
        ),
        "decision_dimensions": {
            "收益方向": EFFECT_LABELS.get(direction, "预计基本持平"),
            "证据强度": evidence_strength,
            "经济判断": economic_assessment,
            "后续行动": next_step,
        },
        "decision_note": "基于确定性业务规则的离线决策解读，不构成上线承诺或盈利保证。",
    }
