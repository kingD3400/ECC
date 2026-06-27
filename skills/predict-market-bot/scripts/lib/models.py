from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Market:
    id: str
    platform: str  # 'polymarket' or 'kalshi'
    title: str
    description: str
    yes_price: float   # Implied YES probability (0.0 - 1.0)
    no_price: float    # Implied NO probability
    volume: float      # Total volume (contracts or USD)
    liquidity: float   # Available liquidity
    days_to_expiry: float
    end_date: Optional[str] = None
    spread: float = 0.0
    price_change_24h: float = 0.0
    category: str = ""
    url: str = ""


@dataclass
class ResearchBrief:
    market_id: str
    platform: str
    market_title: str
    summary: str
    sentiment: str  # 'bullish', 'bearish', 'neutral'
    key_factors: list = field(default_factory=list)
    risks: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class Prediction:
    market_id: str
    platform: str
    market_title: str
    predicted_prob: float
    market_prob: float
    edge: float
    confidence: str  # 'low', 'medium', 'high'
    reasoning: str
    key_factors: list = field(default_factory=list)
    risks: list = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class RiskAssessment:
    market_id: str
    passed: bool
    checks: dict = field(default_factory=dict)
    kelly_fraction: float = 0.0
    position_size_usd: float = 0.0
    rejection_reason: str = ""


@dataclass
class Trade:
    id: Optional[int]
    platform: str
    market_id: str
    market_title: str
    direction: str       # 'yes' or 'no'
    contracts: float     # number of contracts
    entry_price: float   # price paid per contract
    predicted_prob: float
    market_prob: float
    edge: float
    kelly_fraction: float
    position_size_usd: float
    status: str          # 'open', 'closed', 'cancelled'
    outcome: Optional[str] = None   # 'won', 'lost', or None
    exit_price: Optional[float] = None
    pnl: Optional[float] = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    closed_at: Optional[datetime] = None
    notes: str = ""


@dataclass
class PerformanceSnapshot:
    bankroll: float
    total_trades: int
    open_trades: int
    win_rate: float
    sharpe_ratio: float
    max_drawdown: float
    profit_factor: float
    brier_score: float
    total_pnl: float
    daily_pnl: float
    timestamp: datetime = field(default_factory=datetime.utcnow)
