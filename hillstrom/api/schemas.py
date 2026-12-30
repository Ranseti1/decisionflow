"""API 请求契约（Pydantic v2）。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from engine import config as C


class CustomerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_id: str = Field(..., min_length=1, max_length=64)
    recency: int = Field(..., ge=1, le=12)
    history: float = Field(..., gt=0)
    mens: int = Field(..., ge=0, le=1)
    womens: int = Field(..., ge=0, le=1)
    zip_code: str = Field(..., description="Rural / Suburban / Urban（原值 Surburban 自动规范）")
    newbie: int = Field(..., ge=0, le=1)
    channel: Literal["Web", "Phone", "Multichannel"]


class BatchPredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customers: list[CustomerInput] = Field(..., min_length=1, max_length=50000)
    sort_by: Literal["rank_score", "history_spend_usd"] = "rank_score"


class ValidateDataRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_type: Literal["customers", "experiment"]
    rows: list[dict[str, Any]] = Field(..., min_length=1, max_length=50000)


class SegmentFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    split: Literal["full", "dev", "test"] = "full"
    label: str | None = None
    history_min: float | None = None
    history_max: float | None = None
    recency_min: int | None = None
    recency_max: int | None = None
    mens: int | None = Field(default=None, ge=0, le=1)
    womens: int | None = Field(default=None, ge=0, le=1)
    newbie: int | None = Field(default=None, ge=0, le=1)
    channel: Literal["Web", "Phone", "Multichannel"] | None = None
    zip_code: str | None = None


class CompareSegmentsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    segment_a: SegmentFilters
    segment_b: SegmentFilters | None = None  # 默认与全量客户对比


class StrategyCompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy_a: str
    strategy_b: str
    budget_share: float = C.PRIMARY_BUDGET_SHARE
    gross_margin: float = Field(default=C.DEFAULT_GROSS_MARGIN, ge=0, le=1)
    send_cost_usd: float = Field(default=C.DEFAULT_SEND_COST_USD, ge=0)


class InvestmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy: str = "B4-A"
    budget_share: float = C.PRIMARY_BUDGET_SHARE
    gross_margin: float = Field(default=C.DEFAULT_GROSS_MARGIN, ge=0, le=1)
    send_cost_usd: float = Field(default=C.DEFAULT_SEND_COST_USD, ge=0)
    extra_fixed_cost_usd: float = Field(default=0.0, ge=0)
