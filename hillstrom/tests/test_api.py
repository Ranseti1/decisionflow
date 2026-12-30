"""FastAPI 契约、输入校验与业务隔离测试。"""
from __future__ import annotations

import pytest

SAMPLE_CUSTOMER = {
    "customer_id": "CUST-00001",
    "recency": 6,
    "history": 158.11,
    "mens": 1,
    "womens": 0,
    "zip_code": "Surburban",
    "newbie": 0,
    "channel": "Web",
}

P = "/api/v1/hillstrom"


@pytest.mark.parametrize("path", [
    "/platform/health", "/health", "/models/metadata", "/integrity/verify",
    "/data/templates", "/data/templates/customers", "/data/templates/experiment",
    "/metrics/overview", "/customers/profile", "/customers/segments",
    "/experiments/quality", "/experiments/balance", "/experiments/effects",
    "/experiments/heterogeneity", "/uplift/validation",
    "/strategy/simulate", "/strategy/marginal", "/strategy/break-even",
])
def test_get_endpoints(client, path):
    r = client.get(P + path)
    assert r.status_code == 200, (path, r.text[:300])


def test_platform_health_namespace_and_isolation(client):
    d = client.get(P + "/platform/health").json()
    assert d["status"] == "ok"
    assert d["version"]["api_prefix"] == P
    assert d["version"]["frontend_route_prefix"] == "/hillstrom/"
    assert "Olist" in d["version"]["non_olist_isolation"]


def test_metrics_overview_contract(client):
    d = client.get(P + "/metrics/overview").json()
    assert d["data_version"]["n_rows"] == 64000
    assert d["sample_scopes"]["test"]["n"] == 12800
    assert d["group_metrics"]["No E-Mail"]["rpu_usd"] == pytest.approx(0.652789, abs=1e-6)
    assert d["holdout_20pct_dr_rpu_usd"]["B1"] == pytest.approx(1.343928, abs=1e-6)
    assert d["assumptions"]["label"] == "scenario_assumption_not_actual_cost"
    assert len(d["limitations"]) >= 4


def test_predict_single_and_batch(client):
    r = client.post(P + "/uplift/predict", json=SAMPLE_CUSTOMER)
    assert r.status_code == 200
    d = r.json()
    assert d["causal_claim_allowed"] is False
    assert d["scenario"] == "new_customer_scoring"
    assert "rank_score" in d["customer"]
    c2 = {**SAMPLE_CUSTOMER, "customer_id": "CUST-00002", "history": 350.0,
          "mens": 0, "womens": 1, "zip_code": "Urban"}
    r2 = client.post(P + "/uplift/batch", json={"customers": [SAMPLE_CUSTOMER, c2]})
    assert r2.status_code == 200
    b = r2.json()
    assert b["n_rows"] == 2 and b["run_id"].startswith("run_")
    assert [x["customer_id"] for x in b["customers"]] == sorted(
        [x["customer_id"] for x in b["customers"]],
        key=lambda cid: -next(x["rank_score"] for x in b["customers"] if x["customer_id"] == cid),
    )


def test_forbidden_fields_and_duplicate_ids(client):
    for field, value in [("spend", 10.0), ("visit", 1), ("segment", "Mens E-Mail"), ("row_id", 0)]:
        r = client.post(P + "/uplift/predict", json={**SAMPLE_CUSTOMER, field: value})
        assert r.status_code == 422, field
    r = client.post(P + "/data/validate", json={
        "dataset_type": "customers",
        "rows": [{**SAMPLE_CUSTOMER, "spend": 10.0}],
    })
    assert r.status_code == 422
    assert any(e["field"] == "spend" for e in r.json()["errors"])
    r = client.post(P + "/uplift/batch", json={"customers": [SAMPLE_CUSTOMER, SAMPLE_CUSTOMER]})
    assert r.status_code == 422


def test_data_validate_experiment(client):
    rows = [
        {"experiment_id": "EXP-TEST", "customer_id": "C1", "recency": 6, "history": 158.11,
         "mens": 1, "womens": 0, "zip_code": "Urban", "newbie": 0, "channel": "Web",
         "segment": "Mens E-Mail", "visit": 1, "conversion": 1, "spend": 120.0},
        {"experiment_id": "EXP-TEST", "customer_id": "C2", "recency": 3, "history": 350.0,
         "mens": 0, "womens": 1, "zip_code": "Suburban", "newbie": 1, "channel": "Phone",
         "segment": "No E-Mail", "visit": 0, "conversion": 0, "spend": 0.0},
    ]
    r = client.post(P + "/data/validate", json={"dataset_type": "experiment", "rows": rows})
    assert r.status_code == 200, r.text[:300]
    assert r.json()["quality"]["status"] == "validated_not_registered"


def test_strategy_rules_and_boundaries(client):
    r = client.get(P + "/strategy/simulate", params={"budget_share": 0.25})
    assert r.status_code == 422
    r = client.post(P + "/strategy/compare", json={"strategy_a": "B1", "strategy_b": "B4-A",
                                                   "budget_share": 0.20})
    assert r.status_code == 200
    assert r.json()["incremental_roi"] is None
    r = client.get(P + "/strategy/break-even", params={"strategy_a": "P1", "strategy_b": "P0",
                                                       "budget_share": 1.0})
    assert r.status_code == 200
    assert r.json()["breakeven_send_cost_usd"] == pytest.approx(0.188489, abs=1e-6)


def test_customer_segment_filters(client):
    r = client.get(P + "/customers/segments", params={
        "history_min": 2000, "recency_max": 1, "mens": 1, "womens": 0,
    })
    assert r.status_code == 200
    assert r.json()["segment"]["sparse_event_warning"] is True
    r = client.get(P + "/customers/profile", params={"channel": "Web", "split": "test"})
    assert r.status_code == 200
    assert r.json()["profile"]["n"] > 0
