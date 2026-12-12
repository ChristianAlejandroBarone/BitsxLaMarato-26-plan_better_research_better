"""Planificador exacto mediante Google OR-Tools (CP-SAT) con fallback multi-paciente (±7 días)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from ortools.sat.python import cp_model

from .models import Appointment, Participant, Protocol
from .timeutil import DAY
from .world import World


@dataclass
class PlanFailure:
    pid: str
    reason: str
    visit: str = ""
    act: str = ""

    def text(self) -> str:
        loc = f" ({self.visit}/{self.act})" if self.visit else ""
        return f"[{self.pid}]{loc}: {self.reason}"


@dataclass
class PlanResult:
    ok: bool
    appts: List[Appointment] = field(default_factory=list)
    failure: Optional[PlanFailure] = None


def _valid_resource_tuples(w: World, groups: List[str]) -> List[Tuple[str, ...]]:
    """Genera todas las combinaciones válidas de recursos simultáneos (1 por cada grupo requerido)."""
    if not groups:
        return [()]
    pools = [w.groups.get(g, []) for g in groups]
    if any(len(p) == 0 for p in pools):
        return []
    res: List[Tuple[str, ...]] = [()]
    for pool in pools:
        res = [prev + (r,) for prev in res for r in pool if r not in prev]
    return res


def _allowed_windows_on_day(
    w: World, p: Participant, res_tuple: Tuple[str, ...], day: int, dur: int, not_before: int
) -> List[Tuple[int, int]]:
    """Intersección de disponibilidad del paciente, días no cerrados y huecos libres de todos los recursos."""
    if day in w.closures:
        return []
    p_avail = w.avail_for(p.id, day)
    if not p_avail:
        return []

    day_start = day * DAY
    intervals = [(day_start + s, day_start + e) for s, e in p_avail]

    for rid in res_tuple:
        gaps = w.cal.gaps(rid, day)
        if not gaps:
            return []
        next_intervals = []
        for s1, e1 in intervals:
            for s2, e2 in gaps:
                s = max(s1, s2, not_before)
                e = min(e1, e2 - w.buffer)
                if e - s >= dur:
                    next_intervals.append((s, e))
        intervals = next_intervals
        if not intervals:
            return []

    return intervals


def _solve_joint_cpsat(
    w: World,
    target_pids: List[str],
    fixed_by_pid: Dict[str, Dict[Tuple[str, str], Appointment]],
    primary_pid: str,
    strategy: str = "compact",
    d0_order: str = "pref",
    not_before: int = 0,
    status: str = "PROPOSED",
    max_days_cap: Optional[Dict[str, int]] = None,
    orig_slots: Optional[Dict[Tuple[str, str, str], Tuple[int, Tuple[str, ...]]]] = None,
    time_limit_sec: float = 5.0,
) -> PlanResult:
    """Resuelve simultáneamente uno o varios participantes en un único modelo CP-SAT."""
    max_days_cap = max_days_cap or {}
    orig_slots = orig_slots or {}
    model = cp_model.CpModel()

    resource_intervals: Dict[str, List[cp_model.IntervalVar]] = {rid: [] for rid in w.resources}
    obj_terms = []

    # Guardar variables para reconstruir solución
    all_tasks_meta: List[dict] = []

    for pid in target_pids:
        p = w.participants[pid]
        proto: Protocol = w.protocols[p.study]
        fixed = fixed_by_pid.get(pid, {})
        is_primary = (pid == primary_pid)

        tasks: List[Tuple[str, str]] = []
        for v in proto.visits:
            for act_id in proto.acts_in_visit(v.id, p):
                tasks.append((v.id, act_id))

        if not tasks:
            continue

        d0_var = model.NewIntVar(p.d0_min, p.d0_max, f"d0_{pid}")
        anchor_v, anchor_a = proto.anchor

        start_vars: Dict[Tuple[str, str], cp_model.IntVar] = {}
        end_vars: Dict[Tuple[str, str], cp_model.IntVar] = {}
        day_vars: Dict[Tuple[str, str], cp_model.IntVar] = {}
        task_options: Dict[Tuple[str, str], List[dict]] = {t: [] for t in tasks}
        patient_day_terms: Dict[int, List[Tuple[cp_model.IntVar, int]]] = {}

        horizon_min = (p.d0_min + min(v.dmin for v in proto.visits) - 5) * DAY
        horizon_max = (p.d0_max + max(v.dmax for v in proto.visits) + 10) * DAY

        for v_id, act_id in tasks:
            v_obj = proto.visit_by_id[v_id]
            act_obj = proto.activities[act_id]
            dur = act_obj.dur

            if (v_id, act_id) in fixed:
                f_ap = fixed[(v_id, act_id)]
                start_vars[(v_id, act_id)] = model.NewConstant(f_ap.start)
                end_vars[(v_id, act_id)] = model.NewConstant(f_ap.end)
                day_vars[(v_id, act_id)] = model.NewConstant(f_ap.day)

                if (v_id, act_id) == (anchor_v, anchor_a):
                    model.Add(d0_var == f_ap.day)

                for rid in f_ap.res:
                    iv = model.NewFixedSizeIntervalVar(f_ap.start, dur + w.buffer, f"fix_{pid}_{v_id}_{act_id}_{rid}")
                    resource_intervals[rid].append(iv)
                patient_day_terms.setdefault(f_ap.day, []).append((model.NewConstant(1), dur))
                continue

            min_day = max(not_before // DAY, p.d0_min + v_obj.dmin)
            max_day = p.d0_max + v_obj.dmax
            r_rules = proto.rules(v_id)
            if act_id in r_rules.get("fixed_day", {}):
                offset = int(r_rules["fixed_day"][act_id])
                min_day = max(min_day, p.d0_min + offset)
                max_day = min(max_day, p.d0_max + offset)

            res_tuples = _valid_resource_tuples(w, act_obj.groups)
            if not res_tuples:
                return PlanResult(ok=False, failure=PlanFailure(pid, f"Sin recursos para grupos {act_obj.groups}", v_id, act_id))

            s_var = model.NewIntVar(horizon_min, horizon_max, f"s_{pid}_{v_id}_{act_id}")
            e_var = model.NewIntVar(horizon_min, horizon_max, f"e_{pid}_{v_id}_{act_id}")
            d_var = model.NewIntVar(min_day, max_day, f"d_{pid}_{v_id}_{act_id}")
            model.Add(e_var == s_var + dur)

            start_vars[(v_id, act_id)] = s_var
            end_vars[(v_id, act_id)] = e_var
            day_vars[(v_id, act_id)] = d_var

            if (v_id, act_id) == (anchor_v, anchor_a):
                model.Add(d_var == d0_var)

            opt_bools = []
            for day in range(min_day, max_day + 1):
                for r_tup in res_tuples:
                    win_list = _allowed_windows_on_day(w, p, r_tup, day, dur, not_before)
                    if not win_list:
                        continue

                    domain_vals = []
                    for ws, we in win_list:
                        first_g = ws + ((w.grid - (ws % w.grid)) % w.grid)
                        for t in range(first_g, we - dur + 1, w.grid):
                            domain_vals.append(t)

                    if not domain_vals:
                        continue

                    b_opt = model.NewBoolVar(f"opt_{pid}_{v_id}_{act_id}_d{day}_{len(opt_bools)}")
                    opt_bools.append(b_opt)

                    opt_s = model.NewIntVarFromDomain(
                        cp_model.Domain.FromValues(domain_vals),
                        f"os_{pid}_{v_id}_{act_id}_{len(opt_bools)}"
                    )
                    model.Add(s_var == opt_s).OnlyEnforceIf(b_opt)
                    model.Add(d_var == day).OnlyEnforceIf(b_opt)

                    for rid in r_tup:
                        opt_iv = model.NewOptionalFixedSizeIntervalVar(
                            opt_s, dur + w.buffer, b_opt, f"iv_{pid}_{v_id}_{act_id}_{rid}_{len(opt_bools)}"
                        )
                        resource_intervals[rid].append(opt_iv)

                    patient_day_terms.setdefault(day, []).append((b_opt, dur))
                    task_options[(v_id, act_id)].append({
                        "bool": b_opt,
                        "day": day,
                        "res": r_tup,
                        "start": opt_s,
                    })

            if not opt_bools:
                return PlanResult(ok=False, failure=PlanFailure(pid, "Sin huecos compatibles en ventana", v_id, act_id))

            model.AddExactlyOne(opt_bools)

            # Si es un tercero (no primary), penalizar fuertemente si cambia respecto a su cita original
            if not is_primary and (pid, v_id, act_id) in orig_slots:
                orig_s, orig_res = orig_slots[(pid, v_id, act_id)]
                same_time = model.NewBoolVar(f"same_t_{pid}_{v_id}_{act_id}")
                model.Add(s_var == orig_s).OnlyEnforceIf(same_time)
                model.Add(s_var != orig_s).OnlyEnforceIf(same_time.Not())

                # Penalización lexicográfica (+50.000) si se mueve la cita de otro paciente
                obj_terms.append(same_time.Not() * 50000)

                # Penalización leve (+500) si mantiene la hora pero cambia de sala/profesional
                same_res_bools = [
                    opt["bool"] for opt in task_options[(v_id, act_id)] if opt["res"] == orig_res
                ]
                if same_res_bools:
                    obj_terms.append((1 - sum(same_res_bools)) * 500)
                else:
                    obj_terms.append(500)

        # Restricciones por visita del participante
        for v in proto.visits:
            v_acts = [a for (vid, a) in tasks if vid == v.id]
            if not v_acts:
                continue

            r_rules = proto.rules(v.id)
            preds = proto.pred_edges(v.id, v_acts)

            for a in v_acts:
                model.Add(day_vars[(v.id, a)] >= d0_var + v.dmin)
                model.Add(day_vars[(v.id, a)] <= d0_var + v.dmax)

                if a in r_rules.get("fixed_day", {}):
                    raw_fd = str(r_rules["fixed_day"][a]).strip().upper()
                    offset_d0 = 0 if raw_fd in ("D0", "D+0", "0") else int(raw_fd.replace("D", "").replace("+", ""))
                    model.Add(day_vars[(v.id, a)] == d0_var + offset_d0)

                for p_type, prev_a in preds.get(a, []):
                    act_prev = proto.activities[prev_a]
                    act_curr = proto.activities[a]
                    gap = w.gap_between(act_prev, act_curr)

                    if p_type == "seq":
                        model.Add(start_vars[(v.id, a)] >= end_vars[(v.id, prev_a)] + gap)
                    elif p_type == "rep" and act_prev.report:
                        rep_days, rep_mod = act_prev.report
                        extra = w.report_extra.get((pid, v.id, prev_a), 0)
                        model.Add(
                            start_vars[(v.id, a)] >= (day_vars[(v.id, prev_a)] + rep_days + extra) * DAY + rep_mod
                        )
                        model.Add(start_vars[(v.id, a)] >= end_vars[(v.id, prev_a)] + gap)

            for a1, a2 in r_rules.get("different_days", []):
                if a1 in v_acts and a2 in v_acts:
                    model.Add(day_vars[(v.id, a1)] != day_vars[(v.id, a2)])

        # No-solapamiento entre actividades del mismo paciente
        for i in range(len(tasks)):
            for j in range(i + 1, len(tasks)):
                t1, t2 = tasks[i], tasks[j]
                a1 = proto.activities[t1[1]]
                a2 = proto.activities[t2[1]]
                b_12 = model.NewBoolVar(f"ord_{pid}_{i}_{j}")
                model.Add(start_vars[t2] >= end_vars[t1] + w.gap_between(a1, a2)).OnlyEnforceIf(b_12)
                model.Add(start_vars[t1] >= end_vars[t2] + w.gap_between(a2, a1)).OnlyEnforceIf(b_12.Not())

        # Límite diario de minutos activos y garantía de no-perjuicio en días presenciales
        day_used_vars: List[cp_model.IntVar] = []
        for day, terms in patient_day_terms.items():
            day_mins = sum(b * dur for b, dur in terms)
            model.Add(day_mins <= p.max_daily)
            if strategy == "compact" or pid in max_days_cap:
                d_used = model.NewBoolVar(f"used_{pid}_{day}")
                model.Add(day_mins > 0).OnlyEnforceIf(d_used)
                model.Add(day_mins == 0).OnlyEnforceIf(d_used.Not())
                day_used_vars.append(d_used)

        if pid in max_days_cap and day_used_vars:
            model.Add(sum(day_used_vars) <= max_days_cap[pid])

        # Términos de objetivo para el participante principal
        if is_primary:
            d0_diff = model.NewIntVar(0, 365, f"d0_diff_{pid}")
            model.AddAbsEquality(d0_diff, d0_var - p.d0_pref)
            if d0_order == "pref":
                obj_terms.append(d0_diff * 50)
            else:
                obj_terms.append((d0_var - p.d0_min) * 50)

            if strategy == "compact" and day_used_vars:
                obj_terms.append(sum(day_used_vars) * 1000)

            for t in tasks:
                if t not in fixed:
                    obj_terms.append(start_vars[t])

        all_tasks_meta.append({
            "pid": pid,
            "proto": proto,
            "tasks": tasks,
            "fixed": fixed,
            "start_vars": start_vars,
            "task_options": task_options,
        })

    # No-solapamiento global en todos los recursos compartidos
    for rid, ivs in resource_intervals.items():
        if len(ivs) > 1:
            model.AddNoOverlap(ivs)

    model.Minimize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_sec
    solver.parameters.num_search_workers = 4
    status_code = solver.Solve(model)

    if status_code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return PlanResult(ok=False, failure=PlanFailure(primary_pid, "CP-SAT: Sin solución factible incluso reajustando terceros (±7 días)."))

    created: List[Appointment] = []
    for meta in all_tasks_meta:
        pid = meta["pid"]
        proto = meta["proto"]
        p = w.participants[pid]
        fixed = meta["fixed"]

        for v_id, act_id in meta["tasks"]:
            if (v_id, act_id) in fixed:
                continue
            act_obj = proto.activities[act_id]
            chosen_s = int(solver.Value(meta["start_vars"][(v_id, act_id)]))
            chosen_res: Tuple[str, ...] = ()
            for opt in meta["task_options"][(v_id, act_id)]:
                if solver.Value(opt["bool"]) == 1:
                    chosen_res = opt["res"]
                    break

            ap = Appointment(
                id=w.new_id(),
                pid=pid,
                study=p.study,
                visit=v_id,
                act=act_id,
                start=chosen_s,
                end=chosen_s + act_obj.dur,
                res=chosen_res,
                status=status,
            )
            w.book(ap)
            created.append(ap)

    return PlanResult(ok=True, appts=created)


def _find_candidate_competitors(
    w: World, primary_pid: str, fixed: Dict[Tuple[str, str], Appointment], not_before: int, radius_days: int = 7
) -> List[str]:
    """Encuentra hasta 3 participantes con citas PROPOSED en ±7 días que compiten por los mismos grupos de recursos."""
    p = w.participants[primary_pid]
    proto = w.protocols[p.study]

    # 1. Identificar actividades pendientes y sus grupos de recursos requeridos
    needed_groups: Set[str] = set()
    pending_visits: List[str] = []
    for v in proto.visits:
        for act_id in proto.acts_in_visit(v.id, p):
            if (v.id, act_id) not in fixed:
                pending_visits.append(v.id)
                needed_groups.update(proto.activities[act_id].groups)

    if not needed_groups or not pending_visits:
        return []

    # 2. Calcular ventana legal del paciente principal y acotarla a ±7 días del centro objetivo
    anchor_v, anchor_a = proto.anchor
    if (anchor_v, anchor_a) in fixed:
        d0_ref = fixed[(anchor_v, anchor_a)].day
        legal_min = min(d0_ref + proto.visit_by_id[vid].dmin for vid in pending_visits)
        legal_max = max(d0_ref + proto.visit_by_id[vid].dmax for vid in pending_visits)
        center_day = (legal_min + legal_max) // 2
    else:
        legal_min = p.d0_min + min(proto.visit_by_id[vid].dmin for vid in pending_visits)
        legal_max = p.d0_max + max(proto.visit_by_id[vid].dmax for vid in pending_visits)
        center_day = p.d0_pref + min(proto.visit_by_id[vid].dmin for vid in pending_visits)

    win_min = max(not_before // DAY, legal_min, center_day - radius_days)
    win_max = min(legal_max, center_day + radius_days)

    # 3. Buscar citas PROPOSED de otros participantes en [win_min, win_max] que usen los mismos grupos
    candidate_scores: Dict[str, Tuple[int, int]] = {}
    for ap in w.appts.values():
        if ap.pid == primary_pid or ap.status != "PROPOSED":
            continue
        if ap.start < not_before or not (win_min <= ap.day <= win_max):
            continue

        ap_act = w.protocols[ap.study].activities[ap.act]
        if set(ap_act.groups) & needed_groups:
            dist = abs(ap.day - center_day)
            other_p = w.participants[ap.pid]
            slack = -(other_p.d0_max - other_p.d0_min)  # Mayor holgura primero
            prev_score = candidate_scores.get(ap.pid)
            if prev_score is None or (dist, slack) < prev_score:
                candidate_scores[ap.pid] = (dist, slack)

    # Devolver máximo 3 competidores ordenados por cercanía y holgura
    ranked = sorted(candidate_scores.items(), key=lambda item: item[1])
    return [pid for pid, _ in ranked[:3]]


def plan_participant_cpsat(
    w: World,
    pid: str,
    strategy: str = "compact",
    d0_order: str = "pref",
    fixed: Optional[Dict[Tuple[str, str], Appointment]] = None,
    not_before: int = 0,
    status: str = "PROPOSED",
    allow_move_others: bool = True,
) -> PlanResult:
    """Planifica un participante. Si no hay hueco, activa fallback multi-paciente (±7 días) sobre citas PROPOSED."""
    fixed = fixed or {}

    # 1. Intento individual (0 terceros afectados)
    res_single = _solve_joint_cpsat(
        w,
        target_pids=[pid],
        fixed_by_pid={pid: fixed},
        primary_pid=pid,
        strategy=strategy,
        d0_order=d0_order,
        not_before=not_before,
        status=status,
    )
    if res_single.ok or not allow_move_others:
        return res_single

    # 2. Fallback Multi-Paciente (±7 días, solo citas PROPOSED de competidores directos)
    competitors = _find_candidate_competitors(w, pid, fixed, not_before=not_before, radius_days=7)
    if not competitors:
        return res_single

    fixed_by_pid: Dict[str, Dict[Tuple[str, str], Appointment]] = {pid: fixed}
    max_days_cap: Dict[str, int] = {}
    orig_slots: Dict[Tuple[str, str, str], Tuple[int, Tuple[str, ...]]] = {}
    removed_backup: List[Appointment] = []

    for c_pid in competitors:
        c_active = w.active(c_pid)
        max_days_cap[c_pid] = len({a.day for a in c_active})  # Garantía de no-perjuicio en días presenciales
        c_fixed: Dict[Tuple[str, str], Appointment] = {}

        for ap in list(c_active):
            if ap.status == "PROPOSED" and ap.start >= not_before:
                orig_slots[(c_pid, ap.visit, ap.act)] = (ap.start, ap.res)
                removed_backup.append(ap)
                w.remove(ap.id)
            else:
                c_fixed[(ap.visit, ap.act)] = ap
        fixed_by_pid[c_pid] = c_fixed

    res_joint = _solve_joint_cpsat(
        w,
        target_pids=[pid] + competitors,
        fixed_by_pid=fixed_by_pid,
        primary_pid=pid,
        strategy=strategy,
        d0_order=d0_order,
        not_before=not_before,
        status=status,
        max_days_cap=max_days_cap,
        orig_slots=orig_slots,
    )

    if not res_joint.ok:
        # Restaurar las citas originales de los competidores si tampoco hubo solución conjunta
        for old_ap in removed_backup:
            w.book(old_ap)
        return res_single

    return res_joint


def plan_all_cpsat(
    w: World,
    strategy: str = "compact",
    d0_order: str = "pref",
    status: str = "PROPOSED",
) -> Dict[str, PlanResult]:
    """Planifica todos los participantes activos en orden de restricción."""
    results: Dict[str, PlanResult] = {}
    active_pids = [pid for pid, p in w.participants.items() if p.status == "ACTIU"]
    active_pids.sort(key=lambda pid: (
        w.participants[pid].d0_max - w.participants[pid].d0_min,
        sum(e - s for d_list in w.avail.get(pid, {}).values() for s, e in d_list),
        pid
    ))
    for pid in active_pids:
        results[pid] = plan_participant_cpsat(
            w, pid, strategy=strategy, d0_order=d0_order, status=status, allow_move_others=False
        )
    return results