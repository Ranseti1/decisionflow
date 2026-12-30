"""P3.8B.1 自有营销实验统计推断、结果准入与数据契约校验。

关键原则：
1. 观察窗口未成熟 ≠ 结果缺失；二者必须分开度量。
2. 提前发生的购买/访问事件可以保留，但正式分析只使用窗口成熟且结果完整的观测。
3. SRM 与协变量平衡只是质量诊断，不能单独证明随机化有效或因果结论可靠。
4. 第一版未实现预先定义的期中分析：只要仍有客户处于观察中，就不开放正式因果结论。
5. 标准误、自由度、置信区间与 p 值必须来自同一推断方法；无法计算时返回空值及原因。
"""
from __future__ import annotations

import itertools
import json
import math
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats

from . import config as C

ANALYSIS_STATES = {
    "not_started": "尚未开始",
    "observing": "观察中",
    "pending_review": "待复核",
    "ready_for_analysis": "可正式分析",
    "archived": "已归档",
}
OUTCOME_STATES = {
    "not_executed": "未执行",
    "observing": "观察中",
    "mature_missing": "已成熟但结果缺失",
    "observed_no_purchase": "已观测未购买",
    "observed_purchase": "已观测购买",
}
MATURE_STATES = ("mature_missing", "observed_no_purchase", "observed_purchase")
BINARY_FIELDS = ("visit", "conversion", "outcome_observed")
Z_95 = 1.959963984540054
SRM_ALPHA = 0.001
SMD_THRESHOLD = 0.1
MIN_ARM_OBSERVED = 10
ARMS = tuple(C.SEGMENT_TO_T.keys())


def _issue(level: str, table: str, row: Optional[int], key: Any, rule: str, detail: str) -> Dict[str, Any]:
    return {"level": level, "table_name": table, "row_no": row, "record_key": str(key)[:128],
            "rule": rule, "detail": detail[:512]}


def _to_float(v: Any) -> Optional[float]:
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _to_datetime(v: Any) -> Optional[pd.Timestamp]:
    if v is None or str(v).strip() == "":
        return None
    ts = pd.to_datetime(v, errors="coerce")
    return ts if pd.notna(ts) else None


def parse_assignment_probability(meta: Dict[str, Any]) -> Tuple[Optional[Dict[str, float]], Optional[str]]:
    """校验并解析真实实验设计分配比例；缺失时返回 None 与说明，不伪造设计证据。"""
    raw = meta.get("assignment_probability")
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except ValueError:
            return None, "assignment_probability 不是合法 JSON 对象"
    if raw is None or raw == "":
        return None, "未持久化真实实验设计分配比例"
    if not isinstance(raw, dict):
        return None, "assignment_probability 必须为按实验组索引的对象"
    out: Dict[str, float] = {}
    for arm in ARMS:
        v = _to_float(raw.get(arm))
        if v is None or v <= 0:
            return None, f"实验组 {arm} 的分配概率非法或缺失"
        out[arm] = v
    extra = set(raw.keys()) - set(ARMS)
    if extra:
        return None, f"分配概率包含非法实验组：{sorted(extra)}"
    if abs(sum(out.values()) - 1.0) > 1e-6:
        return None, f"分配概率之和为 {sum(out.values()):.6f}，不等于 1"
    return out, None


def infer_assignment_probability(df: pd.DataFrame) -> Optional[Dict[str, float]]:
    """从分组文件每行设计分配概率推断真实实验设计比例（每组须唯一且合计为 1）。"""
    if df.empty or "assignment_probability" not in df.columns or "segment" not in df.columns:
        return None
    inferred: Dict[str, float] = {}
    for arm in ARMS:
        vals = pd.to_numeric(
            df.loc[df["segment"].astype(str).str.strip() == arm, "assignment_probability"],
            errors="coerce").dropna().unique()
        if len(vals) != 1:
            return None
        inferred[arm] = float(vals[0])
    if abs(sum(inferred.values()) - 1.0) > 1e-6:
        return None
    return inferred


def resolve_business_cutoff(df: pd.DataFrame, meta: Dict[str, Any],
                            business_cutoff: Optional[str] = None) -> Optional[pd.Timestamp]:
    return (_to_datetime(business_cutoff) or _to_datetime(meta.get("business_cutoff"))
            or _to_datetime(df["business_cutoff"].iloc[0] if "business_cutoff" in df.columns and len(df) else None))


def compute_outcome_status(df: pd.DataFrame, meta: Dict[str, Any],
                           business_cutoff: Optional[str] = None) -> pd.DataFrame:
    """按固定顺序计算成熟度与结果状态，并保留提前发生的事件作为独立字段。

    顺序：分配/执行 → 观察起点与截止时间 → 窗口成熟 → 结果完整 → 是否购买。
    """
    out = df.copy()
    cutoff = resolve_business_cutoff(out, meta, business_cutoff)
    window_days = _to_float(meta.get("observation_window_days", 14))
    if window_days is None or window_days <= 0:
        window_days = 14.0
    assigned = out["assignment_time"].astype(str).str.strip() if "assignment_time" in out.columns else pd.Series("", index=out.index)
    executed = out["segment"].astype(str).str.strip() if "segment" in out.columns else pd.Series("", index=out.index)
    observed_flag = pd.to_numeric(out["outcome_observed"], errors="coerce") if "outcome_observed" in out.columns else pd.Series(np.nan, index=out.index)
    conv = pd.to_numeric(out["conversion"], errors="coerce") if "conversion" in out.columns else pd.Series(np.nan, index=out.index)
    visit = pd.to_numeric(out["visit"], errors="coerce") if "visit" in out.columns else pd.Series(np.nan, index=out.index)
    end_col = out["observation_end_time"] if "observation_end_time" in out.columns else pd.Series("", index=out.index)

    statuses: List[str] = []
    mature_flags: List[int] = []
    observed_flags: List[int] = []
    early_visit: List[int] = []
    early_purchase: List[int] = []
    before_maturity: List[int] = []
    ends: List[Any] = []

    for idx in out.index:
        a = _to_datetime(assigned.loc[idx])
        e = _to_datetime(end_col.loc[idx])
        exposure = _to_datetime(out["exposure_time"].loc[idx]) if "exposure_time" in out.columns else None
        seg = str(executed.loc[idx] or "")
        # 分配时间缺失时按可解释的统一基准回推：邮件曝光时间 > 分配时间 > 观察结束时间 - 观察窗口
        has_assignment = seg in ARMS and (a is not None or exposure is not None or e is not None)
        baseline = exposure or a or (e - pd.Timedelta(days=window_days) if e is not None else None)
        if e is None and baseline is not None:
            e = baseline + pd.Timedelta(days=window_days)
        ends.append(e.strftime("%Y-%m-%d %H:%M:%S") if e is not None else "")
        ev = int(visit.loc[idx] == 1) if pd.notna(visit.loc[idx]) else 0
        ep = int(conv.loc[idx] == 1) if pd.notna(conv.loc[idx]) else 0
        early_visit.append(ev)
        early_purchase.append(ep)
        if not has_assignment:
            statuses.append("not_executed")
            mature_flags.append(0)
            observed_flags.append(0)
            before_maturity.append(int(ev == 1 or ep == 1))
            continue
        is_mature = bool(e is not None and cutoff is not None and e <= cutoff)
        mature_flags.append(int(is_mature))
        before_maturity.append(int((ev == 1 or ep == 1) and not is_mature))
        explicit_obs = _to_float(observed_flag.loc[idx]) == 1.0
        formal_obs = int(is_mature and explicit_obs and conv.loc[idx] in (0.0, 1.0))
        observed_flags.append(formal_obs)
        if not is_mature:
            statuses.append("observing")
        elif not formal_obs:
            statuses.append("mature_missing")
        elif ep == 1:
            statuses.append("observed_purchase")
        else:
            statuses.append("observed_no_purchase")

    out["observation_end_effective"] = ends
    out["window_mature"] = mature_flags
    out["early_visit_event"] = early_visit
    out["early_purchase_event"] = early_purchase
    out["early_event_before_maturity"] = before_maturity
    out["outcome_observed"] = observed_flags
    out["outcome_status"] = statuses
    return out


def _srm_test(df: pd.DataFrame, meta: Dict[str, Any]) -> Dict[str, Any]:
    counts = df["segment"].value_counts().reindex(ARMS).fillna(0)
    probs, prob_err = parse_assignment_probability(meta)
    if probs is None:
        probs = {a: 1 / 3 for a in ARMS}
        provenance = "default_equal"
    else:
        provenance = "persisted_design"
    expected = np.array([probs[a] * len(df) for a in ARMS], dtype=float)
    if len(df) == 0 or np.any(expected <= 0):
        return {"chi2": None, "p": None, "counts": counts.astype(int).to_dict(),
                "expected_proportions": probs, "expected_counts": [round(float(x), 2) for x in expected],
                "design_provenance": provenance, "pass": False, "reason": "样本为空或预期分配无效"}
    chi2, p = stats.chisquare(counts.values.astype(float), f_exp=expected)
    passed = bool(p > SRM_ALPHA and (counts.values > 0).all())
    return {
        "chi2": round(float(chi2), 6), "p": round(float(p), 6),
        "counts": counts.astype(int).to_dict(),
        "expected_proportions": probs,
        "expected_counts": [round(float(x), 2) for x in expected],
        "design_provenance": provenance,
        "pass": passed,
        "reason": (None if passed else
                   "样本分配比例与设计要求存在显著偏离（SRM）" if p <= SRM_ALPHA else
                   "存在实验组样本量为 0，无法代表完整分组设计"),
    }


def _balance_smd(df: pd.DataFrame) -> Dict[str, Any]:
    need = ["recency", "history", "mens", "womens", "newbie", "zip_code", "channel", "segment"]
    if not set(need).issubset(df.columns):
        return {"n_features_compared": 0, "max_abs_smd": None, "n_smd_gt_0_1": 0,
                "n_separation": 0, "separation_details": [], "pass": False,
                "reason": "缺少实验前协变量与分组字段，无法进行平衡性检查"}
    num = df[["recency", "history", "mens", "womens", "newbie"]].apply(pd.to_numeric, errors="coerce")
    dummies = pd.get_dummies(df[["zip_code", "channel"]], dtype=int)
    X = pd.concat([num, dummies], axis=1)
    features = list(X.columns)
    smds: List[float] = []
    separation: List[str] = []
    n_compared = 0
    for a, b in itertools.combinations(ARMS, 2):
        xa = X.loc[df["segment"] == a].to_numpy(float)
        xb = X.loc[df["segment"] == b].to_numpy(float)
        if len(xa) < 2 or len(xb) < 2:
            continue
        va, vb = xa.var(ddof=1, axis=0), xb.var(ddof=1, axis=0)
        var = (va + vb) / 2
        diff = xa.mean(axis=0) - xb.mean(axis=0)
        for j, feat in enumerate(features):
            n_compared += 1
            if var[j] <= 1e-12:
                if abs(diff[j]) > 1e-9:
                    # 零方差但均值不同：完全分离，绝不可返回 SMD=0
                    separation.append(f"{feat}（{a} vs {b}：均值 {xa[:, j].mean():.4g} vs {xb[:, j].mean():.4g}，组内方差均为 0）")
                    continue
                smds.append(0.0)
                continue
            smds.append(abs(diff[j]) / math.sqrt(var[j]))
    max_smd = round(float(max(smds)), 4) if smds else None
    n_gt = int(sum(v > SMD_THRESHOLD for v in smds))
    ok = bool(n_compared > 0 and not separation and max_smd is not None and max_smd <= SMD_THRESHOLD)
    reason = None
    if separation:
        reason = "协变量完全分离（零方差但组间均值不同），平衡性不可可靠计算：" + "；".join(separation[:3])
    elif not n_compared:
        reason = "有效组样本不足，无法进行平衡性检查"
    elif n_gt:
        reason = f"{n_gt} 项协变量 |SMD| > {SMD_THRESHOLD}，实验前分布不平衡"
    return {"n_features_compared": n_compared, "max_abs_smd": max_smd,
            "n_smd_gt_0_1": n_gt, "n_separation": len(separation),
            "separation_details": separation[:10], "pass": ok, "reason": reason}


def _wilson_ci(k: int, n: int, z: float = Z_95) -> Tuple[float, float]:
    if n <= 0:
        return 0.0, 0.0
    p = k / n
    den = 1 + z * z / n
    center = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, center - half), min(1.0, center + half)


def _proportion_effect(tr: pd.DataFrame, ctrl: pd.DataFrame, arm: str) -> Dict[str, Any]:
    base = {"arm": arm, "metric": "conversion", "n_treatment": 0, "n_control": 0,
            "events_treatment": 0, "events_control": 0, "adjustment": "Holm-Bonferroni"}
    if "conversion" not in tr.columns or "conversion" not in ctrl.columns:
        return {**base, "ate": None, "se": None, "ci95": None, "p_raw": None,
                "method": None, "reason": "缺少 conversion 字段，无法计算转化率差异"}
    a = pd.to_numeric(tr["conversion"], errors="coerce").dropna()
    b = pd.to_numeric(ctrl["conversion"], errors="coerce").dropna()
    n1, n2 = len(a), len(b)
    k1, k2 = int((a == 1).sum()), int((b == 1).sum())
    base.update({"n_treatment": n1, "n_control": n2,
                 "events_treatment": k1, "events_control": k2})
    if n1 < 2 or n2 < 2:
        return {**base, "ate": None, "se": None, "ci95": None, "p_raw": None,
                "method": None, "reason": "各组已观测样本不足 2 人"}
    p1, p2 = k1 / n1, k2 / n2
    diff = p1 - p2
    l1, u1 = _wilson_ci(k1, n1)
    l2, u2 = _wilson_ci(k2, n2)
    ci = [diff - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2),
          diff + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)]
    if min(k1, k2, n1 - k1, n2 - k2) < 5:
        _, p = stats.fisher_exact([[k1, n1 - k1], [k2, n2 - k2]], alternative="two-sided")
        method = "Fisher 精确检验（小样本或零事件）+ Newcombe-Wilson 比例差区间"
        se = None
    else:
        pool = (k1 + k2) / (n1 + n2)
        se = math.sqrt(pool * (1 - pool) * (1 / n1 + 1 / n2)) if 0 < pool < 1 else 0.0
        if se == 0:
            p = 1.0 if abs(diff) < 1e-12 else None
            method = "两比例合并方差 z 检验（标准误为零，不可计算）"
        else:
            p = float(2 * stats.norm.sf(abs(diff / se)))
            method = "两比例合并方差 z 检验 + Newcombe-Wilson 比例差区间"
    return {**base, "ate": round(diff, 6), "se": round(se, 6) if se is not None else None,
            "ci95": [round(ci[0], 6), round(ci[1], 6)],
            "p_raw": round(float(p), 6) if p is not None else None,
            "method": method,
            "reason": None if p is not None else "标准误为零且组间比例不同（完全分离），无法进行常规比例检验"}


def _welch_effect(tr: pd.DataFrame, ctrl: pd.DataFrame, arm: str) -> Dict[str, Any]:
    base = {"arm": arm, "metric": "spend", "n_treatment": 0, "n_control": 0,
            "adjustment": "Holm-Bonferroni"}
    if "spend" not in tr.columns or "spend" not in ctrl.columns:
        return {**base, "ate": None, "se": None, "ci95": None, "p_raw": None,
                "df": None, "method": None, "reason": "缺少 spend 字段，无法计算消费金额差异"}
    a = pd.to_numeric(tr["spend"], errors="coerce").dropna().to_numpy(float)
    b = pd.to_numeric(ctrl["spend"], errors="coerce").dropna().to_numpy(float)
    n1, n2 = len(a), len(b)
    base.update({"n_treatment": n1, "n_control": n2})
    if n1 < 2 or n2 < 2:
        return {**base, "ate": None, "se": None, "ci95": None, "p_raw": None,
                "df": None, "method": None, "reason": "各组已观测样本不足 2 人"}
    m1, m2 = float(a.mean()), float(b.mean())
    v1, v2 = float(a.var(ddof=1)), float(b.var(ddof=1))
    diff = m1 - m2
    c1, c2 = v1 / n1, v2 / n2
    se = math.sqrt(c1 + c2)
    if se <= 1e-12:
        if abs(diff) > 1e-9:
            return {**base, "ate": round(diff, 6), "se": 0.0, "ci95": None, "p_raw": None,
                    "df": None, "method": "Welch t 检验（不可计算）",
                    "reason": "标准误为零且组间均值不同（完全分离），不得返回 p=1"}
        return {**base, "ate": 0.0, "se": 0.0, "ci95": [0.0, 0.0], "p_raw": 1.0,
                "df": None, "method": "Welch t 检验（两组均值与方差均相同）", "reason": None}
    denom = (c1 ** 2) / (n1 - 1) + (c2 ** 2) / (n2 - 1)
    df_w = (se ** 4) / denom if denom > 0 else float(n1 + n2 - 2)
    tcrit = float(stats.t.ppf(0.975, df_w))
    t = diff / se
    p = float(2 * stats.t.sf(abs(t), df_w))
    return {**base, "ate": round(diff, 6), "se": round(se, 6), "df": round(df_w, 4),
            "ci95": [round(diff - tcrit * se, 6), round(diff + tcrit * se, 6)],
            "p_raw": round(p, 6), "method": "Welch t 检验（SE、自由度、CI 与 p 同源）",
            "reason": None}


def _holm_adjust(effects: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    computable = [(i, e["p_raw"]) for i, e in enumerate(effects) if e.get("p_raw") is not None]
    m = len(computable)
    running = 0.0
    for rank, (idx, p) in enumerate(sorted(computable, key=lambda x: x[1]), start=1):
        running = max(running, min(1.0, (m - rank + 1) * p))
        effects[idx]["p_adjusted"] = round(running, 6)
    for e in effects:
        e.setdefault("p_adjusted", None)
        e["significant_after_adjustment"] = (e["p_adjusted"] is not None and e["p_adjusted"] < 0.05)
    return effects


def evaluate_experiment(df: pd.DataFrame, meta: Dict[str, Any],
                        business_cutoff: Optional[str] = None) -> Dict[str, Any]:
    """计算实验进度、描述性统计、统计诊断与正式因果解释准入。"""
    exp_id = meta.get("experiment_id")
    if df is None or df.empty:
        return {"experiment_id": exp_id, "n_rows": 0, "analysis_state": "not_started",
                "analysis_state_label": ANALYSIS_STATES["not_started"],
                "causal_claim_allowed": False, "status": "not_started",
                "n_assigned": 0, "n_not_executed": 0, "n_observing": 0, "n_mature": 0,
                "n_observed": 0, "n_mature_missing": 0, "maturity_rate": None,
                "mature_observability_rate": None, "mature_missing_rate": None,
                "causal_note": "尚未导入实验分组，不开放正式因果解释。"}
    d = compute_outcome_status(df, meta, business_cutoff)
    n_assigned = int(len(d))
    n_not_executed = int((d["outcome_status"] == "not_executed").sum())
    n_observing = int((d["outcome_status"] == "observing").sum())
    n_mature = int(d["outcome_status"].isin(MATURE_STATES).sum())
    n_observed = int((d["outcome_observed"] == 1).sum())
    n_mature_missing = int((d["outcome_status"] == "mature_missing").sum())
    maturity_rate = round(n_mature / n_assigned, 4) if n_assigned else None
    observability = round(n_observed / n_mature, 4) if n_mature else None
    mature_missing = round(n_mature_missing / n_mature, 4) if n_mature else None

    status_counts = d["outcome_status"].value_counts().to_dict()
    srm = _srm_test(d, meta)
    balance = _balance_smd(d)
    observed = d[d["outcome_observed"] == 1]
    group_rows = []
    for seg in ARMS:
        sub = d[d["segment"] == seg]
        sub_mature = sub[sub["outcome_status"].isin(MATURE_STATES)]
        sub_obs = observed[observed["segment"] == seg]
        group_rows.append({
            "segment": seg, "n_assigned": int(len(sub)),
            "n_not_executed": int((sub["outcome_status"] == "not_executed").sum()),
            "n_observing": int((sub["outcome_status"] == "observing").sum()),
            "n_mature": int(len(sub_mature)),
            "n_observed": int(len(sub_obs)),
            "n_mature_missing": int((sub["outcome_status"] == "mature_missing").sum()),
            "maturity_rate": round(len(sub_mature) / len(sub), 4) if len(sub) else None,
            "mature_observability_rate": round(len(sub_obs) / len(sub_mature), 4) if len(sub_mature) else None,
            "mature_missing_rate": round(int((sub["outcome_status"] == "mature_missing").sum()) / len(sub_mature), 4) if len(sub_mature) else None,
            "early_purchase_events": int(sub["early_purchase_event"].sum()),
            "early_event_before_maturity": int(sub["early_event_before_maturity"].sum()),
            "visit_rate": round(float(pd.to_numeric(sub_obs["visit"], errors="coerce").mean()), 4) if len(sub_obs) else None,
            "conversion_rate": round(float(pd.to_numeric(sub_obs["conversion"], errors="coerce").mean()), 4) if len(sub_obs) else None,
            "rpu_usd": round(float(pd.to_numeric(sub_obs["spend"], errors="coerce").mean()), 4) if len(sub_obs) else None,
        })

    ctrl = observed[observed["segment"] == "No E-Mail"]
    effects: List[Dict[str, Any]] = []
    for arm in ARMS[1:]:
        tr = observed[observed["segment"] == arm]
        effects.append(_proportion_effect(tr, ctrl, arm))
        effects.append(_welch_effect(tr, ctrl, arm))
    _holm_adjust(effects)

    probs, prob_err = parse_assignment_probability(meta)
    evidence = str(meta.get("assignment_evidence") or "").strip()
    randomized = meta.get("assignment_method") == "randomized" and bool(evidence)
    cutoff = resolve_business_cutoff(d, meta)
    window = _to_float(meta.get("observation_window_days"))
    design_checks = {
        "randomization_evidence": {"declared_randomized": meta.get("assignment_method") == "randomized",
                                   "evidence": evidence, "pass": randomized,
                                   "note": None if randomized else "声明随机分组但缺少可信证据来源；SRM 与平衡性通过不能证明随机化有效"},
        "predefined_cutoff": {"value": cutoff.strftime("%Y-%m-%d %H:%M:%S") if cutoff is not None else None,
                              "pass": cutoff is not None, "reason": None if cutoff is not None else "缺少预先确定的业务截止时间"},
        "observation_window": {"days": window, "pass": window is not None and window > 0,
                               "reason": None if window and window > 0 else "缺少合法的观察窗口天数"},
        "assignment_probability": {"value": probs, "pass": probs is not None,
                                   "reason": prob_err},
        "control_exposure_baseline": "对照组无邮件曝光时间时采用统一分配时间作为观察起点",
        "analysis_population": "预先定义的全部分配客户（ITT），禁止按结果事后筛除观察中客户",
    }
    blocking: List[str] = []
    if not randomized:
        blocking.append(design_checks["randomization_evidence"]["note"])
    if not design_checks["predefined_cutoff"]["pass"]:
        blocking.append(design_checks["predefined_cutoff"]["reason"])
    if not design_checks["assignment_probability"]["pass"]:
        blocking.append(design_checks["assignment_probability"]["reason"])
    if not design_checks["observation_window"]["pass"]:
        blocking.append(design_checks["observation_window"]["reason"])
    if not srm["pass"]:
        blocking.append(srm["reason"])
    if not balance["pass"]:
        blocking.append(balance["reason"])
    if n_mature_missing > 0:
        blocking.append(f"成熟客户结果缺失 {n_mature_missing} 人，需排查数据采集流程")
    group_missing = [g["mature_missing_rate"] for g in group_rows if g["mature_missing_rate"] is not None]
    if group_missing and max(group_missing) - min(group_missing) > 0.01:
        blocking.append("成熟客户结果缺失率存在组间差异，可能存在差异性缺失")
    for g in group_rows:
        if 0 < g["n_assigned"] < MIN_ARM_OBSERVED:
            blocking.append(f"实验组 {g['segment']} 分配样本仅 {g['n_assigned']} 人，低于最小样本门槛 {MIN_ARM_OBSERVED}")
        if g["n_observed"] < MIN_ARM_OBSERVED:
            blocking.append(f"实验组 {g['segment']} 已观测样本仅 {g['n_observed']} 人，低于最小样本门槛 {MIN_ARM_OBSERVED}")
    if any(e.get("reason") for e in effects):
        blocking.append("存在不可计算的统计推断，需检查零方差或样本不足问题")
    if str(meta.get("status") or "").lower() == "archived":
        state = "archived"
    elif n_assigned == 0 or n_not_executed == n_assigned:
        state = "not_started"
    elif n_observing > 0 or n_not_executed > 0:
        state = "observing"
    elif blocking:
        state = "pending_review"
    else:
        state = "ready_for_analysis"
    causal_allowed = state == "ready_for_analysis"

    if state == "observing":
        _pct_text = lambda v: "—" if v is None else f"{v:.2%}"
        causal_note = (f"观察中：已完成观察 {n_mature}/{n_assigned}，"
                       f"观察窗口成熟率 {_pct_text(maturity_rate)}，成熟客户结果可观测率 {_pct_text(observability)}，"
                       f"成熟客户结果缺失率 {_pct_text(mature_missing)}。当前结果仅供实验进度监控与描述性组间差异，"
                       "不开放正式因果结论与营销扩量建议。")
    elif state == "pending_review":
        causal_note = "待复核：观察窗口已结束但存在随机化证据、分组质量、结果缺失或推断条件问题，暂不开放正式因果结论：" + "；".join(blocking[:4])
    elif state == "ready_for_analysis":
        causal_note = "可正式分析：满足预先定义的随机分配证据、SRM、协变量平衡、观察窗口成熟与结果完整条件，可给出对应适用范围的正式实验效果。"
    elif state == "archived":
        causal_note = "实验已归档，仅供历史查询，不开放新的因果解释。"
    else:
        causal_note = "尚未开始或尚未导入实验分组，不开放正式因果解释。"

    for e in effects:
        e["interpretation"] = ("正式实验效果（多重比较校正后需结合适用范围解释）" if causal_allowed
                               else "描述性差异 / 探索性估计（观察中或待复核，禁止正式因果解释）")

    return {
        "experiment_id": exp_id, "n_rows": n_assigned, "status": state,
        "analysis_state": state, "analysis_state_label": ANALYSIS_STATES[state],
        "n_assigned": n_assigned, "n_not_executed": n_not_executed,
        "n_observing": n_observing, "n_mature": n_mature,
        "n_observed": n_observed, "n_mature_missing": n_mature_missing,
        "maturity_rate": maturity_rate,
        "mature_observability_rate": observability,
        "mature_missing_rate": mature_missing,
        "completion_progress": maturity_rate,
        "outcome_status_counts": status_counts,
        "missing_rate_note": "已拆分观察窗口成熟率、成熟客户结果可观测率与成熟客户结果缺失率；观察中客户不计入结果缺失",
        "srm": srm, "balance": balance, "group_metrics": group_rows,
        "effects": effects,
        "multiple_comparison": {"family": "2 处理组 × 2 终点 = 4 项",
                                "method": "Holm-Bonferroni", "alpha": 0.05},
        "design_checks": design_checks,
        "blocking_reasons": blocking,
        "causal_claim_allowed": causal_allowed,
        "causal_note": causal_note,
        "interpretation_level": "formal" if causal_allowed else "descriptive",
        "assignment_method": meta.get("assignment_method", "declared"),
        "assignment_evidence": evidence,
        "currency": "USD",
        "cost_assumption_usd": meta.get("cost_assumption_usd", C.DEFAULT_SEND_COST_USD),
        "observation_window_days": window,
        "business_cutoff": cutoff.strftime("%Y-%m-%d %H:%M:%S") if cutoff is not None else None,
    }


def validate_experiment_meta(meta: Dict[str, Any]) -> List[Dict[str, Any]]:
    """实验设计元数据校验（分配概率、时间基准、观察窗口）。"""
    issues: List[Dict[str, Any]] = []
    probs, err = parse_assignment_probability(meta)
    if err:
        issues.append(_issue("warning", "experiments", None, "assignment_probability",
                             "design_probability", err))
    w = _to_float(meta.get("observation_window_days"))
    if w is None or w <= 0:
        issues.append(_issue("warning", "experiments", None, "observation_window_days",
                             "negative_window", "观察窗口缺失或为负数，正式分析将使用不可靠的成熟度判断"))
    cutoff = _to_datetime(meta.get("business_cutoff"))
    if cutoff is None:
        issues.append(_issue("warning", "experiments", None, "business_cutoff",
                             "predefined_cutoff", "未预先指定业务截止时间，无法确认观察窗口是否全部成熟"))
    if meta.get("assignment_method") == "randomized" and not str(meta.get("assignment_evidence") or "").strip():
        issues.append(_issue("warning", "experiments", None, "assignment_evidence",
                             "random_evidence", "声明随机分组但未提供证据来源；平衡性检验不能证明实验确实随机"))
    return issues


def validate_assignment_contract(df: pd.DataFrame, meta: Dict[str, Any]) -> List[Dict[str, Any]]:
    """实验分组数据契约校验：标识、分组、时间顺序、窗口、分配概率等。"""
    issues: List[Dict[str, Any]] = []
    probabilities, err = parse_assignment_probability(meta)
    if err:
        issues.append(_issue("warning", "experiments", None, "assignment_probability", "design_probability", err))
    window = _to_float(meta.get("observation_window_days"))
    if window is not None and window <= 0:
        issues.append(_issue("error", "experiment_records", None, "observation_window_days",
                             "negative_window", "观察窗口天数必须为正数"))
    for idx, r in df.iterrows():
        row = int(idx) + 2
        cid = str(r.get("customer_id", "")).strip()
        eid = str(r.get("experiment_id", "")).strip()
        seg = str(r.get("segment", "")).strip()
        if not cid or not eid:
            issues.append(_issue("error", "experiment_records", row, cid or eid, "identifier_required",
                                 "experiment_id 与 customer_id 均不能为空"))
        if seg not in ARMS:
            issues.append(_issue("error", "experiment_records", row, cid, "segment_enum", f"非法实验分组：{seg}"))
        if meta.get("experiment_id") and eid and eid != str(meta["experiment_id"]):
            issues.append(_issue("error", "experiment_records", row, cid, "experiment_id_mismatch",
                                 f"实验 ID 不一致：{eid} ≠ {meta['experiment_id']}"))
        a = _to_datetime(r.get("assignment_time"))
        e = _to_datetime(r.get("exposure_time"))
        end = _to_datetime(r.get("observation_end_time"))
        if a and e and e < a:
            issues.append(_issue("error", "experiment_records", row, cid, "time_order",
                                 "邮件曝光时间早于分配时间"))
        if a and end and end <= a:
            issues.append(_issue("error", "experiment_records", row, cid, "negative_window",
                                 "观察结束时间不晚于分配时间"))
        if e and end and end <= e:
            issues.append(_issue("error", "experiment_records", row, cid, "negative_window",
                                 "观察结束时间不晚于曝光时间"))
        w = _to_float(r.get("observation_window_days"))
        if w is not None and w <= 0:
            issues.append(_issue("error", "experiment_records", row, cid, "negative_window",
                                 f"观察窗口天数非法：{w}"))
        p = _to_float(r.get("assignment_probability"))
        if p is not None and (p <= 0 or p > 1):
            issues.append(_issue("error", "experiment_records", row, cid, "assignment_probability",
                                 f"分配概率非法：{p}"))
        if probabilities and seg in probabilities and p is not None and abs(p - probabilities[seg]) > 0.02:
            issues.append(_issue("warning", "experiment_records", row, cid, "assignment_probability",
                                 f"行内分配概率 {p} 与设计概率 {probabilities[seg]} 不一致"))
    no_exposure = sum(1 for _, r in df.iterrows()
                      if str(r.get("segment", "")).strip() == "No E-Mail"
                      and _to_datetime(r.get("exposure_time")) is None)
    if no_exposure:
        issues.append(_issue("info", "experiment_records", None, "control_baseline", "control_no_exposure",
                             f"对照组 {no_exposure} 人无邮件曝光时间，采用统一分配时间作为观察起点基准"))
    return issues


def validate_results_contract(df: pd.DataFrame, existing: pd.DataFrame,
                              meta: Dict[str, Any]) -> List[Dict[str, Any]]:
    """结果更新契约校验：关联、分组冲突、时间、二元字段、金额、成熟结果为空。"""
    issues: List[Dict[str, Any]] = []
    key = ["experiment_id", "customer_id"]
    idx = existing.set_index(key) if not existing.empty else None
    cutoff = resolve_business_cutoff(df, meta)
    for i, r in df.iterrows():
        row = int(i) + 2
        cid = str(r.get("customer_id", "")).strip()
        eid = str(r.get("experiment_id", "")).strip()
        if idx is None or (eid, cid) not in idx.index:
            issues.append(_issue("error", "experiment_records", row, cid, "unmatched_result",
                                 "结果记录无法关联既有实验分组"))
            continue
        if meta.get("experiment_id") and eid != str(meta["experiment_id"]):
            issues.append(_issue("error", "experiment_records", row, cid, "experiment_id_mismatch",
                                 f"实验 ID 与当前选定实验不一致：{eid} ≠ {meta['experiment_id']}"))
        if "segment" in r.index and str(r.get("segment", "")).strip():
            if str(r.get("segment", "")).strip() != str(idx.loc[(eid, cid), "segment"]):
                issues.append(_issue("error", "experiment_records", row, cid, "assignment_conflict",
                                     "结果与既有实验分组冲突"))
        for field in BINARY_FIELDS:
            if field in r.index and str(r.get(field, "")).strip() != "":
                v = _to_float(r[field])
                if v not in (0.0, 1.0):
                    issues.append(_issue("error", "experiment_records", row, cid, "binary_field",
                                         f"二元字段 {field} 非法：{r[field]}"))
        spend = _to_float(r.get("spend"))
        if spend is not None and spend < 0:
            issues.append(_issue("error", "experiment_records", row, cid, "negative_amount",
                                 f"消费金额不能为负：{spend}"))
        conv = _to_float(r.get("conversion"))
        if conv == 0.0 and spend is not None and spend > 0:
            issues.append(_issue("error", "experiment_records", row, cid, "no_purchase_with_spend",
                                 f"未购买但消费金额为 {spend} USD"))
        a = _to_datetime(r.get("assignment_time")) or (_to_datetime(idx.loc[(eid, cid), "assignment_time"]) if idx is not None else None)
        end = _to_datetime(r.get("observation_end_time"))
        if a and end and end <= a:
            issues.append(_issue("error", "experiment_records", row, cid, "negative_window",
                                 "观察结束时间不晚于分配时间"))
        if cutoff and end is not None and end <= cutoff and _to_float(r.get("outcome_observed")) != 1.0:
            issues.append(_issue("warning", "experiment_records", row, cid, "mature_result_empty",
                                 "观察窗口已成熟但结果为空，正式分析准入将被阻断"))
    return issues
