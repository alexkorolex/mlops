"""Flask application, authenticated valuation and monitoring routes."""

import math
import os
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from secrets import compare_digest
from time import perf_counter
from typing import Any

import dotenv
import joblib
from flask import Blueprint, Flask, current_app, jsonify, render_template, request
from flask.typing import ResponseReturnValue
from flask_cors import CORS
from flask_httpauth import HTTPTokenAuth

from service import predict as prediction_models
from service.monitoring import DashboardQuery, PredictionEvent, PredictionHistory
from service.parse import (
    ParseRequestError,
    build_parse_params,
    list_options,
    parse_data,
)


def load_predictor(name: str) -> Callable[[list[list[float]]], Sequence[float]]:
    if name in prediction_models.MODELS:
        return prediction_models.MODELS[name]
    return joblib.load(name).predict


def create_app(overrides: Mapping[str, Any] | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    defaults = dotenv.dotenv_values(Path(app.root_path).parent / ".env.example")
    local = dotenv.dotenv_values(".env")
    for key in ("APP_TOKEN", "MODEL_NAME", "ORIGIN", "MONITORING_DB"):
        app.config[key] = os.environ.get(key, local.get(key) or defaults.get(key))
    app.config.update(overrides or {})
    app.config["predict"] = load_predictor(app.config["MODEL_NAME"])
    app.extensions["history"] = PredictionHistory(
        Path(app.config["MONITORING_DB"] or "instance/monitoring.sqlite3")
    )
    CORS(app, resources={r"/api/*": {"origins": app.config["ORIGIN"]}})
    app.register_blueprint(_routes())
    app.logger.info("event=app_ready model=%s", app.config["MODEL_NAME"])
    return app


def _routes() -> Blueprint:
    bp = Blueprint(
        "service",
        __name__,
        template_folder="templates",
        static_folder="static",
        static_url_path="/assets",
    )
    auth = HTTPTokenAuth(scheme="Bearer")
    auth.verify_token(verify_token)
    bp.get("/")(index)
    bp.get("/dashboard")(dashboard)
    bp.get("/api/monitoring")(auth.login_required(monitoring))
    bp.post("/api/numbers")(auth.login_required(process_numbers))
    bp.get("/api/parse/options")(parse_options)
    bp.post("/api/parse")(auth.login_required(parse_flats))
    return bp


def verify_token(token: str) -> str | None:
    expected = current_app.config["APP_TOKEN"]
    if token and expected and compare_digest(token.encode(), expected.encode()):
        return "user1"
    return None


def index() -> str:
    current_app.logger.info("Rendering index.html")
    return render_template("index.html")


def dashboard() -> str:
    return render_template("dashboard.html")


def monitoring() -> ResponseReturnValue:
    try:
        query = DashboardQuery(
            days=int(request.args.get("days", "7")),
            page=int(request.args.get("page", "1")),
        )
    except ValueError:
        return {"status": "error", "data": "Проверьте период и номер страницы."}, 400

    try:
        data = current_app.extensions["history"].snapshot(query)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("event=monitoring_read_failed")
        return {"status": "error", "data": "История временно недоступна."}, 503

    current_app.logger.info(
        "event=dashboard_loaded days=%d page=%d rows=%d",
        query.days,
        query.page,
        len(data["requests"]),
    )
    response = jsonify(status="success", data=data)
    response.cache_control.no_store = True
    return response


def _integer(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise TypeError("Expected an integer")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("Expected an integer")
    return int(value)


def prediction_row(data: object) -> list[float]:
    if not isinstance(data, dict) or isinstance(data.get("area"), bool):
        raise TypeError("Expected property parameters")
    area = float(data["area"])
    floors = _integer(data["total_floors"])
    floor = _integer(data["floor"])
    rooms = _integer(data["rooms"])
    if not math.isfinite(area) or area <= 0 or rooms <= 0 or not 1 <= floor <= floors:
        raise ValueError("Invalid property parameters")
    features = {
        "total_meters": area,
        "floors_count": floors,
        "rooms_1": rooms == 1,
        "rooms_2": rooms == 2,
        "rooms_3": rooms == 3,
        "first_floor": floor == 1,
        "last_floor": floor == floors,
    }
    return [features[name] for name in prediction_models.FEATURES]


def _predict(payload: object) -> tuple[int | str, int]:
    try:
        row = prediction_row(payload)
    except (KeyError, TypeError, ValueError, OverflowError):
        current_app.logger.warning("event=prediction_input_invalid")
        return "Проверьте параметры квартиры.", 400
    try:
        price = int(current_app.config["predict"]([row])[0])
        if not 0 < price < 2**63:
            raise ValueError("Invalid predicted price")
        return price, 200
    except NotImplementedError:
        current_app.logger.warning("event=model_unavailable")
        return "Модель ещё не обучена.", 501
    except Exception:
        current_app.logger.exception("event=prediction_failed")
        return "Не удалось рассчитать стоимость.", 500


def process_numbers() -> ResponseReturnValue:
    started = perf_counter()
    payload = request.get_json(silent=True)
    result, status = _predict(payload)
    event = PredictionEvent(
        model=current_app.config["MODEL_NAME"],
        payload=payload,
        result=result,
        status=status,
        latency_ms=(perf_counter() - started) * 1000,
    )
    current_app.extensions["history"].record(event)
    return {"status": "success" if status == 200 else "error", "data": result}, status


def parse_options() -> dict[str, Any]:
    return {"status": "success", "data": list_options()}


def parse_flats() -> ResponseReturnValue:
    payload = request.get_json(silent=True)
    try:
        params = build_parse_params(payload)
    except ParseRequestError as exc:
        return {"status": "error", "data": str(exc)}, 400

    current_app.logger.info("event=listing_search_started")
    try:
        flats = parse_data(params)
    except Exception as exc:
        current_app.logger.exception("event=listing_search_failed")
        return {"status": "error", "data": f"Ошибка парсинга: {exc}"}, 502

    current_app.logger.info("event=listing_search_finished count=%d", len(flats))
    return jsonify(
        {
            "status": "success",
            "data": {"count": len(flats), "params": params, "flats": flats},
        }
    )
