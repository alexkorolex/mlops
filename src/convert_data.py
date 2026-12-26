"""Convert datasets/*.xlsx to the CSV input of the preparation stage."""

import argparse
import logging
from pathlib import Path

from src.dataset_conversion import ExcelDatasetConverter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("datasets"))
    parser.add_argument(
        "--output", type=Path, default=Path("data/external/domclick.csv")
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    try:
        ExcelDatasetConverter().convert(args.input, args.output)
    except Exception:
        logging.getLogger(__name__).exception("event=dataset_conversion_failed")
        raise


if __name__ == "__main__":
    main()
