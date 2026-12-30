"""Hillstrom 自有营销数据集注册、版本、预览冲突与回滚（P3.8B.1）。

与 Olist 数据管理完全隔离：独立根目录、独立 DuckDB、独立注册表、
独立业务截止时间与导入记录；只读 demo 基线 C.DUCKDB_PATH 永不改写。
"""
from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import duckdb
import pandas as pd

from . import config as C

DATASETS_ROOT = Path(os.environ.get("HILLSTROM_DATASETS_ROOT", C.DATA_DIR / "datasets"))
REGISTRY_PATH = DATASETS_ROOT / "registry.json"
_LOCK = threading.RLock()


@contextmanager
def connect_db(db_path: Path | str, read_only: bool = True):
    """统一串行化 DuckDB 连接配置，避免同一库并发读写/只读混用冲突。"""
    with _LOCK:
        con = duckdb.connect(str(db_path), read_only=read_only)
        try:
            yield con
        finally:
            con.close()


DATASET_TYPES = ("demo", "demo_copy", "customers", "experiment")
DISPLAY_CLASS = {
    "demo": "historical_demo", "demo_copy": "historical_demo",
    "customers": "customers", "experiment": "experiment",
}
CORE_TABLES = {
    "demo": ["dim_customers", "fact_experiment", "fact_predictions", "fact_policy_actions"],
    "demo_copy": ["dim_customers", "fact_experiment", "fact_predictions", "fact_policy_actions",
                  "experiments", "experiment_records"],
    "customers": ["customers", "customer_scores", "scoring_runs"],
    "experiment": ["experiments", "experiment_records"],
}

CUSTOMER_SCHEMA = {
    "customer_id": "VARCHAR", "recency": "DOUBLE", "history": "DOUBLE",
    "mens": "DOUBLE", "womens": "DOUBLE", "zip_code": "VARCHAR",
    "newbie": "DOUBLE", "channel": "VARCHAR", "history_segment": "VARCHAR",
    "source_batch_id": "VARCHAR",
}
EXPERIMENT_SCHEMA = {
    "experiment_id": "VARCHAR", "customer_id": "VARCHAR", "assignment_time": "VARCHAR",
    "segment": "VARCHAR", "exposure_time": "VARCHAR", "observation_window_days": "DOUBLE",
    "observation_end_time": "VARCHAR", "visit": "DOUBLE", "conversion": "DOUBLE",
    "spend": "DOUBLE", "outcome_observed": "DOUBLE", "assignment_method": "VARCHAR",
    "assignment_probability": "DOUBLE", "currency": "VARCHAR", "source_batch_id": "VARCHAR",
    "result_version": "DOUBLE", "outcome_status": "VARCHAR",
    # 实验前协变量：必须随分组持久化，才能对已落库实验做平衡性 SMD 检查
    "recency": "DOUBLE", "history": "DOUBLE", "mens": "DOUBLE", "womens": "DOUBLE",
    "zip_code": "VARCHAR", "newbie": "DOUBLE", "channel": "VARCHAR",
}
EXPERIMENT_META_SCHEMA = {
    "experiment_id": "VARCHAR", "experiment_name": "VARCHAR", "assignment_method": "VARCHAR",
    "assignment_evidence": "VARCHAR", "observation_window_days": "DOUBLE",
    "business_cutoff": "VARCHAR", "currency": "VARCHAR", "cost_assumption_usd": "DOUBLE",
    "status": "VARCHAR", "created_at": "VARCHAR", "note": "VARCHAR",
    # P3.8B.1：真实设计分配比例与预先定义分析人群，供 SRM 与正式因果准入校验
    "assignment_probability": "VARCHAR", "analysis_population_rule": "VARCHAR",
    "pre_registered": "VARCHAR",
}
SCORING_RUN_SCHEMA = {
    "run_id": "VARCHAR", "created_at": "VARCHAR", "dataset_id": "VARCHAR", "version": "INTEGER",
    # P4.0：评分批次绑定实验范围，禁止跨实验混用评分与导出
    "experiment_id": "VARCHAR",
    "n_rows": "INTEGER", "budget_share": "DOUBLE", "budget_max_contacts": "INTEGER",
    "n_selected": "INTEGER", "gross_margin": "DOUBLE", "send_cost_usd": "DOUBLE",
    "estimated_gross_incremental_usd": "DOUBLE", "estimated_cost_usd": "DOUBLE",
    "estimated_net_benefit_usd": "DOUBLE", "model_version": "VARCHAR", "model_sha256": "VARCHAR",
    "causal_claim_allowed": "VARCHAR",
}
SCORE_DETAIL_SCHEMA = {
    "run_id": "VARCHAR", "experiment_id": "VARCHAR", "customer_id": "VARCHAR", "rank_no": "INTEGER",
    "recency": "DOUBLE", "history": "DOUBLE", "mens": "DOUBLE", "womens": "DOUBLE",
    "zip_code": "VARCHAR", "newbie": "DOUBLE", "channel": "VARCHAR",
    "conv_p0": "DOUBLE", "conv_p1": "DOUBLE", "conv_p2": "DOUBLE",
    "expected_revenue_mens_usd": "DOUBLE", "expected_revenue_womens_usd": "DOUBLE",
    "expected_revenue_none_usd": "DOUBLE",
    "tau_mens_usd": "DOUBLE", "tau_womens_usd": "DOUBLE",
    "rank_score": "DOUBLE", "recommended_arm": "VARCHAR",
    "selected": "INTEGER", "applicability_flag": "VARCHAR",
}


class DatasetConflictError(ValueError):
    """预览基于过期版本或状态冲突，需重新生成预览。"""


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _short_id() -> str:
    return uuid.uuid4().hex[:8]


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _default_registry() -> Dict[str, Any]:
    return {
        "active_dataset_id": "demo",
        "datasets": [{
            "dataset_id": "demo",
            "name": "Hillstrom 历史营销实验（只读演示）",
            "dataset_type": "demo",
            "display_class": "historical_demo",
            "status": "readonly_demo",
            "read_only": True,
            "business_cutoff": None,
            "created_at": _now(),
            "versions": [{"version": 1, "created_at": _now(), "import_id": "demo_baseline",
                          "digest": "", "n_rows": C.N_RAW_ROWS, "note": "冻结 64,000 条历史实验记录"}],
            "active_version": 1,
            "digest": "",
        }],
        "imports": [],
    }


def load_registry() -> Dict[str, Any]:
    with _LOCK:
        if not REGISTRY_PATH.exists():
            reg = _default_registry()
            reg["datasets"][0]["digest"] = dataset_content_digest(C.DUCKDB_PATH, "demo")
            reg["datasets"][0]["versions"][0]["digest"] = reg["datasets"][0]["digest"]
            _atomic_write_json(REGISTRY_PATH, reg)
            return reg
        return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def save_registry(reg: Dict[str, Any]) -> None:
    with _LOCK:
        _atomic_write_json(REGISTRY_PATH, reg)
        active = next((d for d in reg["datasets"] if d["dataset_id"] == reg["active_dataset_id"]), None)
        if active:
            ptr = DATASETS_ROOT / "active_version.txt"
            tmp = ptr.with_suffix(".txt.tmp")
            tmp.write_text(f"{active['dataset_id']}\t{active['active_version']}", encoding="utf-8")
            os.replace(tmp, ptr)


def get_dataset(dataset_id: str) -> Dict[str, Any]:
    reg = load_registry()
    for d in reg["datasets"]:
        if d["dataset_id"] == dataset_id:
            return dict(d)
    raise KeyError(f"数据集不存在：{dataset_id}")


def list_datasets() -> Dict[str, Any]:
    reg = load_registry()
    active = reg["active_dataset_id"]
    return {"active_dataset_id": active, "datasets": reg["datasets"]}


def resolve_db_path(dataset_id: str) -> Path:
    d = get_dataset(dataset_id)
    if d["dataset_type"] == "demo":
        return C.DUCKDB_PATH
    return DATASETS_ROOT / dataset_id / f"v{d['active_version']}.duckdb"


def dataset_content_digest(db_path: Path, dataset_type: str) -> str:
    """核心业务内容 SHA256（排除元数据时间戳与导入日志，避免物理文件差异噪声）。"""
    with connect_db(db_path, read_only=True) as con:
        tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        h = hashlib.sha256()
        for t in CORE_TABLES.get(dataset_type, []):
            if t not in tables:
                continue
            df = con.execute(f'SELECT * FROM "{t}"').df()
            h.update(t.encode("utf-8"))
            h.update(df.to_csv(index=False).encode("utf-8"))
        return h.hexdigest()


def _create_table(con: duckdb.DuckDBPyConnection, name: str, schema: Dict[str, str]) -> None:
    cols = ", ".join(f'"{c}" {t}' for c, t in schema.items())
    con.execute(f'CREATE TABLE IF NOT EXISTS "{name}" ({cols})')


def ensure_scoring_experiment_columns(db_path: Path | str) -> None:
    """P4.0：为历史评分表补齐 experiment_id 列，保证评分/导出可绑定实验范围。"""
    with connect_db(db_path, read_only=False) as con:
        tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        for table, schema in (("scoring_runs", SCORING_RUN_SCHEMA), ("customer_scores", SCORE_DETAIL_SCHEMA)):
            if table not in tables:
                continue
            cols = {r[0] for r in con.execute(f'DESCRIBE "{table}"').fetchall()}
            if "experiment_id" not in cols:
                con.execute(f'ALTER TABLE "{table}" ADD COLUMN "experiment_id" VARCHAR')


def _write_meta(con: duckdb.DuckDBPyConnection, note: str, dataset_id: str, dataset_type: str) -> None:
    _create_table(con, "meta_dataset", {"key": "VARCHAR", "value": "VARCHAR"})
    con.execute("DELETE FROM meta_dataset WHERE key IN ('dataset_id','dataset_type','init_note','business_cutoff')")
    con.executemany("INSERT INTO meta_dataset VALUES (?, ?)", [
        ("dataset_id", dataset_id), ("dataset_type", dataset_type), ("init_note", note),
    ])
    _create_table(con, "meta_imports", {
        "import_id": "VARCHAR", "imported_at": "VARCHAR", "import_type": "VARCHAR",
        "filename": "VARCHAR", "status": "VARCHAR", "n_new": "INTEGER", "n_updated": "INTEGER",
        "n_duplicate": "INTEGER", "n_quarantine": "INTEGER", "note": "VARCHAR",
    })
    _create_table(con, "meta_quality_issues", {
        "import_id": "VARCHAR", "level": "VARCHAR", "table_name": "VARCHAR",
        "row_no": "INTEGER", "record_key": "VARCHAR", "rule": "VARCHAR", "detail": "VARCHAR",
    })


def create_dataset(name: str, dataset_type: str, from_dataset_id: Optional[str] = None,
                   business_cutoff: Optional[str] = None) -> Dict[str, Any]:
    """创建自有客户/营销实验数据集，或由只读历史演示建立隔离副本。"""
    if dataset_type not in DATASET_TYPES or dataset_type == "demo":
        raise ValueError("dataset_type 仅支持 customers / experiment / demo_copy")
    if not name or not str(name).strip():
        raise ValueError("数据集名称不能为空")
    with _LOCK:
        reg = load_registry()
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        dataset_id = f"{dataset_type}_{stamp}_{_short_id()}"
        out_dir = DATASETS_ROOT / dataset_id
        out_dir.mkdir(parents=True, exist_ok=True)
        db_path = out_dir / "v1.duckdb"
        con = duckdb.connect(str(db_path))
        try:
            if dataset_type == "demo_copy":
                src = C.DUCKDB_PATH
                if not src.exists():
                    raise ValueError(f"历史演示数据库不存在：{src}")
                con.close()
                shutil.copy2(src, db_path)
                con = duckdb.connect(str(db_path))
                _create_table(con, "experiments", EXPERIMENT_META_SCHEMA)
                _create_table(con, "experiment_records", EXPERIMENT_SCHEMA)
                _write_meta(con, "历史营销实验演示副本（独立可写，不影响只读 demo）", dataset_id, dataset_type)
            elif dataset_type == "customers":
                _create_table(con, "customers", CUSTOMER_SCHEMA)
                _create_table(con, "customer_scores", SCORE_DETAIL_SCHEMA)
                _create_table(con, "scoring_runs", SCORING_RUN_SCHEMA)
                _write_meta(con, "自有客户评分数据集", dataset_id, dataset_type)
            else:
                _create_table(con, "experiments", EXPERIMENT_META_SCHEMA)
                _create_table(con, "experiment_records", EXPERIMENT_SCHEMA)
                _write_meta(con, "自有营销实验数据集", dataset_id, dataset_type)
        finally:
            con.close()
        digest = dataset_content_digest(db_path, dataset_type)
        item = {
            "dataset_id": dataset_id, "name": str(name).strip(), "dataset_type": dataset_type,
            "display_class": DISPLAY_CLASS[dataset_type],
            "status": "sandbox_demo" if dataset_type == "demo_copy" else "ready",
            "read_only": False,
            "business_cutoff": business_cutoff,
            "source_dataset_id": from_dataset_id or ("demo" if dataset_type == "demo_copy" else None),
            "created_at": _now(),
            "versions": [{"version": 1, "created_at": _now(), "import_id": "dataset_created",
                          "digest": digest, "n_rows": _core_row_count(db_path, dataset_type),
                          "note": "初始数据集"}],
            "active_version": 1, "digest": digest,
        }
        reg["datasets"].append(item)
        save_registry(reg)
        return dict(item)


def _core_row_count(db_path: Path, dataset_type: str) -> int:
    with connect_db(db_path, read_only=True) as con:
        tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        main = {"demo": "dim_customers", "demo_copy": "dim_customers",
                "customers": "customers", "experiment": "experiment_records"}[dataset_type]
        if main not in tables:
            return 0
        return int(con.execute(f'SELECT COUNT(*) FROM "{main}"').fetchone()[0])


def set_active_dataset(dataset_id: str) -> Dict[str, Any]:
    with _LOCK:
        reg = load_registry()
        if not any(d["dataset_id"] == dataset_id for d in reg["datasets"]):
            raise KeyError(f"数据集不存在：{dataset_id}")
        reg["active_dataset_id"] = dataset_id
        save_registry(reg)
        return {"active_dataset_id": dataset_id, "dataset": get_dataset(dataset_id)}


def rollback_version(dataset_id: str, version: int) -> Dict[str, Any]:
    with _LOCK:
        reg = load_registry()
        d = next((x for x in reg["datasets"] if x["dataset_id"] == dataset_id), None)
        if d is None:
            raise KeyError(f"数据集不存在：{dataset_id}")
        v = next((x for x in d["versions"] if x["version"] == int(version)), None)
        if v is None:
            raise ValueError(f"版本不存在：v{version}")
        db = DATASETS_ROOT / dataset_id / f"v{int(version)}.duckdb"
        if not db.exists():
            raise FileNotFoundError(f"版本数据库不存在：{db}")
        d["active_version"] = int(version)
        d["digest"] = v["digest"]
        d["status"] = "rolled_back" if d["dataset_type"] != "demo" else "readonly_demo"
        save_registry(reg)
        return {"dataset": dict(d), "active_version": int(version)}


def register_import(record: Dict[str, Any]) -> None:
    with _LOCK:
        reg = load_registry()
        reg["imports"].append(record)
        if len(reg["imports"]) > 300:
            reg["imports"] = reg["imports"][-300:]
        save_registry(reg)


def get_import(import_id: str) -> Optional[Dict[str, Any]]:
    return next((x for x in load_registry()["imports"] if x["import_id"] == import_id), None)


def update_import(import_id: str, **fields: Any) -> Dict[str, Any]:
    with _LOCK:
        reg = load_registry()
        for rec in reg["imports"]:
            if rec["import_id"] == import_id:
                rec.update(fields)
                save_registry(reg)
                return dict(rec)
    raise KeyError(f"导入批次不存在：{import_id}")


def commit_version(dataset_id: str, import_id: str, source_db: Path, note: str) -> Dict[str, Any]:
    """在同一锁内做版本/摘要冲突校验，确认通过后原子切换活动版本。"""
    with _LOCK:
        reg = load_registry()
        d = next((x for x in reg["datasets"] if x["dataset_id"] == dataset_id), None)
        if d is None:
            raise KeyError(f"数据集不存在：{dataset_id}")
        rec = next((x for x in reg["imports"] if x["import_id"] == import_id), None)
        if rec is None:
            raise DatasetConflictError("导入批次不存在，请重新生成导入预览")
        if rec["dataset_id"] != dataset_id:
            raise DatasetConflictError("导入批次与数据集不匹配")
        if rec["import_status"] != "preview":
            raise DatasetConflictError("该预览已确认或已取消，请重新生成导入预览")
        if int(rec["base_dataset_version"]) != int(d["active_version"]):
            raise DatasetConflictError("数据集版本已变化，请重新生成导入预览后再确认")
        if rec["base_content_digest"] != d["digest"]:
            raise DatasetConflictError("数据集内容已变化，请重新生成导入预览后再确认")
        new_version = int(d["active_version"]) + 1
        dest = DATASETS_ROOT / dataset_id / f"v{new_version}.duckdb"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_db, dest)
        new_digest = dataset_content_digest(dest, d["dataset_type"])
        d["versions"].append({
            "version": new_version, "created_at": _now(), "import_id": import_id,
            "digest": new_digest, "n_rows": _core_row_count(dest, d["dataset_type"]), "note": note,
        })
        d["active_version"] = new_version
        d["digest"] = new_digest
        d["status"] = "ready"
        rec["import_status"] = "confirmed"
        rec["confirmed_version"] = new_version
        save_registry(reg)
        return {"dataset": dict(d), "active_version": new_version, "import": dict(rec)}
