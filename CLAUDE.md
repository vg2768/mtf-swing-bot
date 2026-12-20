# Notes for anyone (human or AI) working on this bot

Signals and paper trading only. Do not connect it to a broker or place orders.

## Findings so far (data 2005-01-03 to 2026-12-15)

- **Breakout/MTF rules (`backtest`, `scan`): they lose money.** Rs 10 lakh became Rs 1.23 lakh
  (-9.5% a year, 90.6% drawdown). With zero costs and interest they made only about 1.1% a year.
  Tested one by one on 2006-2016, only "all rules + market filter" passed (t = 2.1), and it failed
  its single check on 2017 onwards (+0.40% per trade, t = 1.1). Do not use `scan` to choose trades.
  Those per-trade figures are before costs and measured against the average liquid stock over a
  fixed 20-day hold, so they cannot be compared directly with the backtest's -0.08R. A round trip
  costs about 0.45% on a Rs 3 lakh position, 0.5% on Rs 1 lakh and 0.7% on Rs 30,000, plus MTF
  interest. With 11 rule sets tried, one pass at t = 2.1 could easily have been chance.
- **Momentum 30 (`paper`, `mtfbot/momentum.py`): promising but unproven.** 13.1% a year after costs
  against 11.2% for all 200 stocks, but t = 0.5 where 2 was required, it lagged in 2006-2016, and
  it fell 78% around 2008. Results depend heavily on the rebalance months. Paper only, no borrowing.

## What the momentum forward test can and cannot show

- It cannot realistically prove an edge. At the full-period rate (t = 0.5 after about 20 years),
  t = 2 would need about 16 times as much data. Even at the better 2017+ rate it needs over 10 years.
- It does not test real fills or costs: `paper` uses the same assumed fills and charges as the
  backtest. Checking those needs actual quotes or contract notes.
- It does show whether the process works on new data, with picks fixed before the outcome is known.
- Pass mark (agreed December 2026), January 2027 to January 2028 (3 rebalances): all 30 picks recorded each time
  within 10 days of month-end, the picks file never altered, and every `CHECK:` line explained.
  Passing means the process works. It is not evidence for using real money.

## Risk filters for the breakout rules (written 20 December 2026, before any test)

Three optional filters, all off by default: at most 2 positions per sector; no entry when board-meeting
results are due in the next 5 weekdays; total exposure cap cut from 2x to 1.5x when India VIX closes
above 20 and to 1x above 25. The settings were chosen in advance. Test these values only, once.

- **Useful** means that in both 2006-2016 and 2017 onwards the maximum drawdown is at least 5 points
  smaller than without the filter and the average R per trade is no more than 0.01 lower. Trading
  less makes any losing system lose less, so a smaller loss alone does not count.
- **Good enough for real money** would also need a positive return after costs above the Nifty 50
  ETF's, and an average R above zero with t of at least 2, in both periods.

**Result (20 December 2026, data to 18 December): none passed. Keep them off.** Return a year,
maximum drawdown and average R, after costs:

| Filter | 2006-2016 | 2017 onwards | Useful? |
|---|---|---|---|
| None | -8.6%, 70.9%, -0.128 | -10.6%, 74.0%, -0.080 | |
| Sector limit | -7.3%, 67.5%, -0.100 | -8.5%, 64.5%, -0.057 | No (3.4 points in 2006-2016) |
| Results blackout | -9.5%, 74.0%, -0.149 | -1.0%, 51.4%, +0.026 | No (worse in 2006-2016) |
| VIX cap | -8.7%, 71.2%, -0.134 | -8.2%, 66.3%, -0.059 | No (no help in 2006-2016) |
| All three | -7.7%, 67.6%, -0.114 | -2.4%, 56.3%, +0.007 | No (3.3 points in 2006-2016) |
| Nifty 50 ETF | +10.2%, 59.7% | +13.5%, 36.3% | |

- The results blackout's better figures from 2017 are not evidence of an edge (t = 0.5).
- It only blocks entries. A trade already open is still held through results.
- Sector labels are today's and cover about 70-75% of past trades; the rest are not limited.
- Most 2006 results meetings have no announcement date, and India VIX starts in March 2008.
- Broker haircut increases have no history to test, so they are not modelled.
- To repeat: `backtest --source bhavcopy --config FILE --out FOLDER`, where FILE holds, for example,
  `{"max_per_sector": 2, "results_blackout_days": 5, "vix_caps": [[20, 1.5], [25, 1.0]]}`.

## MTF breakout paper test (started 15 December 2026)

`paper` also trades the scan's picks on paper with the unchanged backtest rules, costs and interest.
It shows how those rules behave on new days. The backtest already says they lose, so a good run of
weeks or months is not a reason to use real money. Do not restart it or change its rules or
`output/paper_mtf_settings.json` because of the results. It is limited to
Zerodha's MTF-approved list as downloaded on 15 December 2026 (`mtf_list.csv`, 1,436 securities). It
was restarted once that evening to add the list, before any new prices existed.

## Rules

- Never edit, delete or regenerate `output/paper_momentum_picks.csv`. It is the forward-test record.
  Commit it after each January and July run.
- Do not change the momentum rules or rebalance months during the forward test.
- Do not tune settings until the past looks good. The data from 2017 onwards has already been looked
  at, so it is no longer a clean test. Write down the rules and pass mark before testing a new idea.
- Only one person or assistant edits the files at a time; another can review.

## Data traps

- NSE's bhavcopy PREVCLOSE is not adjusted on split and bonus dates. Prices are adjusted in
  `mtfbot/data.py` from NSE's corporate-actions records; gaps in those are listed in `_MISSING`.
- A `CHECK:` line from `paper` means a move of more than about 40% down or 60% up in one day. Find
  out whether it was real before adding anything to `_MISSING`; many such moves are genuine.
- The breakout backtest's universe is not the historical MTF list. It is every NSE EQ-series
  security, including later-delisted ones, with a 20-day median traded value of at least Rs 5 crore,
  a price of at least Rs 50 and 250 days of history. A few ETFs get in (2 of 1,035 trades).
- That Rs 5 crore floor is not adjusted for inflation or market growth: about 120 securities
  qualified in 2006 and 870 in 2026. This probably helps explain why trades rose from 36 a year
  (2006-2016) to 64 (2017 onwards).
- The minimum-price rule uses `raw_close` (the price actually quoted), not the adjusted price.

## Commands

    python -m mtfbot fetch --source bhavcopy      # refresh data
    python -m mtfbot paper                        # update both paper tests
    python -m mtfbot dashboard                    # view them at http://localhost:8765
    python -m mtfbot backtest --source bhavcopy
    python tests/check_engine.py                  # offline self-test
