from __future__ import annotations

import unittest

import pandas as pd

from backtests.strategies.us_coppock_window import run_windowed_backtest


def indicators(rows: list[dict], include_history: bool = True) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    frame["Date"] = pd.to_datetime(frame["Date"])
    if include_history:
        history_end = frame["Date"].min().to_period("M") - 1
        history_months = pd.period_range(end=history_end, periods=23, freq="M")
        symbol = frame.iloc[0]["Symbol"]
        history = pd.DataFrame(
            [
                {
                    "Date": month.end_time,
                    "Symbol": symbol,
                    "Open": 100,
                    "Close": 100,
                    "EMA21": 100,
                    "Coppock": 0,
                    "Monthly_Coppock_Signal": False,
                }
                for month in history_months
            ]
        )
        frame = pd.concat([history, frame], ignore_index=True)
    return frame


class WindowedCoppockBacktestTests(unittest.TestCase):
    def test_enters_next_open_and_exits_next_open_below_ema21(self):
        frame = indicators(
            [
                {"Date": "2022-12-31", "Symbol": "ABC", "Open": 90, "Close": 100,
                 "EMA21": 95, "Coppock": -1, "Monthly_Coppock_Signal": False},
                {"Date": "2023-01-31", "Symbol": "ABC", "Open": 100, "Close": 110,
                 "EMA21": 100, "Coppock": 1, "Monthly_Coppock_Signal": True},
                {"Date": "2023-02-28", "Symbol": "ABC", "Open": 120, "Close": 90,
                 "EMA21": 100, "Coppock": 2, "Monthly_Coppock_Signal": False},
                {"Date": "2023-03-31", "Symbol": "ABC", "Open": 80, "Close": 85,
                 "EMA21": 95, "Coppock": 1, "Monthly_Coppock_Signal": False},
            ]
        )
        trades, summary = run_windowed_backtest(
            frame, "2023-01", "2023-01", "2023-03"
        )
        self.assertEqual(len(trades), 1)
        trade = trades.iloc[0]
        self.assertEqual(trade["Entry_Month"], "2023-02")
        self.assertEqual(trade["Entry_Price"], 120)
        self.assertEqual(trade["Exit_Month"], "2023-03")
        self.assertEqual(trade["Exit_Price"], 80)
        self.assertEqual(trade["Status"], "CLOSED")
        self.assertAlmostEqual(trade["Return_Pct"], -33.333333, places=4)
        self.assertEqual(summary["Natural_Exits"], 1)

    def test_force_liquidates_open_position_at_cutoff_close(self):
        frame = indicators(
            [
                {"Date": "2022-12-31", "Symbol": "ABC", "Open": 90, "Close": 100,
                 "EMA21": 95, "Coppock": -1, "Monthly_Coppock_Signal": False},
                {"Date": "2023-01-31", "Symbol": "ABC", "Open": 100, "Close": 110,
                 "EMA21": 100, "Coppock": 1, "Monthly_Coppock_Signal": True},
                {"Date": "2023-02-28", "Symbol": "ABC", "Open": 120, "Close": 130,
                 "EMA21": 110, "Coppock": 2, "Monthly_Coppock_Signal": False},
                {"Date": "2023-03-31", "Symbol": "ABC", "Open": 125, "Close": 150,
                 "EMA21": 120, "Coppock": 3, "Monthly_Coppock_Signal": False},
            ]
        )
        trades, summary = run_windowed_backtest(
            frame, "2023-01", "2023-01", "2023-03"
        )
        trade = trades.iloc[0]
        self.assertEqual(trade["Status"], "FORCED_LIQUIDATION")
        self.assertEqual(trade["Exit_Price"], 150)
        self.assertAlmostEqual(trade["Return_Pct"], 25)
        self.assertEqual(summary["Forced_Liquidations"], 1)

    def test_requires_25_months_of_history_at_signal_date(self):
        frame = indicators(
            [
                {"Date": "2023-01-31", "Symbol": "ABC", "Open": 100, "Close": 110,
                 "EMA21": 100, "Coppock": 1, "Monthly_Coppock_Signal": True},
                {"Date": "2023-02-28", "Symbol": "ABC", "Open": 110, "Close": 115,
                 "EMA21": 105, "Coppock": 2, "Monthly_Coppock_Signal": False},
            ],
            include_history=False,
        )
        trades, summary = run_windowed_backtest(
            frame, "2023-01", "2023-01", "2023-02"
        )
        self.assertTrue(trades.empty)
        self.assertEqual(summary["Eligible_Signals"], 0)
        self.assertEqual(summary["Executed_Entries"], 0)

    def test_counts_new_signals_ignored_while_position_is_open(self):
        frame = indicators(
            [
                {"Date": "2022-12-31", "Symbol": "ABC", "Open": 90, "Close": 100,
                 "EMA21": 95, "Coppock": -1, "Monthly_Coppock_Signal": False},
                {"Date": "2023-01-31", "Symbol": "ABC", "Open": 100, "Close": 110,
                 "EMA21": 100, "Coppock": 1, "Monthly_Coppock_Signal": True},
                {"Date": "2023-02-28", "Symbol": "ABC", "Open": 120, "Close": 130,
                 "EMA21": 110, "Coppock": 2, "Monthly_Coppock_Signal": True},
                {"Date": "2023-03-31", "Symbol": "ABC", "Open": 125, "Close": 150,
                 "EMA21": 120, "Coppock": 3, "Monthly_Coppock_Signal": False},
            ]
        )
        trades, summary = run_windowed_backtest(
            frame, "2023-01", "2023-02", "2023-03"
        )
        self.assertEqual(len(trades), 1)
        self.assertEqual(summary["Eligible_Signals"], 2)
        self.assertEqual(summary["Executed_Entries"], 1)
        self.assertEqual(summary["Ignored_Signals_Position_Open"], 1)


if __name__ == "__main__":
    unittest.main()
