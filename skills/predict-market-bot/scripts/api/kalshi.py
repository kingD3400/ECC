import requests
from datetime import datetime, timezone
from typing import List, Optional
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../..'))
from scripts.lib.models import Market

DEMO_BASE = "https://demo-api.kalshi.co/trade-api/v2"
PROD_BASE = "https://trading-api.kalshi.com/trade-api/v2"

HEADERS = {
    "User-Agent": "predict-market-bot/1.0 (educational research)",
    "Accept": "application/json",
    "Content-Type": "application/json",
}


def fetch_markets(use_demo: bool = True, limit: int = 100,
                  min_volume: float = 200, max_days: int = 30) -> List[Market]:
    base = DEMO_BASE if use_demo else PROD_BASE
    markets = []
    try:
        resp = requests.get(
            f"{base}/markets",
            params={"limit": limit, "status": "open"},
            headers=HEADERS,
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        items = data.get("markets", [])

        for item in items:
            m = _parse_kalshi_market(item)
            if m and _passes_filters(m, min_volume, max_days):
                markets.append(m)
    except requests.RequestException as e:
        print(f"[Kalshi] API error: {e}", file=sys.stderr)
        markets = _mock_markets()

    return markets


def _parse_kalshi_market(item: dict) -> Optional[Market]:
    try:
        ticker = item.get("ticker", "")
        if not ticker:
            return None

        title = item.get("title", "Unknown")
        subtitle = item.get("subtitle", "")

        yes_ask = float(item.get("yes_ask", 50)) / 100.0
        no_ask = float(item.get("no_ask", 50)) / 100.0
        yes_bid = float(item.get("yes_bid", yes_ask * 100 - 2)) / 100.0

        yes_price = (yes_ask + yes_bid) / 2.0
        no_price = 1.0 - yes_price
        spread = yes_ask - yes_bid

        volume = float(item.get("volume", 0) or item.get("volume_24h", 0))
        liquidity = float(item.get("open_interest", volume * 0.1))

        close_time = item.get("close_time", "")
        days_to_expiry = 30.0
        if close_time:
            try:
                end_dt = datetime.fromisoformat(close_time.replace("Z", "+00:00"))
                now = datetime.now(timezone.utc)
                days_to_expiry = max(0, (end_dt - now).days)
            except (ValueError, AttributeError):
                pass

        return Market(
            id=ticker,
            platform="kalshi",
            title=title[:200],
            description=subtitle[:500],
            yes_price=round(yes_price, 4),
            no_price=round(no_price, 4),
            volume=volume,
            liquidity=liquidity,
            days_to_expiry=days_to_expiry,
            end_date=close_time,
            spread=round(spread, 4),
            category=item.get("category", ""),
            url=f"https://kalshi.com/markets/{ticker.lower()}",
        )
    except Exception as e:
        print(f"[Kalshi] Parse error: {e}", file=sys.stderr)
        return None


def _passes_filters(m: Market, min_volume: float, max_days: int) -> bool:
    if m.volume < min_volume:
        return False
    if m.days_to_expiry > max_days or m.days_to_expiry < 1:
        return False
    if m.yes_price < 0.05 or m.yes_price > 0.95:
        return False
    return True


def _mock_markets() -> List[Market]:
    """Fallback mock markets when API is unreachable."""
    return [
        Market(
            id="HIGHTEMP-26JUL28-T100",
            platform="kalshi",
            title="[MOCK] NYC High Temperature Above 100°F on July 28?",
            description="Resolves YES if the official NYC high temperature exceeds 100°F on July 28, 2026.",
            yes_price=0.12,
            no_price=0.88,
            volume=3200,
            liquidity=1800,
            days_to_expiry=1,
            end_date="2026-07-28",
            spread=0.03,
            category="Weather",
            url="https://kalshi.com",
        ),
        Market(
            id="FED-26JUL-PAUSE",
            platform="kalshi",
            title="[MOCK] Will the Fed pause at the July 2026 FOMC?",
            description="Resolves YES if the Federal Reserve holds rates unchanged at the July 29-30, 2026 FOMC meeting.",
            yes_price=0.67,
            no_price=0.33,
            volume=45000,
            liquidity=22000,
            days_to_expiry=2,
            end_date="2026-07-30",
            spread=0.01,
            category="Economics",
            url="https://kalshi.com",
        ),
        Market(
            id="NASDAQ-26JUL-UP",
            platform="kalshi",
            title="[MOCK] Nasdaq up 1%+ on July 28?",
            description="Resolves YES if the Nasdaq Composite closes at least 1% higher on July 28, 2026.",
            yes_price=0.28,
            no_price=0.72,
            volume=8900,
            liquidity=4500,
            days_to_expiry=1,
            end_date="2026-07-28",
            spread=0.02,
            category="Finance",
            url="https://kalshi.com",
        ),
    ]
