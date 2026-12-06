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
        self.assertEqual(
            ledger.iloc[0]["Review_Reason"], "SPLIT_FACE_VALUE_TERMS_UNPARSEABLE"
        )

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

    def test_dividend_parser_handles_separator_and_combined_amounts(self):
        records = pd.DataFrame(
            [
                action("Interim Dividend Rs - 0.50 Per Share"),
                action(
                    "Special Dividend Rs -10 Per Share/Interim Dividend Rs - 26 Per Share",
                    ex_date="07-Jan-2020",
                ),
            ]
        )

        ledger = prepare_actions(records)

        self.assertEqual(ledger["Dividend_Amount"].tolist(), [0.5, 36.0])
        self.assertTrue(ledger["Action_Status"].eq("READY").all())

    def test_same_day_dividends_use_one_combined_adjustment(self):
        records = pd.DataFrame(
            [
                action("Interim Dividend - Rs 10 Per Share"),
                action("Special Dividend - Rs 5 Per Share"),
            ]
        )

        adjusted, ledger = apply_corporate_actions(daily_bars(), records)

        self.assertAlmostEqual(
            ledger["Combined_Dividend_Adjustment_Factor"].iloc[0], 0.85
        )
        self.assertTrue(ledger["Combined_Dividend_Adjustment_Factor"].eq(0.85).all())
        self.assertAlmostEqual(adjusted.iloc[0]["Adj Close"], 85.0)

    def test_buyback_does_not_require_price_unit_adjustment(self):
        ledger = prepare_actions(pd.DataFrame([action("Buy Back")]))

        self.assertEqual(ledger.iloc[0]["Action_Status"], "NO_PRICE_ADJUSTMENT")

    def test_bonus_and_rights_variants_parse_terms_without_currency_prefix(self):
        ledger = prepare_actions(
            pd.DataFrame(
                [
                    action("Bonus- 1:2"),
                    action(
                        "Rights Issue 4:17@ Premium Rs 390/-",
                        ex_date="07-Jan-2020",
                        faceVal="1",
                    ),
                    action(
                        "Rights 1:9 @ Premium 91",
                        ex_date="08-Jan-2020",
                        faceVal="10",
                    ),
                ]
            )
        )

        self.assertAlmostEqual(ledger.iloc[0]["Share_Multiplier"], 1.5)
        self.assertAlmostEqual(ledger.iloc[1]["Rights_Share_Ratio"], 4 / 17)
        self.assertAlmostEqual(ledger.iloc[1]["Rights_Issue_Price"], 391.0)
        self.assertAlmostEqual(ledger.iloc[2]["Rights_Issue_Price"], 101.0)
        self.assertTrue(ledger["Action_Status"].eq("READY").all())

    def test_unavailable_pre_event_history_has_explicit_review_reason(self):
        record = action(
            "Interim Dividend - Rs 10 Per Share",
            ex_date="01-Jan-2020",
        )
        future_bars = daily_bars().loc[lambda bars: bars.Date >= "2020-01-03"]
        _, ledger = apply_corporate_actions(future_bars, pd.DataFrame([record]))

        self.assertEqual(ledger.iloc[0]["Action_Status"], "REVIEW_REQUIRED")
        self.assertEqual(ledger.iloc[0]["Review_Reason"], "NO_PRE_EVENT_BAR")

    def test_split_verified_isin_transition_allows_later_symbol_lineage(self):
        bars = pd.DataFrame(
            [
                {
                    "Date": "2020-01-03", "Symbol": "ABC",
                    "ISIN": "INE000A01000", "Open": 100.0, "High": 110.0,
                    "Low": 90.0, "Close": 100.0, "Volume": 1000.0,
                },
                {
                    "Date": "2020-01-06", "Symbol": "ABC",
                    "ISIN": "INE000A01001", "Open": 50.0, "High": 55.0,
                    "Low": 45.0, "Close": 50.0, "Volume": 2000.0,
                },
                {
                    "Date": "2020-01-07", "Symbol": "ABC",
                    "ISIN": "INE000A01001", "Open": 45.0, "High": 50.0,
                    "Low": 40.0, "Close": 45.0, "Volume": 1500.0,
                },
            ]
        )
        records = pd.DataFrame(
            [
                action(
                    "Face Value Split - From Rs 10 Per Share To Rs 5 Per Share",
                    "06-Jan-2020",
                    isin="INE999A01000",
                ),
                action(
                    "Interim Dividend - Rs 5 Per Share",
                    "07-Jan-2020",
                    isin="INE999A01000",
                ),
            ]
        )

        adjusted, ledger = apply_corporate_actions(bars, records)

        methods = ledger.set_index("Action_Type")["Match_Method"]
        self.assertEqual(methods["SPLIT"], "SYMBOL_FALLBACK")
        self.assertEqual(methods["DIVIDEND"], "SYMBOL_LINEAGE")
        self.assertAlmostEqual(adjusted.iloc[0]["Close"], 50.0)
        self.assertAlmostEqual(adjusted.iloc[0]["Adj Close"], 45.0)
        self.assertAlmostEqual(adjusted.iloc[1]["Adj Close"], 45.0)


if __name__ == "__main__":
    unittest.main()
