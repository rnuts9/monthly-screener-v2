"""
Formats and dispatches monthly ranked Champion screener shortlists
and 21-EMA exit alerts via Telegram Bot API.
"""
import requests
from src.config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID


def format_shortlist_message(shortlists: dict[str, dict]) -> str:
    lines = ["*MONTHLY COPPOCK CHAMPION SCREENER (STRATEGY B)*", ""]
    for market in ["NSE", "US"]:
        data = shortlists.get(market, {})
        as_of = data.get("as_of", "N/A")
        items = data.get("shortlist", [])
        exits = data.get("exits", [])
        cap_label = "160% EMA21" if market == "NSE" else "130% EMA21"

        lines.append(f"*{market} RANKED SHORTLIST* (As of `{as_of}` | Cap: {cap_label})")
        if not items:
            lines.append("• No new qualifying setups this month.")
        else:
            for item in items[:10]:
                lines.append(
                    f"{item['rank']}. `{item['symbol']}` | Accel: `+{item['coppock_accel']}` | "
                    f"Coppock: `{item['coppock']}` | Px: `{item['close']}` (Ext: `{item['ext_pct']}%`)"
                )
        if exits:
            exit_syms = ", ".join(f"`{e['symbol']}`" for e in exits[:8])
            lines.append(f"_21-EMA Exit Triggers:_ {exit_syms}")
        lines.append("")

    return "\n".join(lines).strip()


def send_telegram_shortlist(shortlists: dict[str, dict]) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Telegram credentials not set; printing message preview:")
        print(format_shortlist_message(shortlists))
        return False

    message = format_shortlist_message(shortlists)
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    }
    resp = requests.post(url, json=payload, timeout=20)
    resp.raise_for_status()
    return True
