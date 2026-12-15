"""Indicators and the entry signal. Everything here uses data up to and including
day t only; the backtest fills signals at the NEXT day's open."""
import numpy as np
import pandas as pd


def atr(panel, n):
    h, l, c = panel["high"], panel["low"], panel["close"]
    pc = c.shift(1)
    tr = pd.concat([(h - l), (h - pc).abs(), (l - pc).abs()]).groupby(level=0).max()
    tr = tr.reindex(c.index)
    return tr.ewm(alpha=1.0 / n, min_periods=n, adjust=False).mean()


def compute(panel, cfg, mtf_mask=None):
    """Return a dict of indicator frames plus the boolean `signal` and `score`.

    mtf_mask: optional DataFrame/Series of booleans saying which symbols are
    MTF-eligible (columns). None = every symbol in the panel."""
    o, h, l, c, v = (panel[k] for k in ("open", "high", "low", "close", "volume"))
    ind = {}
    ind["atr"] = atr(panel, cfg.atr_period)
    sma20 = c.rolling(20, min_periods=20).mean()
    sma50 = c.rolling(50, min_periods=50).mean()
    sma200 = c.rolling(200, min_periods=200).mean()
    ind["sma50"], ind["sma200"] = sma50, sma200

    bars = c.notna().cumsum()
    traded_value = (c * v).rolling(20, min_periods=15).median()
    liquid = ((traded_value >= cfg.min_traded_value) & (panel.get("raw_close", c) >= cfg.min_price)
              & (bars >= cfg.min_history))
    if mtf_mask is not None:
        liquid &= mtf_mask.reindex(c.columns, fill_value=False).to_numpy(dtype=bool)
    ind["liquid"] = liquid
    ind["traded_value"] = traded_value

    # market regime: share of liquid stocks above their 200-DMA
    above = (c > sma200) & liquid
    breadth = above.sum(axis=1) / liquid.sum(axis=1).replace(0, np.nan)
    ind["breadth"] = breadth
    regime_ok = breadth >= cfg.breadth_min

    # 1) trend
    trend = (c > sma50) & (sma50 > sma200) & (sma200 > sma200.shift(20))
    # 2) relative strength: top X% of liquid universe by 6-month return
    mom = c / c.shift(cfg.momentum_lookback) - 1
    mom_rank = mom.where(liquid).rank(axis=1, pct=True)
    strong = mom_rank >= (1 - cfg.momentum_top_pct)
    # 3) trigger: close breaks the prior N-day high on above-average volume
    prior_high = h.rolling(cfg.breakout_lookback, min_periods=cfg.breakout_lookback).max().shift(1)
    vol_avg = v.rolling(50, min_periods=40).mean().shift(1)
    breakout = (c > prior_high) & (v >= cfg.volume_mult * vol_avg)
    # 4) not overextended, and the stop must be within the max distance
    not_extended = (c - sma20) / ind["atr"] <= cfg.max_extension_atr
    stop_ok = (cfg.stop_atr * ind["atr"] / c) <= cfg.max_stop_pct

    signal = liquid & trend & strong & breakout & not_extended & stop_ok
    signal = signal.mul(regime_ok, axis=0).astype(bool)
    ind["signal"] = signal
    ind["score"] = mom_rank
    ind["mom"] = mom
    ind["regime_ok"] = regime_ok
    ind["parts"] = {"liquid": liquid, "trend": trend, "strong": strong,
                    "breakout": breakout, "not_extended": not_extended, "stop_ok": stop_ok}
    return ind
