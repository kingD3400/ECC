"""
Main Bot Orchestrator
Runs the 5-stage pipeline: Scan → Research → Predict → Risk → Execute → Compound
Can be run once (--once) or on a schedule (default).
"""
import sys
import os
import time
import yaml
import argparse
import schedule
import threading
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from scripts.lib import db
from scripts.scan import scan_markets
from scripts.research import research_market
from scripts.predict import predict_market
from scripts.validate_risk import validate
from scripts.execute import execute_trade
from scripts.compound import run_post_mortem, get_current_performance

CONFIG_PATH = os.path.join(os.path.dirname(__file__), '../config.yaml')
BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_running = False
_last_run = None
_status = "idle"


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def run_pipeline(max_markets: int = 5):
    global _running, _last_run, _status
    if _running:
        print("[Bot] Pipeline already running, skipping")
        return

    cfg = load_config()
    _running = True
    _status = "scanning"

    try:
        if os.path.exists(os.path.join(BOT_DIR, cfg.get('kill_switch_file', 'STOP'))):
            print("[Bot] Kill switch active (STOP file found). Halting.")
            _status = "stopped"
            return

        now = datetime.now(timezone.utc)
        hour = now.hour
        start_h = cfg.get('active_hours_start', 8)
        end_h = cfg.get('active_hours_end', 22)
        if not (start_h <= hour < end_h):
            print(f"[Bot] Outside active hours ({start_h}:00 - {end_h}:00 UTC). Skipping.")
            _status = "idle"
            return

        print(f"\n[Bot] === Pipeline Run: {now.strftime('%Y-%m-%d %H:%M UTC')} ===")
        _status = "scanning"

        markets = scan_markets()
        print(f"[Bot] Scanned {len(markets)} markets")

        initial_bankroll = cfg.get('bankroll', 10000.0)
        bankroll = db.get_bankroll(initial_bankroll)
        print(f"[Bot] Current bankroll: ${bankroll:,.2f}")

        min_edge = cfg.get('min_edge', 0.04)
        confidence_threshold = cfg.get('confidence_threshold', 'medium')
        trades_placed = 0

        for market in markets[:max_markets]:
            _status = f"researching:{market.title[:30]}"
            print(f"\n[Bot] Analyzing: {market.title[:60]}")

            brief = research_market(market)
            print(f"[Bot] Sentiment: {brief.sentiment}")

            _status = f"predicting:{market.title[:30]}"
            prediction = predict_market(market, brief)
            print(f"[Bot] Edge: {prediction.edge:+.2%} | Confidence: {prediction.confidence}")

            if abs(prediction.edge) < min_edge:
                print(f"[Bot] Edge {prediction.edge:+.2%} below threshold {min_edge:.2%}. Skipping.")
                continue

            if prediction.confidence == 'low':
                print(f"[Bot] Confidence too low. Skipping.")
                continue

            _status = "validating_risk"
            risk = validate(market, prediction, bankroll)

            if not risk.passed:
                print(f"[Bot] Risk check failed: {risk.rejection_reason}")
                continue

            _status = "executing"
            trade = execute_trade(market, prediction, risk)
            if trade:
                trades_placed += 1
                bankroll -= risk.position_size_usd

        _status = "compounding"
        perf = get_current_performance(cfg)
        print(f"\n[Bot] === Run Complete ===")
        print(f"[Bot] Trades placed: {trades_placed}")
        print(f"[Bot] Bankroll: ${perf['bankroll']:,.2f} | Win Rate: {perf['win_rate']:.2%}")
        print(f"[Bot] Total P&L: ${perf['total_pnl']:,.2f}")

        _last_run = datetime.utcnow().isoformat()
        _status = "idle"

    except Exception as e:
        print(f"[Bot] Pipeline error: {e}", file=sys.stderr)
        _status = f"error:{str(e)[:50]}"
    finally:
        _running = False


def get_status() -> dict:
    cfg = load_config()
    initial = cfg.get('bankroll', 10000.0)
    perf = get_current_performance(cfg)
    return {
        'running': _running,
        'status': _status,
        'last_run': _last_run,
        'paper_trading': cfg.get('paper_trading', True),
        'performance': perf,
        'config': {
            'min_edge': cfg.get('min_edge', 0.04),
            'kelly_fraction': cfg.get('kelly_fraction', 0.25),
            'scan_interval': cfg.get('scan_interval', 900),
        }
    }


def start_scheduler(interval_seconds: int = 900):
    schedule.every(interval_seconds).seconds.do(run_pipeline)
    print(f"[Bot] Scheduler started — running every {interval_seconds}s")
    print("[Bot] Running initial pipeline now...")
    run_pipeline()

    while True:
        schedule.run_pending()
        time.sleep(5)


def run_in_thread(interval_seconds: int = 900) -> threading.Thread:
    t = threading.Thread(target=start_scheduler, args=(interval_seconds,), daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prediction Market Trading Bot")
    parser.add_argument('--once', action='store_true', help='Run pipeline once and exit')
    parser.add_argument('--max-markets', type=int, default=5,
                        help='Max markets to analyze per run (default: 5)')
    args = parser.parse_args()

    db.init_db()
    cfg = load_config()

    print("=" * 60)
    print("Prediction Market Trading Bot")
    print("=" * 60)
    print(f"Mode: {'PAPER TRADING' if cfg.get('paper_trading', True) else 'LIVE TRADING'}")
    print(f"Platforms: ", end="")
    platforms = []
    if cfg['platforms']['polymarket']['enabled']:
        platforms.append("Polymarket")
    if cfg['platforms']['kalshi']['enabled']:
        platforms.append("Kalshi")
    print(", ".join(platforms))
    print(f"Min edge: {cfg.get('min_edge', 0.04):.2%}")
    print(f"Kelly fraction: {cfg.get('kelly_fraction', 0.25):.0%}")
    print(f"Scan interval: {cfg.get('scan_interval', 900)}s")
    print("=" * 60)

    if args.once:
        run_pipeline(max_markets=args.max_markets)
    else:
        interval = cfg.get('scan_interval', 900)
        start_scheduler(interval)
