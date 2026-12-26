"""Convert local Excel exports into a deterministic CSV snapshot."""

import logging
import tempfile
from pathlib import Path

import pandas as pd


class CsvDatasetWriter:
    """Publish a complete UTF-8 CSV without leaving partial output files."""

    def __init__(self) -> None:
        self._logger = logging.getLogger(__name__)

    def write(self, frame: pd.DataFrame, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                suffix=".csv",
                dir=destination.parent,
                delete=False,
            ) as stream:
                temporary = Path(stream.name)
                frame.to_csv(stream, index=False, lineterminator="\n")
            temporary.replace(destination)
        except Exception:
            self._logger.exception("event=csv_write_failed path=%s", destination)
            raise
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self._logger.info(
            "event=csv_saved path=%s rows=%d columns=%d",
            destination,
            len(frame),
            len(frame.columns),
        )
        return destination


class ExcelDatasetConverter:
    """Read workbooks in filename order, retaining the source of each row."""

    def __init__(self, writer: CsvDatasetWriter | None = None) -> None:
        self._writer = writer or CsvDatasetWriter()
        self._logger = logging.getLogger(__name__)

    def convert(self, directory: Path, destination: Path) -> Path:
        sources = self._find_workbooks(directory)
        frames = [frame for path in sources for frame in self._read_workbook(path)]
        if not frames:
            raise ValueError(f"No nonempty worksheets found in {directory}")
        combined = pd.concat(frames, ignore_index=True, sort=False)
        result = self._writer.write(combined, destination)
        self._logger.info(
            "event=excel_conversion_finished workbooks=%d sheets=%d rows=%d path=%s",
            len(sources),
            len(frames),
            len(combined),
            result,
        )
        return result

    @staticmethod
    def _find_workbooks(directory: Path) -> list[Path]:
        if not directory.is_dir():
            raise FileNotFoundError(f"Dataset directory does not exist: {directory}")
        sources = sorted(
            path
            for path in directory.iterdir()
            if path.is_file()
            and path.suffix.lower() == ".xlsx"
            and not path.name.startswith("~$")
        )
        if not sources:
            raise ValueError(f"No .xlsx exports found in {directory}")
        return sources

    def _read_workbook(self, path: Path) -> list[pd.DataFrame]:
        self._logger.info("event=workbook_read_started path=%s", path)
        try:
            sheets = pd.read_excel(path, sheet_name=None, engine="openpyxl", dtype=str)
        except Exception:
            self._logger.exception("event=workbook_read_failed path=%s", path)
            raise
        frames: list[pd.DataFrame] = []
        for name, sheet in sheets.items():
            frame = sheet.dropna(how="all").copy()
            if frame.empty:
                self._logger.warning(
                    "event=empty_sheet_skipped path=%s sheet=%s", path, name
                )
                continue
            frame.columns = frame.columns.astype(str).str.strip()
            frame["source_file"], frame["source_sheet"] = path.name, name
            frames.append(frame)
            self._logger.info(
                "event=worksheet_read path=%s sheet=%s rows=%d", path, name, len(frame)
            )
        return frames
