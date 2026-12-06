# Monthly Screener

A private monthly market-data pipeline, signal screener, position tracker, backtest, and downloadable offline dashboard for US equities, NSE equities, and crypto.

## What runs each month

The GitHub Actions workflow runs at **10:00 p.m. Asia/Kolkata on the 1st** (`30 16 1 * *` UTC), and can also be started with **Actions → Monthly pipeline → Run workflow**. It updates monthly bars and current universes, validates all three datasets, evaluates strategies, appends idempotent tracker events, and builds a self-contained HTML dashboard. A validation failure stops the run before tracker, backtest, or dashboard outputs are updated.

The dashboard is uploaded as a private GitHub Actions artifact; it is not hosted publicly. Open the successful workflow run and download the `monthly-dashboard` artifact. Generated datasets, universes, logs, tracker history, and backtest outputs are committed to this private repository so future runs have a persistent baseline.

## Strategies and tracking rules

* **Monthly Coppock** (US, NSE, Crypto): monthly Coppock crosses above zero from at/below zero, and Close is above EMA21. Coppock is WMA(11) of ROC(10) + ROC(14); minimum history is 25 observations for equities and 36 for crypto. This source screener defines an entry signal, but no live position exit. The tracker therefore records its signal events only and does not invent exits.
* **Coppock Challenger / Strategy B** (US, NSE): Coppock crosses above zero, Close > EMA21, Coppock > 5, and Close is no more than 30% above EMA21. Entries execute at the next calendar month's Open; the position exits when a monthly Close is below EMA21, at the following calendar month's Open. Missing calendar months are not bridged. These are the source backtest rules. The live tracker has no forced liquidation; the historical backtest uses a dataset-end mark for still-open positions.

Signal history and Strategy B entry/exit events are keyed by market, strategy, symbol, event type, signal month, and execution month, so rerunning a month does not duplicate records. The backtest uses the same indicator, entry, and exit definitions as the challenger.

## Data sources and limitations

| Market | Universe and monthly prices | Limitations |
|---|---|---|
| US | Nasdaq Trader symbol directories; Yahoo Finance monthly OHLCV, including adjusted close | Current active symbols only; delisted securities and historical universe membership are not reconstructed. Price rows retain source provenance and are screened for large monthly jumps and missing months. |
| NSE | NSE EQ-series bhavcopies, adjusted using NSE corporate-action records | Current EQ snapshot only; no point-in-time membership. Splits, bonuses, and rights are applied to pre-ex-date daily bars before monthly aggregation; dividends affect `Adj Close` only. Unparsed or unsupported actions are flagged and excluded from signals. |
| Crypto | Current CoinGecko top 100 by market cap; Yahoo Finance monthly USD pairs | Current membership only; historical top-100 constituents and complete Yahoo coverage are not guaranteed. |

The configured historical start is **2020-01-01** for all markets. A refresh backfills US and NSE data when the saved dataset starts later; the crypto downloader refreshes its current universe from the configured start. Coverage before a symbol's listing date is naturally unavailable. Only completed calendar months are retained. Data is research-grade, not survivorship-bias-free.

The US history is seeded with the split-aware monthly snapshot from `rnuts9/stock-screeners` at commit `c3dd2f28daac94c646f2d40a7849e2e970d41e5f` (Git blob `e17a28769a708a6724c2c0e1b69a28f1627a39c1`). For matching symbol-months, that snapshot takes precedence; provider-only symbols and months remain in the dataset with explicit provenance. Run `python -m data.scripts.seed_us_split_adjusted_history --legacy-csv <path-to-pinned-us_monthly.csv>` to repeat the merge. It writes `us_price_source.json`, a per-symbol `us_price_coverage.csv`, and `us_price_review.csv` under `data/logs/`. The audit quarantines invalid OHLC rows and flags monthly close ratios above 5x or below 0.2x and internal missing-month gaps. A symbol is screener-eligible only when it has legacy-snapshot history and no detected jump, gap, or invalid row. This is a conservative quality screen, not proof of corporate-action correctness; flagged and provider-only symbols remain in the dataset for review but do not produce US Coppock signals. The recurring downloader preserves legacy rows on overlap, refreshes provider-only rows, and recomputes the audit. Review these logs before relying on backtest results.

NSE's official archive changed from `TIMESTAMP` (`DD-MMM-YYYY`) to `TradDt` (ISO `YYYY-MM-DD`) in July 2024; each schema is parsed explicitly. To rebuild NSE history from 2020 using official daily archives, run `python -m data.scripts.download_nse_monthly --corporate-action-rebuild`. The rebuild obtains the NSE corporate-action feed, matches by ISIN and ex-date, and uses the event symbol only when its history has one ISIN or every ISIN transition is corroborated by an official split/bonus event. It adjusts daily OHLC/volume for supported splits and bonuses, applies TERP to rights issues with complete terms, and computes dividend-adjusted `Adj Close`; it then aggregates daily bars to monthly. Same-date dividend records are combined before total-return adjustment. The recurring updater applies new-period actions to existing history and stops for a full rebuild if it discovers a newly disclosed action in already-saved months or a changed action feed. It will not append unadjusted bars to adjusted history.

The action ledger is `data/logs/nse_corporate_actions.csv`; `nse_corporate_action_review.csv` lists actions that require review and records a reason. The price audit writes `nse_price_coverage.csv` and `nse_price_review.csv`. Unresolved actions and structural anomalies exclude the affected symbols from NSE Coppock signals/backtests. `PASS_STRUCTURAL_SPLIT_ADJUSTED` means the symbol passed configured checks and has no unresolved action in the NSE feed; it is not a guarantee of perfect source coverage or point-in-time membership. Dividends are not removed from traded OHLC, so use `Adj Close` for dividend-inclusive historical returns. Buybacks do not mechanically change per-share units and are recorded as no-price-adjustment events. Rights issues with incomplete terms, demergers, and other events without defensible adjustment terms remain flagged rather than inferred from price jumps.

GitHub rejects individual files above 100 MB; check dataset sizes before committing unusually large histories.

## Repository layout

```text
data/
  datasets/       Monthly OHLCV CSVs
  universes/      Current symbol snapshots
  logs/           Download, validation, and US/NSE price-quality reports
  scripts/        Universe builders, downloaders, quality audit, validation, pipeline runner
screener/
  strategies/     Coppock and Strategy B signal definitions
  tracker/        Idempotent event history and current positions
backtests/
  strategies/     Historical Strategy B backtest
  results/        Trade ledger, monthly returns, summary
dashboard/        Offline HTML dashboard generator
config/           Market, history, and strategy settings
tests/            Focused unit tests
.github/workflows/ Scheduled and manual pipeline
```

## Local use

Requires Python 3.11 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m data.scripts.update_all
```

On the initial run, the current universes and monthly histories from 2020 onward are fetched from the providers. If an existing dataset begins after 2020, the next pipeline run backfills the missing earlier months and preserves its later rows. The pipeline requires network access to Nasdaq Trader, NSE archives, CoinGecko, and Yahoo Finance. To regenerate only the dashboard from already validated outputs, run `python -m dashboard.generate`.

## Outputs

* `data/datasets/{us,nse,crypto}_monthly.csv`
* `data/universes/{us,nse,crypto}_universe.csv`
* `data/logs/quality_report.csv`, provider failure/download summaries, and US/NSE price-quality coverage/review reports
* `screener/tracker/event_history.csv`, `current_positions.csv`, and `signals.csv`
* `backtests/results/{trades,monthly_returns,summary}.csv`
* `dashboard/monthly_dashboard.html` (workflow artifact; intentionally ignored by Git)

Telegram notifications are not enabled by default. If added, configure them as repository Actions secrets and require explicit opt-in; never store tokens in code or data.
