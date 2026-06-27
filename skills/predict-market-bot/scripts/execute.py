"""
Stage 4c: Trade Executor (Paper Trading)
Records paper trades to the database. In paper trading mode,
no real orders are sent to any exchange.
To enable live trading, set paper_trading: false in config.yaml
and provide real API keys.
"""
import sys
import os
import yaml
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from scripts.lib.models import Market, Prediction, RiskAssessment, Trade
from scripts.lib import db

CONFIG_PATH = os.path.join(os.path.dirname(__file__), '../config.yaml')


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def execute_trade(
    market: Market,
    prediction: Prediction,
    risk: RiskAssessment,
) -> Trade | None:
    cfg = load_config()
    db.init_db()

    if not risk.passed:
        print(f"[Execute] Skipping — risk check failed: {risk.rejection_reason}")
        return None

    direction = "yes" if prediction.edge > 0 else "no"
    entry_price = market.yes_price if direction == "yes" else market.no_price

    max_slippage = cfg.get('max_slippage', 0.02)
    slippage = abs(entry_price - (market.yes_price if direction == "yes" else market.no_price))
    if slippage > max_slippage:
        print(f"[Execute] Aborted — slippage too high: {slippage:.4f} > {max_slippage:.4f}")
        return None

    contracts = risk.position_size_usd / entry_price if entry_price > 0 else 0

    trade = Trade(
        id=None,
        platform=market.platform,
        market_id=market.id,
        market_title=market.title,
        direction=direction,
        contracts=round(contracts, 2),
        entry_price=entry_price,
        predicted_prob=prediction.predicted_prob,
        market_prob=prediction.market_prob,
        edge=prediction.edge,
        kelly_fraction=risk.kelly_fraction,
        position_size_usd=risk.position_size_usd,
        status="open",
        notes=f"Confidence: {prediction.confidence} | Reasoning: {prediction.reasoning[:100]}",
    )

    if cfg.get('paper_trading', True):
        trade_id = db.save_trade(trade)
        trade.id = trade_id
        print(f"[Execute] PAPER TRADE #{trade_id}: {direction.upper()} {contracts:.1f} contracts "
              f"@ {entry_price:.4f} on {market.platform.upper()}")
        print(f"          Market: {market.title[:60]}")
        print(f"          Edge: {prediction.edge:+.2%} | Size: ${risk.position_size_usd:.2f}")
    else:
        print("[Execute] Live trading is disabled. Set paper_trading: false to enable.")
        return None

    return trade


def simulate_resolution(trade_id: int, outcome: str):
    """Simulate a market resolving — for testing the compound stage."""
    exit_price = 1.0 if outcome == 'won' else 0.0
    pnl = db.close_trade(trade_id, exit_price, outcome)
    print(f"[Execute] Trade #{trade_id} resolved as {outcome.upper()} | P&L: ${pnl:.2f}")
    return pnl


if __name__ == "__main__":
    from scripts.api.polymarket import _mock_markets
    from scripts.lib.models import Prediction, RiskAssessment
    from scripts.lib.db import get_bankroll

    cfg = load_config()
    db.init_db()
    bankroll = get_bankroll(cfg.get('bankroll', 10000.0))

    market = _mock_markets()[1]
    pred = Prediction(
        market_id=market.id,
        platform=market.platform,
        market_title=market.title,
        predicted_prob=0.47,
        market_prob=market.yes_price,
        edge=0.47 - market.yes_price,
        confidence="medium",
        reasoning="Mock execution test",
    )
    risk = RiskAssessment(
        market_id=market.id,
        passed=True,
        kelly_fraction=0.015,
        position_size_usd=min(bankroll * 0.03, 300.0),
        checks={"edge": True, "position_size": True, "exposure": True,
                "max_positions": True, "var": True, "daily_loss": True,
                "drawdown": True, "confidence": True},
    )

    trade = execute_trade(market, pred, risk)
    if trade:
        print(f"\nTrade recorded with ID: {trade.id}")
