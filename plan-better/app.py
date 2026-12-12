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
from planbetter.timeutil import fmt_date, fmt_hm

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

# ==============================================================================
# 2. SELECTOR DE ROL, RELOJ SIMULADO Y VISIBILIDAD (RBAC)
# ==============================================================================
st.sidebar.title("🏥 Plan Better")
st.sidebar.caption("Unitat de Memòria · Sant Pau")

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
    st.session_state.pop("active_incident_res", None)
    st.session_state.pop("active_req_id", None)
    st.session_state.pop("sim_panel_res", None)
    st.rerun()


def render_incident_result(res, source_request_id: str = None):
    """Renderiza el resultado de evaluación del motor con comparativa de métricas y confirmación."""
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
                    if st.button("✅ Confirmar y Aplicar", key=f"apply_{res.scenario['scenario_id']}_{alt.key}_{idx}"):
                        svc.apply_reprogramming(res, alt.key, source_request_id=source_request_id)
                        st.session_state.pop("active_incident_res", None)
                        st.session_state.pop("noshow_incident_res", None)
                        st.session_state.pop("active_req_id", None)
                        st.success("Cambios aplicados al calendario real y notificaciones enviadas.")
                        st.rerun()


# ==============================================================================
# PANEL A: COORDINACIÓN (TORRE DE CONTROL)
# ==============================================================================
if role == "Coordinación":
    st.title("🎛️ Torre de Control — Coordinación")

    df_all = pd.DataFrame(svc.get_visible_appointments(role))
    violations = svc.validate_schedule()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Citas Activas", len(df_all))
    c2.metric("Completadas (Pasadas)", completed_count)
    c3.metric("Solicitudes / Colisiones", pending_count)
    c4.metric("Violaciones Protocolo", len(violations))

    tab_cal, tab_req, tab_noshow, tab_sim, tab_log = st.tabs([
        "📅 Calendario Global (Gantt)",
        f"📥 Bandeja Solicitudes ({pending_count})",
        f"✅ Control Asistencia / No-Shows ({completed_count})",
        "🧪 Escenarios e Incidencias (E01-E06)",
        "📜 Historial de Auditoría"
    ])

    # --- TAB 1: GANTT ---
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
                st.dataframe(df_view.drop(columns=["Start_DT", "End_DT", "Recursos_IDs"]), use_container_width=True)
            else:
                st.info("No hay citas que coincidan con los filtros seleccionados.")

    with tab_req:
        st.subheader("Solicitudes de Participantes y Alertas de Sección")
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
                        col_info.info(f"📅 **Preferencia solicitada por el paciente:** {req['preferencia_paciente']}")

                    if req["status"] == "PENDIENTE":
                        if col_act.button("⚙️ Calcular Reprogramación", key=f"sim_{req['id']}", type="primary"):
                            st.session_state.active_incident_res = svc.evaluate_scenario(req["scenario"])
                            st.session_state.active_req_id = req["id"]

                        reject_reason = col_act.text_input("Motivo rechazo:", key=f"rej_txt_{req['id']}", placeholder="Ej. Fuera de ventana")
                        if col_act.button("❌ Rechazar Solicitud", key=f"rej_{req['id']}"):
                            svc.reject_request(req["id"], reject_reason)
                            st.rerun()

        if "active_incident_res" in st.session_state:
            st.divider()
            render_incident_result(st.session_state.active_incident_res, st.session_state.get("active_req_id"))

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

    # --- TAB 3: CONTROL DE ASISTENCIA / NO-SHOWS ---
    with tab_noshow:
        st.subheader("✅ Registro de Citas Completadas y Gestión de Ausencias (No-Show)")
        st.caption(
            "Las citas cuya fecha/hora ya ha pasado respecto al reloj simulado pasan automáticamente a COMPLETED. "
            "Si un participante no asistió, márcalo aquí: el motor reprogramará la prueba y desplazará también las "
            "visitas posteriores dependientes (incluso si ya estaban CONFIRMED, como una consulta médica tras un escáner)."
        )

        df_comp = df_all[df_all["Estado"] == "COMPLETED"] if not df_all.empty else pd.DataFrame()
        if df_comp.empty:
            st.info("Aún no hay citas en estado COMPLETED. Usa los botones '⏩ +2 días' o '⏩ +7 días' en la barra lateral para avanzar el reloj simulado.")
        else:
            for _, row in df_comp.iterrows():
                ap_id = row["ID"]
                with st.container(border=True):
                    c_info, c_btn = st.columns([3.2, 1.3])
                    c_info.markdown(f"**`{ap_id}` · {row['Participante']}** — {row['Actividad']} (Visita {row['Visita']})")
                    c_info.caption(f"Fecha prevista: {row['Fecha']} ({row['Inicio']}-{row['Fin']}) · Recursos: {row['Recursos']}")

                    if c_btn.button("❌ No asistió (Reprogramar)", key=f"noshow_{ap_id}", type="primary"):
                        # Preparamos una copia donde esta cita vuelve a ser reprogramable a partir de w.now
                        w_noshow = w.copy()
                        ap_target = w_noshow.appts[ap_id]
                        ap_target.status = "PROPOSED"
                        # También ponemos en PROPOSED las citas futuras dependientes del participante para que el solver
                        # pueda moverlas si la precedencia/informe lo exige (ej. consulta tras RM/PET)
                        for other_ap in w_noshow.active(ap_target.pid):
                            if other_ap.id != ap_id and other_ap.start >= ap_target.start and other_ap.status == "CONFIRMED":
                                other_ap.status = "PROPOSED"

                        sc_noshow = {
                            "scenario_id": f"NOSHOW_{ap_id}",
                            "type": "CANCEL_APPOINTMENT",
                            "target_id": ap_target.pid,
                            "reference": ap_id,
                            "trigger_at": f"{fmt_date(w.now)}T{fmt_hm(w.now)}",
                            "accio": f"Incomparecencia (No-Show) de {ap_target.pid} en {ap_id} ({row['Actividad']}). Recálculo de prueba y citas dependientes."
                        }
                        st.session_state.noshow_incident_res = run_scenario(w_noshow, sc_noshow)
                        log_event("Coordinación", "Coord. Principal", "No-Show Reportado",
                                  f"{ap_target.pid} no asistió a {ap_id} ({row['Fecha']}). Calculando alternativas.")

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

    # --- TAB 5: AUDITORÍA ---
    with tab_log:
        if svc.audit_log:
            st.dataframe(pd.DataFrame(svc.audit_log), use_container_width=True)
        else:
            st.caption("Sin cambios registrados aún.")

# ==============================================================================
# PANEL B: RESPONSABLE DE SECCIÓN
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
            st.dataframe(df_sec.drop(columns=["Start_DT", "End_DT", "Recursos_IDs"]), use_container_width=True)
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
# PANEL C: PROFESIONAL
# ==============================================================================
elif role == "Profesional":
    res_obj = w.resources[selected_res_id]
    st.title(f"🩺 Panel Profesional — {res_obj.name}")

    df_prof = pd.DataFrame(svc.get_visible_appointments(role, res_id=selected_res_id))

    col_agenda, col_visita = st.columns([1.2, 1.8])
    with col_agenda:
        st.subheader("Mis Citas Asignadas")
        if df_prof.empty:
            st.info("No tienes citas asignadas actualmente.")
        else:
            st.dataframe(df_prof[["Fecha", "Inicio", "Participante", "Visita", "Actividad", "Estado"]], use_container_width=True)

            st.divider()
            st.markdown("**Solicitar Reprogramación a Coordinación**")
            c_id = st.selectbox("Cita a mover:", df_prof["ID"].tolist())
            c_mot = st.text_input("Motivo:", "Imprevisto asistencia profesional")
            if st.button("Enviar Solicitud a Coordinación"):
                svc.request_professional_reschedule(selected_res_id, c_id, c_mot)
                st.success("Solicitud enviada a la bandeja de Coordinación.")

    with col_visita:
        st.subheader("📋 Vista de Visita y Continuidad Clínica")
        pids_prof = sorted(df_prof["Participante"].unique()) if not df_prof.empty else sorted(w.participants.keys())
        sel_p = st.selectbox("Seleccionar Participante:", pids_prof)

        prog = svc.get_patient_protocol_progress(sel_p)
        p_obj = prog["participant"]
        proto = prog["protocol"]

        st.markdown(f"**Recorrido Protocolo {proto.id}** (Preferencia: *{p_obj.preference}* | Acompañante: *{'Sí' if p_obj.companion else 'No'}*)")
        v_cols = st.columns(len(prog["visits_summary"]))
        for i, vs in enumerate(prog["visits_summary"]):
            badge = "✅" if vs["completed"] else ("🔵" if vs["total"] > 0 else "⚪")
            v_cols[i].metric(f"{badge} {vs['visit_id']}", f"{vs['done']}/{vs['total']} pruebas", vs["visit_name"][:15])

        if prog["clinical_rows"]:
            st.markdown("**Continuidad Clínica y Revisión Previa:**")
            st.dataframe(pd.DataFrame(prog["clinical_rows"]), use_container_width=True)

        st.markdown("**Borrador Curso Clínico (Revisable):**")
        edited_note = st.text_area("Editar curso clínico antes de validar:", value=prog["draft_note"], height=130)
        if st.button("Guardar y Validar Curso Clínico"):
            svc.save_clinical_note(selected_res_id, sel_p, edited_note)
            st.success("Curso clínico guardado en el historial.")

# ==============================================================================
# PANEL D: PARTICIPANTE
# ==============================================================================
elif role == "Participante":
    st.title(f"👤 Portal del Participante — {selected_pid}")
    p_obj = w.participants[selected_pid]
    proto = w.protocols[p_obj.study]
    df_pac = pd.DataFrame(svc.get_visible_appointments(role, pid=selected_pid))

    if selected_pid in svc.patient_notices:
        notice = svc.patient_notices[selected_pid]
        if notice.startswith("✅"):
            st.success(notice)
        else:
            st.error(notice)

    pending_appt_ids = svc.get_pending_appt_ids_for_patient(selected_pid)

    col_citas, col_faq = st.columns([1.6, 1])
    with col_citas:
        st.subheader("Mis Próximas Citas")
        if df_pac.empty:
            st.info("No tienes citas programadas.")
        else:
            for _, row in df_pac.iterrows():
                ap_id = row["ID"]
                has_pending_req = ap_id in pending_appt_ids

                with st.container(border=True):
                    c1, c2 = st.columns([2.5, 1.5])
                    c1.markdown(f"**{row['Fecha']} · {row['Inicio']} - {row['Fin']}**")
                    c1.write(f"Prueba: {row['Actividad']} (Visita {row['Visita']})")

    # --- TAB 1: CITAS Y FAQ ---
    with tab_pac_citas:
        pending_appt_ids = {
            r["appt_id"] for r in st.session_state.requests
            if r.get("pid") == selected_pid and r["status"] == "PENDIENTE"
        }

        col_citas, col_faq = st.columns([1.7, 1])
        with col_citas:
            st.subheader("Mis Próximas Citas")
            if df_pac.empty:
                st.info("No tienes citas programadas.")
            else:
                for _, row in df_pac.iterrows():
                    ap_id = row["ID"]
                    ap_obj = row["raw"]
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

                        if not has_pending_req and row["Estado"] == "PROPOSED":
                            if within_2_days:
                                if c2.button("✅ Confirmar Asistencia", key=f"conf_{ap_id}", type="primary"):
                                    ap_obj.status = "CONFIRMED"
                                    log_event("Participante", selected_pid, "Cita Confirmada", f"Cita {ap_id}")
                                    st.rerun()
                            else:
                                days_left = max(1, minutes_until // DAY)
                                c2.info(f"🔒 Confirmación disponible 2 días antes de la cita (faltan ~{days_left} días)")

                        if not has_pending_req and row["Estado"] != "COMPLETED":
                            with c2.expander("🔄 Solicitar Cambio"):
                                st.warning(
                                    "⚠️ **Aviso importante:** Cambiar la fecha de esta cita puede obligar a "
                                    "reprogramar tus próximas sesiones del estudio para respetar los tiempos médicos."
                                )
                                cur_date = date.fromisoformat(row["Fecha"])
                                min_d_pac = date.fromisoformat(fmt_date(w.now))
                                franjas = ["Mañana (08:00 - 11:00)", "Mediodía (11:00 - 14:00)", "Todo el día (08:00 - 14:00)"]

                    if not has_pending_req and row["Estado"] == "PROPOSED":
                        if c2.button("✅ Confirmar Asistencia", key=f"conf_{ap_id}"):
                            svc.confirm_appointment(selected_pid, ap_id)
                            st.rerun()

                    if not has_pending_req and row["Estado"] != "COMPLETED":
                        with c2.expander("🔄 Solicitar Cambio"):
                            st.warning(
                                "⚠️ **Aviso importante:** Cambiar la fecha de esta cita puede obligar a "
                                "reprogramar tus próximas sesiones del estudio para respetar los tiempos médicos."
                            )
                            cur_date = date.fromisoformat(row["Fecha"])
                            pref_date = st.date_input(
                                "¿Qué día preferirías?",
                                value=cur_date + timedelta(days=2),
                                min_value=date.fromisoformat(fmt_date(w.now)),
                                key=f"d_pref_{ap_id}"
                            )
                            pref_slot = st.selectbox(
                                "Franja horaria preferida:",
                                ["Mañana (08:00 - 11:00)", "Mediodía (11:00 - 14:00)", "Indiferente"],
                                key=f"s_pref_{ap_id}"
                            )
                            motivo_pac = st.text_input("Motivo (opcional):", key=f"mot_{ap_id}")

                            if st.button("Enviar Solicitud a Coordinación", key=f"send_req_{ap_id}", type="primary"):
                                svc.request_patient_change(selected_pid, ap_id, pref_date, pref_slot, motivo_pac)
                                st.rerun()

    with col_faq:
        st.subheader(f"ℹ️ Información del Estudio ({proto.id})")
        with st.expander("¿Debo venir acompañado/a?"):
            st.write("Sí, es necesario acudir con acompañante para las evaluaciones." if p_obj.companion else "No es obligatorio acudir con acompañante.")
        with st.expander("¿Qué pruebas incluye este ensayo?"):
            for act in proto.activities.values():
                st.write(f"• **{act.name}** ({act.dur} min): {act.note or 'Sin preparación especial.'}")
        with st.expander("¿Qué ocurre si pido cambiar una cita?"):
            st.write("Tu solicitud pasa al equipo de Coordinación. Como las pruebas siguen un orden médico estricto, mover una cita puede desplazar las siguientes visitas. Te avisaremos en cuanto esté confirmada.")
