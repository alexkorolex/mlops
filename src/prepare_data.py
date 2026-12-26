"""Prepare deduplicated listings from the CSV built from local datasets."""

import argparse
import logging
from dataclasses import replace
from pathlib import Path

import pandas as pd

from src.config import PreparationConfig, load_config
from src.dataset_conversion import CsvDatasetWriter
from src.domclick_data import DomclickNormalizer


class DatasetPreparer:
    def __init__(
        self,
        config: PreparationConfig,
        normalizer: DomclickNormalizer | None = None,
    ) -> None:
        self._config = config
        self._normalizer = normalizer or DomclickNormalizer()
        self._logger = logging.getLogger(__name__)

    def transform(self, source: pd.DataFrame) -> pd.DataFrame:
        normalized = self._normalizer.transform(source)
        selected = normalized[
            normalized["location"].str.casefold()
            == self._config.city.strip().casefold()
        ]
        unique = selected.drop_duplicates(subset="url").drop_duplicates(
            subset=["address", "total_meters", "floor", "rooms_count", "price"]
        )
        if unique.empty:
            raise ValueError(
                f"No valid listings found for prepare.city={self._config.city!r}"
            )
        self._logger.info(
            "event=data_prepared source_rows=%d city_rows=%d unique_rows=%d duplicates=%d city=%s",
            len(source),
            len(selected),
            len(unique),
            len(selected) - len(unique),
            self._config.city,
        )
        return unique.reset_index(drop=True)

    def prepare(self, source: Path, destination: Path) -> Path:
        if not source.is_file():
            raise FileNotFoundError(
                f"Missing {source}; run python -m src.convert_data first"
            )
        self._logger.info("event=source_csv_read path=%s", source)
        prepared = self.transform(pd.read_csv(source, dtype=str))
        return CsvDatasetWriter().write(prepared, destination)


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--params", type=Path, default=Path("params.yaml"))
    parser.add_argument(
        "--input", type=Path, default=Path("data/external/domclick.csv")
    )
    parser.add_argument("--output", type=Path, default=Path("data/raw/flats.csv"))
    parser.add_argument("--city", help="Override prepare.city for a direct run")
    return parser.parse_args()


def main() -> None:
    args = parse_arguments()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    try:
        config = load_config(args.params, "prepare", PreparationConfig)
        if args.city is not None:
            config = replace(config, city=args.city)
        DatasetPreparer(config).prepare(args.input, args.output)
    except Exception:
        logging.getLogger(__name__).exception("event=data_preparation_failed")
        raise


if __name__ == "__main__":
    main()
