from __future__ import annotations

import re
from datetime import date
from typing import Any

import numpy as np
import pandas as pd
import requests

NSE_ACTIONS_URL = "https://www.nseindia.com/api/corporates-corporateActions"
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
    "Referer": "https://www.nseindia.com/",
}
SPLIT = "SPLIT"
BONUS = "BONUS"
RIGHTS = "RIGHTS"
DIVIDEND = "DIVIDEND"
NO_PRICE_ADJUSTMENT = "NO_PRICE_ADJUSTMENT"
REVIEW_REQUIRED = "REVIEW_REQUIRED"

ACTION_COLUMNS = [
    "symbol", "isin", "series", "exDate", "subject", "faceVal",
    "Action_Id", "Action_Type", "Action_Status", "Previous_Close",
    "Share_Multiplier", "Rights_Share_Ratio", "Rights_Issue_Price",
    "Dividend_Amount", "Price_Adjustment_Factor",
    "Dividend_Adjustment_Factor", "Combined_Dividend_Adjustment_Factor",
    "Matched_ISIN", "Match_Method", "Review_Reason",
]


def fetch_corporate_actions(
    session: requests.Session,
    start_date: date,
    end_date: date,
) -> pd.DataFrame:
    response = session.get(
        NSE_ACTIONS_URL,
        params={
            "index": "equities",
            "from_date": start_date.strftime("%d-%m-%Y"),
            "to_date": end_date.strftime("%d-%m-%Y"),
        },
        timeout=90,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list):
        raise ValueError("NSE corporate-action endpoint returned an unexpected response.")
    return pd.DataFrame(payload)


def _number(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _extract_dividend_amount(text: str) -> float | None:
    currency_amounts = re.findall(
        r"(?:rs|re|r\s+e)\.?\s*[-–—]?\s*([\d,]+(?:\.\d+)?)",
        text,
        flags=re.IGNORECASE,
    )
    if currency_amounts:
        return sum(float(value.replace(",", "")) for value in currency_amounts)

    patterns = (
        r"dividend.*?[-–—]\s*([\d,]+(?:\.\d+)?)\s*per\s+share",
        r"([\d,]+(?:\.\d+)?)\s*(?:rs|re)\.?\s*per\s+share",
        r"(?:rs|re)\.?\s*per\s+([\d,]+(?:\.\d+)?)\s*share",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return float(match.group(1).replace(",", ""))
    return None


def _classify_subject(subject: str, face_value: Any) -> dict[str, Any]:
    text = str(subject or "").strip()
    lower = text.lower()

    if "split" in lower or "sub-division" in lower or "sub division" in lower:
        values = re.search(
            r"from\s+(?:rs\.?|re\.?)\s*([\d,.]+).*?"
            r"to\s+(?:rs\.?|re\.?)\s*([\d,.]+)",
            text,
            flags=re.IGNORECASE,
        )
        if values:
            old_face, new_face = (_number(part) for part in values.groups())
            if old_face and new_face and old_face > 0 and new_face > 0:
                multiplier = old_face / new_face
                return {
                    "Action_Type": SPLIT,
                    "Share_Multiplier": multiplier,
                    "Price_Adjustment_Factor": 1 / multiplier,
                    "Action_Status": "READY",
                }
        return {
            "Action_Type": SPLIT,
            "Action_Status": REVIEW_REQUIRED,
            "Review_Reason": "SPLIT_FACE_VALUE_TERMS_UNPARSEABLE",
        }

    if "bonus" in lower:
        ratio = re.search(
            r"\bbonus\s*[-:]?\s*(\d+)\s*:\s*(\d+)", text, re.IGNORECASE
        )
        if ratio and not any(
            word in lower for word in ("debenture", "warrant", "ncrps", "preference")
        ):
            bonus_shares, existing_shares = map(float, ratio.groups())
            multiplier = 1 + bonus_shares / existing_shares
            return {
                "Action_Type": BONUS,
                "Share_Multiplier": multiplier,
                "Price_Adjustment_Factor": 1 / multiplier,
                "Action_Status": "READY",
            }
        return {
            "Action_Type": BONUS,
            "Action_Status": REVIEW_REQUIRED,
            "Review_Reason": "NON_EQUITY_BONUS_OR_TERMS_UNSUPPORTED",
        }

    if "right" in lower:
        ratio = re.search(
            r"\brights?(?:\s+issue)?\s*[-:]?\s*(\d+)\s*:\s*(\d+)",
            text,
            re.IGNORECASE,
        )
        premium = re.search(
            r"premium\s+(?:(?:rs|re)\.?\s*)?([\d,.]+)",
            text,
            re.IGNORECASE,
        )
        face = _number(face_value)
        premium_amount = _number(premium.group(1)) if premium else None
        if ratio and premium_amount is not None and face is not None and face >= 0:
            if any(word in lower for word in ("partly paid", "warrant")):
                return {
                    "Action_Type": RIGHTS,
                    "Action_Status": REVIEW_REQUIRED,
                    "Review_Reason": "RIGHTS_INCLUDE_PARTLY_PAID_OR_WARRANT_TERMS",
                }
            new_shares, existing_shares = map(float, ratio.groups())
            if existing_shares > 0:
                return {
                    "Action_Type": RIGHTS,
                    "Rights_Share_Ratio": new_shares / existing_shares,
                    "Rights_Issue_Price": face + premium_amount,
                    "Action_Status": "READY",
                }
        return {
            "Action_Type": RIGHTS,
            "Action_Status": REVIEW_REQUIRED,
            "Review_Reason": "RIGHTS_RATIO_OR_ISSUE_PRICE_INCOMPLETE",
        }

    if "dividend" in lower:
        dividend = _extract_dividend_amount(text)
        if dividend is not None:
            return {
                "Action_Type": DIVIDEND,
                "Dividend_Amount": dividend,
                "Action_Status": "READY",
            }
        return {
            "Action_Type": DIVIDEND,
            "Action_Status": REVIEW_REQUIRED,
            "Review_Reason": "DIVIDEND_AMOUNT_MISSING_OR_UNPARSEABLE",
        }

    if "buy back" in lower or "buyback" in lower:
        return {
            "Action_Type": NO_PRICE_ADJUSTMENT,
            "Action_Status": NO_PRICE_ADJUSTMENT,
        }

    if any(
        term in lower
        for term in (
            "merger", "amalgamat", "demerger", "scheme of arrangement",
            "capital reduction", "consolidation", "buy back", "buyback",
            "delist", "winding up", "forfeiture", "capital restructuring",
        )
    ):
        return {
            "Action_Type": "OTHER_PRICE_ACTION",
            "Action_Status": REVIEW_REQUIRED,
            "Review_Reason": "UNSUPPORTED_DEMERGER_OR_CAPITAL_EVENT_TERMS",
        }

    return {
        "Action_Type": NO_PRICE_ADJUSTMENT,
        "Action_Status": NO_PRICE_ADJUSTMENT,
    }


def prepare_actions(
    records: pd.DataFrame,
    symbols: set[str] | None = None,
) -> pd.DataFrame:
    if records.empty:
        return pd.DataFrame(columns=ACTION_COLUMNS)
    data = records.copy()
    for column in ("symbol", "isin", "series", "exDate", "subject", "faceVal"):
        if column not in data:
            data[column] = ""
    data["symbol"] = data["symbol"].fillna("").astype(str).str.strip()
    data["isin"] = data["isin"].fillna("").astype(str).str.strip()
    data["series"] = data["series"].fillna("").astype(str).str.strip()
    data = data.loc[data["series"].eq("EQ")].copy()
    if symbols is not None:
        data = data.loc[data["symbol"].isin(symbols)].copy()
    data["exDate"] = pd.to_datetime(
        data["exDate"], errors="coerce", format="%d-%b-%Y"
    )

    classifications = [
        _classify_subject(subject, face_value)
        for subject, face_value in zip(data["subject"], data["faceVal"])
    ]
    classified = pd.DataFrame(classifications, index=data.index)
    data = pd.concat([data, classified], axis=1)
    for column in (
        "Share_Multiplier", "Rights_Share_Ratio", "Rights_Issue_Price",
        "Dividend_Amount", "Price_Adjustment_Factor",
    ):
        if column not in data:
            data[column] = np.nan
    data["Previous_Close"] = np.nan
    data["Dividend_Adjustment_Factor"] = np.nan
    data["Combined_Dividend_Adjustment_Factor"] = np.nan
    data["Matched_ISIN"] = ""
    data["Match_Method"] = ""
    data["Review_Reason"] = (
        data["Review_Reason"].fillna("")
        if "Review_Reason" in data
        else ""
    )
    missing_date = data["exDate"].isna()
    is_price_action = ~data["Action_Type"].eq(NO_PRICE_ADJUSTMENT)
    data.loc[missing_date & is_price_action, "Action_Status"] = REVIEW_REQUIRED
    data.loc[
        missing_date & is_price_action & data["Review_Reason"].eq(""),
        "Review_Reason",
    ] = "MISSING_EX_DATE"
    data["Action_Id"] = (
        data["isin"].astype(str)
        + "|"
        + data["exDate"].dt.strftime("%Y-%m-%d").fillna("")
        + "|"
        + data["subject"].astype(str).str.strip()
    )
    return (
        data.drop_duplicates(["Action_Id"], keep="last")
        .reindex(columns=ACTION_COLUMNS)
        .sort_values(["exDate", "isin", "subject"], na_position="last")
        .reset_index(drop=True)
    )


def _future_products(
    bar_dates: np.ndarray,
    action_dates: np.ndarray,
    factors: np.ndarray,
) -> np.ndarray:
    if not len(action_dates):
        return np.ones(len(bar_dates), dtype=float)
    suffix_products = np.cumprod(factors[::-1])[::-1]
    positions = np.searchsorted(action_dates, bar_dates, side="right")
    result = np.ones(len(bar_dates), dtype=float)
    mask = positions < len(action_dates)
    result[mask] = suffix_products[positions[mask]]
    return result


def _verified_symbol_lineages(
    daily_by_symbol: dict[str, pd.DataFrame],
    actions: pd.DataFrame,
) -> set[str]:
    unit_events = actions.loc[
        actions["Action_Type"].isin([SPLIT, BONUS])
        & actions["Action_Status"].eq("READY")
    ]
    events_by_symbol = {
        symbol: group["exDate"].dropna().tolist()
        for symbol, group in unit_events.groupby("symbol")
    }
    verified: set[str] = set()
    for symbol, history in daily_by_symbol.items():
        identified = history.loc[history["ISIN"].ne("")].sort_values("Date")
        if identified["ISIN"].nunique() < 2:
            continue
        transitions = identified.loc[
            identified["ISIN"].ne(identified["ISIN"].shift())
            & identified["ISIN"].shift().notna(),
            "Date",
        ].tolist()
        split_bonus_dates = events_by_symbol.get(symbol, [])
        if transitions and all(
            any(abs((transition - event_date).days) <= 7 for event_date in split_bonus_dates)
            for transition in transitions
        ):
            verified.add(symbol)
    return verified


def apply_corporate_actions(
    daily: pd.DataFrame,
    records: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    required = {"Date", "Symbol", "ISIN", "Open", "High", "Low", "Close", "Volume"}
    missing = required.difference(daily.columns)
    if missing:
        raise ValueError(f"NSE daily bars missing columns: {sorted(missing)}")
    data = daily.copy()
    data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
    data["ISIN"] = data["ISIN"].fillna("").astype(str).str.strip()
    data = data.dropna(subset=["Date", "Symbol"]).sort_values(["ISIN", "Date"])
    symbol_set = set(data["Symbol"].astype(str))
    isin_set = set(data.loc[data["ISIN"].ne(""), "ISIN"])
    actions = prepare_actions(records)
    actions = actions.loc[
        actions["symbol"].isin(symbol_set) | actions["isin"].isin(isin_set)
    ].copy()

    daily_by_isin = {
        isin: group.sort_values("Date")
        for isin, group in data.loc[data["ISIN"].ne("")].groupby("ISIN", sort=False)
    }
    daily_by_symbol = {
        symbol: group.sort_values("Date")
        for symbol, group in data.groupby("Symbol", sort=False)
    }
    verified_lineages = _verified_symbol_lineages(daily_by_symbol, actions)
    for index, event in actions.iterrows():
        action_type = event["Action_Type"]
        if action_type == NO_PRICE_ADJUSTMENT or event["Action_Status"] == REVIEW_REQUIRED:
            continue
        isin = event["isin"]
        exact_history = daily_by_isin.get(isin)
        exact_before_event = (
            exact_history.loc[exact_history["Date"] < event["exDate"]]
            if exact_history is not None
            else pd.DataFrame()
        )
        exact_has_prior = not exact_before_event.empty
        if exact_has_prior:
            matched_isin = isin
            history = exact_history
            method = "ISIN"
            before_event = exact_before_event
        else:
            history = None
            method = ""
            matched_isin = ""
            before_event = pd.DataFrame()
        symbol_history = daily_by_symbol.get(event["symbol"])
        if not exact_has_prior and symbol_history is None:
            actions.loc[index, "Action_Status"] = REVIEW_REQUIRED
            actions.loc[index, "Review_Reason"] = "NO_DAILY_HISTORY_FOR_SYMBOL"
            continue
        if not exact_has_prior:
            before_event = symbol_history.loc[
                symbol_history["Date"] < event["exDate"]
            ]
            if before_event.empty:
                actions.loc[index, "Action_Status"] = REVIEW_REQUIRED
                actions.loc[index, "Review_Reason"] = "NO_PRE_EVENT_BAR"
                continue
            possible_isins = before_event.loc[
                before_event["ISIN"].ne(""), "ISIN"
            ].drop_duplicates()
            if len(possible_isins) == 1:
                matched_isin = str(possible_isins.iloc[0])
                history = daily_by_isin.get(matched_isin)
                method = "SYMBOL_FALLBACK"
            elif event["symbol"] in verified_lineages:
                matched_isin = str(before_event.iloc[-1]["ISIN"])
                history = symbol_history
                method = "SYMBOL_LINEAGE"
            else:
                actions.loc[index, "Action_Status"] = REVIEW_REQUIRED
                actions.loc[index, "Review_Reason"] = (
                    "AMBIGUOUS_HISTORICAL_ISIN_FOR_SYMBOL"
                )
                continue
        if not matched_isin or history is None:
            actions.loc[index, "Action_Status"] = REVIEW_REQUIRED
            actions.loc[index, "Review_Reason"] = "NO_MATCHED_HISTORICAL_ISIN"
            continue
        actions.loc[index, "Match_Method"] = method
        actions.loc[index, "Matched_ISIN"] = matched_isin
        event_date = event["exDate"]
        if method == "SYMBOL_LINEAGE":
            previous_close = float(before_event.iloc[-1]["Close"])
        else:
            dates = history["Date"].to_numpy(dtype="datetime64[ns]")
            position = int(
                np.searchsorted(dates, event_date.to_datetime64(), side="left")
            ) - 1
            if position < 0:
                actions.loc[index, "Action_Status"] = REVIEW_REQUIRED
                actions.loc[index, "Review_Reason"] = "NO_PREVIOUS_DAILY_CLOSE"
                continue
            previous_close = float(history.iloc[position]["Close"])
        actions.loc[index, "Previous_Close"] = previous_close
        if action_type == RIGHTS:
            ratio = float(event["Rights_Share_Ratio"])
            issue_price = float(event["Rights_Issue_Price"])
            terp = (previous_close + ratio * issue_price) / (1 + ratio)
            factor = terp / previous_close
            if not np.isfinite(factor) or factor <= 0:
                actions.loc[index, "Action_Status"] = REVIEW_REQUIRED
                actions.loc[index, "Review_Reason"] = "INVALID_RIGHTS_TERP_FACTOR"
                continue
            actions.loc[index, "Price_Adjustment_Factor"] = factor
            actions.loc[index, "Action_Status"] = "APPLIED_RIGHTS_TERP"
        elif action_type == DIVIDEND:
            amount = float(event["Dividend_Amount"])
            factor = (previous_close - amount) / previous_close
            if not np.isfinite(factor) or factor <= 0:
                actions.loc[index, "Action_Status"] = REVIEW_REQUIRED
                actions.loc[index, "Review_Reason"] = (
                    "DIVIDEND_NOT_BELOW_PREVIOUS_CLOSE"
                )
                continue
            actions.loc[index, "Dividend_Adjustment_Factor"] = factor
            actions.loc[index, "Action_Status"] = "RECORDED_DIVIDEND"
        else:
            actions.loc[index, "Action_Status"] = f"APPLIED_{action_type}"

    data["Price_Adjustment_Factor"] = 1.0
    data["Volume_Adjustment_Factor"] = 1.0
    data["Dividend_Adjustment_Factor"] = 1.0
    applied_price = actions.loc[
        actions["Action_Status"].isin(
            ["APPLIED_SPLIT", "APPLIED_BONUS", "APPLIED_RIGHTS_TERP"]
        )
    ]
    applied_dividends = actions.loc[
        actions["Action_Status"].eq("RECORDED_DIVIDEND")
    ].copy()
    dividend_application_columns = [
        "symbol", "exDate", "Matched_ISIN", "Match_Method", "Factor",
    ]
    dividend_application = []
    for (symbol, event_date), group in applied_dividends.groupby(
        ["symbol", "exDate"], sort=False
    ):
        previous_closes = group["Previous_Close"].dropna().unique()
        matched_isins = group["Matched_ISIN"].dropna().unique()
        methods = set(group["Match_Method"].dropna())
        if (
            len(previous_closes) != 1
            or (not methods.intersection({"SYMBOL_FALLBACK", "SYMBOL_LINEAGE"})
                and len(matched_isins) != 1)
        ):
            actions.loc[group.index, "Action_Status"] = REVIEW_REQUIRED
            actions.loc[group.index, "Review_Reason"] = (
                "INCONSISTENT_MATCH_FOR_SAME_DATE_DIVIDENDS"
            )
            continue
        previous_close = float(previous_closes[0])
        total_amount = float(group["Dividend_Amount"].sum())
        factor = (previous_close - total_amount) / previous_close
        if not np.isfinite(factor) or factor <= 0:
            actions.loc[group.index, "Action_Status"] = REVIEW_REQUIRED
            actions.loc[group.index, "Review_Reason"] = (
                "COMBINED_DIVIDEND_NOT_BELOW_PREVIOUS_CLOSE"
            )
            continue
        actions.loc[group.index, "Combined_Dividend_Adjustment_Factor"] = factor
        application_method = (
            "SYMBOL_LINEAGE"
            if methods.intersection({"SYMBOL_FALLBACK", "SYMBOL_LINEAGE"})
            else "ISIN"
        )
        dividend_application.append(
            {
                "symbol": symbol,
                "exDate": event_date,
                "Matched_ISIN": str(matched_isins[0]) if len(matched_isins) else "",
                "Match_Method": application_method,
                "Factor": factor,
            }
        )
    dividend_application = pd.DataFrame(
        dividend_application, columns=dividend_application_columns
    )
    for isin, indexes in data.loc[data["ISIN"].ne("")].groupby("ISIN").groups.items():
        bars = data.loc[indexes]
        dates = bars["Date"].to_numpy(dtype="datetime64[ns]")
        price_events = applied_price.loc[
            applied_price["Match_Method"].eq("ISIN")
            & applied_price["Matched_ISIN"].eq(isin)
        ].sort_values("exDate")
        if not price_events.empty:
            event_dates = price_events["exDate"].to_numpy(dtype="datetime64[ns]")
            price_factors = price_events["Price_Adjustment_Factor"].to_numpy(dtype=float)
            data.loc[indexes, "Price_Adjustment_Factor"] = _future_products(
                dates, event_dates, price_factors
            )
        share_events = applied_price.loc[
            applied_price["Match_Method"].eq("ISIN")
            & applied_price["Matched_ISIN"].eq(isin)
            & applied_price["Action_Type"].isin([SPLIT, BONUS])
        ].sort_values("exDate")
        if not share_events.empty:
            event_dates = share_events["exDate"].to_numpy(dtype="datetime64[ns]")
            share_factors = share_events["Share_Multiplier"].to_numpy(dtype=float)
            data.loc[indexes, "Volume_Adjustment_Factor"] = _future_products(
                dates, event_dates, share_factors
            )
        dividends = dividend_application.loc[
            dividend_application["Match_Method"].eq("ISIN")
            & dividend_application["Matched_ISIN"].eq(isin)
        ].sort_values("exDate")
        if not dividends.empty:
            event_dates = dividends["exDate"].to_numpy(dtype="datetime64[ns]")
            factors = dividends["Factor"].to_numpy(dtype=float)
            data.loc[indexes, "Dividend_Adjustment_Factor"] = _future_products(
                dates, event_dates, factors
            )

    symbol_price_events = applied_price.loc[
        applied_price["Match_Method"].isin(["SYMBOL_FALLBACK", "SYMBOL_LINEAGE"])
    ]
    symbol_dividend_events = dividend_application.loc[
        dividend_application["Match_Method"].isin(["SYMBOL_FALLBACK", "SYMBOL_LINEAGE"])
    ]
    for symbol, indexes in data.groupby("Symbol", sort=False).groups.items():
        bars = data.loc[indexes]
        dates = bars["Date"].to_numpy(dtype="datetime64[ns]")
        price_events = symbol_price_events.loc[
            symbol_price_events["symbol"].eq(symbol)
        ].sort_values("exDate")
        if not price_events.empty:
            event_dates = price_events["exDate"].to_numpy(dtype="datetime64[ns]")
            factors = price_events["Price_Adjustment_Factor"].to_numpy(dtype=float)
            data.loc[indexes, "Price_Adjustment_Factor"] *= _future_products(
                dates, event_dates, factors
            )
        share_events = price_events.loc[
            price_events["Action_Type"].isin([SPLIT, BONUS])
        ]
        if not share_events.empty:
            event_dates = share_events["exDate"].to_numpy(dtype="datetime64[ns]")
            factors = share_events["Share_Multiplier"].to_numpy(dtype=float)
            data.loc[indexes, "Volume_Adjustment_Factor"] *= _future_products(
                dates, event_dates, factors
            )
        dividends = symbol_dividend_events.loc[
            symbol_dividend_events["symbol"].eq(symbol)
        ].sort_values("exDate")
        if not dividends.empty:
            event_dates = dividends["exDate"].to_numpy(dtype="datetime64[ns]")
            factors = dividends["Factor"].to_numpy(dtype=float)
            data.loc[indexes, "Dividend_Adjustment_Factor"] *= _future_products(
                dates, event_dates, factors
            )

    price_factor = data["Price_Adjustment_Factor"]
    for column in ("Open", "High", "Low", "Close"):
        data[column] = pd.to_numeric(data[column], errors="coerce") * price_factor
    data["Volume"] = (
        pd.to_numeric(data["Volume"], errors="coerce")
        * data["Volume_Adjustment_Factor"]
    )
    data["Adj Close"] = data["Close"] * data["Dividend_Adjustment_Factor"]
    return data, actions


def unresolved_action_symbols(actions: pd.DataFrame) -> set[str]:
    if actions.empty:
        return set()
    unresolved = actions["Action_Status"].eq(REVIEW_REQUIRED)
    return set(actions.loc[unresolved, "symbol"].dropna().astype(str))
