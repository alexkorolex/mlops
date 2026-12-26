"""Быстрый сбор объявлений о продаже квартир с Циана.

Почему cianparser по умолчанию медленный и что здесь сделано:
* with_extra_data=True заходит в каждую карточку и спит 4 c на объявление — выключено;
* with_saving_csv=True переписывает весь CSV после каждого объявления — выключено,
  сохраняем сами один раз на задачу;
* выдача качается последовательно — здесь много независимых запросов
  (комнаты × диапазон цен) идут параллельно в потоках. Разбиение по цене ещё
  и обходит лимит Циана в 54 страницы на один запрос.

Пример:
    python -m src.collect_data --pages 5 --workers 8
"""

import argparse
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import redirect_stdout
from io import StringIO
from itertools import pairwise
from pathlib import Path

import cianparser
import pandas as pd

RAW_DIR = Path("data/raw")

# Границы ценовых диапазонов, руб. Каждый диапазон — отдельный запрос к Циану.
PRICE_BOUNDS = [0, 8_000_000, 11_000_000, 14_000_000, 18_000_000, 25_000_000, 40_000_000, 100_000_000]


def build_jobs(rooms, pages):
    jobs = []
    for r in rooms:
        for low, high in pairwise(PRICE_BOUNDS):
            jobs.append(
                {
                    "name": f"{r}room_{low // 1_000_000}-{high // 1_000_000}m",
                    "rooms": r,
                    "settings": {
                        "start_page": 1,
                        "end_page": pages,
                        "min_price": low,
                        "max_price": high,
                        "object_type": "secondary",
                    },
                }
            )
    return jobs


def run_job(job, location):
    out = RAW_DIR / f"{job['name']}.csv"
    if out.exists():  # уже собрано — перезапуск продолжает с места падения
        return job["name"], len(pd.read_csv(out)), "cached"
    parser = cianparser.CianParser(location=location)
    with redirect_stdout(StringIO()):  # cianparser очень шумно печатает прогресс
        flats = parser.get_flats(
            deal_type="sale",
            rooms=job["rooms"],
            with_saving_csv=False,
            with_extra_data=False,
            additional_settings=job["settings"],
        )
    df = pd.DataFrame(flats)
    if not df.empty:
        df.to_csv(out, index=False)
    return job["name"], len(df), "new"


def merge(output):
    files = [f for f in RAW_DIR.glob("*room_*.csv")]
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    df = df.drop_duplicates(subset="url")
    df.to_csv(output, index=False)
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--location", default="Москва")
    ap.add_argument("--rooms", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--pages", type=int, default=5, help="страниц на задачу (~28 объявлений на страницу)")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--output", default=str(RAW_DIR / "flats.csv"))
    args = ap.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    jobs = build_jobs(args.rooms, args.pages)
    print(f"{len(jobs)} задач × {args.pages} стр., {args.workers} потоков")

    start = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_job, j, args.location): j for j in jobs}
        for fut in as_completed(futures):
            try:
                name, n, status = fut.result()
                print(f"[{time.time() - start:5.0f}s] {name}: {n} ({status})")
            except Exception:
                logging.getLogger(__name__).exception(
                    "event=collection_failed job=%s", futures[fut]["name"]
                )

    df = merge(args.output)
    print(f"Итого {len(df)} уникальных объявлений -> {args.output} за {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
