"""
Stage 5: Compound (Post-Trade Learning)
After every closed trade, runs a post-mortem:
  - Classifies failures
  - Updates the failure_log
  - Calculates performance metrics
  - Saves a performance snapshot
  - Updates references/failure_log.md
"""
import sys
import os
import yaml
import json
import math
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from scripts.lib.models import PerformanceSnapshot
from scripts.lib import db

CONFIG_PATH = os.path.join(os.path.dirname(__file__), '../config.yaml')
FAILURE_LOG_PATH = os.path.join(os.path.dirname(__file__), '../references/failure_log.md')


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def run_post_mortem(trade_id: int, use_claude: bool = True) -> dict:
    """Analyze a closed trade and learn from it."""
    cfg = load_config()
    db.init_db()

    import sqlite3
    conn = db.get_conn()
    trade = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
    conn.close()

    if not trade:
        print(f"[Compound] Trade #{trade_id} not found")
        return {}

    trade = dict(trade)
    if trade['status'] != 'closed':
        print(f"[Compound] Trade #{trade_id} is still open")
        return {}

    failure_type = None
    lesson = None

    if trade['outcome'] == 'lost':
        failure_type, lesson = _classify_failure(trade, use_claude, cfg)
        if failure_type:
            db.log_failure(trade_id, failure_type, lesson, trade['market_title'])
            _append_to_failure_log(trade, failure_type, lesson)

    snap = _calculate_snapshot(cfg)
    db.save_performance(snap)

    result = {
        'trade_id': trade_id,
        'outcome': trade['outcome'],
        'pnl': trade['pnl'],
        'failure_type': failure_type,
        'lesson': lesson,
        'snapshot': {
            'bankroll': snap.bankroll,
            'win_rate': snap.win_rate,
            'total_pnl': snap.total_pnl,
            'profit_factor': snap.profit_factor,
        }
    }
    print(f"[Compound] Trade #{trade_id}: {trade['outcome'].upper()} | P&L: ${trade['pnl']:.2f}")
    if failure_type:
        print(f"[Compound] Failure type: {failure_type}")
        print(f"[Compound] Lesson: {lesson}")
    return result


def _classify_failure(trade: dict, use_claude: bool, cfg: dict) -> tuple:
    """Classify why a trade lost."""
    if use_claude:
        try:
            return _claude_classify(trade, cfg)
        except Exception as e:
            print(f"[Compound] Claude error: {e}", file=sys.stderr)

    edge = abs(float(trade.get('edge', 0)))
    if edge < 0.06:
        return ("bad_prediction", "Edge was too small; model probability was close to market price.")
    return ("external_shock", "Market resolved unexpectedly; likely an external shock or information event.")


def _claude_classify(trade: dict, cfg: dict) -> tuple:
    import anthropic
    client = anthropic.Anthropic()
    model = cfg.get('ai_model', 'claude-sonnet-4-6')

    prompt = f"""A prediction market trade just closed as a LOSS. Classify the failure type.

Trade details:
- Market: {trade['market_title']}
- Direction: {trade['direction'].upper()}
- Entry price: {trade['entry_price']:.4f}
- Predicted probability: {trade['predicted_prob']:.4f}
- Market probability at entry: {trade['market_prob']:.4f}
- Edge at entry: {trade['edge']:+.4f}
- P&L: ${trade['pnl']:.2f}
- Notes: {trade.get('notes', 'none')}

Failure types:
- bad_prediction: Model estimated probability was wrong
- bad_timing: Prediction was directionally right but market moved against us
- bad_execution: Entry or exit was mistimed or mispriced
- external_shock: Unexpected external event caused the loss (unforeseeable)

Respond with ONLY a JSON object:
{{"failure_type": "bad_prediction|bad_timing|bad_execution|external_shock", "lesson": "One actionable sentence for the knowledge base."}}"""

    response = client.messages.create(
        model=model,
        max_tokens=256,
        messages=[{"role": "user", "content": prompt}],
    )
    db.log_ai_usage("compound", response.usage.input_tokens, response.usage.output_tokens)

    text = response.content[0].text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    result = json.loads(text)
    return result.get("failure_type", "bad_prediction"), result.get("lesson", "")


def _calculate_snapshot(cfg: dict) -> PerformanceSnapshot:
    initial = cfg.get('bankroll', 10000.0)
    bankroll = db.get_bankroll(initial)
    stats = db.get_stats()
    daily_pnl = db.get_daily_pnl()

    win_rate = stats['win_rate']
    total_pnl = stats['total_pnl']
    profit_factor = stats['profit_factor']

    peak = max(initial, bankroll)
    max_drawdown = max(0.0, (peak - bankroll) / peak) if peak > 0 else 0.0
    sharpe = _estimate_sharpe(bankroll, initial, stats['total_trades'])
    brier = _estimate_brier_score()

    return PerformanceSnapshot(
        bankroll=round(bankroll, 2),
        total_trades=stats['total_trades'],
        open_trades=stats['open_trades'],
        win_rate=round(win_rate, 4),
        sharpe_ratio=round(sharpe, 3),
        max_drawdown=round(max_drawdown, 4),
        profit_factor=round(profit_factor, 3),
        brier_score=round(brier, 4),
        total_pnl=round(total_pnl, 2),
        daily_pnl=round(daily_pnl, 2),
    )


def _estimate_sharpe(bankroll: float, initial: float, n_trades: int) -> float:
    if n_trades < 2:
        return 0.0
    total_return = (bankroll - initial) / initial
    avg_per_trade = total_return / n_trades
    std_est = abs(avg_per_trade) * 1.5
    if std_est == 0:
        return 0.0
    annualized = avg_per_trade * math.sqrt(252)
    return annualized / (std_est * math.sqrt(252))


def _estimate_brier_score() -> float:
    """Calculate Brier score on all closed predictions."""
    try:
        conn = db.get_conn()
        rows = conn.execute("""
            SELECT t.outcome, p.predicted_prob
            FROM trades t
            JOIN predictions p ON t.market_id = p.market_id AND t.platform = p.platform
            WHERE t.status = 'closed' AND t.outcome IS NOT NULL
        """).fetchall()
        conn.close()

        if not rows:
            return 0.0

        scores = []
        for row in rows:
            actual = 1.0 if row['outcome'] == 'won' else 0.0
            predicted = float(row['predicted_prob'])
            scores.append((predicted - actual) ** 2)

        return sum(scores) / len(scores)
    except Exception:
        return 0.0


def _append_to_failure_log(trade: dict, failure_type: str, lesson: str):
    os.makedirs(os.path.dirname(FAILURE_LOG_PATH), exist_ok=True)
    entry = (
        f"\n## {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}\n"
        f"**Market:** {trade['market_title']}\n"
        f"**Direction:** {trade['direction'].upper()} @ {trade['entry_price']:.4f}\n"
        f"**Edge:** {trade['edge']:+.4f} | **P&L:** ${trade['pnl']:.2f}\n"
        f"**Failure Type:** `{failure_type}`\n"
        f"**Lesson:** {lesson}\n"
    )
    with open(FAILURE_LOG_PATH, 'a') as f:
        f.write(entry)


def get_current_performance(cfg=None) -> dict:
    if cfg is None:
        cfg = load_config()
    snap = _calculate_snapshot(cfg)
    return {
        'bankroll': snap.bankroll,
        'total_trades': snap.total_trades,
        'open_trades': snap.open_trades,
        'win_rate': snap.win_rate,
        'sharpe_ratio': snap.sharpe_ratio,
        'max_drawdown': snap.max_drawdown,
        'profit_factor': snap.profit_factor,
        'brier_score': snap.brier_score,
        'total_pnl': snap.total_pnl,
        'daily_pnl': snap.daily_pnl,
    }


if __name__ == "__main__":
    cfg = load_config()
    perf = get_current_performance(cfg)
    print("\nCurrent Performance:")
    print(f"  Bankroll:      ${perf['bankroll']:,.2f}")
    print(f"  Total Trades:  {perf['total_trades']}")
    print(f"  Win Rate:      {perf['win_rate']:.2%}")
    print(f"  Total P&L:     ${perf['total_pnl']:,.2f}")
    print(f"  Daily P&L:     ${perf['daily_pnl']:,.2f}")
    print(f"  Sharpe Ratio:  {perf['sharpe_ratio']:.3f}")
    print(f"  Max Drawdown:  {perf['max_drawdown']:.2%}")
    print(f"  Profit Factor: {perf['profit_factor']:.3f}")
    print(f"  Brier Score:   {perf['brier_score']:.4f}")
