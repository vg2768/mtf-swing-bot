"""Short company notes for the open paper trades: business, results and valuation. No rule reads them."""
import json
import os
import re
import time

import pandas as pd

from .data import UA

QUOTE = "https://www.nseindia.com/api/NextApi/apiClient/GetQuoteApi"
WIKI = "https://en.wikipedia.org"


def _num(x):
    try:
        return float(str(x).replace(",", ""))
    except ValueError:
        return None


def _get(sess, url, **params):
    r = sess.get(url, params=params, timeout=30)
    r.raise_for_status()
    time.sleep(0.4)
    return r.json()


def _quarters(rows):
    """The filed quarters, oldest first, in Rs crore. Group accounts if the latest quarter has them."""
    d = pd.DataFrame(rows)
    if d.empty:
        return None, []
    d["end"] = pd.to_datetime(d["gfrQuaterEnded"], format="%d %b %Y")
    d["filed"] = pd.to_datetime(d["gfSystym"], format="%d-%b-%Y %H:%M")
    latest = set(d.loc[d["end"] == d["end"].max(), "gfrConsolidated"])
    kind = "Consolidated" if "Consolidated" in latest else "Standalone"
    d = d[d["gfrConsolidated"] == kind].sort_values("filed").drop_duplicates("end", keep="last")
    out = []
    for x in d.sort_values("end").to_dict("records"):
        income, profit = _num(x["gfrTotalIncome"]), _num(x["gfrNetProLoss"])      # NSE gives Rs lakh
        if income is not None and profit is not None:
            out.append({"end": str(x["end"].date()), "income": round(income / 100, 1),
                        "profit": round(profit / 100, 1)})
    return kind, out[-5:]


def _plain(name):
    name = re.sub(r"\(.*?\)", " ", name.lower()).replace("&", " and ")
    name = re.sub(r"\b(limited|ltd)\b\.?", " ", re.sub(r"^\s*the\s+", "", name))
    return re.sub(r"[^a-z0-9]", "", name)


def _about(sess, company):
    """The first sentences of the company's own Wikipedia page, or None if it has no page."""
    name = re.sub(r"\s+(limited|ltd\.?)$", "", company.strip(), flags=re.I)
    found = _get(sess, WIKI + "/w/api.php", action="query", list="search", format="json", srlimit=3,
                 srsearch=name + " company India")["query"]["search"]
    for hit in found:
        page = _get(sess, WIKI + "/api/rest_v1/page/summary/" + hit["title"].replace(" ", "_").replace("/", "%2F"))
        text = page.get("extract") or ""
        # another company of the same group must never be shown instead
        if _plain(hit["title"]) == _plain(name) or _plain(text).startswith(_plain(name)):
            return {"text": " ".join(re.split(r"(?<=[a-z)][.])\s+(?=[A-Z])", text)[:2]),
                    "url": page["content_urls"]["desktop"]["page"]}
    return None


def _note(nse, wiki, symbol, old):
    q = _get(nse, QUOTE, functionName="getSymbolData", marketType="N", series="EQ",
             symbol=symbol)["equityResponse"][0]
    info, price = q["secInfo"], q["priceInfo"]
    kind, quarters = _quarters(_get(nse, QUOTE, functionName="getIntegratedFilingData", symbol=symbol))
    company, group = q["metaData"]["companyName"], (info["pdSectorInd"] or "").strip()
    pe, group_pe = _num(info["pdSymbolPe"]), _num(info["pdSectorPe"])
    if old.get("company") == company and old.get("about"):
        about = old["about"]
    else:
        try:
            about = _about(wiki, company)
        except Exception:                       # the numbers matter more than the description
            about = None
    return {"company": company, "industry": info["basicIndustry"], "about": about,
            "kind": kind, "quarters": quarters,
            "mcap_cr": round(q["tradeInfo"]["totalMarketCap"] / 1e7), "pe": pe,
            # NSE repeats the stock's own figure when it has no industry index for it
            "group": {"name": group, "pe": group_pe} if group.startswith("NIFTY") and group_pe != pe else None,
            "high": price["yearHigh"], "low": price["yearLow"], "checked": f"{pd.Timestamp.now():%Y-%m-%d}"}


def update(symbols, path):
    """Save a note for each symbol. A stock whose download fails keeps its earlier note."""
    import requests
    old = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    notes, failed = {}, []
    with requests.Session() as nse, requests.Session() as wiki:
        nse.headers.update(UA)
        wiki.headers["User-Agent"] = "paper-test-dashboard/1.0"
        for s in symbols:
            try:
                notes[s] = _note(nse, wiki, s, old.get(s, {}))
            except Exception as e:
                failed.append(f"{s} ({e})")
                if s in old:
                    notes[s] = old[s]
    text = json.dumps(notes, indent=1, allow_nan=False)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if failed:
        print("  company notes not updated: " + ", ".join(failed))
    return notes
