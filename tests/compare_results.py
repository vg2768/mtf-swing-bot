"""Compare two folders of paper results: python tests/compare_results.py output cloud"""
import json
import os
import sys

a, b = sys.argv[1:3]
x, y = (json.load(open(os.path.join(d, "paper_mtf.json"))) for d in (a, b))
print(f"{a}: up to {x['as_of']}, Rs {x['equity']:,.2f}. {b}: up to {y['as_of']}, Rs {y['equity']:,.2f}.\n")
if x["as_of"] != y["as_of"]:
    print("NOT COMPARED: the two have different last dates, so one of the updates has not run.")
    sys.exit()
bad = [k for k in x.keys() | y.keys() if x.get(k) != y.get(k)]
for k in bad:
    print(f"- {k}: {x.get(k)} / {y.get(k)}")
p, q = (os.path.join(d, "paper_momentum_picks.csv") for d in (a, b))
if os.path.exists(p) != os.path.exists(q) or os.path.exists(p) and open(p).read() != open(q).read():
    bad.append("picks")
    print("- the momentum picks differ")
print("DIFFERENT" if bad else "SAME: every figure matches.")
sys.exit(bool(bad))
