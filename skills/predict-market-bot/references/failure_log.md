# Failure Log — Prediction Market Bot

This file is automatically updated by `compound.py` after every losing trade.
The scan and research agents read this before processing new markets to avoid repeating mistakes.

## Failure Types

- `bad_prediction` — Model estimated probability was wrong (calibration error)
- `bad_timing` — Direction was right but market moved against us before resolution
- `bad_execution` — Entry/exit was mistimed or mispriced  
- `external_shock` — Unexpected event caused the loss (unforeseeable)

## Lessons Learned

*(This section is populated automatically by the compound stage)*

---

## How Agents Should Use This File

Before analyzing a market:
1. Check if the market category appears in past failures
2. Note the most common failure type and apply extra scrutiny
3. For `bad_prediction` lessons: apply more conservative probability estimates
4. For `external_shock` lessons: widen confidence intervals near high-risk events

## Manual Notes

Add manual lessons here during review sessions.
