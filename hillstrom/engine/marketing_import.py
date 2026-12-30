"""Hillstrom 自有客户名单与营销实验导入、质量检查、状态机与统计评估（P3.8B.2–B.4）。"""
from __future__ import annotations

import itertools
import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

from . import config as C
from . import datasets as DS
from . import experiment_stats as ES
from .features import normalize_categories
from .validation import ValidationError, validate_customers

IMPORT_TYPES = ("customers", "experiment_assignment", "experiment_results")
OUTCOME_STATES = ES.OUTCOME_STATES
HISTORY_MIN, HISTORY_MAX = 29.99, 3345.93


def _issue(level: str, table: str, row: int | None, key: str, rule: str, detail: str) -> Dict[str, Any]:
    return {"level": level, "table_name": table, "row_no": row, "record_key": str(key)[:128],
            "rule": rule, "detail": detail[:512]}


def _read_csv_bytes(content: bytes) -> pd.DataFrame:
    import io
    return pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=False, encoding="utf-8-sig")


def parse_rows(rows: Any) -> pd.DataFrame:
    if isinstance(rows, (bytes, bytearray)):
        return _read_csv_bytes(bytes(rows))
    if isinstance(rows, str):
        return _read_csv_bytes(rows.encode("utf-8"))
    return pd.DataFrame(rows)


def check_customer_data(df: pd.DataFrame) -> Tuple[pd.DataFrame, List[Dict[str, Any]], Dict[str, Any]]:
    """客户名单校验：复用既有契约并补充外部标识、训练范围与适用性提示。"""
    issues: List[Dict[str, Any]] = []
    work = df.copy()
    if "zip_code" in work.columns:
        work["zip_code"] = normalize_categories(work[["zip_code"]])["zip_code"]
    hist = pd.to_numeric(work["history"], errors="coerce")
    out_lo = int((hist < HISTORY_MIN).sum())
    out_hi = int((hist > HISTORY_MAX).sum())
    # 契约要求：历史消费超训练上限仅告警、不硬截断；在校验副本中裁剪上限，评分仍使用原值
    work_valid = work.copy()
    if out_hi:
        work_valid.loc[hist > HISTORY_MAX, "history"] = HISTORY_MAX
    try:
        clean = validate_customers(work_valid)
        clean["history"] = hist.tolist()
    except ValidationError as e:
        for err in e.errors:
            issues.append(_issue("error", "customers", err["row"], err["field"],
                                 "customer_contract", err["message"]))
        return pd.DataFrame(), issues, {}

    ids = df["customer_id"].astype(str).str.strip()
    if ids.str.fullmatch(r"\d+").all() and ids.astype(int).max() <= C.N_RAW_ROWS - 1:
        issues.append(_issue("error", "customers", None, "customer_id", "external_id_required",
                             "疑似使用原实验 row_id（0–63999 纯数字）作为客户标识，请改用企业外部 customer_id"))
    if out_lo:
        issues.append(_issue("warning", "customers", None, "history", "training_range",
                             f"{out_lo} 条历史消费低于训练范围下限 {HISTORY_MIN} USD，属于模型外推"))
    if out_hi:
        issues.append(_issue("warning", "customers", None, "history", "training_range",
                             f"{out_hi} 条历史消费超过训练范围上限 {HISTORY_MAX} USD，属于模型外推"))
    if len(clean) < 30:
        issues.append(_issue("info", "customers", None, "rows", "small_sample",
                             f"样本仅 {len(clean)} 人，特征概览与适用性提示的统计稳定性有限"))
    clean.insert(0, "customer_id", ids)
    for col in ("recency", "history", "mens", "womens", "newbie"):
        clean[col] = pd.to_numeric(clean[col], errors="coerce")
    clean["history_segment"] = ""
    clean["source_batch_id"] = ""
    overview = {
        "n_rows": int(len(clean)),
        "recency": {"min": float(clean["recency"].min()), "max": float(clean["recency"].max()),
                    "mean": round(float(clean["recency"].mean()), 3)},
        "history_usd": {"min": round(float(clean["history"].min()), 2),
                        "max": round(float(clean["history"].max()), 2),
                        "mean": round(float(clean["history"].mean()), 2)},
        "mens_share": round(float(clean["mens"].mean()), 4),
        "womens_share": round(float(clean["womens"].mean()), 4),
        "newbie_share": round(float(clean["newbie"].mean()), 4),
        "channel_counts": clean["channel"].value_counts().to_dict(),
        "zip_code_counts": clean["zip_code"].value_counts().to_dict(),
        "n_outside_training_history": out_lo + out_hi,
        "currency": "USD",
    }
    return clean, issues, overview


def _check_experiment_common(df: pd.DataFrame) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    for col in ("experiment_id", "customer_id"):
        if col not in df.columns or (df[col].astype(str).str.strip() == "").any():
            issues.append(_issue("error", "experiment_records", None, col, "required", f"{col} 不能为空"))
    if "segment" in df.columns:
        bad = df[~df["segment"].isin(C.SEGMENT_TO_T.keys())]
        for _, r in bad.head(10).iterrows():
            issues.append(_issue("error", "experiment_records", None, r.get("customer_id", ""),
                                 "segment_enum", f"非法实验分组：{r['segment']}"))
    return issues


def check_assignment(df: pd.DataFrame, experiment_meta: Dict[str, Any]) -> Tuple[pd.DataFrame, List[Dict[str, Any]], Dict[str, Any]]:
    """实验分组导入校验与统计检查（严格状态顺序、随机证据与设计比例持久化）。"""
    issues = _check_experiment_common(df)
    required = ["experiment_id", "customer_id", "segment"] + C.SCORING_FEATURES
    missing = [c for c in required if c not in df.columns]
    if missing:
        issues.append(_issue("error", "experiment_records", None, ",".join(missing),
                             "required_fields", f"缺少必填字段：{missing}"))
        return pd.DataFrame(), issues, {}
    work = df.copy()
    if "zip_code" in work.columns:
        work["zip_code"] = normalize_categories(work[["zip_code"]])["zip_code"]
    try:
        validate_customers(work[["customer_id"] + C.SCORING_FEATURES].reset_index(drop=True))
    except ValidationError as e:
        issues.extend(_issue("error", "experiment_records", x["row"], x["field"], "customer_contract", x["message"])
                      for x in e.errors)
    design_meta = dict(experiment_meta or {})
    if ES.parse_assignment_probability(design_meta)[0] is None:
        inferred = ES.infer_assignment_probability(work)
        if inferred:
            design_meta["assignment_probability"] = inferred
    issues.extend(ES.validate_assignment_contract(work, design_meta))
    issues.extend(ES.validate_experiment_meta(design_meta))
    dup = work.duplicated(subset=["experiment_id", "customer_id"], keep=False)
    if dup.any():
        issues.append(_issue("error", "experiment_records", None, "experiment_id+customer_id",
                             "duplicate_assignment", f"{int(dup.sum())} 条记录存在实验ID+客户ID重复"))
    if any(i["level"] == "error" for i in issues):
        return pd.DataFrame(), issues, {}

    exp_id = str(work["experiment_id"].iloc[0])
    if work["experiment_id"].nunique() != 1:
        issues.append(_issue("error", "experiment_records", None, "experiment_id",
                             "single_experiment", "单次分组导入只支持一个实验 ID"))
        return pd.DataFrame(), issues, {}
    if experiment_meta.get("assignment_method") == "randomized" and not str(
            experiment_meta.get("assignment_evidence") or "").strip():
        issues.append(_issue("warning", "experiments", None, exp_id, "random_evidence",
                             "声明随机分组但未提供证据来源；平衡性检验不能证明实验确实随机"))

    design_prob, _ = ES.parse_assignment_probability(design_meta)
    out = pd.DataFrame()
    defaults = {
        "assignment_time": "", "exposure_time": "", "observation_window_days": str(experiment_meta.get("observation_window_days", 14)),
        "observation_end_time": "", "visit": "", "conversion": "", "spend": "",
        "outcome_observed": "0", "assignment_method": experiment_meta.get("assignment_method", "declared"),
        "assignment_probability": "", "currency": "USD", "result_version": "0",
    }
    for col, val in defaults.items():
        out[col] = work[col].astype(str) if col in work.columns else val
    for col in C.SCORING_FEATURES:
        out[col] = work[col]
    out["experiment_id"] = work["experiment_id"].astype(str).str.strip()
    out["customer_id"] = work["customer_id"].astype(str).str.strip()
    out["segment"] = work["segment"]
    if design_prob:
        out["assignment_probability"] = [design_prob.get(s, 1 / 3) for s in out["segment"]]
    out["source_batch_id"] = experiment_meta.get("source_batch_id", "")
    out["history_segment"] = ""
    out = ES.compute_outcome_status(out, design_meta)
    diag = ES.evaluate_experiment(out, design_meta)
    return out, issues, diag


def _balance_smd(df: pd.DataFrame) -> Dict[str, Any]:
    return ES._balance_smd(df)


def experiment_statistics(df: pd.DataFrame, meta: Dict[str, Any],
                          business_cutoff: Optional[str] = None) -> Dict[str, Any]:
    """实验准入、进度、诊断与统计推断统一委托 P3.8B.1 统计模块。"""
    return ES.evaluate_experiment(df, meta, business_cutoff)


def check_results(df: pd.DataFrame, existing: pd.DataFrame, meta: Dict[str, Any]) -> Tuple[pd.DataFrame, List[Dict[str, Any]], Dict[str, Any]]:
    """分批结果导入：严格状态顺序、保留提前事件但不提前判定成熟，阻止分组冲突与重复结果。"""
    for col in ("experiment_id", "customer_id"):
        if col not in df.columns or (df[col].astype(str).str.strip() == "").any():
            return pd.DataFrame(), [_issue("error", "experiment_records", None, col, "required", f"{col} 不能为空")], {}
    work = df.copy()
    key = ["experiment_id", "customer_id"]
    issues = ES.validate_results_contract(work, existing, meta)
    issues.extend(ES.validate_experiment_meta(meta))
    if any(i["level"] == "error" for i in issues):
        return pd.DataFrame(), issues, {}

    out = work[key].copy()
    for col in ["visit", "conversion", "spend", "outcome_observed", "exposure_time",
                "observation_end_time", "result_version", "assignment_method",
                "assignment_probability", "currency", "source_batch_id"]:
        out[col] = work[col].astype(str) if col in work.columns else ""
    out["observation_window_days"] = (str(meta.get("observation_window_days", 14))
                                      if "observation_window_days" not in work.columns
                                      else work["observation_window_days"].astype(str))
    for col in ["segment", "history_segment", "recency", "history", "mens", "womens",
                "zip_code", "newbie", "channel", "assignment_time"]:
        out[col] = ""
    # 批次状态计算需读取既有分组与分配时间，但不覆盖既有字段（合并时空字符串被跳过）
    if not existing.empty:
        ref_cols = [c for c in ["experiment_id", "customer_id", "assignment_time", "segment",
                                "exposure_time", "observation_end_time"] if c in existing.columns]
        ref = existing[ref_cols].drop_duplicates(key)
        out = out.merge(ref, on=key, how="left", suffixes=("", "_ref"))
        for c in ("assignment_time", "segment", "exposure_time", "observation_end_time"):
            ref_col = f"{c}_ref"
            if ref_col in out.columns:
                out[c] = out[c].astype(str).where(out[c].astype(str) != "", out[ref_col].astype(str))
                out.drop(columns=[ref_col], inplace=True)
    out = ES.compute_outcome_status(out, meta)
    n_immature = int((out["outcome_status"] == "observing").sum())
    if n_immature:
        issues.append(_issue("info", "experiment_records", None, "observation_window",
                             "immature_not_zero", f"{n_immature} 条结果尚未完成观察窗口，保持「观察中」，不按未购买处理"))
    early = int(out["early_event_before_maturity"].sum())
    if early:
        issues.append(_issue("info", "experiment_records", None, "early_event_preserved",
                             "early_event_before_maturity", f"{early} 条提前发生的访问/购买事件已保留，但不提前判定窗口成熟"))
    return out, issues, {"n_rows": int(len(out)),
                         "n_observing": n_immature,
                         "n_mature_missing": int((out["outcome_status"] == "mature_missing").sum()),
                         "n_observed": int((out["outcome_observed"] == 1).sum()),
                         "early_events_before_maturity": early}


def _align_schema(df: pd.DataFrame, schema: Dict[str, str]) -> pd.DataFrame:
    out = df[[c for c in schema.keys() if c in df.columns]].copy()
    for col, typ in schema.items():
        if col not in out.columns:
            continue
        if "DOUBLE" in typ or "INTEGER" in typ:
            out[col] = pd.to_numeric(out[col].replace("", None), errors="coerce")
        else:
            out[col] = out[col].replace("", None)
    return out


def _write_df(con, table: str, df: pd.DataFrame) -> None:
    if df.empty:
        return
    con.register("_new_df", df)
    con.execute(f'INSERT INTO "{table}" SELECT * FROM _new_df')
    con.unregister("_new_df")


def preview_import(dataset_id: str, import_type: str, payload: Any, filename: str,
                   experiment_meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """生成导入预览（在独立候选库执行，原库零改动）。"""
    if import_type not in IMPORT_TYPES:
        raise ValidationError([{"row": None, "field": "import_type",
                                "message": f"须为 {IMPORT_TYPES} 之一"}])
    d = DS.get_dataset(dataset_id)
    if d["read_only"]:
        raise ValidationError([{"row": None, "field": "dataset_id", "message": "只读历史演示数据集不可导入"}])
    if import_type == "customers" and d["dataset_type"] != "customers":
        raise ValidationError([{"row": None, "field": "import_type", "message": "客户名单仅可导入客户评分数据集"}])
    if import_type.startswith("experiment") and d["dataset_type"] not in ("experiment", "demo_copy"):
        raise ValidationError([{"row": None, "field": "import_type", "message": "实验数据仅可导入营销实验数据集"}])

    import_id = "imp_" + uuid.uuid4().hex[:12]
    df = parse_rows(payload)
    current_db = DS.resolve_db_path(dataset_id)
    with DS.connect_db(current_db, read_only=True) as con:
        tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        existing_exp = con.execute('SELECT * FROM experiment_records').df() if "experiment_records" in tables else pd.DataFrame()
        existing_cust = con.execute('SELECT * FROM customers').df() if "customers" in tables else pd.DataFrame()
        existing_meta = con.execute('SELECT * FROM experiments').df() if "experiments" in tables else pd.DataFrame()

    issues: List[Dict[str, Any]] = []
    diag: Dict[str, Any] = {}
    clean = pd.DataFrame()
    if import_type == "customers":
        clean, issues, diag = check_customer_data(df)
        dup_ids = set(existing_cust["customer_id"].astype(str)) & set(clean["customer_id"].astype(str)) if not existing_cust.empty else set()
        if dup_ids:
            issues.append(_issue("error", "customers", None, sorted(dup_ids)[0], "duplicate_customer",
                                 f"与现有客户名单重复 {len(dup_ids)} 个 customer_id"))
        if "source_batch_id" in clean.columns:
            clean["source_batch_id"] = import_id
    else:
        meta = dict(experiment_meta or {})
        issues.extend(ES.validate_experiment_meta(meta))
        if import_type == "experiment_assignment":
            clean, issues, diag = check_assignment(df, meta)
            if not clean.empty and not existing_exp.empty:
                old_keys = set(zip(existing_exp["experiment_id"].astype(str), existing_exp["customer_id"].astype(str)))
                new_keys = set(zip(clean["experiment_id"].astype(str), clean["customer_id"].astype(str)))
                overlap = old_keys & new_keys
                if overlap:
                    issues.append(_issue("error", "experiment_records", None, str(sorted(overlap)[0]),
                                         "assignment_conflict", f"{len(overlap)} 个实验客户已存在分组，禁止重复分组"))
        else:
            clean, issues, diag = check_results(df, existing_exp, meta)
            if not clean.empty and not existing_exp.empty:
                old = existing_exp.set_index(["experiment_id", "customer_id"])
                same, conflict = 0, 0
                for _, r in clean.iterrows():
                    k = (str(r["experiment_id"]), str(r["customer_id"]))
                    if k in old.index:
                        old_row = old.loc[k]
                        if float(old_row.get("outcome_observed") or 0) == 1:
                            v_new = float(pd.to_numeric(r.get("result_version"), errors="coerce") or 0)
                            v_old = float(pd.to_numeric(old_row.get("result_version"), errors="coerce") or 0)
                            if v_new <= v_old:
                                conflict += 1
                            else:
                                same += 1
                if conflict:
                    issues.append(_issue("error", "experiment_records", None, "result_version",
                                         "duplicate_result", f"{conflict} 条已观测结果重复提交且未提高 result_version；修正需显式递增版本"))
                if same:
                    issues.append(_issue("info", "experiment_records", None, "result_version",
                                         "result_correction", f"{same} 条结果修正将记录新版本"))

    hard_errors = [i for i in issues if i["level"] == "error"]
    candidate_dir = DS.DATASETS_ROOT / "_previews" / dataset_id
    candidate_dir.mkdir(parents=True, exist_ok=True)
    candidate_db = candidate_dir / f"candidate_{import_id}.duckdb"
    if candidate_db.exists():
        candidate_db.unlink()
    import shutil
    shutil.copy2(current_db, candidate_db)
    con = duckdb.connect(str(candidate_db))
    try:
        if not hard_errors and not clean.empty:
            if import_type == "customers":
                con.register("_c", clean)
                con.execute('INSERT INTO customers SELECT * FROM _c')
                con.unregister("_c")
            else:
                if import_type == "experiment_assignment":
                    exp_id = str(clean["experiment_id"].iloc[0])
                    em = dict(experiment_meta or {})
                    em.setdefault("experiment_id", exp_id)
                    em.setdefault("experiment_name", exp_id)
                    em.setdefault("assignment_method", "declared")
                    em.setdefault("assignment_evidence", "")
                    em.setdefault("observation_window_days", 14)
                    em.setdefault("business_cutoff", "")
                    em.setdefault("currency", "USD")
                    em.setdefault("cost_assumption_usd", C.DEFAULT_SEND_COST_USD)
                    em.setdefault("status", "observing")
                    probs, _ = ES.parse_assignment_probability(em)
                    if probs is None:
                        probs = ES.infer_assignment_probability(clean)
                    meta_df = pd.DataFrame([{
                        "experiment_id": exp_id, "experiment_name": em["experiment_name"],
                        "assignment_method": em["assignment_method"],
                        "assignment_evidence": em["assignment_evidence"],
                        "observation_window_days": em["observation_window_days"],
                        "business_cutoff": em["business_cutoff"], "currency": em["currency"],
                        "cost_assumption_usd": em["cost_assumption_usd"], "status": em["status"],
                        "created_at": datetime.now().isoformat(timespec="seconds"), "note": "",
                        "assignment_probability": json.dumps(probs, ensure_ascii=False) if probs else "",
                        "analysis_population_rule": "预先定义的全部分配客户（ITT）",
                        "pre_registered": "true" if probs and em["business_cutoff"] else "false",
                    }])
                    existing_cols = [r[0] for r in con.execute("DESCRIBE experiments").fetchall()]
                    meta_df = meta_df[[c for c in existing_cols if c in meta_df.columns]]
                    con.execute("DELETE FROM experiments WHERE experiment_id = ?", [exp_id])
                    con.register("_em", meta_df)
                    con.execute('INSERT INTO experiments SELECT * FROM _em')
                    con.unregister("_em")
                    _write_df(con, "experiment_records", _align_schema(clean, DS.EXPERIMENT_SCHEMA))
                else:
                    cols = [c for c in DS.EXPERIMENT_SCHEMA if c in clean.columns]
                    incoming = clean[cols].copy()
                    cur = con.execute("SELECT * FROM experiment_records").df()
                    if cur.empty:
                        merged = incoming
                    else:
                        key = ["experiment_id", "customer_id"]
                        cur = cur.set_index(key).astype(object)
                        inc = incoming.set_index(key).astype(object)
                        upd = inc.index.intersection(cur.index)
                        for k in upd:
                            old_row = cur.loc[k]
                            new_row = inc.loc[k]
                            for c in cols:
                                if c in key:
                                    continue
                                v = new_row[c]
                                if pd.isna(v) or str(v) == "":
                                    continue
                                if c in ("visit", "conversion", "spend", "outcome_observed", "result_version"):
                                    if float(pd.to_numeric(old_row.get(c), errors="coerce") or 0) > float(pd.to_numeric(v, errors="coerce") or 0):
                                        continue
                                cur.at[k, c] = v
                        keep = inc.index.difference(cur.index)
                        merged = pd.concat([cur.reset_index(), inc.loc[keep].reset_index()], ignore_index=True)
                    con.execute("DELETE FROM experiment_records")
                    final_cols = list(dict.fromkeys(list(cur.columns) + cols))
                    _write_df(con, "experiment_records", _align_schema(merged[final_cols], DS.EXPERIMENT_SCHEMA))
                    # 推进模拟业务截止时间：仅在结果导入显式提供更晚截止时间时更新实验元数据，
                    # 随版本快照一并保存，回滚即可恢复旧的观察窗口与结果状态。
                    cut = str((experiment_meta or {}).get("business_cutoff") or "").strip()
                    if cut and not clean.empty and "experiment_id" in clean.columns:
                        for eid in [str(x) for x in clean["experiment_id"].dropna().unique()]:
                            row = con.execute("SELECT business_cutoff FROM experiments WHERE experiment_id = ?", [eid]).fetchone()
                            old = str(row[0]) if row and row[0] else ""
                            if not old or cut > old:
                                con.execute("UPDATE experiments SET business_cutoff = ? WHERE experiment_id = ?", [cut, eid])
        stored = [i for i in issues if i["level"] != "info"] + [i for i in issues if i["level"] == "info"][:200]
        if stored:
            con.executemany("INSERT INTO meta_quality_issues VALUES (?,?,?,?,?,?,?)", [
                (import_id, i["level"], i["table_name"], i["row_no"] or 0, i["record_key"],
                 i["rule"], i["detail"]) for i in stored])
        con.execute("INSERT INTO meta_imports VALUES (?,?,?,?,?,?,?,?,?,?)", [
            import_id, datetime.now().isoformat(timespec="seconds"), import_type, filename,
            "preview", len(clean), 0, 0, len([i for i in hard_errors]), "候选库预览，尚未确认",
        ])
    finally:
        con.close()
    new_digest = DS.dataset_content_digest(candidate_db, d["dataset_type"])
    record = {
        "import_id": import_id, "dataset_id": dataset_id, "import_type": import_type,
        "filename": filename, "created_at": datetime.now().isoformat(timespec="seconds"),
        "base_dataset_version": d["active_version"], "base_content_digest": d["digest"],
        "candidate_content_digest": new_digest, "import_status": "preview",
        "n_rows": int(len(clean)), "n_errors": len(hard_errors),
        "issues": issues[:100], "diagnostics": diag, "candidate_db": str(candidate_db),
    }
    DS.register_import(record)
    return {k: v for k, v in record.items() if k != "candidate_db"}


def confirm_import(dataset_id: str, import_id: str) -> Dict[str, Any]:
    rec = DS.get_import(import_id)
    if rec is None:
        raise DS.DatasetConflictError("导入批次不存在，请重新生成导入预览")
    if rec["n_errors"] > 0:
        raise ValidationError([{"row": i.get("row_no"), "field": i.get("rule"),
                                "message": i.get("detail")} for i in rec["issues"] if i["level"] == "error"])
    out = DS.commit_version(dataset_id, import_id, Path(rec["candidate_db"]),
                            f"{rec['import_type']}：{rec['filename']}（{rec['n_rows']} 行）")
    return out


def cancel_import(dataset_id: str, import_id: str) -> Dict[str, Any]:
    rec = DS.get_import(import_id)
    if rec is None or rec["dataset_id"] != dataset_id:
        raise KeyError("导入批次不存在")
    return DS.update_import(import_id, import_status="cancelled")
