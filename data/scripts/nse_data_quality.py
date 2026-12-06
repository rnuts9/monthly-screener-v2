from __future__ import annotations

import numpy as np
import pandas as pd

NSE_SOURCE = "NSE_OFFICIAL_EQ_BHAVCOPY"
NSE_STRUCTURAL_PASS = "PASS_STRUCTURAL_SPLIT_ADJUSTED"
REVIEW_REQUIRED = "REVIEW_REQUIRED"
EXTREME_RATIO_MIN = 0.2
EXTREME_RATIO_MAX = 5.0
EXTREME_HIGH_LOW_RATIO = 5.0


def audit_nse_prices(
    frame: pd.DataFrame,
    unresolved_actions: set[str] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Quarantine malformed bars and annotate symbols with structural review flags."""
    required = {"Date", "Symbol", "Open", "High", "Low", "Close", "Volume"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"NSE prices missing required columns: {sorted(missing)}")

    data = frame.copy()
    data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
    data["Symbol"] = data["Symbol"].astype("string").str.strip()
    for column in ("Open", "High", "Low", "Close", "Volume"):
        data[column] = pd.to_numeric(data[column], errors="coerce")
    if "Price_Source" not in data:
        data["Price_Source"] = NSE_SOURCE
    data["Price_Source"] = data["Price_Source"].fillna(NSE_SOURCE)
    data = data.dropna(subset=["Date", "Symbol"])
    data = data.loc[data["Symbol"].ne("")].copy()
    data["Symbol"] = data["Symbol"].astype(str)

    prices = data[["Open", "High", "Low", "Close"]]
    invalid_ohlc = (
        prices.isna().any(axis=1)
        | ~np.isfinite(prices).all(axis=1)
        | (prices <= 0).any(axis=1)
        | (prices["High"] < prices[["Open", "Close", "Low"]].max(axis=1))
        | (prices["Low"] > prices[["Open", "Close", "High"]].min(axis=1))
    )
    invalid_volume = data["Volume"].isna() | ~np.isfinite(data["Volume"]) | (data["Volume"] < 0)
    invalid_rows = data.loc[invalid_ohlc | invalid_volume].copy()
    invalid_rows["_Invalid_OHLC"] = invalid_ohlc.loc[invalid_rows.index].to_numpy()
    invalid_rows["_Invalid_Volume"] = invalid_volume.loc[invalid_rows.index].to_numpy()
    invalid_ohlc_counts = (
        invalid_rows.groupby("Symbol")["_Invalid_OHLC"].sum().astype(int).to_dict()
    )
    invalid_volume_counts = (
        invalid_rows.groupby("Symbol")["_Invalid_Volume"].sum().astype(int).to_dict()
    )
    data = data.loc[~(invalid_ohlc | invalid_volume)].copy()
    unresolved_actions = unresolved_actions or set()

    anomalies: list[dict] = []
    for _, row in invalid_rows.loc[invalid_rows["_Invalid_OHLC"]].iterrows():
        anomalies.append(_issue_record(row, "INVALID_OHLC"))
    for _, row in invalid_rows.loc[invalid_rows["_Invalid_Volume"]].iterrows():
        anomalies.append(_issue_record(row, "INVALID_VOLUME"))

    coverage = []
    for symbol, stock in data.groupby("Symbol", sort=True):
        stock = stock.sort_values("Date").drop_duplicates("Date", keep="last")
        stock["Month"] = stock["Date"].dt.to_period("M")
        stock = stock.drop_duplicates("Month", keep="last").reset_index(drop=True)
        stock["Previous_Date"] = stock["Date"].shift()
        stock["Previous_Close"] = stock["Close"].shift()
        stock["Close_Ratio"] = stock["Close"] / stock["Previous_Close"]
        extreme = (
            (stock["Close_Ratio"] < EXTREME_RATIO_MIN)
            | (stock["Close_Ratio"] > EXTREME_RATIO_MAX)
        )
        high_low_ratio = stock["High"] / stock["Low"]
        wide_range = high_low_ratio > EXTREME_HIGH_LOW_RATIO
        ordinals = stock["Month"].map(lambda month: month.ordinal)
        gaps = ordinals.diff().sub(1).clip(lower=0).fillna(0).astype(int)

        for row in stock.loc[extreme].itertuples(index=False):
            anomalies.append(
                {
                    "Symbol": symbol,
                    "Issue": "EXTREME_MONTHLY_CLOSE_RATIO",
                    "Previous_Date": row.Previous_Date,
                    "Date": row.Date,
                    "Previous_Close": row.Previous_Close,
                    "Close": row.Close,
                    "Metric": row.Close_Ratio,
                    "Price_Source": row.Price_Source,
                }
            )
        for index, row in stock.loc[wide_range].iterrows():
            anomalies.append(
                {
                    "Symbol": symbol,
                    "Issue": "EXTREME_MONTHLY_HIGH_LOW_RATIO",
                    "Previous_Date": pd.NaT,
                    "Date": row["Date"],
                    "Previous_Close": np.nan,
                    "Close": row["Close"],
                    "Metric": high_low_ratio.loc[index],
                    "Price_Source": row["Price_Source"],
                }
            )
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
                    "Metric": int(gaps.loc[index]),
                    "Price_Source": row["Price_Source"],
                }
            )

        invalid_ohlc_count = invalid_ohlc_counts.get(symbol, 0)
        invalid_volume_count = invalid_volume_counts.get(symbol, 0)
        unresolved_action_count = int(symbol in unresolved_actions)
        extreme_count = int(extreme.sum())
        wide_count = int(wide_range.sum())
        missing_months = int(gaps.sum())
        status = (
            REVIEW_REQUIRED
            if extreme_count or wide_count or missing_months
            or invalid_ohlc_count or invalid_volume_count or unresolved_action_count
            else NSE_STRUCTURAL_PASS
        )
        coverage.append(
            {
                "Symbol": symbol,
                "First_Date": stock["Date"].min().date().isoformat(),
                "Last_Date": stock["Date"].max().date().isoformat(),
                "Monthly_Rows": len(stock),
                "Extreme_Monthly_Jumps": extreme_count,
                "Extreme_Monthly_Ranges": wide_count,
                "Missing_Months": missing_months,
                "Invalid_OHLC_Rows": invalid_ohlc_count,
                "Invalid_Volume_Rows": invalid_volume_count,
                "Unresolved_Corporate_Actions": unresolved_action_count,
                "Quality_Status": status,
                "Eligible_For_Screener": status == NSE_STRUCTURAL_PASS,
            }
        )

    coverage_frame = pd.DataFrame(
        coverage,
        columns=[
            "Symbol", "First_Date", "Last_Date", "Monthly_Rows",
            "Extreme_Monthly_Jumps", "Extreme_Monthly_Ranges", "Missing_Months",
            "Invalid_OHLC_Rows", "Invalid_Volume_Rows",
            "Unresolved_Corporate_Actions", "Quality_Status",
            "Eligible_For_Screener",
        ],
    )
    anomaly_frame = pd.DataFrame(
        anomalies,
        columns=[
            "Symbol", "Issue", "Previous_Date", "Date", "Previous_Close",
            "Close", "Metric", "Price_Source",
        ],
    )
    if not data.empty and not coverage_frame.empty:
        status_map = coverage_frame.set_index("Symbol")["Quality_Status"]
        data["Price_Quality_Status"] = data["Symbol"].map(status_map)
    else:
        data["Price_Quality_Status"] = pd.Series(dtype=str)
    return data.drop(columns=["Month"], errors="ignore"), coverage_frame, anomaly_frame


def _issue_record(row: pd.Series, issue: str) -> dict:
    return {
        "Symbol": row["Symbol"],
        "Issue": issue,
        "Previous_Date": pd.NaT,
        "Date": row["Date"],
        "Previous_Close": np.nan,
        "Close": row["Close"],
        "Metric": np.nan,
        "Price_Source": row["Price_Source"],
    }
