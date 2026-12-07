"""
Generates a single self-contained HTML dashboard (`output/backtest_champion_challengers.html`)
displaying all Champion & Challenger metrics, interactive equity curves, drawdown charts,
live monthly shortlists, and trade logs with zero external CDN dependencies required for tables.
"""
import json
import os
from datetime import datetime, timezone


def build_champion_challenger_html(
    backtest_results: list[dict],
    live_shortlists: dict[str, dict],
    output_path: str,
) -> str:
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    generated_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    payload_json = json.dumps(
        {"results": backtest_results, "shortlists": live_shortlists},
        default=str,
    )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Coppock Champion vs. Challengers — Backtest & Live Screener</title>
<style>
  :root {{
    --bg: #0f172a;
    --card: #1e293b;
    --border: #334155;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --win: #22c55e;
    --loss: #ef4444;
    --gold: #f59e0b;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    padding: 24px;
    line-height: 1.5;
  }}
  .container {{ max-width: 1360px; margin: 0 auto; }}
  header {{
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    border-bottom: 1px solid var(--border);
    padding-bottom: 16px;
    margin-bottom: 24px;
    flex-wrap: wrap;
    gap: 12px;
  }}
  h1 {{ margin: 0; font-size: 1.6rem; letter-spacing: -0.02em; }}
  .subtitle {{ color: var(--muted); font-size: 0.9rem; margin-top: 4px; }}
  .badge {{
    display: inline-block;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
  }}
  .badge-champ {{ background: rgba(34, 197, 94, 0.18); color: var(--win); border: 1px solid rgba(34, 197, 94, 0.4); }}
  .badge-chal {{ background: rgba(148, 163, 184, 0.15); color: var(--muted); border: 1px solid var(--border); }}
  .tabs {{ display: flex; gap: 10px; margin-bottom: 20px; }}
  .tab-btn {{
    background: var(--card);
    color: var(--text);
    border: 1px solid var(--border);
    padding: 8px 18px;
    border-radius: 8px;
    cursor: pointer;
    font-weight: 600;
  }}
  .tab-btn.active {{ background: var(--accent); color: #0f172a; border-color: var(--accent); }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-bottom: 24px; }}
  @media (max-width: 960px) {{ .grid-2 {{ grid-template-columns: 1fr; }} }}
  .card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px;
    margin-bottom: 20px;
  }}
  .card h2 {{ margin: 0 0 12px 0; font-size: 1.1rem; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
  th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; }}
  tr:hover {{ background: rgba(255,255,255,0.03); }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .pos {{ color: var(--win); font-weight: 600; }}
  .neg {{ color: var(--loss); font-weight: 600; }}
  canvas {{ width: 100%; height: 290px; display: block; }}
</style>
</head>
<body>
<div class="container">
  <header>
    <div>
      <h1>Coppock Momentum Strategy — Champion vs. Challengers</h1>
      <div class="subtitle">Self-contained backtest ledger &amp; monthly live screener rankings (Top 10 equal-weight, 21-EMA exit)</div>
    </div>
    <div class="subtitle">Generated: {generated_ts}</div>
  </header>

  <div class="tabs">
    <button class="tab-btn active" onclick="selectMarket('NSE', this)">NSE Universe (India)</button>
    <button class="tab-btn" onclick="selectMarket('US', this)">US Equities Universe</button>
  </div>

  <div class="card">
    <h2 id="matrix-title">Champion &amp; Challenger Performance Matrix</h2>
    <div style="overflow-x:auto;">
      <table id="metrics-table">
        <thead>
          <tr>
            <th>Variant</th>
            <th>Role</th>
            <th>Rule Summary</th>
            <th class="num">Net CAGR</th>
            <th class="num">Sharpe</th>
            <th class="num">Max DD</th>
            <th class="num">Win Rate</th>
            <th class="num">Trades</th>
            <th class="num">Final Equity ($100)</th>
          </tr>
        </thead>
        <tbody></tbody>
      </table>
    </div>
  </div>

  <div class="grid-2">
    <div class="card">
      <h2>Cumulative Equity Curve (Base = 100)</h2>
      <canvas id="equity-canvas" width="620" height="290"></canvas>
    </div>
    <div class="card">
      <h2>Drawdown Profile (%)</h2>
      <canvas id="dd-canvas" width="620" height="290"></canvas>
    </div>
  </div>

  <div class="grid-2">
    <div class="card">
      <h2 id="shortlist-title">Latest Monthly Champion Shortlist (Ranked)</h2>
      <div style="overflow-x:auto;">
        <table id="shortlist-table">
          <thead>
            <tr>
              <th>Rank</th>
              <th>Symbol</th>
              <th class="num">Close</th>
              <th class="num">21-EMA</th>
              <th class="num">Ext %</th>
              <th class="num">Coppock</th>
              <th class="num">MoM Accel</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2>Champion Recent Closed Trades</h2>
      <div style="overflow-x:auto;">
        <table id="trades-table">
          <thead>
            <tr>
              <th>Symbol</th>
              <th>Exit Month</th>
              <th class="num">Entry</th>
              <th class="num">Exit</th>
              <th class="num">Net Return</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
    </div>
  </div>
</div>

<script>
const DATA = {payload_json};
const COLORS = {{
  "B_CHAMPION": "#22c55e",
  "C1_UNCAPPED": "#38bdf8",
  "C3_STRICT": "#f59e0b",
  "A_BASELINE": "#a855f7"
}};

function drawLineChart(canvasId, seriesList, valueKey, isDrawdown) {{
  const canvas = document.getElementById(canvasId);
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  if (!seriesList.length || !seriesList[0].curve.length) return;

  const padL = 48, padR = 16, padT = 24, padB = 28;
  const plotW = W - padL - padR, plotH = H - padT - padB;

  let allVals = [];
  seriesList.forEach(s => s.curve.forEach(pt => allVals.push(pt[valueKey])));
  let minV = isDrawdown ? Math.min(...allVals, -5) : Math.min(...allVals, 95);
  let maxV = isDrawdown ? 0 : Math.max(...allVals, 110);
  if (maxV === minV) maxV += 1;

  // Grid lines
  ctx.strokeStyle = "#334155";
  ctx.fillStyle = "#94a3b8";
  ctx.font = "11px sans-serif";
  ctx.lineWidth = 1;
  for (let g = 0; g <= 4; g++) {{
    const y = padT + (plotH * g) / 4;
    const val = maxV - ((maxV - minV) * g) / 4;
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.fillText(val.toFixed(0) + (isDrawdown ? "%" : ""), 6, y + 4);
  }}

  // Lines
  seriesList.forEach(s => {{
    ctx.strokeStyle = COLORS[s.key] || "#38bdf8";
    ctx.lineWidth = s.key === "B_CHAMPION" ? 2.8 : 1.6;
    ctx.beginPath();
    s.curve.forEach((pt, i) => {{
      const x = padL + (plotW * i) / Math.max(s.curve.length - 1, 1);
      const y = padT + plotH * (1 - (pt[valueKey] - minV) / (maxV - minV));
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }});
    ctx.stroke();
  }});

  // Legend
  let lx = padL;
  seriesList.forEach(s => {{
    ctx.fillStyle = COLORS[s.key] || "#38bdf8";
    ctx.fillRect(lx, 6, 12, 8);
    ctx.fillStyle = "#f1f5f9";
    ctx.fillText(s.key, lx + 16, 14);
    lx += 115;
  }});
}}

function selectMarket(market, btn) {{
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
  if (btn) btn.classList.add("active");

  const filtered = DATA.results.filter(r => r.market === market);
  const tbody = document.querySelector("#metrics-table tbody");
  tbody.innerHTML = "";
  filtered.forEach(r => {{
    const isChamp = r.strategy_key === "B_CHAMPION";
    const m = r.metrics;
    tbody.innerHTML += `
      <tr>
        <td><strong>${{r.name}}</strong></td>
        <td><span class="badge ${{isChamp ? 'badge-champ' : 'badge-chal'}}">${{isChamp ? 'CHAMPION' : 'CHALLENGER'}}</span></td>
        <td style="color:#94a3b8;max-width:340px;">${{r.description}}</td>
        <td class="num pos">${{m.cagr_pct}}%</td>
        <td class="num">${{m.sharpe}}</td>
        <td class="num neg">${{m.max_dd_pct}}%</td>
        <td class="num">${{m.win_rate_pct}}%</td>
        <td class="num">${{m.total_trades}}</td>
        <td class="num"><strong>${{m.final_equity}}</strong></td>
      </tr>`;
  }});

  const curves = filtered.map(r => ({{ key: r.strategy_key, curve: r.equity_curve }}));
  drawLineChart("equity-canvas", curves, "equity", false);
  drawLineChart("dd-canvas", curves, "drawdown_pct", true);

  // Shortlist table
  const slData = DATA.shortlists[market] || {{ shortlist: [], as_of: "N/A" }};
  document.getElementById("shortlist-title").textContent = `Champion Ranked Shortlist (${{market}} — As of ${{slData.as_of}})`;
  const slBody = document.querySelector("#shortlist-table tbody");
  slBody.innerHTML = "";
  (slData.shortlist || []).forEach(item => {{
    slBody.innerHTML += `
      <tr>
        <td>#${{item.rank}}</td>
        <td><strong>${{item.symbol}}</strong></td>
        <td class="num">${{item.close}}</td>
        <td class="num">${{item.ema21}}</td>
        <td class="num">${{item.ext_pct}}%</td>
        <td class="num">${{item.coppock}}</td>
        <td class="num pos">+${{item.coppock_accel}}</td>
      </tr>`;
  }});

  // Champion trades
  const champ = filtered.find(r => r.strategy_key === "B_CHAMPION") || {{ trades: [] }};
  const trBody = document.querySelector("#trades-table tbody");
  trBody.innerHTML = "";
  (champ.trades || []).slice().reverse().slice(0, 15).forEach(t => {{
    const cls = t.net_return_pct >= 0 ? "pos" : "neg";
    trBody.innerHTML += `
      <tr>
        <td><strong>${{t.symbol}}</strong></td>
        <td>${{t.exit_month}}</td>
        <td class="num">${{t.entry_px}}</td>
        <td class="num">${{t.exit_px}}</td>
        <td class="num ${{cls}}">${{t.net_return_pct}}%</td>
      </tr>`;
  }});
}}

selectMarket("NSE", document.querySelector(".tab-btn"));
</script>
</body>
</html>
"""
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
    return output_path
