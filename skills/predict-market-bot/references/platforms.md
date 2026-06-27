# Platform API Reference

## Polymarket

**Type:** Crypto-native, built on Polygon blockchain
**Website:** polymarket.com
**Documentation:** docs.polymarket.com

### API Endpoints

**Base URL:** `https://clob.polymarket.com`
**Gamma (market discovery):** `https://gamma-api.polymarket.com`

```
GET /markets                    # List all markets
GET /markets/{condition_id}     # Get specific market
GET /orderbook?token_id=...     # Live orderbook
GET /prices-history             # Price history
```

### Key Concepts

- Markets use a **Central Limit Order Book (CLOB)** with off-chain matching, on-chain settlement
- Each market has two ERC-20 tokens: YES and NO
- Prices are in USDC (0.00 - 1.00)
- Price = implied probability of YES
- Settlement: YES token pays $1 if market resolves YES, $0 if NO
- Authentication: EIP-712 signing (for placing orders)
- Public data (reading): No auth needed

### Market Object Fields

```json
{
  "conditionId": "0x...",
  "question": "Will X happen?",
  "description": "...",
  "outcomePrices": ["0.45", "0.55"],   // [YES price, NO price]
  "volume": 12345.67,
  "liquidity": 5000.00,
  "endDate": "2026-07-31T00:00:00Z",
  "active": true,
  "closed": false,
  "category": "Politics"
}
```

### Paper Trading Notes

- Read public data freely (no auth)
- For live trading: requires Polygon wallet + USDC + EIP-712 signing
- WebSocket: `wss://ws-subscriptions-clob.polymarket.com` for live updates

---

## Kalshi

**Type:** US-regulated, CFTC-designated contract market
**Website:** kalshi.com
**Documentation:** trading-api.readme.io

### API Endpoints

**Production:** `https://trading-api.kalshi.com/trade-api/v2`
**Demo (sandbox):** `https://demo-api.kalshi.co/trade-api/v2`

```
GET /markets                    # List all markets
GET /markets/{ticker}           # Get specific market
GET /orderbook/{ticker}         # Orderbook
GET /series/{series_ticker}     # Series info
```

### Key Concepts

- Traditional exchange (not crypto) — USD settlement
- Each market has a `ticker` (e.g., `FED-26JUL-PAUSE`)
- Yes/No contracts priced in cents (0 - 100 = 0.00 - 1.00)
- Fully regulated — rules enforced
- **Demo environment**: Use `demo-api.kalshi.co` with mock funds for testing

### Market Object Fields

```json
{
  "ticker": "FED-26JUL-PAUSE",
  "title": "Will the Fed pause at the July 2026 FOMC?",
  "status": "open",
  "yes_ask": 68,       // cents
  "yes_bid": 66,
  "no_ask": 32,
  "no_bid": 30,
  "volume": 45000,
  "open_interest": 22000,
  "close_time": "2026-07-30T23:59:00Z",
  "category": "Economics"
}
```

### Authentication (for live trading)

```python
# Kalshi uses RSA key-pair signing
# Headers required:
# KALSHI-ACCESS-KEY: your_api_key
# KALSHI-ACCESS-SIGNATURE: RSA-SHA256 signature
# KALSHI-ACCESS-TIMESTAMP: Unix timestamp (ms)
```

### Paper Trading Notes

- Demo environment at `demo-api.kalshi.co` is free to use
- Get demo account at: kalshi.com/sign-up
- Demo has mock funds for testing orders
- Public market data (GET /markets) works without auth on demo

---

## Unified pmxt Library

For a unified API wrapper across both platforms (inspired by CCXT):

```
pip install pmxt  # when available
```

Provides a common interface:
```python
import pmxt
poly = pmxt.Polymarket()
kalshi = pmxt.Kalshi(api_key=..., api_secret=...)
markets = poly.fetch_markets()
```

---

## Rate Limits

| Platform   | Public (no auth) | Authenticated |
|------------|-----------------|---------------|
| Polymarket | ~100 req/min    | ~500 req/min  |
| Kalshi     | ~50 req/min     | ~200 req/min  |

Always add retry logic with exponential backoff for API calls.
