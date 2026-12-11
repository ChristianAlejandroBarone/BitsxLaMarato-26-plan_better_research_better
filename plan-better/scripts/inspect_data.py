"""Carrega les dades de Sant Pau i mostra què s'ha llegit, amb comprovacions de coherència.
Ús (des de l'arrel del projecte): python scripts/inspect_data.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from planbetter.timeutil import fmt_date, fmt_dt, fmt_hm
from planbetter.world import load_world

w = load_world(ROOT)
problems = []

print("== PROTOCOLS")
for p in w.protocols.values():
    print(f"{p.id} v{p.version}: {len(p.visits)} visites, {len(p.activities)} activitats")
    for v in p.visits:
        row = p.soa[v.id]
        print(f"  {v.id:<3} {v.nom if hasattr(v, 'nom') else v.name:<12} D0{v.dmin:+d}..D0{v.dmax:+d}   "
              f"X: {' '.join(a for a, f in row.items() if f == 'X')}   O: {' '.join(a for a, f in row.items() if f == 'O') or '-'}")
    print("  Activitats:")
    for a in p.activities.values():
        rep = f", informe +{a.report[0]}d {a.report[1] // 60:02d}:{a.report[1] % 60:02d}" if a.report else ""
        rest = f", descans {a.rest_after} min" if a.rest_after else ""
        print(f"    {a.id} {a.name:<45} {a.dur:>3} min  {'+'.join(a.groups):<12} edifici {a.building}{rest}{rep}")
        for g in a.groups:
            if g not in w.groups:
                problems.append(f"{a.id}: el grup {g} no existeix a recursos.csv")

print("\n== RECURSOS")
for g, rids in w.groups.items():
    print(f"  {g:<9} " + ", ".join(f"{r} ({w.resources[r].building})" for r in rids))

print("\n== CALENDARI")
nfree = sum(len(v) for r in w.cal.free.values() for v in r.values())
days = sorted({d for r in w.cal.free.values() for d in r})
print(f"  {len(w.cal.free)} recursos amb franges; {nfree} franges lliures (FREE + RESERVED); "
      f"del {fmt_date(days[0] * 1440)} al {fmt_date(days[-1] * 1440)}")
print(f"  Tancaments: {', '.join(fmt_date(d * 1440) for d in sorted(w.closures))}")
print(f"  Punt de partida: {fmt_dt(w.plan_start)}   Marge per recurs: {w.buffer} min   "
      f"Trasllat: {w.transfer_same} min (mateix edifici) / {w.transfer_diff} min (A/B)")

print("\n== PARTICIPANTS")
print("  id    D0 preferit  rang D0                  màx/dia  acompanyant  tau   disponibilitat (ISO 1=dl)")
for pid, p in w.participants.items():
    proto = w.protocols.get(p.study)
    if proto is None:
        problems.append(f"{pid}: l'estudi {p.study} no té protocol")
        continue
    tau = "A07" if "A07" in proto.acts_in_visit("S", p) else "-"
    av = " ".join(f"{wd}:{fmt_hm(v[0][0])}-{fmt_hm(v[0][1])}" for wd, v in sorted(w.avail.get(pid, {}).items()))
    print(f"  {pid}  {fmt_date(p.d0_pref * 1440)}   {fmt_date(p.d0_min * 1440)}..{fmt_date(p.d0_max * 1440)}   "
          f"{p.max_daily:>4}     {'sí' if p.companion else 'no':<10}   {tau:<4}  {av}")
    if not w.avail.get(pid):
        problems.append(f"{pid}: sense disponibilitat")

print("\n== CITES INICIALS")
for a in w.appts.values():
    print(f"  {a.id} {a.pid} {a.visit}/{a.act} {fmt_dt(a.start)}-{fmt_hm(a.end)} {a.res} {a.status}")
    for rid in a.res:
        # la reserva ha d'estar dins una franja RESERVED/FREE i incloure el marge posterior
        ok = any(s <= a.start and a.end + w.buffer <= e for s, e in w.cal.free[rid].get(a.day, []))
        if not ok:
            problems.append(f"{a.id}: {rid} no té calendari que cobreixi la cita + {w.buffer} min")

print(f"\n== INCIDÈNCIES: {', '.join(r['scenario_id'] + ' ' + r['type'] for r in w.incidents)}")
print(f"== REGISTRE CLÍNIC DEMO: {len(w.clinical)} files")

print("\n== COMPROVACIONS")
if problems:
    for p in problems:
        print("  PROBLEMA:", p)
else:
    print("  Cap problema de coherència entre fitxers.")
