"""Paper tracking of a twice-yearly momentum strategy (after NSE's Nifty200 Momentum 30).

At each June and December month-end: from the 200 most-traded stocks, take the 30 with the
best 6- and 12-month returns (skipping the latest month) relative to volatility; buy equal
amounts at the next open. No borrowing. Picks are logged once and never recomputed.
"""
import dataclasses
import os
import re

import numpy as np
import pandas as pd

from .costs import buy_charges, sell_charges

FIRST = "2026-12"                     # first rebalance month of the forward test
NIFTY = "NIFTYBEES"                   # Nifty 50 ETF, stands in for the index
_ETF = re.compile(r"BEES|ETF|LIQUID|^GOLD(SHARE|1|ADD|CASE)|^SILVER|NIFTY|SENSEX|^CPSE|^M50"
                  r"|^MOM?100|^MON100|^ICICIB22|JUNIOR")


def prepare(panel, cache_dir):
    """Join the price history of renamed stocks. Returns (panel, {old symbol: current symbol})."""
    changes = []
    with open(os.path.join(cache_dir, "symbol_changes.txt"), encoding="latin-1") as f:
        for ln in f:
            x = [y.strip() for y in ln.rsplit(",", 3)]
            d = pd.to_datetime(x[-1], format="%d-%b-%Y", errors="coerce")
            if len(x) == 4 and pd.notna(d):
                changes.append((d, x[1], x[2]))
    cols = {k: {s: v[s].values.copy() for s in v.columns} for k, v in panel.items()}
    alias, close = {}, cols["close"]
    for _, old, new in sorted(changes, reverse=True):
        new = alias.get(new, new)
        if old == new or old not in close or new not in close:
            continue
        a, b = np.flatnonzero(~np.isnan(close[old])), np.flatnonzero(~np.isnan(close[new]))
        if not len(a) or not len(b) or not 0 < b[0] - a[-1] <= 15:
            continue
        i = b[0]
        factor = close[new][i] / cols["raw_close"][new][i]      # later splits apply to the old name too
        for k in cols:
            m = {"raw_close": 1.0, "volume": 1 / factor}.get(k, factor)
            cols[k][new][:i] = cols[k].pop(old)[:i] * m
        alias[old] = new
    return {k: pd.DataFrame(v, index=panel["close"].index) for k, v in cols.items()}, alias


def make_picker(panel, cache_dir):
    path = os.path.join(cache_dir, "etf_list.txt")
    if not os.path.exists(path):
        raise FileNotFoundError("ETF list not downloaded yet: run "
                                "'python -m mtfbot fetch --source bhavcopy' first")
    etfs = set(pd.read_csv(path, encoding="latin-1")["Symbol"].astype(str).str.strip())
    c = panel["close"]
    c = c[[s for s in c.columns if s not in etfs and not _ETF.search(s)]]
    full, bars = c.ffill(), c.notna().cumsum()
    traded = (c * panel["volume"][c.columns]).rolling(126, min_periods=100).median()
    vol = np.log(full / full.shift(1)).rolling(252, min_periods=200).std()

    def pick(i):
        ok = c.iloc[i].notna() & (bars.iloc[i] >= 273) & traded.iloc[i].notna()
        uni = traded.iloc[i][ok].nlargest(200).index
        score = 0
        for n in (126, 252):
            r = (full[uni].iloc[i - 21] / full[uni].iloc[i - 21 - n] - 1) / vol[uni].iloc[i]
            score = score + (r - r.mean()) / r.std()
        return list(uni), list(score.nlargest(30).index)
    return pick


def simulate(panel, baskets, cfg, costs):
    """baskets: {signal row: symbols}. Equal weight at the next open, held to the next basket."""
    full, dates, rows = panel["close"].ffill(), panel["close"].index, sorted(baskets)
    cash, held, equity = cfg.capital, {}, {}
    slip = cfg.slippage_pct if costs else 0.0
    for n, i in enumerate(rows):
        px = panel["open"].iloc[i + 1].fillna(full.iloc[i + 1])
        value = cash + sum(q * px[s] for s, q in held.items())
        target = value * (0.99 if costs else 1.0) / len(baskets[i])      # 1% kept for charges
        new = {s: target / px[s] for s in baskets[i]}
        for s in set(held) | set(new):
            dq = new.get(s, 0) - held.get(s, 0)
            v = abs(dq) * px[s]
            if v < 1:
                continue
            if dq > 0:
                v *= 1 + slip
                cash -= v + (buy_charges(v, cfg) if costs else 0)
            else:
                v *= 1 - slip
                cash += v - (sell_charges(v, cfg) if costs else 0)
        held = new
        end = rows[n + 1] if n + 1 < len(rows) else len(dates) - 1
        q = pd.Series(held)
        moves = (full[q.index] / full[q.index].shift(1)).iloc[i + 2:end + 1].stack().dropna()
        for (d, s), m in moves[(moves < 0.6) | (moves > 1.6)].items():
            print(f"  CHECK: {s} moved {100 * (m - 1):+.0f}% on {d.date()}; if that was a split or "
                  "bonus NSE did not list, add it to _MISSING in data.py")
        equity.update((full[q.index].iloc[i + 1:end + 1] @ q + cash).to_dict())
    return pd.Series(equity)


def track(panel, cache_dir, log_path, cfg, first=FIRST):
    """Log any newly due picks, then value every logged basket. Returns (log, new months, equity)."""
    panel, alias = prepare(panel, cache_dir)
    dates = panel["close"].index
    cols = ["signal_date", "group", "symbol"]
    log = pd.read_csv(log_path, dtype=str) if os.path.exists(log_path) else pd.DataFrame(columns=cols)
    month_end = pd.Series(range(len(dates)), dates).groupby(dates.to_period("M")).last()
    due = {str(dates[i].date()): i for m, i in month_end.items()
           if m >= pd.Period(first) and m.month in (6, 12) and i + 1 < len(dates)}
    added = [d for d in due if d not in set(log["signal_date"])]
    if added:
        pick = make_picker(panel, cache_dir)
        rows = []
        for d in added:
            uni, top = pick(due[d])
            rows += [(d, "momentum30", s) for s in top] + [(d, "all200", s) for s in uni]
        log = pd.concat([log, pd.DataFrame(rows, columns=cols)], ignore_index=True)
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        log.to_csv(log_path, index=False)
    if log.empty:
        return log, added, None

    def baskets(group):
        g = log[log["group"] == group].groupby("signal_date")["symbol"]
        return {dates.get_loc(d): [alias.get(s, s) for s in x] for d, x in g}
    cfg = dataclasses.replace(cfg, pledge_charge=0.0)                    # delivery, not MTF
    mom = baskets("momentum30")
    equity = pd.DataFrame({"momentum30": simulate(panel, mom, cfg, True),
                           "all200": simulate(panel, baskets("all200"), cfg, False),
                           "nifty_etf": simulate(panel, {i: [NIFTY] for i in mom}, cfg, False)})
    return log, added, equity
