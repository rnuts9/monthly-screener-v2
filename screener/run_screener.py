from __future__ import annotations

from pathlib import Path

from data.scripts.paths import ROOT
from screener.strategies.coppock import latest_signals, load_all_indicators


def run_screener(data_dir: Path | None = None, output_path: Path | None = None):
    indicators = load_all_indicators(data_dir or ROOT / "data" / "datasets")
    signals = latest_signals(indicators)
    target = output_path or ROOT / "screener" / "tracker" / "signals.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    signals.to_csv(target, index=False)
    return indicators, signals


if __name__ == "__main__":
    _, latest = run_screener()
    print(f"Latest market signals: {len(latest):,}")
