"""DecisionFlow Hillstrom 营销增长业务 API。

启动：python -m uvicorn api.main:app --host 127.0.0.1 --port 8100
全部接口位于 /api/v1/hillstrom/，供 DecisionFlow 平台主线反向代理接入。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from api import data_management as DM
from api import schemas as S
from engine import analytics as A
from engine import config as C
from engine import datasets as DS
from engine import service as SVC
from engine import strategy as STRAT
from engine.validation import ValidationError

app = FastAPI(
    title="DecisionFlow · Hillstrom 营销增长与增量决策 API",
    version="1.0.0-rc.1",
    description="DecisionFlow Hillstrom v1.0.0-rc.1 内部集成候选版本；与 Olist 工作空间完全隔离。",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173",
                   "http://127.0.0.1:8100", "http://localhost:8100",
                   "http://127.0.0.1:5174", "http://localhost:5174"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

router = APIRouter(prefix=C.API_PREFIX, tags=["hillstrom"])


def _handle_validation_error(e: ValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": "输入校验失败", "errors": e.errors})


@router.get("/platform/health")
def platform_health():
    return SVC.platform_health()


@router.get("/health")
def health():
    return SVC.platform_health()


@router.get("/models/metadata")
def models_metadata():
    return SVC.models_metadata()


@router.get("/integrity/verify")
def integrity_verify():
    return SVC.integrity_report()


@router.get("/data/templates")
def data_templates():
    return SVC.data_templates()


@router.get("/data/templates/customers")
def download_customers_template():
    return FileResponse(C.TEMPLATES_DIR / "hillstrom_customers_template.csv",
                        media_type="text/csv", filename="hillstrom_customers_template.csv")


@router.get("/data/templates/experiment")
def download_experiment_template():
    return FileResponse(C.TEMPLATES_DIR / "hillstrom_experiment_template.csv",
                        media_type="text/csv", filename="hillstrom_experiment_template.csv")


@router.post("/data/validate")
def data_validate(req: S.ValidateDataRequest):
    try:
        return SVC.validate_data(req.rows, req.dataset_type)
    except ValidationError as e:
        return _handle_validation_error(e)


@router.get("/metrics/overview")
def metrics_overview():
    return A.overview()


@router.get("/customers/profile")
def customers_profile(filters: S.SegmentFilters = Depends()):
    df = A.apply_segment_filters(A.load_frame(), filters.model_dump())
    if df.empty:
        raise HTTPException(status_code=422, detail="筛选条件未匹配到任何客户")
    return {"version": SVC._version_block(), "filters": filters.model_dump(),
            "profile": A.customer_profile(df)}


@router.get("/customers/segments")
def customers_segments(filters: S.SegmentFilters = Depends()):
    df = A.apply_segment_filters(A.load_frame(), filters.model_dump())
    return {"version": SVC._version_block(), "filters": filters.model_dump(),
            "segment": A.segment_summary(df, filters.label or "自定义客群")}


@router.post("/customers/compare")
def customers_compare(req: S.CompareSegmentsRequest):
    full = A.load_frame()
    a = A.apply_segment_filters(full, req.segment_a.model_dump())
    b = full if req.segment_b is None else A.apply_segment_filters(full, req.segment_b.model_dump())
    return {
        "version": SVC._version_block(),
        "segment_a": A.segment_summary(a, req.segment_a.label or "客群 A"),
        "segment_b": A.segment_summary(b, req.segment_b.label if req.segment_b else "全量客户"),
        "note": "自定义探索性分组不直接沿用原有预注册检验结论；稀疏事件请参照提示。",
    }


@router.get("/experiments/quality")
def experiments_quality():
    return SVC.experiment_quality()


@router.get("/experiments/balance")
def experiments_balance():
    return SVC.experiment_balance()


@router.get("/experiments/effects")
def experiments_effects():
    return SVC.experiment_effects()


@router.get("/experiments/heterogeneity")
def experiments_heterogeneity():
    return SVC.experiment_heterogeneity()


@router.post("/uplift/predict")
def uplift_predict(payload: S.CustomerInput):
    try:
        return SVC.predict_single(payload.model_dump())
    except ValidationError as e:
        return _handle_validation_error(e)


@router.post("/uplift/batch")
def uplift_batch(req: S.BatchPredictRequest):
    try:
        return SVC.predict_batch([c.model_dump() for c in req.customers], req.sort_by)
    except ValidationError as e:
        return _handle_validation_error(e)


@router.get("/uplift/validation")
def uplift_validation():
    return SVC.uplift_validation()


@router.get("/strategy/simulate")
def strategy_simulate(
    budget_share: float = Query(default=C.PRIMARY_BUDGET_SHARE),
    gross_margin: float = Query(default=C.DEFAULT_GROSS_MARGIN, ge=0, le=1),
    send_cost_usd: float = Query(default=C.DEFAULT_SEND_COST_USD, ge=0),
):
    try:
        return STRAT.simulate(budget_share, gross_margin, send_cost_usd)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/strategy/compare")
def strategy_compare(req: S.StrategyCompareRequest):
    try:
        return STRAT.compare(req.strategy_a, req.strategy_b, req.budget_share,
                             req.gross_margin, req.send_cost_usd)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/strategy/investment")
def strategy_investment(req: S.InvestmentRequest):
    try:
        return STRAT.model_investment(req.strategy, req.budget_share, req.gross_margin,
                                      req.send_cost_usd, req.extra_fixed_cost_usd)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/strategy/marginal")
def strategy_marginal(
    gross_margin: float = Query(default=C.DEFAULT_GROSS_MARGIN, ge=0, le=1),
    send_cost_usd: float = Query(default=C.DEFAULT_SEND_COST_USD, ge=0),
):
    return STRAT.marginal(gross_margin, send_cost_usd)


@router.get("/strategy/break-even")
def strategy_break_even(
    strategy_a: str = Query(default="P1"),
    strategy_b: str = Query(default="P0"),
    budget_share: float = Query(default=1.0),
    gross_margin: float = Query(default=C.DEFAULT_GROSS_MARGIN, ge=0, le=1),
):
    try:
        return STRAT.break_even(strategy_a, strategy_b, budget_share, gross_margin)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


app.include_router(router)
app.include_router(DM.router)


@app.middleware("http")
async def dataset_isolation_guard(request, call_next):
    """禁止自有数据集静默读取历史演示数据库的真实统计结果。"""
    path = request.url.path
    if path.startswith(C.API_PREFIX) and not path.startswith(f"{C.API_PREFIX}/data"):
        did = request.headers.get("x-hillstrom-dataset") or request.query_params.get("dataset_id")
        if did and did != "demo":
            try:
                cls = DS.get_dataset(did)["display_class"]
            except KeyError:
                return JSONResponse(status_code=422, content={"detail": f"数据集不存在：{did}"})
            if cls != "historical_demo":
                return JSONResponse(status_code=422, content={
                    "detail": "当前为自有营销数据集，禁止静默读取 Hillstrom 历史演示库的真实结果；请访问 /data 数据集接口",
                    "dataset_id": did, "display_class": cls,
                })
    return await call_next(request)


@app.get("/")
def root():
    return {"product": "DecisionFlow · Hillstrom", "version": "1.0.0-rc.1",
            "docs": "/docs", "api_prefix": C.API_PREFIX,
            "frontend_route_prefix": "/hillstrom/"}
