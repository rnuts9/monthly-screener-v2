from __future__ import annotations

from pathlib import Path

import pandas as pd

EVENT_COLUMNS = [
    "Market", "Strategy", "Symbol", "Event_Type", "Signal_Month",
    "Execution_Month", "Execution_Date", "Execution_Price",
]
EVENT_KEY = [
    "Market", "Strategy", "Symbol", "Event_Type", "Signal_Month", "Execution_Month"
]


def derive_challenger_events(indicators: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Track Strategy B using only its source next-open entry and EMA21 exit rules."""
    events, active = [], []
    eligible = indicators[indicators["Market"].isin(["US", "NSE"])]
    for (market, symbol), stock in eligible.groupby(["Market", "Symbol"], sort=False):
        stock = stock.sort_values("Date").reset_index(drop=True)
        position = None
        for index in range(len(stock) - 1):
            row, next_row = stock.iloc[index], stock.iloc[index + 1]
            month = pd.Period(row["Date"], freq="M")
            next_month = pd.Period(next_row["Date"], freq="M")
            if next_month != month + 1:
                continue
            if position is not None and row["Close"] < row["EMA21"]:
                events.append(
                    {
                        "Market": market, "Strategy": "Coppock Challenger",
                        "Symbol": symbol, "Event_Type": "EXIT",
                        "Signal_Month": str(month), "Execution_Month": str(next_month),
                        "Execution_Date": next_row["Date"],
                        "Execution_Price": float(next_row["Open"]),
                    }
                )
                position = None
            if position is None and bool(row["Coppock_Challenger_Signal"]):
                position = {
                    "Market": market, "Strategy": "Coppock Challenger",
                    "Symbol": symbol, "Signal_Month": str(month),
                    "Execution_Month": str(next_month),
                    "Execution_Date": next_row["Date"],
                    "Execution_Price": float(next_row["Open"]),
                    "Entry_Price": float(next_row["Open"]),
                }
                events.append(
                    {
                        **{key: position[key] for key in (
                            "Market", "Strategy", "Symbol", "Signal_Month",
                            "Execution_Month", "Execution_Date",
                        )},
                        "Event_Type": "ENTRY",
                        "Execution_Price": position["Execution_Price"],
                    }
                )
        if position is not None:
            latest = stock.iloc[-1]
            active.append(
                {
                    **position,
                    "Last_Date": latest["Date"],
                    "Last_Close": float(latest["Close"]),
                    "Unrealized_Return_Pct": (
                        float(latest["Close"]) / position["Entry_Price"] - 1
                    ) * 100,
                }
            )
    event_frame = pd.DataFrame(events, columns=EVENT_COLUMNS)
    if not event_frame.empty:
        event_frame = event_frame.drop_duplicates(EVENT_KEY, keep="last").sort_values(
            ["Execution_Month", "Market", "Symbol", "Event_Type"]
        )
    active_frame = pd.DataFrame(active)
    if not active_frame.empty:
        active_frame = active_frame.sort_values(["Market", "Symbol"])
    return event_frame.reset_index(drop=True), active_frame.reset_index(drop=True)


def persist_tracker(
    indicators: pd.DataFrame,
    tracker_dir: Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    events, active = derive_challenger_events(indicators)
    tracker_dir.mkdir(parents=True, exist_ok=True)
    history_path = tracker_dir / "event_history.csv"
    if history_path.exists():
        previous = pd.read_csv(history_path)
        combined = pd.concat([previous, events], ignore_index=True)
        if not combined.empty:
            combined = combined.drop_duplicates(EVENT_KEY, keep="last")
            combined = combined.sort_values(
                ["Execution_Month", "Market", "Symbol", "Event_Type"]
            )
    else:
        combined = events
    combined.to_csv(history_path, index=False)
    active.to_csv(tracker_dir / "current_positions.csv", index=False)
    return combined, active
