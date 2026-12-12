"""Обёртка над cianparser: валидация фильтров из формы и запуск парсинга квартир."""

from typing import Any

import cianparser

DEAL_TYPES = {"sale": "Продажа", "rent_long": "Долгосрочная аренда"}

OBJECT_TYPES = {"secondary": "Вторичка", "new": "Новостройка"}

HOUSE_MATERIAL_TYPES = {
    1: "Кирпичный",
    2: "Монолитный",
    3: "Панельный",
    4: "Блочный",
    5: "Деревянный",
    6: "Сталинский",
    7: "Щитовой",
    8: "Кирпично-монолитный",
}

SORT_OPTIONS = {
    "price_from_min_to_max": "Цена: сначала дешевле",
    "price_from_max_to_min": "Цена: сначала дороже",
    "total_meters_from_max_to_min": "Площадь: сначала больше",
    "creation_data_from_newer_to_older": "Дата: сначала новые",
    "creation_data_from_older_to_newer": "Дата: сначала старые",
}

FLAT_SHARE_OPTIONS = {1: "Только доли", 2: "Без долей"}

# Циан отдаёт не больше 54 страниц выдачи
MAX_PAGE = 54
# Каждая страница — это ~5 секунд паузы + запрос, держим HTTP-запрос в разумных рамках
MAX_PAGES_PER_REQUEST = 10

INT_SETTINGS = (
    "min_price",
    "max_price",
    "min_balconies",
    "min_house_year",
    "max_house_year",
    "min_floor",
    "max_floor",
    "min_total_floor",
    "max_total_floor",
    "metro_foot_minute",
)
BOOL_SETTINGS = ("is_by_homeowner", "have_loggia", "only_flat", "only_apartment")
MIN_MAX_PAIRS = (
    ("min_price", "max_price"),
    ("min_house_year", "max_house_year"),
    ("min_floor", "max_floor"),
    ("min_total_floor", "max_total_floor"),
)


class ParseRequestError(ValueError):
    """Некорректные параметры запроса на парсинг."""


def list_options() -> dict[str, Any]:
    """Справочники для построения формы на фронте."""
    return {
        "locations": [name for name, _ in cianparser.list_locations()],
        "metro": {
            metro: [station for station, _ in stations]
            for metro, stations in cianparser.list_metro_stations().items()
        },
        "deal_types": DEAL_TYPES,
        "object_types": OBJECT_TYPES,
        "house_material_types": HOUSE_MATERIAL_TYPES,
        "sort_options": SORT_OPTIONS,
        "flat_share_options": FLAT_SHARE_OPTIONS,
        "max_page": MAX_PAGE,
        "max_pages_per_request": MAX_PAGES_PER_REQUEST,
    }


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _to_int(name: str, value: Any) -> int:
    if isinstance(value, bool):
        raise ParseRequestError(f"Поле {name} должно быть целым числом")
    try:
        number = int(str(value).strip())
    except ValueError:
        raise ParseRequestError(f"Поле {name} должно быть целым числом") from None
    if number < 0:
        raise ParseRequestError(f"Поле {name} не может быть отрицательным")
    return number


def _to_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "on", "yes"}
    return bool(value)


def _parse_rooms(raw: Any) -> int | str | tuple[int | str, ...]:
    """'all' | 'studio' | 1..5 | список из них -> формат, который ждёт cianparser."""
    if _is_empty(raw) or raw == "all" or raw == []:
        return "all"
    items = raw if isinstance(raw, list) else [raw]
    rooms: list[int | str] = []
    for item in items:
        if item == "studio":
            rooms.append("studio")
            continue
        count = _to_int("rooms", item)
        if not 1 <= count <= 5:
            raise ParseRequestError("Количество комнат должно быть от 1 до 5 или studio")
        rooms.append(count)
    rooms = list(dict.fromkeys(rooms))  # без дублей, порядок сохраняем
    return rooms[0] if len(rooms) == 1 else tuple(rooms)


def build_parse_params(payload: dict[str, Any]) -> dict[str, Any]:
    """Превращает JSON из формы в аргументы для CianParser и get_flats."""
    if not isinstance(payload, dict):
        raise ParseRequestError("Ожидается JSON-объект")

    location = (payload.get("location") or "Москва").strip()
    if location not in {name for name, _ in cianparser.list_locations()}:
        raise ParseRequestError(f"Локация «{location}» не поддерживается cianparser")

    deal_type = payload.get("deal_type") or "sale"
    if deal_type not in DEAL_TYPES:
        raise ParseRequestError(f"Неизвестный тип сделки: {deal_type}")

    settings: dict[str, Any] = {}

    start_page = _to_int("start_page", payload.get("start_page") or 1)
    end_page = _to_int("end_page", payload.get("end_page") or start_page)
    if not 1 <= start_page <= end_page <= MAX_PAGE:
        raise ParseRequestError(f"Страницы должны быть в диапазоне 1 ≤ start ≤ end ≤ {MAX_PAGE}")
    if end_page - start_page + 1 > MAX_PAGES_PER_REQUEST:
        raise ParseRequestError(f"За один запрос можно собрать не больше {MAX_PAGES_PER_REQUEST} страниц")
    settings["start_page"] = start_page
    settings["end_page"] = end_page

    for name in INT_SETTINGS:
        if not _is_empty(payload.get(name)):
            settings[name] = _to_int(name, payload[name])

    for low, high in MIN_MAX_PAIRS:
        if low in settings and high in settings and settings[low] > settings[high]:
            raise ParseRequestError(f"{low} не может быть больше {high}")

    for name in BOOL_SETTINGS:
        if _to_bool(payload.get(name)):
            settings[name] = True
    if settings.get("only_flat") and settings.get("only_apartment"):
        raise ParseRequestError("Нельзя одновременно выбрать «без апартаментов» и «только апартаменты»")

    object_type = payload.get("object_type")
    if not _is_empty(object_type):
        if object_type not in OBJECT_TYPES:
            raise ParseRequestError(f"Неизвестный тип жилья: {object_type}")
        settings["object_type"] = object_type

    material = payload.get("house_material_type")
    if not _is_empty(material):
        material = _to_int("house_material_type", material)
        if material not in HOUSE_MATERIAL_TYPES:
            raise ParseRequestError("house_material_type должен быть от 1 до 8")
        settings["house_material_type"] = material

    flat_share = payload.get("flat_share")
    if not _is_empty(flat_share):
        flat_share = _to_int("flat_share", flat_share)
        if flat_share not in FLAT_SHARE_OPTIONS:
            raise ParseRequestError("flat_share должен быть 1 (только доли) или 2 (без долей)")
        settings["flat_share"] = flat_share

    metro = payload.get("metro")
    station = payload.get("metro_station")
    if not _is_empty(station):
        stations = cianparser.list_metro_stations()
        if _is_empty(metro) or metro not in stations:
            raise ParseRequestError("Для станции метро нужно выбрать метрополитен")
        if station not in {name for name, _ in stations[metro]}:
            raise ParseRequestError(f"Станции «{station}» нет в метрополитене «{metro}»")
        settings["metro"] = metro
        settings["metro_station"] = station

    sort_by = payload.get("sort_by")
    if not _is_empty(sort_by):
        if sort_by not in SORT_OPTIONS:
            raise ParseRequestError(f"Неизвестная сортировка: {sort_by}")
        settings["sort_by"] = sort_by

    return {
        "location": location,
        "deal_type": deal_type,
        "rooms": _parse_rooms(payload.get("rooms")),
        "with_saving_csv": _to_bool(payload.get("with_saving_csv")),
        "with_extra_data": _to_bool(payload.get("with_extra_data")),
        "additional_settings": settings,
    }


def parse_data(params: dict[str, Any]) -> list[dict[str, Any]]:
    """Запускает парсинг квартир по параметрам из build_parse_params."""
    parser = cianparser.CianParser(location=params["location"])
    return parser.get_flats(
        deal_type=params["deal_type"],
        rooms=params["rooms"],
        with_saving_csv=params["with_saving_csv"],
        with_extra_data=params["with_extra_data"],
        additional_settings=params["additional_settings"],
    )
