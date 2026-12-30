"""路径、版本、常量与情景假设的集中配置。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESEARCH_ROOT = Path(
    os.environ.get(
        "HILLSTROM_RESEARCH_ROOT",
        str(ROOT / "data" / "build"),
    )
).resolve()

DATA_DIR = ROOT / "data"
MODELS_DIR = ROOT / "models"
TEMPLATES_DIR = ROOT / "templates"
DUCKDB_PATH = DATA_DIR / "hillstrom.duckdb"
MODEL_PATH = MODELS_DIR / "hillstrom_frozen_v1.joblib"
MODEL_REGISTRY_PATH = MODELS_DIR / "model_registry.json"

EXPERIMENT_ID = "hillstrom_email_2008"
MODEL_VERSION = "hillstrom_frozen_v1"
API_PREFIX = "/api/v1/hillstrom"

# 来源与研究基准锁定值
RAW_CSV_MD5 = "e52712042549a4f069fb38a2de05ebc4"
ARCHIVE_MD5 = "a68a81291f53a14f4e29002629803ba3"
FROZEN_MODEL_SHA256 = "b4b0a00ccbdd0eed15be116f02d16c008ae657a22a56465224c6ea530df026bb"
N_RAW_ROWS = 64000
N_DEV = 51200
N_TEST = 12800
DEV_CONVERSIONS = 463
SPLIT_SEED = 42

SEGMENT_TO_T = {"No E-Mail": 0, "Mens E-Mail": 1, "Womens E-Mail": 2}
T_TO_SEGMENT = {v: k for k, v in SEGMENT_TO_T.items()}
T_LABELS = {0: "不发送", 1: "男士商品邮件", 2: "女士商品邮件"}

SCORING_FEATURES = ["recency", "history", "mens", "womens", "zip_code", "newbie", "channel"]
FEATURE_SET_A = [
    "recency_z", "log_history_z", "mens", "womens", "newbie",
    "channel_Phone", "channel_Multichannel", "zip_Urban", "zip_Rural",
]
CHANNEL_CATS = ["Web", "Phone", "Multichannel"]
ZIP_CATS = ["Suburban", "Urban", "Rural"]
ZIP_ALIASES = {"Surburban": "Suburban"}
FORBIDDEN_SCORING_COLUMNS = {"segment", "visit", "conversion", "spend", "row_id", "t",
                             "actual_treatment", "actual_outcome", "fold_id"}
AUDIT_ONLY_COLUMNS = {"history_segment"}

# 已评价预算档位（研究冻结评价）
SUPPORTED_BUDGET_SHARES = (0.10, 0.20, 0.30, 0.50, 1.00)
PRIMARY_BUDGET_SHARE = 0.20
EVALUATION_Q = (10, 20, 30, 50)

# 情景假设（Phase 7.1 口径；非真实企业成本）
DEFAULT_GROSS_MARGIN = 0.40
DEFAULT_SEND_COST_USD = 0.05
ASSUMPTION_LABEL = "scenario_assumption_not_actual_cost"

# 策略展示名称
STRATEGY_LABELS = {
    "P0": "不发送",
    "P1": "全量男士商品邮件",
    "P2": "全量女士商品邮件",
    "P3": "按历史商品偏好发送",
    "B0": "随机触达（解析期望）",
    "B1": "历史消费金额排序",
    "B2": "自然购买概率排序",
    "B3": "男士邮件后购买概率排序",
    "B4-A": "部分正则化模型增量排序",
    "B4-B": "Two-Part 模型增量排序",
    "B4-C": "分臂线性 T-Learner 增量排序",
}

STRATEGY_SCORE = {
    "B1": "history",
    "B2": "conv_p0",
    "B3": "conv_p1",
    "B4-A": "m4p_tau_mens",
    "B4-B": "m7a_tau_mens",
    "B4-C": "m6l_tau_mens",
}

# 产品风险与解释提示（所有响应复用，避免前端自行编造）
RISK_NOTES = [
    "保留样本 12,800 人、115 次购买，仅用于冻结策略评价，不是另一次独立随机实验。",
    "收入增量 95% 置信区间跨零时，点估计为正不等同于已证盈利。",
    "个体增量排序缺乏可靠正向证据：模型建议仅用于辅助筛选，历史保留样本尚未显示模型优于传统历史消费排序。",
    "历史实验回放与新客户评分严格分离；新客户评分仅为模型估计，不继承历史实验的因果收益。",
    "mens / womens 为历史商品购买记录，不代表客户性别；spend 为销售额而非利润。",
    "单封触达成本与商品毛利率为情景假设，不是企业真实经营成本。",
]


def python_env_info() -> dict:
    import numpy as np
    import pandas as pd
    import sklearn
    return {
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "scikit_learn": sklearn.__version__,
    }
