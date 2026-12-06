# US Coppock backtest: 2022-01 to 2025-11 inclusive

**Data through:** 2026-11 close

**Entry rule:** Monthly Coppock crosses from at/below zero to above zero, and monthly close is above EMA21. Minimum history is 25 monthly bars.

**Entry execution:** Next calendar month's open.

**Exit:** A monthly close below EMA21 exits at the next consecutive calendar month's open. All remaining priced positions are force-liquidated at the 2026-11 close.

## Results

| Metric | Result |
|---|---:|
| Eligible entry signals | 2,692 |
| Executed entries | 2,689 |
| Signals ignored while a position was open | 3 |
| Signals without a consecutive next-month open | 0 |
| Natural EMA21 exits | 2,393 |
| Forced cutoff liquidations | 295 |
| Unpriced at cutoff | 1 (EBMT (last mark 2026-10-31: 21.21)) |
| Priced trades | 2,688 |
| Winning / losing / breakeven | 880 / 1,805 / 3 |
| Win rate | 32.74% |
| Mean / median trade return | 11.63% / -7.55% |
| Average winner / loser | 70.05% / -16.83% |
| Profit factor | 2.03 |
| Best / worst trade | 1,264.20% / -96.74% |
| Mean holding period | 9.59 months |

Returns are unweighted per-trade price returns, not portfolio returns. They exclude transaction costs, slippage, dividends, and taxes. The universe is the current US listing snapshot and does not include historical delisted constituents, so survivorship bias is present.
