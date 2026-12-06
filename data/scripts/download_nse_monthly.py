from __future__ import annotations

import argparse
import time
import zipfile
from datetime import date, timedelta
from io import BytesIO

import pandas as pd
import requests

from data.scripts.paths import DATASETS, LOGS, OUTPUT_COLUMNS, UNIVERSES
from data.scripts.nse_data_quality import (
    NSE_SOURCE,
    audit_nse_prices,
)

START = date(2020, 1, 1)
LEGACY_CUTOVER = date(2024, 7, 8)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
    "Referer": "https://www.nseindia.com/",
}
NSE_OUTPUT_COLUMNS = [*OUTPUT_COLUMNS, "Price_Source", "Price_Quality_Status"]


def archive_url(day: date) -> str:
    if day < LEGACY_CUTOVER:
        month = day.strftime("%b").upper()
        return f"https://archives.nseindia.com/content/historical/EQUITIES/{day:%Y}/{month}/cm{day:%d}{month}{day:%Y}bhav.csv.zip"
    return f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"


def read_archive(content: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(BytesIO(content)) as archive:
        csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if not csv_names:
            raise ValueError("NSE archive contains no CSV")
        frame = pd.read_csv(archive.open(csv_names[0]), low_memory=False)
    frame.columns = [str(column).strip() for column in frame.columns]
    if "TradDt" in frame.columns:
        date_format = "%Y-%m-%d"
    elif "TIMESTAMP" in frame.columns:
        date_format = "%d-%b-%Y"
    else:
        date_format = None
    frame = frame.rename(
        columns={
            "SYMBOL": "Symbol", "SERIES": "Series", "OPEN": "Open",
            "HIGH": "High", "LOW": "Low", "CLOSE": "Close",
            "TOTTRDQTY": "Volume", "TIMESTAMP": "Date",
            "TckrSymb": "Symbol", "SctySrs": "Series", "OpnPric": "Open",
            "HghPric": "High", "LwPric": "Low", "ClsPric": "Close",
            "TtlTradgVol": "Volume", "TradDt": "Date",
        }
    )
    required = ["Symbol", "Series", "Open", "High", "Low", "Close", "Volume", "Date"]
    if not set(required).issubset(frame.columns):
        raise ValueError(f"Unrecognized NSE bhavcopy columns: {list(frame.columns)}")
    frame = frame[frame["Series"].astype(str).str.strip().eq("EQ")].copy()
    if date_format:
        frame["Date"] = pd.to_datetime(
            frame["Date"], errors="coerce", format=date_format
        )
    else:
        frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    for column in ["Open", "High", "Low", "Close", "Volume"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame.dropna(subset=["Date", "Symbol", "Open", "High", "Low", "Close"])[
        ["Date", "Symbol", "Open", "High", "Low", "Close", "Volume"]
    ]


def normalize_monthly(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame.reindex(columns=NSE_OUTPUT_COLUMNS)
    data = frame.copy()
    data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
    data = data.dropna(subset=["Date", "Symbol"])
    data["Month"] = data["Date"].dt.to_period("M")
    data = data.sort_values(["Symbol", "Date"])
    data = data.drop_duplicates(["Symbol", "Month"], keep="last")
    data = data.drop(columns="Month")
    if "Adj Close" not in data:
        data["Adj Close"] = pd.NA
    if "Price_Source" not in data:
        data["Price_Source"] = NSE_SOURCE
    if "Price_Quality_Status" not in data:
        data["Price_Quality_Status"] = ""
    return data[NSE_OUTPUT_COLUMNS]


def _download_window(
    previous: pd.DataFrame,
    start_date: date,
    end_date: date,
    full_backfill: bool,
) -> tuple[date, date]:
    if full_backfill or previous.empty or "Date" not in previous.columns:
        return start_date, end_date
    dates = pd.to_datetime(previous["Date"], errors="coerce")
    earliest, latest = dates.min(), dates.max()
    if pd.isna(earliest) or earliest.to_period("M") > pd.Period(start_date, freq="M"):
        backfill_end = (
            end_date if pd.isna(earliest)
            else min(end_date, earliest.date() - timedelta(days=1))
        )
        return start_date, backfill_end
    if pd.isna(latest):
        return start_date, end_date
    return max(start_date, latest.date() + timedelta(days=1)), end_date


def update_universe(session: requests.Session) -> None:
    for offset in range(1, 46):
        day = date.today() - timedelta(days=offset)
        if day.weekday() > 4:
            continue
        response = session.get(archive_url(day), timeout=30)
        if response.status_code == 404:
            continue
        response.raise_for_status()
        frame = read_archive(response.content)
        if frame.empty:
            continue
        symbols = frame[["Symbol"]].drop_duplicates().sort_values("Symbol")
        symbols["Series"] = "EQ"
        symbols["Universe_As_Of"] = day.isoformat()
        symbols["Universe_Source"] = "NSE official EQ bhavcopy"
        UNIVERSES.mkdir(parents=True, exist_ok=True)
        symbols.to_csv(UNIVERSES / "nse_universe.csv", index=False)
        return
    raise RuntimeError("No official NSE EQ bhavcopy found in the last 45 days.")


def download(
    full_backfill: bool = False,
    repair_new_format: bool = False,
) -> pd.DataFrame:
    if full_backfill and repair_new_format:
        raise ValueError("Choose either a full backfill or a new-format repair.")
    session = requests.Session()
    session.headers.update(HEADERS)
    output = DATASETS / "nse_monthly.csv"
    update_universe(session)
    if output.exists():
        previous = pd.read_csv(output, parse_dates=["Date"])
    else:
        previous = pd.DataFrame(columns=OUTPUT_COLUMNS)
    end = date.today() - timedelta(days=1)
    if repair_new_format:
        start = LEGACY_CUTOVER.replace(day=1)
    else:
        start, end = _download_window(previous, START, end, full_backfill)
    rows, failures = [], []
    current_month = pd.Timestamp(date.today()).to_period("M")
    for day in pd.date_range(start, end, freq="B"):
        day_date = day.date()
        reason = ""
        for attempt in range(3):
            try:
                response = session.get(archive_url(day_date), timeout=25)
                if response.status_code == 404:
                    break
                response.raise_for_status()
                rows.append(read_archive(response.content))
                reason = ""
                break
            except Exception as exc:
                reason = f"{type(exc).__name__}: {exc}"
                time.sleep(1.5 * (attempt + 1))
        if reason:
            failures.append({"Date": day_date.isoformat(), "Reason": reason})
        if day.day % 15 == 0:
            time.sleep(0.15)
    fresh = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    if not fresh.empty:
        fresh = fresh[fresh["Date"].dt.to_period("M") < current_month]
        fresh = fresh.sort_values(["Symbol", "Date"])
        fresh["Month"] = fresh["Date"].dt.to_period("M")
        monthly = (
            fresh.groupby(["Month", "Symbol"], sort=True)
            .agg(Date=("Date", "max"), Open=("Open", "first"), High=("High", "max"),
                 Low=("Low", "min"), Close=("Close", "last"), Volume=("Volume", "sum"))
            .reset_index()
            .drop(columns="Month")
        )
        monthly["Adj Close"] = pd.NA
        monthly["Price_Source"] = NSE_SOURCE
        monthly["Price_Quality_Status"] = ""
        fresh = monthly[NSE_OUTPUT_COLUMNS]
    if repair_new_format:
        first_month = pd.Timestamp(LEGACY_CUTOVER.replace(day=1)).to_period("M")
        last_month = pd.Timestamp(date.today()).to_period("M") - 1
        expected_months = set(pd.period_range(first_month, last_month, freq="M"))
        actual_months = (
            set(fresh["Date"].dt.to_period("M")) if not fresh.empty else set()
        )
        missing_months = sorted(expected_months - actual_months)
        if failures or missing_months:
            LOGS.mkdir(parents=True, exist_ok=True)
            pd.DataFrame(failures, columns=["Date", "Reason"]).to_csv(
                LOGS / "nse_failed_dates.csv", index=False
            )
            raise RuntimeError(
                "Refusing partial NSE archive repair; "
                f"failed dates={len(failures)}, missing months={missing_months}"
            )
        previous = previous.loc[
            pd.to_datetime(previous["Date"], errors="coerce").dt.to_period("M")
            < first_month
        ]
    combined = normalize_monthly(pd.concat([previous, fresh], ignore_index=True))
    combined, coverage, anomalies = audit_nse_prices(combined)
    DATASETS.mkdir(parents=True, exist_ok=True)
    combined.to_csv(output, index=False)
    LOGS.mkdir(parents=True, exist_ok=True)
    coverage.to_csv(LOGS / "nse_price_coverage.csv", index=False)
    anomalies.to_csv(LOGS / "nse_price_review.csv", index=False)
    pd.DataFrame(failures, columns=["Date", "Reason"]).to_csv(LOGS / "nse_failed_dates.csv", index=False)
    return combined


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--full-backfill", action="store_true")
    parser.add_argument(
        "--repair-new-format",
        action="store_true",
        help="Rebuild NSE monthly data from July 2024 using strict ISO date parsing.",
    )
    args = parser.parse_args()
    result = download(args.full_backfill, args.repair_new_format)
    print(f"Saved {len(result):,} NSE monthly rows.")
