from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from data.scripts.paths import DATASETS, LOGS
from data.scripts.us_data_quality import merge_split_adjusted_snapshot

LEGACY_SNAPSHOT_REVISION = "c3dd2f28daac94c646f2d40a7849e2e970d41e5f"
LEGACY_SNAPSHOT_BLOB_SHA = "e17a28769a708a6724c2c0e1b69a28f1627a39c1"


def verify_legacy_snapshot(path: Path) -> int:
    content = path.read_bytes()
    git_blob = b"blob " + str(len(content)).encode() + b"\0" + content
    actual_sha = hashlib.sha1(git_blob).hexdigest()
    if actual_sha != LEGACY_SNAPSHOT_BLOB_SHA:
        raise ValueError(
            "Legacy snapshot does not match the pinned Git blob: "
            f"expected {LEGACY_SNAPSHOT_BLOB_SHA}, got {actual_sha}"
        )
    return len(content)


def seed_dataset(
    legacy_csv: Path,
    current_csv: Path = DATASETS / "us_monthly.csv",
    logs_dir: Path = LOGS,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    if not legacy_csv.exists():
        raise FileNotFoundError(f"Prior split-adjusted dataset not found: {legacy_csv}")
    if not current_csv.exists():
        raise FileNotFoundError(f"Current US dataset not found: {current_csv}")

    snapshot_bytes = verify_legacy_snapshot(legacy_csv)
    current = pd.read_csv(current_csv)
    legacy = pd.read_csv(legacy_csv)
    merged, coverage, anomalies = merge_split_adjusted_snapshot(current, legacy)

    current_csv.parent.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    merged.to_csv(current_csv, index=False)
    coverage.to_csv(logs_dir / "us_price_coverage.csv", index=False)
    anomalies.to_csv(logs_dir / "us_price_review.csv", index=False)
    (logs_dir / "us_price_source.json").write_text(
        json.dumps(
            {
                "legacy_repository": "rnuts9/stock-screeners",
                "legacy_revision": LEGACY_SNAPSHOT_REVISION,
                "legacy_path": "data/us_monthly.csv",
                "legacy_blob_sha": LEGACY_SNAPSHOT_BLOB_SHA,
                "legacy_file_bytes": snapshot_bytes,
                "legacy_rows": len(legacy),
                "legacy_symbols": int(legacy["Symbol"].nunique()),
                "legacy_source_url": (
                    "https://github.com/rnuts9/stock-screeners/blob/"
                    f"{LEGACY_SNAPSHOT_REVISION}/data/us_monthly.csv"
                ),
                "merge_policy": (
                    "Legacy split-adjusted snapshot wins on matching symbol-months; "
                    "newer-repository provider rows fill months absent from that snapshot."
                ),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return merged, coverage, anomalies


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed US history from a pinned split-adjusted monthly snapshot."
    )
    parser.add_argument("--legacy-csv", type=Path, required=True)
    parser.add_argument("--current-csv", type=Path, default=DATASETS / "us_monthly.csv")
    parser.add_argument("--logs-dir", type=Path, default=LOGS)
    args = parser.parse_args()
    merged, coverage, anomalies = seed_dataset(
        args.legacy_csv, args.current_csv, args.logs_dir
    )
    print(
        f"Seeded {len(merged):,} rows across {merged['Symbol'].nunique():,} symbols; "
        f"{int(coverage['Eligible_For_Screener'].sum()):,} symbols eligible; "
        f"{len(anomalies):,} price-review items."
    )


if __name__ == "__main__":
    main()
