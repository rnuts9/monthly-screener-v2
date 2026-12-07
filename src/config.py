"""
Self-contained configuration for monthly-screener-v2.
Zero external repository dependencies.
"""
import os

# Google Drive Storage Configuration
DRIVE_FOLDER_ID = os.getenv("DRIVE_FOLDER_ID", "1kRoAVYGbidXlEZbjBvrvDvbrDtiKJtqm")
GOOGLE_CREDENTIALS_JSON = os.getenv("GOOGLE_CREDENTIALS_JSON", "")

# Telegram Notification Configuration
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# Backtest Date Range
BACKTEST_START = "2022-04-01"
BACKTEST_END = "2026-11-30"

# Coppock Curve Parameters (Standard Monthly: WMA(10) of ROC(14) + ROC(11))
COPPOCK_WMA_PERIOD = 10
COPPOCK_ROC_LONG = 14
COPPOCK_ROC_SHORT = 11
EMA_EXIT_PERIOD = 21
MAX_HOLDINGS = 10

# Transaction Costs (Round-trip %)
TX_COST_US = 0.0010   # 0.10%
TX_COST_NSE = 0.0025  # 0.25%

# Champion & Challenger Definitions
# Ranked by Month-over-Month Coppock Acceleration (Strategy B framework) unless noted
STRATEGIES = {
    "US": {
        "B_CHAMPION": {
            "name": "Strategy B (Champion) - US",
            "rank_by": "coppock_accel",
            "min_price": 5.0,
            "min_turnover": 1_000_000,   # $1M avg daily dollar volume
            "next_open_ema_cap": 1.30,   # NextOpen <= 130% of 21-month EMA
            "description": "MoM Coppock acceleration rank, Close > 21-EMA, NextOpen <= 130% EMA21, Top 10 equal-weight."
        },
        "A_BASELINE": {
            "name": "Strategy A (Baseline Crossover) - US",
            "rank_by": "coppock_level",
            "min_price": 5.0,
            "min_turnover": 1_000_000,
            "next_open_ema_cap": None,
            "description": "Coppock > 0 crossover ranked by raw Coppock level, Close > 21-EMA, no extension cap."
        },
        "C1_UNCAPPED": {
            "name": "Challenger C1 (Uncapped Accel) - US",
            "rank_by": "coppock_accel",
            "min_price": 5.0,
            "min_turnover": 1_000_000,
            "next_open_ema_cap": None,
            "description": "MoM Coppock acceleration with liquidity floor only (no NextOpen EMA21 extension cap)."
        },
        "C3_STRICT": {
            "name": "Challenger C3 (Tight 115% Cap) - US",
            "rank_by": "coppock_accel",
            "min_price": 10.0,
            "min_turnover": 5_000_000,
            "next_open_ema_cap": 1.15,
            "description": "Strict liquidity ($10+, $5M+ turnover) and tight NextOpen <= 115% EMA21 cap."
        }
    },
    "NSE": {
        "B_CHAMPION": {
            "name": "Strategy B + C1 + 160% Cap (Champion) - NSE",
            "rank_by": "coppock_accel",
            "min_price": 50.0,           # INR 50 floor
            "min_turnover": 200_000_000, # INR 20 Cr daily turnover floor
            "next_open_ema_cap": 1.60,   # NextOpen <= 160% of 21-month EMA
            "description": "MoM Coppock acceleration, C1 liquidity (Price >= ₹50, Turnover >= ₹20 Cr), NextOpen <= 160% EMA21."
        },
        "A_BASELINE": {
            "name": "Strategy A (Baseline Crossover) - NSE",
            "rank_by": "coppock_level",
            "min_price": 50.0,
            "min_turnover": 200_000_000,
            "next_open_ema_cap": None,
            "description": "Basic Coppock > 0 crossover ranked by Coppock level, Close > 21-EMA, C1 liquidity."
        },
        "C1_UNCAPPED": {
            "name": "Challenger C1 (Liquidity Only, No Cap) - NSE",
            "rank_by": "coppock_accel",
            "min_price": 50.0,
            "min_turnover": 200_000_000,
            "next_open_ema_cap": None,
            "description": "MoM Coppock acceleration with C1 liquidity (Price >= ₹50, Turnover >= ₹20 Cr), uncapped extension."
        },
        "C3_STRICT": {
            "name": "Challenger C3 (130% Cap) - NSE",
            "rank_by": "coppock_accel",
            "min_price": 50.0,
            "min_turnover": 200_000_000,
            "next_open_ema_cap": 1.30,
            "description": "MoM Coppock acceleration with C1 liquidity and tighter NextOpen <= 130% EMA21 cap."
        }
    }
}

# Self-contained fallback/core ticker lists (used if Google Drive master lists are unavailable)
CORE_US_SYMBOLS = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "TSLA", "LLY", "WMT",
    "JPM", "UNH", "XOM", "V", "MA", "COST", "HD", "PG", "ORCL", "NFLX",
    "CRM", "AMD", "ADBE", "PEP", "TMO", "LIN", "ACN", "MCD", "CSCO", "ABT",
    "DHR", "GE", "CAT", "IBM", "QCOM", "INTU", "TXN", "AMGN", "ISRG", "NOW",
    "AMAT", "UBER", "GS", "BLK", "BKNG", "SPGI", "SYK", "VRTX", "PANW", "PLTR",
    "ANET", "CRWD", "KLAC", "LRCX", "MELI", "SNPS", "CDNS", "REGN", "APH", "TT"
]

CORE_NSE_SYMBOLS = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "BHARTIARTL.NS",
    "INFY.NS", "SBIN.NS", "LICI.NS", "ITC.NS", "HINDUNILVR.NS",
    "LT.NS", "BAJFINANCE.NS", "HCLTECH.NS", "MARUTI.NS", "SUNPHARMA.NS",
    "ADANIENT.NS", "KOTAKBANK.NS", "TITAN.NS", "ONGC.NS", "TATAMOTORS.NS",
    "NTPC.NS", "AXISBANK.NS", "ULTRACEMCO.NS", "ASIANPAINT.NS", "COALINDIA.NS",
    "BAJAJFINSV.NS", "HAL.NS", "BEL.NS", "TRENT.NS", "ZOMATO.NS",
    "M&M.NS", "POWERGRID.NS", "JSWSTEEL.NS", "TATASTEEL.NS", "DLF.NS",
    "SIEMENS.NS", "ABB.NS", "VBL.NS", "IOC.NS", "GRASIM.NS",
    "TECHM.NS", "HINDALCO.NS", "PIDILITIND.NS", "ADANIPORTS.NS", "INDIGO.NS",
    "DIVISLAB.NS", "CIPLA.NS", "DRREDDY.NS", "EICHERMOT.NS", "BRITANNIA.NS",
    "DIXON.NS", "PERSISTENT.NS", "COFORGE.NS", "POLYCAB.NS", "SUZLON.NS",
    "IRCTC.NS", "RVNL.NS", "MAZDOCK.NS", "CGPOWER.NS", "CUMMINSIND.NS"
]
