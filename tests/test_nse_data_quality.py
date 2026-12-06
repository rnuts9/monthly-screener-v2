from __future__ import annotations

import unittest

import pandas as pd

from data.scripts.nse_data_quality import (
    NSE_SOURCE,
    NSE_STRUCTURAL_PASS,
    REVIEW_REQUIRED,
    audit_nse_prices,
)
from screener.strategies.coppock import calculate_indicators


def row(date: str, symbol: str, close: float) -> dict:
    return {
        "Date": date,
        "Symbol": symbol,
        "Open": close,
        "High": close * 1.1,
        "Low": close * 0.9,
        "Close": close,
        "Volume": 1000,
    }


class NSEDataQualityTests(unittest.TestCase):
    def test_audit_marks_jumps_gaps_and_extreme_monthly_ranges(self):
        frame = pd.DataFrame(
            [
                row("2020-01-31", "CLEAN", 10),
                row("2020-02-28", "CLEAN", 11),
                row("2020-03-31", "CLEAN", 12),
                row("2020-01-31", "JUMP", 10),
                row("2020-02-29", "JUMP", 60),
                row("2020-01-31", "GAP", 10),
                row("2020-03-31", "GAP", 11),
                row("2020-01-31", "RANGE", 10),
            ]
        )
        frame.loc[frame["Symbol"].eq("RANGE"), "High"] = 100

        clean, coverage, review = audit_nse_prices(frame)

        statuses = coverage.set_index("Symbol")["Quality_Status"]
        self.assertEqual(statuses["CLEAN"], NSE_STRUCTURAL_PASS)
        self.assertEqual(statuses["JUMP"], REVIEW_REQUIRED)
        self.assertEqual(statuses["GAP"], REVIEW_REQUIRED)
        self.assertEqual(statuses["RANGE"], REVIEW_REQUIRED)
        self.assertTrue(clean["Price_Source"].eq(NSE_SOURCE).all())
        self.assertIn("EXTREME_MONTHLY_CLOSE_RATIO", set(review["Issue"]))
        self.assertIn("MISSING_MONTH_GAP", set(review["Issue"]))
        self.assertIn("EXTREME_MONTHLY_HIGH_LOW_RATIO", set(review["Issue"]))

    def test_audit_quarantines_invalid_ohlc_and_requires_review(self):
        frame = pd.DataFrame(
            [
                row("2020-01-31", "BAD", 10),
                row("2020-02-29", "BAD", 11),
            ]
        )
        frame.loc[1, "High"] = 9

        clean, coverage, review = audit_nse_prices(frame)

        self.assertEqual(len(clean), 1)
        self.assertEqual(review["Issue"].tolist(), ["INVALID_OHLC"])
        self.assertEqual(
            coverage.set_index("Symbol").loc["BAD", "Quality_Status"],
            REVIEW_REQUIRED,
        )

    def test_unresolved_corporate_action_quarantines_symbol(self):
        frame = pd.DataFrame(
            [row("2020-01-31", "ACTION", 10), row("2020-02-28", "ACTION", 11)]
        )

        _, coverage, _ = audit_nse_prices(frame, {"ACTION"})

        status = coverage.set_index("Symbol").loc["ACTION"]
        self.assertEqual(status["Quality_Status"], REVIEW_REQUIRED)
        self.assertEqual(status["Unresolved_Corporate_Actions"], 1)

    def test_nse_coppock_signals_exclude_review_required_symbols(self):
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

        result = calculate_indicators(frame, "NSE")

        self.assertFalse(result["Data_Quality_Eligible"].any())
        self.assertFalse(result["Monthly_Coppock_Signal"].any())
        self.assertFalse(result["Coppock_Challenger_Signal"].any())


if __name__ == "__main__":
    unittest.main()
