"""Proves del planificador. Ús: python -m unittest discover -s tests -v   (des de l'arrel del projecte)"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from planbetter.planner import plan_all
from planbetter.timeutil import DAY, fmt_date
from planbetter.validator import validate_all
from planbetter.world import load_world


def build(strategy="compact"):
    w = load_world(ROOT)
    res = plan_all(w, strategy, "pref")
    return w, res


class BaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w, cls.res = build("compact")

    def test_all_participants_planned(self):
        for pid, r in self.res.items():
            self.assertTrue(r.ok, r.failure.text() if r.failure else pid)

    def test_no_rule_violations(self):
        v = validate_all(self.w, complete=True)
        self.assertEqual([], [f"{x.rule}: {x.msg}" for x in v])

    def test_both_strategies_valid(self):
        w, res = build("earliest")
        self.assertTrue(all(r.ok for r in res.values()))
        self.assertEqual([], validate_all(w, complete=True))

    def test_confirmed_appointments_untouched(self):
        self.assertEqual("2027-02-01", fmt_date(self.w.appts["AP001"].start))
        self.assertEqual(("NEU01", "CON01"), self.w.appts["AP001"].res)
        self.assertEqual("2027-02-02", fmt_date(self.w.appts["AP002"].start))
        self.assertEqual("CONFIRMED", self.w.appts["AP002"].status)

    def test_d0_inside_range_and_a09_on_d0(self):
        for pid, p in self.w.participants.items():
            d0 = self.w.d0_of(pid)
            self.assertTrue(p.d0_min <= d0 <= p.d0_max, pid)
            a09 = [a for a in self.w.active(pid) if a.visit == "B" and a.act == "A09"]
            self.assertEqual(1, len(a09))
            self.assertEqual(d0, a09[0].day)

    def test_visit_windows(self):
        proto = self.w.protocols["NEURO-RUTA-02"]
        for pid in self.w.participants:
            d0 = self.w.d0_of(pid)
            for a in self.w.active(pid):
                v = proto.visit_by_id[a.visit]
                self.assertTrue(d0 + v.dmin <= a.day <= d0 + v.dmax, f"{pid} {a.visit} {a.act}")

    def test_screening_a08_after_reports(self):
        """R04/R09, calculat a part del validador: A08 de S després dels informes d'A03 (+2d), A05 i A06 (+1d)."""
        for pid in self.w.participants:
            s = {a.act: a for a in self.w.active(pid) if a.visit == "S"}
            need = max((s["A03"].day + 2) * DAY + 480, (s["A05"].day + 1) * DAY + 480, (s["A06"].day + 1) * DAY + 480)
            self.assertGreaterEqual(s["A08"].start, need, pid)
            self.assertGreaterEqual(s["A02"].start, s["A03"].end, pid)
            self.assertTrue(all(s["A01"].end <= x.start for k, x in s.items() if k != "A01"), pid)
            if "A07" in s:
                self.assertNotEqual(s["A06"].day, s["A07"].day, pid)

    def test_tau_only_when_accepted(self):
        for pid, p in self.w.participants.items():
            has = any(a.act == "A07" for a in self.w.active(pid))
            self.assertEqual(p.attrs["accepta_tau"] == "YES" and p.attrs["elegible_tau"] == "YES", has, pid)

    def test_visits_in_order_and_closed_by_a10(self):
        proto = self.w.protocols["NEURO-RUTA-02"]
        for pid in self.w.participants:
            prev_end = 0
            for v in proto.visits:
                vs = [a for a in self.w.active(pid) if a.visit == v.id]
                self.assertTrue(vs)
                self.assertGreaterEqual(min(a.start for a in vs), prev_end, f"{pid} {v.id}")
                a10 = [a for a in vs if a.act == "A10"][0]
                self.assertEqual(max(a.end for a in vs), a10.end, f"{pid} {v.id}: A10 no és l'última")
                prev_end = a10.end

    def test_no_resource_overlap(self):
        per = {}
        for a in self.w.appts.values():
            for r in a.res:
                per.setdefault(r, []).append((a.start, a.end + self.w.buffer, a.id))
        for r, lst in per.items():
            lst.sort()
            for x, y in zip(lst, lst[1:]):
                self.assertLessEqual(x[1], y[0], f"{r}: {x[2]} i {y[2]}")

    def test_deterministic(self):
        w2, _ = build("compact")
        a = sorted((x.pid, x.visit, x.act, x.start, x.res) for x in self.w.appts.values())
        b = sorted((x.pid, x.visit, x.act, x.start, x.res) for x in w2.appts.values())
        self.assertEqual(a, b)


class ValidatorTests(unittest.TestCase):
    """El validador ha de detectar errors: si no, els tests anteriors no valdrien res."""

    def setUp(self):
        self.w, _ = build("compact")

    def test_detects_report_violation(self):
        w = self.w.copy()
        a08 = [a for a in w.active("P003") if a.visit == "S" and a.act == "A08"][0]
        a08.start -= 3 * DAY
        a08.end -= 3 * DAY
        self.assertTrue(validate_all(w, True))

    def test_detects_resource_overlap(self):
        w = self.w.copy()
        a = [x for x in w.active("P002") if x.visit == "S" and x.act == "A05"][0]
        a.start += 60
        a.end += 60
        self.assertTrue(validate_all(w, True))

    def test_detects_missing_activity(self):
        w = self.w.copy()
        w.cancel([a for a in w.active("P004") if a.visit == "W8" and a.act == "A05"][0].id)
        self.assertTrue([v for v in validate_all(w, True) if v.rule == "COBERTURA"])

    def test_detects_blocked_resource(self):
        w = self.w.copy()
        a = [x for x in w.active("P005") if x.visit == "S" and x.act == "A06"][0]
        w.cal.add_block(a.res[0], a.start - 10, a.end + 10)
        self.assertTrue(validate_all(w, True))


if __name__ == "__main__":
    unittest.main()
