"""Executa els escenaris d'incidència E01-E06 sobre el pla base i mostra alternatives i alertes.
Ús: python scripts/run_scenarios.py [E01 E03 ...]
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from planbetter.incidents import prepare_base, run_scenario, snapshot
from planbetter.planner import plan_all
from planbetter.world import load_world

wanted = set(sys.argv[1:])
w = load_world(ROOT)
plan_all(w, "compact", "pref")
base = prepare_base(w)
snap = snapshot(base)

out = {}
for sc in w.incidents:
    if wanted and sc["scenario_id"] not in wanted:
        continue
    r = run_scenario(base, sc)
    out[sc["scenario_id"]] = r.to_dict()
    print("=" * 100)
    print(f"{sc['scenario_id']}  {sc['type']}  {sc['target_id']}  (a les {sc['trigger_at']})")
    print("  ", sc["accio"])
    for n in r.notes:
        print("   efecte:", n)
    print(f"   Cites afectades: {len(r.affected)} de {len(r.affected_pids)} participant(s): {', '.join(r.affected_pids)}")
    for a in r.affected[:6]:
        print(f"     - {a['id']} {a['pid']} {a['visit']}/{a['act']} {a['start']}  ({a['reasons'][0][:90]})")
    if len(r.affected) > 6:
        print(f"     ... i {len(r.affected) - 6} més")
    for alt in r.alternatives:
        m = alt.metrics
        state = "VIABLE" if alt.feasible else "NO VIABLE"
        print(f"\n   [{state}] {' / '.join(alt.labels)}")
        print(f"      canvis: {m['appointments_changed']} (confirmades afectades: {m['confirmed_affected']}), "
              f"altres participants afectats: {m['other_participants_changed']}, retard màx.: {m['max_delay_days']} dies")
        print(f"      dies presencials {m['days_before']} -> {m['days_after']}, esperes {m['wait_min_before']} -> {m['wait_min_after']} min, "
              f"desplaçament D0: {m['d0_shift_days']}, final: {m['last_date']}")
        for c in alt.changes[:5]:
            old = f"{c['old']['start']} {c['old']['res']}" if c["old"] else "-"
            new = f"{c['new']['start']} {c['new']['res']}" if c["new"] else "SENSE SOLUCIÓ"
            print(f"        {c['kind']:<13} {c['pid']} {c['visit']}/{c['act']}: {old}  ->  {new}")
        if len(alt.changes) > 5:
            print(f"        ... i {len(alt.changes) - 5} canvis més")
        for pid, f in list(alt.failures.items())[:3]:
            print("      MOTIU:", f.text())
    if r.capacity_alert:
        print("\n   ALERTA DE CAPACITAT:", r.capacity_alert["message"])
    assert snapshot(base) == snap, "El pla base no s'ha de modificar mai"

print("\nPla base intacte després de tots els escenaris:", snapshot(base) == snap)
os.makedirs(os.path.join(ROOT, "output"), exist_ok=True)
with open(os.path.join(ROOT, "output", "escenaris.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print("Resultats guardats a output/escenaris.json")
