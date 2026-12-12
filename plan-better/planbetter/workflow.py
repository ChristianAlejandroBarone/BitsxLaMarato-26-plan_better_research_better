"""Capa de servicios y flujos de negocio desacoplada de la interfaz (sin dependencias de UI)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from .incidents import IncidentResult, apply_alternative, run_scenario
from .models import Appointment, Participant, Protocol
from .storage import load_or_init_state, reset_to_baseline, save_state
from .timeutil import abs_dt, fmt_date, fmt_hm, d2o
from .saturation_forecast import analyze_capacity_risks
from .validator import Violation, validate_all
from .world import World


class PlanBetterService:
    """Fachada principal de lógica de negocio, RBAC, solicitudes, colisiones y persistencia."""

    def __init__(self, root: str):
        self.root = root
        self.world: World
        self.requests: List[dict]
        self.audit_log: List[dict]
        self.patient_notices: Dict[str, str]
        self.reload()

    # ==========================================================================
    # CICLO DE VIDA Y PERSISTENCIA
    # ==========================================================================
    def reload(self) -> None:
        self.world, self.requests, self.audit_log, self.patient_notices = load_or_init_state(self.root)

    def reset_demo(self) -> None:
        self.world, self.requests, self.audit_log, self.patient_notices = reset_to_baseline(self.root)

    def persist(self) -> None:
        save_state(
            self.root,
            self.world,
            self.requests,
            self.audit_log,
            self.patient_notices,
        )

    def log_event(self, actor_role: str, actor_name: str, action: str, detail: str) -> None:
        self.audit_log.insert(
            0,
            {
                "Fecha/Hora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "Rol": actor_role,
                "Usuario": actor_name,
                "Acción": action,
                "Detalle": detail,
            },
        )
        self.persist()

    # ==========================================================================
    # CONSULTAS Y REGLAS DE VISIBILIDAD (RBAC)
    # ==========================================================================
    def get_resource_services(self) -> Dict[str, str]:
        """Deduce el Servicio/Sección al que pertenece cada recurso según los protocolos cargados."""
        res_service: Dict[str, str] = {}
        for proto in self.world.protocols.values():
            for act in proto.activities.values():
                for g in act.groups:
                    for rid in self.world.groups.get(g, []):
                        res_service[rid] = act.service
        for rid in self.world.resources:
            res_service.setdefault(rid, "General")
        return res_service

    def get_all_services(self) -> List[str]:
        return sorted(set(self.get_resource_services().values()))

    def get_pending_requests_count(self) -> int:
        return sum(1 for r in self.requests if r["status"] == "PENDIENTE")

    def get_pending_appt_ids_for_patient(self, pid: str) -> Set[str]:
        return {
            r["appt_id"]
            for r in self.requests
            if r.get("pid") == pid and r["status"] == "PENDIENTE" and r.get("appt_id")
        }

    def get_visible_appointments(
        self,
        role: str,
        service: Optional[str] = None,
        res_id: Optional[str] = None,
        pid: Optional[str] = None,
    ) -> List[dict]:
        """Devuelve citas estructuradas filtradas estrictamente según el rol y contexto."""
        rows: List[dict] = []
        for ap in self.world.appts.values():
            if ap.status == "CANCELLED":
                continue
            proto = self.world.protocols[ap.study]
            act = proto.activities[ap.act]

            if role == "Responsable de Sección" and act.service != service:
                continue
            if role == "Profesional" and res_id not in ap.res:
                continue
            if role == "Participante" and ap.pid != pid:
                continue

            act_label = act.name if role != "Participante" else f"{act.name} (Edificio {act.building})"
            res_names = [
                f"{self.world.resources[r].name} ({r})"
                for r in ap.res
                if r in self.world.resources
            ]

            rows.append(
                {
                    "ID": ap.id,
                    "Participante": ap.pid,
                    "Estudio": ap.study,
                    "Visita": ap.visit,
                    "Actividad": act_label,
                    "Servicio": act.service,
                    "Fecha": fmt_date(ap.start),
                    "Inicio": fmt_hm(ap.start),
                    "Fin": fmt_hm(ap.end),
                    "Recursos_IDs": list(ap.res),
                    "Recursos": ", ".join(res_names),
                    "Estado": ap.status,
                    "Start_DT": f"{fmt_date(ap.start)} {fmt_hm(ap.start)}",
                    "End_DT": f"{fmt_date(ap.end)} {fmt_hm(ap.end)}",
                }
            )
        return rows

    def validate_schedule(self) -> List[Violation]:
        return validate_all(self.world, complete=True)

    def get_patient_protocol_progress(self, pid: str) -> dict:
        """Calcula el recorrido de visitas del paciente y sus datos clínicos asociados."""
        p_obj = self.world.participants[pid]
        proto = self.world.protocols[p_obj.study]
        p_appts = self.world.active(pid)

        by_visit: Dict[str, List[Appointment]] = {}
        for a in p_appts:
            by_visit.setdefault(a.visit, []).append(a)

        visits_summary = []
        for v in proto.visits:
            v_apps = by_visit.get(v.id, [])
            done = sum(1 for x in v_apps if x.status == "COMPLETED")
            total = len(v_apps)
            visits_summary.append(
                {
                    "visit_id": v.id,
                    "visit_name": v.name,
                    "done": done,
                    "total": total,
                    "completed": total > 0 and done == total,
                }
            )

        clinical_rows = [r for r in self.world.clinical if r.get("participant_id") == pid]
        draft_note = (
            f"Paciente {pid} ({p_obj.study}). Situación actual: {p_obj.status}.\n"
            f"Procedimientos: {', '.join(f'{a.visit}-{a.act} ({a.status})' for a in p_appts)}.\n"
            f"Revisión de seguridad: Verificar resultados de imagen y ausencia de efectos adversos activos antes de repetir administración."
        )

        return {
            "participant": p_obj,
            "protocol": proto,
            "appointments": p_appts,
            "visits_summary": visits_summary,
            "clinical_rows": clinical_rows,
            "draft_note": draft_note,
        }

    def get_capacity_forecast(self, horizon_days: int = 21, saturation_threshold: float = 0.85) -> dict:
        """Devuelve riesgos proactivos de saturación de recursos y ventanas legales próximas a expirar."""
        return analyze_capacity_risks(
            self.world,
            horizon_days=horizon_days,
            saturation_threshold=saturation_threshold,
        )

    # ==========================================================================
    # ACCIONES DE NEGOCIO: PARTICIPANTE
    # ==========================================================================
    def confirm_appointment(self, pid: str, appt_id: str) -> None:
        if appt_id in self.get_pending_appt_ids_for_patient(pid):
            raise ValueError("No se puede confirmar una cita con una solicitud de cambio pendiente.")
        ap = self.world.appts[appt_id]
        if ap.pid != pid:
            raise PermissionError("La cita no pertenece a este participante.")
        ap.status = "CONFIRMED"
        self.log_event("Participante", pid, "Cita Confirmada", f"Cita {appt_id}")

    def request_patient_change(
            self, pid: str, appt_id: str, preferred_date: date, preferred_slot: str, reason: str = ""
    ) -> str:
        ap = self.world.appts[appt_id]
        if ap.pid != pid:
            raise PermissionError("La cita no pertenece a este participante.")
        act_name = self.world.protocols[ap.study].activities[ap.act].name
        fecha_str = fmt_date(ap.start)

        req_id = f"PAC-{len(self.requests) + 1:03d}"
        pref_str = f"{preferred_date.isoformat()} ({preferred_slot})"

        self.requests.insert(
            0,
            {
                "id": req_id,
                "tipo": "SOLICITUD DE CAMBIO (PARTICIPANTE)",
                "status": "PENDIENTE",
                "created_at": datetime.now().strftime("%H:%M"),
                "pid": pid,
                "appt_id": appt_id,
                "preferencia_paciente": pref_str,
                "detalle": (
                    f"El participante {pid} solicita cambiar la cita {appt_id} "
                    f"({act_name} del {fecha_str}). Motivo: {reason or 'No especificado'}."
                ),
                "scenario": {
                    "scenario_id": req_id,
                    "type": "CANCEL_APPOINTMENT",
                    "target_id": pid,
                    "reference": appt_id,
                    "preferred_day": d2o(preferred_date),
                    "preferred_slot": preferred_slot,
                    "trigger_at": f"{fmt_date(self.world.now)}T{fmt_hm(self.world.now)}",
                    "accio": f"Cambio solicitado por {pid} (prefiere {pref_str})",
                },
            },
        )
        self.log_event("Participante", pid, "Solicitud Cambio Fecha", f"Cita {appt_id} -> prefiere {pref_str}")
        return req_id

    # ==========================================================================
    # ACCIONES DE NEGOCIO: RESPONSABLE DE SECCIÓN Y PROFESIONAL
    # ==========================================================================
    def block_resource(
        self, service_name: str, res_id: str, block_date: date, start_hm: str, end_hm: str, reason: str
    ) -> Dict[str, Any]:
        """Bloquea una franja en un recurso y genera alerta prioritaria a Coordinación si pisa citas."""
        res_obj = self.world.resources[res_id]
        res_lbl = f"{res_obj.name} ({res_obj.id})"
        s_abs = abs_dt(block_date, start_hm)
        e_abs = abs_dt(block_date, end_hm)

        self.world.cal.add_block(res_id, s_abs, e_abs)

        colliding = [
            ap
            for ap in self.world.appts.values()
            if ap.status != "CANCELLED" and res_id in ap.res and ap.start < e_abs and ap.end > s_abs
        ]

        if colliding:
            c_ids = ", ".join(f"{a.id} ({a.pid})" for a in colliding)
            req_id = f"COL-{len(self.requests) + 1:03d}"
            self.requests.insert(
                0,
                {
                    "id": req_id,
                    "tipo": "COLISIÓN POR BLOQUEO DE SECCIÓN",
                    "status": "PENDIENTE",
                    "created_at": datetime.now().strftime("%H:%M"),
                    "pid": colliding[0].pid,
                    "appt_id": colliding[0].id,
                    "detalle": (
                        f"Sección {service_name} bloqueó {res_lbl} el {block_date} ({start_hm}-{end_hm}) "
                        f"por '{reason}'. Afecta a {len(colliding)} cita(s): {c_ids}."
                    ),
                    "scenario": {
                        "scenario_id": req_id,
                        "type": "BLOCK_RESOURCE",
                        "target_id": res_id,
                        "data_o_periode": block_date.isoformat(),
                        "inici": start_hm,
                        "fi": end_hm,
                        "trigger_at": f"{fmt_date(self.world.now)}T{fmt_hm(self.world.now)}",
                        "accio": f"Bloqueo en {service_name}: {reason}",
                    },
                },
            )
            self.log_event(
                "Responsable Sección",
                service_name,
                "Bloqueo con Colisión",
                f"{res_lbl} ({block_date} {start_hm}-{end_hm}) pisa {c_ids}. Aviso enviado a Coordinación.",
            )
            return {"has_collision": True, "colliding": colliding, "req_id": req_id}

        self.log_event(
            "Responsable Sección",
            service_name,
            "Bloqueo sin Colisión",
            f"{res_lbl} ({block_date} {start_hm}-{end_hm}): {reason}",
        )
        return {"has_collision": False, "colliding": [], "req_id": None}

    def request_professional_reschedule(self, res_id: str, appt_id: str, reason: str) -> str:
        res_obj = self.world.resources[res_id]
        ap_obj = self.world.appts[appt_id]
        req_id = f"PROF-{len(self.requests) + 1:03d}"

        self.requests.insert(
            0,
            {
                "id": req_id,
                "tipo": "SOLICITUD PROFESIONAL",
                "status": "PENDIENTE",
                "created_at": datetime.now().strftime("%H:%M"),
                "pid": ap_obj.pid,
                "appt_id": appt_id,
                "detalle": (
                    f"El profesional {res_obj.name} solicita mover la cita {appt_id} "
                    f"({ap_obj.pid} - {ap_obj.visit}/{ap_obj.act}). Motivo: {reason}."
                ),
                "scenario": {
                    "scenario_id": req_id,
                    "type": "CANCEL_APPOINTMENT",
                    "target_id": ap_obj.pid,
                    "reference": appt_id,
                    "trigger_at": f"{fmt_date(self.world.now)}T{fmt_hm(self.world.now)}",
                    "accio": f"Solicitud profesional ({res_obj.name}): {reason}",
                },
            },
        )
        self.log_event("Profesional", res_obj.name, "Solicitud Reprogramación", f"Cita {appt_id}: {reason}")
        return req_id

    def save_clinical_note(self, res_id: str, pid: str, note_text: str) -> None:
        res_obj = self.world.resources[res_id]
        self.world.clinical.append(
            {
                "participant_id": pid,
                "autor": res_obj.name,
                "fecha": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "curso_clinico": note_text,
            }
        )
        self.log_event("Profesional", res_obj.name, "Curso Clínico Validado", f"Participante {pid}")

    # ==========================================================================
    # ACCIONES DE NEGOCIO: COORDINACIÓN (SIMULACIÓN, VALIDACIÓN Y RECHAZO)
    # ==========================================================================
    def evaluate_scenario(self, scenario: dict) -> IncidentResult:
        """
        Evalúa un escenario de incidencia o solicitud. Si incluye preferencia explícita de fecha/franja
        de un participante, inyecta una opción personalizada optimizada por CP-SAT.
        """
        res = run_scenario(self.world, scenario)

        pref_day = scenario.get("preferred_day")
        pref_slot = scenario.get("preferred_slot")
        if (pref_day is not None or pref_slot) and scenario.get("type") == "CANCEL_APPOINTMENT":
            pid = scenario["target_id"]
            appt_id = scenario.get("reference")
            w_pref = self.world.copy()
            if appt_id and appt_id in w_pref.appts:
                w_pref.cancel(appt_id, note=scenario.get("accio", ""))

            fixed = {
                (a.visit, a.act): a
                for a in w_pref.active(pid)
                if a.status in ("COMPLETED", "CONFIRMED")
            }
            for a in list(w_pref.active(pid)):
                if a.status == "PROPOSED":
                    w_pref.remove(a.id)

            plan_res = plan_participant_cpsat(
                w_pref,
                pid,
                strategy="compact",
                d0_order="pref",
                fixed=fixed,
                not_before=w_pref.now,
                preferred_day=pref_day,
                preferred_slot=pref_slot,
            )
            if plan_res.ok:
                from .incidents import Alternative

                before_active = self.world.active(pid)
                after_active = w_pref.active(pid)
                days_before = len({a.day for a in before_active})
                days_after = len({a.day for a in after_active})

                alt_pref = Alternative(
                    key="patient_preference",
                    labels=["Preferencia del Paciente (CP-SAT)"],
                    feasible=True,
                    world=w_pref,
                    changes=[
                        {
                            "pid": a.pid,
                            "visit": a.visit,
                            "act": a.act,
                            "old": None,
                            "new": {
                                "start": f"{fmt_date(a.start)} {fmt_hm(a.start)}",
                                "res": list(a.res),
                            },
                        }
                        for a in plan_res.appts
                    ],
                    failures={},
                    metrics={
                        "appointments_changed": len(plan_res.appts),
                        "confirmed_affected": 1 if appt_id else 0,
                        "other_participants_changed": len(
                            {a.pid for a in plan_res.appts if a.pid != pid}
                        ),
                        "days_before": days_before,
                        "days_after": days_after,
                        "wait_min_before": 0,
                        "wait_min_after": 0,
                        "max_delay_days": max(
                            (abs(a.day - pref_day) for a in plan_res.appts if a.pid == pid and pref_day is not None),
                            default=0,
                        ),
                    },
                )
                res.alternatives.insert(0, alt_pref)

        return res

    def apply_reprogramming(
        self, incident_result: IncidentResult, alt_key: str, source_request_id: Optional[str] = None
    ) -> None:
        alt = next(a for a in incident_result.alternatives if a.key == alt_key)
        title = " / ".join(alt.labels)

        self.world = apply_alternative(incident_result, alt_key, actor="Coordinación")

        if source_request_id:
            for req in self.requests:
                if req["id"] == source_request_id:
                    req["status"] = "RESUELTA"
                    if req.get("pid"):
                        self.patient_notices[req["pid"]] = (
                            f"✅ Tu solicitud sobre la cita {req['appt_id']} ha sido aprobada y reprogramada ({title})."
                        )

        self.log_event(
            "Coordinación",
            "Coord. Principal",
            "Alternativa Aplicada",
            f"Escenario {incident_result.scenario['scenario_id']} -> {title}",
        )

    def reject_request(self, request_id: str, reason: str = "") -> None:
        mot = reason.strip() or "No es posible acomodar el cambio dentro de las ventanas del protocolo."
        for req in self.requests:
            if req["id"] == request_id:
                req["status"] = "RECHAZADA"
                if req.get("pid"):
                    self.patient_notices[req["pid"]] = (
                        f"❌ Tu solicitud de cambio para la cita {req['appt_id']} ha sido rechazada: {mot}"
                    )
                break
        self.log_event("Coordinación", "Coord. Principal", "Solicitud Rechazada", f"{request_id}: {mot}")