"""P6 Hillstrom 营销报告构建层（公共报告框架 + 独立业务模板与能力门控）。

坚持 Codex 1447 数据类型能力门控：
- 历史随机实验（demo）：在设计支持范围内报告营销增量（USD）；
- 自有客户名单：仅冻结模型评分与情景模拟，禁止未经验证的因果收益；
- 自有实验未成熟：仅分组质量、数据质量与观察进度；
- 自有实验满足准入：按实验设计及统计检查生成相应结果；
- 非随机观察数据：描述性分析及相关性结论。
与 Olist 的数据、币种、模型完全隔离。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from engine import analytics as A
from engine import marketing_service as MVS
from engine import reports_common as R
from engine import strategy as STRAT

METRIC_DICT = {
    "n_customers": ("客户数", "当前 Hillstrom 数据集客户数，USD 工作空间"),
    "n_records": ("实验记录数", "实验分配与结果记录数"),
    "n_visits": ("访问数", "历史随机实验组访问合计"),
    "n_conversions": ("购买数", "历史随机实验组购买合计"),
    "total_spend_usd": ("消费金额（USD）", "当前周期消费金额合计"),
    "conversion_rate_pct": ("购买转化率 %", "购买数 / 客户数 × 100%"),
    "visit_rate_pct": ("访问率 %", "访问数 / 客户数 × 100%"),
    "rpu_usd": ("人均消费（USD）", "消费金额 / 客户数"),
    "incremental_spend_usd": ("营销增量（USD）", "仅实验设计支持范围内估计"),
    "budget_share_pct": ("预算占比 %", "情景模拟触达预算比例"),
    "analysis_state": ("实验分析状态", "五级状态机当前状态"),
    "causal_claim_allowed": ("因果结论准入", "统计与观察窗口准入结果"),
}


def _m(val: Any, unit: str = "", note: str = "") -> Dict[str, Any]:
    return {"value": val, "unit": unit, "note": note}


def _boundary(report: Dict[str, Any], extra: Optional[List[str]] = None) -> List[str]:
    p = report.get("reporting_period") or {}
    ver = report.get("filters", {}).get("version") or {}
    return [
        f"工作空间：Hillstrom 营销增长（USD），与 Olist 数据/模型/币种完全隔离",
        f"数据集与版本：{report.get('dataset_id')} · v{report.get('dataset_version')}",
        f"业务截止时间：{report.get('business_as_of') or ver.get('business_cutoff') or '—'}",
        f"生成时间：{report.get('created_at') or '见报告页脚'}",
        f"模型版本：{report.get('model_version')}",
        f"统计周期：{p.get('label', '实验观察窗口')}",
        f"因果声明：{'实验设计支持范围内允许' if report.get('causal_claim_allowed') else '不允许（描述性/情景模拟）'}",
        "报告默认只含聚合结果，不含客户级敏感明细；不接入大模型",
    ] + (extra or [])


def build_hillstrom_report(report_type: str, dataset_id: Optional[str] = None,
                           experiment_id: Optional[str] = None,
                           report_name: Optional[str] = None,
                           scenario_ids: Optional[List[str]] = None,
                           budget_share: float = 0.2) -> Dict[str, Any]:
    if report_type not in R.REPORT_TYPES["hillstrom"]:
        raise ValueError(f"未知 Hillstrom 报告模板：{report_type}")
    ctx = MVS.page_capabilities(dataset_id, experiment_id)
    ver = ctx["version"]
    cls = ctx["display_class"]
    did = ver["dataset_id"]
    dver = ver["active_version"]
    metrics = MVS.dataset_metrics(did)
    causal = cls == "historical_demo" or (cls == "experiment" and bool(ctx.get("causal_claim_allowed")))
    gating = {
        "display_class": cls,
        "data_source_label": ctx.get("data_source_label"),
        "data_source_policy": ctx.get("data_source_policy"),
        "causal_claim_allowed": causal,
        "allowed_conclusions": (
            "在历史随机实验设计支持范围内报告营销增量（USD）" if cls == "historical_demo" else
            "冻结模型评分与预算情景模拟；不生成未经验证的因果收益" if cls == "customers" else
            "满足统计准入后可评估正式实验效果；否则仅分组质量、数据质量与观察进度"
        ),
        "analysis_state": ctx.get("analysis_state"),
    }
    ms: Dict[str, Any] = {}
    charts: List[Dict[str, Any]] = []
    findings: List[Dict[str, Any]] = []
    actions: List[Dict[str, Any]] = []
    sections: List[Dict[str, Any]] = []

    if cls == "historical_demo":
        ov = A.overview()
        gm = ov.get("group_metrics") or {}
        keys = list(gm.keys())
        n = sum(int(gm[k]["n"]) for k in keys)
        visits = sum(int(gm[k]["visits"]) for k in keys)
        conv = sum(int(gm[k]["conversions"]) for k in keys)
        spend = round(sum(float(gm[k]["total_spend_usd"]) for k in keys), 2)
        ms = {
            "n_customers": _m(n, "", "全量实验客户"), "n_records": _m(ov["data_version"]["n_rows"], "", "历史实验记录"),
            "n_visits": _m(visits, ""), "n_conversions": _m(conv, ""),
            "total_spend_usd": _m(spend, "USD"),
            "conversion_rate_pct": _m(round(conv / n * 100, 2) if n else None, "%"),
            "visit_rate_pct": _m(round(visits / n * 100, 2) if n else None, "%"),
            "rpu_usd": _m(round(spend / n, 2) if n else None, "USD"),
            "causal_claim_allowed": _m(True, "", "历史随机实验设计支持"),
        }
        charts = [{
            "title": "各实验组访问率与购买转化率（%）", "type": "bar",
            "series": [{"key": "visit_rate_pct", "label": "访问率 %"},
                       {"key": "conversion_rate_pct", "label": "购买转化率 %"}],
            "rows": [{"label": k,
                      "visit_rate_pct": round(float(v["visit_rate"]) * 100, 2),
                      "conversion_rate_pct": round(float(v["conversion_rate"]) * 100, 2)}
                     for k, v in gm.items()],
        }]
        effects = A.experiment_effects(A.load_frame())
        top = next((e for e in effects if e.get("significant_holm")), None)
        if top:
            ms["primary_significant_effect"] = _m(
                f"{top['comparison']} · {top['metric']} +{round(float(top['ate_display']), 2)}{top['unit']}",
                "", "Newcombe 区间 + Holm-Bonferroni 校正后显著")
        findings = [{
            "title": f"历史随机实验覆盖 {n:,} 名客户，消费金额 {spend:,.2f} USD",
            "evidence": f"访问 {visits:,} 次、购买 {conv:,} 次；各实验组访问率与购买转化率见核心图表",
            "scope": "Hillstrom 历史随机实验（64,000 条，2 周观察窗口）",
        }]
        actions = [{
            "priority": "P1", "action": "在实验设计支持范围内评估邮件触达增量并复核预算情景",
            "basis": "历史随机实验具备可识别的分组设计与完整观察窗口", "scope": "历史随机实验",
        }]
        sections.append({"type": "kpi", "items": [
            {"label": "客户数", "value": f"{n:,}"}, {"label": "访问数", "value": f"{visits:,}"},
            {"label": "购买数", "value": f"{conv:,}"}, {"label": "消费金额（USD）", "value": f"{spend:,.2f}"},
            {"label": "购买转化率", "value": f"{round(conv / n * 100, 2) if n else '—'}%"},
        ]})
        if report_type in ("marketing_executive_summary", "marketing_experiment"):
            sections.append({"type": "chart", "heading": "各实验组访问率与购买转化率", "index": 0})
            sections.append({"type": "text", "heading": "效果估计与统计准入",
                             "body": "仅按预注册随机实验设计与 Holm-Bonferroni 校正结果报告营销增量；"
                                     "情景成本与毛利率为假设，不作为真实实验收益。"})
        if report_type == "marketing_budget_strategy":
            sim = STRAT.simulate(budget_share)
            strats = sim.get("strategies") or []
            rows = [[s.get("strategy"), s.get("label"), s.get("budget_share"),
                     round(float(s.get("v_dr_usd") or 0), 3),
                     round(float(s.get("comparisons", {}).get("B0", {}).get("total_delta_profit_usd") or 0), 2)]
                    for s in strats]
            sections.append({"type": "text", "heading": "预算情景假设",
                             "body": f"预算占比 {budget_share:.0%}；成本与毛利率为情景假设，仅用于历史实验回放比较。"})
            sections.append({"type": "table", "heading": "策略比较（USD）",
                             "headers": ["策略", "名称", "预算占比", "DR 人均收入 USD", "相对 B0 总利润增量 USD"],
                             "rows": rows})
            ms["budget_share_pct"] = _m(round(budget_share * 100, 1), "%", "情景假设")
    elif cls == "customers":
        ms = {
            "n_customers": _m(metrics.get("n_customers"), "", "自有客户名单"),
            "n_scoring_runs": _m(metrics.get("n_scoring_runs"), "", "冻结模型评分批次"),
            "causal_claim_allowed": _m(False, "", "自有客户名单无随机分组与实验结果"),
        }
        findings = [{
            "title": f"自有客户名单共 {metrics.get('n_customers', 0):,} 人，仅支持冻结模型评分与情景模拟",
            "evidence": f"评分批次 {metrics.get('n_scoring_runs', 0)} 次；模型版本 {ver['model_version']}",
            "scope": "当前自有客户数据集，非随机实验",
        }]
        actions = [{
            "priority": "P1", "action": "使用冻结模型排序制定触达名单，并在结果成熟后接入自有实验",
            "basis": "自有客户名单缺少对照组与实验结果，禁止因果收益主张", "scope": "自有客户数据集",
        }]
        sections.append({"type": "text", "heading": "能力门控",
                         "body": "自有客户名单仅允许冻结模型评分与情景模拟；不生成未经验证的营销增量或因果收益（USD）。"})
    else:
        exps = MVS.dataset_experiments(did, experiment_id)["experiments"]
        st = next((e["statistics"] for e in exps if str(e["meta"].get("experiment_id")) == str(ctx.get("selected_experiment_id"))), {}) if exps else {}
        ms = {
            "n_customers": _m(metrics.get("n_customers"), "", "自有实验客户"),
            "n_records": _m(metrics.get("n_records"), "", "实验记录"),
            "n_experiments": _m(metrics.get("n_experiments"), "", "实验数"),
            "analysis_state": _m(ctx.get("analysis_state"), "", "五级状态机"),
            "causal_claim_allowed": _m(causal, "", "统计与观察窗口准入"),
        }
        if st:
            for k in ("n_assigned", "n_mature", "maturity_rate", "srm_p_value", "causal_claim_allowed"):
                if k in st:
                    ms[k] = _m(st[k], "", "自有实验统计诊断")
        findings = [{
            "title": f"自有实验状态：{ctx.get('analysis_state')}，因果准入={'通过' if causal else '未通过'}",
            "evidence": "仅基于当前实验分组质量、数据质量与观察进度",
            "scope": f"自有实验 {ctx.get('selected_experiment_id') or '—'}",
        }]
        actions = [{
            "priority": "P1", "action": "继续观察未成熟客户并完成统计诊断后再评估正式效果",
            "basis": "未满足观察窗口或统计准入条件时不得输出因果收益", "scope": "自有营销实验",
        }]
        sections.append({"type": "text", "heading": "能力门控与观察进度",
                         "body": gating["allowed_conclusions"] + "；" + (ctx.get("footer_note") or "")})

    sections.append({"type": "text", "heading": "本期最重要的经营发现",
                     "body": "；".join(f"({i+1}) {x['title']}｜{x['scope']}" for i, x in enumerate(findings)) or "—"})
    if charts:
        sections.append({"type": "chart", "heading": "核心图表", "index": 0})
    sections.append({"type": "table", "heading": "经营行动建议（规则触发）",
                     "headers": ["优先级", "建议行动", "触发依据", "适用范围"],
                     "rows": [[a["priority"], a["action"], a["basis"], a["scope"]] for a in actions] or [["—", "无", "—", "—"]]})
    boundary = {"type": "boundary", "items": _boundary({
        "dataset_id": did, "dataset_version": dver,
        "business_as_of": ver.get("business_cutoff"), "model_version": ver["model_version"],
        "causal_claim_allowed": causal, "reporting_period": {"label": "实验观察窗口 / 当前数据集"},
    }, [ctx.get("footer_note") or ""])}
    sections.append(boundary)
    pages = [{"title": R.REPORT_TYPES["hillstrom"][report_type]["title"],
              "subtitle": f"{ctx.get('data_source_label')} · USD", "sections": sections}]
    if cls == "historical_demo" and report_type == "marketing_experiment":
        bal = A.balance_table(A.load_frame())
        effects = A.experiment_effects(A.load_frame())
        pages.append({"title": "第 2 页 · 分组质量、随机化检查与样本成熟度",
                      "subtitle": "64,000 条历史随机实验记录 · 14 天观察窗口", "sections": [
            {"type": "text", "heading": "随机化与协变量平衡",
             "body": "按预注册随机分配比例与协变量标准化差异检查分组质量；下表为关键协变量平衡诊断。"},
            {"type": "table", "heading": "协变量平衡表",
             "headers": ["协变量", "实验组均值", "对照组均值", "标准化差异 / 检验"],
             "rows": [[b.get("feature") or b.get("covariate"), b.get("mean_treat"), b.get("mean_control"),
                       b.get("smd") or b.get("p_value")] for b in bal[:10]]},
            {"type": "text", "heading": "样本成熟度",
             "body": "历史随机实验观察窗口固定为邮件分配后 2 周，所有客户均完成观察；"
                     "自有实验须按五级状态机判断成熟度，未成熟客户不得按未购买处理。"},
        ]})
        pages.append({"title": "第 3 页 · 效果估计与统计推断", "subtitle": "Newcombe 区间 + Holm-Bonferroni 校正", "sections": [
            {"type": "table", "heading": "实验效果估计",
             "headers": ["比较", "指标", "ATE", "Holm 校正 p", "显著"],
             "rows": [[e.get("comparison"), e.get("metric"), e.get("ate_display"),
                       e.get("p_holm"), e.get("significant_holm")] for e in effects[:12]]},
            {"type": "text", "heading": "结论边界",
             "body": "仅对预注册随机实验在设计支持范围内报告营销增量；成本与毛利率为情景假设，不构成财务承诺。"},
            boundary,
        ]})
    elif cls == "historical_demo" and report_type == "marketing_budget_strategy":
        pages.append({"title": "第 2 页 · 预算比例、客户选择与成本假设", "subtitle": "USD", "sections": [
            {"type": "text", "heading": "成本与毛利率假设",
             "body": "发送成本与毛利率来自历史情景假设；预算占比决定触达规模，"
                     "客户选择按冻结模型增量排序，不使用 Olist 数据或模型。"},
            {"type": "chart", "heading": "各实验组访问率与购买转化率", "index": 0},
            {"type": "text", "heading": "实验对象与分组隔离",
             "body": "所有比较限定在同一 Hillstrom 历史随机实验与同一数据版本内；不同实验或版本不得数值排名。"},
        ]})
        pages.append({"title": "第 3 页 · 策略比较与未验证假设", "subtitle": "USD", "sections": [
            {"type": "text", "heading": "尚未验证的假设",
             "body": "1) 新客群对邮件触达的响应与历史实验人群一致；2) 发送成本与毛利率假设稳定；"
                     "3) 历史策略价值评价使用保留测试集，不重复用于训练。"},
            {"type": "text", "heading": "能力隔离",
             "body": "自有客户名单与未成熟自有实验禁止生成未经验证的因果收益；所有报告默认不含客户级敏感明细。"},
            boundary,
        ]})

    report = {
        "report_name": report_name or R.REPORT_TYPES["hillstrom"][report_type]["title"],
        "report_type": report_type, "workspace_id": "hillstrom", "currency": "USD",
        "dataset_id": did, "dataset_version": dver,
        "business_as_of": ver.get("business_cutoff"),
        "reporting_period": {"mode": "experiment_window", "label": "实验观察窗口 / 当前数据集",
                             "comparison_period": None},
        "filters": {"version": ver, "experiment_id": experiment_id or ctx.get("selected_experiment_id"),
                    "budget_share": budget_share},
        "scenario_ids": scenario_ids or [], "experiment_id": experiment_id or ctx.get("selected_experiment_id"),
        "model_version": ver["model_version"],
        "metrics_snapshot": ms,
        "conclusions_snapshot": {"findings": findings, "actions": actions, "gating": gating,
                                 "metric_dict": {k: {"label": v[0], "definition": v[1]} for k, v in METRIC_DICT.items()},
                                 "rule_engine": "规则引擎自动撰写，不接入大模型"},
        "chart_data_snapshot": {"charts": charts},
        "pages": pages,
        "data_completeness": {"summary": ctx.get("data_source_policy") or "当前数据集", "display_class": cls},
        "causal_claim_allowed": causal,
    }
    return report
