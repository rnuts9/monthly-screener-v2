"""
Single canonical entry point for monthly-screener-v2:
1. Updates US & NSE datasets cleanly.
2. Runs all Champion & Challenger backtests.
3. Builds `output/backtest_champion_challengers.html` (single version, no intermediate clutter).
4. Runs the winning Strategy B screener and sends ranked shortlists via Telegram.
5. Syncs final HTML & CSV shortlists to Google Drive.
"""
import argparse
import os
import pandas as pd
from src.backtest_engine import generate_live_monthly_shortlist, run_strategy_backtest
from src.config import STRATEGIES
from src.data_loader import fetch_and_prepare_market_data
from src.drive_sync import upload_or_update_file
from src.html_reporter import build_champion_challenger_html
from src.telegram_notifier import send_telegram_shortlist

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "output")
HTML_OUTPUT = os.path.join(OUTPUT_DIR, "backtest_champion_challengers.html")


def main():
    parser = argparse.ArgumentParser(description="Monthly Coppock Champion-Challenger Pipeline")
    parser.add_argument("--skip-telegram", action="store_true", help="Skip sending Telegram alert")
    parser.add_argument("--skip-drive", action="store_true", help="Skip uploading artifacts to Google Drive")
    args = parser.parse_args()

    all_backtest_results = []
    live_shortlists = {}

    for market in ["NSE", "US"]:
        print(f"=== Updating {market} market data ===")
        market_data = fetch_and_prepare_market_data(market)
        print(f"[{market}] Prepared {len(market_data)} eligible symbols.")

        for strat_key in STRATEGIES[market]:
            print(f"[{market}] Running backtest: {strat_key}")
            res = run_strategy_backtest(market, strat_key, market_data)
            all_backtest_results.append(res)

        print(f"[{market}] Generating ranked live shortlist for winning Strategy B...")
        shortlist_res = generate_live_monthly_shortlist(market, market_data)
        live_shortlists[market] = shortlist_res

        # Save clean single-version CSV shortlist
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        sl_csv = os.path.join(OUTPUT_DIR, f"shortlist_{market.lower()}_champion.csv")
        pd.DataFrame(shortlist_res["shortlist"]).to_csv(sl_csv, index=False)
        if not args.skip_drive:
            upload_or_update_file(sl_csv, mime_type="text/csv")

    print(f"=== Building consolidated HTML report: {HTML_OUTPUT} ===")
    build_champion_challenger_html(all_backtest_results, live_shortlists, HTML_OUTPUT)

    if not args.skip_drive:
        file_id = upload_or_update_file(HTML_OUTPUT, mime_type="text/html")
        print(f"Uploaded HTML report to Google Drive (ID: {file_id})")

    if not args.skip_telegram:
        sent = send_telegram_shortlist(live_shortlists)
        print(f"Telegram shortlist notification sent: {sent}")


if __name__ == "__main__":
    main()
