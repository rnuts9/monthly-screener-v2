from __future__ import annotations

import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from data.scripts.paths import DATASETS, LOGS, OUTPUT_COLUMNS, SETTINGS, UNIVERSES
from data.scripts.us_data_quality import (
    PROVIDER_SOURCE,
    audit_us_prices,
    merge_us_monthly_history,
)

TIMEZONE = ZoneInfo("Asia/Kolkata")
US_OUTPUT_COLUMNS = [*OUTPUT_COLUMNS, "Price_Source", "Price_Quality_Status"]


def _history_request_start(previous: pd.DataFrame, history_start: str) -> str:
    configured_start = pd.Timestamp(history_start)
    if previous.empty:
        return configured_start.strftime("%Y-%m-%d")
    dates = pd.to_datetime(previous["Date"], errors="coerce")
    earliest = dates.min()
    if pd.isna(earliest) or earliest.to_period("M") > configured_start.to_period("M"):
        return configured_start.strftime("%Y-%m-%d")
    latest = dates.max()
    if pd.isna(latest):
        return configured_start.strftime("%Y-%m-%d")
    incremental_start = (latest.to_period("M") - 2).start_time
    return max(configured_start, incremental_start).strftime("%Y-%m-%d")


def _filter_valid_ohlc(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    data = frame.copy()
    for column in ("Open", "High", "Low", "Close"):
        data[column] = pd.to_numeric(data[column], errors="coerce")
    prices = data[["Open", "High", "Low", "Close"]]
    valid = (
        prices.notna().all(axis=1)
        & (prices > 0).all(axis=1)
        & (prices["High"] >= prices[["Open", "Close", "Low"]].max(axis=1))
        & (prices["Low"] <= prices[["Open", "Close", "High"]].min(axis=1))
    )
    return data.loc[valid]


def _extract_ticker(downloaded: pd.DataFrame, ticker: str) -> pd.DataFrame:
    if downloaded is None or downloaded.empty:
        return pd.DataFrame()
    if isinstance(downloaded.columns, pd.MultiIndex):
        for level in range(downloaded.columns.nlevels):
            if ticker in downloaded.columns.get_level_values(level):
                result = downloaded.xs(ticker, axis=1, level=level, drop_level=True)
                if isinstance(result.columns, pd.MultiIndex):
                    result.columns = result.columns.get_level_values(-1)
                return result
        return pd.DataFrame()
    return downloaded.copy()


def _normalize(frame: pd.DataFrame, symbol: str, current_month: pd.Timestamp) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=US_OUTPUT_COLUMNS)
    frame = frame.copy()
    if "Adj Close" not in frame.columns:
        frame["Adj Close"] = pd.NA
    if not {"Open", "High", "Low", "Close", "Volume"}.issubset(frame.columns):
        return pd.DataFrame(columns=US_OUTPUT_COLUMNS)
    dates = pd.to_datetime(frame.index, errors="coerce")
    frame["Date"] = dates.to_period("M").to_timestamp("M")
    frame["Symbol"] = symbol
    frame["Price_Source"] = PROVIDER_SOURCE
    frame["Price_Quality_Status"] = ""
    frame = frame[frame["Date"].notna() & (frame["Date"] < current_month)]
    for column in ["Open", "High", "Low", "Close", "Adj Close", "Volume"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
    return frame[US_OUTPUT_COLUMNS]


def download() -> pd.DataFrame:
    with SETTINGS.open(encoding="utf-8") as handle:
        settings = json.load(handle)
    universe_path = UNIVERSES / "us_universe.csv"
    if not universe_path.exists():
        raise FileNotFoundError("Build the US universe before downloading its prices.")
    universe = pd.read_csv(universe_path, dtype=str).fillna("").drop_duplicates("Symbol")
    if not {"Symbol", "Yahoo_Symbol"}.issubset(universe.columns):
        raise ValueError("US universe must contain Symbol and Yahoo_Symbol.")
    output = DATASETS / "us_monthly.csv"
    previous = (
        pd.read_csv(output, parse_dates=["Date"])
        if output.exists()
        else pd.DataFrame(columns=US_OUTPUT_COLUMNS)
    )
    for column, default in (
        ("Price_Source", PROVIDER_SOURCE),
        ("Price_Quality_Status", ""),
    ):
        if column not in previous:
            previous[column] = default
    start = _history_request_start(previous, settings["history_start_date"])
    current_month = pd.Timestamp(datetime.now(TIMEZONE).date()).to_period("M").to_timestamp()
    end = current_month.strftime("%Y-%m-%d")
    batch_size = int(settings["updates"]["us_batch_size"])
    retries = int(settings["updates"]["download_retries"])
    fresh, failures = [], []
    pairs = universe[["Symbol", "Yahoo_Symbol"]].to_dict("records")
    for offset in range(0, len(pairs), batch_size):
        batch = pairs[offset : offset + batch_size]
        tickers = [row["Yahoo_Symbol"] for row in batch]
        downloaded = None
        for attempt in range(retries):
            try:
                downloaded = yf.download(
                    tickers=tickers, start=start, end=end, interval="1mo",
                    auto_adjust=False, actions=False, group_by="ticker",
                    threads=8, progress=False, timeout=35, multi_level_index=True,
                )
                break
            except Exception as exc:
                if attempt + 1 == retries:
                    failures.extend(
                        {"Symbol": row["Symbol"], "Reason": f"{type(exc).__name__}: {exc}"}
                        for row in batch
                    )
                else:
                    time.sleep(attempt + 1)
        for row in batch:
            frame = _extract_ticker(downloaded, row["Yahoo_Symbol"]) if downloaded is not None else pd.DataFrame()
            normalized = _normalize(frame, row["Symbol"], current_month)
            if not normalized.empty:
                fresh.append(normalized)
            elif not any(item["Symbol"] == row["Symbol"] for item in failures):
                failures.append({"Symbol": row["Symbol"], "Reason": "Yahoo returned no usable monthly bars"})
    additions = (
        pd.concat(fresh, ignore_index=True)
        if fresh
        else pd.DataFrame(columns=US_OUTPUT_COLUMNS)
    )
    combined = merge_us_monthly_history(
        previous.reindex(columns=US_OUTPUT_COLUMNS), additions
    )
    if not combined.empty:
        combined, coverage, anomalies = audit_us_prices(combined)
    else:
        coverage = pd.DataFrame()
        anomalies = pd.DataFrame()
    DATASETS.mkdir(parents=True, exist_ok=True)
    combined.to_csv(output, index=False)
    LOGS.mkdir(parents=True, exist_ok=True)
    coverage.to_csv(LOGS / "us_price_coverage.csv", index=False)
    anomalies.to_csv(LOGS / "us_price_review.csv", index=False)
    pd.DataFrame(failures, columns=["Symbol", "Reason"]).to_csv(LOGS / "us_failed_symbols.csv", index=False)
    summary = pd.DataFrame([{
        "Run_Date": datetime.now(TIMEZONE).isoformat(),
        "Universe_Symbols": len(pairs),
        "Symbols_With_Data": additions["Symbol"].nunique() if not additions.empty else 0,
        "Failed_Symbols": len(failures),
        "Rows": len(combined),
    }])
    summary_path = LOGS / "us_download_summary.csv"
    if summary_path.exists():
        summary = pd.concat([pd.read_csv(summary_path), summary], ignore_index=True)
    summary.to_csv(summary_path, index=False)
    return combined


if __name__ == "__main__":
    print(f"Saved {len(download()):,} US monthly rows.")
