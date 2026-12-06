from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from data.scripts.paths import DATASETS, ROOT, SETTINGS
from data.scripts.nse_data_quality import NSE_STRUCTURAL_PASS
from data.scripts.us_data_quality import BASELINE_PASS

MARKET_FILES = {
    "US": "us_monthly.csv",
    "NSE": "nse_monthly.csv",
    "CRYPTO": "crypto_monthly.csv",
}


def _settings() -> dict:
    with SETTINGS.open(encoding="utf-8") as handle:
        return json.load(handle)["strategy"]


def calculate_wma(series: pd.Series, length: int) -> pd.Series:
    weights = np.arange(1, length + 1, dtype=float)
    return series.rolling(length).apply(
        lambda values: float(np.dot(values, weights) / weights.sum()), raw=True
    )


def calculate_indicators(frame: pd.DataFrame, market: str) -> pd.DataFrame:
    """Calculate source Coppock indicators and both source-defined signal variants."""
    required = {"Date", "Symbol", "Close"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"{market}: missing required columns {sorted(missing)}")
    settings = _settings()
    data = frame.copy()
    data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
    data["Symbol"] = data["Symbol"].astype(str).str.strip()
    data["Close"] = pd.to_numeric(data["Close"], errors="coerce")
    data = data.dropna(subset=["Date", "Symbol", "Close"])
    data = data[(data["Symbol"] != "") & (data["Close"] > 0)]
    data["Month"] = data["Date"].dt.to_period("M")
    data = data.sort_values(["Symbol", "Date"]).drop_duplicates(
        ["Symbol", "Month"], keep="last"
    )
    results = []
    for symbol, stock in data.groupby("Symbol", sort=False):
        stock = stock.copy()
        stock["EMA21"] = stock["Close"].ewm(
            span=int(settings["ema_length"]), adjust=False
        ).mean()
        stock["ROC10"] = stock["Close"].pct_change(int(settings["roc_short"])) * 100
        stock["ROC14"] = stock["Close"].pct_change(int(settings["roc_long"])) * 100
        stock["Coppock"] = calculate_wma(
            stock["ROC10"] + stock["ROC14"], int(settings["coppock_wma"])
        )
        stock["Coppock_Prev"] = stock["Coppock"].shift(1)
        stock["Close_Prev"] = stock["Close"].shift(1)
        stock["EMA21_Prev"] = stock["EMA21"].shift(1)
        stock["Distance_Close_EMA21_Pct"] = (
            stock["Close"] / stock["EMA21"] - 1
        ) * 100
        stock["Coppock_Cross"] = (
            (stock["Coppock_Prev"] <= 0) & (stock["Coppock"] > 0)
        )
        stock["Close_Above_EMA21"] = stock["Close"] > stock["EMA21"]
        quality_pass = {
            "US": BASELINE_PASS,
            "NSE": NSE_STRUCTURAL_PASS,
        }.get(market)
        if quality_pass and "Price_Quality_Status" in stock:
            stock["Data_Quality_Eligible"] = (
                stock["Price_Quality_Status"] == quality_pass
            )
        else:
            stock["Data_Quality_Eligible"] = True
        min_months = (
            int(settings["minimum_history_crypto"])
            if market == "CRYPTO"
            else int(settings["minimum_history_equities"])
        )
        enough_history = len(stock) >= min_months
        stock["Monthly_Coppock_Signal"] = (
            stock["Coppock_Cross"]
            & stock["Close_Above_EMA21"]
            & enough_history
            & stock["Data_Quality_Eligible"]
        )
        stock["Coppock_Challenger_Signal"] = (
            stock["Monthly_Coppock_Signal"]
            & (stock["Coppock"] > float(settings["challenger_minimum_coppock"]))
            & (
                stock["Distance_Close_EMA21_Pct"]
                <= float(settings["challenger_max_distance_from_ema_pct"])
            )
            if market in {"US", "NSE"}
            else False
        )
        stock["Market"] = market
        stock["Month"] = stock["Date"].dt.to_period("M").astype(str)
        results.append(stock)
    if not results:
        return data.iloc[0:0].assign(Market=pd.Series(dtype=str))
    return pd.concat(results, ignore_index=True)


def load_all_indicators(data_dir: Path = DATASETS) -> pd.DataFrame:
    all_markets = []
    for market, filename in MARKET_FILES.items():
        path = data_dir / filename
        if not path.exists():
            raise FileNotFoundError(f"{market} monthly dataset not found: {path}")
        frame = pd.read_csv(path)
        all_markets.append(calculate_indicators(frame, market))
    return pd.concat(all_markets, ignore_index=True)


def latest_signals(indicators: pd.DataFrame) -> pd.DataFrame:
    if indicators.empty:
        return pd.DataFrame()
    frames = []
    for market, group in indicators.groupby("Market", sort=False):
        market_months = pd.to_datetime(group["Date"]).dt.to_period("M")
        latest_month = market_months.max()
        latest = group.loc[market_months == latest_month].copy()
        for strategy, column in (
            ("Monthly Coppock", "Monthly_Coppock_Signal"),
            ("Coppock Challenger", "Coppock_Challenger_Signal"),
        ):
            selected = latest.loc[latest[column].fillna(False)].copy()
            if selected.empty:
                continue
            selected["Strategy"] = strategy
            selected["Signal_Month"] = str(latest_month)
            frames.append(selected)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
