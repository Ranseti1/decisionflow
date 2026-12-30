"""Hillstrom 自有客户增量评分、适用性检查与预算触达名单（P3.8B.2）。"""
from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import duckdb
import numpy as np
import pandas as pd

from . import config as C
from . import datasets as DS
from .marketing_import import HISTORY_MAX, HISTORY_MIN, check_customer_data
from .models import get_model_service
from .validation import ValidationError

BUDGET_SHARES = (0.10, 0.20, 0.30, 0.50, 1.00)


def save_scoring_run(dataset_id: str, version: int, experiment_id: Optional[str],
                     run: Dict[str, Any], detail: pd.DataFrame) -> None:
    """P4.0：按 (dataset_id, version, experiment_id) 原子替换评分批次与明细。

    切换实验或重新评分时清除同一实验范围的旧评分与旧导出记录，禁止跨实验残留。
    """
    eid = "" if experiment_id is None else str(experiment_id)
    db = DS.resolve_db_path(dataset_id)
    DS.ensure_scoring_experiment_columns(db)
    with DS.connect_db(db, read_only=False) as con:
        DS._create_table(con, "scoring_runs", DS.SCORING_RUN_SCHEMA)
        DS._create_table(con, "customer_scores", DS.SCORE_DETAIL_SCHEMA)
        con.execute(
            'DELETE FROM customer_scores WHERE run_id IN (SELECT run_id FROM scoring_runs '
            'WHERE dataset_id=? AND version=? AND experiment_id=?)',
            [dataset_id, int(version), eid])
        con.execute('DELETE FROM scoring_runs WHERE dataset_id=? AND version=? AND experiment_id=?',
                    [dataset_id, int(version), eid])
        run_df = pd.DataFrame([{**run, "experiment_id": eid}])
        con.register("_run", run_df)
        con.execute("INSERT INTO scoring_runs SELECT * FROM _run")
        con.unregister("_run")
        detail_df = detail.copy()
        if "experiment_id" not in detail_df.columns:
            detail_df["experiment_id"] = eid
        con.register("_detail", detail_df)
        con.execute("INSERT INTO customer_scores SELECT * FROM _detail")
        con.unregister("_detail")


def latest_scoring_run(dataset_id: str, experiment_id: Optional[str] = None,
                       version: Optional[int] = None) -> Dict[str, Any]:
    """读取与 (dataset_id, version, experiment_id) 绑定的最近评分批次及其明细。"""
    db = DS.resolve_db_path(dataset_id)
    DS.ensure_scoring_experiment_columns(db)
    with DS.connect_db(db, read_only=True) as con:
        tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        if "scoring_runs" not in tables:
            return {"run": None, "detail": []}
        runs = con.execute("SELECT * FROM scoring_runs").df()
        ver = int(version) if version is not None else int(DS.get_dataset(dataset_id)["active_version"])
        runs = runs[runs["dataset_id"] == dataset_id]
        runs = runs[runs["version"] == ver]
        if experiment_id is not None:
            runs = runs[runs["experiment_id"] == str(experiment_id)]
        if runs.empty:
            return {"run": None, "detail": []}
        runs = runs.sort_values("created_at")
        last = runs.iloc[-1].to_dict()
        detail = con.execute("SELECT * FROM customer_scores").df()
        detail = detail[detail["run_id"] == last["run_id"]]
    return {"run": last, "detail": detail.to_dict("records")}


def applicability_check(df: pd.DataFrame, reference: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
    """模型适用性检查：训练范围、分布差异与禁止因果外推提示。"""
    if df.empty:
        return {"status": "no_data", "applicable": False, "reason": "当前数据集没有客户记录"}
    n = len(df)
    hist = pd.to_numeric(df["history"], errors="coerce")
    rec = pd.to_numeric(df["recency"], errors="coerce")
    out_range = int(((hist < HISTORY_MIN) | (hist > HISTORY_MAX)).sum())
    flags: List[str] = []
    if out_range:
        flags.append(f"out_of_training_history:{out_range}")
    if n < 30:
        flags.append("small_sample")
    smd_max = None
    if reference is not None and not reference.empty:
        ref_hist = pd.to_numeric(reference["history"], errors="coerce")
        ref_rec = pd.to_numeric(reference["recency"], errors="coerce")
        a, b = hist.to_numpy(float), ref_hist.to_numpy(float)
        var = (a.var(ddof=1) + b.var(ddof=1)) / 2 if len(a) > 1 and len(b) > 1 else 0
        smd_hist = abs(a.mean() - b.mean()) / np.sqrt(var) if var > 0 else 0.0
        a2, b2 = rec.to_numpy(float), ref_rec.to_numpy(float)
        var2 = (a2.var(ddof=1) + b2.var(ddof=1)) / 2 if len(a2) > 1 and len(b2) > 1 else 0
        smd_rec = abs(a2.mean() - b2.mean()) / np.sqrt(var2) if var2 > 0 else 0.0
        smd_max = round(float(max(smd_hist, smd_rec)), 4)
        if smd_max > 0.25:
            flags.append("distribution_shift")
    applicable = not any(f.startswith("out_of_training") or f == "distribution_shift" for f in flags)
    return {
        "status": "applicable_with_caveats" if flags else "applicable",
        "applicable": applicable,
        "flags": flags,
        "n_rows": n,
        "history_range_usd": [round(float(hist.min()), 2), round(float(hist.max()), 2)],
        "training_history_range_usd": [HISTORY_MIN, HISTORY_MAX],
        "n_outside_training_history": out_range,
        "max_smd_vs_training": smd_max,
        "model_version": C.MODEL_VERSION,
        "model_sha256": get_model_service().sha256,
        "causal_claim_allowed": False,
        "note": ("模型仅用于辅助筛选与外推估计；自有客户无真实实验分组与结果，"
                 "不得展示或解释为真实 ATE、AUUC、Qini 或真实营销收益。"),
        "limitations": C.RISK_NOTES,
    }


def load_customers(dataset_id: str) -> pd.DataFrame:
    db = DS.resolve_db_path(dataset_id)
    with DS.connect_db(db, read_only=True) as con:
        try:
            return con.execute("SELECT * FROM customers").df()
        except Exception:
            return pd.DataFrame()


def score_dataset(dataset_id: str, budget_share: float = 0.20,
                  budget_max_contacts: Optional[int] = None,
                  gross_margin: float = C.DEFAULT_GROSS_MARGIN,
                  send_cost_usd: float = C.DEFAULT_SEND_COST_USD,
                  sort_by: str = "rank_score",
                  experiment_id: Optional[str] = None) -> Dict[str, Any]:
    """冻结模型批量评分 + 预算触达建议；结果写入当前数据集版本数据库。"""
    d = DS.get_dataset(dataset_id)
    if d["dataset_type"] != "customers":
        raise ValidationError([{"row": None, "field": "dataset_id", "message": "仅客户评分数据集支持批量增量评分"}])
    if budget_max_contacts is None:
        if budget_share not in BUDGET_SHARES:
            raise ValidationError([{"row": None, "field": "budget_share",
                                    "message": f"预算比例须为 {BUDGET_SHARES} 之一"}])
    else:
        if int(budget_max_contacts) < 1:
            raise ValidationError([{"row": None, "field": "budget_max_contacts", "message": "触达人数须 ≥ 1"}])
        budget_share = round(int(budget_max_contacts) / max(len(load_customers(dataset_id)), 1), 4)
    if sort_by not in ("rank_score", "history"):
        raise ValidationError([{"row": None, "field": "sort_by", "message": "仅支持 rank_score 或 history"}])

    customers = load_customers(dataset_id)
    clean, issues, overview = check_customer_data(customers)
    if clean.empty:
        raise ValidationError([{"row": None, "field": "customers", "message": "当前数据集尚无有效客户名单"}])
    if any(i["level"] == "error" for i in issues):
        raise ValidationError([{"row": i.get("row_no"), "field": i.get("rule"), "message": i["detail"]}
                               for i in issues if i["level"] == "error"])
    with DS.connect_db(C.DUCKDB_PATH, read_only=True) as con:
        ref = con.execute("SELECT recency, history FROM dim_customers WHERE split='dev'").df()
    applicability = applicability_check(clean, ref)

    svc = get_model_service()
    preds = svc.predict_three_arms(clean)
    rows = []
    for i, cid in enumerate(clean["customer_id"].tolist()):
        best = int(np.argmax([preds["m4p_mu0"][i], preds["m4p_mu1"][i], preds["m4p_mu2"][i]]))
        rows.append({
            "customer_id": str(cid), "rank_no": 0,
            "recency": float(clean["recency"].iloc[i]), "history": float(clean["history"].iloc[i]),
            "mens": float(clean["mens"].iloc[i]), "womens": float(clean["womens"].iloc[i]),
            "zip_code": str(clean["zip_code"].iloc[i]), "newbie": float(clean["newbie"].iloc[i]),
            "channel": str(clean["channel"].iloc[i]),
            "conv_p0": float(preds["conv_p0"][i]), "conv_p1": float(preds["conv_p1"][i]),
            "conv_p2": float(preds["conv_p2"][i]),
            "expected_revenue_none_usd": float(preds["m4p_mu0"][i]),
            "expected_revenue_mens_usd": float(preds["m4p_mu1"][i]),
            "expected_revenue_womens_usd": float(preds["m4p_mu2"][i]),
            "tau_mens_usd": float(preds["m4p_tau_mens"][i]),
            "tau_womens_usd": float(preds["m4p_tau_womens"][i]),
            "rank_score": float(preds["m4p_tau_mens"][i]),
            "model_estimated_preferred_arm": best,
            "applicability_flag": "out_of_training_range" if (
                not (HISTORY_MIN <= float(clean["history"].iloc[i]) <= HISTORY_MAX)) else "in_range",
        })
    ranked = sorted(rows, key=lambda r: (-r[sort_by], r["customer_id"]))
    cap = int(budget_max_contacts) if budget_max_contacts is not None else int(round(len(ranked) * budget_share))
    cap = max(1, min(cap, len(ranked)))
    for idx, r in enumerate(ranked, start=1):
        r["rank_no"] = idx
        r["selected"] = int(idx <= cap)
        arm = {0: "No E-Mail", 1: "Mens E-Mail", 2: "Womens E-Mail"}[r["model_estimated_preferred_arm"]]
        r["recommended_arm"] = arm if r["selected"] else "暂不触达"
    rec_counts = {k: sum(1 for r in ranked if r["selected"] and r["recommended_arm"] == k)
                  for k in ("Mens E-Mail", "Womens E-Mail", "No E-Mail")}
    n_not_contact = sum(1 for r in ranked if not r["selected"])
    est_inc = sum(
        max(0.0, r["tau_mens_usd"] if r["recommended_arm"] == "Mens E-Mail" else
            (r["tau_womens_usd"] if r["recommended_arm"] == "Womens E-Mail" else 0.0))
        for r in ranked if r["selected"])
    est_cost = cap * send_cost_usd
    est_net = gross_margin * est_inc - est_cost

    run_id = "hs_score_" + uuid.uuid4().hex[:10]
    run = {
        "run_id": run_id, "created_at": datetime.now().isoformat(timespec="seconds"),
        "dataset_id": dataset_id, "version": d["active_version"],
        "experiment_id": "" if experiment_id is None else str(experiment_id),
        "n_rows": len(ranked),
        "budget_share": round(budget_share, 4), "budget_max_contacts": cap,
        "n_selected": cap, "gross_margin": gross_margin, "send_cost_usd": send_cost_usd,
        "estimated_gross_incremental_usd": round(est_inc, 4),
        "estimated_cost_usd": round(est_cost, 4),
        "estimated_net_benefit_usd": round(est_net, 4),
        "model_version": C.MODEL_VERSION, "model_sha256": svc.sha256,
        "causal_claim_allowed": "false",
    }
    detail = pd.DataFrame([{
        "run_id": run_id, "experiment_id": run["experiment_id"],
        "customer_id": r["customer_id"], "rank_no": r["rank_no"],
        "recency": r["recency"], "history": r["history"], "mens": r["mens"],
        "womens": r["womens"], "zip_code": r["zip_code"], "newbie": r["newbie"],
        "channel": r["channel"], "conv_p0": r["conv_p0"], "conv_p1": r["conv_p1"],
        "conv_p2": r["conv_p2"], "expected_revenue_mens_usd": r["expected_revenue_mens_usd"],
        "expected_revenue_womens_usd": r["expected_revenue_womens_usd"],
        "expected_revenue_none_usd": r["expected_revenue_none_usd"],
        "tau_mens_usd": r["tau_mens_usd"], "tau_womens_usd": r["tau_womens_usd"],
        "rank_score": r["rank_score"], "recommended_arm": r["recommended_arm"],
        "selected": r["selected"], "applicability_flag": r["applicability_flag"],
    } for r in ranked])
    save_scoring_run(dataset_id, int(d["active_version"]), experiment_id, run, detail)
    return {
        "scenario": "new_customer_scoring", "run_id": run_id, "run": run,
        "version": {"dataset_id": dataset_id, "version": d["active_version"],
                    "model_version": C.MODEL_VERSION, "model_sha256": svc.sha256,
                    "currency": "USD"},
        "summary": {
            "n_customers": len(ranked), "budget_max_contacts": cap,
            "budget_share": round(budget_share, 4),
            "recommended_mens_email": rec_counts["Mens E-Mail"],
            "recommended_womens_email": rec_counts["Womens E-Mail"],
            "recommended_no_contact": n_not_contact,
            "model_estimated_incremental_revenue_usd": round(est_inc, 4),
            "assumed_send_cost_usd": round(est_cost, 4),
            "model_estimated_net_benefit_usd": round(est_net, 4),
            "causal_claim_allowed": False,
            "metric_definition": "以上收益为冻结模型外推估计，非真实 ATE / AUUC / Qini / 实际营销收益",
        },
        "feature_overview": overview, "applicability": applicability,
        "assumptions": {"gross_margin": gross_margin, "send_cost_usd": send_cost_usd,
                        "label": C.ASSUMPTION_LABEL, "currency": "USD"},
        "customers": ranked[:200],
        "export_url": f"{C.API_PREFIX}/data/datasets/{dataset_id}/scoring/export.csv?run_id={run_id}",
        "limitations": C.RISK_NOTES,
    }


def export_scoring_csv(dataset_id: str, run_id: Optional[str] = None,
                       experiment_id: Optional[str] = None,
                       version: Optional[int] = None) -> bytes:
    """按 (dataset_id, version, experiment_id) 导出名单；多实验未指定实验时明确拒绝。"""
    db = DS.resolve_db_path(dataset_id)
    DS.ensure_scoring_experiment_columns(db)
    d = DS.get_dataset(dataset_id)
    ver = int(version) if version is not None else int(d["active_version"])
    if experiment_id is None and d["display_class"] == "experiment" and not run_id:
        with DS.connect_db(db, read_only=True) as con:
            eids = (con.execute("SELECT DISTINCT experiment_id FROM experiment_records "
                                "WHERE experiment_id IS NOT NULL AND experiment_id <> ''").df()
                    ["experiment_id"].tolist() if "experiment_records" in {
                        r[0] for r in con.execute("SHOW TABLES").fetchall()} else [])
        if len(eids) > 1:
            raise ValidationError([{"row": None, "field": "experiment_id",
                                    "message": "当前数据集包含多个实验，导出名单前必须明确选择实验 ID"}])
    with DS.connect_db(db, read_only=True) as con:
        if run_id:
            df = con.execute("SELECT * FROM customer_scores WHERE run_id=? ORDER BY rank_no", [run_id]).df()
        else:
            runs = con.execute("SELECT * FROM scoring_runs").df()
            runs = runs[(runs["dataset_id"] == dataset_id) & (runs["version"] == ver)]
            if experiment_id is not None:
                runs = runs[runs["experiment_id"] == str(experiment_id)]
            if runs.empty:
                df = pd.DataFrame()
            else:
                last_run = runs.sort_values("created_at").iloc[-1]["run_id"]
                df = con.execute("SELECT * FROM customer_scores WHERE run_id=? ORDER BY rank_no",
                                 [last_run]).df()
    return df.to_csv(index=False, encoding="utf-8-sig").encode("utf-8")
