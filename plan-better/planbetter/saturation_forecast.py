"""Análisis proactivo de ocupación de recursos y riesgo de expiración de ventanas."""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List

from .timeutil import DAY, fmt_date
from .world import World


def analyze_capacity_risks(w: World, horizon_days: int = 21, saturation_threshold: float = 0.85) -> dict:
    """
    Analiza los próximos `horizon_days` desde `w.now` y devuelve:
      - resource_risks: recursos/servicios con ocupación >= saturation_threshold y recomendación concreta.
      - window_risks: participantes con citas PROPOSED a menos de 3 días de agotar su dmax legal.
    """
    start_day = w.now // DAY
    end_day = start_day + horizon_days

    # 1. Calcular capacidad total disponible vs. minutos reservados por recurso
    # Mapeo recurso -> servicio
    res_service: Dict[str, str] = {}
    for proto in w.protocols.values():
        for act in proto.activities.values():
            for g in act.groups:
                for rid in w.groups.get(g, []):
                    res_service[rid] = act.service

    resource_risks: List[dict] = []

    for rid, res_obj in sorted(w.resources.items()):
        total_avail_min = 0
        total_booked_min = 0
        peak_day = None
        peak_ratio = -1.0
        peak_free_min = 0

        for day in range(start_day, end_day + 1):
            if day in w.closures:
                continue
            base_slots = w.cal.base_free(rid, day)
            day_cap = sum(e - s for s, e in base_slots)
            if day_cap <= 0:
                continue

            free_gaps = w.cal.gaps(rid, day)
            day_free = sum(e - s for s, e in free_gaps)
            day_used = max(0, day_cap - day_free)

            total_avail_min += day_cap
            total_booked_min += day_used

            day_ratio = day_used / day_cap
            if day_ratio > peak_ratio:
                peak_ratio = day_ratio
                peak_day = day
                peak_free_min = day_free

        if total_avail_min == 0:
            continue

        occ_ratio = total_booked_min / total_avail_min
        if occ_ratio >= saturation_threshold or peak_ratio >= 0.95:
            peak_date_str = fmt_date(peak_day * DAY) if peak_day is not None else "N/A"
            svc_name = res_service.get(rid, "General")
            rec_msg = (
                f"Abrir 1 franja extraordinaria de {res_obj.name} ({svc_name}) "
                f"alrededor del {peak_date_str} (día pico al {round(peak_ratio * 100)}%, solo {peak_free_min} min libres)."
            )
            resource_risks.append(
                {
                    "resource_id": rid,
                    "recurso": res_obj.name,
                    "servicio": svc_name,
                    "ocupacion_pct": round(occ_ratio * 100, 1),
                    "dia_pico": peak_date_str,
                    "ocupacion_pico_pct": round(peak_ratio * 100, 1),
                    "recomendacion": rec_msg,
                }
            )

    # Ordenar de mayor a menor ocupación
    resource_risks.sort(key=lambda x: (x["ocupacion_pct"], x["ocupacion_pico_pct"]), reverse=True)

    # 2. Detectar participantes con citas PROPOSED a menos de 3 días de su dmax legal
    window_risks: List[dict] = []

    for pid, p in sorted(w.participants.items()):
        if p.status != "ACTIU":
            continue
        proto = w.protocols[p.study]
        d0_actual = w.d0_of(pid)

        for ap in w.active(pid):
            if ap.status != "PROPOSED":
                continue
            v_obj = proto.visit_by_id[ap.visit]
            # Si D0 está anclado, el límite legal es d0_actual + v.dmax; si no, p.d0_max + v.dmax
            d0_ref = d0_actual if d0_actual is not None else p.d0_max
            legal_max_day = d0_ref + v_obj.dmax
            margin_days = legal_max_day - ap.day

            if margin_days < 3:
                act_obj = proto.activities[ap.act]
                window_risks.append(
                    {
                        "pid": pid,
                        "estudio": p.study,
                        "cita_id": ap.id,
                        "visita": ap.visit,
                        "actividad": act_obj.name,
                        "fecha_programada": fmt_date(ap.start),
                        "fecha_limite_legal": fmt_date(legal_max_day * DAY),
                        "margen_dias": margin_days,
                        "alerta": (
                            f"Cita {ap.id} ({act_obj.name}) programada a {margin_days} día(s) del límite legal "
                            f"({fmt_date(legal_max_day * DAY)}). Priorizar confirmación del paciente."
                        ),
                    }
                )

    window_risks.sort(key=lambda x: x["margen_dias"])

    return {
        "horizon_days": horizon_days,
        "resource_risks": resource_risks,
        "window_risks": window_risks,
    }