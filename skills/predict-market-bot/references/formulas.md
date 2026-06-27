# Prediction Market Trading Formulas

## Core Edge Formula

```
edge = p_model - p_market
```

- `p_model`: Your estimated probability of YES (from Claude)
- `p_market`: Current market price (= implied probability)
- Only trade when `|edge| > 0.04` (4%)

## Expected Value

```
EV = p × b - (1 - p)
```

- `p`: Your model probability
- `b`: Decimal odds minus 1 = `(1 - market_price) / market_price`
- Positive EV → trade; negative EV → skip

## Kelly Criterion (Full)

```
f* = (p × b - q) / b
```

Where:
- `p` = win probability
- `q` = 1 - p (loss probability)
- `b` = net odds (profit per unit wagered)

## Fractional Kelly (Recommended)

```
f_fractional = f* × kelly_fraction
```

Default: `kelly_fraction = 0.25` (quarter-Kelly)

**Example:**
- Bankroll: $10,000
- Win prob: 70%, 2:1 reward/risk
- Full Kelly: f* = (0.70 × 2 - 0.30) / 2 = 0.55 → bet 55% ($5,500) ← dangerous
- Quarter-Kelly: 55% × 0.25 = 13.75% → bet $1,375 ← sustainable

## Mispricing (Z-Score)

```
delta = (p_model - p_market) / σ
```

Higher delta = stronger signal. Target `delta > 1.5` for high-confidence trades.

## Brier Score (Calibration)

```
BS = (1/n) × Σ(predicted - outcome)²
```

- `outcome` = 1 if YES resolved, 0 if NO
- Lower is better
- Well-calibrated model: `BS < 0.25`
- Random guessing: `BS ≈ 0.25`
- Perfect: `BS = 0`

## Value at Risk (VaR, 95%)

```
VaR₉₅ = total_exposure × 0.95
```

Simple approximation: if all positions lose (worst case), you lose 95% of exposure.

## Profit Factor

```
PF = gross_profit / gross_loss
```

- `PF > 1.5` → healthy system
- `PF > 2.0` → strong system
- `PF < 1.0` → losing money

## Sharpe Ratio (Annualized)

```
Sharpe = (mean_return / std_return) × √252
```

- Target: `Sharpe > 2.0`
- Typical professional traders: 0.5 - 2.0

## Maximum Drawdown

```
MDD = (peak_bankroll - trough_bankroll) / peak_bankroll
```

- Block new trades if `MDD > 8%`
- Stop trading for the day if daily loss > 15%

## Win Rate Target

```
min_win_rate = 1 / (1 + avg_win / avg_loss)
```

For `avg_win = avg_loss` (1:1): need `WR > 50%`
For `avg_win = 2 × avg_loss` (2:1): need `WR > 33%`

Target: `WR > 60%` with the current strategy.
