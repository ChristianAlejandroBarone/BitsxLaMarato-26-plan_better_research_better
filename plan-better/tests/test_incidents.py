"""Proves dels escenaris d'incidència E01-E06. Ús: python -m unittest discover -s tests -v"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from planbetter.incidents import _live, apply_alternative, prepare_base, run_scenario, snapshot
from planbetter.planner import plan_all
from planbetter.timeutil import DAY, abs_dt, iso_to_abs
from planbetter.validator import validate_all
from planbetter.world import load_world
from datetime import date


class ScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        w = load_world(ROOT)
        plan_all(w, "compact", "pref")
        cls.base = prepare_base(w)
        cls.snap = snapshot(cls.base)
        cls.sc = {s["scenario_id"]: s for s in w.incidents}
        cls.res = {sid: run_scenario(cls.base, s) for sid, s in cls.sc.items()}

    def alts(self, sid, feasible=True):
        return [a for a in self.res[sid].alternatives if a.feasible == feasible]

    # ---- propietats generals ----------------------------------------------
    def test_base_is_never_modified(self):
        self.assertEqual(self.snap, snapshot(self.base))

    def test_feasible_alternatives_break_no_rule(self):
        for sid, r in self.res.items():
            for a in r.alternatives:
                if a.feasible:
                    self.assertEqual([], [v.msg for v in _live(a.world, validate_all(a.world, True))], sid)

    def test_other_participants_are_hard_fixed(self):
        for sid, r in self.res.items():
            for a in r.alternatives:
                self.assertEqual(0, a.metrics["other_participants_changed"], f"{sid} {a.key}")

    def test_completed_appointments_preserved(self):
        trig = iso_to_abs(self.sc["E01"]["trigger_at"])
        for a in self.alts("E01"):
            for old in self.base.appts.values():
                if old.start < trig:
                    new = a.world.appts[old.id]
                    self.assertEqual((old.start, old.res), (new.start, new.res), old.id)

    def test_results_are_json_serializable(self):
        for r in self.res.values():
            json.dumps(r.to_dict())

    # ---- escenaris ---------------------------------------------------------
    def test_E01_mri_breakdown(self):
        r = self.res["E01"]
        self.assertTrue(r.feasible)
        self.assertIn("AP002", [a["id"] for a in r.affected])
        block_s, block_e = abs_dt(date(2027, 2, 2), "09:00"), abs_dt(date(2027, 2, 2), "13:00")
        for alt in self.alts("E01"):
            for a in alt.world.active("P001"):
                if "RM01" in a.res:
                    self.assertFalse(a.start < block_e and a.end + 10 > block_s, "cita dins la avaria")
        self.assertEqual("Menys canvis", r.alternatives[0].name)
        counts = [a.metrics["appointments_changed"] for a in r.alternatives]
        self.assertEqual(min(counts), counts[0])      # "menys canvis" és la que menys en fa

    def test_E02_consent_cancelled(self):
        r = self.res["E02"]
        self.assertTrue(r.feasible)
        for alt in self.alts("E02"):
            s = {a.act: a for a in alt.world.active("P001") if a.visit == "S"}
            self.assertTrue(all(s["A01"].end <= x.start for k, x in s.items() if k != "A01"))
            self.assertTrue(s["A01"].start >= iso_to_abs(self.sc["E02"]["trigger_at"]))
        self.assertEqual(1, r.alternatives[0].metrics["appointments_changed"])

    def test_E03_pet_down_is_a_capacity_conflict(self):
        r = self.res["E03"]
        self.assertFalse(r.feasible)
        al = r.capacity_alert
        self.assertEqual("RECURS", al["limiting"]["type"])
        self.assertEqual("PET", al["limiting"]["id"])
        self.assertGreaterEqual(al["capacity"]["extra_sessions_estimated"], 1)
        self.assertEqual(["P001", "P002"], sorted(x["pid"] for x in al["participants_at_risk"]))

    def test_E04_report_delay(self):
        r = self.res["E04"]
        self.assertTrue(r.feasible)
        for alt in self.alts("E04"):
            s = {a.act: a for a in alt.world.active("P001") if a.visit == "S"}
            self.assertGreaterEqual(s["A08"].start, (s["A05"].day + 1 + 3) * DAY + 480)
        self.assertEqual(2, r.alternatives[0].metrics["appointments_changed"])   # només A08 i A10

    def test_E05_limited_availability_is_infeasible_with_cause(self):
        r = self.res["E05"]
        self.assertFalse(r.feasible)
        al = r.capacity_alert
        self.assertEqual("PARTICIPANT", al["limiting"]["type"])
        self.assertEqual("P003", al["limiting"]["id"])
        d = al["capacity"]["participants"]["P003"][0]
        self.assertEqual("B", d["visit"])
        self.assertEqual(310, d["need_min"])
        self.assertEqual(240, d["best_min"])

    def test_E06_pet_block_detects_saturation(self):
        r = self.res["E06"]
        self.assertFalse(r.feasible)
        al = r.capacity_alert
        self.assertEqual("PET", al["limiting"]["id"])
        self.assertEqual(10, len(al["participants_at_risk"]))
        self.assertEqual(0, al["capacity"]["minutes_available_in_windows"])
        self.assertGreaterEqual(al["capacity"]["extra_sessions_estimated"], 10)
        self.assertIn("R11", al["no_automatic_changes"])

    # ---- confirmació per coordinació --------------------------------------
    def test_nothing_applied_until_coordination_confirms(self):
        r = self.res["E01"]
        new = apply_alternative(r, r.alternatives[0].key)
        self.assertNotEqual(snapshot(new), self.snap)
        self.assertEqual(self.snap, snapshot(self.base))
        self.assertEqual([], [v.msg for v in _live(new, validate_all(new, True))])
        self.assertTrue(all(a.status in ("CONFIRMED", "COMPLETED", "CANCELLED") for a in new.appts.values()))

    def test_cannot_apply_infeasible_alternative(self):
        r = self.res["E06"]
        with self.assertRaises(ValueError):
            apply_alternative(r, r.alternatives[0].key)


if __name__ == "__main__":
    unittest.main()
