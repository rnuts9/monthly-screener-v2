from __future__ import annotations

import re
from datetime import date
from io import StringIO

import pandas as pd
import requests

from data.scripts.paths import UNIVERSES

BASE = "https://www.nasdaqtrader.com/dynamic/SymDir/"
COMMON = re.compile(
    r"\b(common stock|common shares|ordinary shares?|class [a-z] common stock|american depositary shares?)\b",
    re.I,
)
EXCLUDED = re.compile(
    r"\b(preferred|preference|warrant|rights?|units?|notes?|bonds?|debentures?|etf|exchange traded|fund|depositary receipt for preferred)\b",
    re.I,
)


def load_directory(name: str) -> pd.DataFrame:
    response = requests.get(
        BASE + name, headers={"User-Agent": "monthly-screener/1.0"}, timeout=45
    )
    response.raise_for_status()
    frame = pd.read_csv(StringIO(response.text), sep="|", dtype=str)
    frame.columns = [str(column).strip() for column in frame.columns]
    return frame[~frame.iloc[:, 0].fillna("").str.contains("File Creation Time", case=False)]


def build_universe() -> pd.DataFrame:
    nasdaq = load_directory("nasdaqlisted.txt")
    other = load_directory("otherlisted.txt")
    nasdaq["Listing Exchange"] = "NASDAQ"
    other = other.rename(columns={"ACT Symbol": "Symbol", "Exchange": "Listing Exchange"})
    other["Listing Exchange"] = other["Listing Exchange"].map(
        {"N": "NYSE", "A": "NYSE American", "P": "NYSE Arca", "Z": "Cboe/BATS", "V": "IEX"}
    ).fillna(other["Listing Exchange"])
    combined = pd.concat([nasdaq, other], ignore_index=True, sort=False)
    for column in ("Symbol", "Security Name", "ETF", "Test Issue"):
        combined[column] = combined.get(column, pd.Series("", index=combined.index)).fillna("").astype(str).str.strip()
    eligible = (
        combined["ETF"].str.upper().eq("N")
        & combined["Test Issue"].str.upper().eq("N")
        & combined["Security Name"].str.contains(COMMON, na=False)
        & ~combined["Security Name"].str.contains(EXCLUDED, na=False)
    )
    selected = combined.loc[eligible].copy()
    selected["Yahoo_Symbol"] = (
        selected["Symbol"].str.replace(".", "-", regex=False).str.replace("/", "-", regex=False)
    )
    selected = selected[selected["Yahoo_Symbol"].str.fullmatch(r"[A-Za-z0-9-]+", na=False)]
    selected = selected.drop_duplicates("Symbol").sort_values("Symbol")
    result = pd.DataFrame(
        {
            "Symbol": selected["Symbol"],
            "Yahoo_Symbol": selected["Yahoo_Symbol"],
            "Security_Name": selected["Security Name"],
            "Exchange": selected["Listing Exchange"],
            "Universe_As_Of": date.today().isoformat(),
            "Universe_Source": "Nasdaq Trader nasdaqlisted.txt + otherlisted.txt",
        }
    )
    UNIVERSES.mkdir(parents=True, exist_ok=True)
    result.to_csv(UNIVERSES / "us_universe.csv", index=False)
    return result


if __name__ == "__main__":
    print(f"Saved {len(build_universe()):,} current US common-equity candidates.")
