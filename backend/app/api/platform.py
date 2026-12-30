"""DecisionFlow 平台级 API：工作空间注册、实时健康状态与接入状态。"""
from __future__ import annotations

from typing import Any, Dict

import httpx
from fastapi import APIRouter

from backend.app.core.config import (
    API_VERSION, BACKEND_PORT, CORS_ORIGINS, HILLSTROM_BACKEND_URL,
    HILLSTROM_HEALTH_TIMEOUT, PRODUCT_NAME, PRODUCT_SUBTITLE,
)
from backend.app.core.workspaces import REGISTRATION_FIELDS, WORKSPACES

router = APIRouter(prefix="/api/v1/platform")


def hillstrom_runtime_health() -> Dict[str, Any]:
    """实时探测 Hillstrom 业务后端，不以静态标识代替健康检查。"""
    try:
        r = httpx.get(f"{HILLSTROM_BACKEND_URL}/api/v1/hillstrom/health",
                      timeout=HILLSTROM_HEALTH_TIMEOUT)
        if r.status_code == 200:
            d = r.json()
            return {"status": "available", "backend_url": HILLSTROM_BACKEND_URL,
                    "release_version": d.get("version", {}).get("release_version"),
                    "model_version": d.get("version", {}).get("model_version"),
                    "model_sha256": d.get("version", {}).get("model_sha256"),
                    "n_rows": d.get("version", {}).get("data_version", {}).get("n_rows")}
        return {"status": "unavailable", "backend_url": HILLSTROM_BACKEND_URL,
                "reason": f"HTTP {r.status_code}"}
    except Exception as exc:
        return {"status": "unavailable", "backend_url": HILLSTROM_BACKEND_URL,
                "reason": type(exc).__name__}


@router.get("/workspaces")
def platform_workspaces() -> Dict[str, Any]:
    return {
        "platform": PRODUCT_NAME,
        "product_name": PRODUCT_SUBTITLE,
        "api_version": API_VERSION,
        "registration_fields": REGISTRATION_FIELDS,
        "workspaces": WORKSPACES,
        "note": "两个工作空间各自独立数据、模型与统计口径，共享统一入口与设计系统；禁止跨空间传递业务实体与筛选条件。",
    }


@router.get("/health")
def platform_health() -> Dict[str, Any]:
    hs = hillstrom_runtime_health()
    return {
        "status": "ok",
        "platform": PRODUCT_NAME,
        "api_version": API_VERSION,
        "backend_port": BACKEND_PORT,
        "cors_origins": CORS_ORIGINS,
        "workspaces": {"olist": "available", "hillstrom": hs["status"]},
        "workspaces_health": {"olist": "available", "hillstrom": hs},
        "namespaces": {
            "olist": "/api/v1/olist (兼容 /api/v1)",
            "hillstrom": "/api/v1/hillstrom (转发至 8100)",
        },
    }


@router.get("/hillstrom/status")
def hillstrom_status() -> Dict[str, Any]:
    w = next(x for x in WORKSPACES if x["workspace_id"] == "hillstrom")
    hs = hillstrom_runtime_health()
    return {
        "workspace_id": w["workspace_id"],
        "status": hs["status"],
        "status_label": w["status_label"] if hs["status"] == "available" else "服务不可用",
        "description": w["description"],
        "data_source": w["data_source"],
        "api_prefix": w["api_prefix"],
        "runtime": hs,
        "note": "业务数据与冻结模型保留在 Hillstrom 独立仓库（8100），平台仅做统一入口与 API 转发。",
    }
