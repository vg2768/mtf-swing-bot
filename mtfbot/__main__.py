"""Command line:

  python -m mtfbot fetch     --source yfinance --mtf-list mtf_list.csv
  python -m mtfbot fetch     --source bhavcopy --start 2005-01-01
  python -m mtfbot backtest  --source yfinance --mtf-list mtf_list.csv
  python -m mtfbot backtest  --source bhavcopy            # survivorship-free universe
  python -m mtfbot scan      --source yfinance --mtf-list mtf_list.csv --capital 1000000
  python -m mtfbot sensitivity --source bhavcopy
  python -m mtfbot paper                                  # update both paper tests (bhavcopy data)
  python -m mtfbot dashboard                              # show them at http://localhost:8765
  python -m mtfbot backtest  --source synthetic           # offline test of the machinery
"""
import argparse
import json
import os
import sys

import pandas as pd

from . import backtest, dashboard, data, deals, filters, momentum, notes, papermtf, report, scan as scanmod, sectors, strategy, synthetic
from .config import Config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(args, cfg):
    syms = data.load_mtf_list(args.mtf_list) if args.mtf_list else None
    if args.source == "synthetic":
        return synthetic.make_panel(), None
    if args.source == "yfinance":
        if syms is None:
            sys.exit("--mtf-list is required with --source yfinance")
        cache = os.path.join(args.data_dir, "prices")
        panel = (data.download_yfinance(syms, cache, start=args.start)
                 if args.command == "fetch" or not os.path.isdir(cache)
                 else data.load_csv_folder(cache, set(syms)))
        return panel, None            # the list already is the universe
    if args.source == "bhavcopy":
        cache = os.path.join(args.data_dir, "bhav")
        if args.command == "fetch" or not os.path.isdir(cache):
            data.download_bhavcopy(cache, start=args.start)
        if args.command == "fetch":
            return None, None         # the next command loads the prices
        panel = data.load_bhavcopy(cache)
        mask = None
        # history stays survivorship-free (point-in-time liquidity universe);
        # today's broker list is applied to the live scan, or to history on request
        if syms is not None and (args.command == "scan" or args.apply_list_to_history):
            mask = pd.Series({s: s in set(syms) for s in panel["close"].columns})
        return panel, mask
    if args.source == "csv":
        panel = data.load_csv_folder(args.data_dir, set(syms) if syms else None)
        return panel, None
    sys.exit(f"unknown source {args.source}")


def cmd_backtest(args, cfg, panel, mask):
    os.makedirs(args.out, exist_ok=True)
    f = filters.load(cfg, args.data_dir, panel["close"].index[-1], args.start)
    res = backtest.run(panel, cfg, mask, start=args.bt_start, filters=f)
    full = report.metrics(res.equity, res.trades)
    ins = report.metrics(res.equity, res.trades, end=cfg.oos_start)
    oos = report.metrics(res.equity, res.trades, start=cfg.oos_start)
    res.trades.to_csv(os.path.join(args.out, "trades.csv"), index=False)
    res.daily.to_csv(os.path.join(args.out, "equity.csv"))
    report.plot_equity(res.daily, os.path.join(args.out, "equity.png"),
                       title=f"MTF swing bot ({args.source}) - equity, log scale",
                       oos_start=cfg.oos_start)
    yearly = res.equity.resample("YE").last()
    yearly = (yearly / yearly.shift(1).fillna(cfg.capital) - 1).mul(100).round(1)
    cols = ["from", "to", "CAGR_pct", "max_drawdown_pct", "sharpe", "trades", "win_rate_pct",
            "profit_factor", "avg_R", "avg_win_pct", "avg_loss_pct", "avg_hold_days"]
    lines = [f"# Backtest summary ({args.source})", "",
             report.fmt_table([{"period": "Full", **full}, {"period": "In-sample", **ins},
                               {"period": "Out-of-sample", **oos}], ["period"] + cols), "",
             f"Exit mix (full): {full.get('exit_mix')}",
             f"MTF interest paid: Rs {res.totals['interest']:,.0f}; "
             f"transaction costs: Rs {res.totals['costs']:,.0f}",
             f"Final equity: Rs {res.equity.iloc[-1]:,.0f} from Rs {cfg.capital:,.0f}",
             f"Days with entries blocked by guardrails: {(res.daily.halt != '').sum()}", "",
             "Calendar-year returns %:", "",
             report.fmt_table([{"year": d.year, "return_pct": v} for d, v in yearly.items()],
                              ["year", "return_pct"]), "",
             "Backtest results are not a promise of future returns."]
    with open(os.path.join(args.out, "backtest_summary.md"), "w") as f:
        f.write("\n".join(lines))
    with open(os.path.join(args.out, "backtest_summary.json"), "w") as f:
        json.dump({"full": full, "in_sample": ins, "out_of_sample": oos,
                   "totals": res.totals, "config": cfg.to_dict()}, f, indent=2, default=str)
    print("\n".join(lines))


def cmd_sensitivity(args, cfg, panel, mask):
    """Small grid around the defaults: if results only work at one setting, distrust them."""
    rows = []
    for stop_atr in (1.5, 2.0, 2.5):
        for look in (20, 55):
            for tgt in (0.0, 3.0):
                c2 = Config(**cfg.to_dict())
                c2.stop_atr, c2.breakout_lookback, c2.target_r = stop_atr, look, tgt
                res = backtest.run(panel, c2, mask, start=args.bt_start)
                m = report.metrics(res.equity, res.trades)
                o = report.metrics(res.equity, res.trades, start=cfg.oos_start)
                rows.append({"stop_atr": stop_atr, "breakout": look, "target_R": tgt or "none",
                             "CAGR": m.get("CAGR_pct"), "maxDD": m.get("max_drawdown_pct"),
                             "PF": m.get("profit_factor"), "trades": m.get("trades"),
                             "OOS_CAGR": o.get("CAGR_pct"), "OOS_maxDD": o.get("max_drawdown_pct")})
                print(rows[-1], flush=True)
    t = report.fmt_table(rows, list(rows[0]))
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "sensitivity.md"), "w") as f:
        f.write("# Parameter sensitivity\n\n" + t + "\n")
    print(t)


SCAN_WARNING = ("DO NOT TRADE FROM THIS LIST: these rules lost 9.5% a year in the 2006-2026 backtest "
                "(Rs 10 lakh became Rs 1.23 lakh). See CLAUDE.md.")


def cmd_scan(args, cfg, panel, mask):
    mcaps = None
    if not args.no_mcap and args.source == "yfinance":
        ind = strategy.compute(panel, cfg, mask)
        cands = list(ind["signal"].iloc[-1][ind["signal"].iloc[-1]].index)
        mcaps = data.market_caps_cr(cands)
    out = scanmod.scan(panel, cfg, mask, market_caps=mcaps,
                       open_positions=args.open_positions, equity=args.capital)
    os.makedirs(args.out, exist_ok=True)
    tag = out["date"].strftime("%Y%m%d")
    # the warning is saved in the files too, so it stays with them when they are shared
    out["signals"].assign(warning=SCAN_WARNING).to_csv(os.path.join(args.out, f"scan_{tag}.csv"), index=False)
    out["watchlist"].assign(warning=SCAN_WARNING).to_csv(os.path.join(args.out, f"watchlist_{tag}.csv"), index=False)
    print(f"\n*** {SCAN_WARNING} ***\n")
    print(f"Scan for close of {out['date'].date()}: market breadth {100 * out['breadth']:.0f}% "
          f"of liquid MTF stocks above 200-DMA -> new entries {'ALLOWED' if out['regime_ok'] else 'OFF'}")
    if len(out["signals"]):
        print(out["signals"].drop(columns=["reason"]).to_string(index=False))
        for _, r in out["signals"].iterrows():
            print(f"  {r.symbol}: {r.reason}")
    else:
        print("No stock qualifies for entry today.")
    print(f"\nTop of trending watchlist ({len(out['watchlist'])} names in uptrend + top momentum):")
    print(out["watchlist"].head(15).to_string(index=False))


def cmd_paper(args, cfg, panel, mask):
    r = papermtf.update(panel, Config(**cfg.to_dict()), args.out, args.mtf_list)
    print(f"MTF breakout paper test, {r['start']} to {r['as_of']}: Rs {r['equity']:,.0f} "
          f"from Rs {r['capital']:,.0f}; {len(r['open'])} open, {len(r['closed'])} closed")
    for p in r["pending"]:
        print(f"  paper buy at next open: {p['symbol']} (close {p['close']})")
    try:
        papermtf.save_charts(panel, r, os.path.join(args.out, "charts.json"))
    except Exception as e:                      # information too
        print(f"  trade charts not updated: {e}")
    try:
        data.download_announcements([p["symbol"] for p in r["open"]],
                                    os.path.join(args.out, "announcements.json"))
    except Exception as e:                      # only information, so never fail the update
        print(f"  announcements not updated: {e}")
    try:
        with open(os.path.join(args.out, "paper_mtf_settings.json")) as f:
            symbols = json.load(f)["symbols"]
        deals.update(panel, symbols, os.path.join(args.data_dir, "delivery"),
                     os.path.join(args.out, "deals.json"))
    except Exception as e:                      # information too
        print(f"  institutional deals not updated: {e}")
    try:
        sectors.update(panel, args.data_dir, os.path.join(args.out, "sectors.json"))
    except Exception as e:                      # information too
        print(f"  sector map not updated: {e}")
    try:
        notes.update([p["symbol"] for p in r["open"]], os.path.join(args.out, "notes.json"))
    except Exception as e:                      # information too
        print(f"  company notes not updated: {e}")
    print("\nMomentum 30 paper test:")
    path = os.path.join(args.out, "paper_momentum_picks.csv")
    log, added, eq = momentum.track(panel, os.path.join(args.data_dir, "bhav"), path, cfg)
    if eq is None:
        print(f"Nothing to record yet. The first picks use the last trading day of {momentum.FIRST}; "
              "fetch and run this again once the next month has started.")
        return
    last = log["signal_date"].max()
    if added:
        print(f"Recorded picks for: {', '.join(added)}")
    print(f"Current 30 paper picks (chosen at the close of {last}):")
    print("  " + ", ".join(log[(log.signal_date == last) & (log.group == "momentum30")]["symbol"]))
    print(f"\nPaper value of Rs {cfg.capital:,.0f}, {eq.index[0].date()} to {eq.index[-1].date()}:")
    for name, label in (("momentum30", "Momentum 30, after costs"), ("all200", "All 200 stocks, no costs"),
                        ("nifty_etf", "Nifty 50 ETF, no costs")):
        v = eq[name].iloc[-1]
        print(f"  {label:26} Rs {v:>12,.0f}  {100 * (v / cfg.capital - 1):+.1f}%")
    eq.round(2).to_csv(os.path.join(args.out, "paper_momentum_equity.csv"), index_label="date")


def _wait_for_network(seconds=300):
    """After waking from sleep, Wi-Fi can take a minute or two to reconnect."""
    import socket
    import time
    end = time.time() + seconds
    while True:
        try:
            socket.create_connection(("www.nseindia.com", 443), timeout=10).close()
            return
        except OSError:
            if time.time() > end:
                raise
            time.sleep(10)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mtfbot")
    ap.add_argument("command", choices=["fetch", "backtest", "scan", "sensitivity", "paper", "dashboard"])
    ap.add_argument("--source", default="yfinance",
                    choices=["yfinance", "bhavcopy", "csv", "synthetic"])
    ap.add_argument("--mtf-list", help="broker MTF list CSV/TXT (symbols)")
    ap.add_argument("--apply-list-to-history", action="store_true",
                    help="bhavcopy only: restrict history to today's MTF list (adds survivorship bias)")
    ap.add_argument("--data-dir", default=os.path.join(ROOT, "data"))
    ap.add_argument("--out", default=os.path.join(ROOT, "output"))
    ap.add_argument("--config", help="JSON file overriding config.py defaults")
    ap.add_argument("--start", default="2005-01-01", help="first date to download")
    ap.add_argument("--bt-start", default="2006-01-01", help="first backtest date (after warm-up)")
    ap.add_argument("--capital", type=float, default=None)
    ap.add_argument("--open-positions", type=int, default=0)
    ap.add_argument("--no-mcap", action="store_true", help="skip the live market-cap check")
    args = ap.parse_args(argv)
    if args.command == "dashboard":
        return dashboard.serve(args.out)
    if sys.platform == "win32":  # stop Windows sleeping until this command ends
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
    if args.command == "fetch":
        _wait_for_network()
    if args.command == "paper":
        args.source = "bhavcopy"
    cfg = Config.load(args.config)
    if args.capital:
        cfg.capital = args.capital
    if args.command != "backtest" and (cfg.max_per_sector or cfg.results_blackout_days or cfg.vix_caps):
        sys.exit("The risk filters work with the backtest command only.")
    panel, mask = _load(args, cfg)
    if args.command == "fetch":
        print("Fetch finished.")
        return
    print(f"Loaded {panel['close'].shape[1]} symbols, {panel['close'].shape[0]} days "
          f"({panel['close'].index[0].date()} to {panel['close'].index[-1].date()})")
    {"backtest": cmd_backtest, "sensitivity": cmd_sensitivity,
     "scan": cmd_scan, "paper": cmd_paper}[args.command](args, cfg, panel, mask)
    if args.command == "paper":                 # last, so the page has both tests' new results
        dashboard.publish(args.out, os.path.join(ROOT, "docs"))


if __name__ == "__main__":
    main()
