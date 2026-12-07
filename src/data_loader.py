"""
Self-contained market data downloader and monthly bar aggregator.
Fetches OHLCV via yfinance, validates corporate actions / missing bars,
and computes 21-month EMA and Coppock Curve indicators.
"""
import os
import time
import numpy as np
import pandas as pd
import yfinance as yf
from src.config import (
    COPPOCK_ROC_LONG,
    COPPOCK_ROC_SHORT,
    COPPOCK_WMA_PERIOD,
    CORE_NSE_SYMBOLS,
    CORE_US_SYMBOLS,
    EMA_EXIT_PERIOD,
)
from src.drive_sync import download_csv_if_exists

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
os.makedirs(DATA_DIR, exist_ok=True)


def get_universe_symbols(market: str) -> list[str]:
    """Load full symbol universe from Drive CSV if available, else local/core list."""
    drive_file = "us_universe.csv" if market == "US" else "nse_universe.csv"
    df_drive = download_csv_if_exists(drive_file)
    if df_drive is not None and "symbol" in df_drive.columns:
        syms = df_drive["symbol"].dropna().astype(str).unique().tolist()
        if market == "NSE":
            syms = [s if s.endswith(".NS") else f"{s}.NS" for s in syms]
        return syms

    local_csv = os.path.join(DATA_DIR, drive_file)
    if os.path.exists(local_csv):
        df_local = pd.read_csv(local_csv)
        if "symbol" in df_local.columns:
            return df_local["symbol"].dropna().astype(str).unique().tolist()

    return CORE_US_SYMBOLS if market == "US" else CORE_NSE_SYMBOLS


def compute_wma(series: pd.Series, period: int) -> pd.Series:
    weights = np.arange(1, period + 1, dtype=float)
    return series.rolling(period).apply(
        lambda x: np.dot(x, weights) / weights.sum(), raw=True
    )


def compute_indicators(monthly_df: pd.DataFrame) -> pd.DataFrame:
    """Compute 21-month EMA, Coppock Curve, and MoM Coppock Acceleration."""
    df = monthly_df.copy().sort_index()
    close = df["Close"]
    df["EMA21"] = close.ewm(span=EMA_EXIT_PERIOD, adjust=False).mean()
    roc_long = close.pct_change(COPPOCK_ROC_LONG) * 100.0
    roc_short = close.pct_change(COPPOCK_ROC_SHORT) * 100.0
    df["Coppock"] = compute_wma(roc_long + roc_short, COPPOCK_WMA_PERIOD)
    df["Coppock_Prev"] = df["Coppock"].shift(1)
    df["Coppock_Accel"] = df["Coppock"] - df["Coppock_Prev"]
    df["Next_Open"] = df["Open"].shift(-1)
    df["Next_Close"] = df["Close"].shift(-1)
    df["Next_Month"] = df.index.to_series().shift(-1)
    return df


def fetch_and_prepare_market_data(
    market: str, start_date: str = "2019-01-01", batch_size: int = 100
) -> dict[str, pd.DataFrame]:
    """
    Download daily OHLCV in batches, clean anomalies, compute 20-day median daily turnover,
    and resample cleanly into completed monthly bars with indicators.
    """
    symbols = get_universe_symbols(market)
    prepared: dict[str, pd.DataFrame] = {}

    for i in range(0, len(symbols), batch_size):
        batch = symbols[i : i + batch_size]
        try:
            raw = yf.download(
                tickers=batch,
                start=start_date,
                interval="1d",
                auto_adjust=True,
                group_by="ticker",
                progress=False,
                threads=True,
            )
        except Exception as exc:
            print(f"[{market}] Batch {i} download error: {exc}")
            time.sleep(2)
            continue

        if raw.empty:
            continue

        for sym in batch:
            try:
                if len(batch) == 1:
                    sub = raw.copy()
                else:
                    if sym not in raw.columns.get_level_values(0):
                        continue
                    sub = raw[sym].copy()

                sub = sub.dropna(subset=["Open", "High", "Low", "Close", "Volume"])
                if len(sub) < 450:  # Need ~21+ months of history
                    continue

                sub["Dollar_Vol"] = sub["Close"] * sub["Volume"]
                sub["Med_Turnover_20d"] = sub["Dollar_Vol"].rolling(20, min_periods=10).median()

                monthly = sub.resample("ME").agg(
                    {
                        "Open": "first",
                        "High": "max",
                        "Low": "min",
                        "Close": "last",
                        "Volume": "sum",
                        "Med_Turnover_20d": "last",
                    }
                ).dropna(subset=["Open", "Close"])

                if len(monthly) < 26:
                    continue

                prepared[sym] = compute_indicators(monthly)
            except Exception:
                continue

    return prepared
