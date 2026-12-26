"""Flask application for valuation, RAG agent, parsing, and monitoring."""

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
from service import rag
from service.agent import (
    SEARCH_FIELDS,
    AgentError,
    ApartmentAgent,
    OllamaClient,
    ToolError,
    parse_chat_payload,
)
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
    for key in (
        "APP_TOKEN",
        "MODEL_NAME",
        "ORIGIN",
        "MONITORING_DB",
        "OLLAMA_BASE_URL",
        "OLLAMA_MODEL",
        "OLLAMA_TIMEOUT",
        "RAG_CSV_PATH",
        "RAG_INITIALIZE",
        "PGHOST",
        "PGPORT",
        "PGDATABASE",
        "PGUSER",
        "PGPASSWORD",
    ):
        app.config[key] = os.environ.get(key, local.get(key) or defaults.get(key))
    app.config.update(overrides or {})
    app.config["predict"] = load_predictor(app.config["MODEL_NAME"])
    app.extensions["history"] = PredictionHistory(
        Path(app.config["MONITORING_DB"] or "instance/monitoring.sqlite3")
    )

    def retrieve(query: str) -> list[dict[str, Any]]:
        return rag.search(app.config, query)

    app.extensions["agent"] = ApartmentAgent(
        OllamaClient(
            app.config["OLLAMA_BASE_URL"] or "http://127.0.0.1:11434",
            app.config["OLLAMA_MODEL"] or "qwen3:4b",
            float(app.config["OLLAMA_TIMEOUT"] or 180),
        ),
        {
            "estimate_apartment": estimate_apartment_tool,
            "find_apartments": find_apartments_tool,
        },
        retriever=retrieve,
    )
    if str(app.config.get("RAG_INITIALIZE", "")).lower() in {"1", "true", "yes"}:
        try:
            rag.initialize(
                app.config,
                app.config["RAG_CSV_PATH"]
                or Path(app.root_path).parent / "data/raw/flats.csv",
            )
        except rag.RagError:
            # The rest of the service remains available; agent reports RAG status.
            app.logger.exception("event=rag_initialization_failed")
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
    bp.get("/agent")(agent_page)
    bp.get("/dashboard")(dashboard)
    bp.get("/api/monitoring")(auth.login_required(monitoring))
    bp.post("/api/numbers")(auth.login_required(process_numbers))
    bp.post("/api/agent")(auth.login_required(agent_chat))
    bp.get("/api/parse/options")(parse_options)
    bp.post("/api/parse")(auth.login_required(parse_flats))
    bp.get("/api/rag/health")(auth.login_required(rag_health))
    return bp


def verify_token(token: str) -> str | None:
    expected = current_app.config["APP_TOKEN"]
    if token and expected and compare_digest(token.encode(), expected.encode()):
        return "user1"
    return None


def index() -> str:
    current_app.logger.info("Rendering index.html")
    return render_template("index.html")


def agent_page() -> str:
    return render_template("agent.html")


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


def prediction_row(data: object) -> list[float]:
    return prediction_models.property_features(data)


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


def estimate_apartment_tool(arguments: dict[str, Any]) -> dict[str, Any]:
    """Run the server-side predictor; never trust model-generated features."""

    try:
        payload = prediction_models.property_payload(arguments)
        row = prediction_models.property_features(payload)
        price = int(current_app.config["predict"]([row])[0])
        if not 0 < price < 2**63:
            raise ValueError("Invalid predicted price")
    except NotImplementedError as exc:
        raise ToolError("Обученная ML-модель пока недоступна.") from exc
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ToolError(str(exc)) from exc
    except Exception as exc:
        current_app.logger.exception("event=agent_prediction_failed")
        raise ToolError("Не удалось рассчитать стоимость квартиры.") from exc
    return {
        "price": price,
        "currency": "RUB",
        "parameters": payload,
        "source": current_app.config["MODEL_NAME"],
        "note": "Ориентировочная оценка ML-модели, не гарантия рыночной цены.",
    }


def find_apartments_tool(arguments: dict[str, Any]) -> dict[str, Any]:
    """Validate model-provided filters before calling the external parser."""

    unknown = set(arguments) - SEARCH_FIELDS - {"rooms_list"}
    if unknown:
        raise ToolError("Агент передал неподдерживаемые фильтры поиска.")
    payload = dict(arguments)
    if "rooms_list" in payload:
        rooms_list = payload.pop("rooms_list")
        if not isinstance(rooms_list, list) or not rooms_list:
            raise ToolError("rooms_list должен быть непустым списком.")
        payload["rooms"] = ",".join(str(room) for room in rooms_list)
    try:
        params = build_parse_params(payload)
        # A tool call must never write a CSV on the server.
        params["with_saving_csv"] = False
        flats = parse_data(params)
    except ParseRequestError as exc:
        raise ToolError(str(exc)) from exc
    except Exception as exc:
        current_app.logger.exception("event=agent_listing_search_failed")
        raise ToolError("Поиск актуальных объявлений временно недоступен.") from exc
    return {
        "count": len(flats),
        "source": "Циан, актуальные результаты поиска",
        "flats": flats[:10],
    }


def agent_chat() -> ResponseReturnValue:
    try:
        message, history = parse_chat_payload(request.get_json(silent=True))
        result = current_app.extensions["agent"].run(message, history)
    except AgentError as exc:
        return {"status": "error", "data": str(exc)}, exc.status
    except Exception:
        current_app.logger.exception("event=agent_request_failed")
        return {"status": "error", "data": "Не удалось обработать запрос агента."}, 500
    response = jsonify(status="success", data=result)
    response.cache_control.no_store = True
    return response


def rag_health() -> ResponseReturnValue:
    try:
        documents = rag.count(current_app.config)
    except rag.RagError:
        current_app.logger.exception("event=rag_health_failed")
        return {
            "status": "error",
            "data": "RAG-база временно недоступна.",
        }, 503
    return {"status": "success", "data": {"documents": documents}}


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
