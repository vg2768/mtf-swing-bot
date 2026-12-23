"""Optional risk filters for the breakout backtest: sector limit, results blackout, VIX exposure cap.

All are off in config.py. Data is cached in the data folder:
- sectors: NSE's current industry labels for its 751 largest stocks. Other stocks have no label and
  are not limited, and old trades are judged by today's labels.
- results dates: NSE board meetings. The backtest only uses a meeting from the day it was announced;
  older records without that date are treated as already known.
- India VIX: from March 2008. Before that the exposure cap is unchanged.
"""
import io
import json
import os
import time

import numpy as np
import pandas as pd

from .data import UA


class Filters:
    def __init__(self, cfg, sectors=None, meetings=None, vix=None):
        self.cfg = cfg
        self.sectors = sectors or {}
        self.vix = vix
        self.meetings = {}
        for sym, day, announced in meetings or []:
            self.meetings.setdefault(sym, []).append(
                (pd.Timestamp(day), pd.Timestamp(announced) if announced else pd.Timestamp.min))

    def sector_full(self, sym, held):
        """True if `held` (positions plus queued buys) already fills this stock's sector."""
        n, sector = self.cfg.max_per_sector, self.sectors.get(sym)
        return bool(n and sector) and sum(self.sectors.get(x) == sector for x in held) >= n

    def results_due(self, sym, d):
        """True if results known about by day d are due in the next few weekdays."""
        n = self.cfg.results_blackout_days
        if not n or sym not in self.meetings:
            return False
        last = pd.Timestamp(np.busday_offset(d.date(), n, roll="backward"))
        return any(announced <= d < day <= last for day, announced in self.meetings[sym])

    def exposure_cap(self, d):
        """The exposure cap for buys at the open after day d, from d's VIX close."""
        cap = self.cfg.exposure_cap
        if self.cfg.vix_caps and d is not None:
            v = self.vix[:d]
            if len(v):
                cap = min([cap] + [c for level, c in self.cfg.vix_caps if v.iloc[-1] > level])
        return cap



def sector_labels(cache_dir, sess=None):
    """{symbol: NSE industry}, downloaded once and then kept in cache_dir."""
    path = os.path.join(cache_dir, "sectors.csv")
    if not os.path.exists(path):
        import requests
        r = (sess or requests).get("https://nsearchives.nseindia.com/content/indices/"
                                   "ind_niftytotalmarket_list.csv", timeout=30, headers=UA)
        r.raise_for_status()
        pd.read_csv(io.BytesIO(r.content))[["Symbol", "Industry"]].to_csv(path, index=False)
    return dict(pd.read_csv(path).values)


def load(cfg, cache_dir, last_day, start="2005-01-01"):
    """Download what is missing up to last_day and return Filters, or None if every filter is off."""
    if not (cfg.max_per_sector or cfg.results_blackout_days or cfg.vix_caps):
        return None
    import requests
    sess = requests.Session()
    sess.headers.update(UA)
    sectors = meetings = vix = None
    if cfg.max_per_sector:
        sectors = sector_labels(cache_dir, sess)
    if cfg.results_blackout_days:
        meetings = _meetings(sess, os.path.join(cache_dir, "board_meetings.json"), start, last_day)
    if cfg.vix_caps:
        path = os.path.join(cache_dir, "india_vix.csv")
        vix = pd.read_csv(path, index_col=0, parse_dates=True).iloc[:, 0] if os.path.exists(path) else None
        if vix is None or vix.index[-1] < last_day:
            import yfinance as yf
            vix = yf.download("^INDIAVIX", start=start, progress=False, auto_adjust=False)["Close"]
            vix = vix.iloc[:, 0].dropna()
            if not len(vix):
                raise RuntimeError("India VIX download returned nothing; try again later")
            vix.to_csv(path)
    return Filters(cfg, sectors, meetings, vix)


def _meetings(sess, path, start, last_day):
    """[symbol, meeting day, day announced or None] for board meetings that consider results."""
    cache = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
    months = pd.period_range(start, last_day + pd.DateOffset(months=1), freq="M")
    for m in months:
        if str(m) in cache:
            continue
        r = sess.get("https://www.nseindia.com/api/corporate-board-meetings", timeout=60,
                     params={"index": "equities", "from_date": f"{m.start_time:%d-%m-%Y}",
                             "to_date": f"{m.end_time:%d-%m-%Y}"})
        r.raise_for_status()
        rows = []
        for x in r.json():
            if "result" in f"{x['bm_purpose']} {x['bm_desc']}".lower():
                said = x.get("bm_timestamp")
                rows.append([x["bm_symbol"], str(pd.Timestamp(x["bm_date"]).date()),
                             str(pd.Timestamp(said).date()) if said else None])
        cache[str(m)] = rows
        time.sleep(0.3)
    # the last two months are still filling up, so they are never kept
    keep = {k: v for k, v in cache.items() if k < str(months[-2])}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(keep, f)
    return [row for rows in cache.values() for row in rows]
