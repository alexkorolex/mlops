"""Models that predict apartment prices.

Each model accepts a matrix of rows in ``FEATURES`` order and returns prices.
The serving registry intentionally stays small; a trained joblib model can be
selected with ``MODEL_NAME`` or ``main.py -m``.
"""

import math
from typing import Any

FEATURES = (
    "total_meters",
    "floors_count",
    "rooms_1",
    "rooms_2",
    "rooms_3",
    "first_floor",
    "last_floor",
)


def baseline_const(X):
    return [10_000_000 for _ in X]


def lin_reg(X):
    raise NotImplementedError("lin_reg ещё не обучена")


MODELS = {
    "baseline_const": baseline_const,
    "lin_reg": lin_reg,
}


def predict(model_name, X):
    return MODELS[model_name](X)


def _integer(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise TypeError("Expected an integer")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("Expected an integer")
    return int(value)


def property_features(data: object) -> list[float]:
    """Validate model features without restricting the existing API domain."""

    if not isinstance(data, dict) or isinstance(data.get("area"), bool):
        raise TypeError("Expected property parameters")
    area = float(data["area"])
    floors = _integer(data["total_floors"])
    floor = _integer(data["floor"])
    rooms = _integer(data["rooms"])
    if (
        not math.isfinite(area)
        or area <= 0
        or rooms <= 0
        or floors <= 0
        or not 1 <= floor <= floors
    ):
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
    return [features[name] for name in FEATURES]


def property_payload(data: Any) -> dict[str, Any]:
    """Build a safe valuation payload for the agent's ML tool.

    The trained dataset covers sale apartments in Moscow with 1–3 rooms and
    10–300 m². The agent must not send values outside that domain to the model.
    """

    if not isinstance(data, dict):
        raise TypeError("Expected property parameters")
    payload = {
        key: data.get(key)
        for key in ("location", "area", "rooms", "floor", "total_floors")
    }
    location = payload["location"]
    if isinstance(location, str) and location.strip().casefold() == "москва":
        payload["location"] = "Москва"
    if payload["location"] != "Москва":
        raise ValueError("Модель оценивает квартиры только в Москве.")
    try:
        if isinstance(payload["rooms"], bool):
            raise TypeError("rooms must be an integer")
        rooms = _integer(payload["rooms"])
        area = float(payload["area"])
        floors = _integer(payload["total_floors"])
        floor = _integer(payload["floor"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Проверьте характеристики квартиры.") from exc
    if rooms not in (1, 2, 3):
        raise ValueError("Модель поддерживает 1–3 комнаты.")
    if not math.isfinite(area) or not 10 <= area <= 300:
        raise ValueError("Площадь для оценки модели должна быть от 10 до 300 м².")
    if floors <= 0 or not 1 <= floor <= floors:
        raise ValueError("Этаж квартиры должен быть не выше этажности дома.")
    property_features(payload)
    payload.update(
        area=area, rooms=rooms, floor=floor, total_floors=floors
    )
    return payload
