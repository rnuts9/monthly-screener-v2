from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ROOT / "data" / "datasets"
UNIVERSES = ROOT / "data" / "universes"
LOGS = ROOT / "data" / "logs"
SETTINGS = ROOT / "config" / "settings.json"
OUTPUT_COLUMNS = ["Date", "Symbol", "Open", "High", "Low", "Close", "Adj Close", "Volume"]
