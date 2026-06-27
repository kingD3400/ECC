"""
Stage 4a: Risk Validator (Deterministic)
All 6 risk checks must pass before any trade is executed.
This is Python code, not AI — deterministic and auditable.
"""
import sys
import os
import yaml
import math

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from scripts.lib.models import Market, Prediction, RiskAssessment
from scripts.lib import db
from scripts.kelly_size import position_size_usd

CONFIG_PATH = os.path.join(os.path.dirname(__file__), '../config.yaml')
BOT_DIR = os.path.join(os.path.dirname(__file__), '..')


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def validate(market: Market, prediction: Prediction, bankroll: float) -> RiskAssessment:
    cfg = load_config()
    checks = {}
    rejection_reason = ""

    if os.path.exists(os.path.join(BOT_DIR, cfg.get('kill_switch_file', 'STOP'))):
        return RiskAssessment(
            market_id=market.id,
            passed=False,
            checks={"kill_switch": False},
            rejection_reason="Kill switch activated (STOP file found)",
        )

    min_edge = cfg.get('min_edge', 0.04)
    edge = abs(prediction.edge)
    checks['edge'] = edge >= min_edge
    if not checks['edge']:
        rejection_reason = f"Edge too small: {edge:.4f} < {min_edge}"

    if prediction.edge >= 0:
        p_trade = prediction.predicted_prob
        trade_price = market.yes_price
    else:
        p_trade = 1.0 - prediction.predicted_prob
        trade_price = market.no_price

    sizing = position_size_usd(
        bankroll=bankroll,
        p=p_trade,
        market_price=trade_price,
        kelly_frac=cfg.get('kelly_fraction', 0.25),
        max_position_pct=cfg.get('max_position_size', 0.05),
    )
    position_usd = sizing['size_usd']
    kelly_f = sizing['kelly_f']

    max_pos = round(bankroll * cfg.get('max_position_size', 0.05), 2)
    checks['position_size'] = position_usd <= max_pos + 0.01 and position_usd > 0
    if not checks['position_size'] and not rejection_reason:
        rejection_reason = f"Position size invalid: ${position_usd:.2f}"

    open_trades = db.get_open_trades()
    current_exposure = sum(t['position_size_usd'] for t in open_trades)
    max_exposure = bankroll * cfg.get('max_exposure', 0.15)
    checks['exposure'] = (current_exposure + position_usd) <= max_exposure
    if not checks['exposure'] and not rejection_reason:
        rejection_reason = f"Exposure limit: current ${current_exposure:.0f} + ${position_usd:.0f} > ${max_exposure:.0f}"

    num_open = len(open_trades)
    checks['max_positions'] = num_open < cfg.get('max_positions', 15)
    if not checks['max_positions'] and not rejection_reason:
        rejection_reason = f"Too many open positions: {num_open}"

    var_95 = _calculate_var(open_trades + [{"position_size_usd": position_usd}])
    var_limit = bankroll * cfg.get('max_exposure', 0.15)
    checks['var'] = var_95 <= var_limit
    if not checks['var'] and not rejection_reason:
        rejection_reason = f"VaR 95% too high: ${var_95:.0f} > ${var_limit:.0f}"

    daily_pnl = db.get_daily_pnl()
    daily_loss_limit = -bankroll * cfg.get('max_daily_loss', 0.15)
    checks['daily_loss'] = daily_pnl >= daily_loss_limit
    if not checks['daily_loss'] and not rejection_reason:
        rejection_reason = f"Daily loss limit hit: ${daily_pnl:.2f} < ${daily_loss_limit:.2f}"

    stats = db.get_stats()
    drawdown = _calculate_drawdown(bankroll, cfg.get('bankroll', 10000.0))
    max_drawdown = cfg.get('max_drawdown', 0.08)
    checks['drawdown'] = drawdown <= max_drawdown
    if not checks['drawdown'] and not rejection_reason:
        rejection_reason = f"Max drawdown exceeded: {drawdown:.2%} > {max_drawdown:.2%}"

    confidence_threshold = cfg.get('confidence_threshold', 'medium')
    conf_levels = {'low': 1, 'medium': 2, 'high': 3}
    pred_level = conf_levels.get(prediction.confidence, 1)
    req_level = conf_levels.get(confidence_threshold, 2)
    checks['confidence'] = pred_level >= req_level
    if not checks['confidence'] and not rejection_reason:
        rejection_reason = f"Confidence too low: {prediction.confidence} < {confidence_threshold}"

    all_passed = all(checks.values())

    return RiskAssessment(
        market_id=market.id,
        passed=all_passed,
        checks=checks,
        kelly_fraction=kelly_f,
        position_size_usd=position_usd if all_passed else 0.0,
        rejection_reason=rejection_reason if not all_passed else "",
    )


def _calculate_var(positions: list, confidence: float = 0.95) -> float:
    """Simple VaR: worst-case loss if all positions lose."""
    total_exposure = sum(p.get('position_size_usd', 0) for p in positions)
    return total_exposure * confidence


def _calculate_drawdown(current_bankroll: float, initial_bankroll: float) -> float:
    if initial_bankroll <= 0:
        return 0.0
    return max(0.0, (initial_bankroll - current_bankroll) / initial_bankroll)


if __name__ == "__main__":
    from scripts.api.polymarket import _mock_markets
    from scripts.lib.models import Prediction
    import yaml

    cfg = load_config()
    initial_bankroll = cfg.get('bankroll', 10000.0)
    bankroll = db.get_bankroll(initial_bankroll)

    market = _mock_markets()[1]  # BTC market
    pred = Prediction(
        market_id=market.id,
        platform=market.platform,
        market_title=market.title,
        predicted_prob=0.42,
        market_prob=market.yes_price,
        edge=0.42 - market.yes_price,
        confidence="medium",
        reasoning="Mock prediction for testing",
    )

    risk = validate(market, pred, bankroll)
    print(f"\nRisk Assessment: {market.title}")
    print(f"Passed: {risk.passed}")
    print(f"Checks: {risk.checks}")
    print(f"Position size: ${risk.position_size_usd:.2f}")
    if not risk.passed:
        print(f"Rejection: {risk.rejection_reason}")
