"""Dades i regles d'un protocol. El protocol és una entrada, no codi."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .timeutil import hm2m


@dataclass
class Resource:
    id: str
    group: str
    name: str
    building: str


@dataclass
class Activity:
    id: str
    name: str
    dur: int
    groups: List[str]
    service: str
    note: str = ""
    rest_after: int = 0
    report: Optional[Tuple[int, int]] = None   # (dies després, minut del dia)
    building: str = "A"


@dataclass
class Visit:
    id: str
    name: str
    dmin: int
    dmax: int


@dataclass
class Participant:
    id: str
    study: str
    d0_pref: int
    d0_min: int
    d0_max: int
    max_daily: int
    status: str
    companion: bool
    preference: str
    attrs: Dict[str, str] = field(default_factory=dict)


@dataclass
class Appointment:
    id: str
    pid: str
    study: str
    visit: str
    act: str
    start: int
    end: int
    res: Tuple[str, ...]
    status: str = "PROPOSED"     # PROPOSED | CONFIRMED | COMPLETED | CANCELLED
    note: str = ""

    @property
    def day(self) -> int:
        return self.start // 1440


class Protocol:
    def __init__(self, id, version, title, visits: List[Visit], activities: Dict[str, Activity],
                 soa: Dict[str, Dict[str, str]], cfg: dict, rules_text: List[dict], folder: str):
        self.id = id
        self.version = version
        self.title = title
        self.visits = visits
        self.visit_by_id = {v.id: v for v in visits}
        self.activities = activities
        self.soa = soa                     # soa[visit][act] -> 'X' | 'O' | '-'
        self.cfg = cfg
        self.rules_text = rules_text
        self.folder = folder
        self.order_pref = cfg.get("scheduling_order", list(activities))

    # ---- activació ---------------------------------------------------------
    def is_active(self, act_id: str, flag: str, p: Participant) -> bool:
        if flag == "X":
            return True
        if flag == "O":
            cond = (self.cfg.get("activation") or {}).get(act_id, {}).get("all_of")
            if not cond:
                return False
            return all(p.attrs.get(k, "").upper() == str(v).upper() for k, v in cond.items())
        return False

    def acts_in_visit(self, vid: str, p: Participant) -> List[str]:
        row = self.soa.get(vid, {})
        acts = [a for a, f in row.items() if self.is_active(a, f, p)]
        return self.topo(vid, acts)

    # ---- regles de visita --------------------------------------------------
    def rules(self, vid: str) -> dict:
        vr = self.cfg.get("visit_rules", {})
        out = copy.deepcopy(vr.get("default", {}))
        v = vr.get(vid, {})
        out.setdefault("before", [])
        out.setdefault("needs_report", {})
        out.setdefault("different_days", [])
        out.setdefault("fixed_day", {})
        out["before"] = list(out["before"]) + list(v.get("before", []))
        for b, lst in (v.get("needs_report") or {}).items():
            out["needs_report"][b] = list(out["needs_report"].get(b, [])) + list(lst)
        out["different_days"] = list(out["different_days"]) + list(v.get("different_days", []))
        out["fixed_day"].update(v.get("fixed_day") or {})
        for k in ("first", "last"):
            if k in v:
                out[k] = v[k]
        return out

    def pred_edges(self, vid: str, acts: List[str]) -> Dict[str, List[Tuple[str, str]]]:
        """b -> [(tipus, a)]; tipus 'seq' (b comença quan a acaba) o 'rep' (b després de l'informe d'a)."""
        r = self.rules(vid)
        s = set(acts)
        preds: Dict[str, List[Tuple[str, str]]] = {a: [] for a in acts}
        for a, b in r["before"]:
            if a in s and b in s:
                preds[b].append(("seq", a))
        first = r.get("first")
        if first in s:
            for x in acts:
                if x != first:
                    preds[x].append(("seq", first))
        last = r.get("last")
        if last in s:
            for x in acts:
                if x != last:
                    preds[last].append(("seq", x))
        for b, lst in r["needs_report"].items():
            for a in lst:
                if a in s and b in s:
                    preds[b].append(("rep" if self.activities[a].report else "seq", a))
        return preds

    def topo(self, vid: str, acts: List[str]) -> List[str]:
        preds = self.pred_edges(vid, acts)
        pref = {a: i for i, a in enumerate(self.order_pref)}
        remaining = set(acts)
        out: List[str] = []
        while remaining:
            ready = [a for a in remaining if all(p in out for _, p in preds[a])]
            if not ready:
                raise ValueError(f"Cicle de precedències a la visita {vid}: {sorted(remaining)}")
            ready.sort(key=lambda a: (pref.get(a, 99), a))
            out.append(ready[0])
            remaining.discard(ready[0])
        return out

    def report_time(self, act_id: str, start_day: int, extra_days: int = 0) -> Optional[int]:
        rep = self.activities[act_id].report
        if not rep:
            return None
        days, mod = rep
        return (start_day + days + extra_days) * 1440 + mod

    @property
    def anchor(self) -> Tuple[str, str]:
        a = self.cfg.get("anchor_activity", ["B", "A09"])
        return a[0], a[1]
