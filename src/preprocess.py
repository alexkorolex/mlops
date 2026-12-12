"""Build model features as a separate, cacheable DVC stage."""

import argparse
import logging
from pathlib import Path

import pandas as pd

from src.config import PreprocessingConfig, load_config


class DataPreprocessor:
    def __init__(self, config: PreprocessingConfig) -> None:
        self._config = config
        self._logger = logging.getLogger(__name__)

    def transform(self, raw: pd.DataFrame) -> pd.DataFrame:
        self._validate_columns(raw)
        frame = self._filter_rows(raw)
        if frame.empty:
            raise ValueError("No valid listings remain after preprocessing")
        result = self._build_features(frame)
        result["group"] = self._house_groups(frame).to_numpy()
        self._logger.info(
            "event=preprocessed input_rows=%d output_rows=%d houses=%d",
            len(raw),
            len(result),
            result["group"].nunique(),
        )
        return result.reset_index(drop=True)

    @staticmethod
    def _validate_columns(raw: pd.DataFrame) -> None:
        required = {"rooms_count", "total_meters", "floor", "floors_count", "price"}
        missing = required.difference(raw.columns)
        if missing:
            raise ValueError(f"Missing raw data columns: {', '.join(sorted(missing))}")
        if ("geo_lat" in raw) != ("geo_lon" in raw):
            raise ValueError("House grouping requires both geo_lat and geo_lon")

    def _filter_rows(self, raw: pd.DataFrame) -> pd.DataFrame:
        config = self._config
        frame = raw[raw["rooms_count"].isin(config.rooms)].dropna(
            subset=["total_meters", "floor", "floors_count", "price"]
        )
        frame = frame[
            frame["total_meters"].between(config.min_area, config.max_area)
            & frame["price"].between(config.min_price, config.max_price)
            & (frame["floor"] >= 1)
            & (frame["floor"] <= frame["floors_count"])
        ]
        price_per_meter = frame["price"] / frame["total_meters"]
        return frame[
            price_per_meter.between(
                price_per_meter.quantile(config.price_quantile_low),
                price_per_meter.quantile(config.price_quantile_high),
            )
        ]

    @staticmethod
    def _build_features(frame: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "total_meters": frame["total_meters"].astype(float),
                "floors_count": frame["floors_count"].astype(int),
                "rooms_1": frame["rooms_count"] == 1,
                "rooms_2": frame["rooms_count"] == 2,
                "rooms_3": frame["rooms_count"] == 3,
                "first_floor": frame["floor"] == 1,
                "last_floor": frame["floor"] == frame["floors_count"],
                "price": frame["price"].astype(float),
            }
        )

    @staticmethod
    def _house_groups(frame: pd.DataFrame) -> pd.Series:
        if "geo_lat" in frame:
            house = (
                frame["geo_lat"].round(4).astype(str)
                + "|"
                + frame["geo_lon"].round(4).astype(str)
            )
        else:
            street = frame.get("street", pd.Series("", index=frame.index))
            number = frame.get("house_number", pd.Series("", index=frame.index))
            house = street.fillna("").astype(str) + "|" + number.fillna("").astype(str)
        return house + "|" + frame["floors_count"].astype(str)


def preprocess(
    raw: pd.DataFrame, config: PreprocessingConfig | None = None
) -> pd.DataFrame:
    """Keep the preprocessing API available for direct training callers."""
    return DataPreprocessor(config or PreprocessingConfig()).transform(raw)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--params", type=Path, default=Path("params.yaml"))
    parser.add_argument("--data", type=Path, default=Path("data/raw/flats.csv"))
    parser.add_argument("--output", type=Path, default=Path("data/processed/train.csv"))
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    try:
        config = load_config(args.params, "preprocess", PreprocessingConfig)
        result = preprocess(pd.read_csv(args.data), config)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(args.output, index=False)
        logging.getLogger(__name__).info("event=features_saved path=%s", args.output)
    except Exception:
        logging.getLogger(__name__).exception("event=preprocessing_failed")
        raise


if __name__ == "__main__":
    main()
