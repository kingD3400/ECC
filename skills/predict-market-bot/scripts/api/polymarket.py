import requests
from datetime import datetime, timezone
from typing import List, Optional
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../..'))
from scripts.lib.models import Market

CLOB_BASE = "https://clob.polymarket.com"
GAMMA_BASE = "https://gamma-api.polymarket.com"

HEADERS = {
    "User-Agent": "predict-market-bot/1.0 (educational research)",
    "Accept": "application/json",
}


def fetch_markets(limit: int = 100, min_volume: float = 200,
                  max_days: int = 30) -> List[Market]:
    markets = []
    try:
        resp = requests.get(
            f"{GAMMA_BASE}/markets",
            params={"limit": limit, "active": "true", "closed": "false"},
            headers=HEADERS,
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict):
            items = data.get("markets", data.get("data", []))
        else:
            items = data

        for item in items:
            m = _parse_gamma_market(item)
            if m and _passes_filters(m, min_volume, max_days):
                markets.append(m)
    except requests.RequestException as e:
        print(f"[Polymarket] API error: {e}", file=sys.stderr)
        markets = _mock_markets()

    return markets


def _parse_gamma_market(item: dict) -> Optional[Market]:
    try:
        condition_id = item.get("conditionId") or item.get("id", "")
        if not condition_id:
            return None

        title = item.get("question") or item.get("title", "Unknown")
        desc = item.get("description", "")

        outcomes = item.get("outcomes", [])
        outcome_prices = item.get("outcomePrices", [])

        yes_price = 0.5
        if outcome_prices and len(outcome_prices) >= 2:
            try:
                yes_price = float(outcome_prices[0])
            except (ValueError, TypeError):
                yes_price = 0.5
        elif item.get("lastTradePrice"):
            yes_price = float(item["lastTradePrice"])

        no_price = 1.0 - yes_price
        volume = float(item.get("volume", 0) or 0)
        liquidity = float(item.get("liquidity", 0) or 0)

        end_date_str = item.get("endDate") or item.get("endDateIso", "")
        days_to_expiry = 30.0
        if end_date_str:
            try:
                end_dt = datetime.fromisoformat(end_date_str.replace("Z", "+00:00"))
                now = datetime.now(timezone.utc)
                days_to_expiry = max(0, (end_dt - now).days)
            except (ValueError, AttributeError):
                pass

        spread = abs(no_price - yes_price) * 0.02

        return Market(
            id=condition_id,
            platform="polymarket",
            title=title[:200],
            description=desc[:500],
            yes_price=round(yes_price, 4),
            no_price=round(no_price, 4),
            volume=volume,
            liquidity=liquidity,
            days_to_expiry=days_to_expiry,
            end_date=end_date_str,
            spread=spread,
            category=item.get("category", ""),
            url=f"https://polymarket.com/event/{item.get('slug', condition_id)}",
        )
    except Exception as e:
        print(f"[Polymarket] Parse error: {e}", file=sys.stderr)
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
            id="mock-poly-001",
            platform="polymarket",
            title="[MOCK] Will the Fed cut rates in Q3 2026?",
            description="Resolves YES if the Federal Reserve cuts interest rates at any FOMC meeting in Q3 2026.",
            yes_price=0.42,
            no_price=0.58,
            volume=15000,
            liquidity=8500,
            days_to_expiry=28,
            end_date="2026-09-30",
            spread=0.02,
            category="Economics",
            url="https://polymarket.com",
        ),
        Market(
            id="mock-poly-002",
            platform="polymarket",
            title="[MOCK] Will Bitcoin exceed $150k by end of July 2026?",
            description="Resolves YES if BTC/USD price on any major exchange exceeds $150,000 before August 1, 2026.",
            yes_price=0.31,
            no_price=0.69,
            volume=22000,
            liquidity=12000,
            days_to_expiry=4,
            end_date="2026-07-31",
            spread=0.015,
            category="Crypto",
            url="https://polymarket.com",
        ),
        Market(
            id="mock-poly-003",
            platform="polymarket",
            title="[MOCK] Will there be a US recession declared before Oct 2026?",
            description="Resolves YES if the NBER officially declares a US recession with start date before October 1, 2026.",
            yes_price=0.19,
            no_price=0.81,
            volume=8500,
            liquidity=4200,
            days_to_expiry=15,
            end_date="2026-10-01",
            spread=0.025,
            category="Economics",
            url="https://polymarket.com",
        ),
    ]
