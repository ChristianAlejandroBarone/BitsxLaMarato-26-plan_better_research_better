"""Incidències: cancel·lacions, bloquejos de recursos, retards d'informes i límits de disponibilitat.

Flux (R10, R11): s'aplica la incidència a una CÒPIA del món, es detecten les cites afectades, es calculen
2-3 alternatives per als participants afectats (els altres queden fixos com a restricció dura) i es mostra
l'impacte. Res no s'aplica al món real fins que coordinació confirma una alternativa (apply_alternative).
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Tuple

from .intervals import intersect, union
from .models import Appointment
from .planner import Failure, plan_participant
from .timeutil import DAY, abs_dt, d2o, fmt_date, fmt_dt, fmt_hm, hm2m, iso_to_abs, o2d
from .validator import validate_all, validate_participant
from .world import World

WEEKDAYS_CA = {"dilluns": 1, "dimarts": 2, "dimecres": 3, "dijous": 4, "divendres": 5, "dissabte": 6, "diumenge": 7}

ALT_DEFS = [
    # clau, nom, estratègia de franges, nivell inicial d'alliberament, ordre de D0 si el D0 queda lliure
    ("min_changes", "Menys canvis", "earliest", 0, "pref"),
    ("first_date", "Primera data possible", "earliest", 1, "earliest"),
    ("fewer_days", "Menys dies i esperes", "compact", 2, "pref"),
]


# ---------------------------------------------------------------------------
# Preparació del món base
# ---------------------------------------------------------------------------
def prepare_base(world: World) -> World:
    """Pla base validat per coordinació: totes les cites proposades passen a confirmades."""
    w = world.copy()
    for a in w.appts.values():
        if a.status == "PROPOSED":
            a.status = "CONFIRMED"
    return w


def snapshot(world: World) -> tuple:
    return tuple(sorted((a.id, a.pid, a.visit, a.act, a.start, a.end, a.res, a.status) for a in world.appts.values()))


# ---------------------------------------------------------------------------
# Aplicació de l'efecte de la incidència
# ---------------------------------------------------------------------------
def apply_effect(w: World, sc: dict) -> Tuple[List[str], List[str]]:
    """Retorna (cites cancel·lades explícitament, descripcions de l'efecte)."""
    t = sc["type"]
    cancelled: List[str] = []
    notes: List[str] = []
    ref = (sc.get("reference") or "").strip()
    if t == "BLOCK_RESOURCE":
        d = date.fromisoformat(sc["data_o_periode"])
        s, e = abs_dt(d, sc["inici"]), abs_dt(d, sc["fi"])
        w.cal.add_block(sc["target_id"], s, e)
        notes.append(f"{sc['target_id']} fora de servei el {d.isoformat()} de {sc['inici']} a {sc['fi']}")
        if ref and ref in w.appts and w.appts[ref].status != "CANCELLED":
            w.cancel(ref, "Cancel·lada per incidència")
            cancelled.append(ref)
            notes.append(f"S'anul·la {ref} i s'alliberen les seves reserves")
    elif t == "CANCEL_APPOINTMENT":
        if ref in w.appts and w.appts[ref].status != "CANCELLED":
            w.cancel(ref, "Cancel·lada pel participant")
            cancelled.append(ref)
            notes.append(f"{sc['target_id']} cancel·la {ref}")
    elif t == "RESULT_DELAY":
        pid, act = sc["target_id"], ref
        m = re.search(r"(\d+)\s*dies", sc.get("accio", ""))
        days = int(m.group(1)) if m else 3
        pend = [a for a in w.active(pid) if a.act == act and a.status != "COMPLETED"]
        if pend:
            visit = pend[0].visit
            w.report_extra[(pid, visit, act)] = w.report_extra.get((pid, visit, act), 0) + days
            notes.append(f"L'informe de {act} de {pid} a la visita {visit} s'endarrereix {days} dies naturals")
    elif t == "LIMIT_AVAILABILITY":
        pid = sc["target_id"]
        text = sc.get("accio", "").lower()
        wds = sorted({n for name, n in WEEKDAYS_CA.items() if name in text})
        m = re.search(r"(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})", text)
        if not wds or not m:
            raise ValueError(f"No es pot interpretar la disponibilitat: {sc.get('accio')}")
        w.avail[pid] = {wd: [(hm2m(m.group(1)), hm2m(m.group(2)))] for wd in wds}
        names = ", ".join(n for n, k in WEEKDAYS_CA.items() if k in wds)
        notes.append(f"{pid} només disponible {names} de {m.group(1)} a {m.group(2)}")
    elif t == "BLOCK_GROUP":
        per = sc["data_o_periode"]
        a, b = (per.split("/") + [per])[:2]
        d0, d1 = d2o(date.fromisoformat(a)), d2o(date.fromisoformat(b))
        for rid in w.groups[sc["target_id"]]:
            for day in range(d0, d1 + 1):
                w.cal.add_block(rid, day * DAY + hm2m(sc["inici"]), day * DAY + hm2m(sc["fi"]))
        notes.append(f"Grup {sc['target_id']} bloquejat del {a} al {b}, {sc['inici']}-{sc['fi']}")
    else:
        raise ValueError(f"Tipus d'incidència desconegut: {t}")
    return cancelled, notes


# ---------------------------------------------------------------------------
# Reprogramació
# ---------------------------------------------------------------------------
def _releases_for_level(w: World, pid: str, level: int, seed_keys: set) -> List[str]:
    """Quines cites pendents s'alliberen a cada nivell d'escalada (sempre del mateix participant).
    0: només les afectades. 1: afectades i les que depenen d'elles dins la visita (precedències).
    2: tota la visita afectada. 3: visites afectades i les següents. 4: totes les pendents (D0 pot canviar)."""
    p = w.participants[pid]
    proto = w.protocols[p.study]
    order = [v.id for v in proto.visits]
    pending = [a for a in w.active(pid) if a.status != "COMPLETED"]
    touched = {k[0] for k in seed_keys}
    if level <= 0:
        return [a.id for a in pending if (a.visit, a.act) in seed_keys]
    if level == 1:
        keys = set(seed_keys)
        for vid in touched:
            acts = proto.acts_in_visit(vid, p)
            preds = proto.pred_edges(vid, acts)
            succ = defaultdict(set)
            for b, lst in preds.items():
                for _, x in lst:
                    succ[x].add(b)
            stack = [k[1] for k in seed_keys if k[0] == vid]
            while stack:
                x = stack.pop()
                for b in succ.get(x, ()):
                    if (vid, b) not in keys:
                        keys.add((vid, b))
                        stack.append(b)
        return [a.id for a in pending if (a.visit, a.act) in keys]
    if level == 2:
        return [a.id for a in pending if a.visit in touched]
    if level == 3:
        first = min((order.index(v) for v in touched), default=0)
        return [a.id for a in pending if order.index(a.visit) >= first]
    return [a.id for a in pending]


def _replan_pid(w: World, pid: str, trigger: int, seed_keys: set, strategy: str, start_level: int,
                d0_order: str) -> Tuple[Optional[World], Optional[Failure], List[str]]:
    """Reprograma un participant escalant l'abast fins trobar solució. Retorna (món nou | None, fallada, alliberades)."""
    last_fail: Optional[Failure] = None
    prev: Optional[List[str]] = None
    for level in range(start_level, 5):
        rel = _releases_for_level(w, pid, level, seed_keys)
        if prev is not None and sorted(rel) == sorted(prev) and level < 4:
            continue
        prev = rel
        t = w.copy()
        for rid in rel:
            t.remove(rid)
        fixed = {(a.visit, a.act): a for a in t.active(pid)}
        r = plan_participant(t, pid, strategy, d0_order, fixed, not_before=trigger, status="PROPOSED")
        if not r.ok:
            last_fail = r.failure
            continue
        viol = _live(t, validate_participant(t, pid, complete=True))
        if viol:
            last_fail = Failure(pid, "?", "?", (0, 0), None, Counter({viol[0].msg: 1}))
            continue
        return t, None, rel
    return None, last_fail, []


def _live(w: World, viol: list) -> list:
    """Ignora violacions que només afecten proves ja completades (no es poden canviar, R10)."""
    return [v for v in viol if not v.appts or any(w.appts[x].status != "COMPLETED" for x in v.appts if x in w.appts)]


@dataclass
class Alternative:
    key: str
    name: str
    labels: List[str]
    feasible: bool
    world: Optional[World]
    changes: List[dict]
    metrics: dict
    failures: Dict[str, Failure]
    unresolved: List[dict]

    def to_dict(self) -> dict:
        return {"key": self.key, "name": self.name, "labels": self.labels, "feasible": self.feasible,
                "changes": self.changes, "metrics": self.metrics,
                "failures": {p: f.text() for p, f in self.failures.items()}, "unresolved": self.unresolved}


@dataclass
class IncidentResult:
    scenario: dict
    trigger: int
    notes: List[str]
    affected: List[dict]
    affected_pids: List[str]
    alternatives: List[Alternative]
    capacity_alert: Optional[dict]
    after_incident: World
    base: World

    @property
    def feasible(self) -> bool:
        return any(a.feasible for a in self.alternatives)

    def to_dict(self) -> dict:
        s = self.scenario
        return {"scenario_id": s["scenario_id"], "type": s["type"], "target": s["target_id"],
                "trigger_at": s["trigger_at"], "description": s.get("accio", ""), "notes": self.notes,
                "affected": self.affected, "affected_participants": self.affected_pids,
                "alternatives": [a.to_dict() for a in self.alternatives], "capacity_alert": self.capacity_alert,
                "feasible": self.feasible}


def _appt_dict(a: Optional[Appointment]) -> Optional[dict]:
    if a is None:
        return None
    return {"id": a.id, "start": fmt_dt(a.start), "end": fmt_hm(a.end), "res": list(a.res), "status": a.status}


def _pid_metrics(w: World, pid: str, since: int) -> dict:
    ap = [a for a in w.active(pid) if a.start >= since]
    byday = defaultdict(list)
    for a in ap:
        byday[a.day].append(a)
    wait = sum((max(x.end for x in l) - min(x.start for x in l)) - sum(x.end - x.start for x in l) for l in byday.values())
    return {"days": len(byday), "wait_min": wait,
            "last": fmt_date(max(a.end for a in ap)) if ap else None}


def _diff(base: World, alt: World, pids: List[str], trigger: int, cancelled: List[str]) -> List[dict]:
    out: List[dict] = []
    for pid in pids:
        old = {(a.visit, a.act): a for a in base.active(pid) if a.start >= trigger}
        new = {(a.visit, a.act): a for a in alt.active(pid)}
        for k, o in sorted(old.items(), key=lambda kv: kv[1].start):
            n = new.get(k)
            if n is not None and n.start == o.start and n.res == o.res and o.id not in cancelled:
                continue
            kind = "SENSE_SOLUCIO" if n is None else ("REPROGRAMADA" if o.id in cancelled else "MOGUDA")
            out.append({"pid": pid, "visit": k[0], "act": k[1], "kind": kind, "old": _appt_dict(o), "new": _appt_dict(n),
                        "was_confirmed": o.status == "CONFIRMED",
                        "shift_days": None if n is None else round((n.start - o.start) / DAY, 1)})
        for k, n in new.items():
            if k not in old and n.start >= trigger and (k[0], k[1]) not in {(a.visit, a.act) for a in base.active(pid)}:
                out.append({"pid": pid, "visit": k[0], "act": k[1], "kind": "NOVA", "old": None, "new": _appt_dict(n),
                            "was_confirmed": False, "shift_days": None})
    return out


def _signature(changes: List[dict]) -> tuple:
    return tuple(sorted((c["pid"], c["visit"], c["act"], c["new"]["start"] if c["new"] else None,
                         tuple(c["new"]["res"]) if c["new"] else None) for c in changes))


def run_scenario(base_in: World, sc: dict) -> IncidentResult:
    base = base_in                       # no es modifica mai
    trigger = iso_to_abs(sc["trigger_at"])
    w = base.copy()
    for a in w.appts.values():           # R10: conservar completades
        if a.status == "CONFIRMED" and a.start < trigger:
            a.status = "COMPLETED"
    cancelled, notes = apply_effect(w, sc)

    # cites afectades: cancel·lades + les que ja no compleixen cap regla amb la incidència
    reasons: Dict[str, List[str]] = defaultdict(list)
    for cid in cancelled:
        reasons[cid].append("Cancel·lada")
    for v in validate_all(w, complete=False):
        for aid in v.release:
            a = w.appts.get(aid)
            if a and a.status not in ("COMPLETED", "CANCELLED"):
                reasons[aid].append(v.msg)
    affected = []
    for aid, rs in reasons.items():
        a = base.appts[aid]
        affected.append({"id": aid, "pid": a.pid, "visit": a.visit, "act": a.act, "start": fmt_dt(a.start),
                         "status": a.status, "reasons": sorted(set(rs))})
    affected.sort(key=lambda x: (x["pid"], x["start"]))
    pids = sorted({x["pid"] for x in affected}, key=lambda p: (w.participants[p].d0_pref, p))

    alts: List[Alternative] = []
    sigs: Dict[tuple, Alternative] = {}
    all_failures: Dict[str, Failure] = {}
    for key, name, strategy, level0, d0_order in ALT_DEFS:
        cur = w.copy()
        failures: Dict[str, Failure] = {}
        for pid in pids:
            seed_keys = {(a["visit"], a["act"]) for a in affected if a["pid"] == pid}
            nw, fail, _rel = _replan_pid(cur, pid, trigger, seed_keys, strategy, level0, d0_order)
            if nw is None:
                failures[pid] = fail
                all_failures.setdefault(pid, fail)
                continue
            cur = nw
        changes = _diff(base, cur, pids, trigger, cancelled)
        left = _live(cur, validate_all(cur, complete=True))
        feasible = not failures and not left
        unresolved = [v.to_dict() for v in left]
        metrics = _alt_metrics(base, cur, pids, trigger, changes, failures)
        alt = Alternative(key, name, [name], feasible, cur, changes, metrics, failures, unresolved)
        sig = _signature(changes) + (feasible,)
        if sig in sigs:
            sigs[sig].labels.append(name)
            continue
        sigs[sig] = alt
        alts.append(alt)

    alert = capacity_alert(w, base, sc, all_failures, pids) if all_failures else None
    return IncidentResult(sc, trigger, notes, affected, pids, alts, alert, w, base)


def _alt_metrics(base: World, alt: World, pids: List[str], trigger: int, changes: List[dict],
                 failures: Dict[str, Failure]) -> dict:
    others_changed = 0
    for pid in base.participants:
        if pid in pids:
            continue
        b = {(a.id, a.start, a.res) for a in base.active(pid)}
        n = {(a.id, a.start, a.res) for a in alt.active(pid)}
        others_changed += len(b ^ n)
    per = {pid: _pid_metrics(alt, pid, trigger) for pid in pids}
    before = {pid: _pid_metrics(base, pid, trigger) for pid in pids}
    moved = [c for c in changes if c["kind"] in ("MOGUDA", "REPROGRAMADA")]
    shifts = [c["shift_days"] for c in moved if c["shift_days"] is not None]
    d0 = {}
    for pid in pids:
        o, n = base.d0_of(pid), alt.d0_of(pid)
        d0[pid] = None if o is None or n is None else n - o
    closes: Dict[str, Dict[str, float]] = {}
    for pid in pids:
        for vid in sorted({c["visit"] for c in changes if c["pid"] == pid}):
            o = next((a for a in base.active(pid) if a.visit == vid and a.act == "A10"), None)
            n = next((a for a in alt.active(pid) if a.visit == vid and a.act == "A10"), None)
            if o and n:
                closes.setdefault(pid, {})[vid] = round((n.start - o.start) / DAY, 1) + 0.0
    res = sorted({r for c in changes if c["new"] for r in c["new"]["res"]} |
                 {r for c in changes if c["old"] for r in c["old"]["res"]})
    return {
        "appointments_changed": len([c for c in changes if c["kind"] != "SENSE_SOLUCIO"]),
        "confirmed_affected": len([c for c in changes if c["was_confirmed"]]),
        "other_participants_changed": others_changed,
        "max_delay_days": max([0.0] + shifts),
        "visit_close_shift_days": closes,
        "days_after": sum(v["days"] for v in per.values()),
        "days_before": sum(v["days"] for v in before.values()),
        "wait_min_after": sum(v["wait_min"] for v in per.values()),
        "wait_min_before": sum(v["wait_min"] for v in before.values()),
        "d0_shift_days": d0,
        "resources_involved": res,
        "participants_unresolved": sorted(failures),
        "last_date": max((v["last"] for v in per.values() if v["last"]), default=None),
    }


# ---------------------------------------------------------------------------
# Alerta de capacitat
# ---------------------------------------------------------------------------
def structural_deficits(w: World, pid: str) -> List[dict]:
    """Comprova, sense mirar recursos, si la disponibilitat del participant permet fer cada visita.

    El D0 només pot ser un dia en què el participant és disponible (l'administració A09 és a D0). Per a cada
    visita es compara el temps d'activitat necessari amb el que cap dins la seva finestra, tenint en compte el
    màxim diari i els dies de tancament, escollint el millor D0 possible.
    """
    p = w.participants[pid]
    proto = w.protocols[p.study]
    out: List[dict] = []
    anchor_visit, _ = proto.anchor
    cands = [d for d in range(p.d0_min, p.d0_max + 1) if w.avail_for(pid, d) and d not in w.closures]
    if not cands:
        return [{"visit": anchor_visit, "pid": pid, "reason": "cap dia del rang de D0 en què el participant sigui disponible",
                 "need_min": 0, "best_min": 0, "extra_min": 0, "days": 0, "best_d0": None}]
    for v in proto.visits:
        need = sum(proto.activities[x].dur for x in proto.acts_in_visit(v.id, p))
        best, best_days, best_d0 = -1, 0, None
        for d0 in cands:
            cap = nd = 0
            for day in range(d0 + v.dmin, d0 + v.dmax + 1):
                av = w.avail_for(pid, day)
                if day in w.closures or not av:
                    continue
                nd += 1
                cap += min(p.max_daily, max(e - s for s, e in av))
            if cap > best:
                best, best_days, best_d0 = cap, nd, d0
        if best < need:
            out.append({"visit": v.id, "pid": pid, "need_min": need, "best_min": best, "days": best_days,
                        "extra_min": need - best, "best_d0": fmt_date(best_d0 * DAY),
                        "window": f"{fmt_date((best_d0 + v.dmin) * DAY)}..{fmt_date((best_d0 + v.dmax) * DAY)}",
                        "reason": f"la visita {v.id} necessita {need} min d'activitat i, amb el millor D0 ({fmt_date(best_d0 * DAY)}), "
                                  f"la disponibilitat només en dona {best} min en {best_days} dia(es)"})
    return out


def _supply_minutes(w: World, group: str, lo: int, hi: int, pids: List[str], longest: int) -> int:
    """Minuts del grup, dins [lo,hi] dies, que coincideixen amb la disponibilitat d'algun participant afectat."""
    total = 0
    for day in range(lo, hi + 1):
        av = []
        for pid in pids:
            av += [(day * DAY + s, day * DAY + e) for s, e in w.avail_for(pid, day)]
        av = union(av)
        if not av:
            continue
        for rid in w.groups[group]:
            for s, e in intersect(w.cal.gaps(rid, day), av):
                if e - s >= longest:
                    total += e - s
    return total


def capacity_alert(w: World, base: World, sc: dict, failures: Dict[str, Failure], pids: List[str]) -> dict:
    """R11: quan no hi ha solució, informa del recurs limitant, participants i finestres en risc i la
    capacitat addicional estimada. No amplia finestres ni omet proves obligatòries."""
    trig = iso_to_abs(sc["trigger_at"])
    failing = sorted(p for p, f in failures.items() if f is not None)
    risk = []
    for pid in failing:
        f = failures[pid]
        risk.append({"pid": pid, "visit": f.visit, "act": f.act,
                     "window_from": fmt_date(f.window[0]) if f.window[0] else None,
                     "window_to": fmt_date(f.window[1] - 1) if f.window[1] else None,
                     "cause": f.reasons.most_common(1)[0][0] if f.reasons else "", "text": f.text()})
    alert = {"scenario_id": sc["scenario_id"], "participants_at_risk": risk, "windows_at_risk": [
        {"pid": r["pid"], "visit": r["visit"], "from": r["window_from"], "to": r["window_to"]} for r in risk],
        "no_automatic_changes": "R11: el sistema no amplia finestres ni omet proves obligatòries; cal decisió humana."}

    # 1) limitació estructural del participant (cap recurs no ho pot arreglar)
    struct = {pid: structural_deficits(w, pid) for pid in failing}
    struct = {p: d for p, d in struct.items() if d}
    # 2) saturació d'un recurs: considera només els dies en què el participant sí que és disponible
    res_causes = Counter()
    for pid in failing:
        for reason, n in failures[pid].reasons.items():
            if reason.startswith("sense capacitat de "):
                res_causes[reason.replace("sense capacitat de ", "")] += n
    resource = res_causes.most_common(1)[0][0] if res_causes else None

    if struct:
        pid = sorted(struct)[0]
        d = struct[pid][0]
        alert["limiting"] = {"type": "PARTICIPANT", "id": pid}
        alert["capacity"] = {"participants": struct, "extra_minutes": d["extra_min"]}
        extra_days = math.ceil(d["extra_min"] / max(1, base.participants[pid].max_daily)) if d["extra_min"] else 0
        msg = (f"Limitació de disponibilitat de {pid}: {d['reason']}. Falten {d['extra_min']} min "
               f"(≈ {max(1, extra_days)} dia més de disponibilitat dins la finestra) o una finestra més àmplia. "
               f"Cap recurs addicional ho resoldria.")
        if resource:
            msg += f" A més, {resource} no té franges lliures en els dies en què el participant és disponible."
            alert["also_limiting"] = {"type": "RECURS", "id": resource}
        alert["message"] = msg
        return alert

    if resource:
        group = resource
        longest = 0
        needed = 0
        n_sessions = 0
        wins = [failures[p].window for p in failing if failures[p].window[1] > failures[p].window[0]]
        lo = min(x[0] for x in wins) // DAY if wins else None
        hi = max(x[1] - 1 for x in wins) // DAY if wins else None
        free_w = w.copy()
        for pid in failing:                         # les seves cites pendents s'alliberarien
            for a in base.active(pid):
                if a.start >= trig and a.id in free_w.appts:
                    free_w.remove(a.id)
        for pid in failing:
            proto = base.protocols[base.participants[pid].study]
            for a in base.active(pid):
                act = proto.activities[a.act]
                if a.start >= trig and group in act.groups and (lo is None or lo <= a.day <= hi):
                    needed += act.dur + base.buffer
                    n_sessions += 1
                    longest = max(longest, act.dur + base.buffer)
        avail = _supply_minutes(free_w, group, lo, hi, failing, longest) if lo is not None and longest else 0
        extra = max(0, needed - avail)
        sessions = math.ceil(extra / longest) if longest else 0
        period = f"{fmt_date(lo * DAY)}..{fmt_date(hi * DAY)}" if lo is not None else None
        alert["limiting"] = {"type": "RECURS", "id": group, "resources": w.groups[group]}
        alert["capacity"] = {"group": group, "sessions_to_place": n_sessions, "minutes_needed": needed,
                             "minutes_available_in_windows": avail, "extra_minutes": extra,
                             "extra_sessions_estimated": sessions, "session_length_min": longest, "period": period}
        alert["message"] = (f"Recurs limitant: {group}. {len(risk)} participant(s) amb finestres en risc. "
                            f"Cal col·locar {n_sessions} sessions ({needed} min) i només hi ha {avail} min disponibles "
                            f"entre {period}. Capacitat addicional estimada: {sessions} franges de {longest} min "
                            f"de {group} (≈ {round(extra / 60, 1)} h).")
        return alert

    top = Counter(r for f in failures.values() if f for r in f.reasons).most_common(1)
    alert["limiting"] = {"type": "ALTRES", "id": top[0][0] if top else "desconeguda"}
    alert["message"] = f"No hi ha solució. Causa principal: {alert['limiting']['id']}."
    return alert


# ---------------------------------------------------------------------------
# Confirmació per coordinació
# ---------------------------------------------------------------------------
def apply_alternative(result: IncidentResult, key: str, actor: str = "coordinació") -> World:
    """Només coordinació, i només una alternativa viable: retorna el món nou amb les cites confirmades."""
    alt = next((a for a in result.alternatives if a.key == key or key in a.labels), None)
    if alt is None:
        raise KeyError(f"No existeix l'alternativa {key}")
    if not alt.feasible:
        raise ValueError("Aquesta alternativa no resol totes les cites afectades (R11): cal decisió humana.")
    w = alt.world.copy()
    for a in w.appts.values():
        if a.status == "PROPOSED":
            a.status = "CONFIRMED"
    return w
