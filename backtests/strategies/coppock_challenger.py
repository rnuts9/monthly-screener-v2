from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from data.scripts.paths import DATASETS, ROOT
from screener.strategies.coppock import calculate_indicators


def backtest_market(
    frame: pd.DataFrame, market: str, precomputed_indicators: bool = False
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Backtest Strategy B with next-month-open execution and EMA21 exits."""
    indicators = frame.copy() if precomputed_indicators else calculate_indicators(frame, market)
    trades, monthly_returns = [], []
    for symbol, stock in indicators.groupby("Symbol", sort=False):
        stock = stock.sort_values("Date").reset_index(drop=True)
        position = None
        for index in range(len(stock) - 1):
            row, next_row = stock.iloc[index], stock.iloc[index + 1]
            month = pd.Period(row["Date"], freq="M")
            next_month = pd.Period(next_row["Date"], freq="M")
            if next_month != month + 1:
                continue
            if position is not None and row["Close"] < row["EMA21"]:
                exit_price = float(next_row["Open"])
                trades.append(
                    _trade_record(market, symbol, position, row, next_row, exit_price, "CLOSED")
                )
                position = None
            if position is None and bool(row["Coppock_Challenger_Signal"]):
                position = {
                    "Signal_Month": str(month),
                    "Entry_Month": str(next_month),
                    "Entry_Date": next_row["Date"],
                    "Entry_Price": float(next_row["Open"]),
                    "Signal_Close": float(row["Close"]),
                    "Signal_EMA21": float(row["EMA21"]),
                    "Signal_Coppock": float(row["Coppock"]),
                }
        if position is not None:
            final = stock.iloc[-1]
            trades.append(
                {
                    "Market": market, "Strategy": "Coppock Challenger",
                    "Symbol": symbol, **position,
                    "Exit_Signal_Month": "", "Exit_Month": "",
                    "Exit_Date": pd.NaT, "Exit_Price": np.nan,
                    "Exit_Reason": "Open at dataset end; marked, not force-liquidated",
                    "Return_Pct": (float(final["Close"]) / position["Entry_Price"] - 1) * 100,
                    "Holding_Months": (
                        pd.Period(final["Date"], freq="M")
                        - pd.Period(position["Entry_Month"], freq="M")
                    ).n + 1,
                    "Status": "OPEN",
                    "Mark_Date": final["Date"],
                    "Mark_Price": float(final["Close"]),
                }
            )
    trade_columns = [
        "Market", "Strategy", "Symbol", "Signal_Month", "Entry_Month",
        "Entry_Date", "Entry_Price", "Signal_Close", "Signal_EMA21",
        "Signal_Coppock", "Exit_Signal_Month", "Exit_Month", "Exit_Date",
        "Exit_Price", "Exit_Reason", "Return_Pct", "Holding_Months",
        "Status", "Mark_Date", "Mark_Price",
    ]
    trades_frame = pd.DataFrame(trades, columns=trade_columns)
    if not trades_frame.empty:
        trades_frame = trades_frame.sort_values(["Entry_Month", "Symbol"]).reset_index(drop=True)
    monthly_frame = _monthly_returns(trades_frame, indicators)
    return trades_frame, monthly_frame


def _trade_record(market, symbol, position, exit_signal, execution, exit_price, status):
    entry_price = position["Entry_Price"]
    return {
        "Market": market, "Strategy": "Coppock Challenger", "Symbol": symbol,
        **position,
        "Exit_Signal_Month": str(pd.Period(exit_signal["Date"], freq="M")),
        "Exit_Month": str(pd.Period(execution["Date"], freq="M")),
        "Exit_Date": execution["Date"], "Exit_Price": exit_price,
        "Exit_Reason": "Monthly Close below EMA21; sold next month's Open",
        "Return_Pct": (exit_price / entry_price - 1) * 100,
        "Holding_Months": (
            pd.Period(execution["Date"], freq="M")
            - pd.Period(position["Entry_Month"], freq="M")
        ).n + 1,
        "Status": status, "Mark_Date": pd.NaT, "Mark_Price": np.nan,
    }


def _monthly_returns(trades: pd.DataFrame, indicators: pd.DataFrame) -> pd.DataFrame:
    rows = []
    if indicators.empty:
        return pd.DataFrame(columns=["Market", "Month", "Portfolio_Return_Pct", "Active_Positions"])
    for market, market_data in indicators.groupby("Market", sort=False):
        market_trades = trades[trades["Market"] == market]
        market_data = market_data.copy()
        market_data["Month_Period"] = pd.to_datetime(market_data["Date"]).dt.to_period("M")
        months = sorted(market_data["Month_Period"].unique())
        month_rows = {
            symbol: group.set_index("Month_Period").to_dict("index")
            for symbol, group in market_data.groupby("Symbol", sort=False)
        }
        returns_by_month = {month: [] for month in months}
        for trade in market_trades.itertuples(index=False):
            entry_month = pd.Period(trade.Entry_Month, freq="M")
            exit_month = (
                pd.Period(trade.Exit_Month, freq="M")
                if trade.Exit_Month
                else pd.Period(months[-1], freq="M")
            )
            symbol_data = month_rows.get(trade.Symbol, {})
            for month in pd.period_range(entry_month, exit_month, freq="M"):
                current = symbol_data.get(month)
                previous = symbol_data.get(month - 1)
                if current is None:
                    continue
                if month == entry_month:
                    start, end = trade.Entry_Price, float(current["Close"])
                elif trade.Exit_Month and month == exit_month:
                    if previous is None:
                        continue
                    start, end = float(previous["Close"]), trade.Exit_Price
                else:
                    if previous is None:
                        continue
                    start, end = float(previous["Close"]), float(current["Close"])
                if start > 0 and np.isfinite(end):
                    returns_by_month.setdefault(month, []).append((end / start - 1) * 100)
        for month in months:
            returns = returns_by_month[month]
            rows.append(
                {
                    "Market": market, "Month": str(month),
                    "Portfolio_Return_Pct": float(np.mean(returns)) if returns else 0.0,
                    "Active_Positions": len(returns),
                }
            )
    result = pd.DataFrame(rows)
    if not result.empty:
        result["Equity_Curve"] = result.groupby("Market")["Portfolio_Return_Pct"].transform(
            lambda series: (1 + series / 100).cumprod()
        )
        result["Running_Peak"] = result.groupby("Market")["Equity_Curve"].cummax()
        result["Drawdown_Pct"] = (result["Equity_Curve"] / result["Running_Peak"] - 1) * 100
    return result


def run_backtests(
    data_dir: Path = DATASETS,
    output_dir: Path | None = None,
    indicators: pd.DataFrame | None = None,
):
    output_dir = output_dir or ROOT / "backtests" / "results"
    output_dir.mkdir(parents=True, exist_ok=True)
    trades, returns = [], []
    for market, filename in (("US", "us_monthly.csv"), ("NSE", "nse_monthly.csv")):
        if indicators is None:
            data = pd.read_csv(data_dir / filename)
        else:
            data = indicators.loc[indicators["Market"] == market].copy()
        market_trades, market_returns = backtest_market(
            data, market, precomputed_indicators=indicators is not None
        )
        trades.append(market_trades)
        returns.append(market_returns)
    all_trades = pd.concat(trades, ignore_index=True)
    all_returns = pd.concat(returns, ignore_index=True)
    all_trades.to_csv(output_dir / "trades.csv", index=False)
    all_returns.to_csv(output_dir / "monthly_returns.csv", index=False)
    priced = all_trades[all_trades["Status"] == "CLOSED"]
    summary = (
        priced.groupby(["Market", "Strategy"], as_index=False)
        .agg(
            Closed_Trades=("Symbol", "size"),
            Winning_Trades=("Return_Pct", lambda values: int((values > 0).sum())),
            Average_Return_Pct=("Return_Pct", "mean"),
            Median_Return_Pct=("Return_Pct", "median"),
            Best_Trade_Pct=("Return_Pct", "max"),
            Worst_Trade_Pct=("Return_Pct", "min"),
        )
    )
    if summary.empty:
        summary = pd.DataFrame(columns=[
            "Market", "Strategy", "Closed_Trades", "Winning_Trades",
            "Average_Return_Pct", "Median_Return_Pct", "Best_Trade_Pct", "Worst_Trade_Pct",
        ])
    summary.to_csv(output_dir / "summary.csv", index=False)
    return all_trades, all_returns, summary


if __name__ == "__main__":
    _, _, result = run_backtests()
    print(result.to_string(index=False))
