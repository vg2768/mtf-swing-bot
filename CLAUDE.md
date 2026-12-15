# Notes for anyone (human or AI) working on this bot

Signals and paper trading only. Do not connect it to a broker or place orders.

## Findings so far (data 2005-01-03 to 2026-12-15)

- **Breakout/MTF rules (`backtest`, `scan`): they lose money.** Rs 10 lakh became Rs 1.23 lakh
  (-9.5% a year, 90.6% drawdown). With zero costs and interest they made only about 1.1% a year.
  Tested one by one on 2006-2016, only "all rules + market filter" passed (t = 2.1), and it failed
  its single check on 2017 onwards (+0.40% per trade, t = 1.1). Do not use `scan` to choose trades.
- **Momentum 30 (`paper`, `mtfbot/momentum.py`): promising but unproven.** 13.1% a year after costs
  against 11.2% for all 200 stocks, but t = 0.5 where 2 was required, it lagged in 2006-2016, and
  it fell 78% around 2008. Results depend heavily on the rebalance months. Paper only, no borrowing.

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
- The minimum-price rule uses `raw_close` (the price actually quoted), not the adjusted price.

## Commands

    python -m mtfbot fetch --source bhavcopy      # refresh data
    python -m mtfbot paper                        # record and value paper picks
    python -m mtfbot backtest --source bhavcopy
    python tests/check_engine.py                  # offline self-test
