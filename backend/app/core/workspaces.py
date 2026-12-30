"""DecisionFlow 工作空间注册中心（P3.7.5 / H4 双工作空间正式集成）。

所有业务工作空间共享平台首页、基础交互组件与数据管理框架，
各自拥有独立的数据、模型、统计口径与业务规则；禁止跨空间传递业务实体与筛选条件。
"""
from typing import Any, Dict, List

WORKSPACES: List[Dict[str, Any]] = [
    {
        "workspace_id": "olist",
        "workspace_name": "Olist 电商经营工作空间",
        "short_name": "Olist",
        "tagline": "电商经营与客户体验",
        "description": "经营诊断、履约风险、客户干预、资源分配与商家治理。",
        "questions": [
            "为什么差评率升高了？",
            "哪些订单需要优先处理？",
            "客服资源如何合理分配？",
            "哪些商家值得重点调查？",
        ],
        "status": "available",
        "status_label": "可用",
        "theme_color": "#2454D7",
        "route_prefix": "/olist",
        "entry_route": "/olist/workbench",
        "api_prefix": "/api/v1/olist",
        "legacy_api_prefix": "/api/v1",
        "supported_features": [
            {"id": "workbench", "label": "工作台", "status": "available"},
            {"id": "diagnostics", "label": "经营诊断", "status": "available"},
            {"id": "orders", "label": "订单风险与客户干预", "status": "available"},
            {"id": "overdue_allocation", "label": "逾期预警与资源分配", "status": "available"},
            {"id": "sellers", "label": "商家治理", "status": "available"},
            {"id": "lab", "label": "策略实验室", "status": "available"},
            {"id": "reports", "label": "报告中心", "status": "available"},
            {"id": "data", "label": "数据管理", "status": "available"},
        ],
        "data_source": "Olist 巴西电商公开历史数据（96,470 笔有效送达订单，2016-09 ~ 2018-08）",
        "model_versions": {
            "historical_risk": "1.0.0",
            "callback_risk": "1.1.0",
            "strict_callback_risk": "1.2.0",
            "default": "v1.2",
        },
    },
    {
        "workspace_id": "hillstrom",
        "workspace_name": "Hillstrom 营销增长工作空间",
        "short_name": "Hillstrom",
        "tagline": "营销增长与增量决策",
        "description": "营销实验分析、客户增量价值识别、营销资源分配与营销策略验证。",
        "questions": [
            "营销活动真的带来了额外购买吗？",
            "哪些客户值得优先触达？",
            "有限的营销预算应该如何分配？",
            "不同触达策略预计能够产生多少增量？",
        ],
        "status": "available",
        "status_label": "已接入 · 可用",
        "theme_color": "#7C3AED",
        "route_prefix": "/hillstrom",
        "entry_route": "/hillstrom/workbench",
        "api_prefix": "/api/v1/hillstrom",
        "legacy_api_prefix": None,
        "supported_features": [
            {"id": "workbench", "label": "营销工作台", "status": "available"},
            {"id": "customers", "label": "客户分析", "status": "available"},
            {"id": "experiments", "label": "营销实验", "status": "available"},
            {"id": "uplift", "label": "客户增量预测", "status": "available"},
            {"id": "lab", "label": "营销策略实验室", "status": "available"},
        ],
        "data_source": "Hillstrom Email Marketing Dataset（64,000 条真实随机实验记录）",
        "model_versions": {
            "release": "1.0.0-rc.1",
            "frozen_model": "hillstrom_frozen_v1",
            "model_sha256": "b4b0a00ccbdd0eed15be116f02d16c008ae657a22a56465224c6ea530df026bb",
        },
    },
]

REGISTRATION_FIELDS = [
    "workspace_id", "workspace_name", "description", "status", "theme_color",
    "route_prefix", "api_prefix", "supported_features", "data_source", "model_versions",
    "questions",
]


def get_workspace(workspace_id: str):
    for w in WORKSPACES:
        if w["workspace_id"] == workspace_id:
            return w
    return None
