from __future__ import annotations

from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from data.scripts.paths import DATASETS, LOGS

MARKETS = {
    "US": "us_monthly.csv",
    "NSE": "nse_monthly.csv",
    "CRYPTO": "crypto_monthly.csv",
}
REQUIRED = ["Date", "Symbol", "Open", "High", "Low", "Close", "Volume"]
PRICE_COLUMNS = ["Open", "High", "Low", "Close"]


def expected_last_completed_month(today: date | None = None) -> pd.Period:
    current_date = today or pd.Timestamp.now(tz=ZoneInfo("Asia/Kolkata")).date()
    return pd.Timestamp(current_date).to_period("M") - 1


def validate_frames(
    datasets: dict[str, pd.DataFrame],
    expected_month: pd.Period | None = None,
) -> pd.DataFrame:
    expected = expected_month or expected_last_completed_month()
    reports = []
    for market, filename in MARKETS.items():
        frame = datasets.get(market)
        if frame is None:
            reports.append(
                {
                    "Market": market, "Rows": 0, "Symbols": 0,
                    "First_Date": "", "Last_Date": "",
                    "Duplicate_Keys": 0, "Duplicate_Months": 0, "Invalid_OHLC": 0,
                    "Negative_Volume": 0, "Missing_Month_Gaps": 0,
                    "Status": "MISSING_FILE",
                }
            )
            continue
        missing_columns = [column for column in REQUIRED if column not in frame.columns]
        if missing_columns:
            reports.append(
                {
                    "Market": market, "Rows": len(frame), "Symbols": 0,
                    "First_Date": "", "Last_Date": "",
                    "Duplicate_Keys": 0, "Duplicate_Months": 0, "Invalid_OHLC": 0,
                    "Negative_Volume": 0, "Missing_Month_Gaps": 0,
                    "Status": "MISSING_COLUMNS:" + ",".join(missing_columns),
                }
            )
            continue
        data = frame.copy()
        data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
        for column in PRICE_COLUMNS + ["Volume"]:
            data[column] = pd.to_numeric(data[column], errors="coerce")
        duplicate_count = int(data.duplicated(["Date", "Symbol"]).sum())
        data["Month"] = data["Date"].dt.to_period("M")
        duplicate_months = int(data.duplicated(["Month", "Symbol"]).sum())
        prices = data[PRICE_COLUMNS]
        invalid = (
            prices.isna().any(axis=1)
            | (prices <= 0).any(axis=1)
            | (prices["High"] < prices[["Open", "Close", "Low"]].max(axis=1))
            | (prices["Low"] > prices[["Open", "Close", "High"]].min(axis=1))
        )
        negative_volume = int((data["Volume"] < 0).sum())
        gaps = 0
        for _, group in data.groupby("Symbol"):
            months = (
                group["Date"].dropna().dt.to_period("M")
                .drop_duplicates().sort_values()
            )
            if len(months) > 1:
                gaps += max(
                    0, months.iloc[-1].ordinal - months.iloc[0].ordinal + 1 - len(months)
                )
        first_date = data["Date"].min()
        last_date = data["Date"].max()
        last_month = last_date.to_period("M") if pd.notna(last_date) else None
        invalid_identity = data["Date"].isna().any() or data["Symbol"].isna().any()
        if not invalid_identity:
            invalid_identity = data["Symbol"].astype(str).str.strip().eq("").any()
        status = "PASS"
        if (
            data.empty or duplicate_count or duplicate_months or int(invalid.sum()) or negative_volume
            or last_month is None or last_month != expected
            or invalid_identity
        ):
            status = "FAIL"
        reports.append(
            {
                "Market": market,
                "Rows": len(data),
                "Symbols": int(data["Symbol"].nunique()),
                "First_Date": first_date.date().isoformat() if pd.notna(first_date) else "",
                "Last_Date": last_date.date().isoformat() if pd.notna(last_date) else "",
                "Expected_Last_Completed_Month": str(expected),
                "Duplicate_Keys": duplicate_count,
                "Duplicate_Months": duplicate_months,
                "Invalid_OHLC": int(invalid.sum()),
                "Negative_Volume": negative_volume,
                "Missing_Month_Gaps": gaps,
                "Status": status,
            }
        )
    return pd.DataFrame(reports)


def validate_datasets(
    data_dir: Path = DATASETS,
    logs_dir: Path = LOGS,
    expected_month: pd.Period | None = None,
) -> pd.DataFrame:
    datasets = {}
    for market, filename in MARKETS.items():
        path = data_dir / filename
        datasets[market] = pd.read_csv(path) if path.exists() else None
    report = validate_frames(datasets, expected_month)
    logs_dir.mkdir(parents=True, exist_ok=True)
    report.to_csv(logs_dir / "quality_report.csv", index=False)
    for market, filename in MARKETS.items():
        frame = datasets[market]
        if frame is None or not set(REQUIRED).issubset(frame.columns):
            continue
        data = frame.copy()
        data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
        for column in PRICE_COLUMNS:
            data[column] = pd.to_numeric(data[column], errors="coerce")
        prices = data[PRICE_COLUMNS]
        invalid = (
            prices.isna().any(axis=1)
            | (prices <= 0).any(axis=1)
            | (prices["High"] < prices[["Open", "Close", "Low"]].max(axis=1))
            | (prices["Low"] > prices[["Open", "Close", "High"]].min(axis=1))
        )
        data.loc[invalid, ["Date", "Symbol"] + PRICE_COLUMNS].assign(
            Market=market
        ).to_csv(logs_dir / f"invalid_ohlc_{market.lower()}.csv", index=False)
    if not (report["Status"] == "PASS").all():
        failed = report.loc[report["Status"] != "PASS", ["Market", "Status"]]
        raise RuntimeError(f"Dataset validation failed:\n{failed.to_string(index=False)}")
    return report


if __name__ == "__main__":
    print(validate_datasets().to_string(index=False))
