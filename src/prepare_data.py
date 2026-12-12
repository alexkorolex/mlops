"""Download the public dataset and extract listings for the configured region."""

import argparse
import logging
import shutil
import tempfile
import urllib.request
from dataclasses import replace
from pathlib import Path

import pandas as pd

from src.config import PreparationConfig, load_config


class DatasetDownloader:
    def __init__(
        self,
        url: str = "https://huggingface.co/datasets/daniilakk/Russia_Real_Estate_2018_2021/resolve/main/data.csv",
    ) -> None:
        self._url = url
        self._logger = logging.getLogger(__name__)

    def download(self, path: Path) -> Path:
        if path.is_file():
            self._logger.info(
                "event=download_skipped path=%s reason=already_exists", path
            )
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        self._logger.info("event=download_started url=%s path=%s", self._url, path)
        try:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, suffix=".download", delete=False
            ) as stream:
                temporary_path = Path(stream.name)
                with urllib.request.urlopen(self._url, timeout=60) as response:
                    shutil.copyfileobj(response, stream)
            temporary_path.replace(path)
            self._logger.info(
                "event=download_finished path=%s bytes=%d", path, path.stat().st_size
            )
            return path
        except Exception:
            self._logger.exception(
                "event=download_failed url=%s path=%s", self._url, path
            )
            raise
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


class DatasetPreparer:
    def __init__(self, config: PreparationConfig) -> None:
        self._config = config
        self._logger = logging.getLogger(__name__)

    def transform(self, source: pd.DataFrame) -> pd.DataFrame:
        self._validate_columns(source)
        frame = source[
            (source["region"] == self._config.region)
            & (source["date"] >= self._config.date_from)
        ].drop_duplicates(
            subset=["geo_lat", "geo_lon", "level", "rooms", "area", "price"]
        )
        if frame.empty:
            raise ValueError("No listings match prepare.region and prepare.date_from")
        result = self._build_output(frame)
        self._logger.info(
            "event=data_prepared input_rows=%d output_rows=%d region=%d date_from=%s",
            len(source),
            len(result),
            self._config.region,
            self._config.date_from,
        )
        return result.reset_index(drop=True)

    @staticmethod
    def _validate_columns(source: pd.DataFrame) -> None:
        required = {
            "region",
            "date",
            "geo_lat",
            "geo_lon",
            "level",
            "levels",
            "rooms",
            "area",
            "price",
            "object_type",
        }
        missing = required.difference(source.columns)
        if missing:
            raise ValueError(
                f"Missing source data columns: {', '.join(sorted(missing))}"
            )

    @staticmethod
    def _build_output(frame: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "date": frame["date"],
                "price": frame["price"],
                "total_meters": frame["area"],
                "floor": frame["level"],
                "floors_count": frame["levels"],
                "rooms_count": frame["rooms"],
                "object_type": frame["object_type"].map({1: "secondary", 2: "new"}),
                "geo_lat": frame["geo_lat"],
                "geo_lon": frame["geo_lon"],
            }
        )


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--params", type=Path, default=Path("params.yaml"))
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data/external/russia_real_estate_2018_2021.csv"),
    )
    parser.add_argument("--output", type=Path, default=Path("data/raw/flats.csv"))
    parser.add_argument(
        "--region", type=int, help="Override prepare.region for a direct run"
    )
    parser.add_argument(
        "--date-from", help="Override prepare.date_from for a direct run"
    )
    parser.add_argument(
        "--download-only",
        action="store_true",
        help="Download the versioned source dataset only",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_arguments()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    try:
        if args.download_only:
            DatasetDownloader().download(args.input)
            return
        config = load_config(args.params, "prepare", PreparationConfig)
        if args.region is not None:
            config = replace(config, region=args.region)
        if args.date_from is not None:
            config = replace(config, date_from=args.date_from)
        source = DatasetDownloader().download(args.input)
        result = DatasetPreparer(config).transform(pd.read_csv(source))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(args.output, index=False)
        logging.getLogger(__name__).info(
            "event=raw_data_saved path=%s rows=%d", args.output, len(result)
        )
    except Exception:
        logging.getLogger(__name__).exception("event=data_preparation_failed")
        raise


if __name__ == "__main__":
    main()
