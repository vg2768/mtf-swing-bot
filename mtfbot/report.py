"""Performance metrics and the equity-curve chart."""
import numpy as np
import pandas as pd


def metrics(equity, trades, start=None, end=None):
    eq = equity.copy()
    if start:
        eq = eq[eq.index >= pd.Timestamp(start)]
    if end:
        eq = eq[eq.index < pd.Timestamp(end)]
    tr = trades
    if len(tr):
        if start:
            tr = tr[tr["entry_date"] >= pd.Timestamp(start)]
        if end:
            tr = tr[tr["entry_date"] < pd.Timestamp(end)]
    if len(eq) < 2:
        return {}
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1 if years > 0 else np.nan
    dd = eq / eq.cummax() - 1
    rets = eq.pct_change().dropna()
    sharpe = rets.mean() / rets.std() * np.sqrt(252) if rets.std() > 0 else np.nan
    out = {"from": eq.index[0].date().isoformat(), "to": eq.index[-1].date().isoformat(),
           "years": round(years, 1), "CAGR_pct": round(100 * cagr, 1),
           "max_drawdown_pct": round(100 * dd.min(), 1), "sharpe": round(sharpe, 2),
           "trades": int(len(tr))}
    if len(tr):
        wins, losses = tr[tr.pnl > 0], tr[tr.pnl <= 0]
        pf = wins.pnl.sum() / -losses.pnl.sum() if len(losses) and losses.pnl.sum() < 0 else np.inf
        out.update({
            "win_rate_pct": round(100 * len(wins) / len(tr), 1),
            "profit_factor": round(pf, 2),
            "avg_R": round(tr.r_multiple.mean(), 2),
            "avg_win_pct": round(wins.ret_pct.mean(), 1) if len(wins) else 0,
            "avg_loss_pct": round(losses.ret_pct.mean(), 1) if len(losses) else 0,
            "avg_hold_days": round(tr.hold_days.mean(), 1),
            "trades_per_year": round(len(tr) / years, 1) if years > 0 else np.nan,
            "exit_mix": tr.reason.value_counts().to_dict(),
        })
    return out


def plot_equity(daily, path, title="MTF swing bot - equity curve", oos_start=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    eq = daily["equity"]
    dd = eq / eq.cummax() - 1
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 6), sharex=True,
                                 gridspec_kw={"height_ratios": [3, 1]})
    a1.plot(eq.index, eq / 1e5, color="#2a6fdb", lw=1.4)
    a1.set_ylabel("Equity (Rs lakh)")
    a1.set_yscale("log")
    a1.set_title(title)
    a1.grid(alpha=0.25)
    a2.fill_between(dd.index, 100 * dd, 0, color="#d9534f", alpha=0.5, lw=0)
    a2.set_ylabel("Drawdown %")
    a2.grid(alpha=0.25)
    if oos_start:
        for a in (a1, a2):
            a.axvline(pd.Timestamp(oos_start), color="#555", ls="--", lw=1)
        a1.text(pd.Timestamp(oos_start), a1.get_ylim()[1], "  out-of-sample →",
                va="top", fontsize=9, color="#555")
    for a in (a1, a2):
        for s in ("top", "right"):
            a.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def fmt_table(rows, cols):
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    return "\n".join(lines)
