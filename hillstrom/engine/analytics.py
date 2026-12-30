"""客户画像、实验效果与异质性分析（全部由独立 DuckDB 真实数据计算）。"""
from __future__ import annotations

import itertools
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from . import config as C
from .duckdb_store import get_meta, query_df
from .models import get_model_service
from .validation import compute_registered_quality

GROUPS = list(C.SEGMENT_TO_T.keys())


def load_frame(split: str | None = None) -> pd.DataFrame:
    sql = """
        SELECT d.row_id, d.split, d.recency, d.history, d.history_segment,
               d.mens, d.womens, d.zip_code, d.newbie, d.channel,
               e.segment, e.t, e.visit, e.conversion, e.spend
        FROM dim_customers d JOIN fact_experiment e USING(row_id)
    """
    df = query_df(sql)
    if split and split != "full":
        df = df[df["split"] == split].copy()
    return df


def _holm(p: np.ndarray) -> np.ndarray:
    p = np.asarray(p, dtype=float)
    order = np.argsort(p)
    out = np.empty_like(p)
    running = 0.0
    for rank, idx in enumerate(order):
        running = max(running, min(1.0, p[idx] * (len(p) - rank)))
        out[idx] = running
    return out


def group_metrics(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    out = {}
    for seg in GROUPS:
        g = df[df["segment"] == seg]
        empty = len(g) == 0
        out[seg] = {
            "n": int(len(g)),
            "visits": int(g["visit"].sum()),
            "conversions": int(g["conversion"].sum()),
            "total_spend_usd": round(float(g["spend"].sum()), 2),
            "visit_rate": None if empty else float(g["visit"].mean()),
            "conversion_rate": None if empty else float(g["conversion"].mean()),
            "rpu_usd": None if empty else float(g["spend"].mean()),
            "spend_std": None if empty or len(g) < 2 else float(g["spend"].std(ddof=1)),
        }
    return out


def experiment_effects(df: pd.DataFrame) -> list[dict[str, Any]]:
    """复现 Phase 3 ATE 口径：比例 Wald Z + 收入 Welch t + 9 项 Holm 校正。"""
    gm = group_metrics(df)
    rows = []
    for treat, ctrl in [("Mens E-Mail", "No E-Mail"),
                        ("Womens E-Mail", "No E-Mail"),
                        ("Mens E-Mail", "Womens E-Mail")]:
        a, b = df[df["segment"] == treat], df[df["segment"] == ctrl]
        for col, metric, unit in [("visit", "访问率", "pp"),
                                  ("conversion", "购买转化率", "pp"),
                                  ("spend", "人均收入 RPU", "USD")]:
            xa, xb = a[col].to_numpy(float), b[col].to_numpy(float)
            ate = float(xa.mean() - xb.mean())
            se = float(np.sqrt(xa.var(ddof=1) / len(xa) + xb.var(ddof=1) / len(xb)))
            if col in ("visit", "conversion"):
                z = ate / se
                p = float(2 * stats.norm.sf(abs(z)))
                ci_low, ci_high = _newcombe_diff_ci(
                    int(xa.sum()), len(xa), int(xb.sum()), len(xb))
            else:
                dfree = (xa.var(ddof=1) / len(xa) + xb.var(ddof=1) / len(xb)) ** 2 / (
                    (xa.var(ddof=1) / len(xa)) ** 2 / (len(xa) - 1)
                    + (xb.var(ddof=1) / len(xb)) ** 2 / (len(xb) - 1)
                )
                t = ate / se
                p = float(2 * stats.t.sf(abs(t), dfree))
                tcrit = float(stats.t.ppf(0.975, dfree))
                ci_low, ci_high = ate - tcrit * se, ate + tcrit * se
            rows.append({
                "comparison": f"{treat} vs {ctrl}",
                "treatment": treat,
                "control": ctrl,
                "metric": metric,
                "field": col,
                "unit": unit,
                "mean_treat": float(xa.mean()),
                "mean_control": float(xb.mean()),
                "ate": ate,
                "ate_display": ate * 100 if unit == "pp" else ate,
                "relative_lift": ate / xb.mean() if xb.mean() else None,
                "se": se,
                "ci_low": ci_low,
                "ci_high": ci_high,
                "p_raw": p,
                "test": ("two-proportion Wald Z + Newcombe CI" if col in ("visit", "conversion")
                         else "Welch t"),
            })
    ph = _holm([r["p_raw"] for r in rows])
    for r, p_adj in zip(rows, ph):
        r["p_holm"] = float(p_adj)
        r["significant_holm"] = bool(p_adj < 0.05)
    return rows


def balance_table(df: pd.DataFrame) -> list[dict[str, Any]]:
    num = df[["recency", "history", "mens", "womens", "newbie"]].copy()
    dummies = pd.get_dummies(df[["history_segment", "zip_code", "channel"]], dtype=int)
    X = pd.concat([num, dummies], axis=1)
    rows = []
    for a, b in itertools.combinations(GROUPS, 2):
        xa, xb = X.loc[df["segment"] == a].to_numpy(float), X.loc[df["segment"] == b].to_numpy(float)
        var = (xa.var(ddof=1, axis=0) + xb.var(ddof=1, axis=0)) / 2
        diff = xa.mean(axis=0) - xb.mean(axis=0)
        smd = np.where(var > 0, diff / np.sqrt(np.where(var > 0, var, 1.0)), 0.0)
        for j, col in enumerate(X.columns):
            rows.append({"comparison": f"{a} vs {b}", "feature": col,
                         "mean_treat": float(xa[:, j].mean()), "mean_control": float(xb[:, j].mean()),
                         "smd": float(smd[j]), "abs_smd": float(abs(smd[j]))})
    return rows


def _wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return float(center - half), float(center + half)


def _newcombe_diff_ci(k1: int, n1: int, k0: int, n0: int,
                      z: float = 1.959963984540054) -> tuple[float, float]:
    """Newcombe hybrid Wilson score interval for p1 − p0（与 Phase 3 研究口径一致）。"""
    p1, p0 = k1 / n1, k0 / n0
    l1, u1 = _wilson_ci(k1, n1, z)
    l0, u0 = _wilson_ci(k0, n0, z)
    lower = (p1 - p0) - np.sqrt((p1 - l1) ** 2 + (u0 - p0) ** 2)
    upper = (p1 - p0) + np.sqrt((u1 - p1) ** 2 + (p0 - l0) ** 2)
    return float(lower), float(upper)


def _hc3_ols(y: np.ndarray, X: np.ndarray, contrast: np.ndarray) -> tuple[float, float, float, float, float]:
    xtx_inv = np.linalg.inv(X.T @ X)
    b = xtx_inv @ X.T @ y
    e = y - X @ b
    h = np.einsum("ij,jk,ik->i", X, xtx_inv, X)
    V = xtx_inv @ (X.T @ ((e / (1 - h))[:, None] ** 2 * X)) @ xtx_inv
    est = float(contrast @ b)
    se = float(np.sqrt(contrast @ V @ contrast))
    z95 = 1.959963984540054  # 与 statsmodels HC3 t_test 的默认 95% 临界值一致
    p = float(2 * stats.norm.sf(abs(est / se)))
    return est, se, est - z95 * se, est + z95 * se, p


def preference_matching(df: pd.DataFrame) -> list[dict[str, Any]]:
    """复现 Phase 4 偏好匹配交互效应（DEV 集、Mens/Womens 两臂、LPM/OLS + HC3）。"""
    sub = df[(df["split"] == "dev")
             & df["segment"].isin(["Mens E-Mail", "Womens E-Mail"])
             & ((df["mens"] + df["womens"]) == 1)].copy()
    i_m = (sub["segment"] == "Mens E-Mail").astype(float).to_numpy()
    i_w = (sub["womens"] == 1).astype(float).to_numpy()
    X = np.column_stack([np.ones(len(sub)), i_m, i_w, i_m * i_w])
    contrasts = {
        "D_M (Mens Only: Mens-Womens)": np.array([0.0, 1.0, 0.0, 0.0]),
        "D_W (Womens Only: Mens-Womens)": np.array([0.0, 1.0, 0.0, 1.0]),
        "DID (D_M - D_W)": np.array([0.0, 0.0, 0.0, -1.0]),
    }
    rows = []
    for col, label, unit in [("visit", "Visit", "pp"), ("conversion", "Conversion", "pp"),
                             ("spend", "RPU", "USD")]:
        y = sub[col].to_numpy(float)
        for qname, c in contrasts.items():
            est, se, lo, hi, p = _hc3_ols(y, X, c)
            rows.append({
                "metric": label, "unit": unit, "quantity": qname,
                "estimate": est, "se": se, "ci_low": lo, "ci_high": hi, "p_raw": p,
                "n_mens_only": int((sub["womens"] == 0).sum()),
                "n_womens_only": int((sub["womens"] == 1).sum()),
                "model": "OLS + HC3" if col == "spend" else "LPM + HC3",
                "note": "随机实验交互效应线性对比，不涉及时间维度；非双重差分政策评估",
            })
    did_p = _holm([r["p_raw"] for r in rows if r["quantity"] == "DID (D_M - D_W)"])
    k = 0
    for r in rows:
        if r["quantity"] == "DID (D_M - D_W)":
            r["p_adj_holm"] = float(did_p[k])
            r["significant_holm"] = bool(did_p[k] < 0.05)
            k += 1
        else:
            r["p_adj_holm"] = None
            r["significant_holm"] = None
    return rows


def customer_profile(df: pd.DataFrame) -> dict[str, Any]:
    def dist(col: str) -> list[dict[str, Any]]:
        vc = df[col].value_counts().sort_index()
        return [{"value": str(k), "n": int(v), "share": float(v / len(df))} for k, v in vc.items()]

    pref = np.where(df["mens"] == 1,
                    np.where(df["womens"] == 1, "Both", "Mens Only"),
                    np.where(df["womens"] == 1, "Womens Only", "Neither"))
    return {
        "n": int(len(df)),
        "history_usd": {
            "mean": float(df["history"].mean()), "median": float(df["history"].median()),
            "p95": float(df["history"].quantile(0.95)), "min": float(df["history"].min()),
            "max": float(df["history"].max()),
        },
        "recency_months": {
            "mean": float(df["recency"].mean()), "median": float(df["recency"].median()),
        },
        "distributions": {
            "history_segment": dist("history_segment"),
            "zip_code": dist("zip_code"),
            "channel": dist("channel"),
            "product_preference": [
                {"value": str(k), "n": int(v), "share": float(v / len(df))}
                for k, v in pd.Series(pref).value_counts().sort_index().items()
            ],
        },
        "behavior_funnel": {
            "visit_rate": float(df["visit"].mean()),
            "conversion_rate": float(df["conversion"].mean()),
            "visit_to_purchase_rate": float(df.loc[df["visit"] == 1, "conversion"].mean()),
        },
        "by_segment": group_metrics(df),
        "note": "mens/womens 表示历史商品购买偏好，不代表客户性别；history_segment 仅用于描述与审计。",
    }


def apply_segment_filters(df: pd.DataFrame, filters: dict[str, Any]) -> pd.DataFrame:
    out = df
    if filters.get("split") and filters["split"] != "full":
        out = out[out["split"] == filters["split"]]
    if filters.get("history_min") is not None:
        out = out[out["history"] >= filters["history_min"]]
    if filters.get("history_max") is not None:
        out = out[out["history"] <= filters["history_max"]]
    if filters.get("recency_min") is not None:
        out = out[out["recency"] >= filters["recency_min"]]
    if filters.get("recency_max") is not None:
        out = out[out["recency"] <= filters["recency_max"]]
    for col in ("mens", "womens", "newbie"):
        if filters.get(col) is not None:
            out = out[out[col] == filters[col]]
    if filters.get("channel"):
        out = out[out["channel"] == filters["channel"]]
    if filters.get("zip_code"):
        z = C.ZIP_ALIASES.get(filters["zip_code"], filters["zip_code"])
        out = out[out["zip_code"] == z]
    return out


def segment_summary(df: pd.DataFrame, label: str) -> dict[str, Any]:
    n = len(df)
    sparse = n < 500 or int(df["conversion"].sum()) < 10
    return {
        "label": label,
        "n": n,
        "share_of_full": n / C.N_RAW_ROWS,
        "mean_history_usd": float(df["history"].mean()) if n else None,
        "mean_recency_months": float(df["recency"].mean()) if n else None,
        "visit_rate": float(df["visit"].mean()) if n else None,
        "conversion_rate": float(df["conversion"].mean()) if n else None,
        "conversions": int(df["conversion"].sum()),
        "sparse_event_warning": bool(sparse),
        "sparse_event_note": "分组样本量或购买事件过少，估计不稳定；自定义探索性分组不直接沿用原有预注册检验结论。" if sparse else None,
        "by_segment": group_metrics(df) if n else {},
    }


def overview() -> dict[str, Any]:
    from .strategy import holdout_strategy_baselines
    full = load_frame()
    dev = full[full["split"] == "dev"]
    test = full[full["split"] == "test"]
    eff = experiment_effects(full)
    return {
        "workspace": "Hillstrom · 营销增长与增量决策工作空间",
        "experiment_id": C.EXPERIMENT_ID,
        "data_version": {
            "raw_csv_md5": get_meta()["raw_csv_md5"],
            "archive_md5": get_meta()["archive_md5"],
            "n_rows": C.N_RAW_ROWS,
            "dev_n": C.N_DEV,
            "test_n": C.N_TEST,
            "currency": "USD",
            "observation_window": get_meta()["observation_window"],
        },
        "model_version": {
            "version": C.MODEL_VERSION,
            "artifact_sha256": get_model_service().sha256,
            "feature_set": "A",
        },
        "sample_scopes": {
            "full": {"n": len(full), "conversions": int(full["conversion"].sum()),
                     "use": "审计、描述与平均效果估计"},
            "dev": {"n": len(dev), "conversions": int(dev["conversion"].sum()),
                    "use": "异质性分析与冻结模型训练（保留样本未参与）"},
            "test": {"n": len(test), "conversions": int(test["conversion"].sum()),
                     "use": "冻结策略价值一次性评价"},
        },
        "group_metrics": group_metrics(full),
        "average_treatment_effects": eff,
        "holdout_20pct_dr_rpu_usd": holdout_strategy_baselines(),
        "comparison_baseline": "No E-Mail（不发送）",
        "estimate_type": "随机实验平均处理效应（全量）；DR 条件策略价值（保留样本）",
        "model_quality": compute_registered_quality(full),
        "assumptions": {
            "gross_margin": C.DEFAULT_GROSS_MARGIN,
            "send_cost_usd": C.DEFAULT_SEND_COST_USD,
            "label": C.ASSUMPTION_LABEL,
        },
        "limitations": C.RISK_NOTES,
    }
