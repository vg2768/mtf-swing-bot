"""Synthetic price panel for testing the machinery offline.
Numbers from this data say NOTHING about real-market performance."""
import numpy as np
import pandas as pd


def make_panel(n_symbols=200, start="2005-01-03", end="2026-12-14", seed=7):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, end)
    T = len(dates)
    # market: two-state regime with persistent drift
    state = np.zeros(T, dtype=int)
    for t in range(1, T):
        stay = 0.995 if state[t - 1] == 0 else 0.985
        state[t] = state[t - 1] if rng.random() < stay else 1 - state[t - 1]
    mkt = np.where(state == 0, 0.0006, -0.0010) + rng.normal(0, 0.011, T)
    syms = [f"SYN{k:03d}" for k in range(n_symbols)]
    data = {f: np.full((T, n_symbols), np.nan) for f in ("open", "high", "low", "close", "volume")}
    for k in range(n_symbols):
        beta = rng.uniform(0.6, 1.4)
        drift = np.zeros(T)
        for t in range(1, T):        # slowly varying stock-specific trend
            drift[t] = 0.995 * drift[t - 1] + rng.normal(0, 0.00012)
        r = beta * mkt + drift + rng.normal(0, 0.018, T)
        close = rng.uniform(80, 1500) * np.exp(np.cumsum(r))
        prev = np.concatenate([[close[0]], close[:-1]])
        op = prev * np.exp(rng.normal(0, 0.006, T))
        hi = np.maximum(op, close) * np.exp(np.abs(rng.normal(0, 0.009, T)))
        lo = np.minimum(op, close) * np.exp(-np.abs(rng.normal(0, 0.009, T)))
        vol = rng.lognormal(12.5, 0.5, T) * (1 + 25 * np.abs(r))
        a, b = 0, T
        if rng.random() < 0.3:
            a = rng.integers(0, T // 2)            # listed later
        if rng.random() < 0.15:
            b = rng.integers(T // 2, T)            # delisted
        for f, arr in zip(("open", "high", "low", "close", "volume"), (op, hi, lo, close, vol)):
            data[f][a:b, k] = arr[a:b]
    return {f: pd.DataFrame(v, index=dates, columns=syms) for f, v in data.items()}
