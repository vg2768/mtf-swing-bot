"""Price data and MTF-list loaders.

Every loader returns a "panel": a dict of wide DataFrames
{"open","high","low","close","volume"}, rows = trading dates, columns = NSE symbols.

Sources:
  yfinance  - split/bonus-adjusted daily OHLCV for SYMBOL.NS, cached to data/prices/
  bhavcopy  - NSE's own daily bhavcopy archive (every EQ stock that traded each day,
              including later-delisted ones, so the backtest can be survivorship-free).
              Prices are back-adjusted using NSE's corporate-actions records
              (PREVCLOSE in the bhavcopy is NOT adjusted on ex-dates).
  csv       - a folder of SYMBOL.csv files with Date,Open,High,Low,Close,Volume
              (for example exports from Kite).
"""
import io
import json
import os
import re
import time
import zipfile
from datetime import date, timedelta

import numpy as np
import pandas as pd

FIELDS = ["open", "high", "low", "close", "volume"]
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120 Safari/537.36",
      "Accept": "*/*", "Referer": "https://www.nseindia.com/"}


# ---------------------------------------------------------------- MTF list
def load_mtf_list(path):
    """Read a broker's MTF-approved list (Zerodha/HDFC/Kotak CSV or a plain
    one-symbol-per-line file) and return a sorted list of NSE symbols."""
    if path.lower().endswith((".txt", ".lst")):
        with open(path) as f:
            syms = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    else:
        df = pd.read_csv(path)
        col = next((c for c in df.columns
                    if c.strip().lower() in ("symbol", "tradingsymbol", "trading symbol",
                                             "scrip", "nse symbol", "nse_symbol", "ticker")),
                   df.columns[0])
        syms = df[col].dropna().astype(str).tolist()
    clean = []
    for s in syms:
        s = s.strip().upper().replace(".NS", "")
        if s.endswith("-EQ"):
            s = s[:-3]
        if s:
            clean.append(s)
    return sorted(set(clean))


# ---------------------------------------------------------------- helpers
def _to_panel(frames):
    """frames: {symbol: DataFrame indexed by date with FIELDS columns}."""
    panel = {}
    for fld in FIELDS:
        panel[fld] = pd.DataFrame({s: df[fld] for s, df in frames.items() if len(df)})
        panel[fld] = panel[fld].sort_index()
    idx = panel["close"].index
    for fld in FIELDS:
        panel[fld] = panel[fld].reindex(idx).astype(float)
    return panel


def restrict(panel, symbols=None, start=None, end=None):
    out = {}
    for k, v in panel.items():
        if symbols is not None:
            v = v[[s for s in symbols if s in v.columns]]
        if start:
            v = v[v.index >= pd.Timestamp(start)]
        if end:
            v = v[v.index <= pd.Timestamp(end)]
        out[k] = v
    return out


# ---------------------------------------------------------------- local CSVs
def load_csv_folder(folder, symbols=None):
    frames = {}
    for fn in sorted(os.listdir(folder)):
        if not fn.lower().endswith(".csv"):
            continue
        sym = fn[:-4].upper()
        if symbols is not None and sym not in symbols:
            continue
        df = pd.read_csv(os.path.join(folder, fn))
        df.columns = [c.strip().lower() for c in df.columns]
        dcol = "date" if "date" in df.columns else df.columns[0]
        df[dcol] = pd.to_datetime(df[dcol]).dt.tz_localize(None).dt.normalize()
        df = df.set_index(dcol)[FIELDS].dropna(subset=["close"])
        frames[sym] = df[~df.index.duplicated(keep="last")]
    if not frames:
        raise FileNotFoundError(f"no SYMBOL.csv files found in {folder}")
    return _to_panel(frames)


# ---------------------------------------------------------------- yfinance
def download_yfinance(symbols, cache_dir, start="2005-01-01", chunk=40, refresh=False):
    """Download adjusted daily OHLCV for SYMBOL.NS into cache_dir/SYMBOL.csv."""
    import yfinance as yf
    os.makedirs(cache_dir, exist_ok=True)
    todo = [s for s in symbols
            if refresh or not os.path.exists(os.path.join(cache_dir, f"{s}.csv"))]
    for i in range(0, len(todo), chunk):
        batch = todo[i:i + chunk]
        tick = [f"{s}.NS" for s in batch]
        raw = yf.download(tick, start=start, auto_adjust=True, group_by="ticker",
                          progress=False, threads=True)
        for s, t in zip(batch, tick):
            try:
                df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue
            df = df.rename(columns=str.lower)[FIELDS].dropna(subset=["close"])
            if len(df):
                df.index.name = "date"
                df.to_csv(os.path.join(cache_dir, f"{s}.csv"))
        print(f"  yfinance: {min(i + chunk, len(todo))}/{len(todo)} symbols", flush=True)
        time.sleep(1)
    return load_csv_folder(cache_dir, set(symbols))


def market_caps_cr(symbols):
    """Current market cap in Rs crore via yfinance (live scan only)."""
    import yfinance as yf
    out = {}
    for s in symbols:
        try:
            mc = yf.Ticker(f"{s}.NS").fast_info.get("marketCap")
            out[s] = mc / 1e7 if mc else np.nan
        except Exception:
            out[s] = np.nan
    return out


# ---------------------------------------------------------------- NSE bhavcopy
_MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
_UDIFF_START = date(2024, 7, 8)   # NSE switched to the UDiFF bhavcopy format here


def _bhav_url(d):
    if d >= _UDIFF_START:
        return ("https://nsearchives.nseindia.com/content/cm/"
                f"BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip")
    return ("https://archives.nseindia.com/content/historical/EQUITIES/"
            f"{d.year}/{_MON[d.month - 1]}/cm{d:%d}{_MON[d.month - 1]}{d.year}bhav.csv.zip")


def _parse_bhav(raw_csv, d):
    df = pd.read_csv(io.BytesIO(raw_csv))
    df.columns = [c.strip() for c in df.columns]
    if "TckrSymb" in df.columns:          # UDiFF format
        df = df[df["SctySrs"].astype(str).str.strip() == "EQ"]
        out = pd.DataFrame({
            "symbol": df["TckrSymb"].str.strip(), "open": df["OpnPric"],
            "high": df["HghPric"], "low": df["LwPric"], "close": df["ClsPric"],
            "prevclose": df["PrvsClsgPric"], "volume": df["TtlTradgVol"]})
    else:                                  # legacy format
        df = df[df["SERIES"].astype(str).str.strip() == "EQ"]
        out = pd.DataFrame({
            "symbol": df["SYMBOL"].str.strip(), "open": df["OPEN"], "high": df["HIGH"],
            "low": df["LOW"], "close": df["CLOSE"], "prevclose": df["PREVCLOSE"],
            "volume": df["TOTTRDQTY"]})
    out["date"] = pd.Timestamp(d)
    return out


def download_bhavcopy(cache_dir, start="2005-01-01", end=None, pause=0.35):
    """Fetch one bhavcopy per weekday into cache_dir/YYYYMMDD.csv (holidays 404 and are skipped).

    Any other failure raises at the end: a missing day could log momentum picks for the wrong date."""
    import requests
    os.makedirs(cache_dir, exist_ok=True)
    d = pd.Timestamp(start).date()
    end = pd.Timestamp(end).date() if end else date.today()
    sess = requests.Session()
    sess.headers.update(UA)
    n, failed = 0, []
    while d <= end:
        path = os.path.join(cache_dir, f"{d:%Y%m%d}.csv")
        miss = path + ".missing"
        if d.weekday() < 5 and not os.path.exists(path) and not os.path.exists(miss):
            try:
                r = sess.get(_bhav_url(d), timeout=30)
                if r.status_code == 200 and r.content[:2] == b"PK":
                    z = zipfile.ZipFile(io.BytesIO(r.content))
                    _parse_bhav(z.read(z.namelist()[0]), d).to_csv(path, index=False)
                    n += 1
                elif r.status_code == 404:
                    if (date.today() - d).days > 3:  # recent days may just not be published yet
                        open(miss, "w").close()      # market holiday
                else:
                    failed.append(str(d))
                    print(f"  bhavcopy {d}: HTTP {r.status_code}, will retry next run")
            except Exception as e:
                failed.append(str(d))
                print(f"  bhavcopy {d}: {e}")
            time.sleep(pause)
            if n and n % 250 == 0:
                print(f"  bhavcopy: {n} days fetched, at {d}", flush=True)
        d += timedelta(days=1)
    if failed:
        raise RuntimeError(f"prices not downloaded for {', '.join(failed)}; run fetch again")
    download_corporate_actions(cache_dir, start, sess)


# ------------------------------------------------- NSE corporate actions
_NUM = r"(\d+(?:\.\d+)?)"
_SPLIT = re.compile(r"(?:spl|sub-?\s?div|consol|fv|face value)[^\d%]*" + _NUM + r"[^\d%]*?(?:to|-)[^\d%]*" + _NUM
                    + r"(?!\s*%)")
_BONUS = re.compile(r"bon[^\d]*(\d+)\s*:\s*(\d+)")
# Splits, bonuses and demergers missing or unusable in NSE's records, inferred from the price gap itself.
_MISSING = {("RELIANCE", "2006-01-18"): 0.625, ("DABUR", "2006-01-19"): 1 / 2,
            ("MASTEK", "2006-03-27"): 1 / 2, ("IVRCLINFRA", "2006-03-29"): 1 / 5,
            ("KALPATPOWR", "2006-04-13"): 1 / 2, ("HOTELEELA", "2006-09-08"): 1 / 5,
            ("BAJAJHLDNG", "2008-03-14"): 0.370, ("ADANIENT", "2015-06-03"): 0.172,
            ("SUNTV", "2007-07-23"): 1 / 4, ("PHILIPCARB", "2018-04-19"): 1 / 5, ("NIFTYBEES", "2019-12-19"): 1 / 10,
            ("GROWWGOLD", "2026-02-06"): 1 / 10,
            ("SILVER1", "2026-02-27"): 1 / 10, ("SILVERADD", "2026-08-28"): 1 / 10}
_DIV = re.compile(r"\br[se]\.?\s*" + _NUM)


def download_corporate_actions(cache_dir, start, sess):
    """Cache NSE's corporate actions by quarter; only the last two quarters are re-fetched."""
    path = os.path.join(cache_dir, "corp_actions.json")
    cache = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
    quarters = pd.period_range(pd.Timestamp(start), pd.Timestamp(date.today()), freq="Q")
    for q in quarters:
        if str(q) in cache and q < quarters[-2:][0]:
            continue
        r = sess.get("https://www.nseindia.com/api/corporates-corporateActions", timeout=60,
                     params={"index": "equities", "from_date": f"{q.start_time:%d-%m-%Y}",
                             "to_date": f"{q.end_time:%d-%m-%Y}"})
        r.raise_for_status()
        cache[str(q)] = [[x["symbol"], x["exDate"], x["subject"]] for x in r.json()]
        time.sleep(0.5)
    r = sess.get("https://nsearchives.nseindia.com/content/equities/symbolchange.csv", timeout=30)
    r.raise_for_status()
    with open(os.path.join(cache_dir, "symbol_changes.txt"), "wb") as f:
        f.write(r.content)
    r = sess.get("https://nsearchives.nseindia.com/content/equities/eq_etfseclist.csv", timeout=30)
    r.raise_for_status()
    with open(os.path.join(cache_dir, "etf_list.txt"), "wb") as f:
        f.write(r.content)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cache, f)


def download_announcements(symbols, path, days=14):
    """Save recent NSE company announcements for the dashboard. Information only; no rule reads them."""
    import requests
    items, now = [], pd.Timestamp.now()
    with requests.Session() as sess:
        sess.headers.update(UA)
        for s in symbols:
            r = sess.get("https://www.nseindia.com/api/corporate-announcements", timeout=30,
                         params={"index": "equities", "symbol": s, "to_date": f"{now:%d-%m-%Y}",
                                 "from_date": f"{now - timedelta(days=days):%d-%m-%Y}"})
            r.raise_for_status()
            for x in r.json():
                url = x["attchmntFile"] or ""
                items.append({"symbol": s, "time": x["sort_date"][:16], "subject": x["desc"],
                              "text": x["attchmntText"] or "",
                              "url": url if url.startswith("https://nsearchives.nseindia.") else ""})
            time.sleep(0.5)
    items.sort(key=lambda x: x["time"], reverse=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"checked": f"{now:%Y-%m-%d %H:%M}", "days": days, "items": items}, f, indent=1)


def _action_factors(subject, prev, opn):
    """Price factors implied by one corporate-action subject line."""
    s, out, gap = subject.lower(), {}, opn / prev
    m = _SPLIT.search(s)
    if m and float(m[1]) > 0 and float(m[2]) > 0:
        out["split"] = float(m[2]) / float(m[1])
    m = _BONUS.search(s)
    if m and int(m[1]) and int(m[2]) and not re.search(r"deb|pref|ncd", s):
        out["bonus"] = int(m[2]) / (int(m[1]) + int(m[2]))
    if out:
        k = np.prod(list(out.values()))
        # the opening price must agree, else the record is for another share class or date
        if abs(np.log(gap / k)) < max(0.15, abs(np.log(gap))):
            return out
        return {}
    if re.search(r"demerg|arr?ang|rights", s):      # value moved out: take the opening gap
        return {"demerger": gap} if gap < 0.9 else {}
    if "div" in s:
        amt = sum(float(x) for x in _DIV.findall(s))
        if 0.05 * prev < amt < prev and gap < 1 - amt / prev / 2:     # large payouts only
            return {"dividend": 1 - amt / prev}
    return {}


def _adjustment_ratios(cache_dir, open_, close):
    """Ratio per (ex-date, symbol); 1.0 where there was no corporate action."""
    path = os.path.join(cache_dir, "corp_actions.json")
    if not os.path.exists(path):
        raise FileNotFoundError("corporate actions not downloaded yet: run "
                                "'python -m mtfbot fetch --source bhavcopy' first")
    with open(path, encoding="utf-8") as f:
        actions = [a for rows in json.load(f).values() for a in rows]
    older = {}                       # new symbol -> old symbols; NSE files some under the new name
    sc = os.path.join(cache_dir, "symbol_changes.txt")
    if os.path.exists(sc):
        with open(sc, encoding="latin-1") as f:
            for ln in f:
                parts = [x.strip() for x in ln.rsplit(",", 3)]
                if len(parts) == 4:
                    older.setdefault(parts[2], set()).add(parts[1])
    traded = {}
    found = {}                       # (row, symbol) -> {kind: factor}
    for sym, ex, subject in actions:
        ex = pd.to_datetime(ex, format="%d-%b-%Y", errors="coerce")
        if pd.isna(ex) or not subject:
            continue
        names, queue = set(), [sym]
        while queue:
            s = queue.pop()
            if s not in names:
                names.add(s)
                queue.extend(older.get(s, ()))
        first = close.index.searchsorted(ex)
        for s in names & set(close.columns):
            if s not in traded:
                traded[s] = np.flatnonzero(close[s].notna().values)
            pos = np.searchsorted(traded[s], first)
            if 0 < pos < len(traded[s]):
                # some ex-dates are filed a few days off: try the stated day, then its neighbours
                for k in (0, 1, -1, 2, -2, 3, -3, 4, -4):
                    if k and not re.search(r"bon|spl|fv|face value", subject.lower()):
                        break
                    if not 0 < pos + k < len(traded[s]):
                        continue
                    row = traded[s][pos + k]
                    fac = _action_factors(subject, close[s].values[traded[s][pos + k - 1]],
                                          open_[s].values[row])
                    if k and (not fac or np.prod(list(fac.values())) > 0.8):
                        continue                    # too small to tell from a normal move
                    if fac:
                        found.setdefault((row, s), {}).update(fac)
                        break
    ratio = np.ones(close.shape)
    col = {s: j for j, s in enumerate(close.columns)}
    for (row, s), fac in found.items():
        ratio[row, col[s]] = np.prod(list(fac.values()))
    for (s, d), fac in _MISSING.items():
        if s in col and pd.Timestamp(d) in close.index:
            ratio[close.index.get_loc(d), col[s]] = fac
    return pd.DataFrame(ratio, index=close.index, columns=close.columns)


def load_bhavcopy(cache_dir, symbols=None):
    files = sorted(f for f in os.listdir(cache_dir) if f.endswith(".csv"))
    if not files:
        raise FileNotFoundError(f"no bhavcopy files in {cache_dir}")
    df = pd.concat((pd.read_csv(os.path.join(cache_dir, f)) for f in files), ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])
    if symbols is not None:
        df = df[df["symbol"].isin(symbols)]
    df = df.drop_duplicates(["date", "symbol"], keep="last")
    wide = {f: df.pivot(index="date", columns="symbol", values=f).sort_index()
            for f in FIELDS}
    ratio = _adjustment_ratios(cache_dir, wide["open"], wide["close"])
    # factor for date d = product of ratios on all later dates
    factor = ratio[::-1].cumprod()[::-1].shift(-1).fillna(1.0)
    panel = {}
    for f in ["open", "high", "low", "close"]:
        panel[f] = wide[f] * factor
    panel["volume"] = wide["volume"] / factor
    panel["raw_close"] = wide["close"]      # price actually quoted, for the minimum-price rule
    return panel
