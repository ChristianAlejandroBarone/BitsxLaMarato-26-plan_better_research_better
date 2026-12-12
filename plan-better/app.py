import os
import sys
from datetime import datetime, date, timedelta
import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from planbetter.world import load_world
from planbetter.planner import plan_all
from planbetter.incidents import run_scenario, apply_alternative
from planbetter.validator import validate_all
from planbetter.timeutil import fmt_date, fmt_hm, abs_dt

st.set_page_config(page_title="Plan Better - Unitat de Memòria", layout="wide")

# ==============================================================================
# 1. INICIALIZACIÓN DE ESTADO, SOLICITUDES Y AUDITORÍA
# ==============================================================================
if "world" not in st.session_state:
    w_raw = load_world(ROOT)
    # Las citas de cites_inicials.csv entran como CONFIRMED; las generadas por plan_all entran como PROPOSED
    # para que el participante pueda confirmarlas desde su portal y Coordinación vea ambos estados.
    plan_all(w_raw, strategy="compact", d0_order="pref", status="PROPOSED")
    st.session_state.world = w_raw
    st.session_state.audit_log = []
    st.session_state.requests = []
    st.session_state.patient_notices = {}

w = st.session_state.world


def log_event(actor_role: str, actor_name: str, action: str, detail: str):
    st.session_state.audit_log.insert(0, {
        "Fecha/Hora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "Rol": actor_role,
        "Usuario": actor_name,
        "Acción": action,
        "Detalle": detail
    })


def get_resource_services(world) -> dict[str, str]:
    res_service = {}
    for proto in world.protocols.values():
        for act in proto.activities.values():
            for g in act.groups:
                for rid in world.groups.get(g, []):
                    res_service[rid] = act.service
    for rid in world.resources:
        res_service.setdefault(rid, "General")
    return res_service


RES_SERVICES = get_resource_services(w)
ALL_SERVICES = sorted(set(RES_SERVICES.values()))

# ==============================================================================
# 2. SELECTOR DE ROL Y VISIBILIDAD (RBAC)
# ==============================================================================
st.sidebar.title("🏥 Plan Better")
st.sidebar.caption("Unitat de Memòria · Sant Pau")

pending_count = svc.get_pending_requests_count()
forecast_data = svc.get_capacity_forecast(horizon_days=21, saturation_threshold=0.85)
risk_count = len(forecast_data["resource_risks"]) + len(forecast_data["window_risks"])

if pending_count > 0:
    st.sidebar.warning(f"🔔 {pending_count} solicitud(es)/colisión(es) pendientes en Coordinación")
if risk_count > 0:
    st.sidebar.error(f"📈 {risk_count} alerta(s) proactivas de capacidad/ventana")

role = st.sidebar.selectbox(
    "Rol activo (Demo RBAC):",
    ["Coordinación", "Responsable de Sección", "Profesional", "Participante"]
)

selected_service = None
selected_res_id = None
selected_pid = None

if role == "Responsable de Sección":
    selected_service = st.sidebar.selectbox("Tu Sección / Servicio:", ALL_SERVICES)
elif role == "Profesional":
    res_options = {f"{r.name} ({r.id})": r.id for r in w.resources.values()}
    label = st.sidebar.selectbox("Tu Perfil / Agenda:", list(res_options.keys()))
    selected_res_id = res_options[label]
elif role == "Participante":
    selected_pid = st.sidebar.selectbox("Participante:", sorted(w.participants.keys()))

st.sidebar.divider()
if role == "Coordinación":
    st.sidebar.info("Acceso global: todas las agendas, simulación de escenarios, bandeja de solicitudes y auditoría.")
elif role == "Responsable de Sección":
    st.sidebar.info(f"Visibilidad limitada a **{selected_service}**. Bloqueos notifican colisiones a Coordinación.")
elif role == "Profesional":
    st.sidebar.info("Visibilidad de tus citas asignadas y acceso clínico completo a tus pacientes.")
elif role == "Participante":
    st.sidebar.info("Agenda personal, solicitud de cambio de fecha y preguntas frecuentes autorizadas.")


def get_visible_appointments(world, role, service=None, res_id=None, pid=None) -> pd.DataFrame:
    rows = []
    for ap in world.appts.values():
        if ap.status == "CANCELLED":
            continue
        proto = world.protocols[ap.study]
        act = proto.activities[ap.act]

        if role == "Responsable de Sección" and act.service != service:
            continue
        if role == "Profesional" and res_id not in ap.res:
            continue
        if role == "Participante" and ap.pid != pid:
            continue

        act_label = act.name if role != "Participante" else f"{act.name} (Edificio {act.building})"
        res_names = [f"{w.resources[r].name} ({r})" for r in ap.res if r in w.resources]

        rows.append({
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
            "raw": ap
        })
    return pd.DataFrame(rows)


def render_incident_result(res, source_request_id: str = None, state_key_to_clear: str = "sim_panel_res"):
    """Renderiza el resultado de incidents.run_scenario y limpia las opciones al aplicar."""
    st.markdown(f"#### Diagnóstico del Motor (`{res.scenario['scenario_id']}`)")
    for n in res.notes:
        st.caption(f"• {n}")

    if res.affected:
        with st.expander(f"Ver {len(res.affected)} cita(s) afectada(s) directamente", expanded=False):
            st.dataframe(pd.DataFrame(res.affected), use_container_width=True)

    if res.capacity_alert:
        st.error(f"🚨 **ALERTA DE CAPACIDAD:** {res.capacity_alert['message']}")
        st.caption(res.capacity_alert["no_automatic_changes"])

    if not res.alternatives:
        st.warning("No se han podido generar alternativas automáticamente.")
        return

    cols = st.columns(len(res.alternatives))
    for idx, alt in enumerate(res.alternatives):
        m = alt.metrics
        with cols[idx]:
            with st.container(border=True):
                title = " / ".join(alt.labels)
                if alt.feasible:
                    st.success(f"**[VIABLE] {title}**")
                else:
                    st.error(f"**[NO VIABLE] {title}**")

                st.write(f"**Citas movidas:** {m['appointments_changed']} (Confirmadas: {m['confirmed_affected']})")
                st.write(f"**Otros pacientes afectados:** {m['other_participants_changed']}")
                st.write(f"**Días presenciales:** {m['days_before']} → {m['days_after']}")
                st.write(f"**Espera total:** {m['wait_min_before']} → {m['wait_min_after']} min")
                st.write(f"**Retraso máx.:** {m['max_delay_days']} días")

                if alt.changes:
                    st.markdown("**Detalle de cambios:**")
                    for c in alt.changes:
                        old_s = f"{c['old']['start']}" if c["old"] else "-"
                        new_s = f"{c['new']['start']} ({','.join(c['new']['res'])})" if c["new"] else "SIN SOLUCIÓN"
                        st.caption(f"• {c['pid']} {c['visit']}/{c['act']}: {old_s} → {new_s}")

                for pid_f, fail in alt.failures.items():
                    st.caption(f"❌ {fail.text()}")

                if alt.feasible:
                    if st.button("✅ Confirmar y Aplicar", key=f"apply_{state_key_to_clear}_{res.scenario['scenario_id']}_{alt.key}_{idx}"):
                        st.session_state.world = apply_alternative(res, alt.key, actor="Coordinación")
                        if source_request_id:
                            for req in st.session_state.requests:
                                if req["id"] == source_request_id:
                                    req["status"] = "RESUELTA"
                                    st.session_state.patient_notices[req["pid"]] = (
                                        f"✅ Tu solicitud sobre la cita {req['appt_id']} ha sido aprobada y reprogramada ({title})."
                                    )
                        log_event("Coordinación", "Coord. Principal", "Alternativa Aplicada",
                                  f"Escenario {res.scenario['scenario_id']} -> {title}")
                        # Limpiar TODAS las propuestas abiertas para que desaparezcan de pantalla
                        st.session_state.pop(state_key_to_clear, None)
                        st.session_state.pop("active_incident_res", None)
                        st.session_state.pop("active_req_id", None)
                        st.session_state.last_applied_msg = (
                            f"✅ **Reprogramación aplicada correctamente** ({res.scenario['scenario_id']} — *{title}*). "
                            "El calendario global ha sido actualizado y se han enviado las notificaciones."
                        )
                        st.rerun()


# ==============================================================================
# PANEL A: COORDINACIÓN (TORRE DE CONTROL)
# ==============================================================================
if role == "Coordinación":
    st.title("🎛️ Torre de Control — Coordinación")

    if "last_applied_msg" in st.session_state:
        st.success(st.session_state.pop("last_applied_msg"))

    df_all = get_visible_appointments(w, role)
    violations = validate_all(w, complete=True)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Citas Activas", len(df_all))
    c2.metric("Solicitudes / Colisiones", pending_count)
    c3.metric("Violaciones Protocolo", len(violations))
    c4.metric("Escenarios Precargados", len(w.incidents))

    tab_cal, tab_req, tab_sim, tab_log = st.tabs([
        "📅 Calendario Global (Gantt)",
        f"📥 Bandeja Solicitudes y Colisiones ({pending_count})",
        "🧪 Escenarios e Incidencias (E01-E06 / Nueva)",
        "📜 Historial de Auditoría"
    ])

    # --- TAB 1: GANTT CON CALENDARIO Y FILTRO DE PROFESIONAL ---
    with tab_cal:
        if not df_all.empty:
            min_d = date.fromisoformat(df_all["Fecha"].min())
            max_d = date.fromisoformat(df_all["Fecha"].max())

            f1, f2, f3, f4 = st.columns([1.2, 1.2, 1.2, 1.4])
            date_range = f1.date_input(
                "📆 Rango de fechas (Calendario):",
                value=(min_d, min(max_d, min_d + timedelta(days=21))),
                min_value=min_d,
                max_value=max_d
            )
            study_filter = f2.multiselect("Estudio:", sorted(w.protocols.keys()), default=sorted(w.protocols.keys()))
            pid_filter = f3.multiselect("Participante:", sorted(w.participants.keys()))

            all_res_labels = {f"{r.name} ({r.id})": r.id for r in w.resources.values()}
            prof_filter = f4.multiselect("Profesional / Sala / Equipo:", list(all_res_labels.keys()))

            df_view = df_all[df_all["Estudio"].isin(study_filter)]
            if isinstance(date_range, tuple) and len(date_range) == 2:
                d_ini, d_fi = date_range[0].isoformat(), date_range[1].isoformat()
                df_view = df_view[(df_view["Fecha"] >= d_ini) & (df_view["Fecha"] <= d_fi)]
            if pid_filter:
                df_view = df_view[df_view["Participante"].isin(pid_filter)]
            if prof_filter:
                target_rids = {all_res_labels[lbl] for lbl in prof_filter}
                df_view = df_view[df_view["Recursos_IDs"].apply(lambda rlist: bool(set(rlist) & target_rids))]

            if not df_view.empty:
                group_y = st.radio("Agrupar filas del Gantt por:", ["Participante", "Servicio"], horizontal=True)
                fig = px.timeline(
                    df_view, x_start="Start_DT", x_end="End_DT", y=group_y,
                    color="Servicio", hover_data=["ID", "Participante", "Visita", "Actividad", "Recursos", "Estado"],
                    title="Planificación Visual de Citas"
                )
                fig.update_yaxes(autorange="reversed")
                st.plotly_chart(fig, use_container_width=True)
                st.dataframe(df_view.drop(columns=["Start_DT", "End_DT", "raw", "Recursos_IDs"]), use_container_width=True)
            else:
                st.info("No hay citas que coincidan con los filtros seleccionados.")

    # --- TAB 2: BANDEJA DE SOLICITUDES DE PACIENTES Y COLISIONES DE SECCIÓN ---
    with tab_req:
        st.subheader("Solicitudes de Participantes y Alertas de Sección")
        if not st.session_state.requests:
            st.info("No hay solicitudes pendientes ni colisiones reportadas en este momento.")
        else:
            for req in st.session_state.requests:
                with st.container(border=True):
                    col_info, col_act = st.columns([3, 1.2])
                    badge = "🟡 PENDIENTE" if req["status"] == "PENDIENTE" else ("🟢 RESUELTA" if req["status"] == "RESUELTA" else "🔴 RECHAZADA")
                    col_info.markdown(f"**[{badge}] {req['tipo']}** — `{req['id']}` ({req['created_at']})")
                    col_info.write(req["detalle"])
                    if req.get("preferencia_paciente"):
                        col_info.info(f"📅 **Opciones preferidas por el paciente:**\n{req['preferencia_paciente']}")

                    if req["status"] == "PENDIENTE":
                        if col_act.button("⚙️ Calcular Reprogramación", key=f"sim_{req['id']}", type="primary"):
                            st.session_state.active_incident_res = run_scenario(w, req["scenario"])
                            st.session_state.active_req_id = req["id"]

                        reject_reason = col_act.text_input("Motivo rechazo:", key=f"rej_txt_{req['id']}", placeholder="Ej. Fuera de ventana")
                        if col_act.button("❌ Rechazar Solicitud", key=f"rej_{req['id']}"):
                            req["status"] = "RECHAZADA"
                            mot = reject_reason or "No es posible acomodar el cambio dentro de las ventanas del protocolo."
                            if req.get("pid"):
                                st.session_state.patient_notices[req["pid"]] = (
                                    f"❌ Tu solicitud de cambio para la cita {req['appt_id']} ha sido rechazada: {mot}"
                                )
                            st.session_state.pop("active_incident_res", None)
                            log_event("Coordinación", "Coord. Principal", "Solicitud Rechazada", f"{req['id']}: {mot}")
                            st.rerun()

        if "active_incident_res" in st.session_state:
            st.divider()
            render_incident_result(st.session_state.active_incident_res, st.session_state.get("active_req_id"))

    with tab_forecast:
        st.subheader("📊 Previsión Proactiva de Saturación y Ventanas (Próximos 21 días)")
        col_f_res, col_f_win = st.columns(2)

        with col_f_res:
            st.markdown("#### 🏥 Recursos al Límite de Capacidad (≥ 85%)")
            if forecast_data["resource_risks"]:
                for rr in forecast_data["resource_risks"]:
                    with st.container(border=True):
                        st.warning(f"**{rr['recurso']}** ({rr['servicio']}) — Ocupación media: **{rr['ocupacion_pct']}%** (Pico: {rr['ocupacion_pico_pct']}% el {rr['dia_pico']})")
                        st.caption(f"💡 **Recomendación:** {rr['recomendacion']}")
                st.dataframe(pd.DataFrame(forecast_data["resource_risks"]), use_container_width=True)
            else:
                st.success("Ningún recurso supera el 85% de ocupación en los próximos 21 días.")

        with col_f_win:
            st.markdown("#### ⏳ Participantes en Riesgo de Ventana (< 3 días de `dmax`)")
            if forecast_data["window_risks"]:
                for wr in forecast_data["window_risks"]:
                    with st.container(border=True):
                        st.error(f"**{wr['pid']}** ({wr['visita']} - {wr['actividad']}) — Margen: **{wr['margen_dias']} día(s)**")
                        st.caption(wr["alerta"])
                st.dataframe(pd.DataFrame(forecast_data["window_risks"]), use_container_width=True)
            else:
                st.success("Todos los participantes tienen margen holgado respecto a sus ventanas legales.")

    with tab_sim:
        col_sc1, col_sc2 = st.columns(2)

        with col_sc1:
            st.subheader("1. Escenarios de Prueba (`incidencies.csv`)")
            if w.incidents:
                sc_map = {f"{s['scenario_id']} | {s['type']} ({s['target_id']}) - {s['accio'][:45]}...": s for s in w.incidents}
                sel_sc_lbl = st.selectbox("Seleccionar escenario precargado:", list(sc_map.keys()))
                sel_sc = sc_map[sel_sc_lbl]
                st.caption(f"**Detalle completo:** {sel_sc['accio']} | Trigger: `{sel_sc['trigger_at']}`")
                if st.button("▶️ Ejecutar Escenario", type="primary"):
                    st.session_state.sim_panel_res = svc.evaluate_scenario(sel_sc)
            else:
                st.info("No hay escenarios en incidencies.csv.")

        with col_sc2:
            st.subheader("2. Registrar Nueva Incidencia Manual")
            inc_type = st.selectbox("Tipo de incidencia:", [
                "BLOCK_RESOURCE", "CANCEL_APPOINTMENT", "RESULT_DELAY", "LIMIT_AVAILABILITY", "BLOCK_GROUP"
            ])
            new_sc = {"scenario_id": f"MANUAL_{len(svc.audit_log)+1}", "type": inc_type,
                      "trigger_at": f"{fmt_date(w.now)}T{fmt_hm(w.now)}"}

            if inc_type == "BLOCK_RESOURCE":
                r_id = st.selectbox("Recurso:", sorted(w.resources.keys()), key="m_res")
                d_blk = st.date_input("Fecha:", value=date(2027, 1, 18), key="m_d")
                h_i = st.text_input("Inicio (HH:MM):", "08:00", key="m_hi")
                h_f = st.text_input("Fin (HH:MM):", "15:00", key="m_hf")
                new_sc.update({"target_id": r_id, "data_o_periode": d_blk.isoformat(), "inici": h_i, "fi": h_f,
                               "accio": f"Bloqueo manual de {r_id}"})
            elif inc_type == "CANCEL_APPOINTMENT":
                ap_id = st.selectbox("Cita a cancelar:", sorted(w.appts.keys()), key="m_ap")
                new_sc.update({"target_id": w.appts[ap_id].pid, "reference": ap_id,
                               "accio": f"Cancelación manual de {ap_id}"})
            elif inc_type == "RESULT_DELAY":
                p_id = st.selectbox("Participante:", sorted(w.participants.keys()), key="m_pid")
                act_id = st.selectbox("Actividad con informe:", ["A06", "A07", "A08"], key="m_act")
                d_delay = st.number_input("Días de retraso:", min_value=1, max_value=15, value=3)
                new_sc.update({"target_id": p_id, "reference": act_id,
                               "accio": f"Retraso de {d_delay} dies en informe {act_id}"})
            elif inc_type == "LIMIT_AVAILABILITY":
                p_id = st.selectbox("Participante:", sorted(w.participants.keys()), key="m_pid2")
                txt_av = st.text_input("Nueva disponibilidad (en catalán):", "només dilluns i dimecres 09:00-13:00")
                new_sc.update({"target_id": p_id, "accio": txt_av})
            elif inc_type == "BLOCK_GROUP":
                g_id = st.selectbox("Grupo:", sorted(w.groups.keys()), key="m_grp")
                d1 = st.date_input("Desde:", value=date(2027, 1, 18), key="m_g1")
                d2 = st.date_input("Hasta:", value=date(2027, 1, 20), key="m_g2")
                new_sc.update({"target_id": g_id, "data_o_periode": f"{d1.isoformat()}/{d2.isoformat()}",
                               "inici": "08:00", "fi": "15:00", "accio": f"Bloqueo grupo {g_id}"})

            if st.button("▶️ Simular Nueva Incidencia"):
                st.session_state.sim_panel_res = svc.evaluate_scenario(new_sc)

        if "sim_panel_res" in st.session_state:
            st.divider()
            render_incident_result(st.session_state.sim_panel_res)

        if "active_incident_res" in st.session_state:
            st.divider()
            render_incident_result(
                st.session_state.active_incident_res,
                st.session_state.get("active_req_id"),
                state_key_to_clear="active_incident_res"
            )

    # --- TAB 3: ESCENARIOS PRECARGADOS (run_scenarios) Y NUEVAS INCIDENCIAS ---
    with tab_sim:
        col_sc1, col_sc2 = st.columns(2)

        with col_sc1:
            st.subheader("1. Escenarios de Prueba (`incidencies.csv`)")
            if w.incidents:
                sc_map = {f"{s['scenario_id']} | {s['type']} ({s['target_id']}) - {s['accio'][:45]}...": s for s in w.incidents}
                sel_sc_lbl = st.selectbox("Seleccionar escenario precargado:", list(sc_map.keys()))
                sel_sc = sc_map[sel_sc_lbl]
                st.caption(f"**Detalle completo:** {sel_sc['accio']} | Trigger: `{sel_sc['trigger_at']}`")
                if st.button("▶️ Ejecutar Escenario", type="primary"):
                    st.session_state.sim_panel_res = run_scenario(w, sel_sc)
            else:
                st.info("No hay escenarios en incidencies.csv.")

        with col_sc2:
            st.subheader("2. Registrar Nueva Incidencia Manual")
            inc_type = st.selectbox("Tipo de incidencia:", [
                "BLOCK_RESOURCE", "CANCEL_APPOINTMENT", "RESULT_DELAY", "LIMIT_AVAILABILITY", "BLOCK_GROUP"
            ])
            new_sc = {"scenario_id": f"MANUAL_{len(st.session_state.audit_log)+1}", "type": inc_type,
                      "trigger_at": f"{fmt_date(w.now)}T{fmt_hm(w.now)}"}

            if inc_type == "BLOCK_RESOURCE":
                r_id = st.selectbox("Recurso:", sorted(w.resources.keys()), key="m_res")
                d_blk = st.date_input("Fecha:", value=date(2027, 1, 18), key="m_d")
                h_i = st.text_input("Inicio (HH:MM):", "08:00", key="m_hi")
                h_f = st.text_input("Fin (HH:MM):", "15:00", key="m_hf")
                new_sc.update({"target_id": r_id, "data_o_periode": d_blk.isoformat(), "inici": h_i, "fi": h_f,
                               "accio": f"Bloqueo manual de {r_id}"})
            elif inc_type == "CANCEL_APPOINTMENT":
                ap_id = st.selectbox("Cita a cancelar:", sorted(w.appts.keys()), key="m_ap")
                new_sc.update({"target_id": w.appts[ap_id].pid, "reference": ap_id,
                               "accio": f"Cancelación manual de {ap_id}"})
            elif inc_type == "RESULT_DELAY":
                p_id = st.selectbox("Participante:", sorted(w.participants.keys()), key="m_pid")
                act_id = st.selectbox("Actividad con informe:", ["A06", "A07", "A08"], key="m_act")
                d_delay = st.number_input("Días de retraso:", min_value=1, max_value=15, value=3)
                new_sc.update({"target_id": p_id, "reference": act_id,
                               "accio": f"Retraso de {d_delay} dies en informe {act_id}"})
            elif inc_type == "LIMIT_AVAILABILITY":
                p_id = st.selectbox("Participante:", sorted(w.participants.keys()), key="m_pid2")
                txt_av = st.text_input("Nueva disponibilidad (en catalán, ej. 'només dilluns i dimecres 09:00-13:00'):",
                                       "només dilluns i dimecres 09:00-13:00")
                new_sc.update({"target_id": p_id, "accio": txt_av})
            elif inc_type == "BLOCK_GROUP":
                g_id = st.selectbox("Grupo:", sorted(w.groups.keys()), key="m_grp")
                d1 = st.date_input("Desde:", value=date(2027, 1, 18), key="m_g1")
                d2 = st.date_input("Hasta:", value=date(2027, 1, 20), key="m_g2")
                new_sc.update({"target_id": g_id, "data_o_periode": f"{d1.isoformat()}/{d2.isoformat()}",
                               "inici": "08:00", "fi": "15:00", "accio": f"Bloqueo grupo {g_id}"})

            if st.button("▶️ Simular Nueva Incidencia"):
                st.session_state.sim_panel_res = run_scenario(w, new_sc)

        if "sim_panel_res" in st.session_state:
            st.divider()
            render_incident_result(st.session_state.sim_panel_res, state_key_to_clear="sim_panel_res")

    # --- TAB 4: AUDITORÍA ---
    with tab_log:
        if st.session_state.audit_log:
            st.dataframe(pd.DataFrame(st.session_state.audit_log), use_container_width=True)
        else:
            st.caption("Sin cambios registrados aún.")

# ==============================================================================
# PANEL B: RESPONSABLE DE SECCIÓN (CON GANTT DE SERVICIO + BLOQUEO)
# ==============================================================================
elif role == "Responsable de Sección":
    st.title(f"🏢 Panel de Sección — {selected_service}")

    sec_resources = [r for r in w.resources.values() if RES_SERVICES.get(r.id) == selected_service]
    df_sec = get_visible_appointments(w, role, service=selected_service)

    col1, col2 = st.columns([2.2, 1])
    with col1:
        st.subheader(f"Planificación Visual y Agenda — {selected_service}")
        if not df_sec.empty:
            min_s = date.fromisoformat(df_sec["Fecha"].min())
            max_s = date.fromisoformat(df_sec["Fecha"].max())
            sec_range = st.date_input(
                "📆 Filtrar fechas de la sección:",
                value=(min_s, min(max_s, min_s + timedelta(days=21))),
                min_value=min_s,
                max_value=max_s,
                key="sec_date_range"
            )
            df_sec_view = df_sec
            if isinstance(sec_range, tuple) and len(sec_range) == 2:
                df_sec_view = df_sec[(df_sec["Fecha"] >= sec_range[0].isoformat()) & (df_sec["Fecha"] <= sec_range[1].isoformat())]

            if not df_sec_view.empty:
                fig_sec = px.timeline(
                    df_sec_view, x_start="Start_DT", x_end="End_DT", y="Recursos",
                    color="Participante", hover_data=["ID", "Visita", "Actividad", "Estado"],
                    title=f"Ocupación de Recursos y Salas ({selected_service})"
                )
                fig_sec.update_yaxes(autorange="reversed")
                st.plotly_chart(fig_sec, use_container_width=True)
                st.dataframe(df_sec_view.drop(columns=["Start_DT", "End_DT", "raw", "Recursos_IDs"]), use_container_width=True)
            else:
                st.info("No hay citas en el rango de fechas seleccionado.")
        else:
            st.info("No hay pruebas programadas en esta sección.")

    with col2:
        st.subheader("Bloquear Disponibilidad / Sala")
        res_map = {f"{r.name} ({r.id})": r.id for r in sec_resources}
        b_res_lbl = st.selectbox("Recurso / Sala:", list(res_map.keys()))
        b_res_id = res_map[b_res_lbl]
        b_date = st.date_input("Fecha bloqueo:", value=date(2027, 1, 18))
        b_ini = st.text_input("Hora inicio (HH:MM):", "08:00")
        b_fin = st.text_input("Hora fin (HH:MM):", "14:00")
        b_motivo = st.text_input("Motivo:", "Mantenimiento / Baja personal")

        if st.button("Registrar Bloqueo", type="primary"):
            s_abs = abs_dt(b_date, b_ini)
            e_abs = abs_dt(b_date, b_fin)
            w.cal.add_block(b_res_id, s_abs, e_abs)

            colliding = [
                ap for ap in w.appts.values()
                if ap.status != "CANCELLED" and b_res_id in ap.res and ap.start < e_abs and ap.end > s_abs
            ]

            if colliding:
                c_ids = ", ".join(f"{a.id} ({a.pid})" for a in colliding)
                req_id = f"COL-{len(st.session_state.requests)+1:03d}"
                st.session_state.requests.insert(0, {
                    "id": req_id,
                    "tipo": "COLISIÓN POR BLOQUEO DE SECCIÓN",
                    "status": "PENDIENTE",
                    "created_at": datetime.now().strftime("%H:%M"),
                    "pid": colliding[0].pid,
                    "appt_id": colliding[0].id,
                    "detalle": f"Sección {selected_service} bloqueó {b_res_lbl} el {b_date} ({b_ini}-{b_fin}) por '{b_motivo}'. Afecta a {len(colliding)} cita(s): {c_ids}.",
                    "scenario": {
                        "scenario_id": req_id,
                        "type": "BLOCK_RESOURCE",
                        "target_id": b_res_id,
                        "data_o_periode": b_date.isoformat(),
                        "inici": b_ini,
                        "fi": b_fin,
                        "trigger_at": f"{fmt_date(w.now)}T{fmt_hm(w.now)}",
                        "accio": f"Bloqueo en {selected_service}: {b_motivo}"
                    }
                })
                log_event("Responsable Sección", selected_service, "Bloqueo con Colisión",
                          f"{b_res_lbl} ({b_date} {b_ini}-{b_fin}) pisa {c_ids}. Aviso enviado a Coordinación.")
                st.error(f"⚠️ ¡Colisión detectada! Afecta a {len(colliding)} cita(s) ({c_ids}). Alerta enviada a Coordinación.")
            else:
                log_event("Responsable Sección", selected_service, "Bloqueo sin Colisión",
                          f"{b_res_lbl} ({b_date} {b_ini}-{b_fin}): {b_motivo}")
                st.success("Bloqueo registrado correctamente. No afecta a ninguna cita programada.")

# ==============================================================================
# PANEL C: PROFESIONAL (DISPOSICIÓN VERTICAL: AGENDA ARRIBA, VISITA ABAJO)
# ==============================================================================
elif role == "Profesional":
    res_obj = w.resources[selected_res_id]
    st.title(f"🩺 Panel Profesional — {res_obj.name}")

    df_prof = get_visible_appointments(w, role, res_id=selected_res_id)

    # --- BLOQUE SUPERIOR: MIS CITAS ASIGNADAS ---
    st.subheader("📅 Mis Citas Asignadas")
    if df_prof.empty:
        st.info("No tienes citas asignadas actualmente.")
    else:
        st.dataframe(
            df_prof[["ID", "Fecha", "Inicio", "Fin", "Participante", "Estudio", "Visita", "Actividad", "Estado"]],
            use_container_width=True
        )
        with st.expander("🔄 Solicitar Reprogramación de una Cita a Coordinación"):
            c_col1, c_col2, c_col3 = st.columns([1.5, 2, 1])
            c_id = c_col1.selectbox("Cita a mover:", df_prof["ID"].tolist())
            c_mot = c_col2.text_input("Motivo:", "Imprevisto asistencia profesional")
            if c_col3.button("Enviar Solicitud", type="primary"):
                ap_obj = w.appts[c_id]
                req_id = f"PROF-{len(st.session_state.requests)+1:03d}"
                st.session_state.requests.insert(0, {
                    "id": req_id,
                    "tipo": "SOLICITUD PROFESIONAL",
                    "status": "PENDIENTE",
                    "created_at": datetime.now().strftime("%H:%M"),
                    "pid": ap_obj.pid,
                    "appt_id": c_id,
                    "detalle": f"El profesional {res_obj.name} solicita mover la cita {c_id} ({ap_obj.pid} - {ap_obj.visit}/{ap_obj.act}). Motivo: {c_mot}.",
                    "scenario": {
                        "scenario_id": req_id,
                        "type": "CANCEL_APPOINTMENT",
                        "target_id": ap_obj.pid,
                        "reference": c_id,
                        "trigger_at": f"{fmt_date(w.now)}T{fmt_hm(w.now)}",
                        "accio": f"Solicitud profesional ({res_obj.name}): {c_mot}"
                    }
                })
                log_event("Profesional", res_obj.name, "Solicitud Reprogramación", f"Cita {c_id}: {c_mot}")
                st.success("Solicitud enviada a la bandeja de Coordinación.")

    st.divider()

    # --- BLOQUE INFERIOR: VISTA DE VISITA Y CONTINUIDAD CLÍNICA ---
    st.subheader("📋 Vista de Visita y Continuidad Clínica")
    pids_prof = sorted(df_prof["Participante"].unique()) if not df_prof.empty else sorted(w.participants.keys())
    sel_p = st.selectbox("Seleccionar Participante para revisar visita:", pids_prof)
    p_obj = w.participants[sel_p]
    proto = w.protocols[p_obj.study]

    p_appts = w.active(sel_p)
    by_visit = {}
    for a in p_appts:
        by_visit.setdefault(a.visit, []).append(a)

    st.markdown(f"**Recorrido Protocolo {proto.id}** — Preferencia: *{p_obj.preference}* | Acompañante: *{'Sí' if p_obj.companion else 'No'}*")
    v_cols = st.columns(len(proto.visits))
    for i, v in enumerate(proto.visits):
        v_apps = by_visit.get(v.id, [])
        done = sum(1 for x in v_apps if x.status == "COMPLETED")
        total = len(v_apps)
        badge = "✅" if total > 0 and done == total else ("🔵" if total > 0 else "⚪")
        v_cols[i].metric(f"{badge} {v.id}", f"{done}/{total} pruebas", v.name)

    clin_rows = [r for r in w.clinical if r.get("participant_id") == sel_p]
    if clin_rows:
        st.markdown("**Continuidad Clínica y Revisión Previa:**")
        st.dataframe(pd.DataFrame(clin_rows), use_container_width=True)

    st.markdown("**Borrador Curso Clínico (Revisable):**")
    draft = (
        f"Paciente {sel_p} ({p_obj.study}). Situación actual: {p_obj.status}.\n"
        f"Procedimientos: {', '.join(f'{a.visit}-{a.act} ({a.status})' for a in p_appts)}.\n"
        f"Revisión de seguridad: Verificar resultados de imagen y ausencia de efectos adversos activos antes de repetir administración."
    )
    st.text_area("Editar curso clínico antes de validar:", value=draft, height=130)
    if st.button("Guardar y Validar Curso Clínico"):
        log_event("Profesional", res_obj.name, "Curso Clínico Validado", f"Participante {sel_p}")
        st.success("Curso clínico guardado.")

# ==============================================================================
# PANEL D: PARTICIPANTE (MÚLTIPLES OPCIONES DE FECHA/HORA + BLOQUEO)
# ==============================================================================
elif role == "Participante":
    st.title(f"👤 Portal del Participante — {selected_pid}")
    p_obj = w.participants[selected_pid]
    proto = w.protocols[p_obj.study]
    df_pac = get_visible_appointments(w, role, pid=selected_pid)

    if selected_pid in st.session_state.patient_notices:
        notice = st.session_state.patient_notices[selected_pid]
        if notice.startswith("✅"):
            st.success(notice)
        else:
            st.error(notice)

    pending_appt_ids = {
        r["appt_id"] for r in st.session_state.requests
        if r["pid"] == selected_pid and r["status"] == "PENDIENTE"
    }

    col_citas, col_faq = st.columns([1.7, 1])
    with col_citas:
        st.subheader("Mis Próximas Citas")
        if df_pac.empty:
            st.info("No tienes citas programadas.")
        else:
            for _, row in df_pac.iterrows():
                ap_id = row["ID"]
                has_pending_req = ap_id in pending_appt_ids

                with st.container(border=True):
                    c1, c2 = st.columns([2.2, 1.8])
                    c1.markdown(f"**{row['Fecha']} · {row['Inicio']} - {row['Fin']}**")
                    c1.write(f"Prueba: {row['Actividad']} (Visita {row['Visita']})")

                    if has_pending_req:
                        c1.warning("⏳ **Solicitud de cambio enviada a Coordinación** (Confirmación bloqueada hasta resolución)")
                    else:
                        c1.caption(f"Estado actual: **{row['Estado']}**")

                    if not has_pending_req and row["Estado"] == "PROPOSED":
                        if c2.button("✅ Confirmar Asistencia", key=f"conf_{ap_id}"):
                            row["raw"].status = "CONFIRMED"
                            log_event("Participante", selected_pid, "Cita Confirmada", f"Cita {ap_id}")
                            st.rerun()

                    if not has_pending_req and row["Estado"] != "COMPLETED":
                        with c2.expander("🔄 Solicitar Cambio"):
                            st.warning(
                                "⚠️ **Aviso importante:** Cambiar la fecha de esta cita puede obligar a "
                                "reprogramar tus próximas sesiones del estudio para respetar los tiempos médicos."
                            )
                            cur_date = date.fromisoformat(row["Fecha"])
                            min_d_pac = date.fromisoformat(fmt_date(w.now))
                            franjas = ["Mañana (08:00 - 11:00)", "Mediodía (11:00 - 14:00)", "Todo el día (08:00 - 14:00)"]

                            st.markdown("**Opción 1 (Preferida):**")
                            d1 = st.date_input("Fecha 1:", value=cur_date + timedelta(days=2), min_value=min_d_pac, key=f"d1_{ap_id}")
                            s1 = st.selectbox("Franja 1:", franjas, key=f"s1_{ap_id}")

                            use_opt2 = st.checkbox("Añadir 2ª opción alternativa", value=True, key=f"chk2_{ap_id}")
                            if use_opt2:
                                d2 = st.date_input("Fecha 2:", value=cur_date + timedelta(days=3), min_value=min_d_pac, key=f"d2_{ap_id}")
                                s2 = st.selectbox("Franja 2:", franjas, key=f"s2_{ap_id}")

                            use_opt3 = st.checkbox("Añadir 3ª opción alternativa", value=False, key=f"chk3_{ap_id}")
                            if use_opt3:
                                d3 = st.date_input("Fecha 3:", value=cur_date + timedelta(days=4), min_value=min_d_pac, key=f"d3_{ap_id}")
                                s3 = st.selectbox("Franja 3:", franjas, key=f"s3_{ap_id}")

                            motivo_pac = st.text_input("Motivo (opcional):", key=f"mot_{ap_id}")

                            if st.button("Enviar Solicitud a Coordinación", key=f"send_req_{ap_id}", type="primary"):
                                opciones = [f"- **Opción 1:** {d1.isoformat()} ({s1})"]
                                if use_opt2:
                                    opciones.append(f"- **Opción 2:** {d2.isoformat()} ({s2})")
                                if use_opt3:
                                    opciones.append(f"- **Opción 3:** {d3.isoformat()} ({s3})")
                                pref_str = "\n".join(opciones)

                                req_id = f"PAC-{len(st.session_state.requests)+1:03d}"
                                st.session_state.requests.insert(0, {
                                    "id": req_id,
                                    "tipo": "SOLICITUD DE CAMBIO (PARTICIPANTE)",
                                    "status": "PENDIENTE",
                                    "created_at": datetime.now().strftime("%H:%M"),
                                    "pid": selected_pid,
                                    "appt_id": ap_id,
                                    "preferencia_paciente": pref_str,
                                    "detalle": f"El participante {selected_pid} solicita cambiar la cita {ap_id} ({row['Actividad']} del {row['Fecha']}). Motivo: {motivo_pac or 'No especificado'}.",
                                    "scenario": {
                                        "scenario_id": req_id,
                                        "type": "CANCEL_APPOINTMENT",
                                        "target_id": selected_pid,
                                        "reference": ap_id,
                                        "trigger_at": f"{fmt_date(w.now)}T{fmt_hm(w.now)}",
                                        "accio": f"Cambio solicitado por {selected_pid}"
                                    }
                                })
                                log_event("Participante", selected_pid, "Solicitud Cambio Fecha",
                                          f"Cita {ap_id} ({len(opciones)} opciones propuestas)")
                                st.rerun()

    with col_faq:
        st.subheader(f"ℹ️ Información del Estudio ({proto.id})")
        with st.expander("¿Debo venir acompañado/a?"):
            st.write("Sí, es necesario acudir con acompañante para las evaluaciones." if p_obj.companion else "No es obligatorio acudir con acompañante.")
        with st.expander("¿Qué pruebas incluye este ensayo?"):
            for act in proto.activities.values():
                st.write(f"• **{act.name}** ({act.dur} min): {act.note or 'Sin preparación especial.'}")
        with st.expander("¿Qué ocurre si pido cambiar una cita?"):
            st.write("Tu solicitud pasa al equipo de Coordinación con tus opciones preferidas. Como las pruebas siguen un orden médico estricto, mover una cita puede desplazar las siguientes visitas. Te avisaremos en cuanto esté confirmada.")