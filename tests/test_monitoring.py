"""Contract tests for the prediction history and its authenticated API."""

from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from flask import Flask
from flask.testing import FlaskClient

from service import monitoring
from service.app import create_app, prediction_row
from service.monitoring import DashboardQuery, PredictionEvent, PredictionHistory


@pytest.fixture
def settings(tmp_path: Path) -> dict[str, object]:
    return {
        "APP_TOKEN": "test-key",
        "MODEL_NAME": "baseline_const",
        "MONITORING_DB": str(tmp_path / "history.sqlite3"),
        "TESTING": True,
    }


@pytest.fixture
def app(settings: dict[str, object]) -> Flask:
    return create_app(settings)


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def headers() -> dict[str, str]:
    return {"Authorization": "Bearer test-key"}


@pytest.fixture
def apartment() -> dict[str, object]:
    return {
        "location": "Москва",
        "area": 54.5,
        "rooms": 2,
        "floor": 1,
        "total_floors": 8,
    }


def test_feature_order(apartment: dict[str, object]) -> None:
    assert prediction_row(apartment) == [54.5, 8, False, True, False, True, False]


def test_empty_history(tmp_path: Path) -> None:
    history = PredictionHistory(tmp_path / "nested" / "test.sqlite3")
    snapshot = history.snapshot(DashboardQuery())
    assert snapshot["requests"] == []
    assert snapshot["summary"] == {
        "total": 0,
        "errors": 0,
        "avg_ms": None,
        "avg_price": None,
    }
    assert len(snapshot["daily"]) == 7


def test_period_boundary_and_averages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    history = PredictionHistory(tmp_path / "db")
    now = monitoring.moscow_now()
    start = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(monitoring, "moscow_now", lambda: start - timedelta(seconds=1))
    history.record(PredictionEvent("old", {}, 123, 200, 8))
    monkeypatch.setattr(monitoring, "moscow_now", lambda: start)
    history.record(PredictionEvent("a", {}, 10, 200, 1))
    monkeypatch.setattr(monitoring, "moscow_now", lambda: now)
    history.record(PredictionEvent("b", {}, 20, 200, 2))
    history.record(PredictionEvent("b", {}, "bad input", 400, 3))
    snapshot = history.snapshot(DashboardQuery())
    assert snapshot["summary"] == {
        "total": 3,
        "errors": 1,
        "avg_ms": 2,
        "avg_price": 15,
    }
    assert snapshot["daily"][0]["success"] == 1
    assert snapshot["daily"][1]["success"] == 0
    assert snapshot["daily"][-1]["errors"] == 1
    assert history.snapshot(DashboardQuery(days=14))["summary"]["total"] == 4


def test_pagination_is_newest_first(tmp_path: Path) -> None:
    history = PredictionHistory(tmp_path / "db")
    for price in range(1, 13):
        history.record(PredictionEvent("a", {}, price, 200, 2))
    first = history.snapshot(DashboardQuery())
    second = history.snapshot(DashboardQuery(page=2))
    assert len(first["requests"]) == 10
    assert first["requests"][0]["price"] == 12
    assert [row["price"] for row in second["requests"]] == [2, 1]
    assert first["summary"] == second["summary"]


@pytest.mark.parametrize("token", ["", "wrong"])
def test_authentication_precedes_recording(client: FlaskClient, token: str) -> None:
    unauthorized = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/monitoring", headers=unauthorized).status_code == 401
    assert client.post("/api/numbers", headers=unauthorized, json={}).status_code == 401
    assert (
        client.application.extensions["history"].snapshot(DashboardQuery())["requests"]
        == []
    )


@pytest.mark.parametrize(
    "query", ["days=0", "days=abc", "page=0", "page=999999999999999999999"]
)
def test_invalid_filters(
    client: FlaskClient, headers: dict[str, str], query: str
) -> None:
    response = client.get(f"/api/monitoring?{query}", headers=headers)
    assert response.status_code == 400
    assert response.json["status"] == "error"


def test_prediction_survives_restart(
    settings: dict[str, object],
    client: FlaskClient,
    headers: dict[str, str],
    apartment: dict[str, object],
) -> None:
    payload = {**apartment, "token": "private", "other": ["unused"]}
    response = client.post("/api/numbers", json=payload, headers=headers)
    assert response.json == {"status": "success", "data": 10_000_000}
    restarted = create_app(settings).test_client()
    report = restarted.get("/api/monitoring", headers=headers)
    assert report.cache_control.no_store
    assert b"private" not in report.data and b"test-key" not in report.data
    row = report.json["data"]["requests"][0]
    assert row["parameters"] == apartment
    assert row["model"] == "baseline_const"
    assert row["price"] == response.json["data"]
    assert row["latency_ms"] >= 0
    assert row["status"] == 200 and row["error"] is None


@pytest.mark.parametrize(
    "invalid", [{}, [], {"area": "nan"}, {"floor": 10}, {"rooms": None}]
)
def test_bad_request_is_counted(
    client: FlaskClient,
    headers: dict[str, str],
    apartment: dict[str, object],
    invalid: object,
) -> None:
    payload = (
        {**apartment, **invalid} if invalid and isinstance(invalid, dict) else invalid
    )
    response = client.post("/api/numbers", headers=headers, json=payload)
    assert response.status_code == 400
    report = client.get("/api/monitoring", headers=headers).json["data"]
    assert report["summary"]["errors"] == 1
    assert report["summary"]["avg_price"] is None
    assert report["requests"][0]["error"] == response.json["data"]


@pytest.mark.parametrize(
    "error,status", [(NotImplementedError, 501), (RuntimeError, 500)]
)
def test_model_errors(
    app: Flask,
    client: FlaskClient,
    headers: dict[str, str],
    apartment: dict[str, object],
    error: type[Exception],
    status: int,
) -> None:
    app.config["predict"] = Mock(side_effect=error("sensitive exception"))
    response = client.post("/api/numbers", json=apartment, headers=headers)
    assert response.status_code == status
    report = client.get("/api/monitoring", headers=headers)
    assert b"sensitive exception" not in response.data + report.data
    assert report.json["data"]["requests"][0]["status"] == status


def test_storage_failure_does_not_break_prediction(
    app: Flask,
    client: FlaskClient,
    tmp_path: Path,
    apartment: dict[str, object],
    headers: dict[str, str],
) -> None:
    app.extensions["history"] = PredictionHistory(tmp_path)
    assert (
        client.post("/api/numbers", headers=headers, json=apartment).status_code == 200
    )
    assert client.get("/api/monitoring", headers=headers).status_code == 503


def test_dashboard_shell_contains_no_credentials(client: FlaskClient) -> None:
    assert b'href="/dashboard"' in client.get("/").data
    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert b"test-key" not in dashboard.data
    assert b"dashboard.js" in dashboard.data
