"""Capa de servicios y flujos de negocio desacoplada de la interfaz (sin dependencias de UI)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from .saturation_forecast import analyze_capacity_risks
from .incidents import Alternative, IncidentResult, apply_alternative, run_scenario
from .models import Appointment
from .planner_cpsat import plan_participant_cpsat
from .storage import load_or_init_state, reset_to_baseline, save_state
from .timeutil import DAY, abs_dt, d2o, fmt_date, fmt_hm, hm2m, iso_wd, o2d
from .validator import Violation, validate_all
from .world import World

DAYS_ES = {1: "Lunes", 2: "Martes", 3: "Miércoles", 4: "Jueves", 5: "Viernes", 6: "Sábado", 7: "Domingo"}
DAYS_CA_REV = {1: "dilluns", 2: "dimarts", 3: "dimecres", 4: "dijous", 5: "divendres", 6: "dissabte", 7: "diumenge"}


class PlanBetterService:
    """Fachada principal de lógica de negocio, RBAC, solicitudes, colisiones, forecast y persistencia."""

    def __init__(self, root: str):
        self.root = root
        self.world: World
        self.requests: List[dict]
        self.audit_log: List[dict]
        self.patient_notices: Dict[str, str]
        self.user_notifs: List[dict] = []
        self.reload()

    # ==========================================================================
    # CICLO DE VIDA, RELOJ SIMULADO Y PERSISTENCIA
    # ==========================================================================
    def reload(self) -> None:
        self.world, self.requests, self.audit_log, self.patient_notices = load_or_init_state(self.root)
        self.sync_completed_appointments(persist_changes=False)

    def reset_demo(self, only_neuro_ruta: bool = True) -> None:
        self.world, self.requests, self.audit_log, self.patient_notices = reset_to_baseline(
            self.root, only_neuro_ruta=only_neuro_ruta
        )
        self.user_notifs = []
        self.sync_completed_appointments(persist_changes=True)

    def persist(self) -> None:
        save_state(
            self.root,
            self.world,
            self.requests,
            self.audit_log,
            self.patient_notices,
        )

    def sync_completed_appointments(self, persist_changes: bool = True) -> int:
        """Pasa automáticamente a COMPLETED las citas cuya hora de fin ya ha pasado respecto a world.now."""
        changed = 0
        for ap in self.world.appts.values():
            if ap.status in ("CONFIRMED", "PROPOSED") and ap.end <= self.world.now:
                ap.status = "COMPLETED"
                changed += 1
        if changed > 0 and persist_changes:
            self.persist()
        return changed

    def advance_time(self, delta_min: int) -> None:
        """Avanza el reloj simulado y marca como completadas las citas pasadas."""
        self.world.now += delta_min
        self.sync_completed_appointments(persist_changes=True)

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

    def push_notification(
        self, target_type: str, target_id: str, title: str, message: str, level: str = "info"
    ) -> None:
        """Registra una notificación para un Participante ('PID') o Profesional ('RES')."""
        self.user_notifs.insert(
            0,
            {
                "timestamp": datetime.now().strftime("%H:%M"),
                "target_type": target_type,
                "target_id": target_id,
                "title": title,
                "message": message,
                "level": level,
            },
        )

    def get_notifications_for(self, target_type: str, target_id: str) -> List[dict]:
        items = [
            n
            for n in self.user_notifs
            if n.get("target_type") == target_type and n.get("target_id") == target_id
        ]
        if target_type == "PID" and target_id in self.patient_notices:
            notice_txt = self.patient_notices[target_id]
            if not any(n["message"] == notice_txt for n in items):
                items.insert(
                    0,
                    {
                        "timestamp": "Reciente",
                        "target_type": "PID",
                        "target_id": target_id,
                        "title": "Aviso de Coordinación",
                        "message": notice_txt,
                        "level": "error" if notice_txt.startswith("❌") else "warning",
                    },
                )
        return items

    # ==========================================================================
    # FORECAST PROACTIVO, CONSULTAS Y REGLAS DE VISIBILIDAD (RBAC)
    # ==========================================================================
    def get_capacity_forecast(self, horizon_days: int = 21, saturation_threshold: float = 0.85) -> dict:
        """Devuelve riesgos proactivos de saturación de recursos y ventanas legales próximas a expirar."""
        return analyze_capacity_risks(
            self.world,
            horizon_days=horizon_days,
            saturation_threshold=saturation_threshold,
        )

    def get_resource_services(self) -> Dict[str, str]:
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

    def can_patient_confirm(self, pid: str, appt_id: str) -> Tuple[bool, str]:
        """Solo se puede confirmar en los 2 días (48h) previos a la cita y sin solicitud pendiente."""
        if appt_id in self.get_pending_appt_ids_for_patient(pid):
            return False, "Confirmación bloqueada mientras haya una solicitud de cambio pendiente."
        ap = self.world.appts[appt_id]
        if ap.status != "PROPOSED":
            return False, f"La cita ya está en estado {ap.status}."
        minutes_until = ap.start - self.world.now
        if 0 <= minutes_until <= 2 * DAY:
            return True, "Disponible para confirmar"
        days_left = max(1, minutes_until // DAY)
        return False, f"Confirmación disponible 2 días antes de la cita (faltan ~{days_left} días)"

    def get_visible_appointments(
        self,
        role: str,
        service: Optional[str] = None,
        res_id: Optional[str] = None,
        pid: Optional[str] = None,
    ) -> List[dict]:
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

        procedures_detail = [
            {
                "id": a.id,
                "visit": a.visit,
                "activity_name": proto.activities[a.act].name,
                "status": a.status,
                "date": fmt_date(a.start),
                "time": fmt_hm(a.start),
            }
            for a in p_appts
        ]

        clinical_rows = [r for r in self.world.clinical if r.get("participant_id") == pid]

        return {
            "participant": p_obj,
            "protocol": proto,
            "appointments": p_appts,
            "procedures_detail": procedures_detail,
            "visits_summary": visits_summary,
            "clinical_rows": clinical_rows,
        }

    # ==========================================================================
    # CONTINUIDAD CLÍNICA (E12) Y PLANTILLAS DINÁMICAS DESDE PROTOCOL.YAML
    # ==========================================================================
    def get_visit_capture_template(self, pid: str, visit_id: str, service: Optional[str] = None) -> Dict[str, Any]:
        """
        Genera la plantilla estructurada de recogida de datos a partir de `protocol.yaml`
        para la visita y servicio indicados, recuperando AE/CONMED activos (E12).
        """
        p_obj = self.world.participants[pid]
        proto = self.world.protocols[p_obj.study]
        visit_appts = [a for a in self.world.active(pid) if a.visit == visit_id]

        capture_cfg = getattr(proto, "capture", {}) or getattr(proto, "cfg", {}).get("capture", {})
        if not capture_cfg and isinstance(getattr(proto, "raw", None), dict):
            capture_cfg = proto.raw.get("capture", {})

        templates_by_service: Dict[str, List[dict]] = {}
        for srv_name, acts_dict in capture_cfg.items():
            if service and srv_name != service:
                continue
            for act_id, fields in acts_dict.items():
                matching_aps = [a for a in visit_appts if a.act == act_id]
                if not matching_aps:
                    continue
                act_obj = proto.activities[act_id]
                templates_by_service.setdefault(srv_name, []).append(
                    {
                        "activity_id": act_id,
                        "activity_name": act_obj.name,
                        "appt_id": matching_aps[0].id,
                        "status": matching_aps[0].status,
                        "fields": list(fields),
                    }
                )

        # Escenario E12: separar AE/CONMED activos (pendientes de revisión) de los cerrados (historial)
        all_records = [r for r in self.world.clinical if r.get("participant_id") == pid]
        active_items = [
            r for r in all_records if str(r.get("estat", "")).upper() in ("ACTIU", "VIGENT", "ACTIVO")
        ]
        closed_history = [
            r for r in all_records if str(r.get("estat", "")).upper() not in ("ACTIU", "VIGENT", "ACTIVO")
        ]

        return {
            "participant_id": pid,
            "study_id": proto.id,
            "visit_id": visit_id,
            "templates_by_service": templates_by_service,
            "active_clinical_items": active_items,
            "closed_clinical_history": closed_history,
        }

    def update_clinical_record_status(
            self,
            res_id: str,
            pid: str,
            record_id: str,
            new_status: str,
            review_note: str = "",
    ) -> bool:
        """
        Permite al profesional cerrar ('TANCAT') o mantener activo ('ACTIU') un evento adverso
        o medicación arrastrada de visitas previas (E12).
        """
        res_obj = self.world.resources.get(res_id)
        actor = res_obj.name if res_obj else res_id
        updated = False
        for row in self.world.clinical:
            if row.get("participant_id") == pid and row.get("record_id") == record_id:
                row["estat"] = new_status.upper()
                if review_note:
                    row["valor_sintetic"] = f"{row.get('valor_sintetic', '')} | Rev ({actor}): {review_note}"
                updated = True
                break
        if updated:
            self.log_event(
                "Profesional",
                actor,
                "Revisión Continuidad Clínica (E12)",
                f"{pid} · Registro {record_id} -> {new_status.upper()}",
            )
        return updated

    def submit_structured_visit_capture(
            self,
            res_id: str,
            pid: str,
            visit_id: str,
            activity_id: str,
            captured_fields: Dict[str, str],
            new_ae_description: str = "",
    ) -> dict:
        """Guarda los campos capturados según la plantilla del protocolo y crea nuevo AE activo si aplica."""
        res_obj = self.world.resources[res_id]
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        rec_id = f"REC-{len(self.world.clinical) + 1:03d}"

        formatted_vals = "; ".join(f"{k}: {v}" for k, v in captured_fields.items() if str(v).strip())
        entry = {
            "participant_id": pid,
            "visit_id": visit_id,
            "tipus": f"CAPTURE_{activity_id}",
            "record_id": rec_id,
            "valor_sintetic": formatted_vals or "Validado sin observaciones adicionales",
            "estat": "REGISTRAT",
            "autor": res_obj.name,
            "fecha": now_str,
        }
        self.world.clinical.append(entry)

        if new_ae_description.strip():
            ae_id = f"AE-{sum(1 for r in self.world.clinical if r.get('tipus') == 'AE') + 1:02d}"
            self.world.clinical.append(
                {
                    "participant_id": pid,
                    "visit_id": visit_id,
                    "tipus": "AE",
                    "record_id": ae_id,
                    "valor_sintetic": new_ae_description.strip(),
                    "estat": "ACTIU",
                    "autor": res_obj.name,
                    "fecha": now_str,
                }
            )

        self.log_event(
            "Profesional",
            res_obj.name,
            "Plantilla Visita Validada",
            f"{pid} ({visit_id}/{activity_id}) -> {rec_id}",
        )
        return entry

    # ==========================================================================
    # ACTIVACIÓN / REVOCACIÓN DINÁMICA DE PRUEBAS OPCIONALES (R06)
    # ==========================================================================
    def set_participant_optional_trial_status(
            self,
            actor_role: str,
            actor_name: str,
            pid: str,
            accepta_tau: bool,
            elegible_tau: bool,
    ) -> Dict[str, Any]:
        """
        Actualiza explícitamente la aceptación/elegibilidad del subestudio opcional (ej. PET Tau A07)
        y replanifica o cancela automáticamente las citas opcionales afectadas (Sección 02 / R06).
        """
        p_obj = self.world.participants[pid]
        old_acc = p_obj.attrs.get("accepta_tau", "NO")
        old_elg = p_obj.attrs.get("elegible_tau", "NO")

        new_acc = "YES" if accepta_tau else "NO"
        new_elg = "YES" if elegible_tau else "NO"
        p_obj.attrs["accepta_tau"] = new_acc
        p_obj.attrs["elegible_tau"] = new_elg

        proto = self.world.protocols[p_obj.study]
        optional_acts = set(getattr(proto, "cfg", {}).get("activation", {}).keys())
        if not optional_acts and isinstance(getattr(proto, "raw", None), dict):
            optional_acts = set(proto.raw.get("activation", {}).keys())

        cancelled_ids: List[str] = []
        scheduled_new = False

        if not (accepta_tau and elegible_tau):
            # Cancelar citas opcionales futuras si se revoca aceptación o no es elegible
            for ap in list(self.world.active(pid)):
                if ap.act in optional_acts and ap.status != "COMPLETED":
                    self.world.cancel(ap.id, note="Revocación o no elegibilidad subestudio opcional")
                    cancelled_ids.append(ap.id)
        else:
            # Si ahora acepta y es elegible, planificar las actividades opcionales que falten
            existing_pairs = {(a.visit, a.act) for a in self.world.active(pid)}
            missing_optional = False
            for v in proto.visits:
                for act_id in optional_acts:
                    if v.soa.get(act_id) == "O" and (v.id, act_id) not in existing_pairs:
                        missing_optional = True
            if missing_optional:
                fixed = {
                    (a.visit, a.act): a
                    for a in w_pref.active(pid)
                    if a.status == "COMPLETED" or (a.status == "CONFIRMED" and a.start < effective_not_before)
                }
                for a in list(w_pref.active(pid)):
                    if a.status == "PROPOSED" or (a.status == "CONFIRMED" and a.start >= effective_not_before):
                        w_pref.remove(a.id)
                res_plan = plan_participant_cpsat(
                    self.world,
                    pid,
                    strategy="compact",
                    d0_order="pref",
                    fixed=fixed,
                    not_before=self.world.now,
                )
                scheduled_new = res_plan.ok

        detail = (
            f"{pid}: accepta_tau {old_acc}->{new_acc}, elegible_tau {old_elg}->{new_elg}. "
            f"Canceladas: {cancelled_ids or 'ninguna'}. Nuevas planificadas: {'Sí' if scheduled_new else 'No'}."
        )
        self.log_event(actor_role, actor_name, "Cambio Estado Subestudio Opcional", detail)
        if cancelled_ids or scheduled_new:
            self.patient_notices[
                pid] = f"ℹ️ Se ha actualizado tu participación en el subestudio opcional ({new_acc}/{new_elg}). Revisa tu agenda."
            self.push_notification("PID", pid, "Actualización subestudio opcional", detail, level="info")

        return {
            "pid": pid,
            "accepta_tau": new_acc,
            "elegible_tau": new_elg,
            "cancelled_appts": cancelled_ids,
            "scheduled_new": scheduled_new,
        }

    # ==========================================================================
    # GOBERNANZA DE SECCIÓN Y ALERTA DE CALENDARIO DESACTUALIZADO (E07 / E08)
    # ==========================================================================
    def check_section_calendar_freshness(self, min_horizon_days: int = 30) -> List[dict]:
        """
        Escenario E08: detecta qué secciones/recursos no tienen disponibilidad cargada
        más allá de `min_horizon_days` desde `world.now`.
        """
        now_day = self.world.now // DAY
        target_day = now_day + min_horizon_days
        res_services = self.get_resource_services()

        service_max_day: Dict[str, int] = {srv: now_day for srv in self.get_all_services()}
        for key, val in self.world.cal.free.items():
            if isinstance(key, tuple):
                rid, day_ord = key[0], int(key[1])
                srv = res_services.get(rid, "General")
                if val and day_ord > service_max_day.get(srv, now_day):
                    service_max_day[srv] = day_ord
            else:
                rid = key
                srv = res_services.get(rid, "General")
                if isinstance(val, dict):
                    for day_ord, ivs in val.items():
                        if ivs and int(day_ord) > service_max_day.get(srv, now_day):
                            service_max_day[srv] = int(day_ord)
                elif isinstance(val, (list, tuple)):
                    for item in val:
                        if isinstance(item, (list, tuple)) and len(item) >= 2:
                            end_day = item[1] // DAY
                            if end_day > service_max_day.get(srv, now_day):
                                service_max_day[srv] = end_day

        statuses: List[dict] = []
        for srv, max_d in sorted(service_max_day.items()):
            days_covered = max(0, max_d - now_day)
            is_outdated = max_d < target_day
            statuses.append(
                {
                    "servicio": srv,
                    "cubierto_hasta": fmt_date(max_d * DAY),
                    "dias_horizonte": days_covered,
                    "estado": "DESACTUALIZADO" if is_outdated else "AL DÍA",
                    "requiere_alerta": is_outdated,
                }
            )
        return statuses

    def send_section_calendar_reminder(self, service_name: str, escalate_to_coord: bool = False) -> str:
        """Registra recordatorio al Responsable de Sección o lo escala a Coordinación (E08)."""
        action = "Escalado Calendario Desactualizado (E08)" if escalate_to_coord else "Recordatorio Actualización Calendario (E08)"
        detail = (
            f"La sección {service_name} no ha publicado franjas FREE para el próximo mes. "
            f"{'Escalado a Coordinación para intervención.' if escalate_to_coord else 'Recordatorio enviado al responsable.'}"
        )
        self.log_event("Coordinación", "Monitor Gobernanza", action, detail)
        if escalate_to_coord:
            req_id = f"GOV-{len(self.requests) + 1:03d}"
            self.requests.insert(
                0,
                {
                    "id": req_id,
                    "tipo": "ALERTA GOBERNANZA: CALENDARIO DESACTUALIZADO (E08)",
                    "status": "PENDIENTE",
                    "created_at": datetime.now().strftime("%H:%M"),
                    "pid": "",
                    "appt_id": "",
                    "detalle": detail,
                    "scenario": {
                        "scenario_id": req_id,
                        "type": "INFO_ONLY",
                        "target_id": service_name,
                        "trigger_at": f"{fmt_date(self.world.now)}T{fmt_hm(self.world.now)}",
                        "accio": detail,
                    },
                },
            )
            return req_id
        return ""

    def modify_resource_future_availability(
            self,
            service_name: str,
            res_id: str,
            target_date: date,
            new_start_hm: str,
            new_end_hm: str,
    ) -> Dict[str, Any]:
        """
        Escenario E07: un responsable de sección recorta o modifica la franja futura de un recurso
        y detecta automáticamente si afecta a citas propuestas o confirmadas sin confirmar conflictos.
        """
        res_obj = self.world.resources[res_id]
        day_ord = d2o(target_date)
        day_start = day_ord * DAY
        day_end = (day_ord + 1) * DAY
        new_s = abs_dt(target_date, new_start_hm)
        new_e = abs_dt(target_date, new_end_hm)

        # Sustituir franjas FREE de ese día para el recurso por la nueva ventana
        if (res_id, day_ord) in self.world.cal.free or any(isinstance(k, tuple) for k in self.world.cal.free):
            self.world.cal.free[(res_id, day_ord)] = [(new_s, new_e)] if new_e > new_s else []
        else:
            existing_free = self.world.cal.free.get(res_id, [])
            if isinstance(existing_free, dict):
                existing_free[day_ord] = [(new_s, new_e)] if new_e > new_s else []
            else:
                filtered = [iv for iv in existing_free if iv[1] <= day_start or iv[0] >= day_end]
                if new_e > new_s:
                    filtered.append((new_s, new_e))
                filtered.sort()
                self.world.cal.free[res_id] = filtered

        # Detectar citas que quedan fuera de la nueva disponibilidad
        affected_appts = [
            ap
            for ap in self.world.appts.values()
            if ap.status != "CANCELLED"
               and res_id in ap.res
               and ap.day == day_ord
               and (ap.start < new_s or ap.end > new_e)
        ]

        detail = (
            f"Sección {service_name} modificó disponibilidad de {res_obj.name} ({res_id}) "
            f"el {target_date.isoformat()} a [{new_start_hm}-{new_end_hm}]. "
            f"Citas en conflicto detectadas: {len(affected_appts)}."
        )
        self.log_event("Responsable Sección", service_name, "Modificación Disponibilidad Futura (E07)", detail)

        req_id = None
        if affected_appts:
            req_id = f"SEC-MOD-{len(self.requests) + 1:03d}"
            c_ids = ", ".join(f"{a.id} ({a.pid})" for a in affected_appts)
            self.requests.insert(
                0,
                {
                    "id": req_id,
                    "tipo": "CONFLICTO POR CAMBIO DE DISPONIBILIDAD (E07)",
                    "status": "PENDIENTE",
                    "created_at": datetime.now().strftime("%H:%M"),
                    "pid": affected_appts[0].pid,
                    "appt_id": affected_appts[0].id,
                    "detalle": f"{detail} Citas afectadas: {c_ids}.",
                    "scenario": {
                        "scenario_id": req_id,
                        "type": "CANCEL_APPOINTMENT",
                        "target_id": affected_appts[0].pid,
                        "reference": affected_appts[0].id,
                        "trigger_at": f"{fmt_date(self.world.now)}T{fmt_hm(self.world.now)}",
                        "accio": detail,
                    },
                },
            )

        return {
            "res_id": res_id,
            "date": target_date.isoformat(),
            "new_window": f"{new_start_hm}-{new_end_hm}",
            "has_conflict": bool(affected_appts),
            "affected_appts": affected_appts,
            "req_id": req_id,
        }

    # ==========================================================================
    # RANKING MULTI-CRITERIO (P01) Y TRASLADOS EDIFICIO A/B (R08)
    # ==========================================================================
    def rank_alternatives_by_priority(
            self,
            incident_result: IncidentResult,
            priority: str = "min_days",
    ) -> List[Dict[str, Any]]:
        """
        Evalúa y ordena las alternativas según el criterio elegido por Coordinación (Regla P01)
        y calcula el tiempo total de traslado entre Edificio A y Edificio B (Regla R08).
        `priority`: 'min_days' | 'earliest' | 'least_disruption'
        """
        ranked: List[Dict[str, Any]] = []
        for alt in incident_result.alternatives:
            m = alt.metrics
            # Calcular minutos de traslado entre edificios (5 min mismo edificio, 15 min A<->B)
            transfer_min = 0
            if alt.world is not None:
                by_pid_day: Dict[Tuple[str, int], List[Appointment]] = {}
                for ap in alt.world.appts.values():
                    if ap.status != "CANCELLED":
                        by_pid_day.setdefault((ap.pid, ap.day), []).append(ap)
                for ap_list in by_pid_day.values():
                    ap_list.sort(key=lambda x: x.start)
                    for prev_ap, next_ap in zip(ap_list, ap_list[1:]):
                        b1 = alt.world.protocols[prev_ap.study].activities[prev_ap.act].building
                        b2 = alt.world.protocols[next_ap.study].activities[next_ap.act].building
                        transfer_min += 5 if b1 == b2 else 15

            m["transfer_min_after"] = transfer_min

            if not alt.feasible:
                score = (1, 999999)
            elif priority == "earliest":
                score = (0, m.get("max_delay_days", 0), m.get("appointments_changed", 0))
            elif priority == "least_disruption":
                score = (
                    0,
                    m.get("other_participants_changed", 0),
                    m.get("confirmed_affected", 0),
                    m.get("appointments_changed", 0),
                )
            else:  # 'min_days' (por defecto)
                score = (
                    0,
                    m.get("days_after", 0),
                    m.get("wait_min_after", 0) + transfer_min,
                    m.get("max_delay_days", 0),
                )

            ranked.append({"alternative": alt, "score": score, "transfer_min": transfer_min, "recommended": False})

        ranked.sort(key=lambda item: item["score"])
        for item in ranked:
            if item["alternative"].feasible:
                item["recommended"] = True
                break
        return ranked

    # ==========================================================================
    # ACCIONES DE NEGOCIO: PARTICIPANTE
    # ==========================================================================
    def confirm_appointment(self, pid: str, appt_id: str) -> None:
        allowed, reason = self.can_patient_confirm(pid, appt_id)
        if not allowed:
            raise ValueError(reason)
        ap = self.world.appts[appt_id]
        if ap.pid != pid:
            raise PermissionError("La cita no pertenece a este participante.")
        ap.status = "CONFIRMED"
        self.log_event("Participante", pid, "Cita Confirmada", f"Cita {appt_id}")

    def request_patient_change(
        self,
        pid: str,
        appt_id: str,
        preferred_options: List[Tuple[date, str]],
        reason: str = "",
    ) -> str:
        """Registra una solicitud de cambio con múltiples opciones de fecha y franja."""
        ap = self.world.appts[appt_id]
        if ap.pid != pid:
            raise PermissionError("La cita no pertenece a este participante.")
        act_name = self.world.protocols[ap.study].activities[ap.act].name
        fecha_str = fmt_date(ap.start)

        req_id = f"PAC-{len(self.requests) + 1:03d}"
        pref_lines = [
            f"- **Opción {i + 1}:** {d.isoformat()} ({slot})"
            for i, (d, slot) in enumerate(preferred_options)
        ]
        pref_str = "\n".join(pref_lines)

        first_day = d2o(preferred_options[0][0]) if preferred_options else None
        first_slot = preferred_options[0][1] if preferred_options else None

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
                    "preferred_day": first_day,
                    "preferred_slot": first_slot,
                    "trigger_at": f"{fmt_date(self.world.now)}T{fmt_hm(self.world.now)}",
                    "accio": f"Cambio solicitado por {pid} ({len(preferred_options)} opciones)",
                },
            },
        )
        self.log_event(
            "Participante",
            pid,
            "Solicitud Cambio Fecha",
            f"Cita {appt_id} ({len(preferred_options)} opciones propuestas)",
        )
        return req_id

    def update_patient_availability(
        self, pid: str, weekdays: List[int], start_hm: str, end_hm: str
    ) -> List[Appointment]:
        """Actualiza la disponibilidad semanal del paciente y avisa a Coordinación si choca con citas."""
        s_min = hm2m(start_hm)
        e_min = hm2m(end_hm)
        new_map = {wd: [(s_min, e_min)] for wd in weekdays}
        self.world.avail[pid] = new_map

        conflicts = [
            ap
            for ap in self.world.active(pid)
            if ap.status != "COMPLETED"
            and ap.start >= self.world.now
            and (iso_wd(ap.day) not in new_map or (ap.start % DAY) < s_min or (ap.end % DAY) > e_min)
        ]

        days_txt = ", ".join(DAYS_ES[d] for d in sorted(weekdays))
        if conflicts:
            c_list = ", ".join(f"{a.id} ({fmt_date(a.start)})" for a in conflicts)
            req_id = f"AVAIL-{len(self.requests) + 1:03d}"
            days_ca = " i ".join(DAYS_CA_REV[d] for d in sorted(weekdays))
            self.requests.insert(
                0,
                {
                    "id": req_id,
                    "tipo": "CAMBIO DISPONIBILIDAD PARTICIPANTE (CON CONFLICTO)",
                    "status": "PENDIENTE",
                    "created_at": datetime.now().strftime("%H:%M"),
                    "pid": pid,
                    "appt_id": conflicts[0].id,
                    "detalle": (
                        f"{pid} actualizó su disponibilidad a {days_txt} ({start_hm}-{end_hm}). "
                        f"Choca con {len(conflicts)} cita(s): {c_list}."
                    ),
                    "scenario": {
                        "scenario_id": req_id,
                        "type": "LIMIT_AVAILABILITY",
                        "target_id": pid,
                        "trigger_at": f"{fmt_date(self.world.now)}T{fmt_hm(self.world.now)}",
                        "accio": f"només {days_ca} {start_hm}-{end_hm}",
                    },
                },
            )

        self.log_event(
            "Participante",
            pid,
            "Actualización Disponibilidad",
            f"{days_txt} ({start_hm}-{end_hm}). Conflictos: {len(conflicts)}",
        )
        return conflicts

    def update_patient_preferences(
        self, pid: str, preference: str, companion: bool, extra_note: str = ""
    ) -> bool:
        """Actualiza las preferencias de visita del participante y avisa a Coordinación si hay citas futuras."""
        p_obj = self.world.participants[pid]
        old_pref = p_obj.preference
        p_obj.preference = preference
        p_obj.companion = companion
        p_obj.attrs["nota_preferencia"] = extra_note

        future_proposed = [
            a for a in self.world.active(pid) if a.status == "PROPOSED" and a.start > self.world.now
        ]
        if future_proposed:
            req_id = f"PREF-{len(self.requests) + 1:03d}"
            self.requests.insert(
                0,
                {
                    "id": req_id,
                    "tipo": "ACTUALIZACIÓN DE PREFERENCIAS (PARTICIPANTE)",
                    "status": "PENDIENTE",
                    "created_at": datetime.now().strftime("%H:%M"),
                    "pid": pid,
                    "appt_id": future_proposed[0].id,
                    "preferencia_paciente": (
                        f"- **Preferencia:** {preference}\n"
                        f"- **Acompañante:** {'Sí' if companion else 'No'}\n"
                        f"- **Nota:** {extra_note or 'Ninguna'}"
                    ),
                    "detalle": (
                        f"El participante {pid} actualizó sus preferencias de visita ('{preference}'). "
                        f"Tiene {len(future_proposed)} cita(s) futuras pendientes."
                    ),
                    "scenario": {
                        "scenario_id": req_id,
                        "type": "CANCEL_APPOINTMENT",
                        "target_id": pid,
                        "reference": future_proposed[0].id,
                        "trigger_at": f"{fmt_date(self.world.now)}T{fmt_hm(self.world.now)}",
                        "accio": f"Reoptimizar según nueva preferencia de {pid}: {preference}",
                    },
                },
            )

        self.log_event(
            "Participante",
            pid,
            "Cambio Preferencias Visita",
            f"'{old_pref}' -> '{preference}' | Acompañante: {'Sí' if companion else 'No'}",
        )
        return bool(future_proposed)

    # ==========================================================================
    # ACCIONES DE NEGOCIO: RESPONSABLE DE SECCIÓN Y PROFESIONAL
    # ==========================================================================
    def block_resource(
        self, service_name: str, res_id: str, block_date: date, start_hm: str, end_hm: str, reason: str
    ) -> Dict[str, Any]:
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
                "res_id": res_id,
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

    def save_structured_clinical_note(
        self, res_id: str, pid: str, safety_status: str, ae_status: str, observations: str
    ) -> dict:
        res_obj = self.world.resources[res_id]
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        summary = f"Seguridad: {safety_status} | Eventos Adversos: {ae_status} | Observaciones: {observations}"

        self.world.clinical.append(
            {
                "participant_id": pid,
                "autor": res_obj.name,
                "fecha": now_str,
                "seguridad": safety_status,
                "eventos_adversos": ae_status,
                "curso_clinico": summary,
            }
        )
        self.log_event("Profesional", res_obj.name, "Curso Clínico Validado", f"Participante {pid}")
        return {
            "author": res_obj.name,
            "updated_at": now_str,
            "safety": safety_status,
            "ae": ae_status,
            "obs": observations,
        }

    # ==========================================================================
    # ACCIONES DE NEGOCIO: COORDINACIÓN (SIMULACIÓN, NO-SHOW, VALIDACIÓN Y RECHAZO)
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

            effective_not_before = w_pref.now
            if pref_day is not None:
                effective_not_before = max(effective_not_before, int(pref_day) * DAY)
                wd = iso_wd(int(pref_day))
                slot_str = str(pref_slot or "")
                if "08:00 - 11:00" in slot_str:
                    w_pref.avail[pid] = {wd: [(480, 660)]}
                elif "11:00 - 14:00" in slot_str:
                    w_pref.avail[pid] = {wd: [(660, 840)]}
                else:
                    w_pref.avail[pid] = {wd: [(480, 840)]}

            plan_res = plan_participant_cpsat(
                w_pref,
                pid,
                strategy="compact",
                d0_order="pref",
                fixed=fixed,
                not_before=effective_not_before,
            )
            if plan_res.ok:
                before_active = self.world.active(pid)
                after_active = w_pref.active(pid)
                days_before = len({a.day for a in before_active})
                days_after = len({a.day for a in after_active})

                alt_pref = Alternative(
                    key="patient_preference",
                    name="Preferencia del Paciente (CP-SAT)",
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
                    unresolved=[],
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

    def evaluate_noshow(self, appt_id: str) -> IncidentResult:
        """Simula una incomparecencia (No-Show) en una cita pasada y recalcula desde w.now."""
        w_noshow = self.world.copy()
        ap_target = w_noshow.appts[appt_id]

        # 1. Reactivar la cita pasada como PROPOSED y moverla al presente simulado
        # para que el planificador no calcule ventanas con ordinal <= 0 en el pasado.
        dur = ap_target.end - ap_target.start
        ap_target.status = "PROPOSED"
        ap_target.start = w_noshow.now
        ap_target.end = w_noshow.now + dur

        # 2. Actualizar fechas base del participante si eran anteriores a w_noshow.now
        p_obj = w_noshow.participants[ap_target.pid]
        today_str = fmt_date(w_noshow.now)
        for k in ("screening_date", "start_date", "enrollment_date", "data_inici", "anchor_date"):
            if k in p_obj.attrs and isinstance(p_obj.attrs[k], str) and p_obj.attrs[k] < today_str:
                p_obj.attrs[k] = today_str

        # 3. Liberar también citas posteriores CONFIRMED del participante para que puedan desplazarse
        for other_ap in list(w_noshow.appts.values()):
            if (
                    other_ap.pid == ap_target.pid
                    and other_ap.id != appt_id
                    and other_ap.status == "CONFIRMED"
                    and other_ap.start >= w_noshow.now
            ):
                other_ap.status = "PROPOSED"

        act_name = self.world.protocols[ap_target.study].activities[ap_target.act].name
        sc_noshow = {
            "scenario_id": f"NOSHOW_{appt_id}",
            "type": "CANCEL_APPOINTMENT",
            "target_id": ap_target.pid,
            "reference": appt_id,
            "trigger_at": f"{today_str}T{fmt_hm(w_noshow.now)}",
            "accio": (
                f"Incomparecencia (No-Show) de {ap_target.pid} en {appt_id} ({act_name}). "
                "Recálculo de prueba y citas dependientes."
            ),
        }
        self.log_event(
            "Coordinación",
            "Coord. Principal",
            "No-Show Reportado",
            f"{ap_target.pid} no asistió a {appt_id}. Calculando alternativas.",
        )
        return run_scenario(w_noshow, sc_noshow)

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
                    req["resolucion"] = f"Aprobada y reprogramada ({title})"

        for ch in alt.changes:
            pid = ch["pid"]
            old_txt = ch["old"]["start"] if ch["old"] else "Sin cita previa"
            new_txt = f"{ch['new']['start']} ({', '.join(ch['new']['res'])})" if ch["new"] else "Pendiente"
            detail = f"Visita {ch['visit']}/{ch['act']}: {old_txt} → {new_txt}"

            msg_pac = f"Coordinación ha reprogramado tu prueba ({detail}) bajo la opción '{title}'."
            self.patient_notices[pid] = f"✅ {msg_pac}"
            self.push_notification("PID", pid, f"📅 Cambio en tu agenda ({title})", msg_pac, level="warning")

            res_involved = set()
            if ch["old"]:
                res_involved.update(ch["old"]["res"])
            if ch["new"]:
                res_involved.update(ch["new"]["res"])
            for rid in res_involved:
                self.push_notification(
                    "RES",
                    rid,
                    f"🩺 Cambio en agenda de paciente {pid}",
                    f"Se ha modificado la cita {detail} ({title}).",
                    level="warning",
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
                req["resolucion"] = f"Rechazada: {mot}"
                if req.get("pid"):
                    msg = f"❌ Tu solicitud de cambio para la cita {req['appt_id']} ha sido rechazada: {mot}"
                    self.patient_notices[req["pid"]] = msg
                    self.push_notification("PID", req["pid"], f"❌ Solicitud {request_id} rechazada", msg, level="error")
                if req.get("res_id"):
                    self.push_notification(
                        "RES",
                        req["res_id"],
                        f"❌ Solicitud {request_id} rechazada",
                        f"Motivo: {mot}",
                        level="error",
                    )
                break
        self.log_event("Coordinación", "Coord. Principal", "Solicitud Rechazada", f"{request_id}: {mot}")