import os
import sys
from datetime import date, timedelta
import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from planbetter.workflow import PlanBetterService
from planbetter.timeutil import fmt_date, fmt_hm, hm2m, iso_wd, DAY

st.set_page_config(page_title="Plan Better - Unitat de Memòria", layout="wide")

DAYS_ES = {1: "Lunes", 2: "Martes", 3: "Miércoles", 4: "Jueves", 5: "Viernes", 6: "Sábado", 7: "Domingo"}
DAYS_CA_REV = {1: "dilluns", 2: "dimarts", 3: "dimecres", 4: "dijous", 5: "divendres", 6: "dissabte", 7: "diumenge"}

# ==============================================================================
# 1. INSTANCIA DEL SERVICIO DE NEGOCIO DESACOPLADO
# ==============================================================================
if "svc" not in st.session_state:
    st.session_state.svc = PlanBetterService(ROOT)

svc: PlanBetterService = st.session_state.svc
w = svc.world


def sync_completed_via_backend():
    """Sincroniza citas pasadas a COMPLETED delegando en svc si existe el método o sobre svc.world."""
    if hasattr(svc, "sync_completed_appointments"):
        svc.sync_completed_appointments()
    else:
        for ap in w.appts.values():
            if ap.status in ("CONFIRMED", "PROPOSED") and ap.end <= w.now:
                ap.status = "COMPLETED"


sync_completed_via_backend()

# ==============================================================================
# 2. SELECTOR DE ROL, RELOJ SIMULADO Y VISIBILIDAD (RBAC)
# ==============================================================================
st.sidebar.title("🏥 Plan Better")
st.sidebar.caption("Unitat de Memòria · Sant Pau")

st.sidebar.markdown(f"🕒 **Fecha simulada:** `{fmt_date(w.now)} {fmt_hm(w.now)}`")
c_clk1, c_clk2 = st.sidebar.columns(2)
if c_clk1.button("⏩ +2 días", use_container_width=True):
    if hasattr(svc, "advance_time"):
        svc.advance_time(2 * DAY)
    else:
        w.now += 2 * DAY
        sync_completed_via_backend()
    st.rerun()
if c_clk2.button("⏩ +7 días", use_container_width=True):
    if hasattr(svc, "advance_time"):
        svc.advance_time(7 * DAY)
    else:
        w.now += 7 * DAY
        sync_completed_via_backend()
    st.rerun()

pending_count = svc.get_pending_requests_count()
if pending_count > 0:
    st.sidebar.warning(f"🔔 {pending_count} solicitud(es)/incidencia(s) pendientes en Coordinación")

role = st.sidebar.selectbox(
    "Rol activo (Demo RBAC):",
    ["Coordinación", "Responsable de Sección", "Profesional", "Participante"]
)

selected_service = None
selected_res_id = None
selected_pid = None

if role == "Responsable de Sección":
    selected_service = st.sidebar.selectbox("Tu Sección / Servicio:", svc.get_all_services())
elif role == "Profesional":
    res_options = {f"{r.name} ({r.id})": r.id for r in w.resources.values()}
    label = st.sidebar.selectbox("Tu Perfil / Agenda:", list(res_options.keys()))
    selected_res_id = res_options[label]
elif role == "Participante":
    selected_pid = st.sidebar.selectbox("Participante:", sorted(w.participants.keys()))

st.sidebar.divider()
if role == "Coordinación":
    st.sidebar.info("Acceso global: agendas, bandeja de solicitudes, control de asistencia (No-Shows) y simulación.")
elif role == "Responsable de Sección":
    st.sidebar.info(f"Visibilidad limitada a **{selected_service}**. Bloqueos notifican colisiones a Coordinación.")
elif role == "Profesional":
    st.sidebar.info("Visibilidad de tus citas, avisos de cambios y curso clínico estructurado.")
elif role == "Participante":
    st.sidebar.info("Agenda personal, confirmación ≤48h, disponibilidad semanal y preferencias de visita.")

st.sidebar.divider()
st.sidebar.caption("💾 Persistencia SQLite activa")
if st.sidebar.button("🔄 Resetear Demo a Estado Inicial", use_container_width=True):
    svc.reset_demo()
    for k in ("active_incident_res", "noshow_incident_res", "sim_panel_res", "active_req_id"):
        st.session_state.pop(k, None)
    st.rerun()


def render_incident_result(res, source_request_id: str = None, state_key_to_clear: str = "sim_panel_res"):
    """Renderiza el resultado de evaluación del motor y aplica cambios a través de svc."""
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

                st.write(f"**Citas movidas:** {m['appointments_changed']} (Confirmadas afectadas: {m['confirmed_affected']})")
                st.write(f"**Otros pacientes afectados:** {m['other_participants_changed']}")
                st.write(f"**Días presenciales:** {m['days_before']} → {m['days_after']}")
                st.write(f"**Espera total:** {m['wait_min_before']} → {m['wait_min_after']} min")
                st.write(f"**Retraso máx.:** {m['max_delay_days']} días")

                if alt.changes:
                    st.markdown("**Detalle de cambios (incluye citas dependientes):**")
                    for c in alt.changes:
                        old_s = f"{c['old']['start']}" if c["old"] else "-"
                        new_s = f"{c['new']['start']} ({','.join(c['new']['res'])})" if c["new"] else "SIN SOLUCIÓN"
                        conf_tag = " [Era CONFIRMED]" if c.get("was_confirmed") else ""
                        st.caption(f"• {c['pid']} {c['visit']}/{c['act']}: {old_s} → {new_s}{conf_tag}")

                for pid_f, fail in alt.failures.items():
                    st.caption(f"❌ {fail.text()}")

                if alt.feasible:
                    btn_key = f"apply_{state_key_to_clear}_{res.scenario['scenario_id']}_{alt.key}_{idx}"
                    if st.button("✅ Confirmar y Aplicar", key=btn_key, type="primary"):
                        svc.apply_reprogramming(res, alt.key, source_request_id=source_request_id)
                        for k in (state_key_to_clear, "active_incident_res", "noshow_incident_res", "sim_panel_res", "active_req_id"):
                            st.session_state.pop(k, None)
                        st.session_state.last_applied_msg = (
                            f"✅ **Reprogramación aplicada correctamente** ({res.scenario['scenario_id']} — *{title}*). "
                            "El calendario real y las notificaciones se han actualizado."
                        )
                        st.rerun()


# ==============================================================================
# PANEL A: COORDINACIÓN (TORRE DE CONTROL)
# ==============================================================================
if role == "Coordinación":
    st.title("🎛️ Torre de Control — Coordinación")

    if "last_applied_msg" in st.session_state:
        st.success(st.session_state.pop("last_applied_msg"))

    df_all = pd.DataFrame(svc.get_visible_appointments(role))
    violations = svc.validate_schedule()
    completed_count = int((df_all["Estado"] == "COMPLETED").sum()) if not df_all.empty else 0

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Citas Activas", len(df_all))
    c2.metric("Completadas (Pasadas)", completed_count)
    c3.metric("Solicitudes / Colisiones", pending_count)
    c4.metric("Violaciones Protocolo", len(violations))

    tab_cal, tab_req, tab_noshow, tab_sim, tab_log = st.tabs([
        "📅 Calendario Global (Gantt)",
        f"📥 Bandeja Solicitudes ({pending_count})",
        f"✅ Control Asistencia / No-Shows ({completed_count})",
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
                cols_drop = [c for c in ["Start_DT", "End_DT", "Recursos_IDs", "raw"] if c in df_view.columns]
                st.dataframe(df_view.drop(columns=cols_drop), use_container_width=True)
            else:
                st.info("No hay citas que coincidan con los filtros seleccionados.")

    # --- TAB 2: BANDEJA DE SOLICITUDES ---
    with tab_req:
        st.subheader("Solicitudes de Participantes, Profesionales y Alertas de Sección")
        if not svc.requests:
            st.info("No hay solicitudes pendientes ni colisiones reportadas en este momento.")
        else:
            for req in svc.requests:
                with st.container(border=True):
                    col_info, col_act = st.columns([3, 1.2])
                    badge = "🟡 PENDIENTE" if req["status"] == "PENDIENTE" else ("🟢 RESUELTA" if req["status"] == "RESUELTA" else "🔴 RECHAZADA")
                    col_info.markdown(f"**[{badge}] {req['tipo']}** — `{req['id']}` ({req['created_at']})")
                    col_info.write(req["detalle"])
                    if req.get("preferencia_paciente"):
                        col_info.info(f"📅 **Opciones preferidas por el paciente:**\n{req['preferencia_paciente']}")
                    if req.get("resolucion"):
                        col_info.caption(f"Resolución: {req['resolucion']}")

                    if req["status"] == "PENDIENTE":
                        if col_act.button("⚙️ Calcular Reprogramación", key=f"sim_{req['id']}", type="primary"):
                            st.session_state.active_incident_res = svc.evaluate_scenario(req["scenario"])
                            st.session_state.active_req_id = req["id"]

                        reject_reason = col_act.text_input("Motivo rechazo:", key=f"rej_txt_{req['id']}", placeholder="Ej. Fuera de ventana")
                        if col_act.button("❌ Rechazar Solicitud", key=f"rej_{req['id']}"):
                            svc.reject_request(req["id"], reject_reason)
                            st.session_state.pop("active_incident_res", None)
                            st.session_state.pop("active_req_id", None)
                            st.rerun()

        if "active_incident_res" in st.session_state:
            st.divider()
            render_incident_result(
                st.session_state.active_incident_res,
                st.session_state.get("active_req_id"),
                state_key_to_clear="active_incident_res"
            )

    # --- TAB 3: CONTROL DE ASISTENCIA / NO-SHOWS ---
    with tab_noshow:
        st.subheader("✅ Registro de Citas Completadas y Gestión de Ausencias (No-Show)")
        st.caption(
            "Las citas cuya fecha/hora ya ha pasado respecto al reloj simulado pasan automáticamente a COMPLETED. "
            "Si un participante no asistió, márcalo aquí: se recalculará la prueba y también las citas posteriores "
            "dependientes (incluso si ya estaban CONFIRMED, como una consulta médica tras un escáner)."
        )

        df_comp = df_all[df_all["Estado"] == "COMPLETED"] if not df_all.empty else pd.DataFrame()
        if df_comp.empty:
            st.info("Aún no hay citas en estado COMPLETED. Usa '⏩ +2 días' o '⏩ +7 días' en la barra lateral para avanzar el reloj simulado.")
        else:
            for _, row in df_comp.iterrows():
                ap_id = row["ID"]
                with st.container(border=True):
                    c_info, c_btn = st.columns([3.2, 1.3])
                    c_info.markdown(f"**`{ap_id}` · {row['Participante']}** — {row['Actividad']} (Visita {row['Visita']})")
                    c_info.caption(f"Fecha prevista: {row['Fecha']} ({row['Inicio']}-{row['Fin']}) · Recursos: {row['Recursos']}")

                    if c_btn.button("❌ No asistió (Reprogramar)", key=f"noshow_{ap_id}", type="primary"):
                        if hasattr(svc, "evaluate_noshow"):
                            st.session_state.noshow_incident_res = svc.evaluate_noshow(ap_id)
                        else:
                            ap_target = w.appts[ap_id]
                            ap_target.status = "PROPOSED"
                            for other_ap in w.active(ap_target.pid):
                                if other_ap.id != ap_id and other_ap.start >= ap_target.start and other_ap.status == "CONFIRMED":
                                    other_ap.status = "PROPOSED"
                            sc_noshow = {
                                "scenario_id": f"NOSHOW_{ap_id}",
                                "type": "CANCEL_APPOINTMENT",
                                "target_id": ap_target.pid,
                                "reference": ap_id,
                                "trigger_at": f"{fmt_date(w.now)}T{fmt_hm(w.now)}",
                                "accio": f"Incomparecencia (No-Show) de {ap_target.pid} en {ap_id}."
                            }
                            st.session_state.noshow_incident_res = svc.evaluate_scenario(sc_noshow)

        if "noshow_incident_res" in st.session_state:
            st.divider()
            render_incident_result(st.session_state.noshow_incident_res, state_key_to_clear="noshow_incident_res")

    # --- TAB 4: ESCENARIOS PRECARGADOS Y NUEVAS INCIDENCIAS ---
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
            render_incident_result(st.session_state.sim_panel_res, state_key_to_clear="sim_panel_res")

    # --- TAB 5: AUDITORÍA ---
    with tab_log:
        if svc.audit_log:
            st.dataframe(pd.DataFrame(svc.audit_log), use_container_width=True)
        else:
            st.caption("Sin cambios registrados aún.")

# ==============================================================================
# PANEL B: RESPONSABLE DE SECCIÓN (CON GANTT DE SERVICIO + BLOQUEO)
# ==============================================================================
elif role == "Responsable de Sección":
    st.title(f"🏢 Panel de Sección — {selected_service}")

    res_services = svc.get_resource_services()
    sec_resources = [r for r in w.resources.values() if res_services.get(r.id) == selected_service]
    df_sec = pd.DataFrame(svc.get_visible_appointments(role, service=selected_service))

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
                cols_drop = [c for c in ["Start_DT", "End_DT", "Recursos_IDs", "raw"] if c in df_sec_view.columns]
                st.dataframe(df_sec_view.drop(columns=cols_drop), use_container_width=True)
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
            outcome = svc.block_resource(selected_service, b_res_id, b_date, b_ini, b_fin, b_motivo)
            if outcome["has_collision"]:
                c_ids = ", ".join(f"{a.id} ({a.pid})" for a in outcome["colliding"])
                st.error(f"⚠️ ¡Colisión detectada! Afecta a {len(outcome['colliding'])} cita(s) ({c_ids}). Alerta enviada a Coordinación.")
            else:
                st.success("Bloqueo registrado correctamente. No afecta a ninguna cita programada.")

# ==============================================================================
# PANEL C: PROFESIONAL (BANDEJA AVISOS + DISPOSICIÓN VERTICAL + CURSO ESTRUCTURADO)
# ==============================================================================
elif role == "Profesional":
    res_obj = w.resources[selected_res_id]
    st.title(f"🩺 Panel Profesional — {res_obj.name}")

    # Obtener avisos y solicitudes del profesional desde svc
    all_notifs = getattr(svc, "user_notifs", [])
    prof_notifs = [n for n in all_notifs if n.get("target_type") == "RES" and n.get("target_id") == selected_res_id]
    prof_reqs = [r for r in svc.requests if r.get("res_id") == selected_res_id]

    tab_prof_agenda, tab_prof_inbox = st.tabs([
        "📅 Agenda y Vista de Visita",
        f"🔔 Avisos y Mis Solicitudes ({len(prof_notifs) + len(prof_reqs)})"
    ])

    with tab_prof_inbox:
        st.subheader("Notificaciones de Cambios en tus Pacientes")
        if not prof_notifs:
            st.info("No tienes notificaciones recientes sobre cambios de cita.")
        else:
            for n in prof_notifs:
                lvl = n.get("level", "info")
                msg = f"**[{n.get('timestamp', '')}] {n.get('title', '')}** — {n.get('message', '')}"
                if lvl == "warning":
                    st.warning(msg)
                elif lvl == "error":
                    st.error(msg)
                else:
                    st.info(msg)

        st.divider()
        st.subheader("Estado de Mis Solicitudes de Reprogramación")
        if not prof_reqs:
            st.caption("Aún no has enviado solicitudes de cambio a Coordinación.")
        else:
            for r in prof_reqs:
                badge = "🟡 PENDIENTE" if r["status"] == "PENDIENTE" else ("🟢 RESUELTA" if r["status"] == "RESUELTA" else "🔴 RECHAZADA")
                with st.container(border=True):
                    st.markdown(f"**[{badge}] {r['id']}** ({r['created_at']}) — {r['detalle']}")
                    if r.get("resolucion"):
                        st.caption(f"Respuesta Coordinación: {r['resolucion']}")

    with tab_prof_agenda:
        df_prof = pd.DataFrame(svc.get_visible_appointments(role, res_id=selected_res_id))

        # --- BLOQUE SUPERIOR: MIS CITAS ASIGNADAS ---
        st.subheader("📅 Mis Citas Asignadas")
        if df_prof.empty:
            st.info("No tienes citas asignadas actualmente.")
        else:
            cols_prof = [c for c in ["ID", "Fecha", "Inicio", "Fin", "Participante", "Estudio", "Visita", "Actividad", "Estado"] if c in df_prof.columns]
            st.dataframe(df_prof[cols_prof], use_container_width=True)

            with st.expander("🔄 Solicitar Reprogramación de una Cita a Coordinación"):
                c_col1, c_col2, c_col3 = st.columns([1.5, 2, 1])
                c_id = c_col1.selectbox("Cita a mover:", df_prof["ID"].tolist())
                c_mot = c_col2.text_input("Motivo:", "Imprevisto asistencia profesional")
                if c_col3.button("Enviar Solicitud", type="primary"):
                    svc.request_professional_reschedule(selected_res_id, c_id, c_mot)
                    st.success("Solicitud enviada a la bandeja de Coordinación.")

        st.divider()

        # --- BLOQUE INFERIOR: VISTA DE VISITA Y CURSO CLÍNICO ESTRUCTURADO ---
        st.subheader("📋 Vista de Visita y Curso Clínico Estructurado")
        pids_prof = sorted(df_prof["Participante"].unique()) if not df_prof.empty else sorted(w.participants.keys())
        sel_p = st.selectbox("Seleccionar Participante para revisar visita:", pids_prof)

        prog = svc.get_patient_protocol_progress(sel_p)
        p_obj = prog["participant"]
        proto = prog["protocol"]
        p_appts = w.active(sel_p)

        with st.container(border=True):
            h1, h2, h3, h4 = st.columns(4)
            h1.metric("Participante", sel_p, f"Estudio {proto.id}")
            h2.metric("Estado Clínico", p_obj.status)
            h3.metric("Preferencia Visitas", p_obj.preference)
            h4.metric("Acompañante", "Requerido (Sí)" if p_obj.companion else "No requerido")

        st.markdown("#### 🧭 Progreso del Protocolo (Schedule of Activities)")
        v_cols = st.columns(len(prog["visits_summary"]))
        for i, vs in enumerate(prog["visits_summary"]):
            badge = "✅" if vs["completed"] else ("🔵" if vs["total"] > 0 else "⚪")
            v_cols[i].metric(f"{badge} {vs['visit_id']}", f"{vs['done']}/{vs['total']} pruebas", vs["visit_name"][:18])

        if prog["clinical_rows"]:
            st.markdown("#### 🩺 Antecedentes y Continuidad Clínica (Registro Previo)")
            st.dataframe(pd.DataFrame(prog["clinical_rows"]), use_container_width=True)

        st.markdown("#### 📝 Registro del Curso Clínico Actual")
        with st.container(border=True):
            st.markdown("**1. Resumen Automático de Procedimientos del Paciente**")
            proc_cols = st.columns(3)
            for idx, a in enumerate(p_appts):
                act_name = proto.activities[a.act].name
                icon = "✅" if a.status == "COMPLETED" else ("🟢" if a.status == "CONFIRMED" else "🕒")
                proc_cols[idx % 3].markdown(
                    f"{icon} **{a.visit} · {act_name}** (`{a.status}`)\n\n📅 {fmt_date(a.start)} {fmt_hm(a.start)}"
                )

            st.divider()
            st.markdown("**2. Revisión de Seguridad y Valoración Médica**")
            col_f1, col_f2 = st.columns(2)
            safety_check = col_f1.selectbox(
                "Estado de revisión de seguridad previa (RM / PET / Analítica):",
                [
                    "Pendiente de revisar neuroimagen antes de siguiente dosis",
                    "Revisado: Sin hallazgos de seguridad (Apto para continuar)",
                    "Revisado: Hallazgo leve en seguimiento (Requiere control)"
                ],
                key=f"saf_{sel_p}"
            )
            ae_status = col_f2.selectbox(
                "Eventos Adversos (AE) activos:",
                [
                    "Sin eventos adversos activos reportados",
                    "Cefalea leve / fatiga post-infusión (En seguimiento)",
                    "Otro evento adverso registrado (Ver observaciones)"
                ],
                key=f"ae_{sel_p}"
            )
            obs_clinica = st.text_input(
                "Observaciones clínicas de la visita (opcional):",
                value="Paciente estable, buena tolerancia al protocolo.",
                key=f"obs_{sel_p}"
            )

            if st.button("💾 Validar y Guardar Curso Clínico", type="primary", key=f"save_clin_{sel_p}"):
                structured_summary = (
                    f"Seguridad: {safety_check} | Eventos Adversos: {ae_status} | Observaciones: {obs_clinica}"
                )
                svc.save_clinical_note(selected_res_id, sel_p, structured_summary)
                st.session_state[f"last_clin_{sel_p}"] = {
                    "safety": safety_check,
                    "ae": ae_status,
                    "obs": obs_clinica,
                    "author": res_obj.name
                }
                st.success("Curso clínico validado y guardado en formato estructurado.")

        if f"last_clin_{sel_p}" in st.session_state:
            nc = st.session_state[f"last_clin_{sel_p}"]
            st.info(
                f"📄 **Último Curso Clínico Validado** *(por {nc['author']})*\n\n"
                f"- **Seguridad:** {nc['safety']}\n"
                f"- **Eventos Adversos:** {nc['ae']}\n"
                f"- **Observaciones:** {nc['obs']}"
            )

# ==============================================================================
# PANEL D: PARTICIPANTE (CITAS ≤48H, MÚLTIPLES FECHAS, BANDEJA Y PREFERENCIAS)
# ==============================================================================
elif role == "Participante":
    st.title(f"👤 Portal del Participante — {selected_pid}")
    p_obj = w.participants[selected_pid]
    proto = w.protocols[p_obj.study]
    df_pac = pd.DataFrame(svc.get_visible_appointments(role, pid=selected_pid))

    all_notifs = getattr(svc, "user_notifs", [])
    pac_notifs = [n for n in all_notifs if n.get("target_type") == "PID" and n.get("target_id") == selected_pid]
    if selected_pid in getattr(svc, "patient_notices", {}):
        pac_notifs.insert(0, {
            "timestamp": "Reciente",
            "title": "Aviso de Coordinación",
            "message": svc.patient_notices[selected_pid],
            "level": "info"
        })
    pac_reqs = [r for r in svc.requests if r.get("pid") == selected_pid and r["id"].startswith("PAC-")]

    tab_pac_citas, tab_pac_inbox, tab_pac_avail = st.tabs([
        "📅 Mis Citas e Información del Estudio",
        f"📬 Mis Solicitudes y Avisos ({len(pac_notifs) + len(pac_reqs)})",
        "⚙️ Disponibilidad y Preferencias de Visita"
    ])

    # --- TAB 1: CITAS Y FAQ ---
    with tab_pac_citas:
        pending_appt_ids = svc.get_pending_appt_ids_for_patient(selected_pid)

        col_citas, col_faq = st.columns([1.7, 1])
        with col_citas:
            st.subheader("Mis Próximas Citas")
            if df_pac.empty:
                st.info("No tienes citas programadas.")
            else:
                for _, row in df_pac.iterrows():
                    ap_id = row["ID"]
                    ap_obj = w.appts[ap_id]
                    has_pending_req = ap_id in pending_appt_ids
                    minutes_until = ap_obj.start - w.now
                    within_2_days = 0 <= minutes_until <= 2 * DAY

                    with st.container(border=True):
                        c1, c2 = st.columns([2.2, 1.8])
                        c1.markdown(f"**{row['Fecha']} · {row['Inicio']} - {row['Fin']}**")
                        c1.write(f"Prueba: {row['Actividad']} (Visita {row['Visita']})")

                        if has_pending_req:
                            c1.warning("⏳ **Solicitud de cambio enviada a Coordinación** (Confirmación bloqueada hasta resolución)")
                        else:
                            c1.caption(f"Estado actual: **{row['Estado']}**")

                        # Regla: Solo confirmar en los 2 días anteriores a la prueba
                        if not has_pending_req and row["Estado"] == "PROPOSED":
                            if within_2_days:
                                if c2.button("✅ Confirmar Asistencia", key=f"conf_{ap_id}", type="primary"):
                                    svc.confirm_appointment(selected_pid, ap_id)
                                    st.rerun()
                            else:
                                days_left = max(1, minutes_until // DAY)
                                c2.info(f"🔒 Confirmación disponible 2 días antes de la cita (faltan ~{days_left} días)")

                        # Solicitud de cambio con múltiples opciones de fecha y franja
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
                                    opciones = [f"- Opción 1: {d1.isoformat()} ({s1})"]
                                    if use_opt2:
                                        opciones.append(f"- Opción 2: {d2.isoformat()} ({s2})")
                                    if use_opt3:
                                        opciones.append(f"- Opción 3: {d3.isoformat()} ({s3})")
                                    combined_slots = "\n".join(opciones)
                                    svc.request_patient_change(selected_pid, ap_id, d1, combined_slots, motivo_pac)
                                    st.rerun()

        with col_faq:
            st.subheader(f"ℹ️ Información del Estudio ({proto.id})")
            with st.expander("¿Debo venir acompañado/a?"):
                st.write("Sí, es necesario acudir con acompañante para las evaluaciones." if p_obj.companion else "No es obligatorio acudir con acompañante.")
            with st.expander("¿Qué pruebas incluye este ensayo?"):
                for act in proto.activities.values():
                    st.write(f"• **{act.name}** ({act.dur} min): {act.note or 'Sin preparación especial.'}")
            with st.expander("¿Cuándo puedo confirmar mi cita?"):
                st.write("La confirmación de asistencia se habilita automáticamente 2 días (48 horas) antes de la fecha programada.")

    # --- TAB 2: BANDEJA DE SOLICITUDES Y NOTIFICACIONES ---
    with tab_pac_inbox:
        col_n, col_s = st.columns(2)
        with col_n:
            st.subheader("🔔 Notificaciones de Coordinación")
            if not pac_notifs:
                st.info("No tienes notificaciones nuevas sobre cambios en tus citas.")
            else:
                for n in pac_notifs:
                    lvl = n.get("level", "info")
                    msg = f"**[{n.get('timestamp', '')}] {n.get('title', '')}**\n\n{n.get('message', '')}"
                    if lvl == "warning":
                        st.warning(msg)
                    elif lvl == "error":
                        st.error(msg)
                    else:
                        st.info(msg)

        with col_s:
            st.subheader("📋 Estado de Mis Solicitudes")
            if not pac_reqs:
                st.info("No has realizado ninguna solicitud de cambio.")
            else:
                for r in pac_reqs:
                    badge = "🟡 PENDIENTE" if r["status"] == "PENDIENTE" else ("🟢 APROBADA" if r["status"] == "RESUELTA" else "🔴 RECHAZADA")
                    with st.container(border=True):
                        st.markdown(f"**[{badge}] {r['id']}** — Cita `{r['appt_id']}` ({r['created_at']})")
                        st.caption(r["detalle"])
                        if r.get("preferencia_paciente"):
                            st.markdown(r["preferencia_paciente"])
                        if r.get("resolucion"):
                            st.info(f"**Respuesta:** {r['resolucion']}")

    # --- TAB 3: EDITAR DISPONIBILIDAD Y PREFERENCIAS DE VISITA ---
    with tab_pac_avail:
        col_av, col_pref = st.columns(2)

        with col_av:
            st.subheader("🕒 Mi Disponibilidad Semanal")
            st.caption("Indica qué días y franja horaria puedes acudir al hospital.")

            cur_avail = w.avail.get(selected_pid, {})
            default_days = [wd for wd, slots in cur_avail.items() if slots] or [1, 2, 3, 4, 5]
            sample_slot = next((slots[0] for slots in cur_avail.values() if slots), (480, 840))
            def_ini = f"{sample_slot[0]//60:02d}:{sample_slot[0]%60:02d}"
            def_fin = f"{sample_slot[1]//60:02d}:{sample_slot[1]%60:02d}"

            sel_days = st.multiselect(
                "Días de la semana disponibles:",
                options=[1, 2, 3, 4, 5],
                default=[d for d in default_days if d in [1, 2, 3, 4, 5]],
                format_func=lambda d: DAYS_ES[d]
            )
            av_c1, av_c2 = st.columns(2)
            av_ini = av_c1.text_input("Hora inicio (HH:MM):", value=def_ini)
            av_fin = av_c2.text_input("Hora fin (HH:MM):", value=def_fin)

            if st.button("💾 Guardar Disponibilidad Horaria", type="primary"):
                if not sel_days:
                    st.error("Debes seleccionar al menos un día disponible.")
                else:
                    if hasattr(svc, "update_patient_availability"):
                        conflicts = svc.update_patient_availability(selected_pid, sel_days, av_ini, av_fin)
                    else:
                        s_min, e_min = hm2m(av_ini), hm2m(av_fin)
                        new_map = {wd: [(s_min, e_min)] for wd in sel_days}
                        w.avail[selected_pid] = new_map
                        conflicts = [
                            ap for ap in w.active(selected_pid)
                            if ap.status != "COMPLETED" and ap.start >= w.now and (
                                    iso_wd(ap.day) not in new_map or (ap.start % DAY) < s_min or (ap.end % DAY) > e_min
                            )
                        ]
                        if conflicts:
                            days_txt = ", ".join(DAYS_ES[d] for d in sorted(sel_days))
                            days_ca = " i ".join(DAYS_CA_REV[d] for d in sorted(sel_days))
                            req_id = f"AVAIL-{len(svc.requests)+1:03d}"
                            svc.requests.insert(0, {
                                "id": req_id,
                                "tipo": "CAMBIO DISPONIBILIDAD PARTICIPANTE (CON CONFLICTO)",
                                "status": "PENDIENTE",
                                "created_at": fmt_hm(w.now),
                                "pid": selected_pid,
                                "appt_id": conflicts[0].id,
                                "detalle": f"{selected_pid} actualizó disponibilidad a {days_txt} ({av_ini}-{av_fin}). Choca con {len(conflicts)} cita(s).",
                                "scenario": {
                                    "scenario_id": req_id,
                                    "type": "LIMIT_AVAILABILITY",
                                    "target_id": selected_pid,
                                    "trigger_at": f"{fmt_date(w.now)}T{fmt_hm(w.now)}",
                                    "accio": f"només {days_ca} {av_ini}-{av_fin}"
                                }
                            })

                    if conflicts:
                        c_list = ", ".join(f"{a.id} ({fmt_date(a.start)})" for a in conflicts)
                        st.warning(
                            f"⚠️ Disponibilidad guardada. {len(conflicts)} cita(s) ({c_list}) quedan fuera de tu nuevo horario "
                            "y se ha notificado a Coordinación para reprogramarlas."
                        )
                    else:
                        st.success("✅ Disponibilidad horaria actualizada sin conflictos.")

        with col_pref:
            st.subheader("🎛️ Mis Preferencias de Organización de Visitas")
            st.caption("Personaliza cómo prefieres que el sistema agrupe tus pruebas y visitas.")

            pref_options = [
                "Agrupar pruebas en el menor número de días (Compacta)",
                "Priorizar la primera fecha posible (Earliest)",
                "Evitar esperas largas entre pruebas del mismo día",
                "Preferencia horario de primera hora (08:00 - 11:00)"
            ]
            cur_idx = 0
            for idx_p, opt in enumerate(pref_options):
                if p_obj.preference.lower() in opt.lower():
                    cur_idx = idx_p
                    break

            new_pref = st.selectbox("Estilo de planificación preferido:", pref_options, index=cur_idx)
            new_companion = st.checkbox("Acudiré con acompañante a las visitas", value=p_obj.companion)
            extra_pref_note = st.text_input(
                "Observaciones adicionales para Coordinación:",
                value=p_obj.attrs.get("nota_preferencia", "")
            )

            if st.button("💾 Guardar Preferencias de Visita", type="primary"):
                if hasattr(svc, "update_patient_preferences"):
                    svc.update_patient_preferences(selected_pid, new_pref, new_companion, extra_pref_note)
                else:
                    p_obj.preference = new_pref
                    p_obj.companion = new_companion
                    p_obj.attrs["nota_preferencia"] = extra_pref_note
                    future_prop = [a for a in w.active(selected_pid) if a.status == "PROPOSED" and a.start > w.now]
                    if future_prop:
                        req_id = f"PREF-{len(svc.requests)+1:03d}"
                        svc.requests.insert(0, {
                            "id": req_id,
                            "tipo": "ACTUALIZACIÓN DE PREFERENCIAS (PARTICIPANTE)",
                            "status": "PENDIENTE",
                            "created_at": fmt_hm(w.now),
                            "pid": selected_pid,
                            "appt_id": future_prop[0].id,
                            "preferencia_paciente": f"- Preferencia: {new_pref}\n- Acompañante: {'Sí' if new_companion else 'No'}",
                            "detalle": f"{selected_pid} actualizó sus preferencias de visita ('{new_pref}').",
                            "scenario": {
                                "scenario_id": req_id,
                                "type": "CANCEL_APPOINTMENT",
                                "target_id": selected_pid,
                                "reference": future_prop[0].id,
                                "trigger_at": f"{fmt_date(w.now)}T{fmt_hm(w.now)}",
                                "accio": f"Reoptimizar según nueva preferencia de {selected_pid}: {new_pref}"
                            }
                        })
                st.success("✅ Preferencias de visita actualizadas y sincronizadas con Coordinación.")