"""Paper trading of the breakout/MTF scan, using the backtest engine on new days only.

The first run fixes the start date and stock list in paper_mtf_settings.json. Every later run
replays the same rules from that date, so results only grow as new prices arrive.
"""
import json
import os

import pandas as pd

from . import backtest, data, strategy
from .momentum import NIFTY


def update(panel, cfg, out_dir, list_path=None):
    c = panel["close"]
    path = os.path.join(out_dir, "paper_mtf_settings.json")
    if os.path.exists(path):
        with open(path) as f:
            s = json.load(f)
    else:
        s = {"start": str(c.index[-1].date()), "capital": cfg.capital,
             "symbols": data.load_mtf_list(list_path) if list_path else None}
        os.makedirs(out_dir, exist_ok=True)
        with open(path, "w") as f:
            json.dump(s, f)
    cfg.capital = s["capital"]
    mask = None
    if s["symbols"]:
        mask = pd.Series({x: x in set(s["symbols"]) for x in c.columns})
    ind = strategy.compute(panel, cfg, mask)
    r = backtest.run(panel, cfg, mask, start=s["start"], ind=ind)
    closed = r.trades[r.trades["reason"] != "end"] if len(r.trades) else r.trades
    # the engine takes selling costs off the last day only; the chart needs them off every day
    value = r.equity - r.daily["exit_cost"]
    value.iloc[-1] = r.equity.iloc[-1]
    nifty = c[NIFTY].ffill()[s["start"]:]
    res = {
        "start": s["start"], "as_of": str(c.index[-1].date()), "capital": s["capital"],
        "broker_list": bool(s["symbols"]), "new_entries_on": bool(ind["regime_ok"].iloc[-1]),
        "equity": round(r.equity.iloc[-1], 2), "borrowed": round(r.daily["borrowed"].iloc[-1], 2),
        "dates": [str(d.date()) for d in r.equity.index],
        "mtf": [round(x, 2) for x in value],
        "nifty": [round(x, 2) for x in nifty / nifty.iloc[0] * s["capital"]],
        "open": [{"symbol": p.symbol, "entry_date": str(p.entry_date.date()),
                  "entry": round(p.entry_price, 2), "qty": p.qty, "last": round(p.last_close, 2),
                  "stop": round(p.stop, 2), "target": round(p.target, 2),
                  "pnl": round((p.last_close - p.entry_price) * p.qty, 2)} for p in r.open],
        "pending": [{"symbol": x, "close": round(cl, 2), "stop": round(cl - cfg.stop_atr * a, 2)}
                    for x, cl, a in r.pending],
        "closed": [{**t, "entry_date": str(t["entry_date"].date()),
                    "exit_date": str(t["exit_date"].date())} for t in closed.to_dict("records")]}
    with open(os.path.join(out_dir, "paper_mtf.json"), "w") as f:
        json.dump(res, f, default=float)
    return res


def save_charts(panel, res, path, before=60, after=15):
    """Save daily prices around each trade for the dashboard: {symbol: [[date, open, high, low, close]]}."""
    index = panel["close"].index
    spans = {}
    for t in res["open"] + res["closed"]:
        first = max(index.get_loc(pd.Timestamp(t["entry_date"])) - before, 0)
        last = index.get_loc(pd.Timestamp(t["exit_date"])) + after if "exit_date" in t else len(index)
        a, b = spans.get(t["symbol"], (first, last))
        spans[t["symbol"]] = (min(a, first), max(b, last))
    charts = {}
    for symbol, (a, b) in spans.items():
        bars = pd.DataFrame({k: panel[k][symbol].iloc[a:b + 1] for k in ("open", "high", "low", "close")})
        charts[symbol] = [[str(d.date()), *(round(float(x), 2) for x in row)]
                          for d, row in zip(bars.dropna().index, bars.dropna().values)]
    with open(path, "w") as f:
        json.dump(charts, f)
