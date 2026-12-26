"""PostgreSQL-backed retrieval-augmented generation for apartment listings.

The source is a CSV produced by the DVC pipeline (or the tracked seed copy in
``service/rag_data``). Search uses PostgreSQL full-text search and parameterized
filters. LLM-generated text is never interpolated into SQL.
"""

import csv
import logging
import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

logger = logging.getLogger(__name__)


class RagError(RuntimeError):
    """An expected storage error that can be converted to a safe API message."""


@contextmanager
def connection(settings: Mapping[str, str]) -> Iterator[psycopg.Connection[Any]]:
    """Open a short-lived connection using Compose-style environment names."""

    try:
        with psycopg.connect(
            host=settings.get("PGHOST") or "127.0.0.1",
            port=int(settings.get("PGPORT") or 5432),
            dbname=settings.get("PGDATABASE") or "mlops",
            user=settings.get("PGUSER") or "mlops",
            password=settings.get("PGPASSWORD") or "",
            connect_timeout=5,
        ) as conn:
            yield conn
    except (psycopg.Error, OSError, ValueError) as exc:
        raise RagError("PostgreSQL RAG-хранилище недоступно.") from exc


def _read_documents(csv_path: str | Path) -> list[dict[str, Any]]:
    source = Path(csv_path)
    try:
        with source.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except OSError as exc:
        raise RagError(f"Не удалось прочитать RAG-данные: {source}") from exc
    if not rows:
        raise RagError("RAG-CSV не содержит карточек квартир.")
    documents = [_document(row) for row in rows]
    # A source workbook can contain the same physical listing more than once.
    return list({item["source_url"]: item for item in documents}.values())


def initialize(
    settings: Mapping[str, str],
    csv_path: str | Path,
    *,
    replace: bool = False,
) -> int:
    """Create the RAG schema and idempotently load apartment documents."""

    documents = _read_documents(csv_path)
    # Gunicorn starts multiple workers; serialize schema creation and loading.
    with connection(settings) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(741852963)")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS apartment_rag_documents (
                id BIGSERIAL PRIMARY KEY,
                source_url TEXT NOT NULL UNIQUE,
                address TEXT NOT NULL,
                location TEXT NOT NULL,
                street TEXT NOT NULL,
                house_number TEXT NOT NULL,
                price BIGINT NOT NULL CHECK (price > 0),
                total_meters NUMERIC(8, 2) NOT NULL CHECK (total_meters > 0),
                floor INTEGER NOT NULL CHECK (floor >= 0),
                floors_count INTEGER NOT NULL CHECK (floors_count > 0),
                rooms_count INTEGER NOT NULL CHECK (rooms_count >= 0),
                object_type TEXT NOT NULL,
                search_document tsvector NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS apartment_rag_search_idx
            ON apartment_rag_documents USING GIN (search_document)
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS apartment_rag_filters_idx
            ON apartment_rag_documents (location, rooms_count, price)
            """
        )
        if replace:
            cur.execute("TRUNCATE apartment_rag_documents RESTART IDENTITY")
        for item in documents:
            cur.execute(
                """
                INSERT INTO apartment_rag_documents (
                    source_url, address, location, street, house_number,
                    price, total_meters, floor, floors_count, rooms_count,
                    object_type, search_document
                ) VALUES (
                    %(source_url)s, %(address)s, %(location)s, %(street)s,
                    %(house_number)s, %(price)s, %(total_meters)s, %(floor)s,
                    %(floors_count)s, %(rooms_count)s, %(object_type)s,
                    to_tsvector('russian', %(search_text)s)
                    || setweight(to_tsvector('russian', %(address)s), 'A')
                    || setweight(to_tsvector('russian', %(street)s), 'A')
                )
                ON CONFLICT (source_url) DO UPDATE SET
                    address = EXCLUDED.address,
                    location = EXCLUDED.location,
                    street = EXCLUDED.street,
                    house_number = EXCLUDED.house_number,
                    price = EXCLUDED.price,
                    total_meters = EXCLUDED.total_meters,
                    floor = EXCLUDED.floor,
                    floors_count = EXCLUDED.floors_count,
                    rooms_count = EXCLUDED.rooms_count,
                    object_type = EXCLUDED.object_type,
                    search_document = EXCLUDED.search_document
                """,
                item,
            )
    logger.info("event=rag_documents_loaded count=%d", len(documents))
    return len(documents)


def _document(row: Mapping[str, str]) -> dict[str, Any]:
    """Validate and normalize one source row before inserting it."""

    try:
        price = int(row["price"])
        area = float(row["total_meters"])
        floor = int(row["floor"])
        floors_count = int(row["floors_count"])
        rooms = int(row["rooms_count"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RagError("RAG-CSV содержит некорректную карточку квартиры.") from exc
    if price <= 0 or area <= 0 or floor < 0 or floors_count <= 0 or rooms < 0:
        raise RagError("RAG-CSV содержит некорректные характеристики квартиры.")
    address = (row.get("address") or "").strip()
    url = (row.get("url") or "").strip()
    if not address or not url:
        raise RagError("RAG-CSV содержит карточку без адреса или ссылки.")
    location = (row.get("location") or "Москва").strip()
    street = (row.get("street") or address).strip()
    return {
        "source_url": url,
        "address": address,
        "location": location,
        "street": street,
        "house_number": (row.get("house_number") or "").strip(),
        "price": price,
        "total_meters": area,
        "floor": floor,
        "floors_count": floors_count,
        "rooms_count": rooms,
        "object_type": (row.get("object_type") or "flat").strip(),
        "search_text": " ".join(
            (
                location,
                street,
                f"{rooms} комнаты",
                "квартира",
                "продажа",
                "Domclick архив",
            )
        ),
    }


STOP_WORDS = frozenset(
    {
        "а", "без", "бы", "был", "была", "были", "было", "в", "во", "вот",
        "все", "вся", "да", "для", "до", "его", "ее", "если", "есть", "еще",
        "же", "за", "и", "из", "или", "им", "их", "к", "как", "когда", "ли",
        "мне", "могу", "можно", "моя", "мы", "на", "надо", "не", "нет", "ни",
        "но", "ну", "о", "об", "один", "она", "они", "от", "очень", "по", "под",
        "после", "при", "с", "со", "так", "то", "той", "тот", "ту", "ты", "у",
        "уже", "хочу", "что", "чтобы", "чему", "это", "этот", "я",
        "квадрат", "квартир", "квартира", "квартиры", "квартиру", "недвижим",
        "объявлен", "продаж", "цен", "стоимост", "стоимость", "вариант",
        "помочь", "найти", "подобрать", "пример", "другой", "другие",
        "несколько", "бюджет", "максимум", "комнат", "комнаты", "комнатной",
        "комнатную", "миллион", "миллионов", "рубл", "рублей", "рубля",
    }
)

STOP_PREFIXES = (
    "квадрат", "квартир", "недвижим", "объявлен", "продаж", "стоимост",
    "помочь", "найти", "подобрать", "бюджет", "максимум", "комнат", "миллион",
    "рубл",
)

ROOM_WORDS = {
    "студия": 0,
    "однокомнатная": 1,
    "однокомнатную": 1,
    "однокомнатные": 1,
    "одной": 1,
    "двухкомнатная": 2,
    "двухкомнатную": 2,
    "двухкомнатные": 2,
    "двух": 2,
    "трехкомнатная": 3,
    "трехкомнатную": 3,
    "трехкомнатные": 3,
    "трёхкомнатная": 3,
    "трёхкомнатную": 3,
    "трёхкомнатные": 3,
    "четырехкомнатная": 4,
    "четырехкомнатную": 4,
    "четырехкомнатные": 4,
    "четырёхкомнатная": 4,
    "четырёхкомнатную": 4,
    "четырёхкомнатные": 4,
    "пятикомнатная": 5,
    "пятикомнатную": 5,
    "пятикомнатные": 5,
}


def extract_filters(query: str) -> dict[str, Any]:
    """Extract explicit constraints from the user query, never from the LLM."""

    rooms: list[int] = []
    for match in re.finditer(r"(?i)(\d+)\s*[- ]?\s*(?:комнат\w*|комн\w*)", query):
        rooms.append(int(match.group(1)))
    for word, count in ROOM_WORDS.items():
        if re.search(rf"(?i)(?<!\w){re.escape(word)}(?!\w)", query):
            rooms.append(count)
    rooms = sorted({room for room in rooms if 0 <= room <= 5})

    number = r"(\d[\d\s]*(?:[.,]\d+)?)"
    million = r"(млн\.?|миллион\w*)"
    max_match = re.search(
        rf"(?i)(?:до|не\s+более|бюджет(?:\s+до)?|максимум)\s+{number}\s*{million}?",
        query,
    )
    max_price = None
    if max_match:
        value = float(re.sub(r"\s", "", max_match.group(1)).replace(",", "."))
        if max_match.group(2):
            value *= 1_000_000
        max_price = int(value)

    min_match = re.search(
        rf"(?i)(?:от|начиная\s+с)\s+{number}\s*(руб\w*|млн\.?|миллион\w*)?",
        query,
    )
    min_price = None
    if min_match and min_match.group(2):
        value = float(re.sub(r"\s", "", min_match.group(1)).replace(",", "."))
        if min_match.group(2).startswith(("млн", "миллион")):
            value *= 1_000_000
        min_price = int(value)

    return {
        "rooms": rooms,
        "min_price": min_price,
        "max_price": max_price,
        "moscow": bool(re.search(r"(?i)моск", query)),
    }


def search_terms(query: str) -> list[str]:
    """Build safe tsquery terms, preserving useful address and property words."""

    terms: list[str] = []
    for word in re.findall(r"(?iu)[\w-]+", query.lower()):
        word = re.sub(r"[^\w]", "", word)
        if len(word) < 3 or word.isdigit() or word in STOP_WORDS:
            continue
        if word.startswith(STOP_PREFIXES):
            continue
        terms.append(word + ":*")
    return list(dict.fromkeys(terms))[:12]


def _select_columns() -> str:
    return """
        id, source_url, address, location, street, house_number,
        price, total_meters, floor, floors_count, rooms_count, object_type,
    """


def search(
    settings: Mapping[str, str], query: str, *, limit: int = 5
) -> list[dict[str, Any]]:
    """Return relevant apartment documents for a natural-language query.

    Text search is tried first. Explicit filters provide a fallback when Russian
    morphology prevents a match. A generic request with no searchable terms gets
    a small deterministic sample; a specific request with no match stays empty.
    """

    filters = extract_filters(query)
    terms = search_terms(query)
    clauses: list[str] = []
    params: dict[str, Any] = {"limit": max(1, min(int(limit), 10))}
    if filters["moscow"]:
        clauses.append("location = %(location)s")
        params["location"] = "Москва"
    if filters["rooms"]:
        clauses.append("rooms_count = ANY(%(rooms)s)")
        params["rooms"] = filters["rooms"]
    if filters["min_price"] is not None:
        clauses.append("price >= %(min_price)s")
        params["min_price"] = filters["min_price"]
    if filters["max_price"] is not None:
        clauses.append("price <= %(max_price)s")
        params["max_price"] = filters["max_price"]

    has_explicit_filters = bool(clauses)
    filter_where = " WHERE " + " AND ".join(clauses) if clauses else ""
    text_where = filter_where
    if terms:
        # AND is intentional: unrelated words in a natural-language query should
        # not broaden the result set. The filter fallback handles morphology.
        params["query"] = " & ".join(terms)
        text_where += (" AND " if clauses else " WHERE ") + (
            "search_document @@ to_tsquery('russian', %(query)s)"
        )

    try:
        with connection(settings) as conn, conn.cursor() as cur:
            rows: list[Sequence[Any]] = []
            if terms:
                cur.execute(
                    sql.SQL(
                        """
                        SELECT {columns} ts_rank_cd(
                            search_document, to_tsquery('russian', %(query)s)
                        ) AS rank
                        FROM apartment_rag_documents {where}
                        ORDER BY rank DESC, price ASC, id ASC
                        LIMIT %(limit)s
                        """
                    ).format(
                        columns=sql.SQL(_select_columns()), where=sql.SQL(text_where)
                    ),
                    params,
                )
                rows = cur.fetchall()
            if not rows and (has_explicit_filters or not terms):
                # If morphology or a short query gives no text match, retain
                # explicit filters. With no terms at all, provide a small sample.
                cur.execute(
                    sql.SQL(
                        """
                        SELECT {columns} 0.0 AS rank
                        FROM apartment_rag_documents {where}
                        ORDER BY price ASC, id ASC
                        LIMIT %(limit)s
                        """
                    ).format(
                        columns=sql.SQL(_select_columns()), where=sql.SQL(filter_where)
                    ),
                    params,
                )
                rows = cur.fetchall()
    except RagError:
        raise
    except (psycopg.Error, TypeError, ValueError) as exc:
        raise RagError("Не удалось выполнить поиск по RAG-базе.") from exc

    return [_result(row) for row in rows]


def _result(row: Sequence[Any]) -> dict[str, Any]:
    keys = (
        "id",
        "source_url",
        "address",
        "location",
        "street",
        "house_number",
        "price",
        "total_meters",
        "floor",
        "floors_count",
        "rooms_count",
        "object_type",
        "rank",
    )
    result = dict(zip(keys, row, strict=True))
    result["total_meters"] = float(result["total_meters"])
    result["price_per_meter"] = round(result["price"] / result["total_meters"])
    result["source"] = "Domclick, архивные данные"
    return result


def count(settings: Mapping[str, str]) -> int:
    """Return document count for health checks and diagnostics."""

    try:
        with connection(settings) as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM apartment_rag_documents")
            row = cur.fetchone()
            return int(row[0]) if row else 0
    except (RagError, TypeError, ValueError) as exc:
        raise RagError("Не удалось прочитать количество RAG-документов.") from exc
