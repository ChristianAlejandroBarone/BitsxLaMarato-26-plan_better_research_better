"""Aritmètica d'intervals semiobert [a, b) sobre enters."""
from typing import List, Tuple

Iv = Tuple[int, int]


def subtract(intervals: List[Iv], cuts: List[Iv]) -> List[Iv]:
    if not cuts:
        return list(intervals)
    cuts = sorted(cuts)
    out: List[Iv] = []
    for s, e in intervals:
        cur = s
        for cs, ce in cuts:
            if ce <= cur:
                continue
            if cs >= e:
                break
            if cs > cur:
                out.append((cur, cs))
            cur = max(cur, ce)
            if cur >= e:
                break
        if cur < e:
            out.append((cur, e))
    return out


def union(intervals: List[Iv]) -> List[Iv]:
    ivs = sorted(i for i in intervals if i[0] < i[1])
    out: List[Iv] = []
    for s, e in ivs:
        if out and s <= out[-1][1]:
            if e > out[-1][1]:
                out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


def intersect(a: List[Iv], b: List[Iv]) -> List[Iv]:
    out: List[Iv] = []
    i = j = 0
    while i < len(a) and j < len(b):
        s = max(a[i][0], b[j][0])
        e = min(a[i][1], b[j][1])
        if s < e:
            out.append((s, e))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out
