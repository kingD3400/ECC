---
name: predict-market-bot
description: >
  AI-powered prediction market trading bot for Polymarket and Kalshi.
  Uses Claude for market research and probability estimation.
  Paper trades with full risk management (Kelly Criterion, VaR, drawdown limits).
  Invoke when user says "run bot", "scan markets", "check positions", "paper trade",
  "analyze market", "prediction market", "kelly size", or "risk check".
metadata:
  version: 1.0.0
  pattern: pipeline
  tags: [trading, prediction-markets, polymarket, kalshi, paper-trading, kelly]
---

# Prediction Market Trading Bot

## Overview

This skill orchestrates a 5-stage pipeline to find and paper-trade mispricings on
Polymarket (crypto-native) and Kalshi (US-regulated).

**Stages:**
1. **Scan** — Filter 300+ markets for liquidity, volume, and time-to-expiry
2. **Research** — Claude analyzes context, news, and market narrative
3. **Predict** — Claude estimates true probability vs. market price
4. **Risk** — Kelly Criterion sizing + 6 deterministic risk checks (Python)
5. **Compound** — Post-trade logging, failure classification, learning

## When to Use

- User wants to analyze prediction markets for trading opportunities
- User asks about position sizing, Kelly Criterion, or risk management
- User wants to see paper trading performance and metrics
- User asks to run the full trading pipeline or any individual stage

## Quick Start

```bash
cd skills/predict-market-bot

# Install dependencies
pip install -r requirements.txt

# Set Claude API key
export ANTHROPIC_API_KEY=your_key_here

# Start the web dashboard (also runs the bot in background)
python web/app.py

# OR run the pipeline once manually
python scripts/bot.py --once

# OR run individual stages
python scripts/scan.py
python scripts/predict.py --market-id <id>
python scripts/validate_risk.py --market-id <id> --prob 0.65
```

## Configuration

Edit `config.yaml` to adjust:
- `bankroll` — starting paper trading bankroll (default: $10,000)
- `min_edge` — minimum edge to trade (default: 4%)
- `kelly_fraction` — fraction of Kelly to use (default: 0.25 = quarter-Kelly)
- `max_position_size` — max % bankroll per trade (default: 5%)
- `scan_interval` — how often to scan in seconds (default: 900 = 15min)

## Risk Rules (All Must Pass Before Any Trade)

1. Edge ≥ min_edge (default 4%): `p_model - p_market > 0.04`
2. Position ≤ Kelly size: `f* = (p*b - q) / b * kelly_fraction`
3. Exposure ≤ 15% of bankroll
4. VaR (95% confidence) within daily limit
5. Drawdown < 8% (blocks new trades if exceeded)
6. Daily loss < 15% (stops trading for the day)

## Key Formulas

**Edge:** `edge = p_model - p_market`
**Kelly:** `f* = (p * b - q) / b`  (use quarter: `× 0.25`)
**EV:** `EV = p * b - (1 - p)`
**Brier Score:** `BS = mean((predicted - outcome)²)` (lower is better, target < 0.25)

## File Structure

```
predict-market-bot/
├── SKILL.md              # This file
├── config.yaml           # Bot configuration
├── requirements.txt      # Python dependencies
├── scripts/
│   ├── bot.py            # Main orchestrator (run this)
│   ├── scan.py           # Stage 1: Market scanner
│   ├── research.py       # Stage 2: Claude research
│   ├── predict.py        # Stage 3: Probability estimation
│   ├── validate_risk.py  # Stage 4a: Risk checks
│   ├── kelly_size.py     # Stage 4b: Position sizing
│   ├── execute.py        # Stage 4c: Paper trade execution
│   ├── compound.py       # Stage 5: Post-trade learning
│   ├── api/
│   │   ├── polymarket.py # Polymarket CLOB API client
│   │   └── kalshi.py     # Kalshi REST API client
│   └── lib/
│       ├── db.py         # SQLite database layer
│       └── models.py     # Data models
├── web/
│   ├── app.py            # Flask dashboard server
│   ├── templates/
│   │   └── index.html    # Dashboard UI
│   └── static/
│       └── app.js        # Dashboard JavaScript
├── references/
│   ├── formulas.md       # All mathematical formulas
│   ├── platforms.md      # Polymarket + Kalshi API reference
│   └── failure_log.md    # Trade failures and lessons (updated by compound.py)
└── data/
    └── trades.db         # SQLite database (auto-created)
```

## Safety Constraints

- This is **paper trading only** — no real money is at risk by default
- To enable live trading, set `paper_trading: false` in config.yaml AND add real API keys
- Always start with paper trading for at least 2 weeks and 50+ trades before going live
- Never trade money you cannot afford to lose
- Check the legal status of prediction markets in your jurisdiction
