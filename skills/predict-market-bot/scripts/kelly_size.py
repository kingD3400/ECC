"""
Kelly Criterion position sizer.
Calculates optimal position size given win probability, odds, and bankroll.
Always uses fractional Kelly (default: quarter-Kelly) to reduce variance.
"""
import sys


def kelly_fraction(p: float, b: float, fraction: float = 0.25) -> float:
    """
    Calculate fractional Kelly bet size.

    Args:
        p: Win probability (0.0 - 1.0)
        b: Net odds (profit per unit wagered, e.g. 1.0 for even money)
        fraction: Kelly fraction multiplier (0.25 = quarter-Kelly)

    Returns:
        Fraction of bankroll to bet (0.0 - 1.0)
    """
    q = 1.0 - p
    if b <= 0:
        return 0.0
    full_kelly = (p * b - q) / b
    full_kelly = max(0.0, full_kelly)
    return full_kelly * fraction


def position_size_usd(
    bankroll: float,
    p: float,
    market_price: float,
    kelly_frac: float = 0.25,
    max_position_pct: float = 0.05,
) -> dict:
    """
    Calculate optimal position size in USD.

    Args:
        bankroll: Current virtual bankroll in USD
        p: Estimated true probability of YES
        market_price: Current market YES price (implied prob)
        kelly_frac: Kelly fraction multiplier
        max_position_pct: Hard cap as % of bankroll

    Returns:
        dict with size_usd, contracts, kelly_f, edge, ev
    """
    if market_price <= 0 or market_price >= 1:
        return {"size_usd": 0.0, "contracts": 0, "kelly_f": 0.0, "edge": 0.0, "ev": 0.0}

    edge = p - market_price

    b = (1.0 - market_price) / market_price
    k_frac = kelly_fraction(p, b, kelly_frac)

    ev = p * (1.0 - market_price) - (1.0 - p) * market_price
    max_size = bankroll * max_position_pct
    kelly_size = bankroll * k_frac
    size_usd = min(kelly_size, max_size)
    size_usd = max(0.0, size_usd)

    contracts = size_usd / market_price if market_price > 0 else 0.0

    return {
        "size_usd": round(size_usd, 2),
        "contracts": round(contracts, 2),
        "kelly_f": round(k_frac, 4),
        "edge": round(edge, 4),
        "ev": round(ev, 4),
    }


if __name__ == "__main__":
    print("Kelly Criterion Calculator")
    print("=" * 50)

    examples = [
        (0.70, 0.57, "Strong YES signal (70% vs 57% market)"),
        (0.35, 0.49, "NO signal (35% yes prob, market at 49%)"),
        (0.52, 0.50, "Weak edge (52% vs 50%, just at threshold)"),
        (0.65, 0.49, "Guide example (65% vs 49% market)"),
    ]

    bankroll = 10_000.0
    print(f"Bankroll: ${bankroll:,.2f}")
    print(f"Kelly fraction: 25% (quarter-Kelly)\n")

    for p, market_price, desc in examples:
        result = position_size_usd(bankroll, p, market_price)
        print(f"{desc}")
        print(f"  Edge: {result['edge']:+.2%} | Kelly f: {result['kelly_f']:.4f}")
        print(f"  Size: ${result['size_usd']:,.2f} ({result['size_usd']/bankroll:.2%} of bankroll)")
        print(f"  EV per contract: ${result['ev']:.4f}")
        print()
