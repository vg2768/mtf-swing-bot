"""All tunable settings in one place. Defaults follow Vijay's stated MTF rules
(18% p.a. MTF interest, Rs 500 cr market-cap floor, 30-day max hold,
1.5-2% risk per trade, capped total MTF exposure)."""
from dataclasses import dataclass, asdict, fields
import json


@dataclass
class Config:
    # --- capital & sizing ---
    capital: float = 1_000_000.0        # starting own capital (Rs)
    risk_per_trade: float = 0.015       # 1.5% of equity lost if the stop is hit
    max_positions: int = 6
    max_position_pct: float = 0.50      # one position's value <= 50% of equity
    exposure_cap: float = 2.0           # total position value <= 2x equity (i.e. borrow <= 1x)
    mtf_interest_pa: float = 0.18       # charged daily on borrowed amount

    # --- universe / liquidity ---
    min_price: float = 50.0
    min_traded_value: float = 5e7       # 20-day median daily traded value >= Rs 5 cr
    min_market_cap_cr: float = 500.0    # used in live scan (needs market-cap data)
    min_history: int = 250              # bars of history before a stock can be traded

    # --- entry rules ---
    breakout_lookback: int = 20         # close above prior 20-day high
    volume_mult: float = 1.5            # breakout day volume >= 1.5x 50-day average
    momentum_lookback: int = 126        # ~6 months
    momentum_top_pct: float = 0.20      # only the top 20% of the universe by 6M return
    max_extension_atr: float = 3.0      # skip if close is > 3 ATR above 20-DMA (chasing)
    breadth_min: float = 0.50           # market filter: >= 50% of liquid stocks above 200-DMA
    max_gap_pct: float = 0.03           # skip the fill if next open gaps > 3% above signal close

    # --- exit rules ---
    atr_period: int = 14
    stop_atr: float = 2.0               # initial stop = entry - 2 ATR
    max_stop_pct: float = 0.08          # skip trades whose stop would be > 8% away
    trail_atr: float = 3.0              # chandelier trail: highest high - 3 ATR
    breakeven_at_r: float = 1.0         # move stop to entry once +1R is reached
    target_r: float = 3.0               # take profit at +3R (0 disables)
    max_hold_days: int = 30             # calendar days (Vijay's 30-day max)
    reentry_cooldown: int = 10          # trading days before re-entering a stopped-out stock

    # --- guardrails (kill switches) ---
    daily_loss_halt: float = 0.03       # portfolio down > 3% today -> no entries tomorrow
    monthly_loss_halt: float = 0.06     # month-to-date < -6% -> no entries rest of month
    max_dd_halt: float = 0.15           # drawdown > 15% from peak -> pause entries
    dd_pause_days: int = 20             # length of that pause (trading days)

    # --- optional risk filters, backtest only (off; see mtfbot/filters.py and CLAUDE.md) ---
    max_per_sector: int = 0             # 2 = at most 2 positions per sector; 0 = off
    results_blackout_days: int = 0      # 5 = no entry if results are due in 5 weekdays; 0 = off
    vix_caps: tuple = ()                # ((20, 1.5), (25, 1.0)) = exposure cap above each VIX level

    # --- costs (Zerodha-style MTF delivery; adjust for HDFC Securities) ---
    brokerage_pct: float = 0.003        # 0.3% or Rs 20, whichever is lower
    brokerage_cap: float = 20.0
    stt_pct: float = 0.001              # both sides on delivery
    exchange_pct: float = 0.0000297
    sebi_pct: float = 0.000001
    stamp_pct: float = 0.00015          # buy side
    gst_pct: float = 0.18
    dp_charge: float = 15.93            # per sell
    pledge_charge: float = 17.70        # MTF pledge, per buy (15 + GST)
    slippage_pct: float = 0.001         # 0.1% each side

    # --- evaluation ---
    oos_start: str = "2017-01-01"       # in-sample before, out-of-sample from here

    @classmethod
    def load(cls, path=None):
        cfg = cls()
        if path:
            with open(path) as f:
                data = json.load(f)
            names = {f.name for f in fields(cls)}
            for k, v in data.items():
                if k not in names:
                    raise KeyError(f"unknown config key: {k}")
                setattr(cfg, k, v)
        return cfg

    def to_dict(self):
        return asdict(self)
