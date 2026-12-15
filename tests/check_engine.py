import sys; import os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np, pandas as pd
from mtfbot import synthetic, backtest, data
from mtfbot.config import Config
cfg=Config(); p=synthetic.make_panel()
full=backtest.run(p,cfg,start='2006-01-01')
cut=pd.Timestamp('2015-06-30')
pc={k:v[v.index<=cut] for k,v in p.items()}
part=backtest.run(pc,cfg,start='2006-01-01')
a=full.trades[full.trades.exit_date<cut].reset_index(drop=True)
b=part.trades[part.trades.exit_date<cut].reset_index(drop=True)
print('lookahead test identical trades:', a.equals(b), len(a), len(b))
d=full.daily
print('max positions', d.positions.max(), '| max gross/equity', round((d.gross/d.equity).max(),2))
t=full.trades
print('R min/median/max', t.r_multiple.min(), t.r_multiple.median(), t.r_multiple.max())
print('stops worse than -1.3R:', (t.r_multiple<-1.3).sum(), 'of', (t.reason=='stop').sum())
print('max hold days', t.hold_days.max())
# interest recompute
dd=d.copy(); days=dd.index.to_series().diff().dt.days
est=(dd.borrowed.shift(1)*0.18/365*days).sum()
print('interest reported',round(full.totals['interest']),'approx recompute',round(est))
# bhavcopy adjustment test
import tempfile,os
tmp=tempfile.mkdtemp()
rows=[('2020-01-01',100,100),('2020-01-02',102,100),('2020-01-03',52,102),('2020-01-06',53,52)]
for dt,cl,pcv in rows:
    pd.DataFrame([{'symbol':'ABC','open':cl,'high':cl,'low':cl,'close':cl,'prevclose':pcv,'volume':1000,'date':dt}]).to_csv(os.path.join(tmp,dt.replace('-','')+'.csv'),index=False)
open(os.path.join(tmp,'corp_actions.json'),'w').write('{"q":[["ABC","03-Jan-2020","Bonus 1:1"]]}')
bp=data.load_bhavcopy(tmp); print('split-adjusted closes', bp['close']['ABC'].round(2).tolist(), 'vol', bp['volume']['ABC'].tolist())
