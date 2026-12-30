"""P3.8B.1.4 自有数据集业务页面数据视图。

所有页面严格读取当前活动数据集，不使用历史演示库作为回退来源。
"""
from __future__ import annotations

import math
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

import duckdb
import numpy as np
import pandas as pd

from . import config as C
from . import datasets as DS
from . import experiment_stats as ES
from . import marketing_scoring as MS
from . import marketing_service as MVS
from .models import get_model_service
from .validation import ValidationError

PAGES = ("workbench", "customers", "experiments", "uplift", "lab")


def _read(db, table: str) -> pd.DataFrame:
    with DS.connect_db(db, read_only=True) as con:
        return con.execute(f'SELECT * FROM "{table}"').df() if table in {
            r[0] for r in con.execute("SHOW TABLES").fetchall()} else pd.DataFrame()


def _feature_summary(df: pd.DataFrame) -> Dict[str, Any]:
    if df.empty:
        return {"n_rows": 0, "numeric": {}, "categorical": {}}
    num = {}
    for col in ("recency", "history", "mens", "womens", "newbie"):
        if col in df.columns:
            s = pd.to_numeric(df[col], errors="coerce")
            num[col] = {"min": round(float(s.min()), 3), "max": round(float(s.max()), 3),
                        "mean": round(float(s.mean()), 3), "std": round(float(s.std(ddof=1)), 3) if len(s) > 1 else 0.0}
    cat = {}
    for col in ("zip_code", "channel"):
        if col in df.columns:
            cat[col] = {str(k): int(v) for k, v in df[col].value_counts().items()}
    return {"n_rows": int(len(df)), "numeric": num, "categorical": cat}


def _group_feature_summary(df: pd.DataFrame) -> Dict[str, Any]:
    out = {}
    for seg in ES.ARMS:
        out[seg] = _feature_summary(df[df["segment"] == seg] if "segment" in df.columns else pd.DataFrame())
    return out


def _selected_experiment(dataset_id: str, experiment_id: Optional[str]) -> Dict[str, Any]:
    res = MVS.dataset_experiments(dataset_id, experiment_id)
    items = res["experiments"]
    if not items:
        return {"meta": {}, "statistics": ES.evaluate_experiment(pd.DataFrame(), {}), "experiment_ids": []}
    want = str(experiment_id) if experiment_id else str(res["selected_experiment_id"])
    item = next((x for x in items if str(x["meta"].get("experiment_id")) == want), items[0])
    return {**item, "experiment_ids": [str(x["meta"].get("experiment_id")) for x in items]}


def _latest_scoring(dataset_id: str, experiment_id: Optional[str] = None,
                    version: Optional[int] = None) -> Dict[str, Any]:
    return MS.latest_scoring_run(dataset_id, experiment_id, version)


def _experiment_customers(df: pd.DataFrame, experiment_id: Optional[str] = None) -> pd.DataFrame:
    """P4.0：先按实验 ID 过滤，再在当前实验客户范围内去重，保留各实验时点特征。"""
    cols = ["customer_id"] + C.SCORING_FEATURES
    if df.empty or not set(cols).issubset(df.columns):
        return pd.DataFrame()
    if experiment_id is not None:
        if "experiment_id" not in df.columns:
            return pd.DataFrame()
        df = df[df["experiment_id"].astype(str) == str(experiment_id)]
    return df[cols].drop_duplicates("customer_id").reset_index(drop=True)


def _model_ranking(clean: pd.DataFrame, dataset_id: str, budget_share: float,
                   gross_margin: float, send_cost_usd: float,
                   overview: Dict[str, Any], app: Dict[str, Any],
                   experiment_id: Optional[str] = None,
                   dataset_version: Optional[int] = None,
                   return_all: bool = False) -> Dict[str, Any]:
    """只读冻结模型排序与情景模拟；不修改数据集版本，不开放因果断言。"""
    preds = get_model_service().predict_three_arms(clean)
    rows = []
    for i, cid in enumerate(clean["customer_id"].tolist()):
        best = int(np.argmax([preds["m4p_mu0"][i], preds["m4p_mu1"][i], preds["m4p_mu2"][i]]))
        tau = max(0.0, float(preds["m4p_tau_mens"][i]), float(preds["m4p_tau_womens"][i]))
        rows.append({"customer_id": str(cid), "rank_score": tau,
                     "history": float(clean["history"].iloc[i]), "recency": float(clean["recency"].iloc[i]),
                     "recommended_arm": {0: "No E-Mail", 1: "Mens E-Mail", 2: "Womens E-Mail"}[best],
                     "applicability_flag": "in_range" if MS.HISTORY_MIN <= float(clean["history"].iloc[i]) <= MS.HISTORY_MAX else "out_of_training_range"})
    rows.sort(key=lambda r: (-r["rank_score"], r["customer_id"]))
    cap = max(1, min(int(round(len(rows) * budget_share)), len(rows)))
    for i, r in enumerate(rows):
        r["rank_no"] = i + 1
        r["selected"] = int(i < cap)
        if not r["selected"]:
            r["recommended_arm"] = "暂不触达"
    est_inc = sum(r["rank_score"] for r in rows[:cap])
    est_cost = cap * send_cost_usd
    return {"dataset_id": dataset_id, "dataset_version": dataset_version,
            "experiment_id": experiment_id, "n_customers": len(rows), "budget_share": budget_share,
            "budget_max_contacts": cap, "model_version": C.MODEL_VERSION,
            "model_sha256": get_model_service().sha256,
            "feature_overview": overview, "applicability": app,
            "estimated_gross_incremental_usd": round(est_inc, 4),
            "estimated_cost_usd": round(est_cost, 4),
            "estimated_net_benefit_usd": round(gross_margin * est_inc - est_cost, 4),
            "causal_claim_allowed": False,
            "metric_definition": "冻结模型外推估计，非真实 ATE / AUUC / Qini / 实际营销收益",
            "customers": rows[:200], **({"all_customers": rows} if return_all else {})}


def _simulate_customers(dataset_id: str, budget_share: float,
                        gross_margin: float, send_cost_usd: float) -> Dict[str, Any]:
    cust = _read(DS.resolve_db_path(dataset_id), "customers")
    if cust.empty:
        raise ValidationError([{"row": None, "field": "customers", "message": "当前数据集尚无有效客户名单"}])
    clean, issues, overview = MS.check_customer_data(cust)
    if clean.empty or any(i["level"] == "error" for i in issues):
        raise ValidationError([{"row": i.get("row_no"), "field": i.get("rule"), "message": i["detail"]}
                               for i in issues if i["level"] == "error"])
    with DS.connect_db(C.DUCKDB_PATH, read_only=True) as con:
        ref = con.execute("SELECT recency, history FROM dim_customers WHERE split='dev'").df()
    return _model_ranking(clean, dataset_id, budget_share, gross_margin, send_cost_usd,
                          overview, MS.applicability_check(clean, ref))


def score_experiment_features(dataset_id: str, experiment_id: Optional[str] = None,
                              budget_share: float = 0.20,
                              gross_margin: float = C.DEFAULT_GROSS_MARGIN,
                              send_cost_usd: float = C.DEFAULT_SEND_COST_USD,
                              persist: bool = True) -> Dict[str, Any]:
    """P4.0：严格按 (dataset_id, dataset_version, experiment_id) 评分并落库。

    在任何特征聚合与客户去重前先按实验 ID 过滤；多实验未指定实验时明确拒绝，
    同一客户参与不同实验时保留各自实验时点的独立特征，不开放因果断言。
    """
    d = DS.get_dataset(dataset_id)
    version = int(d["active_version"])
    if d["display_class"] != "experiment":
        raise ValidationError([{"row": None, "field": "dataset_id", "message": "仅自有营销实验数据集支持实验前特征评分"}])
    rec = _read(DS.resolve_db_path(dataset_id), "experiment_records")
    eids = (sorted({str(x).strip() for x in rec["experiment_id"].dropna().unique() if str(x).strip()})
            if not rec.empty and "experiment_id" in rec.columns else [])
    if not eids:
        raise ValidationError([{"row": None, "field": "experiment_id", "message": "实验记录缺少 experiment_id"}])
    if experiment_id is None or not str(experiment_id).strip():
        if len(eids) > 1:
            raise ValidationError([{"row": None, "field": "experiment_id",
                                    "message": f"当前数据集包含多个实验（{', '.join(eids)}），评分前必须明确选择实验 ID"}])
        eid = eids[0]
    else:
        eid = str(experiment_id).strip()
        if eid not in eids:
            raise ValidationError([{"row": None, "field": "experiment_id",
                                    "message": f"实验 ID 不存在于当前数据集：{eid}"}])
    sub = rec[rec["experiment_id"].astype(str) == eid]
    cust = _experiment_customers(sub, eid)
    if cust.empty:
        raise ValidationError([{"row": None, "field": "experiment_records", "message": "实验记录缺少 7 项实验前建模特征"}])
    clean, issues, overview = MS.check_customer_data(cust)
    if clean.empty or any(i["level"] == "error" for i in issues):
        raise ValidationError([{"row": i.get("row_no"), "field": i.get("rule"), "message": i["detail"]}
                               for i in issues if i["level"] == "error"])
    with DS.connect_db(C.DUCKDB_PATH, read_only=True) as con:
        ref = con.execute("SELECT recency, history FROM dim_customers WHERE split='dev'").df()
    res = _model_ranking(clean, dataset_id, budget_share, gross_margin, send_cost_usd,
                         overview, MS.applicability_check(clean, ref),
                         experiment_id=eid, dataset_version=version, return_all=True)
    all_rows = res.pop("all_customers")
    if persist:
        run_id = "hs_exp_score_" + uuid.uuid4().hex[:10]
        run = {
            "run_id": run_id, "created_at": datetime.now().isoformat(timespec="seconds"),
            "dataset_id": dataset_id, "version": version, "experiment_id": eid,
            "n_rows": res["n_customers"], "budget_share": round(budget_share, 4),
            "budget_max_contacts": res["budget_max_contacts"], "n_selected": res["budget_max_contacts"],
            "gross_margin": gross_margin, "send_cost_usd": send_cost_usd,
            "estimated_gross_incremental_usd": res["estimated_gross_incremental_usd"],
            "estimated_cost_usd": res["estimated_cost_usd"],
            "estimated_net_benefit_usd": res["estimated_net_benefit_usd"],
            "model_version": C.MODEL_VERSION, "model_sha256": get_model_service().sha256,
            "causal_claim_allowed": "false",
        }
        detail = pd.DataFrame([{
            "run_id": run_id, "experiment_id": eid, "customer_id": r["customer_id"],
            "rank_no": r["rank_no"], "recency": r["recency"], "history": r["history"],
            "mens": float(clean["mens"].iloc[i]), "womens": float(clean["womens"].iloc[i]),
            "zip_code": str(clean["zip_code"].iloc[i]), "newbie": float(clean["newbie"].iloc[i]),
            "channel": str(clean["channel"].iloc[i]),
            "conv_p0": 0.0, "conv_p1": 0.0, "conv_p2": 0.0,
            "expected_revenue_mens_usd": 0.0, "expected_revenue_womens_usd": 0.0,
            "expected_revenue_none_usd": 0.0, "tau_mens_usd": 0.0, "tau_womens_usd": 0.0,
            "rank_score": r["rank_score"], "recommended_arm": r["recommended_arm"],
            "selected": r["selected"], "applicability_flag": r["applicability_flag"],
        } for i, r in enumerate(all_rows)])
        MS.save_scoring_run(dataset_id, version, eid, run, detail)
        res["run_id"] = run_id
        res["run"] = run
    res["export_url"] = (f"{C.API_PREFIX}/data/business/uplift/export.csv"
                         f"?dataset_id={dataset_id}&experiment_id={eid}&budget_share={budget_share}")
    return res


def custom_page(dataset_id: str, page: str, experiment_id: Optional[str] = None,
                budget_share: float = 0.20,
                gross_margin: float = C.DEFAULT_GROSS_MARGIN,
                send_cost_usd: float = C.DEFAULT_SEND_COST_USD) -> Dict[str, Any]:
    d = DS.get_dataset(dataset_id)
    if page not in PAGES:
        raise ValidationError([{"row": None, "field": "page", "message": f"未知页面：{page}"}])
    ctx = MVS.page_capabilities(dataset_id, experiment_id)
    cls = d["display_class"]
    if cls == "historical_demo":
        raise ValidationError([{"row": None, "field": "dataset_id",
                                "message": "历史演示请使用原有业务接口；本接口仅供自有数据集"}])
    if not ctx["capabilities"][page]["enabled"]:
        raise ValidationError([{"row": None, "field": "page",
                                "message": ctx["capabilities"][page]["reason"] or "当前数据集不支持此页面"}])
    db = DS.resolve_db_path(dataset_id)
    content: Dict[str, Any] = {}

    if cls == "customers":
        cust = _read(db, "customers")
        feature = _feature_summary(cust)
        app = MVS.dataset_applicability(dataset_id)
        run = _latest_scoring(dataset_id)
        if page == "workbench":
            content = {"display_class": cls, "n_customers": int(len(cust)),
                       "n_scoring_runs": int(len(_read(db, "scoring_runs"))),
                       "feature_overview": feature, "applicability": app,
                       "last_scoring_run": run["run"],
                       "causal_claim_allowed": False,
                       "next_actions": ["客户分析：查看自有客户特征分布", "客户增量预测：设置预算并生成触达名单", "营销数据管理：增量导入客户"]}
        elif page == "customers":
            content = {"display_class": cls, "feature_overview": feature,
                       "applicability": app, "by_segment": None}
        elif page == "experiments":
            content = {"display_class": cls, "available": False,
                       "reason": "当前为自有客户名单数据集，缺少实验分组、观察窗口与随机分配证据；无法展示营销实验效果。请导入自有营销实验数据后再评估。",
                       "causal_claim_allowed": False}
        elif page == "uplift":
            content = {"display_class": cls, "applicability": app,
                       "feature_overview": feature, "last_scoring_run": run["run"],
                       "scoring_detail": run["detail"][:200],
                       "export_url": f"{C.API_PREFIX}/data/datasets/{dataset_id}/scoring/export.csv",
                       "causal_claim_allowed": False,
                       "metric_definition": "模型外推估计，非真实 ATE / AUUC / Qini / 实际营销收益"}
        else:  # lab
            sim = _simulate_customers(dataset_id, budget_share, gross_margin, send_cost_usd) if not cust.empty else None
            content = {"display_class": cls, "mode": "frozen_model_scenario",
                       "causal_claim_allowed": False, "simulation": sim,
                       "reason": "自有客户无真实随机实验；仅提供冻结模型情景模拟与建议名单，不给出真实因果收益"}
        return {"dataset_id": dataset_id, "dataset_version": int(d["active_version"]), "version": ctx["version"], "display_class": cls, "page": page,
                "capability": ctx["capabilities"][page],
                "data_source_label": ctx["data_source_label"], "footer_note": ctx["footer_note"],
                "data_source_policy": ctx["data_source_policy"], "content": content}

    # 自有营销实验数据集
    rec = _read(db, "experiment_records")
    sel = _selected_experiment(dataset_id, experiment_id)
    stat = sel["statistics"]
    state = stat.get("analysis_state", "not_started")
    if page == "workbench":
        content = {"display_class": cls, "n_experiments": len(sel["experiment_ids"]),
                   "selected_experiment_id": sel["meta"].get("experiment_id"),
                   "experiment_ids": sel["experiment_ids"], "analysis_state": state,
                   "analysis_state_label": ES.ANALYSIS_STATES.get(state, state),
                   "n_assigned": stat.get("n_assigned", 0), "n_mature": stat.get("n_mature", 0),
                   "n_observing": stat.get("n_observing", 0),
                   "maturity_rate": stat.get("maturity_rate"),
                   "mature_observability_rate": stat.get("mature_observability_rate"),
                   "mature_missing_rate": stat.get("mature_missing_rate"),
                   "causal_claim_allowed": stat.get("causal_claim_allowed", False),
                   "causal_note": stat.get("causal_note")}
    elif page == "customers":
        sub = rec[rec["experiment_id"] == sel["meta"].get("experiment_id")] if not rec.empty else pd.DataFrame()
        content = {"display_class": cls, "selected_experiment_id": sel["meta"].get("experiment_id"),
                   "experiment_ids": sel["experiment_ids"],
                   "by_segment": _group_feature_summary(sub),
                   "balance": stat.get("balance"), "n_assigned": stat.get("n_assigned", 0)}
    elif page == "experiments":
        content = {"display_class": cls, "available": True,
                   "selected_experiment_id": sel["meta"].get("experiment_id"),
                   "experiment_ids": sel["experiment_ids"], "statistics": stat,
                   "meta": sel["meta"], "causal_claim_allowed": stat.get("causal_claim_allowed", False)}
    elif page == "uplift":
        eid = sel["meta"].get("experiment_id")
        sim = score_experiment_features(dataset_id, eid, budget_share, gross_margin, send_cost_usd,
                                        persist=False)
        last = _latest_scoring(dataset_id, eid, int(d["active_version"]))
        content = {"display_class": cls, "selected_experiment_id": eid,
                   "experiment_ids": sel["experiment_ids"], "simulation": sim,
                   "last_scoring_run": last["run"], "scoring_detail": last["detail"][:200],
                   "export_url": sim["export_url"],
                   "causal_claim_allowed": False,
                   "metric_definition": "仅当前实验客户与实验前特征进入冻结模型评分，输出模型外推估计，非实验真实效果"}
    else:  # lab：仅统计准入通过时开放
        content = {"display_class": cls, "mode": "formal_experiment_analysis",
                   "selected_experiment_id": sel["meta"].get("experiment_id"),
                   "experiment_ids": sel["experiment_ids"],
                   "analysis_state": state, "causal_claim_allowed": True,
                   "statistics": stat,
                   "note": "满足预先定义实验设计、观察窗口成熟、结果完整与统计诊断条件，按适用范围解释正式实验效果"}
    return {"dataset_id": dataset_id, "dataset_version": int(d["active_version"]), "version": ctx["version"], "display_class": cls, "page": page,
            "capability": ctx["capabilities"][page],
            "data_source_label": ctx["data_source_label"], "footer_note": ctx["footer_note"],
            "data_source_policy": ctx["data_source_policy"], "content": content}
