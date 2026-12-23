# MTF swing bot

Signals and paper trading only. It places no orders and connects to no broker.
Backtest results are not a promise of future returns.

## Rules in plain words

**Universe.** NSE EQ stocks that are MTF-approved at your broker (today's scan), price at
least Rs 50, 20-day median traded value at least Rs 5 crore, at least 250 days of history,
and market cap at least Rs 500 crore (checked in the live scan through yfinance).

**Market filter.** New entries only when at least 50% of liquid stocks are above their
200-day average. Below that, the bot only manages open trades.

**Entry (all four on the same day, buy at the next open).**
1. Trend: close above the 50-DMA, 50-DMA above the 200-DMA, and the 200-DMA rising.
2. Strength: 6-month return in the top 20% of the universe.
3. Trigger: close above the previous 20-day high on at least 1.5x the 50-day average volume.
4. Not chasing: close no more than 3 ATR above the 20-DMA, and the stop no more than 8% away.
   The fill is skipped if the next open gaps more than 3% above the signal close.
When more stocks qualify than there are free slots, the strongest 6-month performers go first.

**Exits.**
- Initial stop-loss: entry minus 2 x ATR(14).
- Breakeven: once the close is 1R above entry, the stop moves up to entry.
- Trailing stop: highest high since entry minus 3 x ATR, never lowered.
- Target: entry plus 3R.
- Time stop: sold at the close on the 30th calendar day (your 30-day MTF rule).
- A stop that is gapped through fills at the open, not at the stop price.

**Sizing and guardrails.**
- Risk per trade: 1.5% of equity (shares = 1.5% of equity / (entry - stop)).
- At most 6 open positions; one position at most 50% of equity.
- Total position value capped at 2x equity, so MTF borrowing is at most 1x equity.
- No new entries the day after a 3% portfolio loss, for the rest of a month that is down 6%,
  and for 20 trading days after a 15% drawdown from peak.
- 10 trading days before re-entering a stock that was stopped out.

**Costs in the backtest.** 0.1% slippage each side, brokerage (0.3% or Rs 20), STT 0.1% each
side, exchange and SEBI fees, stamp duty, 18% GST, DP charge on sells, MTF pledge charge on buys,
and 18% a year MTF interest charged daily on the borrowed amount. Change any of these in
`mtfbot/config.py` or a JSON file passed with `--config`.

## Not built in (check by hand before entering)

- Results dates and other events: free price data does not carry them. Check the results
  calendar and skip a stock that reports in the next 7 days.
- Sector limits: no sector data in the free sources.

## Survivorship bias

Applying today's MTF list to 20 years of history only keeps the companies that survived and
did well, so it flatters results. The `bhavcopy` source avoids this: it uses every NSE EQ
stock that traded each day (including later-delisted ones), and the point-in-time liquidity
filter stands in for MTF eligibility (MTF needs Group I stocks, which is a liquidity test).
Your broker's list is applied only to today's scan. The `yfinance` source is faster but uses
today's list, so treat its numbers as optimistic.

## How to run (on your own computer)

Needs Python 3.10 or newer.

```
cd mtf-swing-bot
pip install -r requirements.txt
```

Get your MTF list: download the MTF-approved securities CSV from your broker (HDFC Securities
or Zerodha) and save it as `mtf_list.csv` in this folder. Any CSV with a Symbol column works.

Survivorship-free 20-year backtest (downloads about 5,500 NSE bhavcopy files once, roughly 40 minutes):

```
python -m mtfbot fetch --source bhavcopy --start 2005-01-01
python -m mtfbot backtest --source bhavcopy
python -m mtfbot sensitivity --source bhavcopy
```

Quicker backtest on today's MTF list (optimistic, see above):

```
python -m mtfbot fetch --source yfinance --mtf-list mtf_list.csv
python -m mtfbot backtest --source yfinance --mtf-list mtf_list.csv
```

Daily scan after the close (refresh data first, then scan):

```
python -m mtfbot fetch --source bhavcopy
python -m mtfbot scan --source bhavcopy --mtf-list mtf_list.csv --capital 1000000 --open-positions 0
```

Outputs land in `output/`: `backtest_summary.md`, `equity.png`, `trades.csv`, `equity.csv`,
`sensitivity.md`, `scan_YYYYMMDD.csv` and `watchlist_YYYYMMDD.csv`.

Momentum paper tracking (no real orders; twice a year, 30 stocks, no borrowing). Run it in early
January and early July to record the new picks, and any time to see how they are doing:

```
python -m mtfbot fetch --source bhavcopy
python -m mtfbot paper
```

Picks are saved once in `output/paper_momentum_picks.csv` and never recomputed, so keep that file.

MTF breakout paper test (no real orders). `paper` also trades the daily scan's picks on paper, from
the day it was first run. Update it on trading evenings, and view both tests in a browser:

```
python -m mtfbot fetch --source bhavcopy
python -m mtfbot paper
python -m mtfbot dashboard
```

The dashboard is at http://localhost:8765 while its window stays open. The start date and stock list
are fixed in `output/paper_mtf_settings.json` by the first run; `--mtf-list` only counts on that run.
Its Sectors tab shows how the typical stock in each NSE sector moved against the Nifty 50 ETF; no rule uses it.
Open a trade for its price chart and a company note (NSE filings and Wikipedia); no rule uses those either.

Offline self-test with made-up prices (checks the machinery, says nothing about returns):

```
python -m mtfbot backtest --source synthetic
python tests/check_engine.py
```
