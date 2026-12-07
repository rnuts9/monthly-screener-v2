# monthly-screener-v2 (Self-Contained)

Consolidated, single-version monthly Coppock Momentum backtester, Champion vs. Challenger comparator, and automated Telegram shortlist dispatcher for **NSE** and **US** equities.

## Repository Structure (Clean, No Legacy Versions)

```text
monthly-screener-v2/
├── .github/workflows/
│   └── monthly-pipeline.yml      # Runs automatically on the 1st of every month (08:00 IST)
├── src/
│   ├── config.py                 # Universe rules, Champion (Strategy B) & Challenger parameters
│   ├── data_loader.py            # Self-contained OHLCV updater & 21-EMA / Coppock calculator
│   ├── backtest_engine.py        # Canonical backtester + live ranked shortlist generator
│   ├── html_reporter.py          # Single-file HTML dashboard generator
│   ├── telegram_notifier.py      # Ranked monthly shortlist Telegram dispatcher
│   └── drive_sync.py             # Optional Google Drive artifact sync
├── output/
│   ├── backtest_champion_challengers.html
│   ├── shortlist_nse_champion.csv
│   └── shortlist_us_champion.csv
├── run_monthly.py                # Single entry point
└── requirements.txt
```

## Cleanup Instructions for Existing Repo
Remove all intermediate/legacy scripts (`update_all.py`, `coppock_challenger.py`, `position_tracker.py`, `generate.py`, `*_v1.py`, `*_old.py`, or scratch notebooks) and replace with this archive so only one canonical code path exists.

## Required GitHub Repository Secrets
- `TELEGRAM_BOT_TOKEN` — Bot token from `@BotFather`
- `TELEGRAM_CHAT_ID` — Target Telegram chat/channel ID
- `GOOGLE_CREDENTIALS_JSON` — *(Optional)* Service account JSON for syncing universe CSVs and HTML reports to Google Drive
- `DRIVE_FOLDER_ID` — *(Optional)* Defaults to `1kRoAVYGbidXlEZbjBvrvDvbrDtiKJtqm`
