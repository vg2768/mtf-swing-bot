"""Day-by-day portfolio backtest with MTF funding.

Order of events each trading day t:
  1. pending signals from t-1 fill at t's open (+slippage), unless the open gaps
     more than max_gap_pct above the signal close or a guardrail blocks entries
  2. stop / target checked against t's bar (stop first if both are touched);
     a gap below the stop fills at the open
  3. 30-calendar-day time stop exits at t's close
  4. trailing stop updated from t's close (used from t+1)
  5. mark to market; MTF interest charged on any negative cash (borrowed)
  6. kill switches evaluated; new signals at t's close queued for t+1
"""
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .costs import buy_charges, sell_charges
from . import strategy


@dataclass
class Position:
    symbol: str
    entry_date: pd.Timestamp
    entry_price: float
    qty: int
    stop: float
    initial_stop: float
    target: float
    risk_per_share: float
    highest: float
    entry_cost: float
    last_close: float = np.nan


@dataclass
class Result:
    equity: pd.Series
    trades: pd.DataFrame
    daily: pd.DataFrame
    totals: dict = field(default_factory=dict)
    open: list = field(default_factory=list)       # positions still held on the last day
    pending: list = field(default_factory=list)    # (symbol, close, atr) to buy at the next open


def run(panel, cfg, mtf_mask=None, start=None, end=None, ind=None, verbose=False,
        filters=None):
    if filters is None and (cfg.max_per_sector or cfg.results_blackout_days or cfg.vix_caps):
        raise ValueError("risk filters are on but their data was not loaded (mtfbot/filters.py)")
    if ind is None:
        ind = strategy.compute(panel, cfg, mtf_mask)
    o, h, l, c = (panel[k] for k in ("open", "high", "low", "close"))
    dates = c.index
    if start:
        dates = dates[dates >= pd.Timestamp(start)]
    if end:
        dates = dates[dates <= pd.Timestamp(end)]

    sig, score, atr = ind["signal"], ind["score"], ind["atr"]
    cash = cfg.capital
    positions = {}
    pending = []                     # list of (symbol, signal_close, atr)
    cooldown = {}                    # symbol -> index of last stop-out
    trades, rows = [], []
    peak = cfg.capital
    pause_until = -1
    halt_tomorrow = False
    month_start_equity, cur_month = cfg.capital, None
    prev_equity, prev_date = cfg.capital, None
    tot_interest = tot_costs = 0.0
    col = {s: i for i, s in enumerate(c.columns)}
    O, H, L, C, A = o.values, h.values, l.values, c.values, atr.values
    date_pos = {d: i for i, d in enumerate(c.index)}

    def close_pos(p, i, price, reason):
        nonlocal cash, tot_costs
        fill = price * (1 - cfg.slippage_pct)
        value = fill * p.qty
        ch = sell_charges(value, cfg)
        cash += value - ch
        tot_costs += ch
        pnl = value - ch - (p.entry_price * p.qty + p.entry_cost)
        d = c.index[i]
        trades.append({
            "symbol": p.symbol, "entry_date": p.entry_date, "entry": round(p.entry_price, 2),
            "exit_date": d, "exit": round(fill, 2), "qty": p.qty,
            "initial_stop": round(p.initial_stop, 2), "reason": reason,
            "pnl": round(pnl, 2),
            "r_multiple": round(pnl / (p.risk_per_share * p.qty), 2),
            "hold_days": (d - p.entry_date).days,
            "ret_pct": round(100 * (fill / p.entry_price - 1), 2)})
        if reason == "stop":
            cooldown[p.symbol] = i

    for d in dates:
        i = date_pos[d]
        # ---- 1. fills at the open
        equity_ref = prev_equity
        cap = filters.exposure_cap(prev_date) if filters else cfg.exposure_cap
        gross = sum(p.qty * (p.last_close if not np.isnan(p.last_close) else p.entry_price)
                    for p in positions.values())
        for sym, sclose, satr in pending:
            j = col[sym]
            op = O[i, j]
            if np.isnan(op) or sym in positions or len(positions) >= cfg.max_positions:
                continue
            if op > sclose * (1 + cfg.max_gap_pct):
                continue
            entry = op * (1 + cfg.slippage_pct)
            stop = entry - cfg.stop_atr * satr
            if stop <= 0 or (entry - stop) / entry > cfg.max_stop_pct * 1.25:
                continue
            rps = entry - stop
            qty = math.floor(cfg.risk_per_trade * equity_ref / rps)
            qty = min(qty, math.floor(cfg.max_position_pct * equity_ref / entry))
            room = cap * equity_ref - gross
            qty = min(qty, math.floor(max(room, 0) / entry))
            if qty < 1:
                continue
            value = qty * entry
            ch = buy_charges(value, cfg)
            cash -= value + ch
            tot_costs += ch
            gross += value
            tgt = entry + cfg.target_r * rps if cfg.target_r > 0 else np.inf
            positions[sym] = Position(sym, d, entry, qty, stop, stop, tgt, rps, entry, ch,
                                      last_close=np.nan)
        pending = []

        # ---- 2-4. exits and trailing
        for sym in list(positions):
            p = positions[sym]
            j = col[sym]
            op, hi, lo, cl = O[i, j], H[i, j], L[i, j], C[i, j]
            if np.isnan(cl):
                # no trade today; force exit if the stock has stopped trading for long
                if (d - p.entry_date).days > cfg.max_hold_days + 15 and not np.isnan(p.last_close):
                    close_pos(p, i, p.last_close, "no_data")
                    del positions[sym]
                continue
            if op <= p.stop:
                close_pos(p, i, op, "stop"); del positions[sym]; continue
            if lo <= p.stop:
                close_pos(p, i, p.stop, "stop"); del positions[sym]; continue
            if op >= p.target:
                close_pos(p, i, op, "target"); del positions[sym]; continue
            if hi >= p.target:
                close_pos(p, i, p.target, "target"); del positions[sym]; continue
            if (d - p.entry_date).days >= cfg.max_hold_days:
                close_pos(p, i, cl, "time"); del positions[sym]; continue
            p.last_close = cl
            p.highest = max(p.highest, hi)
            a = A[i, j]
            new_stop = p.stop
            if not np.isnan(a):
                new_stop = max(new_stop, p.highest - cfg.trail_atr * a)
            if cl >= p.entry_price + cfg.breakeven_at_r * p.risk_per_share:
                new_stop = max(new_stop, p.entry_price)
            p.stop = min(new_stop, cl * 0.999)   # never set a stop above today's close

        # ---- 5. interest and mark to market
        if prev_date is not None and cash < 0:
            days = (d - prev_date).days
            interest = -cash * cfg.mtf_interest_pa / 365.0 * days
            cash -= interest
            tot_interest += interest
        mv = sum(p.qty * p.last_close for p in positions.values() if not np.isnan(p.last_close))
        equity = cash + mv
        exit_cost = sum(p.qty * p.last_close * cfg.slippage_pct
                        + sell_charges(p.qty * p.last_close * (1 - cfg.slippage_pct), cfg)
                        for p in positions.values() if not np.isnan(p.last_close))
        gross_now = mv

        # ---- 6. guardrails
        if cur_month != (d.year, d.month):
            cur_month, month_start_equity = (d.year, d.month), prev_equity
        day_ret = equity / prev_equity - 1 if prev_equity > 0 else 0
        month_ret = equity / month_start_equity - 1 if month_start_equity > 0 else 0
        peak = max(peak, equity)
        dd = equity / peak - 1
        halt_reason = ""
        if dd <= -cfg.max_dd_halt and i > pause_until:
            pause_until = i + cfg.dd_pause_days
            peak = equity          # reset the reference after a pause
            halt_reason = "drawdown"
        blocked = (i <= pause_until)
        if day_ret <= -cfg.daily_loss_halt:
            blocked, halt_reason = True, halt_reason or "daily_loss"
        if month_ret <= -cfg.monthly_loss_halt:
            blocked, halt_reason = True, halt_reason or "monthly_loss"
        if blocked and not halt_reason:
            halt_reason = "drawdown_pause"

        rows.append({"date": d, "equity": equity, "cash": cash, "gross": gross_now,
                     "positions": len(positions), "borrowed": max(-cash, 0.0),
                     "halt": halt_reason, "exit_cost": exit_cost})

        # ---- new signals for tomorrow
        if not blocked and len(positions) < cfg.max_positions:
            today = sig.iloc[i]
            cands = today.index[today.values]
            if len(cands):
                sc = score.iloc[i][cands].sort_values(ascending=False)
                for sym in sc.index:
                    if sym in positions:
                        continue
                    if sym in cooldown and i - cooldown[sym] < cfg.reentry_cooldown:
                        continue
                    if filters and (filters.results_due(sym, d) or filters.sector_full(
                            sym, [*positions, *(x[0] for x in pending)])):
                        continue
                    pending.append((sym, C[i, col[sym]], A[i, col[sym]]))
                    if len(pending) >= cfg.max_positions - len(positions):
                        break
        prev_equity, prev_date = equity, d

    # close anything still open at the last close
    last_i = date_pos[dates[-1]]
    for sym, p in list(positions.items()):
        px = C[last_i, col[sym]]
        close_pos(p, last_i, px if not np.isnan(px) else p.last_close, "end")
    daily = pd.DataFrame(rows).set_index("date")
    if positions:
        daily.iloc[-1, daily.columns.get_loc("equity")] = cash
    tr = pd.DataFrame(trades)
    return Result(daily["equity"], tr, daily,
                  {"interest": tot_interest, "costs": tot_costs},
                  list(positions.values()), pending)
