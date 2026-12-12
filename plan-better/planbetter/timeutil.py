"""Temps en minuts absoluts: ordinal_del_dia * 1440 + minut_del_dia (hora local Europe/Madrid)."""
from datetime import date

DAY = 1440


def d2o(d: date) -> int:
    return d.toordinal()


def o2d(o: int) -> date:
    return date.fromordinal(o)


def hm2m(s: str) -> int:
    h, m = s.split(":")[:2]
    return int(h) * 60 + int(m)


def abs_dt(d: date, hm: str) -> int:
    return d2o(d) * DAY + hm2m(hm)


def iso_to_abs(s: str) -> int:
    """'2027-02-01T12:00' -> minuts absoluts."""
    dpart, tpart = s.split("T")
    return abs_dt(date.fromisoformat(dpart), tpart)


def day_of(a: int) -> int:
    return a // DAY


def fmt_hm(a: int) -> str:
    m = a % DAY
    return f"{m // 60:02d}:{m % 60:02d}"


def fmt_date(a: int) -> str:
    if a is None or a < DAY:
        return "Sense data vàlida"
    return o2d(a // DAY).isoformat()


def fmt_dt(a: int) -> str:
    return f"{fmt_date(a)} {fmt_hm(a)}"


def iso_wd(day: int) -> int:
    return o2d(day).isoweekday()


def ceil_to(x: int, g: int = 5) -> int:
    return -(-x // g) * g


def day_str(day: int) -> str:
    return o2d(day).isoformat()
