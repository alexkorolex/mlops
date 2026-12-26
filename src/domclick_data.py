"""Normalize the textual property fields in local Domclick exports."""

import logging
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class DomclickColumns:
    url: str = "sNO6x href"
    rooms: str = "s6KKu"
    area: str = "s6KKu 2"
    floors: str = "s6KKu 3"
    address: str = "sS4xs"
    price: str = "s5oAg"

    def required(self) -> set[str]:
        return {self.url, self.rooms, self.area, self.floors, self.address, self.price}


class DomclickNormalizer:
    def __init__(self, columns: DomclickColumns | None = None) -> None:
        self._columns = columns or DomclickColumns()
        self._logger = logging.getLogger(__name__)

    def transform(self, source: pd.DataFrame) -> pd.DataFrame:
        missing = self._columns.required().difference(source.columns)
        if missing:
            raise ValueError(
                f"Missing Domclick export columns: {', '.join(sorted(missing))}"
            )
        result = self._numeric_fields(source)
        self._add_address(result, source[self._columns.address])
        result["url"] = (
            source[self._columns.url]
            .astype("string")
            .str.strip()
            .str.replace(r"[?#].*$", "", regex=True)
        )
        result["object_type"] = (
            source[self._columns.rooms]
            .astype("string")
            .str.contains("апартамент", case=False, na=False)
            .map({True: "apartment", False: "flat"})
        )
        for name in ("source_file", "source_sheet"):
            if name in source:
                result[name] = source[name]
        result = self._drop_invalid(result)
        self._logger.info(
            "event=domclick_normalized input_rows=%d valid_rows=%d",
            len(source),
            len(result),
        )
        return result.reset_index(drop=True)

    def _numeric_fields(self, source: pd.DataFrame) -> pd.DataFrame:
        columns = self._columns
        floor_parts = (
            source[columns.floors]
            .astype("string")
            .str.extract(r"^\s*(\d+)\s*/\s*(\d+)\s*эт\.?\s*$")
        )
        rooms_text = source[columns.rooms].astype("string")
        room_numbers = rooms_text.str.extract(r"(\d+)\s*[-–]?\s*комн", expand=False)
        rooms = pd.to_numeric(room_numbers, errors="coerce")
        rooms = rooms.mask(rooms_text.str.contains("студи", case=False, na=False), 0)
        areas = (
            source[columns.area]
            .astype("string")
            .str.extract(r"(\d[\d\s]*(?:[.,]\d+)?)\s*[мm](?:²|2)", expand=False)
        )
        return pd.DataFrame(
            {
                "price": self._number(
                    source[columns.price]
                    .astype("string")
                    .str.replace("₽", "", regex=False)
                ),
                "total_meters": self._number(areas),
                "floor": pd.to_numeric(floor_parts[0], errors="coerce"),
                "floors_count": pd.to_numeric(floor_parts[1], errors="coerce"),
                "rooms_count": rooms,
            }
        )

    @staticmethod
    def _number(values: pd.Series) -> pd.Series:
        cleaned = (
            values.astype("string")
            .str.replace(r"\s+", "", regex=True)
            .str.replace(",", ".", regex=False)
        )
        return pd.to_numeric(cleaned, errors="coerce")

    @staticmethod
    def _add_address(result: pd.DataFrame, values: pd.Series) -> None:
        address = (
            values.astype("string").str.replace(r"\s+", " ", regex=True).str.strip()
        )
        parts = address.str.partition(",")
        remainder = parts[2].str.strip()
        building = remainder.str.rpartition(",")
        result["address"] = address
        result["location"] = parts[0].str.strip()
        result["street"] = building[0].where(building[1] != "", remainder).str.strip()
        result["house_number"] = building[2].where(building[1] != "", "").str.strip()

    def _drop_invalid(self, frame: pd.DataFrame) -> pd.DataFrame:
        required = [
            "price",
            "total_meters",
            "floor",
            "floors_count",
            "rooms_count",
            "url",
            "address",
        ]
        result = frame.dropna(subset=required)
        result = result[
            (result["url"] != "")
            & (result["street"] != "")
            & (result["price"] > 0)
            & (result["total_meters"] > 0)
        ]
        if len(result) != len(frame):
            self._logger.warning(
                "event=invalid_export_rows_removed count=%d", len(frame) - len(result)
            )
        if result.empty:
            raise ValueError(
                "No valid listings remain after normalizing Domclick exports"
            )
        return result.copy()
