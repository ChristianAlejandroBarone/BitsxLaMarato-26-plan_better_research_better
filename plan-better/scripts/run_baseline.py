"""Genera el pla base de NEURO-RUTA 02 i el valida. Ús: python scripts/run_baseline.py [earliest|compact]"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from planbetter.planner import plan_all
from planbetter.timeutil import fmt_date
from planbetter.validator import validate_all
from planbetter.world import load_world

strategy = sys.argv[1] if len(sys.argv) > 1 else "compact"
w = load_world(ROOT)
t = time.time()
res = plan_all(w, strategy, "pref")
print(f"Planificació {strategy}: {time.time() - t:.1f} s")
for pid, r in res.items():
    if r.ok:
        n = len(w.active(pid))
        days = len({a.day for a in w.active(pid)})
        last = max(a.end for a in w.active(pid))
        print(f"  {pid}: OK  D0={fmt_date(r.d0 * 1440)}  cites={n}  dies={days}  final={fmt_date(last)}")
    else:
        print("  ", r.failure.text())
v = validate_all(w, complete=False)
print("Violacions:", len(v))
for x in v[:20]:
    print("  ", x.rule, x.msg)
