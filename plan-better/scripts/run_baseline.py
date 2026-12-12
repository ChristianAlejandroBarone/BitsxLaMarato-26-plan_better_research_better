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
v = validate_all(w, complete=True)
print("Violacions:", len(v))
for x in v[:20]:
    print("  ", x.rule, x.msg)

# Exporta el pla (es pot obrir amb Excel)
import csv
from planbetter.timeutil import fmt_hm
os.makedirs(os.path.join(ROOT, "output"), exist_ok=True)
path = os.path.join(ROOT, "output", f"pla_base_{strategy}.csv")
with open(path, "w", newline="", encoding="utf-8-sig") as f:
    wr = csv.writer(f)
    wr.writerow(["appointment_id", "participant_id", "visit_id", "activity_id", "data", "inici", "fi", "resource_ids", "status"])
    for a in sorted(w.appts.values(), key=lambda x: (x.pid, x.start)):
        wr.writerow([a.id, a.pid, a.visit, a.act, fmt_date(a.start), fmt_hm(a.start), fmt_hm(a.end), ";".join(a.res), a.status])
print("Pla exportat a", path)
