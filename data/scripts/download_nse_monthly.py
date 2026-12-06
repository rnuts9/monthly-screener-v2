from __future__ import annotations

import argparse
import math
import os
import time
import zipfile
from datetime import date, timedelta
from io import BytesIO

import numpy as np
import pandas as pd
import requests

from data.scripts.paths import DATASETS, LOGS, OUTPUT_COLUMNS, UNIVERSES
from data.scripts.nse_corporate_actions import (
    ACTION_COLUMNS,
    NSE_HEADERS,
    apply_corporate_actions,
    fetch_corporate_actions,
    prepare_actions,
    unresolved_action_symbols,
)
from data.scripts.nse_data_quality import (
    NSE_SOURCE,
    audit_nse_prices,
)

START = date(2020, 1, 1)
DAILY_HISTORY_START = date(2019, 12, 1)
LEGACY_CUTOVER = date(2024, 7, 8)
HEADERS = NSE_HEADERS
NSE_OUTPUT_COLUMNS = [
    *OUTPUT_COLUMNS, "ISIN", "Price_Adjustment_Factor",
    "Volume_Adjustment_Factor", "Dividend_Adjustment_Factor",
    "Price_Source", "Price_Quality_Status",
]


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
            "ISIN": "ISIN",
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
    if "ISIN" not in frame:
        frame["ISIN"] = ""
    frame["ISIN"] = frame["ISIN"].fillna("").astype(str).str.strip()
    return frame.dropna(subset=["Date", "Symbol", "Open", "High", "Low", "Close"])[
        ["Date", "Symbol", "ISIN", "Open", "High", "Low", "Close", "Volume"]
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
    for column in (
        "Price_Adjustment_Factor", "Volume_Adjustment_Factor",
        "Dividend_Adjustment_Factor",
    ):
        if column not in data:
            data[column] = 1.0
        data[column] = pd.to_numeric(data[column], errors="coerce").fillna(1.0)
    if "ISIN" not in data:
        data["ISIN"] = ""
    data["ISIN"] = data["ISIN"].fillna("").astype(str)
    return data[NSE_OUTPUT_COLUMNS]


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


def _last_completed_month_end() -> date:
    first_of_month = date.today().replace(day=1)
    return first_of_month - timedelta(days=1)


def _next_month_start(latest: pd.Timestamp) -> date:
    return (latest.to_period("M") + 1).start_time.date()


def _fetch_daily(
    session: requests.Session,
    start: date,
    end: date,
) -> tuple[pd.DataFrame, list[dict[str, str]]]:
    rows: list[pd.DataFrame] = []
    failures: list[dict[str, str]] = []
    days = pd.date_range(start, end, freq="B")
    for index, day in enumerate(days, start=1):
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
        if index % 250 == 0:
            print(f"Checked {index:,}/{len(days):,} NSE archive dates...")
    daily = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    return daily, failures


def _monthly_from_daily(daily: pd.DataFrame) -> pd.DataFrame:
    if daily.empty:
        return pd.DataFrame(columns=NSE_OUTPUT_COLUMNS)
    data = daily.copy()
    data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
    price_columns = ["Open", "High", "Low", "Close"]
    for column in price_columns + ["Volume"]:
        data[column] = pd.to_numeric(data[column], errors="coerce")
    prices = data[price_columns]
    invalid = (
        data["Date"].isna()
        | data["Symbol"].isna()
        | prices.isna().any(axis=1)
        | ~np.isfinite(prices).all(axis=1)
        | (prices <= 0).any(axis=1)
        | (prices["High"] < prices[["Open", "Close", "Low"]].max(axis=1))
        | (prices["Low"] > prices[["Open", "Close", "High"]].min(axis=1))
        | data["Volume"].isna()
        | ~np.isfinite(data["Volume"])
        | (data["Volume"] < 0)
    )
    if invalid.any():
        examples = data.loc[invalid, ["Date", "Symbol"]].head(5).to_dict("records")
        raise ValueError(
            "Cannot aggregate invalid NSE daily bars: "
            f"{int(invalid.sum())} invalid row(s), examples={examples}"
        )
    current_month = pd.Timestamp(date.today()).to_period("M")
    data = data.loc[
        data["Date"].notna()
        & (data["Date"].dt.to_period("M") < current_month)
        & (data["Date"].dt.date >= START)
    ].sort_values(["Symbol", "Date"])
    if data.empty:
        return pd.DataFrame(columns=NSE_OUTPUT_COLUMNS)
    for column in (
        "Price_Adjustment_Factor", "Volume_Adjustment_Factor",
        "Dividend_Adjustment_Factor",
    ):
        if column not in data:
            data[column] = 1.0
    data["Month"] = data["Date"].dt.to_period("M")
    monthly = (
        data.groupby(["Month", "Symbol"], sort=True)
        .agg(
            Date=("Date", "max"),
            ISIN=("ISIN", "last"),
            Open=("Open", "first"),
            High=("High", "max"),
            Low=("Low", "min"),
            Close=("Close", "last"),
            **{"Adj Close": ("Adj Close", "last")},
            Volume=("Volume", "sum"),
            Price_Adjustment_Factor=("Price_Adjustment_Factor", "last"),
            Volume_Adjustment_Factor=("Volume_Adjustment_Factor", "last"),
            Dividend_Adjustment_Factor=("Dividend_Adjustment_Factor", "last"),
        )
        .reset_index()
        .drop(columns="Month")
    )
    monthly["Price_Source"] = NSE_SOURCE
    monthly["Price_Quality_Status"] = ""
    return normalize_monthly(monthly)


def _raw_action_ids(records: pd.DataFrame) -> pd.Series:
    data = records.copy()
    for column in ("isin", "exDate", "subject"):
        if column not in data:
            data[column] = ""
    dates = pd.to_datetime(data["exDate"], errors="coerce", format="%d-%b-%Y")
    return (
        data["isin"].fillna("").astype(str).str.strip()
        + "|"
        + dates.dt.strftime("%Y-%m-%d").fillna("")
        + "|"
        + data["subject"].fillna("").astype(str).str.strip()
    )


def _incorporate_new_actions(
    previous: pd.DataFrame,
    actions: pd.DataFrame,
) -> pd.DataFrame:
    data = previous.copy()
    processed_dividend_dates: set[tuple[str, pd.Timestamp]] = set()
    for _, action in actions.iterrows():
        event_date = action["exDate"]
        matched_isin = action.get("Matched_ISIN")
        isin = str(
            matched_isin
            if pd.notna(matched_isin) and str(matched_isin).strip()
            else action["isin"]
        )
        before_event = pd.to_datetime(data["Date"], errors="coerce") < event_date
        if action.get("Match_Method") in {"SYMBOL_FALLBACK", "SYMBOL_LINEAGE"}:
            before_event &= data["Symbol"].astype(str).eq(str(action["symbol"]))
        else:
            before_event &= data["ISIN"].astype(str).eq(isin)
        status = action["Action_Status"]
        if status in {"APPLIED_SPLIT", "APPLIED_BONUS", "APPLIED_RIGHTS_TERP"}:
            factor = float(action["Price_Adjustment_Factor"])
            for column in ("Open", "High", "Low", "Close", "Adj Close"):
                data.loc[before_event, column] *= factor
            data.loc[before_event, "Price_Adjustment_Factor"] *= factor
        if status in {"APPLIED_SPLIT", "APPLIED_BONUS"}:
            multiplier = float(action["Share_Multiplier"])
            data.loc[before_event, "Volume"] *= multiplier
            data.loc[before_event, "Volume_Adjustment_Factor"] *= multiplier
        if status == "RECORDED_DIVIDEND":
            dividend_key = (str(action["symbol"]), pd.Timestamp(event_date))
            if dividend_key in processed_dividend_dates:
                continue
            processed_dividend_dates.add(dividend_key)
            combined_factor = action.get("Combined_Dividend_Adjustment_Factor")
            factor = float(
                combined_factor
                if pd.notna(combined_factor)
                else action["Dividend_Adjustment_Factor"]
            )
            data.loc[before_event, "Adj Close"] *= factor
            data.loc[before_event, "Dividend_Adjustment_Factor"] *= factor
    return data


def _save_nse_outputs(
    combined: pd.DataFrame,
    actions: pd.DataFrame,
    failures: list[dict[str, str]],
) -> pd.DataFrame:
    unresolved = unresolved_action_symbols(actions)
    audited, coverage, anomalies = audit_nse_prices(combined, unresolved)
    DATASETS.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    output = DATASETS / "nse_monthly.csv"
    temporary_output = output.with_suffix(".csv.tmp")
    audited.to_csv(temporary_output, index=False)
    coverage.to_csv(LOGS / "nse_price_coverage.csv", index=False)
    anomalies.to_csv(LOGS / "nse_price_review.csv", index=False)
    actions.to_csv(LOGS / "nse_corporate_actions.csv", index=False)
    actions.loc[actions["Action_Status"].eq("REVIEW_REQUIRED")].to_csv(
        LOGS / "nse_corporate_action_review.csv", index=False
    )
    pd.DataFrame(failures, columns=["Date", "Reason"]).to_csv(
        LOGS / "nse_failed_dates.csv", index=False
    )
    os.replace(temporary_output, output)
    return audited


def _rebuild_corporate_action_history(
    session: requests.Session,
    end: date,
) -> pd.DataFrame:
    download_start = DAILY_HISTORY_START
    daily, failures = _fetch_daily(session, download_start, end)
    if failures:
        pd.DataFrame(failures).to_csv(LOGS / "nse_failed_dates.csv", index=False)
        raise RuntimeError(
            "Refusing to replace NSE data after failed archive requests; "
            f"{len(failures)} daily archives failed."
        )
    if daily.empty:
        raise RuntimeError("No NSE daily archives were downloaded for the rebuild.")
    records = fetch_corporate_actions(session, START, end)
    adjusted, actions = apply_corporate_actions(daily, records)
    adjusted = adjusted.loc[
        pd.to_datetime(adjusted["Date"], errors="coerce").dt.date >= START
    ]
    monthly = _monthly_from_daily(adjusted)
    if monthly.empty:
        raise RuntimeError("No completed NSE monthly data was produced by the rebuild.")
    return _save_nse_outputs(monthly, actions, failures)


def download(
    full_backfill: bool = False,
    repair_new_format: bool = False,
    corporate_action_rebuild: bool = False,
) -> pd.DataFrame:
    if sum((full_backfill, repair_new_format, corporate_action_rebuild)) > 1:
        raise ValueError("Choose only one NSE rebuild mode.")
    session = requests.Session()
    session.headers.update(HEADERS)
    output = DATASETS / "nse_monthly.csv"
    update_universe(session)
    if output.exists():
        previous = pd.read_csv(output, parse_dates=["Date"])
    else:
        previous = pd.DataFrame(columns=NSE_OUTPUT_COLUMNS)
    end = _last_completed_month_end()
    if corporate_action_rebuild or full_backfill:
        return _rebuild_corporate_action_history(session, end)
    if repair_new_format:
        raise ValueError(
            "Partial NSE repairs can mix adjusted and unadjusted history; "
            "use --corporate-action-rebuild."
        )
    if previous.empty:
        raise RuntimeError(
            "No adjusted NSE baseline exists; run --corporate-action-rebuild first."
        )
    if not set(NSE_OUTPUT_COLUMNS).issubset(previous.columns):
        raise RuntimeError(
            "NSE dataset lacks corporate-action adjustment fields; "
            "run --corporate-action-rebuild before monthly updates."
        )
    actions_path = LOGS / "nse_corporate_actions.csv"
    if not actions_path.exists():
        raise RuntimeError(
            "NSE corporate-action ledger is missing; "
            "run --corporate-action-rebuild before monthly updates."
        )
    old_actions = pd.read_csv(actions_path, parse_dates=["exDate"])
    previous["Date"] = pd.to_datetime(previous["Date"], errors="coerce")
    latest = previous["Date"].max()
    if pd.isna(latest):
        raise RuntimeError("NSE adjusted dataset contains no valid dates.")
    next_month = _next_month_start(latest)
    records = fetch_corporate_actions(session, START, end)
    symbols = set(previous["Symbol"].astype(str))
    isins = set(previous["ISIN"].dropna().astype(str)) - {""}
    current_actions = prepare_actions(records)
    current_actions = current_actions.loc[
        current_actions["symbol"].isin(symbols)
        | current_actions["isin"].isin(isins)
    ]
    old_ids = set(old_actions["Action_Id"].astype(str))
    current_ids = set(current_actions["Action_Id"].astype(str))
    missing_ids = old_ids - current_ids
    if missing_ids:
        raise RuntimeError(
            "NSE corporate-action history changed: "
            f"{len(missing_ids)} previously recorded actions are absent. "
            "Review the official action feed and run a full rebuild."
        )
    prior_by_id = old_actions.set_index("Action_Id")
    current_by_id = current_actions.set_index("Action_Id")
    for action_id in sorted(old_ids):
        prior = prior_by_id.loc[action_id]
        current = current_by_id.loc[action_id]
        for column in (
            "Action_Type", "Share_Multiplier", "Rights_Share_Ratio",
            "Rights_Issue_Price", "Dividend_Amount",
        ):
            old_value, new_value = prior[column], current[column]
            if pd.isna(old_value) or pd.isna(new_value):
                continue
            if isinstance(old_value, str) or isinstance(new_value, str):
                changed = str(old_value) != str(new_value)
            else:
                changed = not math.isclose(
                    float(old_value), float(new_value), rel_tol=1e-10, abs_tol=1e-12
                )
            if changed:
                raise RuntimeError(
                    "NSE corporate-action terms changed for an existing event; "
                    f"{action_id!r} field {column!r} differs. "
                    "Run --corporate-action-rebuild after reviewing the notice."
                )
    new_actions = current_actions.loc[
        ~current_actions["Action_Id"].astype(str).isin(old_ids)
    ].copy()
    late_supported = new_actions.loc[
        (new_actions["exDate"] <= latest)
        & new_actions["Action_Type"].isin(
            {"SPLIT", "BONUS", "RIGHTS", "DIVIDEND"}
        )
        & new_actions["Action_Status"].eq("READY")
    ]
    if not late_supported.empty:
        raise RuntimeError(
            "NSE disclosed corporate actions effective in already-saved history; "
            f"{len(late_supported)} action(s) require --corporate-action-rebuild."
        )
    if next_month > end:
        if new_actions.empty:
            return _save_nse_outputs(previous, old_actions, [])
        raise RuntimeError(
            "New NSE corporate actions arrived but there is no completed month "
            "to reconcile; run --corporate-action-rebuild."
        )

    daily_start = max(START, next_month - timedelta(days=10))
    daily, failures = _fetch_daily(session, daily_start, end)
    if failures:
        pd.DataFrame(failures).to_csv(LOGS / "nse_failed_dates.csv", index=False)
        raise RuntimeError(
            "Refusing partial NSE monthly update after failed archive requests; "
            f"{len(failures)} daily archives failed."
        )
    action_ids = set(new_actions["Action_Id"].astype(str))
    raw_ids = _raw_action_ids(records)
    new_records = records.loc[raw_ids.isin(action_ids)].copy()
    adjusted_daily, new_ledger = apply_corporate_actions(daily, new_records)
    previous = _incorporate_new_actions(previous, new_ledger)
    new_monthly = _monthly_from_daily(adjusted_daily)
    new_monthly = new_monthly.loc[
        pd.to_datetime(new_monthly["Date"], errors="coerce").ge(
            pd.Timestamp(next_month)
        )
    ]
    ledger = pd.concat([old_actions, new_ledger], ignore_index=True)
    ledger = ledger.drop_duplicates("Action_Id", keep="last").reindex(
        columns=ACTION_COLUMNS
    )
    combined = normalize_monthly(
        pd.concat([previous, new_monthly], ignore_index=True)
    )
    return _save_nse_outputs(combined, ledger, failures)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--full-backfill", action="store_true")
    parser.add_argument(
        "--repair-new-format",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--corporate-action-rebuild",
        action="store_true",
        help="Rebuild all NSE monthly history from official daily bars and actions.",
    )
    args = parser.parse_args()
    result = download(
        args.full_backfill, args.repair_new_format, args.corporate_action_rebuild
    )
    print(f"Saved {len(result):,} NSE monthly rows.")
