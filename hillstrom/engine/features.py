"""冻结 Feature Set A 变换（研究仓库 src/features.py 的独立产品副本）。

仅在 DEV 51,200 上拟合一次并随冻结模型保存；单客、批量与历史回放使用同一变换。
严禁实验处理变量与结果变量进入特征矩阵。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from . import config as C


def normalize_categories(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "zip_code" in out.columns:
        out["zip_code"] = out["zip_code"].replace(C.ZIP_ALIASES)
    return out


def assert_no_target_leakage(columns) -> None:
    bad = C.FORBIDDEN_SCORING_COLUMNS.intersection(set(columns))
    if bad:
        raise ValueError(f"禁止字段进入特征矩阵: {sorted(bad)}")


class FeatureBuilderA:
    """与研究仓库 FeatureBuilder('A') 等价的冻结变换。"""

    def __init__(self) -> None:
        self.fitted = False
        self.stats: dict = {}

    def fit(self, df: pd.DataFrame) -> "FeatureBuilderA":
        df = normalize_categories(df)
        h = np.log1p(df["history"].to_numpy(dtype=float))
        r = df["recency"].to_numpy(dtype=float)
        self.stats = {
            "version": "A",
            "n_fit": int(len(df)),
            "log_history_mean": float(h.mean()),
            "log_history_std": float(h.std(ddof=0)),
            "recency_mean": float(r.mean()),
            "recency_std": float(r.std(ddof=0)),
        }
        self.s_log_history = StandardScaler().fit(h.reshape(-1, 1))
        self.s_recency = StandardScaler().fit(r.reshape(-1, 1))
        self.ohe_zip = OneHotEncoder(
            categories=[C.ZIP_CATS], drop="first", sparse_output=False,
            handle_unknown="ignore",
        ).fit(df[["zip_code"]])
        self.ohe_channel = OneHotEncoder(
            categories=[C.CHANNEL_CATS], drop="first", sparse_output=False,
            handle_unknown="ignore",
        ).fit(df[["channel"]])
        self.fitted = True
        return self

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        if not self.fitted:
            raise RuntimeError("FeatureBuilderA 必须先拟合")
        df = normalize_categories(df)
        out = pd.DataFrame(index=df.index)
        h = np.log1p(df["history"].to_numpy(dtype=float))
        r = df["recency"].to_numpy(dtype=float)
        out["recency_z"] = self.s_recency.transform(r.reshape(-1, 1)).ravel()
        out["log_history_z"] = self.s_log_history.transform(h.reshape(-1, 1)).ravel()
        out["mens"] = df["mens"].to_numpy(dtype=float)
        out["womens"] = df["womens"].to_numpy(dtype=float)
        out["newbie"] = df["newbie"].to_numpy(dtype=float)
        c = pd.DataFrame(
            self.ohe_channel.transform(df[["channel"]]),
            index=df.index,
            columns=[f"channel_{v.replace(' ', '_')}" for v in C.CHANNEL_CATS[1:]],
        )
        z = pd.DataFrame(
            self.ohe_zip.transform(df[["zip_code"]]),
            index=df.index,
            columns=[f"zip_{v}" for v in C.ZIP_CATS[1:]],
        )
        out = pd.concat([out, c, z], axis=1).astype(float)
        assert list(out.columns) == C.FEATURE_SET_A
        assert_no_target_leakage(out.columns)
        if not np.isfinite(out.to_numpy()).all():
            raise ValueError("特征矩阵包含非有限值")
        return out


def build_interaction_design(X: pd.DataFrame, t: np.ndarray) -> tuple[np.ndarray, list[str]]:
    """构造 [X, T_Mens, T_Womens, X*T_Mens, X*T_Womens] 29 列交互设计矩阵。"""
    t = np.asarray(t, dtype=int)
    if not set(np.unique(t)).issubset({0, 1, 2}):
        raise ValueError("处理变量只能取 {0,1,2}")
    tm = (t == 1).astype(float)[:, None]
    tw = (t == 2).astype(float)[:, None]
    xv = X.to_numpy(dtype=float)
    M = np.column_stack([xv, tm, tw, xv * tm, xv * tw])
    names = (
        X.columns.tolist()
        + ["T_Mens", "T_Womens"]
        + [f"{c}_x_T_Mens" for c in X.columns]
        + [f"{c}_x_T_Womens" for c in X.columns]
    )
    assert_no_target_leakage(names)
    return M, names
