from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from data.scripts.seed_us_split_adjusted_history import verify_legacy_snapshot
from data.scripts.us_data_quality import (
    BASELINE_PASS,
    LEGACY_SOURCE,
    PROVIDER_SOURCE,
    REVIEW_REQUIRED,
    UNVERIFIED,
    audit_us_prices,
    merge_split_adjusted_snapshot,
    merge_us_monthly_history,
)
from screener.strategies.coppock import calculate_indicators


def price_row(date: str, symbol: str, close: float, source: str) -> dict:
    return {
        "Date": date,
        "Symbol": symbol,
        "Open": close,
        "High": close + 1,
        "Low": close - 1,
        "Close": close,
        "Adj Close": close,
        "Volume": 1000,
        "Price_Source": source,
    }


class USDataQualityTests(unittest.TestCase):
    def test_seed_rejects_a_snapshot_that_does_not_match_the_pinned_blob(self):
        with tempfile.TemporaryDirectory() as temporary:
            snapshot = Path(temporary) / "wrong.csv"
            snapshot.write_text("Date,Symbol\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not match the pinned Git blob"):
                verify_legacy_snapshot(snapshot)

    def test_merge_prefers_legacy_rows_and_retains_current_only_rows(self):
        current = pd.DataFrame(
            [
                price_row("2020-01-31", "ABC", 10, PROVIDER_SOURCE),
                price_row("2020-02-29", "ABC", 11, PROVIDER_SOURCE),
                price_row("2020-01-31", "NEW", 20, PROVIDER_SOURCE),
            ]
        )
        legacy = pd.DataFrame(
            [price_row("2020-01-31", "ABC", 9, LEGACY_SOURCE)]
        )

        merged, coverage, _ = merge_split_adjusted_snapshot(current, legacy)

        self.assertEqual(len(merged), 3)
        old_symbol = merged.loc[merged["Symbol"] == "ABC"].sort_values("Date")
        self.assertEqual(old_symbol.iloc[0]["Close"], 9)
        self.assertTrue(pd.isna(old_symbol.iloc[0]["Adj Close"]))
        self.assertEqual(old_symbol.iloc[0]["Price_Source"], LEGACY_SOURCE)
        self.assertEqual(old_symbol.iloc[1]["Price_Source"], PROVIDER_SOURCE)
        statuses = coverage.set_index("Symbol")["Quality_Status"]
        self.assertEqual(statuses["ABC"], BASELINE_PASS)
        self.assertEqual(statuses["NEW"], UNVERIFIED)

    def test_audit_marks_jumps_and_missing_months_for_review(self):
        frame = pd.DataFrame(
            [
                price_row("2020-01-31", "GAP", 10, LEGACY_SOURCE),
                price_row("2020-03-31", "GAP", 11, LEGACY_SOURCE),
                price_row("2020-02-29", "JUMP", 10, LEGACY_SOURCE),
                price_row("2020-03-31", "JUMP", 100, LEGACY_SOURCE),
            ]
        )

        annotated, coverage, anomalies = audit_us_prices(frame)

        statuses = coverage.set_index("Symbol")["Quality_Status"]
        self.assertEqual(statuses["GAP"], REVIEW_REQUIRED)
        self.assertEqual(statuses["JUMP"], REVIEW_REQUIRED)
        self.assertEqual(
            set(anomalies["Issue"]),
            {"MISSING_MONTH_GAP", "EXTREME_MONTHLY_CLOSE_RATIO"},
        )
        self.assertEqual(set(annotated["Price_Quality_Status"]), {REVIEW_REQUIRED})

    def test_audit_quarantines_invalid_ohlc_and_logs_it(self):
        frame = pd.DataFrame(
            [
                price_row("2020-01-31", "BAD", 10, LEGACY_SOURCE),
                price_row("2020-02-29", "BAD", 11, LEGACY_SOURCE),
            ]
        )
        frame.loc[1, "High"] = 9

        annotated, coverage, anomalies = audit_us_prices(frame)

        self.assertEqual(len(annotated), 1)
        self.assertEqual(anomalies["Issue"].tolist(), ["INVALID_OHLC"])
        self.assertEqual(
            coverage.set_index("Symbol").loc["BAD", "Quality_Status"],
            REVIEW_REQUIRED,
        )
        self.assertEqual(
            coverage.set_index("Symbol").loc["BAD", "Invalid_OHLC_Rows"], 1
        )

    def test_recurring_merge_does_not_replace_legacy_but_refreshes_provider_rows(self):
        previous = pd.DataFrame(
            [
                price_row("2020-01-31", "ABC", 9, LEGACY_SOURCE),
                price_row("2020-02-29", "ABC", 11, PROVIDER_SOURCE),
            ]
        )
        additions = pd.DataFrame(
            [
                price_row("2020-01-31", "ABC", 10, PROVIDER_SOURCE),
                price_row("2020-02-29", "ABC", 12, PROVIDER_SOURCE),
                price_row("2020-03-31", "ABC", 13, PROVIDER_SOURCE),
            ]
        )

        merged = merge_us_monthly_history(previous, additions)

        self.assertEqual(merged["Close"].tolist(), [9, 12, 13])
        self.assertEqual(
            merged["Price_Source"].tolist(),
            [LEGACY_SOURCE, PROVIDER_SOURCE, PROVIDER_SOURCE],
        )

    def test_coppock_signals_exclude_review_required_us_symbols(self):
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
                "Price_Quality_Status": REVIEW_REQUIRED,
            }
        )

        result = calculate_indicators(frame, "US")

        self.assertFalse(result["Data_Quality_Eligible"].any())
        self.assertFalse(result["Monthly_Coppock_Signal"].any())
        self.assertFalse(result["Coppock_Challenger_Signal"].any())


if __name__ == "__main__":
    unittest.main()
