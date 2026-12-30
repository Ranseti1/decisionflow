"""独立产品 DuckDB 构建与只读查询。

构建期只读访问研究基准；运行时所有查询仅访问本仓库 data/hillstrom.duckdb。
"""
from __future__ import annotations

import datetime as dt
import json
import uuid
from pathlib import Path

import duckdb
import pandas as pd

from . import config as C
from .integrity import verify_research_sources


# 构建期一次性固化的研究机器产物（运行时只读本仓库 DuckDB，不依赖研究仓库路径）
REFERENCE_CSV_TABLES: dict[str, str] = {
    "ref_phase1_smd_balance": "phase1_smd_balance.csv",
    "ref_phase3_group_metrics": "phase3_group_metrics.csv",
    "ref_phase3_ate_results": "phase3_ate_results.csv",
    "ref_phase4_preference_matching": "phase4_preference_matching.csv",
    "ref_phase6_comparisons": "phase6_comparisons.csv",
    "ref_phase6_budget_strategies": "phase6_budget_strategies.csv",
    "ref_phase6_full_marketing": "phase6_full_marketing.csv",
    "ref_phase6_1_budget_baselines": "phase6_1_budget_baselines.csv",
    "ref_phase6_1_policy_equivalence": "phase6_1_policy_equivalence.csv",
    "ref_phase6_1_exploratory_bootstrap": "phase6_1_exploratory_bootstrap.csv",
    "ref_phase6_1_b4c_diagnostics": "phase6_1_b4c_diagnostics.csv",
    "ref_phase7_break_even": "phase7_break_even.csv",
    "ref_phase7_marginal_returns": "phase7_marginal_returns.csv",
    "ref_phase7_model_investment_value": "phase7_model_investment_value.csv",
    "ref_phase7_top20_vs_full": "phase7_top20_vs_full.csv",
    "ref_final_metrics_registry": "final_metrics_registry.csv",
}


def connect(read_only: bool = True) -> duckdb.DuckDBPyConnection:
    if not C.DUCKDB_PATH.exists():
        raise FileNotFoundError(
            f"独立 DuckDB 尚未构建，请先运行: python hillstrom/bootstrap.py ({C.DUCKDB_PATH})"
        )
    return duckdb.connect(str(C.DUCKDB_PATH), read_only=read_only)


def query_df(sql: str, params: list | None = None) -> pd.DataFrame:
    con = connect(read_only=True)
    try:
        return con.execute(sql, params or []).df()
    finally:
        con.close()


def build_product_db(research_root: Path | None = None) -> dict:
    """校验研究基准并生成独立 DuckDB；已存在时先校验再重建。"""
    info = verify_research_sources(research_root)
    root = Path(research_root or C.RESEARCH_ROOT)
    raw = pd.read_csv(root / "data" / "raw" / "hillstrom.csv")
    sp = pd.read_csv(root / "data" / "processed" / "split_indices.csv")
    preds = pd.read_parquet(root / "reports" / "phase6_frozen_predictions.parquet")
    actions = pd.read_parquet(root / "reports" / "phase6_frozen_policy_actions.parquet")

    if len(preds) != C.N_TEST or len(actions) != C.N_TEST:
        raise ValueError("冻结预测或策略动作行数与保留样本不一致")
    if not preds["row_id"].is_unique or not actions["row_id"].is_unique:
        raise ValueError("冻结预测或策略动作存在重复 row_id")

    dim = raw.drop(columns=["segment", "visit", "conversion", "spend"]).copy()
    dim.insert(0, "row_id", range(len(dim)))
    dim["split"] = sp["split"].to_numpy()
    dim["zip_code"] = dim["zip_code"].replace(C.ZIP_ALIASES)

    fact = raw[["segment", "visit", "conversion", "spend"]].copy()
    fact.insert(0, "row_id", range(len(fact)))
    fact["t"] = fact["segment"].map(C.SEGMENT_TO_T).astype(int)

    C.DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = C.DUCKDB_PATH.with_suffix(".duckdb.tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    if C.DUCKDB_PATH.exists():
        C.DUCKDB_PATH.unlink()

    con = duckdb.connect(str(tmp_path))
    try:
        con.register("dim_df", dim)
        con.register("fact_df", fact)
        con.register("preds_df", preds)
        con.register("actions_df", actions)
        con.execute("CREATE TABLE dim_customers AS SELECT * FROM dim_df")
        con.execute("CREATE TABLE fact_experiment AS SELECT * FROM fact_df")
        con.execute("CREATE TABLE fact_predictions AS SELECT * FROM preds_df")
        con.execute("CREATE TABLE fact_policy_actions AS SELECT * FROM actions_df")
        reports = root / "reports"
        for table_name, filename in REFERENCE_CSV_TABLES.items():
            ref = pd.read_csv(reports / filename, encoding="utf-8-sig")
            con.register("ref_df", ref)
            con.execute(f'CREATE TABLE "{table_name}" AS SELECT * FROM ref_df')
            con.unregister("ref_df")
        con.execute("""
            CREATE TABLE meta_dataset (
                key VARCHAR PRIMARY KEY,
                value VARCHAR
            )
        """)
        meta = {
            "experiment_id": C.EXPERIMENT_ID,
            "dataset_name": "Hillstrom Email Marketing (scikit-uplift hillstrom-v1)",
            "raw_csv_md5": info["raw_csv_md5"],
            "archive_md5": info["archive_md5"],
            "frozen_model_sha256": info["frozen_model_sha256"],
            "n_rows": str(C.N_RAW_ROWS),
            "dev_n": str(C.N_DEV),
            "test_n": str(C.N_TEST),
            "split_seed": str(C.SPLIT_SEED),
            "currency": "USD",
            "observation_window": "2 weeks after email assignment",
            "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "build_integrity": json.dumps(info, ensure_ascii=False),
        }
        con.executemany("INSERT INTO meta_dataset VALUES (?, ?)", list(meta.items()))
        con.execute("""
            CREATE TABLE custom_scoring_runs (
                run_id VARCHAR PRIMARY KEY,
                created_at_utc VARCHAR,
                n_rows INTEGER,
                model_version VARCHAR,
                scenario VARCHAR
            )
        """)
    finally:
        con.close()
    tmp_path.replace(C.DUCKDB_PATH)
    return info


def register_scoring_run(n_rows: int, scenario: str) -> str:
    """登记新客户评分批次（仅记录摘要，不落客户明细）。"""
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    con = connect(read_only=False)
    try:
        con.execute(
            "INSERT INTO custom_scoring_runs VALUES (?, ?, ?, ?, ?)",
            [run_id, dt.datetime.now(dt.timezone.utc).isoformat(), int(n_rows),
             C.MODEL_VERSION, scenario],
        )
    finally:
        con.close()
    return run_id


def get_meta() -> dict:
    return dict(query_df("SELECT key, value FROM meta_dataset").values.tolist())


def get_reference_table(name: str) -> pd.DataFrame:
    """读取构建期固化的研究参考表；仅允许白名单表名。"""
    if name not in REFERENCE_CSV_TABLES:
        raise ValueError(f"未知研究参考表: {name}")
    return query_df(f'SELECT * FROM "{name}"')
