from __future__ import annotations

import argparse

from backtests.strategies.coppock_challenger import run_backtests
from dashboard.generate import generate_dashboard
from data.scripts.build_us_universe import build_universe as build_us_universe
from data.scripts.download_crypto_monthly import download as download_crypto
from data.scripts.download_nse_monthly import download as download_nse
from data.scripts.download_us_monthly import download as download_us
from data.scripts.paths import DATASETS, LOGS, ROOT, UNIVERSES
from data.scripts.validate_data import validate_datasets
from screener.run_screener import run_screener
from screener.tracker.position_tracker import persist_tracker

GITHUB_FILE_LIMIT_BYTES = 100_000_000


def run(full_backfill: bool = False) -> None:
    print("Building current US universe...")
    build_us_universe()
    print("Updating US, NSE, and crypto monthly data...")
    download_us()
    download_nse(full_backfill=full_backfill)
    download_crypto()

    for path in DATASETS.glob("*.csv"):
        size = path.stat().st_size
        if size >= GITHUB_FILE_LIMIT_BYTES:
            raise RuntimeError(
                f"{path} is {size:,} bytes, above GitHub's 100 MB per-file limit."
            )

    print("Validating all markets before publishing derived results...")
    report = validate_datasets(DATASETS, LOGS)
    print(report.to_string(index=False))
    indicators, signals = run_screener()
    persist_tracker(indicators, ROOT / "screener" / "tracker")
    run_backtests(indicators=indicators)
    dashboard = generate_dashboard(ROOT)
    print(f"Generated offline dashboard: {dashboard}")
    print("Monthly pipeline completed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Update all markets and generate monthly research outputs.")
    parser.add_argument(
        "--full-backfill",
        "--nse-corporate-action-rebuild",
        dest="full_backfill",
        action="store_true",
        help="Re-fetch all NSE daily history and rebuild corporate-action-adjusted data.",
    )
    arguments = parser.parse_args()
    run(full_backfill=arguments.full_backfill)
