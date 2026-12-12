"""Estat del sistema: recursos, calendaris, participants, cites i canvis."""
from __future__ import annotations

import csv
import os
from collections import defaultdict
from dataclasses import replace
from datetime import date
from typing import Dict, List, Optional, Set, Tuple

import yaml

from .intervals import subtract
from .models import Activity, Appointment, Participant, Protocol, Resource, Visit
from .timeutil import DAY, abs_dt, d2o, hm2m, iso_to_abs, iso_wd, o2d


def read_csv(path: str) -> List[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class Calendar:
    """Franges lliures per recurs i dia, menys bloquejos i reserves."""

    def __init__(self, free: Dict[str, Dict[int, List[Tuple[int, int]]]]):
        self.free = free                                   # compartit, no es modifica
        self.blocks: Dict[str, Dict[int, List[Tuple[int, int]]]] = defaultdict(lambda: defaultdict(list))
        self.book: Dict[str, Dict[int, List[Tuple[int, int, str]]]] = defaultdict(lambda: defaultdict(list))
        self._cache: Dict[Tuple[str, int], List[Tuple[int, int]]] = {}

    def copy(self) -> "Calendar":
        c = Calendar(self.free)
        for rid, d in self.blocks.items():
            for day, l in d.items():
                c.blocks[rid][day] = list(l)
        for rid, d in self.book.items():
            for day, l in d.items():
                c.book[rid][day] = list(l)
        return c

    def _inval(self, rid: str, day: int):
        self._cache.pop((rid, day), None)

    def add_block(self, rid: str, s: int, e: int):
        for day in range(s // DAY, (e - 1) // DAY + 1):
            self.blocks[rid][day].append((max(s, day * DAY), min(e, (day + 1) * DAY)))
            self._inval(rid, day)

    def add_booking(self, rid: str, s: int, e: int, tag: str):
        day = s // DAY
        self.book[rid][day].append((s, e, tag))
        self._inval(rid, day)

    def remove_booking(self, rid: str, tag: str):
        for day, lst in self.book.get(rid, {}).items():
            new = [x for x in lst if x[2] != tag]
            if len(new) != len(lst):
                self.book[rid][day] = new
                self._inval(rid, day)

    def base_free(self, rid: str, day: int) -> List[Tuple[int, int]]:
        """Franges lliures sense comptar reserves (però sí bloquejos): per al validador."""
        base = self.free.get(rid, {}).get(day, [])
        cuts = list(self.blocks.get(rid, {}).get(day, [])) if rid in self.blocks else []
        return subtract(base, cuts) if cuts else list(base)

    def gaps(self, rid: str, day: int) -> List[Tuple[int, int]]:
        key = (rid, day)
        c = self._cache.get(key)
        if c is not None:
            return c
        base = self.free.get(rid, {}).get(day, [])
        if not base:
            res: List[Tuple[int, int]] = []
        else:
            cuts: List[Tuple[int, int]] = []
            if rid in self.blocks and day in self.blocks[rid]:
                cuts += self.blocks[rid][day]
            if rid in self.book and day in self.book[rid]:
                cuts += [(s, e) for s, e, _ in self.book[rid][day]]
            res = subtract(base, cuts) if cuts else list(base)
        self._cache[key] = res
        return res


class World:
    def __init__(self):
        self.cfg: dict = {}
        self.protocols: Dict[str, Protocol] = {}
        self.resources: Dict[str, Resource] = {}
        self.groups: Dict[str, List[str]] = {}
        self.cal: Optional[Calendar] = None
        self.participants: Dict[str, Participant] = {}
        self.avail: Dict[str, Dict[int, List[Tuple[int, int]]]] = {}
        self.closures: Dict[int, str] = {}
        self.appts: Dict[str, Appointment] = {}
        self.report_extra: Dict[Tuple[str, str, str], int] = {}
        self.clinical: List[dict] = []
        self.incidents: List[dict] = []
        self.plan_start = 0
        self.now = 0
        self.buffer = 10
        self.transfer_same = 5
        self.transfer_diff = 15
        self.grid = 5
        self._next_id = 1
        self.by_pid: Dict[str, Set[str]] = defaultdict(set)

    # ---- còpies -------------------------------------------------------------
    def copy(self) -> "World":
        w = World.__new__(World)
        w.__dict__.update(self.__dict__)
        w.cal = self.cal.copy()
        w.avail = {p: {d: list(v) for d, v in m.items()} for p, m in self.avail.items()}
        w.appts = {k: replace(v) for k, v in self.appts.items()}
        w.report_extra = dict(self.report_extra)
        w.closures = dict(self.closures)
        w.by_pid = defaultdict(set, {k: set(v) for k, v in self.by_pid.items()})
        return w

    # ---- ids ---------------------------------------------------------------
    def new_id(self) -> str:
        while True:
            self._next_id += 1
            i = f"AP{self._next_id:03d}"
            if i not in self.appts:
                return i

    # ---- cites -------------------------------------------------------------
    def book(self, a: Appointment):
        self.appts[a.id] = a
        self.by_pid[a.pid].add(a.id)
        if a.status != "CANCELLED":
            for rid in a.res:
                self.cal.add_booking(rid, a.start, a.end + self.buffer, a.id)

    def release_resources(self, a: Appointment):
        for rid in a.res:
            self.cal.remove_booking(rid, a.id)

    def cancel(self, appt_id: str, note: str = ""):
        a = self.appts[appt_id]
        self.release_resources(a)
        a.status = "CANCELLED"
        if note:
            a.note = note

    def remove(self, appt_id: str):
        a = self.appts.pop(appt_id)
        self.release_resources(a)
        self.by_pid[a.pid].discard(appt_id)

    def active(self, pid: str) -> List[Appointment]:
        return sorted((self.appts[i] for i in self.by_pid.get(pid, ()) if self.appts[i].status != "CANCELLED"),
                      key=lambda a: a.start)

    def on_day(self, pid: str, day: int) -> List[Appointment]:
        return [a for a in self.active(pid) if a.start // DAY == day]

    def minutes_on_day(self, pid: str, day: int) -> int:
        return sum(a.end - a.start for a in self.on_day(pid, day))

    # ---- disponibilitat ----------------------------------------------------
    def avail_for(self, pid: str, day: int) -> List[Tuple[int, int]]:
        return self.avail.get(pid, {}).get(iso_wd(day), [])

    # ---- activitat/edifici -------------------------------------------------
    def activity(self, a: Appointment) -> Activity:
        return self.protocols[a.study].activities[a.act]

    def transfer(self, b1: str, b2: str) -> int:
        return self.transfer_same if b1 == b2 else self.transfer_diff

    def gap_between(self, a1: Activity, a2: Activity) -> int:
        """Mínim entre el final d'a1 i l'inici d'a2 (màxim de descans i trasllat, no es sumen)."""
        return max(a1.rest_after, self.transfer(a1.building, a2.building))

    def d0_of(self, pid: str) -> Optional[int]:
        p = self.participants[pid]
        proto = self.protocols[p.study]
        v, a = proto.anchor
        for ap in self.active(pid):
            if ap.visit == v and ap.act == a:
                return ap.day
        return None


# ---------------------------------------------------------------------------
def load_protocol(folder: str) -> Protocol:
    with open(os.path.join(folder, "protocol.yaml"), encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    visits = [Visit(r["visit_id"], r["nom"], int(r["dia_min"]), int(r["dia_max"]))
              for r in read_csv(os.path.join(folder, "visites.csv"))]
    acts: Dict[str, Activity] = {}
    for r in read_csv(os.path.join(folder, "activitats.csv")):
        a = Activity(r["activity_id"], r["nom"], int(r["durada_min"]),
                     [g for g in r["grups_simultanis"].split(";") if g], r["servei"], r.get("nota", ""))
        rules = (cfg.get("activity_rules") or {}).get(a.id, {})
        a.rest_after = int(rules.get("rest_after_min", 0))
        if "report" in rules:
            rp = rules["report"]
            a.report = (int(rp["days_after"]), hm2m(rp["at"]))
        acts[a.id] = a
    soa: Dict[str, Dict[str, str]] = {v.id: {} for v in visits}
    for r in read_csv(os.path.join(folder, "schedule_of_activities.csv")):
        for v in visits:
            soa[v.id][r["activity_id"]] = r[v.id].strip()
    rules_text = read_csv(os.path.join(folder, "regles.csv")) if os.path.exists(os.path.join(folder, "regles.csv")) else []
    return Protocol(cfg["id"], str(cfg.get("version", "")), cfg.get("title", cfg["id"]), visits, acts, soa, cfg,
                    rules_text, folder)


def load_world(root: str) -> World:
    w = World()
    data = os.path.join(root, "data")
    with open(os.path.join(data, "config.yaml"), encoding="utf-8") as fh:
        w.cfg = yaml.safe_load(fh)
    w.plan_start = abs_dt(date.fromisoformat(str(w.cfg["plan_start"])), "00:00")
    w.now = iso_to_abs(str(w.cfg.get("simulated_now", f"{w.cfg['plan_start']}T00:00")))
    w.buffer = int(w.cfg.get("resource_buffer_min", 10))
    w.transfer_same = int(w.cfg["transfer_min"]["same_building"])
    w.transfer_diff = int(w.cfg["transfer_min"]["different_building"])
    w.grid = int(w.cfg.get("grid_min", 5))

    # protocols: una carpeta per estudi
    sdir = os.path.join(root, "studies")
    for name in sorted(os.listdir(sdir)):
        f = os.path.join(sdir, name)
        if os.path.isdir(f) and os.path.exists(os.path.join(f, "protocol.yaml")):
            p = load_protocol(f)
            w.protocols[p.id] = p

    # recursos
    for r in read_csv(os.path.join(data, "recursos.csv")):
        w.resources[r["resource_id"]] = Resource(r["resource_id"], r["group_id"], r["nom"], r["edifici"])
        w.groups.setdefault(r["group_id"], []).append(r["resource_id"])
    for p in w.protocols.values():
        for a in p.activities.values():
            blds = {w.resources[rid].building for g in a.groups for rid in w.groups[g]}
            a.building = sorted(blds)[-1]       # tots els grups d'una activitat són a un sol edifici

    # calendari
    free: Dict[str, Dict[int, List[Tuple[int, int]]]] = defaultdict(lambda: defaultdict(list))
    for r in read_csv(os.path.join(data, "calendaris_2027.csv")):
        if r["status"] in ("FREE", "RESERVED"):
            d = date.fromisoformat(r["data"])
            s, e = abs_dt(d, r["inici"]), abs_dt(d, r["fi"])
            free[r["resource_id"]][d2o(d)].append((s, e))
    from .intervals import union
    for rid in free:
        for day in free[rid]:
            free[rid][day] = union(free[rid][day])
    w.cal = Calendar({k: dict(v) for k, v in free.items()})

    for r in read_csv(os.path.join(data, "tancaments.csv")):
        w.closures[d2o(date.fromisoformat(r["data"]))] = r["motiu"]

    # participants
    for r in read_csv(os.path.join(data, "participants.csv")):
        pid = r["participant_id"]
        w.participants[pid] = Participant(
            pid, r["study_id"], d2o(date.fromisoformat(r["d0_preferit"])), d2o(date.fromisoformat(r["d0_min"])),
            d2o(date.fromisoformat(r["d0_max"])), int(r["max_min_actius_dia"]), r["estat"],
            r["acompanyant_nps"].upper() == "YES", r["preferencia"], dict(r))
    for r in read_csv(os.path.join(data, "disponibilitat_participants.csv")):
        w.avail.setdefault(r["participant_id"], {}).setdefault(int(r["dia_setmana_iso"]), []).append(
            (hm2m(r["inici"]), hm2m(r["fi"])))

    w.clinical = read_csv(os.path.join(data, "registre_clinic_demo.csv"))
    w.incidents = read_csv(os.path.join(data, "incidencies.csv"))

    # cites inicials confirmades
    for r in read_csv(os.path.join(data, "cites_inicials.csv")):
        d = date.fromisoformat(r["data"])
        p = w.participants[r["participant_id"]]
        ap = Appointment(r["appointment_id"], r["participant_id"], p.study, r["visit_id"], r["activity_id"],
                         abs_dt(d, r["inici"]), abs_dt(d, r["fi"]), tuple(r["resource_ids"].split(";")),
                         r["status"])
        w.book(ap)
    return w
