from __future__ import annotations

import numpy as np
import pandas as pd

LEGACY_SOURCE = "legacy_split_adjusted_snapshot"
PROVIDER_SOURCE = "provider_only_unverified"
BASELINE_PASS = "PASS_LEGACY_BASELINE"
REVIEW_REQUIRED = "REVIEW_REQUIRED"
UNVERIFIED = "UNVERIFIED_PROVIDER_ONLY"
EXTREME_RATIO_MIN = 0.2
EXTREME_RATIO_MAX = 5.0


def merge_us_monthly_history(
    previous: pd.DataFrame,
    additions: pd.DataFrame,
) -> pd.DataFrame:
    """Keep trusted legacy rows while allowing provider rows to refresh themselves."""
    combined = pd.concat([previous, additions], ignore_index=True, sort=False)
    if combined.empty:
        return combined
    for column in ("Price_Source", "Price_Quality_Status"):
        if column not in combined:
            combined[column] = ""
    combined["Price_Source"] = combined["Price_Source"].fillna(PROVIDER_SOURCE)
    combined["Date"] = pd.to_datetime(combined["Date"], errors="coerce")
    combined = combined.dropna(subset=["Date", "Symbol"])
    combined["_Source_Priority"] = combined["Price_Source"].eq(LEGACY_SOURCE).astype(int)
    combined = combined.sort_values(
        ["Symbol", "Date", "_Source_Priority"], kind="stable"
    )
    combined = combined.drop_duplicates(["Date", "Symbol"], keep="last")
    return combined.drop(columns="_Source_Priority").sort_values(["Symbol", "Date"])


def audit_us_prices(
    frame: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Annotate rows and return symbol-level coverage and jump-review tables."""
    required = {
        "Date", "Symbol", "Open", "High", "Low", "Close", "Price_Source"
    }
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"US prices missing required columns: {sorted(missing)}")

    data = frame.copy()
    data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
    data["Symbol"] = data["Symbol"].astype(str).str.strip()
    for column in ("Open", "High", "Low", "Close"):
        data[column] = pd.to_numeric(data[column], errors="coerce")
    data = data.dropna(subset=["Date", "Symbol"])
    prices = data[["Open", "High", "Low", "Close"]]
    invalid_ohlc = (
        prices.isna().any(axis=1)
        | ~np.isfinite(prices).all(axis=1)
        | (prices <= 0).any(axis=1)
        | (prices["High"] < prices[["Open", "Close", "Low"]].max(axis=1))
        | (prices["Low"] > prices[["Open", "Close", "High"]].min(axis=1))
    )
    invalid_rows = data.loc[invalid_ohlc].copy()
    data = data.loc[~invalid_ohlc].copy()
    data["Month"] = data["Date"].dt.to_period("M")
    data = data.sort_values(["Symbol", "Month", "Date"])
    data = data.drop_duplicates(["Symbol", "Month"], keep="last")

    anomalies = [
        {
            "Symbol": row["Symbol"],
            "Issue": "INVALID_OHLC",
            "Previous_Date": pd.NaT,
            "Date": row["Date"],
            "Previous_Close": np.nan,
            "Close": row["Close"],
            "Close_Ratio": np.nan,
            "Price_Source": row["Price_Source"],
        }
        for _, row in invalid_rows.iterrows()
    ]
    coverage = []
    for symbol, stock in data.groupby("Symbol", sort=True):
        stock = stock.sort_values("Month").reset_index(drop=True).copy()
        stock["Previous_Date"] = stock["Date"].shift()
        stock["Previous_Close"] = stock["Close"].shift()
        stock["Close_Ratio"] = stock["Close"] / stock["Previous_Close"]
        extreme = (
            (stock["Close_Ratio"] < EXTREME_RATIO_MIN)
            | (stock["Close_Ratio"] > EXTREME_RATIO_MAX)
        )
        for row in stock.loc[extreme].itertuples(index=False):
            anomalies.append(
                {
                    "Symbol": symbol,
                    "Issue": "EXTREME_MONTHLY_CLOSE_RATIO",
                    "Previous_Date": row.Previous_Date,
                    "Date": row.Date,
                    "Previous_Close": row.Previous_Close,
                    "Close": row.Close,
                    "Close_Ratio": row.Close_Ratio,
                    "Price_Source": row.Price_Source,
                }
            )
        month_ordinals = stock["Month"].map(lambda month: month.ordinal)
        gaps = month_ordinals.diff().sub(1).clip(lower=0).fillna(0).astype(int)
        for index in gaps[gaps > 0].index:
            row = stock.loc[index]
            anomalies.append(
                {
                    "Symbol": symbol,
                    "Issue": "MISSING_MONTH_GAP",
                    "Previous_Date": stock.loc[index - 1, "Date"],
                    "Date": row["Date"],
                    "Previous_Close": stock.loc[index - 1, "Close"],
                    "Close": row["Close"],
                    "Close_Ratio": row["Close_Ratio"],
                    "Price_Source": row["Price_Source"],
                }
            )

        legacy_rows = int(stock["Price_Source"].eq(LEGACY_SOURCE).sum())
        provider_rows = int(stock["Price_Source"].ne(LEGACY_SOURCE).sum())
        anomaly_count = int(extreme.sum())
        missing_months = int(gaps.sum())
        invalid_count = int(invalid_rows["Symbol"].eq(symbol).sum())
        if anomaly_count:
            status = REVIEW_REQUIRED
        elif missing_months:
            status = REVIEW_REQUIRED
        elif invalid_count:
            status = REVIEW_REQUIRED
        elif legacy_rows:
            status = BASELINE_PASS
        else:
            status = UNVERIFIED
        coverage.append(
            {
                "Symbol": symbol,
                "First_Date": stock["Date"].min().date().isoformat(),
                "Last_Date": stock["Date"].max().date().isoformat(),
                "Monthly_Rows": len(stock),
                "Legacy_Snapshot_Rows": legacy_rows,
                "Provider_Only_Rows": provider_rows,
                "Extreme_Monthly_Jumps": anomaly_count,
                "Missing_Months": missing_months,
                "Invalid_OHLC_Rows": invalid_count,
                "Quality_Status": status,
                "Eligible_For_Screener": status == BASELINE_PASS,
            }
        )

    coverage_frame = pd.DataFrame(
        coverage,
        columns=[
            "Symbol", "First_Date", "Last_Date", "Monthly_Rows",
            "Legacy_Snapshot_Rows", "Provider_Only_Rows", "Extreme_Monthly_Jumps",
            "Missing_Months", "Invalid_OHLC_Rows", "Quality_Status",
            "Eligible_For_Screener",
        ],
    )
    anomaly_frame = pd.DataFrame(
        anomalies,
        columns=[
            "Symbol", "Issue", "Previous_Date", "Date", "Previous_Close",
            "Close", "Close_Ratio", "Price_Source",
        ],
    )
    status_map = coverage_frame.set_index("Symbol")["Quality_Status"]
    data["Price_Quality_Status"] = data["Symbol"].map(status_map)
    data["Month"] = data["Month"].dt.to_timestamp("M")
    data = data.drop(
        columns=["Month", "Previous_Date", "Previous_Close", "Close_Ratio"],
        errors="ignore",
    )
    return data, coverage_frame, anomaly_frame


def merge_split_adjusted_snapshot(
    current: pd.DataFrame,
    legacy: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Prefer the prior split-aware snapshot, retaining current-only coverage."""
    required = {"Date", "Symbol", "Open", "High", "Low", "Close", "Volume"}
    for label, frame in (("current", current), ("legacy", legacy)):
        missing = required.difference(frame.columns)
        if missing:
            raise ValueError(f"{label} US dataset missing columns: {sorted(missing)}")

    def normalized(frame: pd.DataFrame, source: str) -> pd.DataFrame:
        data = frame.copy()
        data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
        data["Symbol"] = data["Symbol"].astype(str).str.strip()
        data = data.dropna(subset=["Date", "Symbol"])
        data["Month"] = data["Date"].dt.to_period("M")
        data = data.sort_values(["Symbol", "Month", "Date"])
        data = data.drop_duplicates(["Symbol", "Month"], keep="last")
        data["Date"] = data["Month"].dt.to_timestamp("M")
        if "Adj Close" not in data:
            data["Adj Close"] = np.nan
        data["Price_Source"] = source
        return data

    current_data = normalized(current, PROVIDER_SOURCE)
    legacy_data = normalized(legacy, LEGACY_SOURCE)
    keys = ["Symbol", "Month"]
    combined = current_data.set_index(keys)
    legacy_indexed = legacy_data.set_index(keys)
    combined = legacy_indexed.combine_first(combined).reset_index()
    combined["Date"] = combined["Month"].dt.to_timestamp("M")
    combined.loc[
        combined["Price_Source"].eq(LEGACY_SOURCE), "Adj Close"
    ] = np.nan
    combined = combined.drop(columns="Month").sort_values(["Symbol", "Date"])
    adjusted, coverage, anomalies = audit_us_prices(combined)
    return adjusted, coverage, anomalies
