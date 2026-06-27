"""
Stage 1: Market Scanner
Fetches markets from Polymarket and Kalshi, applies filters,
flags anomalies, and returns a ranked list of tradeable opportunities.
"""
import sys
import os
import yaml
from typing import List

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from scripts.api import polymarket, kalshi
from scripts.lib.models import Market
from scripts.lib import db

CONFIG_PATH = os.path.join(os.path.dirname(__file__), '../config.yaml')


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def scan_markets() -> List[Market]:
    cfg = load_config()
    db.init_db()

    min_volume = cfg.get('min_volume', 200)
    max_days = cfg.get('max_days_to_expiry', 30)
    anomaly_price_move = cfg.get('anomaly_price_move', 0.10)
    anomaly_spread = cfg.get('anomaly_spread', 0.05)

    all_markets = []

    if cfg['platforms']['polymarket']['enabled']:
        print("[Scan] Fetching Polymarket markets...")
        poly_markets = polymarket.fetch_markets(
            limit=200, min_volume=min_volume, max_days=max_days
        )
        print(f"[Scan] Polymarket: {len(poly_markets)} markets after filters")
        all_markets.extend(poly_markets)

    if cfg['platforms']['kalshi']['enabled']:
        print("[Scan] Fetching Kalshi markets...")
        use_demo = cfg['platforms']['kalshi'].get('use_demo', True)
        kalshi_markets = kalshi.fetch_markets(
            use_demo=use_demo, limit=200, min_volume=min_volume, max_days=max_days
        )
        print(f"[Scan] Kalshi: {len(kalshi_markets)} markets after filters")
        all_markets.extend(kalshi_markets)

    flagged = []
    normal = []
    for m in all_markets:
        flag_reason = _detect_anomaly(m, anomaly_price_move, anomaly_spread)
        db.save_scanned_market(
            m.id, m.platform, m.title, m.yes_price, m.volume,
            m.days_to_expiry, flagged=bool(flag_reason), flag_reason=flag_reason
        )
        if flag_reason:
            m.price_change_24h = anomaly_price_move
            flagged.append(m)
        else:
            normal.append(m)

    ranked = _rank_markets(flagged + normal)
    print(f"[Scan] Total: {len(ranked)} markets ranked ({len(flagged)} flagged)")
    return ranked


def _detect_anomaly(m: Market, price_move_threshold: float, spread_threshold: float) -> str:
    if m.spread > spread_threshold:
        return f"wide spread: {m.spread:.3f}"
    if abs(m.price_change_24h) > price_move_threshold:
        return f"price move: {m.price_change_24h:+.1%}"
    return ""


def _rank_markets(markets: List[Market]) -> List[Market]:
    def score(m: Market) -> float:
        price_edge = abs(m.yes_price - 0.5)
        liquidity_score = min(m.liquidity / 10000, 1.0)
        urgency = 1.0 / max(m.days_to_expiry, 0.5)
        volume_score = min(m.volume / 5000, 1.0)
        return price_edge * 0.3 + liquidity_score * 0.3 + urgency * 0.2 + volume_score * 0.2

    return sorted(markets, key=score, reverse=True)


if __name__ == "__main__":
    markets = scan_markets()
    print(f"\n{'='*60}")
    print(f"Top 10 Markets:")
    print(f"{'='*60}")
    for i, m in enumerate(markets[:10], 1):
        print(f"{i:2}. [{m.platform.upper():11}] {m.title[:60]}")
        print(f"     Price: {m.yes_price:.2%} | Vol: {m.volume:,.0f} | Days: {m.days_to_expiry:.0f}")
