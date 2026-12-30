"""冻结模型加载、三臂预测、单客评估与批量增量排序。

所有预测使用独立模型目录中的冻结模型与冻结 Feature Set A 变换，
严禁实验处理变量或结果变量进入评分输入。
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from . import config as C
from .features import FeatureBuilderA, build_interaction_design
from .integrity import IntegrityError, file_hash


@lru_cache(maxsize=1)
def load_registry() -> dict:
    if not C.MODEL_REGISTRY_PATH.exists():
        raise IntegrityError(
            f"模型注册表不存在，请先运行: python hillstrom/bootstrap.py ({C.MODEL_REGISTRY_PATH})"
        )
    return json.loads(C.MODEL_REGISTRY_PATH.read_text(encoding="utf-8"))


def _predict_m4p(fit: tuple, df: pd.DataFrame) -> list[np.ndarray]:
    """与研究仓库 uplift_models._predict_m4p 完全一致。"""
    fb, gamma, ridge, scale = fit
    X = fb.transform(df).to_numpy(dtype=float)
    out = []
    for t in (0, 1, 2):
        im, iw = float(t == 1), float(t == 2)
        Z = np.column_stack([X, X * (im * scale), X * (iw * scale)])
        out.append(gamma[0] + gamma[1] * im + gamma[2] * iw + ridge.predict(Z))
    return out


class FrozenModelService:
    """Hillstrom 冻结模型服务（独立目录，版本锁定）。"""

    def __init__(self, model_path: Path | None = None):
        self.path = Path(model_path or C.MODEL_PATH)
        if not self.path.exists():
            raise IntegrityError(f"冻结模型文件不存在: {self.path}")
        sha = file_hash(self.path, "sha256")
        if sha != C.FROZEN_MODEL_SHA256:
            raise IntegrityError(f"冻结模型 SHA256 不匹配: {sha} != {C.FROZEN_MODEL_SHA256}")
        registry = load_registry()
        if registry.get("model_version") != C.MODEL_VERSION:
            raise IntegrityError("模型注册表版本不匹配")
        if registry.get("artifact_sha256") != sha:
            raise IntegrityError("模型注册表哈希与产物不一致")
        if str(C.ROOT) not in sys.path:
            sys.path.insert(0, str(C.ROOT))
        self.frozen = joblib.load(self.path)
        self.registry = registry
        self.sha256 = sha

    def predict_three_arms(self, df: pd.DataFrame) -> dict[str, np.ndarray]:
        """仅用实验前特征生成三臂预测（与 Phase 6 step A 完全一致）。"""
        if not set(C.SCORING_FEATURES).issubset(df.columns):
            raise ValueError(f"缺少建模字段: {sorted(set(C.SCORING_FEATURES) - set(df.columns))}")
        leaked = set(df.columns) & C.FORBIDDEN_SCORING_COLUMNS
        if leaked:
            raise ValueError(f"预测输入含禁止字段: {sorted(leaked)}")
        n = len(df)
        f = self.frozen
        X3 = f["M3_LogitInteract_A_conversion"]["fb"].transform(df)
        cmu = []
        for t in (0, 1, 2):
            M, _ = build_interaction_design(X3, np.full(n, t, dtype=int))
            cmu.append(f["M3_LogitInteract_A_conversion"]["model"].predict_proba(M)[:, 1])
        cmu = np.column_stack(cmu)
        assert ((cmu >= 0) & (cmu <= 1)).all()

        m4mu = np.column_stack(_predict_m4p(f["M4-P_A_spend"]["fit"], df))
        a_global = f["M7-A_TwoPart"]["params"]["global_positive_mean"]
        m7mu = cmu * a_global
        m6mu = np.column_stack([
            f["M6-L_A_spend"]["arms"][t][1].predict(
                f["M6-L_A_spend"]["arms"][t][0].transform(df).to_numpy(dtype=float))
            for t in (0, 1, 2)
        ])
        out = {"conv_p0": cmu[:, 0], "conv_p1": cmu[:, 1], "conv_p2": cmu[:, 2]}
        for prefix, arr in [("m4p_mu", m4mu), ("m7a_mu", m7mu), ("m6l_mu", m6mu)]:
            for t in (0, 1, 2):
                out[f"{prefix}{t}"] = arr[:, t]
        for prefix in ("m4p", "m7a", "m6l"):
            out[f"{prefix}_tau_mens"] = out[f"{prefix}_mu1"] - out[f"{prefix}_mu0"]
            out[f"{prefix}_tau_womens"] = out[f"{prefix}_mu2"] - out[f"{prefix}_mu0"]
        return out

    def score_customers(self, df: pd.DataFrame, customer_ids: list[str]) -> list[dict[str, Any]]:
        """新客户评分：仅返回估计分数与辅助排序，不继承历史实验因果收益。"""
        preds = self.predict_three_arms(df)
        rows = []
        for i, cid in enumerate(customer_ids):
            rows.append({
                "customer_id": str(cid),
                "conversion_probability": {
                    "no_email": round(float(preds["conv_p0"][i]), 6),
                    "mens_email": round(float(preds["conv_p1"][i]), 6),
                    "womens_email": round(float(preds["conv_p2"][i]), 6),
                },
                "expected_revenue_usd": {
                    "no_email": round(float(preds["m4p_mu0"][i]), 6),
                    "mens_email": round(float(preds["m4p_mu1"][i]), 6),
                    "womens_email": round(float(preds["m4p_mu2"][i]), 6),
                },
                "model_estimated_incremental_revenue_usd": {
                    "mens_email": round(float(preds["m4p_tau_mens"][i]), 6),
                    "womens_email": round(float(preds["m4p_tau_womens"][i]), 6),
                    "two_part_mens": round(float(preds["m7a_tau_mens"][i]), 6),
                    "t_learner_mens": round(float(preds["m6l_tau_mens"][i]), 6),
                },
                "history_spend_usd": round(float(df["history"].iloc[i]), 2),
                "rank_score": round(float(preds["m4p_tau_mens"][i]), 6),
                "model_estimated_preferred_arm": int(
                    np.argmax([preds["m4p_mu0"][i], preds["m4p_mu1"][i], preds["m4p_mu2"][i]])
                ),
            })
        return rows

    def describe(self) -> dict[str, Any]:
        return {
            "model_version": C.MODEL_VERSION,
            "artifact": "models/hillstrom_frozen_v1.joblib",
            "artifact_sha256": self.sha256,
            "feature_set": "A",
            "feature_columns": C.FEATURE_SET_A,
            "input_columns": C.SCORING_FEATURES,
            "forbidden_columns": sorted(C.FORBIDDEN_SCORING_COLUMNS),
            "submodels": list(self.frozen.keys()),
            "environment": self.registry["environment"],
            "training_data": self.registry["data_version"],
            "validation_summary": self.registry["validation_summary"],
            "limitations": self.registry["limitations"],
        }


@lru_cache(maxsize=1)
def get_model_service() -> FrozenModelService:
    return FrozenModelService()
