"""Net institutional buying from NSE's bulk and block deals. Information only; no rule reads it."""
import io
import json
import os
import re
import time

import pandas as pd

from .data import UA

# Well-known institutions only. Trading firms, brokers, individuals and little-known offshore funds
# are left out, and so are arbitrage desks, whose buying is usually hedged.
KNOWN = re.compile(
    r"MUTUAL FUND|INSURANCE|ASSURANCE|PENSION|PROVIDENT FUND|RETIREMENT|SUPERANNUATION|MONETARY AUTHORITY|"
    r"GOVERNMENT OF|SOVEREIGN|\bBANK\b|MORGAN STANLEY|GOLDMAN SACHS|BOFA|MERRILL LYNCH|SOCIETE GENERALE|"
    r"CITIGROUP|BNP PARIBAS|\bUBS\b|NOMURA|HSBC|BARCLAYS|J\.?P\.? ?MORGAN|VANGUARD|BLACKROCK|ISHARES|"
    r"FIDELITY|WILLIAM BLAIR|AMUNDI|SCHRODER|ABERDEEN|ABRDN|FRANKLIN|TEMPLETON|INVESCO|WELLINGTON|"
    r"CAPITAL GROUP|AMERICAN FUNDS|T\.? ROWE|NORGES|TEMASEK|ABU DHABI INVESTMENT|KUWAIT INVESTMENT|"
    r"GOVERNMENT PENSION|WHITEOAK|EASTSPRING|PICTET|ASHMORE|MATTHEWS|NEUBERGER|\bGQG\b|"
    r"SMALLCAP WORLD|NIPPON INDIA|NATIXIS|\bPGIM\b")
SKIP = re.compile(r"ARBITRAGE|BROKING|STOCK ?BROK")
DAYS, BASE = 10, 20
UPPER = {"SBI", "HDFC", "ICICI", "UTI", "HSBC", "BNP", "UBS", "ODI", "GQG", "PGIM", "FTIF", "LLC", "SA", "SE", "II"}


def _label(client):
    s = re.sub(r"MUTUAL FUND", "MF", client)
    s = re.sub(r"(INSURANCE) ?(COMPANY)? ?(LIMITED|LTD)?\.?$", r"\1", s)
    return " ".join(w if w in UPPER or w == "MF" else w.capitalize() for w in s.split())


def _deals(sess, first, last):
    frames = []
    for kind in ("block_deals", "bulk_deals"):
        r = sess.get("https://www.nseindia.com/api/historicalOR/bulk-block-short-deals", timeout=60,
                     params={"optionType": kind, "from": f"{first:%d-%m-%Y}", "to": f"{last:%d-%m-%Y}",
                             "csv": "true"})
        r.raise_for_status()
        d = pd.read_csv(io.StringIO(r.content.decode("utf-8-sig")), dtype=str).iloc[:, :7]
        d.columns = ["date", "symbol", "name", "client", "side", "qty", "price"]
        frames.append(d)
    d = pd.concat(frames)
    d["date"] = pd.to_datetime(d["date"], format="%d-%b-%Y")
    for c in ("qty", "price"):
        d[c] = d[c].str.replace(",", "").astype(float)
    # NSE often lists a block deal in both files
    d = d.drop_duplicates(["date", "symbol", "client", "side", "qty", "price"])
    d["client"] = d["client"].str.upper().str.strip()
    return d


def _delivery(sess, days, folder):
    """Traded and delivered shares per day and stock (EQ series), cached in folder."""
    os.makedirs(folder, exist_ok=True)
    frames = []
    for day in days:
        path = os.path.join(folder, f"{day:%Y%m%d}.csv")
        if not os.path.exists(path):
            r = sess.get("https://nsearchives.nseindia.com/products/content/"
                         f"sec_bhavdata_full_{day:%d%m%Y}.csv", timeout=60)
            r.raise_for_status()
            d = pd.read_csv(io.StringIO(r.text), skipinitialspace=True)
            d = d[d["SERIES"].str.strip() == "EQ"][["SYMBOL", "TTL_TRD_QNTY", "DELIV_QTY"]]
            d.to_csv(path, index=False)
            time.sleep(0.3)
        frames.append(pd.read_csv(path).assign(date=day))
    d = pd.concat(frames)
    d["DELIV_QTY"] = pd.to_numeric(d["DELIV_QTY"], errors="coerce")
    return d.dropna().set_index("SYMBOL")


def update(panel, symbols, cache_dir, path):
    """Save the stocks that well-known institutions bought, net, over the last DAYS trading days."""
    import requests
    close = panel["close"]
    days = close.index[-(DAYS + BASE):]
    recent = days[-DAYS:]
    with requests.Session() as sess:
        sess.headers.update(UA)
        d = _deals(sess, recent[0], recent[-1])
        deliv = _delivery(sess, days, cache_dir)
    turnover = (close * panel["volume"]).loc[days[:BASE]].mean()
    deal_days = d.groupby("symbol")["date"].agg(set)
    d = d[d["client"].str.contains(KNOWN) & ~d["client"].str.contains(SKIP) & d["symbol"].isin(close.columns)]
    if symbols:
        d = d[d["symbol"].isin(symbols)]
    d["value"] = d["qty"] * d["price"] * d["side"].str.strip().str.upper().map({"BUY": 1, "SELL": -1})
    items = []
    for s, g in d.groupby("symbol"):
        net = g.groupby("client")["value"].sum()
        buyers = net[net > 0].sort_values(ascending=False)
        if net.sum() <= 0 or buyers.empty:
            continue
        last = g.loc[g["client"].isin(buyers.index) & (g["value"] > 0), "date"].max()
        pct = [None, None]
        if s in deliv.index:
            x = deliv.loc[[s]]
            x = x[~x["date"].isin(deal_days[s])]      # the deals themselves would lift the figure
            for i, part in enumerate((x[x["date"].isin(recent)], x[~x["date"].isin(recent)])):
                if part["TTL_TRD_QNTY"].sum() > 0:
                    pct[i] = round(100 * part["DELIV_QTY"].sum() / part["TTL_TRD_QNTY"].sum(), 1)
        times = net.sum() / turnover[s] if turnover[s] > 0 else 0
        groups = {c.split()[0] for c in buyers.index}       # HDFC MF and HDFC Life count once
        since = 100 * (close[s].iloc[-1] / close.at[last, s] - 1)
        items.append({"symbol": s, "date": str(last.date()), "buyers": [_label(c) for c in buyers.index],
                      "net_cr": round(net.sum() / 1e7, 1),
                      "times": round(times, 1),
                      "since": round(since, 2) if pd.notna(since) else None,
                      "delivery": pct[0], "delivery_before": pct[1],
                      "strong": bool(times >= 1 and (len(groups) > 1 or None not in pct
                                                     and pct[0] >= pct[1] + 10))})
    items.sort(key=lambda x: (x["strong"], x["times"]), reverse=True)
    text = json.dumps({"first": str(recent[0].date()), "last": str(recent[-1].date()),
                       "broker_list": bool(symbols), "items": items}, indent=1, allow_nan=False)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return items
