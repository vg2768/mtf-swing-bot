"""How each NSE sector has moved against the Nifty 50 ETF. Information only; no rule reads it."""
import json

import pandas as pd

from .filters import sector_labels
from .momentum import NIFTY

PERIODS = (1, 5, 21, 63)      # trading days: a day, a week, a month, three months
SMALL = 4                     # sectors with fewer stocks than this are grouped as "Other"


def update(panel, cache_dir, path):
    """Save each sector's median stock move, and its stocks' moves, over each period."""
    close = panel["close"]
    move = pd.DataFrame({n: 100 * (close.iloc[-1] / close.iloc[-1 - n] - 1) for n in PERIODS})
    labels = pd.Series(sector_labels(cache_dir))
    labels = labels[labels.index.isin(move.index[move[1].notna()])]      # traded on the last two days
    count = labels.value_counts()
    labels = labels.where(labels.map(count) >= SMALL, "Other")
    nifty = move.loc[NIFTY]
    tidy = lambda row: [None if pd.isna(x) else round(float(x), 2) for x in row]
    items = []
    for name, symbols in labels.groupby(labels).groups.items():
        m = move.loc[symbols]
        items.append({"name": name, "move": tidy(m.median()), "beat": [int(x) for x in (m > nifty).sum()],
                      "of": [int(x) for x in m.notna().sum()],
                      "stocks": [[s, *tidy(row)] for s, row in zip(m.index, m.values)]})
    text = json.dumps({"last": str(close.index[-1].date()), "nifty": tidy(nifty),
                       "from": [str(close.index[-1 - n].date()) for n in PERIODS], "items": items},
                      allow_nan=False)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return items
