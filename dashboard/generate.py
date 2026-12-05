from __future__ import annotations

import html
from pathlib import Path

import numpy as np
import pandas as pd

from data.scripts.paths import DATASETS, ROOT


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def _svg_chart(frame: pd.DataFrame) -> str:
    if frame.empty:
        return "<p>No monthly history is available for this market.</p>"
    data = frame.copy()
    data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
    data = data.dropna(subset=["Date"]).tail(36)
    close = pd.to_numeric(data["Close"], errors="coerce").dropna().tolist()
    ema = pd.to_numeric(data["EMA21"], errors="coerce").tolist() if "EMA21" in data else []
    coppock = pd.to_numeric(data["Coppock"], errors="coerce").tolist() if "Coppock" in data else []
    volume = pd.to_numeric(data["Volume"], errors="coerce").fillna(0).tolist() if "Volume" in data else []
    if not close:
        return "<p>No valid close values are available.</p>"

    def polyline(values, minimum, maximum, top=20, height=125):
        points = []
        span = maximum - minimum or 1
        for index, value in enumerate(values):
            if pd.isna(value):
                continue
            x = 20 + index * 560 / max(1, len(values) - 1)
            y = top + height - (float(value) - minimum) / span * height
            points.append(f"{x:.1f},{y:.1f}")
        return " ".join(points)

    low, high = min(close), max(close)
    price_points = polyline(close, low, high)
    ema_points = polyline(ema, low, high)
    max_volume = max(volume) if volume else 0
    bars = []
    for index, value in enumerate(volume):
        x = 20 + index * 560 / max(1, len(volume) - 1)
        height = 28 * value / max_volume if max_volume else 0
        bars.append(f'<rect x="{x - 3:.1f}" y="{180 - height:.1f}" width="6" height="{height:.1f}"/>')
    valid_coppock = [float(value) for value in coppock if pd.notna(value)]
    coppock_points = (
        polyline(coppock, min(valid_coppock), max(valid_coppock), top=220, height=65)
        if valid_coppock else ""
    )
    return (
        '<svg viewBox="0 0 600 310" role="img" aria-label="Monthly close, EMA21, volume, and Coppock">'
        '<text x="20" y="12">Close / EMA21</text>'
        f'<polyline points="{price_points}" fill="none" stroke="#1f6feb" stroke-width="2"/>'
        f'<polyline points="{ema_points}" fill="none" stroke="#d29922" stroke-width="2" stroke-dasharray="5 4"/>'
        '<text x="20" y="170">Monthly volume</text>'
        f'<g fill="#8b949e" opacity=".65">{"".join(bars)}</g>'
        '<text x="20" y="215">Coppock</text>'
        f'<polyline points="{coppock_points}" fill="none" stroke="#a371f7" stroke-width="2"/>'
        "</svg>"
    )


def generate_dashboard(
    root: Path = ROOT,
    data_dir: Path | None = None,
    output_path: Path | None = None,
) -> Path:
    data_dir = data_dir or root / "data" / "datasets"
    output_path = output_path or root / "dashboard" / "monthly_dashboard.html"
    signal_path = root / "screener" / "tracker" / "signals.csv"
    event_path = root / "screener" / "tracker" / "event_history.csv"
    position_path = root / "screener" / "tracker" / "current_positions.csv"
    quality_path = root / "data" / "logs" / "quality_report.csv"
    signals = _read_csv(signal_path)
    events = _read_csv(event_path)
    positions = _read_csv(position_path)
    quality = _read_csv(quality_path)
    charts, markets = [], ["US", "NSE", "CRYPTO"]
    for market, filename in (
        ("US", "us_monthly.csv"), ("NSE", "nse_monthly.csv"), ("CRYPTO", "crypto_monthly.csv")
    ):
        data = _read_csv(data_dir / filename)
        if data.empty:
            continue
        latest_date = pd.to_datetime(data["Date"], errors="coerce").max()
        data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
        data = data[data["Date"].dt.to_period("M") == latest_date.to_period("M")]
        candidates = (
            signals.loc[signals["Market"] == market, "Symbol"].astype(str).tolist()
            if not signals.empty and "Market" in signals
            else []
        )
        if not candidates and "Volume" in data:
            data["Volume"] = pd.to_numeric(data["Volume"], errors="coerce")
            candidates = (
                data.groupby("Symbol")["Volume"].sum().nlargest(3).index.astype(str).tolist()
            )
        for symbol in candidates[:3]:
            history = _read_csv(data_dir / filename)
            history = history[history["Symbol"].astype(str) == symbol].sort_values("Date")
            if history.empty:
                continue
            if "EMA21" not in history or "Coppock" not in history:
                from screener.strategies.coppock import calculate_indicators

                history = calculate_indicators(history, market)
            charts.append(
                f'<article class="chart" data-market="{html.escape(market)}">'
                f"<h3>{html.escape(market)} · {html.escape(symbol)}</h3>"
                f"{_svg_chart(history)}</article>"
            )
    signal_rows = []
    for _, row in signals.iterrows():
        market = html.escape(str(row.get("Market", "")))
        strategy = html.escape(str(row.get("Strategy", "")))
        signal_rows.append(
            f'<tr data-market="{market}" data-strategy="{strategy}">'
            f"<td>{market}</td><td>{strategy}</td><td>{html.escape(str(row.get('Symbol', '')))}</td>"
            f"<td>{html.escape(str(row.get('Signal_Month', '')))}</td>"
            f"<td>{pd.to_numeric(row.get('Close'), errors='coerce'):.2f}</td>"
            f"<td>{pd.to_numeric(row.get('EMA21'), errors='coerce'):.2f}</td>"
            f"<td>{pd.to_numeric(row.get('Coppock'), errors='coerce'):.2f}</td></tr>"
        )
    event_rows = []
    if not events.empty:
        events = events.sort_values("Execution_Month", ascending=False).head(500)
        for _, row in events.iterrows():
            event_rows.append(
                f'<tr data-market="{html.escape(str(row.get("Market", "")))}" '
                f'data-strategy="{html.escape(str(row.get("Strategy", "")))}">'
                f"<td>{html.escape(str(row.get('Market', '')))}</td>"
                f"<td>{html.escape(str(row.get('Strategy', '')))}</td>"
                f"<td>{html.escape(str(row.get('Symbol', '')))}</td>"
                f"<td>{html.escape(str(row.get('Event_Type', '')))}</td>"
                f"<td>{html.escape(str(row.get('Signal_Month', '')))}</td>"
                f"<td>{html.escape(str(row.get('Execution_Month', '')))}</td></tr>"
            )
    quality_rows = [
        f'<tr data-market="{html.escape(str(row.get("Market", "")))}">'
        + "".join(f"<td>{html.escape(str(row.get(key, '')))}</td>" for key in (
            "Market", "Rows", "Symbols", "Last_Date", "Duplicate_Keys", "Duplicate_Months",
            "Invalid_OHLC", "Negative_Volume", "Missing_Month_Gaps", "Status"
        )) + "</tr>"
        for _, row in quality.iterrows()
    ]
    position_rows = [
        f'<tr data-market="{html.escape(str(row.get("Market", "")))}" '
        f'data-strategy="{html.escape(str(row.get("Strategy", "")))}">'
        f"<td>{html.escape(str(row.get('Market', '')))}</td>"
        f"<td>{html.escape(str(row.get('Strategy', '')))}</td>"
        f"<td>{html.escape(str(row.get('Symbol', '')))}</td>"
        f"<td>{html.escape(str(row.get('Signal_Month', '')))}</td>"
        f"<td>{pd.to_numeric(row.get('Entry_Price'), errors='coerce'):.2f}</td>"
        f"<td>{pd.to_numeric(row.get('Last_Close'), errors='coerce'):.2f}</td>"
        f"<td>{pd.to_numeric(row.get('Unrealized_Return_Pct'), errors='coerce'):.2f}%</td></tr>"
        for _, row in positions.iterrows()
    ]
    market_options = "".join(f'<option value="{market}">{market}</option>' for market in markets)
    strategy_options = (
        '<option value="all">All strategies</option>'
        '<option value="Monthly Coppock">Monthly Coppock</option>'
        '<option value="Coppock Challenger">Coppock Challenger</option>'
    )
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Monthly Screener Dashboard</title>
<style>
:root{{color-scheme:dark;--bg:#0d1117;--panel:#161b22;--line:#30363d;--text:#e6edf3;--muted:#8b949e;--blue:#1f6feb}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:15px system-ui,sans-serif}}
main{{max-width:1400px;margin:auto;padding:28px}}header{{border-bottom:1px solid var(--line);margin-bottom:20px}}
h1{{margin:0 0 6px}}.muted{{color:var(--muted)}}section{{margin:24px 0}}.panel,.chart{{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:16px;margin:12px 0}}
.controls{{display:flex;gap:12px;flex-wrap:wrap;margin:12px 0}}select{{background:var(--panel);color:var(--text);border:1px solid var(--line);padding:8px;border-radius:6px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:12px}}svg{{width:100%;height:auto}}svg text{{fill:var(--muted);font-size:11px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{padding:8px;text-align:left;border-bottom:1px solid var(--line)}}th{{color:var(--muted);position:sticky;top:0;background:var(--panel)}}
.table-wrap{{overflow:auto;max-height:520px}}.pass{{color:#3fb950}}.fail{{color:#f85149}}@media(max-width:600px){{main{{padding:14px}}}}
</style></head>
<body><main><header><h1>Monthly Screener</h1><p class="muted">US equities · NSE equities · Crypto · Generated from validated completed-month data</p></header>
<section class="panel"><h2>Data quality</h2><div class="table-wrap"><table><thead><tr><th>Market</th><th>Rows</th><th>Symbols</th><th>Last date</th><th>Duplicate keys</th><th>Duplicate months</th><th>Invalid OHLC</th><th>Negative volume</th><th>Missing months</th><th>Status</th></tr></thead><tbody id="quality-rows">{"".join(quality_rows) or "<tr><td colspan='10'>No quality report.</td></tr>"}</tbody></table></div></section>
<section><h2>Price, volume, and indicator history</h2><p class="muted">Up to three current signal symbols per market, or representative high-volume symbols if there are no signals. Blue: close; gold: EMA21; purple: Coppock.</p><div class="grid">{"".join(charts) or "<p>No validated monthly data available.</p>"}</div></section>
<section class="panel"><h2>Latest signals</h2><div class="controls"><label>Market <select id="market-filter"><option value="all">All markets</option>{market_options}</select></label><label>Strategy <select id="strategy-filter">{strategy_options}</select></label></div>
<div class="table-wrap"><table><thead><tr><th>Market</th><th>Strategy</th><th>Symbol</th><th>Signal month</th><th>Close</th><th>EMA21</th><th>Coppock</th></tr></thead><tbody id="signal-rows">{"".join(signal_rows) or "<tr><td colspan='7'>No latest-month signals.</td></tr>"}</tbody></table></div></section>
<section class="panel"><h2>Strategy B entries and exits</h2><p class="muted">Entries and exits use the source next-month-open execution rule. Monthly Coppock does not define an exit rule and is not included in this position tracker.</p><div class="table-wrap"><table><thead><tr><th>Market</th><th>Strategy</th><th>Symbol</th><th>Event</th><th>Signal month</th><th>Execution month</th></tr></thead><tbody id="event-rows">{"".join(event_rows) or "<tr><td colspan='6'>No tracker events yet.</td></tr>"}</tbody></table></div></section>
<section class="panel"><h2>Current Strategy B positions</h2><div class="table-wrap"><table><thead><tr><th>Market</th><th>Strategy</th><th>Symbol</th><th>Signal month</th><th>Entry price</th><th>Last close</th><th>Unrealized return</th></tr></thead><tbody id="position-rows">{"".join(position_rows) or "<tr><td colspan='7'>No open positions.</td></tr>"}</tbody></table></div></section>
<footer class="muted">Offline dashboard; no external scripts, fonts, or public hosting.</footer></main>
<script>
const filters=[document.getElementById('market-filter'),document.getElementById('strategy-filter')];
function applyFilters(){{const market=filters[0].value;const strategy=filters[1].value;for(const row of document.querySelectorAll('#signal-rows tr,#event-rows tr,#position-rows tr')){{row.hidden=(market!=='all'&&row.dataset.market!==market)||(strategy!=='all'&&row.dataset.strategy!==strategy)}}for(const row of document.querySelectorAll('#quality-rows tr,.chart')){{row.hidden=market!=='all'&&row.dataset.market!==market}}}}
filters.forEach(filter=>filter.addEventListener('change',applyFilters));
</script></body></html>"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(document, encoding="utf-8")
    return output_path


if __name__ == "__main__":
    print(generate_dashboard())
