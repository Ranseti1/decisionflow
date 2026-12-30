"""Hillstrom 营销数据管理 API（P3.8B）：自有客户、实验分组与结果更新。"""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

import duckdb
import pandas as pd
from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from engine import config as C
from engine import custom_business as CB
from engine import datasets as DS
from engine import marketing_import as MI
from engine import marketing_scoring as MS
from engine import marketing_service as MVS
from engine import report_center as RC
from engine import reports_common as R
from engine import scenarios as SC
from engine.validation import ValidationError

router = APIRouter(prefix=f"{C.API_PREFIX}/data", tags=["hillstrom-data-management"])


def _validation_error(e: ValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": "输入校验失败", "errors": e.errors})


def _conflict_error(e: DS.DatasetConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(e)})


@router.get("/workspaces")
def workspaces():
    return {"workspaces": [{
        "workspace_id": "hillstrom", "name": "Hillstrom 营销增长工作空间",
        "active_dataset_id": DS.load_registry()["active_dataset_id"],
        "datasets": DS.list_datasets()["datasets"],
        "currency": "USD", "isolation": "与 Olist 数据与模型完全独立",
    }]}


@router.get("/context")
def context(request: Request, dataset_id: Optional[str] = None, experiment_id: Optional[str] = None):
    try:
        did = dataset_id or request.headers.get("x-hillstrom-dataset")
        return MVS.page_capabilities(did, experiment_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/datasets")
def datasets():
    return DS.list_datasets()


@router.post("/datasets")
def create_dataset(dataset_name: str = Form(...), dataset_type: str = Form(...),
                   from_dataset_id: Optional[str] = Form(None),
                   business_cutoff: Optional[str] = Form(None)):
    try:
        return {"dataset": DS.create_dataset(dataset_name, dataset_type, from_dataset_id, business_cutoff)}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/datasets/{dataset_id}/activate")
def activate(dataset_id: str):
    try:
        return DS.set_active_dataset(dataset_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/datasets/{dataset_id}/rollback")
async def rollback(dataset_id: str, payload: Dict[str, Any]):
    try:
        return DS.rollback_version(dataset_id, int(payload.get("version", 0)))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/datasets/{dataset_id}/metrics")
def metrics(dataset_id: str):
    try:
        return MVS.dataset_metrics(dataset_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/datasets/{dataset_id}/quality")
def quality(dataset_id: str):
    try:
        return MVS.dataset_quality(dataset_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/datasets/{dataset_id}/imports")
def imports(dataset_id: str):
    return {"imports": MVS.dataset_imports(dataset_id)}


@router.get("/datasets/{dataset_id}/experiments")
def experiments(dataset_id: str, experiment_id: Optional[str] = None):
    try:
        return MVS.dataset_experiments(dataset_id, experiment_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/datasets/{dataset_id}/applicability")
def applicability(dataset_id: str):
    try:
        return MVS.dataset_applicability(dataset_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/datasets/{dataset_id}/impact")
def impact(dataset_id: str, import_id: str):
    try:
        return MVS.dataset_impact(dataset_id, import_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/datasets/{dataset_id}/scoring")
async def scoring(dataset_id: str, payload: Dict[str, Any]):
    try:
        return MS.score_dataset(
            dataset_id,
            budget_share=float(payload.get("budget_share", 0.20)),
            budget_max_contacts=payload.get("budget_max_contacts"),
            gross_margin=float(payload.get("gross_margin", C.DEFAULT_GROSS_MARGIN)),
            send_cost_usd=float(payload.get("send_cost_usd", C.DEFAULT_SEND_COST_USD)),
            sort_by=str(payload.get("sort_by", "rank_score")),
        )
    except ValidationError as e:
        return _validation_error(e)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/datasets/{dataset_id}/scoring")
def latest_scoring(dataset_id: str, experiment_id: Optional[str] = None,
                   version: Optional[int] = None):
    res = MS.latest_scoring_run(dataset_id, experiment_id, version)
    return {"run": res["run"],
            "export_url": f"{C.API_PREFIX}/data/datasets/{dataset_id}/scoring/export.csv"}


@router.get("/datasets/{dataset_id}/scoring/export.csv")
def export_scoring(dataset_id: str, run_id: Optional[str] = None,
                   experiment_id: Optional[str] = None, version: Optional[int] = None):
    try:
        content = MS.export_scoring_csv(dataset_id, run_id, experiment_id, version)
    except ValidationError as e:
        return _validation_error(e)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="hillstrom_marketing_execution_list.csv"'})


@router.get("/business/{page}")
def business_page(request: Request, page: str, dataset_id: Optional[str] = None,
                  experiment_id: Optional[str] = None,
                  budget_share: float = Query(default=0.20, gt=0, le=1),
                  gross_margin: float = Query(default=C.DEFAULT_GROSS_MARGIN, ge=0, le=1),
                  send_cost_usd: float = Query(default=C.DEFAULT_SEND_COST_USD, ge=0)):
    """自有数据集业务页面统一数据视图；严格按当前数据集与能力门控返回，绝无演示库回退。"""
    did = dataset_id or request.headers.get("x-hillstrom-dataset") or DS.load_registry()["active_dataset_id"]
    try:
        return CB.custom_page(did, page, experiment_id, budget_share, gross_margin, send_cost_usd)
    except ValidationError as e:
        return JSONResponse(status_code=422, content={"detail": "当前页面能力不可用", "errors": e.errors})
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/business/uplift/score")
def business_uplift_score(request: Request, payload: Dict[str, Any]):
    did = payload.get("dataset_id") or request.headers.get("x-hillstrom-dataset") or DS.load_registry()["active_dataset_id"]
    eid = payload.get("experiment_id") or request.headers.get("x-hillstrom-experiment")
    try:
        if DS.get_dataset(did)["display_class"] == "customers":
            return MS.score_dataset(
                did, budget_share=float(payload.get("budget_share", 0.20)),
                budget_max_contacts=payload.get("budget_max_contacts"),
                gross_margin=float(payload.get("gross_margin", C.DEFAULT_GROSS_MARGIN)),
                send_cost_usd=float(payload.get("send_cost_usd", C.DEFAULT_SEND_COST_USD)),
            )
        return CB.score_experiment_features(
            did, experiment_id=eid, budget_share=float(payload.get("budget_share", 0.20)),
            gross_margin=float(payload.get("gross_margin", C.DEFAULT_GROSS_MARGIN)),
            send_cost_usd=float(payload.get("send_cost_usd", C.DEFAULT_SEND_COST_USD)),
        )
    except ValidationError as e:
        return _validation_error(e)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/business/uplift/export.csv")
def business_uplift_export(request: Request, dataset_id: Optional[str] = None,
                           experiment_id: Optional[str] = None,
                           budget_share: float = Query(default=0.20, gt=0, le=1)):
    did = dataset_id or request.headers.get("x-hillstrom-dataset") or DS.load_registry()["active_dataset_id"]
    eid = experiment_id or request.headers.get("x-hillstrom-experiment")
    try:
        d = DS.get_dataset(did)
        ver = int(d["active_version"])
        if d["display_class"] == "customers":
            content = MS.export_scoring_csv(did, version=ver)
        else:
            # 与页面预览、POST 评分共用同一实验范围与版本，确保导出名单绝不混入其他实验客户
            if MS.latest_scoring_run(did, eid, ver)["run"] is None:
                CB.score_experiment_features(did, eid, budget_share, persist=True)
            content = MS.export_scoring_csv(did, experiment_id=eid, version=ver)
    except ValidationError as e:
        return _validation_error(e)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="hillstrom_custom_execution_list.csv"'})


@router.post("/imports/preview")
async def import_preview(dataset_id: str = Form(...), import_type: str = Form(...),
                         filename: str = Form("upload.csv"),
                         experiment_meta: Optional[str] = Form(None),
                         file: UploadFile = File(...)):
    try:
        content = await file.read()
        meta = json.loads(experiment_meta) if experiment_meta else {}
        return MI.preview_import(dataset_id, import_type, content, filename or file.filename or "upload.csv", meta)
    except ValidationError as e:
        return _validation_error(e)
    except DS.DatasetConflictError as e:
        return _conflict_error(e)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/imports/confirm")
async def import_confirm(payload: Dict[str, Any]):
    try:
        return MI.confirm_import(str(payload["dataset_id"]), str(payload["import_id"]))
    except ValidationError as e:
        return _validation_error(e)
    except DS.DatasetConflictError as e:
        return _conflict_error(e)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/imports/cancel")
async def import_cancel(payload: Dict[str, Any]):
    try:
        return MI.cancel_import(str(payload["dataset_id"]), str(payload["import_id"]))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/imports/{import_id}/quarantine.csv")
def quarantine_csv(import_id: str, dataset_id: str):
    rec = DS.get_import(import_id)
    if rec is None or rec["dataset_id"] != dataset_id:
        raise HTTPException(status_code=404, detail="导入批次不存在")
    rows = [i for i in rec["issues"] if i["level"] == "error"]
    content = pd.DataFrame(rows).to_csv(index=False, encoding="utf-8-sig").encode("utf-8") if rows else "\ufeff".encode("utf-8")
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="quarantine.csv"'})


# ---------------------------------------------------------------------------
# P5 营销方案保存与同口径比较（Hillstrom 工作空间独立存储）
# ---------------------------------------------------------------------------

@router.get("/scenarios")
def hillstrom_scenarios(strategy_type: Optional[str] = None):
    return {"workspace_id": "hillstrom", "scenarios": SC.list_scenarios("hillstrom", strategy_type),
            "fields": list(SC.FIELDS)}


@router.post("/scenarios")
def hillstrom_scenario_create(payload: Dict[str, Any]):
    body = dict(payload)
    body["workspace_id"] = "hillstrom"
    try:
        return SC.create_scenario(body)
    except SC.ScenarioError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/scenarios/compare")
def hillstrom_scenario_compare(payload: Dict[str, Any]):
    try:
        return SC.compare_scenarios(list(payload.get("scenario_ids") or []), payload.get("current_context"))
    except SC.ScenarioError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/scenarios/export.csv")
def hillstrom_scenario_export(scenario_ids: Optional[str] = None):
    ids = [x.strip() for x in (scenario_ids or "").split(",") if x.strip()] or None
    return Response(content=SC.export_scenarios_csv("hillstrom", ids),
                    media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="hillstrom_scenarios.csv"'})


@router.put("/scenarios/{scenario_id}/rename")
def hillstrom_scenario_rename(scenario_id: str, payload: Dict[str, Any]):
    try:
        return SC.rename_scenario(scenario_id, payload.get("scenario_name"))
    except SC.ScenarioError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/scenarios/{scenario_id}/copy")
def hillstrom_scenario_copy(scenario_id: str, payload: Optional[Dict[str, Any]] = None):
    try:
        return SC.copy_scenario(scenario_id, (payload or {}).get("scenario_name"))
    except SC.ScenarioError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.delete("/scenarios/{scenario_id}")
def hillstrom_scenario_delete(scenario_id: str):
    try:
        return SC.delete_scenario(scenario_id)
    except SC.ScenarioError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


# ---------- P6 Hillstrom 营销报告中心（公共报告框架 + 独立业务模板） ----------

@router.get("/reports/catalog")
def hillstrom_report_catalog():
    return {
        "workspace_id": "hillstrom", "currency": "USD",
        "templates": R.REPORT_TYPES["hillstrom"],
        "recent_reports": R.list_reports("hillstrom"),
        "rules": {
            "rule_engine": "规则引擎自动撰写，不接入大模型",
            "snapshot": "生成时固化指标、结论与图表数据；旧报告不依赖当前活动数据集重算",
            "capability_gating": "历史随机实验可报告营销增量；自有客户名单仅评分与情景模拟；未成熟实验仅进度与诊断",
        },
    }


@router.get("/reports")
def hillstrom_reports_list():
    return {"workspace_id": "hillstrom", "reports": R.list_reports("hillstrom")}


@router.post("/reports/generate")
def hillstrom_report_generate(request: Request, payload: Dict[str, Any]):
    try:
        built = RC.build_hillstrom_report(
            report_type=str(payload.get("report_type") or "marketing_executive_summary"),
            dataset_id=payload.get("dataset_id") or request.headers.get("x-hillstrom-dataset"),
            experiment_id=payload.get("experiment_id"),
            report_name=payload.get("report_name"),
            scenario_ids=payload.get("scenario_ids"),
            budget_share=float(payload.get("budget_share") or 0.2),
        )
        report = R.create_report(built)
        paths = R.save_artifacts("hillstrom", report["report_id"], R.render_all(report))
        return {**report, "artifacts": paths}
    except (R.ReportError, ValueError, KeyError, TypeError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/reports/{report_id}")
def hillstrom_report_detail(report_id: str):
    try:
        return R.get_report(report_id, "hillstrom")
    except R.ReportError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/reports/{report_id}/download")
def hillstrom_report_download(report_id: str, format: str = Query("pdf", pattern="^(pdf|xlsx|csv|json)$")):
    try:
        report = R.get_report(report_id, "hillstrom")
        if format == "json":
            body = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
        else:
            body = R.load_artifact("hillstrom", report_id, format)
        media = {"pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                 "csv": "text/csv; charset=utf-8", "json": "application/json; charset=utf-8"}[format]
        return Response(content=body, media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{report_id}.{format}"'})
    except R.ReportError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/reports/{report_id}/copy")
def hillstrom_report_copy(report_id: str, payload: Optional[Dict[str, Any]] = None):
    try:
        return R.copy_report(report_id, (payload or {}).get("report_name"))
    except R.ReportError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.delete("/reports/{report_id}")
def hillstrom_report_delete(report_id: str):
    try:
        return R.delete_report(report_id)
    except R.ReportError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
