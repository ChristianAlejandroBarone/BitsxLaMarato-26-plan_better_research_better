"""Planificador: cerca constructiva de cites vàlides per a un participant.

Per a cada candidat de D0 i cada visita, es col·loquen les activitats en ordre topològic
(R03-R06), buscant la primera franja on coincideixen participant, un recurs de cada grup
requerit (simultàniament, R07) i tot el que exigeix R08/R09. Si falla, es prova un altre D0.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Set, Tuple

from .intervals import intersect, subtract, union
from .models import Activity, Appointment
from .timeutil import DAY, ceil_to, fmt_date, fmt_dt, o2d
from .world import World

from .planner_cpsat import plan_all_cpsat as plan_all
from .planner_cpsat import plan_participant_cpsat as plan_participant

STRATEGIES = ("earliest", "compact")
D0_ORDERS = ("pref", "earliest")


@dataclass
class Failure:
    pid: str
    visit: str
    act: str
    window: Tuple[int, int]
    d0: Optional[int]
    reasons: Counter = field(default_factory=Counter)
    detail: str = ""

    def text(self) -> str:
        r = self.reasons.most_common(1)[0][0] if self.reasons else "sense disponibilitat"
        if not self.window or self.window[0] < DAY or self.window[1] <= DAY:
            return f"Sense franja vàlida per {self.pid} ({self.visit}/{self.act}) dins la finestra del protocol. Causa: {r}."
        return (
            f"Sense franja vàlida per {self.pid} ({self.visit}/{self.act}) "
            f"entre {fmt_date(self.window[0])} i {fmt_date(self.window[1] - 1)}. Causa: {r}."
        )


@dataclass
class PlanResult:
    ok: bool
    appts: List[Appointment] = field(default_factory=list)
    d0: Optional[int] = None
    failure: Optional[Failure] = None


# ---------------------------------------------------------------------------
def _assign_resources(world: World, act: Activity, s: int) -> Optional[Tuple[str, ...]]:
    need = act.dur + world.buffer
    day = s // DAY
    chosen: List[str] = []
    for g in act.groups:
        best = None
        for rid in world.groups[g]:
            for g0, g1 in world.cal.gaps(rid, day):
                if g0 <= s and s + need <= g1:
                    waste = (g1 - g0) - need
                    if best is None or waste < best[0]:
                        best = (waste, rid)
        if best is None:
            return None
        chosen.append(best[1])
    return tuple(chosen)


def find_slots(world: World, pid: str, act: Activity, lb: int, ub_end: int, *, only_days: Optional[Set[int]] = None,
               exclude_days: Set[int] = frozenset(), reasons: Optional[Counter] = None,
               ignore_ids: Set[str] = frozenset()) -> Iterator[Tuple[int, Tuple[str, ...]]]:
    """Genera (inici, recursos) amb la primera franja vàlida de cada dia, en ordre cronològic."""
    p = world.participants[pid]
    proto = world.protocols[p.study]
    need = act.dur + world.buffer
    if ub_end <= lb:
        return
    for day in range(lb // DAY, (ub_end - 1) // DAY + 1):
        def why(msg):
            if reasons is not None:
                reasons[msg] += 1
        if only_days is not None and day not in only_days:
            continue
        if day in world.closures:
            why("tancament"); continue
        if day in exclude_days:
            why("ha de ser un altre dia"); continue
        av = world.avail_for(pid, day)
        if not av:
            why("participant no disponible aquest dia"); continue
        existing = [a for a in world.on_day(pid, day) if a.id not in ignore_ids]
        if sum(a.end - a.start for a in existing) + act.dur > p.max_daily:
            why("màxim d'activitat diària del participant"); continue
        base = [(max(day * DAY + s, lb), min(day * DAY + e - act.dur + 1, ub_end - act.dur + 1))
                for s, e in av if e - s >= act.dur]
        base = [(a, b) for a, b in base if a < b]
        if not base:
            why("finestra de la visita"); continue
        feas = None
        blocked_group = None
        for g in act.groups:
            iv = []
            for rid in world.groups[g]:
                for g0, g1 in world.cal.gaps(rid, day):
                    if g1 - g0 >= need:
                        iv.append((g0, g1 - need + 1))
            iv = union(iv)
            if not iv:
                blocked_group = g
                break
            feas = iv if feas is None else intersect(feas, iv)
        if blocked_group:
            why(f"sense capacitat de {blocked_group}"); continue
        if not feas:
            why("els recursos necessaris no coincideixen"); continue
        cand = intersect(feas, union(base))
        if not cand:
            why("recursos lliures fora de la disponibilitat del participant"); continue
        forb = []
        for e in existing:
            ea = proto.activities[e.act]
            g_after = world.gap_between(ea, act)
            g_before = world.gap_between(act, ea)
            forb.append((e.start - act.dur - g_before + 1, e.end + g_after))
        cand = subtract(cand, forb)
        found = False
        for a, b in cand:
            s = ceil_to(a, world.grid)
            while s < b:
                res = _assign_resources(world, act, s)
                if res:
                    yield s, res
                    found = True
                    break
                s += world.grid
            if found:
                break
        if not found:
            why("conflicte amb altres cites del participant")


def _pick(slots: Iterator, strategy: str, used_days: Set[int], horizon: int = 6):
    first = None
    for s, res in slots:
        if first is None:
            first = (s, res)
            if strategy == "earliest" or not used_days:
                return first
        if s // DAY in used_days:
            return (s, res)
        if s // DAY - first[0] // DAY > horizon:
            break
    return first


# ---------------------------------------------------------------------------
def try_plan(world: World, pid: str, d0: int, strategy: str, fixed: Dict[Tuple[str, str], Appointment],
             not_before: int, status: str = "PROPOSED") -> PlanResult:
    """Col·loca totes les activitats que falten per a un D0 concret. Deixa les reserves fetes si va bé."""
    p = world.participants[pid]
    proto = world.protocols[p.study]
    placed: Dict[Tuple[str, str], Appointment] = dict(fixed)
    new: List[Appointment] = []
    av, aa = proto.anchor

    def rollback():
        for a in new:
            world.remove(a.id)

    if (av, aa) in fixed and fixed[(av, aa)].day != d0:
        return PlanResult(False, failure=Failure(pid, av, aa, (0, 0), d0, Counter({"D0 fixat per l'activitat ja programada": 1})))

    close_end = world.plan_start
    for visit in proto.visits:
        vid = visit.id
        acts = proto.acts_in_visit(vid, p)
        preds = proto.pred_edges(vid, acts)
        rules = proto.rules(vid)
        w_lo = (d0 + visit.dmin) * DAY
        w_hi = (d0 + visit.dmax + 1) * DAY
        base_lb = max(w_lo, world.plan_start, close_end, not_before)
        variants = _order_variants(acts, preds, rules)
        last_fail: Optional[Failure] = None
        visit_ok = False
        for order in variants:
            vnew: List[Appointment] = []
            vplaced: Dict[Tuple[str, str], Appointment] = {}
            used_days: Set[int] = {placed[(vid, a)].day for a in acts if (vid, a) in placed}
            failed = False
            for a in order:
                key = (vid, a)
                if key in placed or key in vplaced:
                    continue
                cur = {**placed, **vplaced}
                act = proto.activities[a]
                lb = base_lb
                for kind, x in preds[a]:
                    xa = cur.get((vid, x))
                    if xa is None:
                        continue
                    if kind == "rep":
                        extra = world.report_extra.get((pid, vid, x), 0)
                        lb = max(lb, proto.report_time(x, xa.day, extra))
                    else:
                        lb = max(lb, xa.end)
                ub = w_hi
                # activitats ja fixades que depenen d'aquesta
                for fa in acts:
                    if (vid, fa) not in fixed:
                        continue
                    fapp = fixed[(vid, fa)]
                    for kind, x in preds.get(fa, []):
                        if x != a:
                            continue
                        if kind == "rep":
                            extra = world.report_extra.get((pid, vid, a), 0)
                            rep = proto.activities[a].report
                            last_day = (fapp.start - rep[1]) // DAY - rep[0] - extra
                            ub = min(ub, (last_day + 1) * DAY)
                        else:
                            ub = min(ub, fapp.start)
                only = {d0} if a in rules["fixed_day"] else None
                excl: Set[int] = set()
                for x, y in rules["different_days"]:
                    other = y if a == x else x if a == y else None
                    if other and (vid, other) in cur:
                        excl.add(cur[(vid, other)].day)
                reasons: Counter = Counter()
                slot = _pick(find_slots(world, pid, act, lb, ub, only_days=only, exclude_days=excl, reasons=reasons),
                             strategy, used_days)
                if slot is None:
                    if lb >= ub:
                        reasons["les precedències ja superen la finestra"] += 1
                    last_fail = Failure(pid, vid, a, (max(lb, w_lo), ub), d0, reasons)
                    failed = True
                    break
                s, res = slot
                ap = Appointment(world.new_id(), pid, p.study, vid, a, s, s + act.dur, res, status)
                world.book(ap)
                vnew.append(ap)
                vplaced[key] = ap
                used_days.add(ap.day)
            if not failed:
                new.extend(vnew)
                placed.update(vplaced)
                visit_ok = True
                break
            for ap in vnew:            # desfer aquesta variant i provar l'ordre següent
                world.remove(ap.id)
        if not visit_ok:
            rollback()
            return PlanResult(False, failure=last_fail)
        closing = rules.get("last")
        ends = [placed[(vid, a)].end for a in acts if (vid, a) in placed]
        close_end = placed[(vid, closing)].end if closing and (vid, closing) in placed else (max(ends) if ends else close_end)
    return PlanResult(True, new, d0)


def _order_variants(acts: List[str], preds: Dict[str, List[Tuple[str, str]]], rules: dict) -> List[List[str]]:
    """Ordres de col·locació a provar dins d'una visita.

    1) L'ordre topològic habitual. 2) Les activitats lliures (sense cap successora, llevat del tancament)
    es deixen per al final: així no consumeixen minuts del dia abans d'activitats amb dia fix (A09 a D0).
    """
    base = list(acts)
    last = rules.get("last")
    fixed_day = set(rules.get("fixed_day", {}))
    # una activitat és "lliure" si només la segueix l'activitat de tancament
    succs = {a: [b for b, lst in preds.items() for _, x in lst if x == a] for a in base}
    free = [a for a in base if a != last and a not in fixed_day and all(b == last for b in succs[a])]
    variants = [base]
    if free:
        deferred = [a for a in base if a not in free]
        if last in deferred:
            i = deferred.index(last)
            deferred = deferred[:i] + free + deferred[i:]
        else:
            deferred = deferred + free
        if deferred != base:
            variants.append(deferred)
    return variants


def d0_candidates(world: World, pid: str, order: str) -> List[int]:
    p = world.participants[pid]
    days = list(range(p.d0_min, p.d0_max + 1))
    if order == "earliest":
        return days
    return sorted(days, key=lambda d: (abs(d - p.d0_pref), d))


def plan_participant(world: World, pid: str, strategy: str = "compact", d0_order: str = "pref",
                     fixed: Optional[Dict[Tuple[str, str], Appointment]] = None, not_before: int = 0,
                     status: str = "PROPOSED") -> PlanResult:
    fixed = fixed or {}
    proto = world.protocols[world.participants[pid].study]
    av, aa = proto.anchor
    if (av, aa) in fixed:
        cands = [fixed[(av, aa)].day]
    else:
        cands = d0_candidates(world, pid, d0_order)
        # si hi ha cites fixades abans de B, el D0 ha de ser compatible amb elles
    best_fail: Optional[Failure] = None
    for d0 in cands:
        for strat in ([strategy] if strategy == "earliest" else [strategy, "earliest"]):
            r = try_plan(world, pid, d0, strat, fixed, not_before, status)
            if r.ok:
                return r
            if best_fail is None or (r.failure and _progress(r.failure, proto) > _progress(best_fail, proto)):
                best_fail = r.failure
    return PlanResult(False, failure=best_fail)


def _progress(f: Failure, proto) -> int:
    ids = [v.id for v in proto.visits]
    return ids.index(f.visit) if f.visit in ids else 0


def plan_all(world: World, strategy: str = "compact", d0_order: str = "pref", pids: Optional[List[str]] = None,
             status: str = "PROPOSED") -> Dict[str, PlanResult]:
    """Pla base: participant a participant, per ordre de D0 preferit; les cites ja confirmades es respecten."""
    pids = pids or sorted(world.participants, key=lambda x: (world.participants[x].d0_pref, x))
    out: Dict[str, PlanResult] = {}
    for pid in pids:
        fixed = {(a.visit, a.act): a for a in world.active(pid)}
        out[pid] = plan_participant(world, pid, strategy, d0_order, fixed, status=status)
    return out
