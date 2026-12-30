"""业务门面：组合分析、评分、策略与元信息，供 FastAPI 路由调用。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import analytics as A
from . import config as C
from . import strategy as S
from .duckdb_store import get_meta, query_df, register_scoring_run
from .integrity import verify_research_sources
from .models import get_model_service
from .validation import ValidationError, compute_registered_quality, validate_customers, validate_experiment


def _version_block() -> dict[str, Any]:
    return {
        "workspace": "hillstrom",
        "release_version": "1.0.0-rc.1",
        "experiment_id": C.EXPERIMENT_ID,
        "data_version": {"raw_csv_md5": get_meta()["raw_csv_md5"],
                         "archive_md5": get_meta()["archive_md5"],
                         "n_rows": C.N_RAW_ROWS, "dev_n": C.N_DEV, "test_n": C.N_TEST},
        "model_version": C.MODEL_VERSION,
        "model_sha256": get_model_service().sha256,
        "api_prefix": C.API_PREFIX,
        "frontend_route_prefix": "/hillstrom/",
        "currency": "USD",
        "non_olist_isolation": "与 Olist 工作空间数据、模型与特征完全独立，禁止虚构客户关联",
    }


def platform_health() -> dict[str, Any]:
    return {
        "status": "ok",
        "module": "DecisionFlow · Hillstrom 营销增长与增量决策工作空间",
        "stage": "H2",
        "version": _version_block(),
    }


def models_metadata() -> dict[str, Any]:
    return {"version": _version_block(), "model": get_model_service().describe()}


def data_templates() -> dict[str, Any]:
    return {
        "version": _version_block(),
        "templates": {
            "customers": {
                "path": "templates/hillstrom_customers_template.csv",
                "columns": ["customer_id"] + C.SCORING_FEATURES,
                "forbidden_columns": sorted(C.FORBIDDEN_SCORING_COLUMNS),
                "scenario": "new_customer_scoring",
            },
            "experiment": {
                "path": "templates/hillstrom_experiment_template.csv",
                "columns": ["experiment_id", "customer_id"] + C.SCORING_FEATURES
                + ["segment", "visit", "conversion", "spend"],
                "scenario": "historical_experiment_candidate",
                "note": "仅做质量检查与登记，不覆盖冻结实验",
            },
        },
        "download_url": {
            "customers": f"{C.API_PREFIX}/data/templates/customers",
            "experiment": f"{C.API_PREFIX}/data/templates/experiment",
        },
    }


def validate_data(rows: list[dict[str, Any]], dataset_type: str) -> dict[str, Any]:
    df = pd.DataFrame(rows)
    if dataset_type == "customers":
        clean = validate_customers(df)
        return {
            "valid": True,
            "dataset_type": "customers",
            "scenario": "new_customer_scoring",
            "n_rows": len(clean),
            "columns": list(clean.columns),
            "note": "校验通过；评分结果仅为模型估计分数与排序，不继承历史实验因果收益。",
        }
    if dataset_type == "experiment":
        return {"valid": True, "dataset_type": "experiment", "quality": validate_experiment(df)}
    raise ValidationError([{"row": None, "field": "dataset_type",
                            "message": "须为 customers 或 experiment"}])


def predict_single(payload: dict[str, Any]) -> dict[str, Any]:
    clean = validate_customers(pd.DataFrame([payload]))
    svc = get_model_service()
    row = svc.score_customers(clean, [str(payload["customer_id"])])[0]
    return {
        "scenario": "new_customer_scoring",
        "version": _version_block(),
        "customer": row,
        "model_estimated_action_note": "推荐仅用于辅助筛选；个体增量排序缺乏可靠正向证据，历史保留样本尚未显示模型优于传统历史消费排序。",
        "causal_claim_allowed": False,
        "applicable_assumptions": None,
        "limitations": C.RISK_NOTES,
    }


def predict_batch(rows: list[dict[str, Any]], sort_by: str = "rank_score") -> dict[str, Any]:
    if sort_by not in ("rank_score", "history_spend_usd"):
        raise ValueError("sort_by 仅支持 rank_score 或 history_spend_usd")
    df = pd.DataFrame(rows)
    clean = validate_customers(df)
    ids = df["customer_id"].astype(str).tolist()
    svc = get_model_service()
    scored = svc.score_customers(clean, ids)
    # 确定性排序：分数降序，同分按 customer_id 升序
    scored.sort(key=lambda r: (-r[sort_by], r["customer_id"]))
    run_id = register_scoring_run(len(scored), "new_customer_scoring")
    return {
        "scenario": "new_customer_scoring",
        "run_id": run_id,
        "version": _version_block(),
        "n_rows": len(scored),
        "sort_by": sort_by,
        "customers": scored,
        "model_estimated_action_note": "推荐仅用于辅助筛选；个体增量排序缺乏可靠正向证据，历史保留样本尚未显示模型优于传统历史消费排序。",
        "causal_claim_allowed": False,
        "applicable_assumptions": None,
        "limitations": C.RISK_NOTES,
    }


def uplift_validation() -> dict[str, Any]:
    """模型一致性校验：从独立模型目录重算保留样本三臂预测，与研究冻结预测逐列比对。"""
    svc = get_model_service()
    dim = query_df(
        "SELECT row_id, recency, history, mens, womens, zip_code, newbie, channel "
        "FROM dim_customers WHERE split = 'test' ORDER BY row_id"
    )
    frozen = query_df("SELECT * FROM fact_predictions ORDER BY row_id")
    assert (dim["row_id"].to_numpy() == frozen["row_id"].to_numpy()).all()
    preds = svc.predict_three_arms(dim.drop(columns=["row_id"]))
    diffs = {k: float(np.max(np.abs(np.asarray(v, float) - frozen[k].to_numpy(float))))
             for k, v in preds.items()}
    max_diff = max(diffs.values())
    return {
        "scenario": "historical_experiment_replay",
        "version": _version_block(),
        "n_test": C.N_TEST,
        "compared_columns": len(diffs),
        "max_abs_diff": max_diff,
        "per_column_max_abs_diff": diffs,
        "consistent": bool(max_diff < 1e-9),
        "checks": {
            "raw_csv_md5": get_meta()["raw_csv_md5"] == C.RAW_CSV_MD5,
            "archive_md5": get_meta()["archive_md5"] == C.ARCHIVE_MD5,
            "model_sha256": svc.sha256 == C.FROZEN_MODEL_SHA256,
            "row_order_and_split_alignment": True,
        },
        "regression_baseline_20pct_dr_usd": S.holdout_strategy_baselines(),
        "limitations": C.RISK_NOTES,
    }


def experiment_quality() -> dict[str, Any]:
    return {"version": _version_block(), "quality": compute_registered_quality(A.load_frame())}


def experiment_balance() -> dict[str, Any]:
    df = A.load_frame()
    rows = A.balance_table(df)
    return {
        "version": _version_block(),
        "n_features_compared": len(rows) // 3,
        "pairs": 3,
        "max_abs_smd": max(r["abs_smd"] for r in rows),
        "n_smd_gt_0_1": sum(r["abs_smd"] > 0.1 for r in rows),
        "pass": all(r["abs_smd"] <= 0.1 for r in rows),
        "balance": rows,
        "note": "连续变量与分类变量 one-hot 后两两比较；阈值 0.1（严格口径 0.05）。",
    }


def experiment_effects() -> dict[str, Any]:
    return {
        "version": _version_block(),
        "scope": "full_64000",
        "method": "比例指标 Wald Z、收入指标 Welch t，9 项比较 Holm 校正",
        "effects": A.experiment_effects(A.load_frame()),
        "group_metrics": A.group_metrics(A.load_frame()),
        "limitations": C.RISK_NOTES,
    }


def experiment_heterogeneity() -> dict[str, Any]:
    return {
        "version": _version_block(),
        "scope": "dev_51200_preference_matching",
        "preference_matching": A.preference_matching(A.load_frame()),
        "note": "偏好匹配交互效应使用 DEV 集、仅男士/女士邮件两臂；访问端差异 +5.93pp，收入端证据不足。",
        "limitations": C.RISK_NOTES,
    }


def integrity_report() -> dict[str, Any]:
    return {"version": _version_block(), "research_sources": verify_research_sources()}
