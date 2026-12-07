"""
Consolidated Champion/Challenger backtester and live monthly signal generator.
Single canonical implementation â€” no legacy or intermediate script versions.
"""
import numpy as np
import pandas as pd
from src.config import (
    BACKTEST_END,
    BACKTEST_START,
    MAX_HOLDINGS,
    STRATEGIES,
    TX_COST_NSE,
    TX_COST_US,
)


def _eligible_candidates(
    market_data: dict[str, pd.DataFrame],
    signal_date: pd.Timestamp,
    rule: dict,
    is_live: bool = False,
) -> pd.DataFrame:
    """Filter eligible candidates as of signal_date close and rank by rule."""
    rows = []
    for sym, df in market_data.items():
        if signal_date not in df.index:
            continue
        row = df.loc[signal_date]
        if pd.isna(row["Coppock"]) or pd.isna(row["Coppock_Accel"]) or pd.isna(row["EMA21"]):
            continue

        close_px = float(row["Close"])
        ema21 = float(row["EMA21"])
        turnover = float(row["Med_Turnover_20d"]) if not pd.isna(row["Med_Turnover_20d"]) else 0.0
        coppock = float(row["Coppock"])
        coppock_prev = float(row["Coppock_Prev"]) if not pd.isna(row["Coppock_Prev"]) else -999.0
        accel = float(row["Coppock_Accel"])

        # Liquidity & Trend filters
        if close_px < rule["min_price"] or turnover < rule["min_turnover"]:
            continue
        if close_px <= ema21:
            continue

        # Entry momentum trigger
        if rule["rank_by"] == "coppock_accel":
            if accel <= 0:
                continue
        else:
            if not (coppock > 0 and coppock_prev <= 0):
                continue

        # Extension cap check (NextOpen in backtest; signal Close proxy in live pre-open scan)
        ref_open = close_px if is_live or pd.isna(row["Next_Open"]) else float(row["Next_Open"])
        ext_ratio = ref_open / ema21
        cap = rule["next_open_ema_cap"]
        if cap is not None and ext_ratio > cap:
            continue

        rows.append(
            {
                "symbol": sym,
                "close": round(close_px, 2),
                "ema21": round(ema21, 2),
                "ext_pct": round((ext_ratio - 1.0) * 100.0, 2),
                "coppock": round(coppock, 3),
                "coppock_accel": round(accel, 3),
                "turnover_cr_or_m": round(turnover / 1e7, 2),
                "next_open": None if pd.isna(row["Next_Open"]) else float(row["Next_Open"]),
                "next_close": None if pd.isna(row["Next_Close"]) else float(row["Next_Close"]),
                "rank_score": accel if rule["rank_by"] == "coppock_accel" else coppock,
            }
        )

    if not rows:
        return pd.DataFrame()

    cand_df = pd.DataFrame(rows).sort_values("rank_score", ascending=False).reset_index(drop=True)
    cand_df["rank"] = cand_df.index + 1
    return cand_df


def run_strategy_backtest(
    market: str,
    strategy_key: str,
    market_data: dict[str, pd.DataFrame],
    start_date: str = BACKTEST_START,
    end_date: str = BACKTEST_END,
) -> dict:
    """Run month-by-month portfolio backtest for a single Champion or Challenger variant."""
    rule = STRATEGIES[market][strategy_key]
    tx_cost = TX_COST_US if market == "US" else TX_COST_NSE

    all_dates = sorted(
        {dt for df in market_data.values() for dt in df.index if pd.Timestamp(start_date) <= dt <= pd.Timestamp(end_date)}
    )
    if len(all_dates) < 2:
        raise ValueError(f"Insufficient monthly bars for {market} between {start_date} and {end_date}")

    equity = 100.0
    holdings: dict[str, float] = {}  # symbol -> entry price
    equity_curve = []
    trade_log = []

    for idx in range(len(all_dates) - 1):
        sig_dt = all_dates[idx]
        exec_dt = all_dates[idx + 1]

        # 1. Check exits on existing holdings (exit if Close < 21-month EMA as of sig_dt)
        exited_syms = []
        for sym, entry_px in list(holdings.items()):
            df = market_data.get(sym)
            if df is None or sig_dt not in df.index:
                continue
            row = df.loc[sig_dt]
            if float(row["Close"]) < float(row["EMA21"]):
                exit_px = float(row["Next_Open"]) if not pd.isna(row["Next_Open"]) else float(row["Close"])
                ret_net = (exit_px / entry_px) - 1.0 - tx_cost
                trade_log.append(
                    {
                        "market": market,
                        "strategy": strategy_key,
                        "symbol": sym,
                        "exit_month": exec_dt.strftime("%Y-%m"),
                        "entry_px": round(entry_px, 2),
                        "exit_px": round(exit_px, 2),
                        "net_return_pct": round(ret_net * 100.0, 2),
                    }
                )
                exited_syms.append(sym)
                del holdings[sym]

        # 2. Fill open slots up to MAX_HOLDINGS from ranked candidates
        open_slots = MAX_HOLDINGS - len(holdings)
        if open_slots > 0:
            cands = _eligible_candidates(market_data, sig_dt, rule, is_live=False)
            if not cands.empty:
                cands = cands[~cands["symbol"].isin(holdings.keys())].head(open_slots)
                for _, crow in cands.iterrows():
                    if crow["next_open"] is not None:
                        holdings[crow["symbol"]] = float(crow["next_open"])

        # 3. Mark-to-market monthly portfolio return across exec_dt
        month_rets = []
        for sym in holdings:
            df = market_data.get(sym)
            if df is None or sig_dt not in df.index:
                continue
            row = df.loc[sig_dt]
            if pd.isna(row["Next_Open"]) or pd.isna(row["Next_Close"]):
                continue
            # If newly entered at Next_Open, return is Next_Close / Next_Open; if held prior, Next_Close / Close
            prev_close = float(row["Close"])
            next_open = float(row["Next_Open"])
            next_close = float(row["Next_Close"])
            if np.isclose(holdings[sym], next_open):
                r = (next_close / next_open) - 1.0 - (tx_cost / 2.0)
            else:
                r = (next_close / prev_close) - 1.0
            month_rets.append(r)

        # Equal-weighted across MAX_HOLDINGS slots (unallocated slots earn 0% cash)
        port_ret = sum(month_rets) / MAX_HOLDINGS if month_rets else 0.0
        equity *= 1.0 + port_ret
        equity_curve.append(
            {
                "date": exec_dt.strftime("%Y-%m-%d"),
                "equity": round(equity, 4),
                "monthly_return_pct": round(port_ret * 100.0, 3),
                "active_positions": len(holdings),
            }
        )

    eq_df = pd.DataFrame(equity_curve)
    eq_df["cum_max"] = eq_df["equity"].cummax()
    eq_df["drawdown_pct"] = (eq_df["equity"] / eq_df["cum_max"] - 1.0) * 100.0

    n_months = len(eq_df)
    years = max(n_months / 12.0, 1e-6)
    cagr = ((eq_df["equity"].iloc[-1] / 100.0) ** (1.0 / years) - 1.0) * 100.0
    m_rets = eq_df["monthly_return_pct"] / 100.0
    sharpe = (m_rets.mean() / m_rets.std() * np.sqrt(12.0)) if m_rets.std() > 0 else 0.0
    max_dd = float(eq_df["drawdown_pct"].min())
    trades_df = pd.DataFrame(trade_log)
    win_rate = float((trades_df["net_return_pct"] > 0).mean() * 100.0) if not trades_df.empty else 0.0

    return {
        "market": market,
        "strategy_key": strategy_key,
        "name": rule["name"],
        "description": rule["description"],
        "metrics": {
            "cagr_pct": round(cagr, 2),
            "sharpe": round(float(sharpe), 2),
            "max_dd_pct": round(max_dd, 2),
            "final_equity": round(float(eq_df["equity"].iloc[-1]), 2),
            "total_trades": int(len(trades_df)),
            "win_rate_pct": round(win_rate, 1),
        },
        "equity_curve": eq_df.to_dict(orient="records"),
        "trades": trades_df.tail(50).to_dict(orient="records"),
    }


def generate_live_monthly_shortlist(
    market: str, market_data: dict[str, pd.DataFrame]
) -> dict:
    """
    Run the final winning strategy (B_CHAMPION) on the latest completed monthly bar
    to produce ranked shortlist entries and exit alerts for Telegram dispatch.
    """
    rule = STRATEGIES[market]["B_CHAMPION"]
    latest_dates = [df.index.max() for df in market_data.values() if not df.empty]
    if not latest_dates:
        return {"market": market, "as_of": "N/A", "shortlist": [], "exits": []}

    as_of_dt = max(latest_dates)
    ranked_df = _eligible_candidates(market_data, as_of_dt, rule, is_live=True)

    # Identify stocks breaking below 21-month EMA on latest bar
    exits = []
    for sym, df in market_data.items():
        if as_of_dt not in df.index or len(df) < 2:
            continue
        curr = df.loc[as_of_dt]
        prev = df.iloc[-2]
        if float(prev["Close"]) >= float(prev["EMA21"]) and float(curr["Close"]) < float(curr["EMA21"]):
            exits.append(
                {
                    "symbol": sym,
                    "close": round(float(curr["Close"]), 2),
                    "ema21": round(float(curr["EMA21"]), 2),
                }
            )

    return {
        "market": market,
        "strategy_name": rule["name"],
        "as_of": as_of_dt.strftime("%Y-%m-%d"),
        "shortlist": ranked_df.head(15).to_dict(orient="records") if not ranked_df.empty else [],
        "exits": exits[:15],
    }
