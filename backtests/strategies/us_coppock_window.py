from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from data.scripts.paths import DATASETS, ROOT
from screener.strategies.coppock import calculate_indicators

RESULTS = ROOT / "backtests" / "results"
TRADE_COLUMNS = [
    "Market", "Strategy", "Symbol", "Signal_Month", "Entry_Month",
    "Entry_Date", "Entry_Price", "Signal_Close", "Signal_EMA21",
    "Signal_Coppock", "Exit_Signal_Month", "Exit_Month", "Exit_Date",
    "Exit_Price", "Exit_Reason", "Return_Pct", "Holding_Months",
    "Status", "Mark_Date", "Mark_Price",
]


def run_windowed_backtest(
    indicators: pd.DataFrame,
    signal_start: str = "2022-01",
    signal_end: str = "2025-11",
    liquidation_month: str = "2026-11",
) -> tuple[pd.DataFrame, dict]:
    """Run base Coppock entries with next-open EMA exits and cutoff liquidation."""
    required = {
        "Date", "Symbol", "Open", "Close", "EMA21", "Coppock",
        "Monthly_Coppock_Signal",
    }
    missing = required.difference(indicators.columns)
    if missing:
        raise ValueError(f"Indicators missing required columns: {sorted(missing)}")

    start = pd.Period(signal_start, freq="M")
    end = pd.Period(signal_end, freq="M")
    cutoff = pd.Period(liquidation_month, freq="M")
    if start > end:
        raise ValueError("signal_start must be on or before signal_end.")
    if end >= cutoff:
        raise ValueError("The final signal month must precede the liquidation month.")

    data = indicators.copy()
    data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
    data = data.dropna(subset=["Date", "Symbol"]).copy()
    data["Month"] = data["Date"].dt.to_period("M")
    data = data.loc[data["Month"] <= cutoff].sort_values(["Symbol", "Date"])
    data = data.drop_duplicates(["Symbol", "Month"], keep="last")
    data["History_Months"] = data.groupby("Symbol").cumcount() + 1

    in_window = data["Month"].between(start, end)
    signal_mask = data["Monthly_Coppock_Signal"].fillna(False).astype(bool)
    signal_mask &= data["History_Months"] >= 25
    eligible_signals = int((in_window & signal_mask).sum())

    trades: list[dict] = []
    skipped_signals = 0
    ignored_signals_open_position = 0
    for symbol, stock in data.groupby("Symbol", sort=False):
        stock = stock.reset_index(drop=True)
        position = None

        for index in range(len(stock)):
            row = stock.iloc[index]
            month = row["Month"]
            next_row = stock.iloc[index + 1] if index + 1 < len(stock) else None
            consecutive_month = (
                next_row is not None and next_row["Month"] == month + 1
            )

            if (
                position is not None
                and consecutive_month
                and float(row["Close"]) < float(row["EMA21"])
            ):
                exit_price = float(next_row["Open"])
                if pd.isna(exit_price) or exit_price <= 0:
                    raise ValueError(
                        f"{symbol} has no valid next-month open for its EMA21 exit."
                    )
                trades.append(
                    _trade_record(
                        symbol, position, row, next_row, exit_price,
                        "CLOSED", "Monthly close below EMA21; sold next month's open",
                    )
                )
                position = None

            if start <= month <= end and bool(row["Monthly_Coppock_Signal"]) and (
                int(row["History_Months"]) >= 25
            ):
                if position is not None:
                    ignored_signals_open_position += 1
                elif not consecutive_month or pd.isna(next_row["Open"]) or float(
                    next_row["Open"]
                ) <= 0:
                    skipped_signals += 1
                else:
                    position = {
                        "Market": str(row.get("Market", "US")),
                        "Symbol": str(symbol),
                        "Signal_Month": str(month),
                        "Entry_Month": str(next_row["Month"]),
                        "Entry_Date": next_row["Date"],
                        "Entry_Price": float(next_row["Open"]),
                        "Signal_Close": float(row["Close"]),
                        "Signal_EMA21": float(row["EMA21"]),
                        "Signal_Coppock": float(row["Coppock"]),
                    }

        if position is None:
            continue

        cutoff_rows = stock.loc[stock["Month"] == cutoff]
        if cutoff_rows.empty:
            latest = stock.iloc[-1]
            trades.append(
                {
                    **position,
                    "Exit_Signal_Month": "",
                    "Exit_Month": "",
                    "Exit_Date": pd.NaT,
                    "Exit_Price": np.nan,
                    "Exit_Reason": "No price available at liquidation cutoff",
                    "Return_Pct": np.nan,
                    "Holding_Months": np.nan,
                    "Status": "UNPRICED_AT_CUTOFF",
                    "Mark_Date": latest["Date"],
                    "Mark_Price": float(latest["Close"]),
                }
            )
            continue

        last = cutoff_rows.iloc[-1]
        exit_price = float(last["Close"])
        trades.append(
            {
                **position,
                "Exit_Signal_Month": "",
                "Exit_Month": str(cutoff),
                "Exit_Date": last["Date"],
                "Exit_Price": exit_price,
                "Exit_Reason": f"Forced liquidation at {cutoff} close",
                "Return_Pct": (exit_price / position["Entry_Price"] - 1) * 100,
                "Holding_Months": (
                    cutoff - pd.Period(position["Entry_Month"], freq="M")
                ).n,
                "Status": "FORCED_LIQUIDATION",
                "Mark_Date": pd.NaT,
                "Mark_Price": np.nan,
            }
        )

    trades_frame = pd.DataFrame(trades, columns=TRADE_COLUMNS)
    if not trades_frame.empty:
        trades_frame = trades_frame.sort_values(
            ["Entry_Month", "Symbol"]
        ).reset_index(drop=True)
    priced = trades_frame.loc[
        trades_frame["Status"].isin(["CLOSED", "FORCED_LIQUIDATION"])
    ]
    returns = pd.to_numeric(priced["Return_Pct"], errors="coerce").dropna()
    winners = returns[returns > 0]
    losers = returns[returns < 0]
    gross_loss = abs(float(losers.sum()))
    unpriced = trades_frame.loc[
        trades_frame["Status"] == "UNPRICED_AT_CUTOFF"
    ]
    unpriced_details = "; ".join(
        f"{row.Symbol} (last mark {pd.to_datetime(row.Mark_Date).date()}: "
        f"{float(row.Mark_Price):.2f})"
        for row in unpriced.itertuples()
    )
    summary = {
        "Market": "US",
        "Strategy": "Monthly Coppock (zero-cross + close above EMA21)",
        "Signal_Window": f"{start} to {end} inclusive",
        "Execution": "Next calendar month's open",
        "Exit_Rule": "Monthly close below EMA21; sell next consecutive month's open",
        "Liquidation_Cutoff": f"{cutoff} close",
        "Eligible_Signals": eligible_signals,
        "Executed_Entries": len(trades_frame),
        "Ignored_Signals_Position_Open": ignored_signals_open_position,
        "Skipped_Signals_No_Executable_Open": skipped_signals,
        "Natural_Exits": int((trades_frame["Status"] == "CLOSED").sum()),
        "Forced_Liquidations": int(
            (trades_frame["Status"] == "FORCED_LIQUIDATION").sum()
        ),
        "Unpriced_At_Cutoff": int(
            (trades_frame["Status"] == "UNPRICED_AT_CUTOFF").sum()
        ),
        "Unpriced_Details": unpriced_details,
        "Priced_Trades": len(returns),
        "Winning_Trades": len(winners),
        "Losing_Trades": len(losers),
        "Breakeven_Trades": int((returns == 0).sum()),
        "Win_Rate_Pct": len(winners) / len(returns) * 100 if len(returns) else np.nan,
        "Mean_Trade_Return_Pct": returns.mean() if len(returns) else np.nan,
        "Median_Trade_Return_Pct": returns.median() if len(returns) else np.nan,
        "Average_Winner_Pct": winners.mean() if len(winners) else np.nan,
        "Average_Loser_Pct": losers.mean() if len(losers) else np.nan,
        "Profit_Factor": (
            float(winners.sum()) / gross_loss if gross_loss else np.nan
        ),
        "Best_Trade_Pct": returns.max() if len(returns) else np.nan,
        "Worst_Trade_Pct": returns.min() if len(returns) else np.nan,
        "Mean_Holding_Months": (
            priced["Holding_Months"].mean() if len(priced) else np.nan
        ),
    }
    return trades_frame, summary


def _trade_record(
    symbol: str,
    position: dict,
    exit_signal: pd.Series,
    execution: pd.Series,
    exit_price: float,
    status: str,
    reason: str,
) -> dict:
    exit_month = execution["Month"]
    entry_month = pd.Period(position["Entry_Month"], freq="M")
    return {
        **position,
        "Exit_Signal_Month": str(exit_signal["Month"]),
        "Exit_Month": str(exit_month),
        "Exit_Date": execution["Date"],
        "Exit_Price": exit_price,
        "Exit_Reason": reason,
        "Return_Pct": (exit_price / position["Entry_Price"] - 1) * 100,
        "Holding_Months": (exit_month - entry_month).n,
        "Status": status,
        "Mark_Date": pd.NaT,
        "Mark_Price": np.nan,
    }


def run_us_backtest(
    dataset: Path = DATASETS / "us_monthly.csv",
    results_dir: Path = RESULTS,
    signal_start: str = "2022-01",
    signal_end: str = "2025-11",
    liquidation_month: str = "2026-11",
) -> tuple[pd.DataFrame, dict, Path]:
    frame = pd.read_csv(dataset, parse_dates=["Date"])
    cutoff = pd.Period(liquidation_month, freq="M")
    frame = frame.loc[
        pd.to_datetime(frame["Date"], errors="coerce").dt.to_period("M") <= cutoff
    ].copy()
    indicators = calculate_indicators(frame, "US")
    trades, summary = run_windowed_backtest(
        indicators, signal_start, signal_end, liquidation_month
    )

    results_dir.mkdir(parents=True, exist_ok=True)
    stem = f"us_coppock_{signal_start}_to_{signal_end}_exit_{liquidation_month}"
    trades.to_csv(results_dir / f"{stem}_trades.csv", index=False)
    pd.DataFrame([summary]).to_csv(results_dir / f"{stem}_summary.csv", index=False)
    report_path = results_dir / f"{stem}_report.md"
    report_path.write_text(_render_report(summary), encoding="utf-8")
    return trades, summary, report_path


def _render_report(summary: dict) -> str:
    def show(key: str, suffix: str = "") -> str:
        value = summary[key]
        return "N/A" if pd.isna(value) else f"{float(value):,.2f}{suffix}"

    cutoff_label = summary["Liquidation_Cutoff"]
    return f"""# US Coppock backtest: {summary['Signal_Window']}

**Data through:** {summary['Liquidation_Cutoff']}

**Entry rule:** Monthly Coppock crosses from at/below zero to above zero, and monthly close is above EMA21. Minimum history is 25 monthly bars.

**Entry execution:** Next calendar month's open.

**Exit:** A monthly close below EMA21 exits at the next consecutive calendar month's open. All remaining priced positions are force-liquidated at the {cutoff_label}.

## Results

| Metric | Result |
|---|---:|
| Eligible entry signals | {summary['Eligible_Signals']:,} |
| Executed entries | {summary['Executed_Entries']:,} |
| Signals ignored while a position was open | {summary['Ignored_Signals_Position_Open']:,} |
| Signals without a consecutive next-month open | {summary['Skipped_Signals_No_Executable_Open']:,} |
| Natural EMA21 exits | {summary['Natural_Exits']:,} |
| Forced cutoff liquidations | {summary['Forced_Liquidations']:,} |
| Unpriced at cutoff | {summary['Unpriced_At_Cutoff']:,}{f" ({summary['Unpriced_Details']})" if summary['Unpriced_Details'] else ""} |
| Priced trades | {summary['Priced_Trades']:,} |
| Winning / losing / breakeven | {summary['Winning_Trades']:,} / {summary['Losing_Trades']:,} / {summary['Breakeven_Trades']:,} |
| Win rate | {show('Win_Rate_Pct', '%')} |
| Mean / median trade return | {show('Mean_Trade_Return_Pct', '%')} / {show('Median_Trade_Return_Pct', '%')} |
| Average winner / loser | {show('Average_Winner_Pct', '%')} / {show('Average_Loser_Pct', '%')} |
| Profit factor | {show('Profit_Factor')} |
| Best / worst trade | {show('Best_Trade_Pct', '%')} / {show('Worst_Trade_Pct', '%')} |
| Mean holding period | {show('Mean_Holding_Months', ' months')} |

Returns are unweighted per-trade price returns, not portfolio returns. They exclude transaction costs, slippage, dividends, and taxes. The universe is the current US listing snapshot and does not include historical delisted constituents, so survivorship bias is present.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the US base Coppock windowed backtest.")
    parser.add_argument("--signal-start", default="2022-01")
    parser.add_argument("--signal-end", default="2025-11")
    parser.add_argument("--liquidation-month", default="2026-11")
    args = parser.parse_args()
    _, summary, report_path = run_us_backtest(
        signal_start=args.signal_start,
        signal_end=args.signal_end,
        liquidation_month=args.liquidation_month,
    )
    print(pd.Series(summary).to_string())
    print(f"\nReport: {report_path}")


if __name__ == "__main__":
    main()
