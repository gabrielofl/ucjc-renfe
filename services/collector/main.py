"""One startup capture of the supported Madrid–Sevilla Renfe route slice."""

import logging
import os

from pipeline import fetch as fetch_positions, normalize
from schedule import fetch as fetch_schedule
from common.db import save_latest, save_route_stations

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))


def main():
    schedule = fetch_schedule()
    save_route_stations("MAD-SEV", schedule)
    rows = normalize(fetch_positions(), schedule["trip_ids"])
    count = save_latest(rows)
    logging.info("Madrid-Sevilla: %d posiciones filtradas; upsert=%d", len(rows), count)


if __name__ == "__main__":
    main()
