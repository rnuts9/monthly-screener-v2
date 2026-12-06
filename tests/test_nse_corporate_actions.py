from __future__ import annotations

import unittest

import pandas as pd

from data.scripts.nse_corporate_actions import (
    apply_corporate_actions,
    prepare_actions,
)


def action(subject: str, ex_date: str = "06-Jan-2020", **values) -> dict:
    return {
        "symbol": "ABC",
        "isin": "INE000A01000",
        "series": "EQ",
        "exDate": ex_date,
        "subject": subject,
        "faceVal": "10",
        **values,
    }


def daily_bars() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Date": "2020-01-03",
                "Symbol": "ABC",
                "ISIN": "INE000A01000",
                "Open": 100.0,
                "High": 110.0,
                "Low": 90.0,
                "Close": 100.0,
                "Volume": 1000.0,
            },
            {
                "Date": "2020-01-06",
                "Symbol": "ABC",
                "ISIN": "INE000A01000",
                "Open": 50.0,
                "High": 55.0,
                "Low": 45.0,
                "Close": 50.0,
                "Volume": 2000.0,
            },
        ]
    )


class NSECorporateActionTests(unittest.TestCase):
    def test_split_adjusts_only_pre_ex_date_prices_and_volume(self):
        record = action(
            "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 5/- Per Share"
        )
        adjusted, ledger = apply_corporate_actions(daily_bars(), pd.DataFrame([record]))

        before, on_ex_date = adjusted.sort_values("Date").to_dict("records")
        self.assertAlmostEqual(before["Close"], 50.0)
        self.assertAlmostEqual(before["Volume"], 2000.0)
        self.assertAlmostEqual(on_ex_date["Close"], 50.0)
        self.assertAlmostEqual(on_ex_date["Volume"], 2000.0)
        self.assertEqual(ledger.iloc[0]["Action_Status"], "APPLIED_SPLIT")

    def test_bonus_adjusts_historical_prices_and_volume(self):
        record = action("Bonus 1:1")
        adjusted, ledger = apply_corporate_actions(daily_bars(), pd.DataFrame([record]))

        self.assertAlmostEqual(adjusted.iloc[0]["Close"], 50.0)
        self.assertAlmostEqual(adjusted.iloc[0]["Volume"], 2000.0)
        self.assertEqual(ledger.iloc[0]["Action_Status"], "APPLIED_BONUS")

    def test_rights_issue_uses_terp_from_previous_close(self):
        record = action("Rights 1:2 at Premium Rs 50 Per Share")
        adjusted, ledger = apply_corporate_actions(daily_bars(), pd.DataFrame([record]))
        factor = (100 + 0.5 * 60) / 1.5 / 100

        self.assertAlmostEqual(ledger.iloc[0]["Price_Adjustment_Factor"], factor)
        self.assertAlmostEqual(adjusted.iloc[0]["Close"], 100 * factor)
        self.assertEqual(ledger.iloc[0]["Action_Status"], "APPLIED_RIGHTS_TERP")

    def test_dividend_adjusts_total_return_close_not_traded_ohlc(self):
        record = action("Interim Dividend - Rs 10 Per Share")
        adjusted, ledger = apply_corporate_actions(daily_bars(), pd.DataFrame([record]))

        self.assertAlmostEqual(adjusted.iloc[0]["Close"], 100.0)
        self.assertAlmostEqual(adjusted.iloc[0]["Adj Close"], 90.0)
        self.assertAlmostEqual(adjusted.iloc[1]["Adj Close"], 50.0)
        self.assertEqual(ledger.iloc[0]["Action_Status"], "RECORDED_DIVIDEND")

    def test_unparseable_price_action_is_left_for_review(self):
        ledger = prepare_actions(
            pd.DataFrame([action("Face Value Split - terms unavailable")])
        )

        self.assertEqual(ledger.iloc[0]["Action_Type"], "SPLIT")
        self.assertEqual(ledger.iloc[0]["Action_Status"], "REVIEW_REQUIRED")

    def test_symbol_fallback_handles_official_isin_mismatch_when_unambiguous(self):
        record = action(
            "Interim Dividend - Rs 10 Per Share",
            isin="INE101D01012",
        )
        adjusted, ledger = apply_corporate_actions(
            daily_bars(), pd.DataFrame([record])
        )

        self.assertAlmostEqual(adjusted.iloc[0]["Adj Close"], 90.0)
        self.assertEqual(ledger.iloc[0]["Matched_ISIN"], "INE000A01000")
        self.assertEqual(ledger.iloc[0]["Match_Method"], "SYMBOL_FALLBACK")


if __name__ == "__main__":
    unittest.main()
