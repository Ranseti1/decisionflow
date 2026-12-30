"""Hillstrom 数据管理业务门面：指标、质量、导入记录、实验统计与页面能力门控。"""
from __future__ import annotations

import json
from os import PathLike
from typing import Any, Dict, List, Optional

import duckdb
import pandas as pd

from . import config as C
from . import datasets as DS
from . import experiment_stats as ES
from . import marketing_import as MI
from . import marketing_scoring as MS
from .models import get_model_service


def _read(db: PathLike, table: str) -> pd.DataFrame:  # type: ignore[name-defined]
    with DS.connect_db(db, read_only=True) as con:
        tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        return con.execute(f'SELECT * FROM "{table}"').df() if table in tables else pd.DataFrame()


def _version_block(dataset_id: Optional[str] = None) -> Dict[str, Any]:
    d = DS.get_dataset(dataset_id or DS.load_registry()["active_dataset_id"])
    return {
        "workspace": "hillstrom", "release_version": "1.0.0-rc.1",
        "dataset_id": d["dataset_id"], "dataset_name": d["name"],
        "dataset_type": d["dataset_type"], "display_class": d["display_class"],
        "active_version": d["active_version"],
        "business_cutoff": d.get("business_cutoff"),
        "status": d["status"], "read_only": d["read_only"],
        "model_version": C.MODEL_VERSION, "model_sha256": get_model_service().sha256,
        "currency": "USD", "non_olist_isolation": "与 Olist 工作空间数据、模型与特征完全独立",
    }


def dataset_metrics(dataset_id: str) -> Dict[str, Any]:
    d = DS.get_dataset(dataset_id)
    db = DS.resolve_db_path(dataset_id)
    cls = d["display_class"]
    if cls == "customers":
        cust = _read(db, "customers")
        runs = _read(db, "scoring_runs")
        return {
            "version": _version_block(dataset_id), "display_class": cls,
            "n_customers": int(len(cust)), "n_experiments": 0,
            "observation_window_days": None, "model_status": "冻结（仅辅助排序）",
            "n_scoring_runs": int(len(runs)),
            "last_run_id": str(runs["run_id"].iloc[-1]) if not runs.empty else None,
            "currency": "USD",
        }
    if cls == "experiment":
        rec = _read(db, "experiment_records")
        exps = _read(db, "experiments")
        return {
            "version": _version_block(dataset_id), "display_class": cls,
            "n_customers": int(rec["customer_id"].nunique()) if not rec.empty else 0,
            "n_records": int(len(rec)), "n_experiments": int(len(exps)),
            "observation_window_days": (float(exps["observation_window_days"].iloc[0])
                                        if not exps.empty else None),
            "experiment_ids": [str(x) for x in exps["experiment_id"].tolist()] if not exps.empty else [],
            "model_status": "冻结（统计条件满足后才可评估）",
            "currency": "USD",
        }
    dim = _read(db, "dim_customers")
    fe = _read(db, "fact_experiment")
    return {
        "version": _version_block(dataset_id), "display_class": "historical_demo",
        "n_customers": int(len(dim)), "n_records": int(len(fe)), "n_experiments": 1,
        "observation_window_days": 14, "model_status": "冻结",
        "readonly": d["read_only"], "currency": "USD",
    }


def dataset_quality(dataset_id: str) -> Dict[str, Any]:
    d = DS.get_dataset(dataset_id)
    db = DS.resolve_db_path(dataset_id)
    issues = _read(db, "meta_quality_issues")
    issues_list = issues.to_dict("records") if not issues.empty else []
    by_level = issues["level"].value_counts().to_dict() if not issues.empty else {}
    diag: Dict[str, Any] = {}
    if d["display_class"] == "customers":
        cust = _read(db, "customers")
        diag = MS.applicability_check(cust)
    elif d["display_class"] == "experiment":
        rec = _read(db, "experiment_records")
        exps = _read(db, "experiments")
        meta = exps.to_dict("records")[0] if not exps.empty else {"experiment_id": None}
        sub = rec[rec["experiment_id"] == meta["experiment_id"]] if not rec.empty else rec
        diag = MI.experiment_statistics(sub, meta) if not sub.empty else MI.experiment_statistics(pd.DataFrame(), meta)
    else:
        diag = {"n_rows": int(len(_read(db, "dim_customers"))), "readonly_demo": True}
    return {"version": _version_block(dataset_id), "total": len(issues_list),
            "by_level": by_level, "issues": issues_list[-300:], "diagnostics": diag}


def dataset_imports(dataset_id: str) -> List[Dict[str, Any]]:
    reg = DS.load_registry()
    return [x for x in reg["imports"] if x["dataset_id"] == dataset_id]


def _normalize_experiment_meta(meta: Dict[str, Any]) -> Dict[str, Any]:
    """兼容早期数据集缺少设计字段的情况；缺失不伪造，由准入检查标记为待复核。"""
    out = dict(meta)
    for col in ("assignment_probability", "analysis_population_rule", "pre_registered"):
        out.setdefault(col, "" if col != "analysis_population_rule" else "预先定义的全部分配客户（ITT）")
    return out


def dataset_experiments(dataset_id: str, experiment_id: Optional[str] = None) -> Dict[str, Any]:
    d = DS.get_dataset(dataset_id)
    db = DS.resolve_db_path(dataset_id)
    exps = _read(db, "experiments")
    rec = _read(db, "experiment_records")
    items = []
    for _, row in exps.iterrows():
        meta = _normalize_experiment_meta(row.to_dict())
        if experiment_id and str(meta.get("experiment_id")) != str(experiment_id):
            continue
        sub = rec[rec["experiment_id"] == meta["experiment_id"]] if not rec.empty else pd.DataFrame()
        items.append({"meta": meta, "statistics": MI.experiment_statistics(sub, meta)})
    selected = experiment_id or (str(items[0]["meta"]["experiment_id"]) if items else None)
    cutoff = d.get("business_cutoff")
    return {"version": _version_block(dataset_id), "experiments": items,
            "selected_experiment_id": selected, "business_cutoff": cutoff}


def dataset_applicability(dataset_id: str) -> Dict[str, Any]:
    d = DS.get_dataset(dataset_id)
    if d["display_class"] != "customers":
        return {"version": _version_block(dataset_id), "status": "not_customer_dataset",
                "applicable": None, "reason": "仅自有客户评分数据集需要模型适用性检查"}
    cust = _read(DS.resolve_db_path(dataset_id), "customers")
    with DS.connect_db(C.DUCKDB_PATH, read_only=True) as con:
        ref = con.execute("SELECT recency, history FROM dim_customers WHERE split='dev'").df()
    out = MS.applicability_check(cust, ref)
    return {"version": _version_block(dataset_id), **out}


def dataset_impact(dataset_id: str, import_id: str) -> Dict[str, Any]:
    rec = DS.get_import(import_id)
    if rec is None or rec["dataset_id"] != dataset_id:
        raise KeyError("导入批次不存在")
    return {
        "version": _version_block(dataset_id), "import_id": import_id,
        "import_type": rec["import_type"], "n_rows": rec["n_rows"],
        "n_errors": rec["n_errors"], "issues": rec["issues"],
        "diagnostics": rec["diagnostics"],
        "base_dataset_version": rec["base_dataset_version"],
        "base_content_digest": rec["base_content_digest"],
        "candidate_content_digest": rec["candidate_content_digest"],
        "would_change_content": rec["base_content_digest"] != rec["candidate_content_digest"],
        "note": "生效前影响预览：候选库独立构建，确认前当前活动数据集零改动",
    }


def page_capabilities(dataset_id: Optional[str] = None,
                      experiment_id: Optional[str] = None) -> Dict[str, Any]:
    """P3.8B.1.4 数据集与业务页面能力矩阵；所有启用页面均有对应自有数据接口，绝不回退演示库。"""
    d = DS.get_dataset(dataset_id or DS.load_registry()["active_dataset_id"])
    cls = d["display_class"]
    ver = _version_block(d["dataset_id"])
    if cls == "historical_demo":
        return {
            "version": ver, "display_class": cls,
            "capabilities": {
                "workbench": {"enabled": True, "mode": "完整历史回放", "reason": None},
                "customers": {"enabled": True, "mode": "完整历史画像", "reason": None},
                "experiments": {"enabled": True, "mode": "完整历史实验评估", "reason": None},
                "uplift": {"enabled": True, "mode": "历史验证与新客户评分（因果分离）", "reason": None},
                "lab": {"enabled": True, "mode": "历史策略验证", "reason": None},
                "data": {"enabled": True, "mode": "只读演示" if d["read_only"] else "演示副本可更新", "reason": None},
                "reports": {"enabled": True, "mode": "营销管理层摘要 / 实验报告 / 预算策略报告（USD，实验增量）", "reason": None},
            },
            "data_source_label": "Hillstrom 历史营销实验（只读演示，64,000 条）",
            "footer_note": "数据来源：Hillstrom Email Marketing Dataset · 全部统计结果基于真实实验数据 · 成本与毛利率为情景假设 · 暂不公开发布",
            "data_source_policy": "读取当前选定数据集；禁止静默读取演示库真实结果填充自有数据页面",
        }
    if cls == "customers":
        diag = dataset_applicability(d["dataset_id"])
        m = dataset_metrics(d["dataset_id"])
        # 少量超出训练范围按契约仅告警不硬截断；分布显著偏移才禁用冻结模型评分
        can_score = (diag.get("applicable") or
                     (diag.get("status") == "applicable_with_caveats" and
                      "distribution_shift" not in diag.get("flags", [])))
        applicable = bool(can_score and m["n_customers"] > 0)
        return {
            "version": ver, "display_class": cls,
            "capabilities": {
                "workbench": {"enabled": True, "mode": "当前客户名单概览", "reason": None},
                "customers": {"enabled": True, "mode": "自有客户特征分布", "reason": None},
                "experiments": {"enabled": True, "mode": "明确缺少实验结果", "reason": None},
                "uplift": {"enabled": applicable, "mode": "冻结模型增量评分与预算名单",
                           "reason": None if applicable else "客户特征超出训练范围或分布差异过大，冻结模型外推不可靠"},
                "lab": {"enabled": True, "mode": "冻结模型情景模拟（非因果收益）", "reason": None},
                "data": {"enabled": True, "mode": "客户名单导入与评分更新", "reason": None},
                "reports": {"enabled": True, "mode": "冻结模型评分与情景模拟报告（禁止因果收益）", "reason": None},
            },
            "data_source_label": f"自有客户名单：{d['name']}（v{d['active_version']}，{m['n_customers']} 人）",
            "footer_note": f"数据来源：{d['name']} · v{d['active_version']} · 仅客户特征与冻结模型外推估计，非真实营销实验结果 · causal_claim_allowed=false",
            "data_source_policy": "所有客户特征与评分均来自当前自有客户数据集，不使用演示库真实结果回退",
        }
    exps = dataset_experiments(d["dataset_id"], experiment_id)["experiments"]
    selected_meta = next((e["meta"] for e in exps
                          if str(e["meta"].get("experiment_id")) == str(experiment_id)), None) if experiment_id else None
    if selected_meta is None and exps:
        selected_meta = exps[0]["meta"]
    selected_stat = next((e["statistics"] for e in exps
                          if str(e["meta"].get("experiment_id")) == str(selected_meta.get("experiment_id"))), None) if selected_meta else None
    ready = bool(selected_stat and selected_stat.get("causal_claim_allowed"))
    state = selected_stat.get("analysis_state") if selected_stat else "not_started"
    has_records = bool(selected_stat and selected_stat.get("n_assigned", 0) > 0)
    return {
        "version": ver, "display_class": cls,
        "selected_experiment_id": selected_meta.get("experiment_id") if selected_meta else None,
        "analysis_state": state,
        "causal_claim_allowed": ready,
        "capabilities": {
            "workbench": {"enabled": True, "mode": "当前实验概览与完成进度", "reason": None},
            "customers": {"enabled": True, "mode": "各实验组人群特征与平衡性", "reason": None},
            "experiments": {"enabled": has_records, "mode": f"当前实验统计（{state}）",
                            "reason": None if has_records else "尚未导入实验分组，请先在营销数据管理页面导入"},
            "uplift": {"enabled": has_records, "mode": "实验前特征兼容，冻结模型评分（因果分离）",
                       "reason": None if has_records else "尚未导入含 7 项实验前特征的分组数据"},
            "lab": {"enabled": ready, "mode": "满足统计准入后可评估" if not ready else "可评估（独立实验效果）",
                    "reason": None if ready else "当前实验分析状态为「" + ES.ANALYSIS_STATES.get(state, state) + "」；须先满足预先定义设计、观察窗口成熟、结果完整与统计诊断条件"},
            "data": {"enabled": True, "mode": "实验分组与结果分批更新", "reason": None},
            "reports": {"enabled": True,
                        "mode": "满足准入后可报告正式效果；否则仅分组质量与观察进度" if ready else "仅分组质量、数据质量与观察进度",
                        "reason": None},
        },
        "data_source_label": (f"自有营销实验：{d['name']} · {selected_meta.get('experiment_id')}"
                              f"（v{d['active_version']}，{ES.ANALYSIS_STATES.get(state, state)}）" if selected_meta else
                              f"自有营销实验：{d['name']}（v{d['active_version']}，尚未导入实验）"),
        "footer_note": (f"数据来源：{d['name']} · v{d['active_version']} · "
                        f"实验 ID {selected_meta.get('experiment_id') if selected_meta else '—'} · "
                        f"状态 {ES.ANALYSIS_STATES.get(state, state)} · "
                        + ("满足正式分析准入" if ready else "仅供进度监控与描述性差异，不开放正式因果结论")),
        "data_source_policy": "实验统计与页面标签均来自当前选定自有实验数据集；未成熟观察窗口不按未购买处理",
    }
