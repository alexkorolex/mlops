"""SQLite history and dashboard aggregates for authenticated predictions."""

import json
import logging
import math
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from typing import Any


def moscow_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=3)))


@dataclass(frozen=True)
class PredictionEvent:
    model: str
    payload: object
    result: int | str
    status: int
    latency_ms: float

    def _parameters(self) -> str:
        """Keep only the form fields, including partial input on validation errors."""
        source = self.payload if isinstance(self.payload, dict) else {}
        fields: dict[str, str | float | int] = {}
        for key in ("location", "rooms", "area", "floor", "total_floors"):
            value = source.get(key)
            if isinstance(value, str):
                fields[key] = value[:80]
            elif (isinstance(value, float) and math.isfinite(value)) or (
                type(value) is int and value.bit_length() <= 63
            ):
                fields[key] = value
        return json.dumps(fields, allow_nan=False)

    def values(self) -> tuple[object, ...]:
        return (
            moscow_now().isoformat(timespec="milliseconds"),
            Path(self.model).name,
            self._parameters(),
            self.status,
            self.result if self.status == 200 else None,
            self.result if self.status != 200 else None,
            round(self.latency_ms, 3),
        )


@dataclass(frozen=True)
class DashboardQuery:
    days: int = 7
    page: int = 1

    def __post_init__(self) -> None:
        if self.days not in (7, 14, 30) or not 1 <= self.page <= 1_000_000:
            raise ValueError("Invalid dashboard period or page")

    @property
    def page_size(self) -> int:
        return 10

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    def dates(self) -> list[str]:
        today = moscow_now().date()
        start = today - timedelta(days=self.days - 1)
        return [(start + timedelta(days=i)).isoformat() for i in range(self.days)]


class PredictionHistory:
    """One short-lived connection per operation, shared file across workers."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._logger = logging.getLogger(__name__)
        self._ready = False
        self._initialization = Lock()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if not self._ready:
            self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            if not self._ready:
                with self._initialization:
                    if not self._ready:
                        self._initialize(db)
            with db:
                yield db

    def _initialize(self, db: sqlite3.Connection) -> None:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS predictions (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                model TEXT NOT NULL,
                parameters TEXT NOT NULL,
                status INTEGER NOT NULL,
                price INTEGER,
                error TEXT,
                latency_ms REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS predictions_recent
                ON predictions(created_at DESC, id DESC);
            """
        )
        self._ready = True
        self._logger.info("event=monitoring_ready path=%s", self._path)

    def record(self, event: PredictionEvent) -> None:
        try:
            with self._connection() as db:
                db.execute(
                    """
                    INSERT INTO predictions
                        (created_at, model, parameters, status, price, error, latency_ms)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    event.values(),
                )
        except (sqlite3.Error, OSError, OverflowError):
            self._logger.exception("event=prediction_record_failed")
            return
        self._logger.info(
            "event=prediction_recorded status=%d latency_ms=%.3f",
            event.status,
            event.latency_ms,
        )

    def snapshot(self, query: DashboardQuery) -> dict[str, Any]:
        dates = query.dates()
        with self._connection() as db:
            # Read totals, buckets and rows from the same SQLite snapshot.
            db.execute("BEGIN")
            self._logger.debug(
                "event=reading_predictions days=%d page=%d", query.days, query.page
            )
            return {
                "summary": self._summary(db, dates[0]),
                "daily": self._daily(db, dates),
                "requests": self._recent(db, dates[0], query),
                "page": query.page,
                "page_size": query.page_size,
            }

    @staticmethod
    def _summary(db: sqlite3.Connection, start: str) -> dict[str, int | float | None]:
        row = db.execute(
            """
            SELECT COUNT(*) AS total,
                   COUNT(*) - COUNT(price) AS errors,
                   ROUND(AVG(price)) AS avg_price,
                   ROUND(AVG(latency_ms), 3) AS avg_ms
            FROM predictions WHERE created_at >= ?
            """,
            (start,),
        ).fetchone()
        return dict(row)

    @staticmethod
    def _daily(db: sqlite3.Connection, dates: list[str]) -> list[dict[str, Any]]:
        rows = db.execute(
            """
            SELECT substr(created_at, 1, 10) AS day, COUNT(price) AS success,
                   COUNT(*) - COUNT(price) AS errors
            FROM predictions WHERE created_at >= ? GROUP BY day
            """,
            (dates[0],),
        )
        counts = {row["day"]: dict(row) for row in rows}
        return [
            counts.get(day, {"day": day, "success": 0, "errors": 0}) for day in dates
        ]

    @staticmethod
    def _recent(
        db: sqlite3.Connection, start: str, query: DashboardQuery
    ) -> list[dict[str, Any]]:
        rows = db.execute(
            """
            SELECT created_at, model, parameters, status, price, error, latency_ms
            FROM predictions WHERE created_at >= ?
            ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?
            """,
            (start, query.page_size, query.offset),
        )
        return [
            {**dict(row), "parameters": json.loads(row["parameters"])} for row in rows
        ]
