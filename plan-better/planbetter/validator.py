"""Validador independent del planificador: comprova R01-R12 sobre cites ja fetes.

No utilitza les reserves del calendari per decidir; recalcula a partir de les franges
lliures base i dels bloquejos, de manera que serveix per detectar errors del planificador
i per saber quines cites queden afectades per una incidència.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .models import Appointment
from .timeutil import DAY, fmt_date, fmt_dt, iso_wd, o2d
from .world import World


@dataclass
class Violation:
    rule: str
    pid: str
    msg: str
    appts: List[str] = field(default_factory=list)      # cites implicades
    release: List[str] = field(default_factory=list)    # cites que cal moure per resoldre-ho

    def to_dict(self):
        return {"rule": self.rule, "pid": self.pid, "msg": self.msg, "appts": self.appts, "release": self.release}


def validate_participant(world: World, pid: str, complete: bool = True) -> List[Violation]:
    p = world.participants[pid]
    proto = world.protocols[p.study]
    acts = world.active(pid)
    out: List[Violation] = []
    by_key: Dict[tuple, Appointment] = {}
    for a in acts:
        k = (a.visit, a.act)
        if k in by_key:
            out.append(Violation("R07", pid, f"Activitat duplicada {a.act} a {a.visit}", [a.id, by_key[k].id], [a.id]))
        by_key[k] = a

    # cobertura
    if complete:
        for v in proto.visits:
            for aid in proto.acts_in_visit(v.id, p):
                if (v.id, aid) not in by_key:
                    out.append(Violation("COBERTURA", pid, f"Falta {aid} ({proto.activities[aid].name}) a la visita {v.id}"))
    if p.attrs.get("accepta_tau", "").upper() != "YES":
        for (v, a), ap in by_key.items():
            if a == "A07":
                out.append(Violation("R06", pid, "PET tau programat sense acceptació", [ap.id], [ap.id]))

    d0 = world.d0_of(pid)
    if d0 is not None and not (p.d0_min <= d0 <= p.d0_max):
        out.append(Violation("R02", pid, f"D0 {fmt_date(d0*DAY)} fora del rang admissible", []))

    # finestres i precedències
    prev_close: Optional[Appointment] = None
    for v in proto.visits:
        vacts = [(a, by_key[(v.id, a)]) for a in proto.acts_in_visit(v.id, p) if (v.id, a) in by_key]
        if not vacts:
            continue
        rules = proto.rules(v.id)
        preds = proto.pred_edges(v.id, [a for a, _ in vacts])
        here = dict(vacts)
        if d0 is not None:
            lo, hi = (d0 + v.dmin), (d0 + v.dmax)
            for a, ap in vacts:
                if not (lo <= ap.day <= hi):
                    out.append(Violation("R02", pid, f"{a} ({v.id}) el {fmt_date(ap.start)} fora de la finestra "
                                                     f"{fmt_date(lo*DAY)}..{fmt_date(hi*DAY)}", [ap.id], [ap.id]))
        for b, lst in preds.items():
            for kind, a in lst:
                if a not in here or b not in here:
                    continue
                ea, eb = here[a], here[b]
                if kind == "rep":
                    extra = world.report_extra.get((pid, v.id, a), 0)
                    need = proto.report_time(a, ea.day, extra)
                    if eb.start < need:
                        out.append(Violation("R03/R04/R05/R09", pid,
                                             f"{b} ({v.id}) comença {fmt_dt(eb.start)} abans de l'informe de {a} ({fmt_dt(need)})",
                                             [ea.id, eb.id], [eb.id]))
                elif eb.start < ea.end:
                    out.append(Violation("R01/R03/R06", pid, f"{b} ({v.id}) abans que acabi {a}", [ea.id, eb.id], [eb.id]))
        for a, tgt in rules["fixed_day"].items():
            if a in here and tgt == "D0" and d0 is not None and here[a].day != d0:
                out.append(Violation("R02", pid, f"{a} ({v.id}) ha de ser exactament D0", [here[a].id], [here[a].id]))
        for x, y in rules["different_days"]:
            if x in here and y in here and here[x].day == here[y].day:
                out.append(Violation("R06", pid, f"{x} i {y} han de ser en dies diferents", [here[x].id, here[y].id], [here[y].id]))
        first_start = min(ap.start for _, ap in vacts)
        if prev_close and first_start < prev_close.end:
            out.append(Violation("R12", pid, f"La visita {v.id} comença abans del tancament de l'anterior",
                                 [prev_close.id], [ap.id for _, ap in vacts if ap.start < prev_close.end]))
        closing = rules.get("last")
        prev_close = here.get(closing) or max((ap for _, ap in vacts), key=lambda x: x.end)

    # disponibilitat, tancaments, inici
    for a in acts:
        act = proto.activities[a.act]
        if a.start < world.plan_start:
            out.append(Violation("INICI", pid, f"{a.act} abans del punt de partida", [a.id], [a.id]))
        if a.day in world.closures:
            out.append(Violation("R07", pid, f"{a.act} en un dia de tancament ({fmt_date(a.start)})", [a.id], [a.id]))
        av = world.avail_for(pid, a.day)
        ok = any(a.start - a.day * DAY >= s and a.end - a.day * DAY <= e for s, e in av)
        if not ok:
            out.append(Violation("R09", pid, f"{a.act} el {fmt_dt(a.start)} fora de la disponibilitat del participant",
                                 [a.id], [a.id]))
        # recursos: un de cada grup requerit i dins de franja lliure incloent el marge
        groups = [world.resources[r].group for r in a.res]
        if sorted(groups) != sorted(act.groups):
            out.append(Violation("R07", pid, f"{a.act}: els recursos {a.res} no coincideixen amb els grups {act.groups}", [a.id], [a.id]))
        for rid in a.res:
            need_end = a.end + world.buffer
            inside = any(s <= a.start and need_end <= e for s, e in world.cal.base_free(rid, a.day))
            if not inside:
                out.append(Violation("R07", pid, f"{a.act}: {rid} no és lliure el {fmt_dt(a.start)}-{fmt_dt(need_end)[-5:]}",
                                     [a.id], [a.id]))

    # solapaments i descansos del participant (per dia)
    byday = defaultdict(list)
    for a in acts:
        byday[a.day].append(a)
    for day, lst in byday.items():
        lst.sort(key=lambda x: x.start)
        total = sum(a.end - a.start for a in lst)
        if total > p.max_daily:
            out.append(Violation("R08", pid, f"{fmt_date(day*DAY)}: {total} min d'activitat (màxim {p.max_daily})",
                                 [a.id for a in lst], [lst[-1].id]))
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                a1, a2 = lst[i], lst[j]
                gap = world.gap_between(world.activity(a1), world.activity(a2)) if j == i + 1 else 0
                if a2.start < a1.end + gap:
                    out.append(Violation("R07/R08", pid,
                                         f"{a1.act} i {a2.act} el {fmt_date(day*DAY)}: marge insuficient "
                                         f"({a2.start - a1.end} min, calen {gap})", [a1.id, a2.id], [a2.id]))
    return out


def validate_resources(world: World) -> List[Violation]:
    """Cap solapament de recurs (incloent el marge posterior)."""
    out: List[Violation] = []
    per = defaultdict(list)
    for a in world.appts.values():
        if a.status == "CANCELLED":
            continue
        for rid in a.res:
            per[rid].append(a)
    for rid, lst in per.items():
        lst.sort(key=lambda x: x.start)
        for i in range(len(lst) - 1):
            if lst[i + 1].start < lst[i].end + world.buffer:
                out.append(Violation("R07", lst[i + 1].pid, f"Solapament al recurs {rid}: {lst[i].id} i {lst[i+1].id}",
                                     [lst[i].id, lst[i + 1].id], [lst[i + 1].id]))
    return out


def validate_all(world: World, complete: bool = True) -> List[Violation]:
    out: List[Violation] = []
    for pid in world.participants:
        out += validate_participant(world, pid, complete)
    out += validate_resources(world)
    return out
