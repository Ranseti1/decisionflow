"""输入校验与实验数据质量检查。"""
from __future__ import annotations

import itertools
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from . import config as C
from .features import normalize_categories


class ValidationError(ValueError):
    """输入数据不符合契约。"""

    def __init__(self, errors: list[dict[str, Any]]):
        self.errors = errors
        super().__init__(f"输入校验失败（{len(errors)} 项）: {errors[:5]}")


def _err(row: int | None, field: str, message: str) -> dict[str, Any]:
    return {"row": row, "field": field, "message": message}


def validate_customers(df: pd.DataFrame) -> pd.DataFrame:
    """校验新客户评分输入；拒绝任何处理/结果列与重复 customer_id。"""
    errors: list[dict[str, Any]] = []
    cols = list(df.columns)
    bad_cols = sorted(set(cols) & C.FORBIDDEN_SCORING_COLUMNS)
    if bad_cols:
        raise ValidationError([_err(None, c, "禁止在评分输入中包含实验处理或结果字段") for c in bad_cols])
    if "customer_id" not in cols:
        raise ValidationError([_err(None, "customer_id", "缺少外部客户唯一标识列")])
    missing = [c for c in C.SCORING_FEATURES if c not in cols]
    if missing:
        raise ValidationError([_err(None, c, "缺少必填实验前字段") for c in missing])
    if df.empty:
        raise ValidationError([_err(None, "rows", "输入为空")])
    if len(df) > 50000:
        raise ValidationError([_err(None, "rows", "单次批量评分上限 50,000 行")])
    if df["customer_id"].isna().any() or (df["customer_id"].astype(str).str.strip() == "").any():
        errors.append(_err(None, "customer_id", "customer_id 不能为空"))
    if df["customer_id"].duplicated().any():
        dups = df.loc[df["customer_id"].duplicated(), "customer_id"].head(5).tolist()
        errors.append(_err(None, "customer_id", f"customer_id 重复: {dups}"))

    for i, row in df.iterrows():
        r = int(i) + 2  # CSV 行号（含表头）
        try:
            rec = int(row["recency"])
            if not (1 <= rec <= 12):
                errors.append(_err(r, "recency", "取值须在 1–12"))
        except (TypeError, ValueError):
            errors.append(_err(r, "recency", "须为整数"))
        try:
            hist = float(row["history"])
            if not np.isfinite(hist) or hist <= 0:
                errors.append(_err(r, "history", "须为正数"))
            elif hist > 3345.93:
                errors.append(_err(r, "history", "超过历史最大值 3345.93，仅告警不硬截断"))
        except (TypeError, ValueError):
            errors.append(_err(r, "history", "须为数值"))
        for b in ("mens", "womens", "newbie"):
            try:
                if int(row[b]) not in (0, 1):
                    errors.append(_err(r, b, "须为 {0,1}"))
            except (TypeError, ValueError):
                errors.append(_err(r, b, "须为 {0,1}"))
        z = normalize_categories(pd.DataFrame([{"zip_code": row["zip_code"]}])).iloc[0]["zip_code"]
        if z not in C.ZIP_CATS:
            errors.append(_err(r, "zip_code", f"须为 {C.ZIP_CATS} 或 Surburban"))
        if row["channel"] not in C.CHANNEL_CATS:
            errors.append(_err(r, "channel", f"须为 {C.CHANNEL_CATS}"))
        if len(errors) >= 50:
            break

    if errors:
        raise ValidationError(errors)
    return df[C.SCORING_FEATURES].copy().reset_index(drop=True)


def validate_experiment(df: pd.DataFrame) -> dict[str, Any]:
    """校验待评估实验数据并返回质量诊断（不覆盖登记实验）。"""
    errors: list[dict[str, Any]] = []
    required = ["experiment_id", "customer_id"] + C.SCORING_FEATURES + ["segment", "visit", "conversion", "spend"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValidationError([_err(None, c, "缺少必填字段") for c in missing])
    if df.empty:
        raise ValidationError([_err(None, "rows", "输入为空")])
    if df["experiment_id"].nunique() != 1:
        errors.append(_err(None, "experiment_id", "单次导入只支持一个 experiment_id"))
    if df["customer_id"].isna().any() or df["customer_id"].duplicated().any():
        errors.append(_err(None, "customer_id", "customer_id 不能为空或重复"))
    for b in ("mens", "womens", "newbie", "visit", "conversion"):
        if not df[b].isin([0, 1]).all():
            errors.append(_err(None, b, "须为 {0,1}"))
    if not df["segment"].isin(C.SEGMENT_TO_T.keys()).all():
        errors.append(_err(None, "segment", "须为 No E-Mail / Mens E-Mail / Womens E-Mail"))
    if not pd.to_numeric(df["spend"], errors="coerce").ge(0).all():
        errors.append(_err(None, "spend", "消费金额不能为负"))
    if "spend" in df.columns and "conversion" in df.columns:
        if int(((df["spend"] > 0) != (df["conversion"] == 1)).sum()) > 0:
            errors.append(_err(None, "spend/conversion", "正消费与购买标记不一致"))
        if int((df["conversion"] > df["visit"]).sum()) > 0:
            errors.append(_err(None, "conversion/visit", "存在未访问却购买的记录"))
    try:
        validate_customers(df[["customer_id"] + C.SCORING_FEATURES])
    except ValidationError as e:
        errors.extend(e.errors)
    if errors:
        raise ValidationError(errors[:50])

    # SRM
    counts = df["segment"].value_counts().reindex(list(C.SEGMENT_TO_T.keys())).fillna(0)
    chi2, p_srm = stats.chisquare(counts.values, f_exp=np.full(3, len(df) / 3))
    # 协变量平衡 SMD（18 维 one-hot，与研究 Phase 1 口径一致）
    num = df[["recency", "history", "mens", "womens", "newbie"]].copy()
    cat_cols = (["history_segment"] if "history_segment" in df.columns else []) + ["zip_code", "channel"]
    dummies = pd.get_dummies(df[cat_cols], dtype=int)
    X = pd.concat([num, dummies], axis=1)
    smds = []
    for a, b in itertools.combinations(C.SEGMENT_TO_T.keys(), 2):
        xa, xb = X.loc[df["segment"] == a].to_numpy(float), X.loc[df["segment"] == b].to_numpy(float)
        if len(xa) < 2 or len(xb) < 2:
            continue
        var = (xa.var(ddof=1, axis=0) + xb.var(ddof=1, axis=0)) / 2
        diff = xa.mean(axis=0) - xb.mean(axis=0)
        val = np.where(var > 0, diff / np.sqrt(np.where(var > 0, var, 1.0)), 0.0)
        smds.extend(np.abs(val).tolist())
    return {
        "experiment_id": str(df["experiment_id"].iloc[0]),
        "n_rows": int(len(df)),
        "missing_cells": int(df.isna().sum().sum()),
        "duplicate_rows": int(df.duplicated().sum()),
        "srm": {"chi2": float(chi2), "p": float(p_srm), "counts": counts.astype(int).to_dict(),
                "pass": bool(p_srm > 0.001)},
        "balance": {"n_features_compared": len(smds),
                    "max_abs_smd": float(max(smds)) if smds else None,
                    "n_smd_gt_0_1": int(sum(v > 0.1 for v in smds)),
                    "pass": bool(smds and all(v <= 0.1 for v in smds))},
        "status": "validated_not_registered",
        "note": "仅作为待评估数据集质量检查，不覆盖已冻结的 hillstrom_email_2008 实验",
    }


def compute_registered_quality(df: pd.DataFrame) -> dict[str, Any]:
    """登记实验 H0 质量诊断（从产品 DuckDB 实时计算，对齐 Phase 1 基准）。"""
    num = df[["recency", "history", "mens", "womens", "newbie"]].copy()
    dummies = pd.get_dummies(df[["history_segment", "zip_code", "channel"]], dtype=int)
    X = pd.concat([num, dummies], axis=1)
    counts = df["segment"].value_counts().reindex(list(C.SEGMENT_TO_T.keys()))
    chi2, p_srm = stats.chisquare(counts.values, f_exp=np.full(3, len(df) / 3))
    smds = []
    for a, b in itertools.combinations(C.SEGMENT_TO_T.keys(), 2):
        xa = X.loc[df["segment"] == a].to_numpy(float)
        xb = X.loc[df["segment"] == b].to_numpy(float)
        var = (xa.var(ddof=1, axis=0) + xb.var(ddof=1, axis=0)) / 2
        diff = xa.mean(axis=0) - xb.mean(axis=0)
        smds.extend(np.abs(np.where(var > 0, diff / np.sqrt(np.where(var > 0, var, 1.0)), 0.0)).tolist())
    raw_cols = ["recency", "history_segment", "history", "mens", "womens",
                "zip_code", "newbie", "channel", "segment", "visit", "conversion", "spend"]
    raw_df = df[raw_cols]
    return {
        "n_rows": int(len(df)),
        "n_cols": 12,
        "missing_cells": int(raw_df.isna().sum().sum()),
        "duplicate_full_rows": int(raw_df.duplicated().sum()),
        "srm": {"chi2": float(chi2), "p": float(p_srm), "counts": counts.astype(int).to_dict(),
                "pass": bool(p_srm > 0.001)},
        "balance": {"n_features_compared": len(smds) // 3,
                    "n_smd_comparisons": len(smds),
                    "pairs": 3,
                    "max_abs_smd": float(max(smds)),
                    "n_smd_gt_0_1": int(sum(v > 0.1 for v in smds)),
                    "n_smd_gt_0_05": int(sum(v > 0.05 for v in smds)),
                    "pass": bool(all(v <= 0.1 for v in smds))},
        "consistency": {
            "spend_positive_equals_conversion": bool(((df["spend"] > 0) == (df["conversion"] == 1)).all()),
            "conversion_le_visit": bool((df["conversion"] <= df["visit"]).all()),
        },
        "history_range_usd": [float(df["history"].min()), float(df["history"].max())],
        "spend_range_usd": [float(df["spend"].min()), float(df["spend"].max())],
    }
