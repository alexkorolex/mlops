import os
from logging.config import dictConfig

import dotenv
import joblib
from flask import Blueprint, current_app, jsonify, render_template, request
from flask_httpauth import HTTPTokenAuth

from service import predict as prediction_models
from service.parse import (
    ParseRequestError,
    build_parse_params,
    list_options,
    parse_data,
)

dictConfig(
    {
        "version": 1,
        "formatters": {
            "default": {
                "format": "[%(asctime)s] %(levelname)s in %(module)s: %(message)s",
            }
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stdout",
                "formatter": "default",
            },
            "file": {
                "class": "logging.FileHandler",
                "filename": "service/flask.log",
                "formatter": "default",
            },
        },
        "root": {"level": "DEBUG", "handlers": ["console", "file"]},
    }
)

bp = Blueprint(
    "service", __name__, template_folder="templates",
    static_folder="static", static_url_path="/assets",
)


config = {
    **dotenv.dotenv_values(".env.example"),
    **{k: v for k, v in dotenv.dotenv_values(".env").items() if v is not None},
    **{
        key: os.environ[key]
        for key in ("APP_TOKEN", "MODEL_NAME", "ORIGIN")
        if key in os.environ
    },
}


CORS_ORIGIN = config.get("ORIGIN", "http://localhost:5001")


auth = HTTPTokenAuth(scheme="Bearer")
tokens = {
    config["APP_TOKEN"]: "user1",
}


@auth.verify_token
def verify_token(token):
    if token in tokens:
        return tokens[token]


# Модель по умолчанию задаётся в .env
MODEL_NAME = config.get("MODEL_NAME", "baseline_const")


def load_predictor(name):
    """Возвращает predict(X) по имени модели из predict.py или пути к .pkl."""
    if name in prediction_models.MODELS:
        return prediction_models.MODELS[name]
    return joblib.load(name).predict


# Маршрут для отображения формы
@bp.route("/")
def index() -> str:
    current_app.logger.info("Rendering index.html")
    return render_template("index.html")


# Маршрут для обработки данных формы
@bp.route("/api/numbers", methods=["POST"])
@auth.login_required
def process_numbers():

    data = request.get_json()

    current_app.logger.info(f"Requst data: {data}")
    try:
        total_meters = float(data["area"])
        floors_count = int(data["total_floors"])
        rooms_1 = int(data["rooms"]) == 1
        rooms_2 = int(data["rooms"]) == 2
        rooms_3 = int(data["rooms"]) == 3
        location = data.get("location", "Москва")
        first_floor = int(data["floor"]) == 1
        last_floor = int(data["floor"]) == floors_count
    except ValueError:
        return {"status": "error", "data": "Ошибка парсинга данных"}

    features = {
        "total_meters": total_meters,
        "floors_count": floors_count,
        "rooms_1": rooms_1,
        "rooms_2": rooms_2,
        "rooms_3": rooms_3,
        "first_floor": first_floor,
        "last_floor": last_floor,
        "location": location,
    }

    row = [features[name] for name in prediction_models.FEATURES]
    try:
        price = int(current_app.config["predict"]([row])[0])
    except NotImplementedError as exc:
        current_app.logger.error(f"Model error: {exc}")
        return {"status": "error", "data": str(exc)}, 501

    return {"status": "success", "data": price}


# Справочники для формы парсера (локации, метро, сортировки и т.д.)
@bp.route("/api/parse/options", methods=["GET"])
def parse_options():
    return {"status": "success", "data": list_options()}


# Парсинг объявлений о квартирах с Циана по фильтрам из формы
@bp.route("/api/parse", methods=["POST"])
@auth.login_required
def parse_flats():
    payload = request.get_json(silent=True)
    current_app.logger.info(f"Parse request: {payload}")

    try:
        params = build_parse_params(payload)
    except ParseRequestError as exc:
        return {"status": "error", "data": str(exc)}, 400

    current_app.logger.info(f"Parse params: {params}")
    try:
        flats = parse_data(params)
    except Exception as exc:  # сетевые ошибки, капча, изменения вёрстки Циана
        current_app.logger.exception("Parse failed")
        return {"status": "error", "data": f"Ошибка парсинга: {exc}"}, 502

    current_app.logger.info(f"Parsed {len(flats)} flats")
    return jsonify(
        {
            "status": "success",
            "data": {"count": len(flats), "params": params, "flats": flats},
        }
    )
