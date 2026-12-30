"""数据版本与完整性校验：哈希、行序、索引对齐。

修复研究脚本 phase6_predict.py 中 `np.arange(len(raw)) == np.arange(len(raw))`
恒成立断言的隐患：本模块对原始 CSV 字节哈希、解压一致性、行号边界、
唯一性与分层索引对齐做真实校验，任一失败即拒绝构建或回放。
"""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C


class IntegrityError(ValueError):
    """源数据或模型版本校验失败。"""


def file_hash(path: Path, algo: str = "md5") -> str:
    h = hashlib.new(algo)
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_research_sources(research_root: Path | None = None) -> dict:
    """校验只读研究基准的原始数据、压缩文件、分层索引与冻结模型。"""
    root = Path(research_root or C.RESEARCH_ROOT)
    raw = root / "data" / "raw" / "hillstrom.csv"
    gz = root / "data" / "raw" / "hillstrom_no_indices.csv.gz"
    split = root / "data" / "processed" / "split_indices.csv"
    split_cfg = root / "data" / "processed" / "split_config.json"
    model = root / "reports" / "phase6_frozen_models.joblib"

    for p in (raw, gz, split, split_cfg, model):
        if not p.exists():
            raise IntegrityError(f"研究基准文件缺失: {p}")

    csv_md5 = file_hash(raw, "md5")
    gz_md5 = file_hash(gz, "md5")
    if csv_md5 != C.RAW_CSV_MD5:
        raise IntegrityError(f"原始 CSV MD5 不匹配: {csv_md5} != {C.RAW_CSV_MD5}")
    if gz_md5 != C.ARCHIVE_MD5:
        raise IntegrityError(f"压缩文件 MD5 不匹配: {gz_md5} != {C.ARCHIVE_MD5}")
    if gzip.decompress(gz.read_bytes()) != raw.read_bytes():
        raise IntegrityError("压缩文件解压字节与原始 CSV 不一致，拒绝构建")

    cfg = json.loads(split_cfg.read_text(encoding="utf-8"))
    if cfg["raw_csv_md5"] != csv_md5:
        raise IntegrityError("split_config.json 登记 MD5 与原始 CSV 不一致")
    if cfg["n_rows"] != C.N_RAW_ROWS:
        raise IntegrityError("split_config.json 行数与登记值不一致")

    df = pd.read_csv(raw)
    if df.shape != (C.N_RAW_ROWS, 12):
        raise IntegrityError(f"原始数据规模异常: {df.shape}")
    expected_cols = ["recency", "history_segment", "history", "mens", "womens",
                     "zip_code", "newbie", "channel", "segment", "visit",
                     "conversion", "spend"]
    if list(df.columns) != expected_cols:
        raise IntegrityError(f"原始列顺序异常，可能已打乱: {list(df.columns)}")

    sp = pd.read_csv(split)
    if not sp["row_id"].is_unique:
        raise IntegrityError("split_indices.csv 存在重复 row_id")
    if not sp["row_id"].between(0, C.N_RAW_ROWS - 1).all():
        raise IntegrityError("split_indices.csv 的 row_id 越界")
    if len(sp) != C.N_RAW_ROWS:
        raise IntegrityError("split_indices.csv 行数与原始数据不一致")
    # 索引对齐：row_id 必须指向原 CSV 的同一行（按零基位置校验）
    if not (sp["row_id"].to_numpy() == np.arange(C.N_RAW_ROWS)).all():
        raise IntegrityError("split_indices.csv 未按原 CSV 行序排列，拒绝回放")
    if not (sp["segment"].to_numpy() == df["segment"].to_numpy()).all():
        raise IntegrityError("分层索引 segment 与原始 CSV 未对齐，拒绝回放")
    if not (sp["conversion"].to_numpy() == df["conversion"].to_numpy()).all():
        raise IntegrityError("分层索引 conversion 与原始 CSV 未对齐，拒绝回放")
    if int((sp["split"] == "dev").sum()) != C.N_DEV:
        raise IntegrityError("dev 样本规模与登记值不一致")
    if int((sp["split"] == "test").sum()) != C.N_TEST:
        raise IntegrityError("test 样本规模与登记值不一致")

    model_sha = file_hash(model, "sha256")
    product_model = C.MODEL_PATH
    if product_model.exists():
        product_sha = file_hash(product_model, "sha256")
        if product_sha != C.FROZEN_MODEL_SHA256:
            raise IntegrityError(f"产品冻结模型 SHA256 不匹配: {product_sha}")
        if product_sha != model_sha:
            raise IntegrityError("产品模型与研究基准模型不一致")

    return {
        "raw_csv_md5": csv_md5,
        "archive_md5": gz_md5,
        "frozen_model_sha256": model_sha,
        "n_rows": C.N_RAW_ROWS,
        "dev_n": C.N_DEV,
        "test_n": C.N_TEST,
        "row_order_verified": True,
        "split_aligned": True,
    }
