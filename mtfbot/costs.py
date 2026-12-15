"""Transaction costs for MTF delivery trades. Slippage is applied to fill prices
in the backtest; this module returns the fixed charges in rupees."""


def _brokerage(value, c):
    return min(value * c.brokerage_pct, c.brokerage_cap)


def buy_charges(value, c):
    brok = _brokerage(value, c)
    exch = value * c.exchange_pct
    sebi = value * c.sebi_pct
    return (brok + value * c.stt_pct + exch + sebi + value * c.stamp_pct
            + c.gst_pct * (brok + exch + sebi) + c.pledge_charge)


def sell_charges(value, c):
    brok = _brokerage(value, c)
    exch = value * c.exchange_pct
    sebi = value * c.sebi_pct
    return (brok + value * c.stt_pct + exch + sebi
            + c.gst_pct * (brok + exch + sebi) + c.dp_charge)
