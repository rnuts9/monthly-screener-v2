# Coppock strategy report — November 30, 2026

## Snapshot

Signals were recalculated from monthly bars through **November 30, 2026**. The data validator reports all three datasets passing with no duplicate dates, duplicate symbol-months, invalid OHLC bars, or negative volume.

| Market | Latest monthly Coppock signals | Strategy B challenger signals | Monthly bars | Symbols |
|---|---:|---:|---:|---:|
| US | 50 | 16 | 322,569 | 5,463 |
| NSE | 35 | 13 | 152,859 | 3,427 |
| Crypto | 0 | 0 | 6,685 | 129 |
| **Total** | **85** | **29** | **482,113** | **9,019** |

The market-specific data files each end on November 30, 2026. The CSV lists all 114 signals with close, EMA21, Coppock, previous Coppock, and the one-month Coppock change.

## Is this based on the steepest slope?

**No.** Neither strategy ranks candidates by the steepest price slope or Coppock slope. The Monthly Coppock setup requires a monthly Coppock cross from at/below zero to above zero and a close above EMA21. Coppock is the 11-period weighted moving average of ROC(10) plus ROC(14). Strategy B adds Coppock above 5 and a close no more than 30% above EMA21. Its qualifying cross necessarily has a positive one-month Coppock change; that change is reported for context, not used to rank signals.

## Strategy B entries from the last 12 months

The entry window is based on **execution month**, inclusive from December 2025 through November 2026. It contains 519 entries: **238 closed exits** and **281 still open** at the November 30 mark. Every recorded exit in this cohort followed the source rule: monthly close below EMA21, then execution at the next available consecutive calendar month's open. Missing months are not skipped over to manufacture an exit.

| Market | Closed exits | Winners | Win rate | Mean return | Median return | Still open | Open positions above entry | Mean open mark return |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| US | 163 | 5 | 3.1% | -17.02% | -17.13% | 214 | 144 | 18.41% |
| NSE | 75 | 38 | 50.7% | 7.06% | 0.12% | 67 | 61 | 36.26% |
| **Total** | **238** | **43** | **18.1%** | **-9.43%** | **-12.14%** | **281** | **205** | 22.66% |

Returns are unweighted price returns from next-month-open entry to next-month-open exit. Open-position returns are marks from entry price to November close, not realized exits. These figures exclude fees, slippage, dividends, and taxes; the open cohort should not be compared to completed trade returns as if it were closed.

The detailed [November signal list](coppock_signals_2026-11.csv) and [12-month Strategy B entry/exit ledger](coppock_challenger_entries_2025-12_to_2026-11.csv) are included alongside this report. The ledger contains both the 238 closed rows and 281 open positions.

## Longer-history Strategy B context

The full available-history backtest through November 2026 has 1,113 closed US trades (241 positive; 21.7% winners; mean -2.90%) and 329 closed NSE trades (199 positive; 60.5% winners; mean 25.63%). This is a simple per-trade price-return summary, not a portfolio-level or risk-adjusted result.

## Reconciliation with the previously better US result

The US **-2.90%** above is not comparable to the prior **+14.78%** result: it covers all closed Strategy B trades from the available history, while the older saved result used a fixed April 2025–March 2026 signal window and forced open positions out at the October 2026 close. The November report's last-12-month figures are another, shorter cohort and include only exits completed by November.

The older result also does not appear to use the current strict Challenger entry filters. Its saved ledger's 531 actual entries match the base Coppock cross-plus-EMA21 condition, while only 144 of its 529 priced rows match the strict Challenger filters when checked against the source repository's current US data. The current source backtest script sets a January–December 2025 signal window, but its saved summary says April 2025–March 2026; those saved results are therefore not reproducible from that script revision as-is.

To compare rules on the same April 2025–March 2026 signal window and October 2026 close liquidation, both were rerun below. The base rule is the Coppock zero-cross with close above EMA21; the Challenger adds Coppock > 5 and close no more than 30% above EMA21. The source and new-repository snapshots differ substantially in symbol coverage, so their results should not be mixed.

| US dataset snapshot | Entry rule | Priced trades | Winners | Win rate | Mean return | Median return |
|---|---|---:|---:|---:|---:|---:|
| Earlier saved source result | Base Coppock | 529 | 240 | 45.4% | 14.78% | -2.94% |
| Source repository snapshot | Base Coppock | 573 | 265 | 46.3% | 13.96% | -2.65% |
| Source repository snapshot | Strict Challenger | 160 | 89 | 55.6% | 18.77% | 5.58% |
| New repository snapshot | Base Coppock | 891 | 355 | 39.8% | 8.27% | -6.60% |
| New repository snapshot | Strict Challenger | 299 | 130 | 43.5% | 8.84% | -5.44% |

These are unweighted per-trade returns, not compounded portfolio returns. The new repository includes 5,448 US symbols through October in this comparison, versus 3,107 in the source snapshot. Entry-rule and universe differences explain why the headline numbers disagree; the original higher result is a reasonable historical reference for the broader base rule, but not a same-data, same-rule result for the strict Challenger.

## Rules and limitations

* **Monthly Coppock:** minimum 25 monthly observations for US/NSE and 36 for crypto; cross above zero and close above EMA21. The source strategy has **no exit rule**, so it produces signals only; it is not assigned invented exits.
* **Coppock Challenger (US/NSE only):** the same Coppock/EMA conditions plus Coppock > 5 and close no more than 30% above EMA21. Enter next month's open; exit after a monthly close below EMA21 at the next consecutive calendar month's open. The live tracker has no forced liquidation.
* US and crypto universes are current snapshots, not point-in-time histories. NSE uses the available current symbol history and unadjusted OHLC. Survivorship and corporate-action limitations can materially affect backtest results.
