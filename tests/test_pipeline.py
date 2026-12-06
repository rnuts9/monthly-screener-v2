from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from dashboard.generate import generate_dashboard
from data.scripts.validate_data import validate_frames
from data.scripts.download_us_monthly import _filter_valid_ohlc, _history_request_start
from data.scripts.download_crypto_monthly import filter_valid_ohlc
from data.scripts.download_nse_monthly import _download_window, normalize_monthly
from screener.strategies.coppock import calculate_indicators, calculate_wma
from screener.tracker.position_tracker import derive_challenger_events, persist_tracker


def market_frame(market: str = "US") -> pd.DataFrame:
    rows = []
    values = [20, 19, 18, 17, 16, 15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
    for index, close in enumerate(values):
        rows.append(
            {
                "Date": pd.Timestamp("2024-01-31") + pd.offsets.MonthEnd(index),
                "Symbol": "ABC",
                "Open": close,
                "High": close + 1,
                "Low": close - 1,
                "Close": close,
                "Volume": 1000 + index,
            }
        )
    return pd.DataFrame(rows)


class IndicatorTests(unittest.TestCase):
    def test_wma_uses_increasing_weights(self):
        result = calculate_wma(pd.Series([1.0, 2.0, 3.0]), 3)
        self.assertAlmostEqual(result.iloc[-1], 14 / 6)

    def test_indicator_output_has_both_source_signal_columns(self):
        closes = [100 * (0.97**index) for index in range(30)]
        closes.extend(closes[-1] * (1.12 ** (index + 1)) for index in range(40))
        frame = pd.DataFrame(
            {
                "Date": [
                    pd.Timestamp("2018-01-31") + pd.offsets.MonthEnd(index)
                    for index in range(len(closes))
                ],
                "Symbol": "ABC",
                "Close": closes,
            }
        )
        result = calculate_indicators(frame, "US")
        self.assertIn("Monthly_Coppock_Signal", result)
        self.assertIn("Coppock_Challenger_Signal", result)
        cross = result.loc[result["Coppock_Cross"]].iloc[0]
        self.assertTrue(cross["Monthly_Coppock_Signal"])
        self.assertGreater(cross["Close"], cross["EMA21"])
        self.assertFalse(cross["Coppock_Challenger_Signal"])
        self.assertGreater(cross["Distance_Close_EMA21_Pct"], 30)


class TrackerTests(unittest.TestCase):
    def test_tracker_uses_next_open_for_entry_and_ema_exit(self):
        frame = pd.DataFrame(
            [
                {"Date": "2025-01-31", "Market": "US", "Symbol": "ABC",
                 "Open": 100, "Close": 110, "EMA21": 100, "Coppock_Challenger_Signal": True},
                {"Date": "2025-02-28", "Market": "US", "Symbol": "ABC",
                 "Open": 105, "Close": 90, "EMA21": 100, "Coppock_Challenger_Signal": False},
                {"Date": "2025-03-31", "Market": "US", "Symbol": "ABC",
                 "Open": 95, "Close": 97, "EMA21": 99, "Coppock_Challenger_Signal": False},
            ]
        )
        events, active = derive_challenger_events(frame)
        self.assertEqual(events["Event_Type"].tolist(), ["ENTRY", "EXIT"])
        self.assertEqual(events["Execution_Month"].tolist(), ["2025-02", "2025-03"])
        self.assertEqual(events["Execution_Price"].tolist(), [105.0, 95.0])
        self.assertTrue(active.empty)

    def test_tracker_is_idempotent(self):
        indicators = pd.DataFrame(
            [
                {"Date": "2025-01-31", "Market": "US", "Symbol": "ABC",
                 "Open": 100, "Close": 110, "EMA21": 100, "Coppock_Challenger_Signal": True},
                {"Date": "2025-02-28", "Market": "US", "Symbol": "ABC",
                 "Open": 105, "Close": 110, "EMA21": 100, "Coppock_Challenger_Signal": False},
            ]
        )
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            first, _ = persist_tracker(indicators, directory)
            second, _ = persist_tracker(indicators, directory)
            self.assertEqual(len(first), len(second))
            self.assertEqual(len(second), len(second.drop_duplicates(
                ["Market", "Strategy", "Symbol", "Event_Type", "Signal_Month", "Execution_Month"]
            )))


class ValidationAndDashboardTests(unittest.TestCase):
    def test_us_existing_dataset_requests_earlier_configured_history(self):
        previous = pd.DataFrame(
            {"Date": pd.to_datetime(["2021-01-31", "2026-11-30"])}
        )
        self.assertEqual(
            _history_request_start(previous, "2020-01-01"), "2020-01-01"
        )

    def test_us_refresh_uses_small_overlap_after_history_is_complete(self):
        previous = pd.DataFrame(
            {"Date": pd.to_datetime(["2020-01-31", "2026-11-30"])}
        )
        self.assertEqual(
            _history_request_start(previous, "2020-01-01"), "2026-09-01"
        )

    def test_nse_backfill_stops_at_existing_history_boundary(self):
        previous = pd.DataFrame(
            {"Date": pd.to_datetime(["2021-01-29", "2026-11-30"])}
        )
        start, end = _download_window(
            previous, pd.Timestamp("2020-01-01").date(),
            pd.Timestamp("2026-12-05").date(), False,
        )
        self.assertEqual(start.isoformat(), "2020-01-01")
        self.assertEqual(end.isoformat(), "2021-01-28")

    def test_nse_incremental_refresh_starts_after_existing_history(self):
        previous = pd.DataFrame(
            {"Date": pd.to_datetime(["2020-01-31", "2026-11-30"])}
        )
        start, end = _download_window(
            previous, pd.Timestamp("2020-01-01").date(),
            pd.Timestamp("2026-12-05").date(), False,
        )
        self.assertEqual(start.isoformat(), "2026-12-01")
        self.assertEqual(end.isoformat(), "2026-12-05")

    def test_us_backfill_removes_invalid_legacy_ohlc_rows(self):
        frame = pd.DataFrame(
            [
                {"Date": "2020-01-31", "Symbol": "ABC",
                 "Open": 10, "High": 12, "Low": 9, "Close": 11},
                {"Date": "2020-02-29", "Symbol": "XYZ",
                 "Open": 10, "High": 12, "Low": 0, "Close": 11},
            ]
        )
        cleaned = _filter_valid_ohlc(frame)
        self.assertEqual(cleaned["Symbol"].tolist(), ["ABC"])

    def test_nse_monthly_cleanup_keeps_latest_observation_per_symbol(self):
        frame = pd.DataFrame(
            [
                {"Date": "2025-01-10", "Symbol": "ABC", "Open": 110,
                 "High": 120, "Low": 100, "Close": 115, "Volume": 100},
                {"Date": "2025-01-31", "Symbol": "ABC", "Open": 100,
                 "High": 125, "Low": 90, "Close": 95, "Volume": 1000},
            ]
        )
        normalized = normalize_monthly(frame)
        self.assertEqual(len(normalized), 1)
        self.assertEqual(normalized.iloc[0]["Close"], 95)

    def test_crypto_merge_filter_removes_invalid_legacy_ohlc(self):
        frame = pd.DataFrame(
            [
                {"Open": 10, "High": 12, "Low": 9, "Close": 11},
                {"Open": 10, "High": 8, "Low": 9, "Close": 11},
            ]
        )
        cleaned = filter_valid_ohlc(frame)
        self.assertEqual(len(cleaned), 1)
        self.assertEqual(cleaned.iloc[0]["Close"], 11)

    def test_validation_detects_invalid_ohlc_and_duplicates(self):
        frame = market_frame()
        frame.loc[0, "High"] = 1
        frame = pd.concat([frame, frame.iloc[[1]]], ignore_index=True)
        report = validate_frames({"US": frame, "NSE": frame, "CRYPTO": frame}, pd.Period("2026-03", freq="M"))
        row = report.loc[report["Market"] == "US"].iloc[0]
        self.assertEqual(row["Status"], "FAIL")
        self.assertEqual(row["Duplicate_Keys"], 1)
        self.assertGreater(row["Invalid_OHLC"], 0)

    def test_validation_rejects_multiple_rows_for_one_symbol_month(self):
        frame = market_frame()
        extra = frame.iloc[[0]].copy()
        extra["Date"] = extra["Date"] + pd.Timedelta(days=1)
        frame = pd.concat([frame, extra], ignore_index=True)
        report = validate_frames(
            {"US": frame, "NSE": frame, "CRYPTO": frame},
            pd.Period("2026-03", freq="M"),
        )
        row = report.loc[report["Market"] == "US"].iloc[0]
        self.assertEqual(row["Status"], "FAIL")
        self.assertEqual(row["Duplicate_Keys"], 0)
        self.assertEqual(row["Duplicate_Months"], 1)

    def test_dashboard_generates_standalone_html(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "data" / "datasets").mkdir(parents=True)
            (root / "data" / "logs").mkdir(parents=True)
            (root / "screener" / "tracker").mkdir(parents=True)
            for name in ("us", "nse", "crypto"):
                market_frame().to_csv(root / "data" / "datasets" / f"{name}_monthly.csv", index=False)
            pd.DataFrame([{
                "Market": "US", "Rows": 27, "Symbols": 1, "Last_Date": "2026-03-31",
                "Duplicate_Keys": 0, "Duplicate_Months": 0, "Invalid_OHLC": 0, "Negative_Volume": 0,
                "Missing_Month_Gaps": 0, "Status": "PASS",
            }]).to_csv(root / "data" / "logs" / "quality_report.csv", index=False)
            (root / "screener" / "tracker" / "signals.csv").write_text("", encoding="utf-8")
            output = root / "dashboard" / "report.html"
            generate_dashboard(root, output_path=output)
            text = output.read_text(encoding="utf-8")
            self.assertIn("Monthly Screener", text)
            self.assertIn("Monthly volume", text)
            self.assertNotIn("https://", text)


if __name__ == "__main__":
    unittest.main()
