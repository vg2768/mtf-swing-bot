"""Today's scan: which MTF stocks qualify for entry at the next open."""
import math

import numpy as np
import pandas as pd

from . import strategy


def scan(panel, cfg, mtf_mask=None, market_caps=None, open_positions=0, equity=None):
    ind = strategy.compute(panel, cfg, mtf_mask)
    c = panel["close"]
    d = c.index[-1]
    i = len(c.index) - 1
    equity = equity or cfg.capital
    regime = bool(ind["regime_ok"].iloc[i])
    breadth = float(ind["breadth"].iloc[i])
    today = ind["signal"].iloc[i]
    cands = list(today.index[today.values])
    rows = []
    for s in cands:
        close = c[s].iloc[-1]
        a = ind["atr"][s].iloc[-1]
        mc = (market_caps or {}).get(s, np.nan)
        if market_caps is not None and not (mc >= cfg.min_market_cap_cr):
            continue
        entry_hi = close * (1 + cfg.max_gap_pct)
        stop = close - cfg.stop_atr * a
        rps = close - stop
        qty = math.floor(cfg.risk_per_trade * equity / rps)
        qty = min(qty, math.floor(cfg.max_position_pct * equity / close))
        tgt = close + cfg.target_r * rps
        rows.append({
            "symbol": s, "close": round(close, 2),
            "entry_zone": f"{close:.2f} - {entry_hi:.2f}",
            "stop_loss": round(stop, 2), "stop_pct": round(100 * rps / close, 1),
            "target": round(tgt, 2), "qty": qty,
            "position_value": round(qty * close), "risk_rs": round(qty * rps),
            "mom_6m_pct": round(100 * ind["mom"][s].iloc[-1], 1),
            "rs_rank_pct": round(100 * ind["score"][s].iloc[-1], 1),
            "mcap_cr": round(mc) if not np.isnan(mc) else "",
            "reason": (f"close {close:.0f} broke {cfg.breakout_lookback}-day high on "
                       f"{panel['volume'][s].iloc[-1] / panel['volume'][s].iloc[-51:-1].mean():.1f}x volume; "
                       f"above rising 50/200-DMA; 6M return in top "
                       f"{100 - 100 * ind['score'][s].iloc[-1]:.0f}% of MTF universe"),
        })
    df = pd.DataFrame(rows)
    if len(df):
        df = df.sort_values("rs_rank_pct", ascending=False).reset_index(drop=True)
        slots = max(cfg.max_positions - open_positions, 0)
        df["take"] = ["yes" if k < slots else "waitlist" for k in range(len(df))]

    # trending watchlist: in an uptrend and in the top momentum bucket, no breakout yet
    p = ind["parts"]
    near = (p["liquid"] & p["trend"] & p["strong"]).iloc[i]
    watch = pd.DataFrame({
        "symbol": near.index[near.values],
    })
    if len(watch):
        hh = panel["high"].rolling(cfg.breakout_lookback).max().iloc[-1]
        watch["close"] = [round(c[s].iloc[-1], 2) for s in watch.symbol]
        watch["breakout_level"] = [round(hh[s], 2) for s in watch.symbol]
        watch["pct_below_breakout"] = (100 * (watch.breakout_level / watch.close - 1)).round(1)
        watch["rs_rank_pct"] = [round(100 * ind["score"][s].iloc[-1], 1) for s in watch.symbol]
        watch = watch.sort_values("rs_rank_pct", ascending=False).reset_index(drop=True)
    return {"date": d, "regime_ok": regime, "breadth": breadth,
            "signals": df, "watchlist": watch}
