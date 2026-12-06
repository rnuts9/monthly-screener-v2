from __future__ import annotations

import unittest
import zipfile
from io import BytesIO

from data.scripts.download_nse_monthly import (
    _monthly_from_daily,
    normalize_monthly,
    read_archive,
)
from data.scripts.nse_data_quality import NSE_SOURCE


def zipped_csv(name: str, content: str) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, content)
    return buffer.getvalue()


class NSEArchiveDateTests(unittest.TestCase):
    def test_new_archive_iso_date_is_not_interpreted_day_first(self):
        content = (
            "TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol,TradDt,ISIN\n"
            "ABC,EQ,10,12,9,11,1000,2026-04-01,INE000A01000\n"
        )

        frame = read_archive(zipped_csv("new.csv", content))

        self.assertEqual(frame.iloc[0]["Date"].date().isoformat(), "2026-04-01")
        self.assertEqual(frame.iloc[0]["ISIN"], "INE000A01000")

    def test_legacy_archive_date_remains_day_month_year(self):
        content = (
            "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY,TIMESTAMP\n"
            "ABC,EQ,10,12,9,11,1000,01-APR-2026\n"
        )

        frame = read_archive(zipped_csv("legacy.csv", content))

        self.assertEqual(frame.iloc[0]["Date"].date().isoformat(), "2026-04-01")

    def test_monthly_normalizer_keeps_provenance_fields(self):
        frame = read_archive(
            zipped_csv(
                "legacy.csv",
                "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY,TIMESTAMP\n"
                "ABC,EQ,10,12,9,11,1000,01-APR-2026\n"
                "ABC,EQ,11,13,10,12,2000,30-APR-2026\n",
            )
        )

        monthly = normalize_monthly(frame)

        self.assertEqual(len(monthly), 1)
        self.assertEqual(monthly.iloc[0]["Close"], 12)
        self.assertEqual(monthly.iloc[0]["Price_Source"], NSE_SOURCE)
        self.assertIn("Price_Quality_Status", monthly.columns)

    def test_monthly_aggregation_rejects_invalid_daily_bars(self):
        frame = read_archive(
            zipped_csv(
                "legacy.csv",
                "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY,TIMESTAMP\n"
                "ABC,EQ,10,9,8,11,1000,30-APR-2026\n",
            )
        )

        with self.assertRaisesRegex(ValueError, "invalid NSE daily bars"):
            _monthly_from_daily(frame)


if __name__ == "__main__":
    unittest.main()
