"""
Flask web dashboard for the prediction market bot.
Serves the live dashboard and API endpoints.
Also starts the bot pipeline in a background thread.
"""
import sys
import os
import yaml
import threading
import json
from datetime import datetime, timedelta
from flask import Flask, render_template, jsonify
from flask_cors import CORS

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from scripts.lib import db
from scripts.compound import get_current_performance
from scripts.bot import run_in_thread, get_status as bot_get_status, run_pipeline

CONFIG_PATH = os.path.join(os.path.dirname(__file__), '../config.yaml')
TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), 'templates')
STATIC_DIR = os.path.join(os.path.dirname(__file__), 'static')

app = Flask(__name__, template_folder=TEMPLATES_DIR, static_folder=STATIC_DIR)
CORS(app)


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/status')
def api_status():
    status = bot_get_status()
    return jsonify(status)


@app.route('/api/performance')
def api_performance():
    cfg = load_config()
    perf = get_current_performance(cfg)
    history = db.get_performance_history(limit=100)
    history.reverse()

    chart_data = {
        'labels': [h['timestamp'] for h in history],
        'bankroll': [h['bankroll'] for h in history],
        'pnl': [h.get('total_pnl', 0) for h in history],
    }

    return jsonify({
        'performance': perf,
        'chart_data': chart_data,
        'initial_bankroll': cfg.get('bankroll', 10000.0),
    })


@app.route('/api/trades')
def api_trades():
    open_trades = db.get_open_trades()
    recent = db.get_recent_trades(limit=50)
    stats = db.get_stats()
    return jsonify({
        'open': open_trades,
        'recent': recent,
        'stats': stats,
    })


@app.route('/api/failures')
def api_failures():
    failures = db.get_failures(limit=20)
    return jsonify({'failures': failures})


@app.route('/api/run', methods=['POST'])
def api_run():
    """Trigger a manual pipeline run."""
    t = threading.Thread(target=run_pipeline, args=(5,), daemon=True)
    t.start()
    return jsonify({'message': 'Pipeline started', 'timestamp': datetime.utcnow().isoformat()})


@app.route('/api/config')
def api_config():
    cfg = load_config()
    safe_cfg = {k: v for k, v in cfg.items() if 'key' not in k.lower() and 'secret' not in k.lower()}
    return jsonify(safe_cfg)


def start_app(host='0.0.0.0', port=5001, start_bot=True):
    db.init_db()
    cfg = load_config()

    if start_bot:
        interval = cfg.get('scan_interval', 900)
        print(f"[Dashboard] Starting bot scheduler (every {interval}s)...")
        run_in_thread(interval)

    print(f"[Dashboard] Starting web server at http://{host}:{port}")
    app.run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=5001)
    parser.add_argument('--no-bot', action='store_true', help='Start dashboard without bot')
    args = parser.parse_args()

    start_app(args.host, args.port, start_bot=not args.no_bot)
