from __future__ import annotations

import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

from data.scripts.paths import DATASETS, LOGS, OUTPUT_COLUMNS, SETTINGS, UNIVERSES

COINGECKO = "https://api.coingecko.com/api/v3"
TIMEZONE = ZoneInfo("Asia/Kolkata")


def filter_valid_ohlc(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    data = frame.copy()
    for column in ["Open", "High", "Low", "Close"]:
        data[column] = pd.to_numeric(data[column], errors="coerce")
    valid = (
        data[["Open", "High", "Low", "Close"]].notna().all(axis=1)
        & (data[["Open", "High", "Low", "Close"]] > 0).all(axis=1)
        & (data["High"] >= data[["Open", "Close", "Low"]].max(axis=1))
        & (data["Low"] <= data[["Open", "Close", "High"]].min(axis=1))
    )
    return data.loc[valid]


def build_universe() -> pd.DataFrame:
    response = requests.get(
        f"{COINGECKO}/coins/markets",
        params={"vs_currency": "usd", "order": "market_cap_desc", "per_page": 100, "page": 1, "sparkline": "false"},
        headers={"User-Agent": "monthly-screener/1.0"},
        timeout=30,
    )
    response.raise_for_status()
    rows = response.json()
    records = [
        {
            "CoinGecko_ID": coin["id"],
            "Symbol": str(coin.get("symbol", "")).upper(),
            "Name": coin.get("name", ""),
            "Yahoo_Symbol": f"{str(coin.get('symbol', '')).upper()}-USD",
            "Market_Cap_Rank": coin.get("market_cap_rank"),
            "Universe_As_Of": datetime.now(TIMEZONE).date().isoformat(),
        }
        for coin in rows[:100]
    ]
    frame = pd.DataFrame(records).drop_duplicates("Yahoo_Symbol")
    UNIVERSES.mkdir(parents=True, exist_ok=True)
    frame.to_csv(UNIVERSES / "crypto_universe.csv", index=False)
    return frame


def download() -> pd.DataFrame:
    universe = build_universe()
    output = DATASETS / "crypto_monthly.csv"
    previous = pd.read_csv(output, parse_dates=["Date"]) if output.exists() else pd.DataFrame(columns=OUTPUT_COLUMNS)
    with SETTINGS.open(encoding="utf-8") as handle:
        history_start = json.load(handle)["history_start_date"]
    current_month = pd.Timestamp(datetime.now(TIMEZONE).date()).to_period("M").to_timestamp()
    fresh, failures = [], []
    for item in universe.to_dict("records"):
        ticker = item["Yahoo_Symbol"]
        try:
            frame = yf.download(
                ticker, start=history_start, end=current_month.strftime("%Y-%m-%d"),
                interval="1mo", auto_adjust=False, actions=False, progress=False,
                timeout=30, multi_level_index=False,
            )
            if frame.empty:
                raise ValueError("No monthly bars returned")
            frame = frame.copy()
            frame["Date"] = pd.to_datetime(frame.index).to_period("M").to_timestamp("M")
            frame = frame[frame["Date"] < current_month]
            if "Adj Close" not in frame:
                frame["Adj Close"] = pd.NA
            frame["Symbol"] = ticker
            for column in ["Open", "High", "Low", "Close", "Adj Close", "Volume"]:
                frame[column] = pd.to_numeric(frame[column], errors="coerce")
            frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
            fresh.append(filter_valid_ohlc(frame)[OUTPUT_COLUMNS])
        except Exception as exc:
            failures.append({"Symbol": ticker, "Reason": f"{type(exc).__name__}: {exc}"})
        time.sleep(0.15)
    additions = pd.concat(fresh, ignore_index=True) if fresh else pd.DataFrame(columns=OUTPUT_COLUMNS)
    combined = pd.concat([previous.reindex(columns=OUTPUT_COLUMNS), additions], ignore_index=True)
    if not combined.empty:
        combined["Date"] = pd.to_datetime(combined["Date"], errors="coerce")
        combined = combined.dropna(subset=["Date", "Symbol"])
        combined = filter_valid_ohlc(combined)
        combined = combined.drop_duplicates(["Date", "Symbol"], keep="last").sort_values(["Symbol", "Date"])
    DATASETS.mkdir(parents=True, exist_ok=True)
    combined.to_csv(output, index=False)
    LOGS.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(failures, columns=["Symbol", "Reason"]).to_csv(LOGS / "crypto_failed_symbols.csv", index=False)
    pd.DataFrame([{
        "Run_Date": datetime.now(TIMEZONE).isoformat(),
        "Universe_Symbols": len(universe),
        "Symbols_With_Data": additions["Symbol"].nunique() if not additions.empty else 0,
        "Failed_Symbols": len(failures),
        "Rows": len(combined),
    }]).to_csv(LOGS / "crypto_download_summary.csv", index=False)
    return combined


if __name__ == "__main__":
    print(f"Saved {len(download()):,} crypto monthly rows.")
