import os
import sys
from copy import deepcopy
from datetime import datetime
import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from planbetter.world import load_world
from planbetter.planner import plan_all, plan_participant
from planbetter.validator import validate_all
from planbetter.timeutil import fmt_date, fmt_hm, DAY

st.set_page_config(page_title="Plan Better - Unitat de Memòria", layout="wide")

# ==============================================================================
# 1. INICIALIZACIÓN DE ESTADO Y CAPA DE AUDITORÍA
# ==============================================================================
if "world" not in st.session_state:
    w = load_world(ROOT)
    plan_all(w, strategy="compact", d0_order="pref", status="PROPOSED")
    st.session_state.world = w
    st.session_state.audit_log = []          # Historial de cambios (trazabilidad)
    st.session_state.proposals = []          # Propuestas pendientes de validar por Coordinación

w = st.session_state.world

def log_event(actor_role: str, actor_name: str, action: str, detail: str):
    st.session_state.audit_log.insert(0, {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "rol": actor_role,
        "usuario": actor_name,
        "accion": action,
        "detalle": detail
    })

# Helper para deducir a qué Servicio/Sección pertenece cada recurso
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
# 2. SELECTOR DE ROL Y CONTEXTO DE VISIBILIDAD (RBAC)
# ==============================================================================
st.sidebar.title("🏥 Plan Better")
st.sidebar.caption("Unitat de Memòria · Sant Pau")

role = st.sidebar.selectbox(
    "Rol activo (Demo RBAC):",
    ["Coordinación", "Responsable de Sección", "Profesional", "Participante"]
)

# Contexto específico según el rol elegido
selected_service = None
selected_res_id = None
selected_pid = None

if role == "Responsable de Sección":
    selected_service = st.sidebar.selectbox("Tu Sección / Servicio:", ALL_SERVICES)
elif role == "Profesional":
    # Filtramos recursos que parezcan personas o permitimos elegir cualquier recurso asignable
    res_options = {f"{r.name} ({r.id})": r.id for r in w.resources.values()}
    label = st.sidebar.selectbox("Tu Perfil / Agenda:", list(res_options.keys()))
    selected_res_id = res_options[label]
elif role == "Participante":
    selected_pid = st.sidebar.selectbox("Participante:", sorted(w.participants.keys()))

st.sidebar.divider()
st.sidebar.markdown("**Reglas de visibilidad activas:**")
if role == "Coordinación":
    st.sidebar.info("Acceso total: todas las agendas, estudios, alertas y validación final.")
elif role == "Responsable de Sección":
    st.sidebar.info(f"Solo recursos y pruebas de **{selected_service}**. Sin datos clínicos.")
elif role == "Profesional":
    st.sidebar.info(f"Solo tus citas asignadas y acceso clínico a tus pacientes.")
elif role == "Participante":
    st.sidebar.info(f"Solo tu agenda personal, confirmaciones y FAQ del protocolo.")

# Helper de conversión de citas a DataFrame filtrado por permisos
def get_visible_appointments(world, role, service=None, res_id=None, pid=None) -> pd.DataFrame:
    rows = []
    for ap in world.appts.values():
        if ap.status == "CANCELLED":
            continue
        proto = world.protocols[ap.study]
        act = proto.activities[ap.act]

        # --- FILTRO DE VISIBILIDAD POR ROL ---
        if role == "Responsable de Sección" and act.service != service:
            continue
        if role == "Profesional" and res_id not in ap.res:
            continue
        if role == "Participante" and ap.pid != pid:
            continue

        # Ocultar detalles sensibles si no es clínico/coordinación
        act_label = act.name if role != "Participante" else f"{act.name} (Edificio {act.building})"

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
            "Recursos": ", ".join(ap.res),
            "Estado": ap.status,
            "Start_DT": f"{fmt_date(ap.start)} {fmt_hm(ap.start)}",
            "End_DT": f"{fmt_date(ap.end)} {fmt_hm(ap.end)}",
            "raw": ap
        })
    return pd.DataFrame(rows)

# ==============================================================================
# 3. MOTOR DE ALTERNATIVAS DE REPROGRAMACIÓN (USANDO world.copy())
# ==============================================================================
def generate_repro_options(base_world, cancel_appt_id: str, reason: str):
    """Genera hasta 3 alternativas sin modificar el mundo real hasta que Coordinación apruebe."""
    ap_target = base_world.appts[cancel_appt_id]
    pid = ap_target.pid
    alternatives = []

    configs = [
        ("Opción A: Mínimo desplazamiento (Compacta)", "compact", "pref"),
        ("Opción B: Primera fecha disponible", "earliest", "earliest"),
        ("Opción C: Priorizando preferencia D0", "earliest", "pref"),
    ]

    seen_signatures = set()
    for title, strat, d0_ord in configs:
        w_sim = base_world.copy()
        w_sim.cancel(cancel_appt_id, note=reason)

        # Conservamos COMPLETED y CONFIRMED (excepto la cancelada)
        fixed = {
            (a.visit, a.act): a
            for a in w_sim.active(pid)
            if a.status in ("COMPLETED", "CONFIRMED")
        }
        # Eliminamos las PROPOSED antiguas del participante para recalcularlas limpio
        for a in list(w_sim.active(pid)):
            if a.status == "PROPOSED":
                w_sim.remove(a.id)

        res = plan_participant(w_sim, pid, strategy=strat, d0_order=d0_ord, fixed=fixed, not_before=w_sim.now)
        if res.ok:
            # Firma única para no mostrar opciones idénticas
            sig = tuple((a.visit, a.act, a.start, a.res) for a in w_sim.active(pid))
            if sig not in seen_signatures:
                seen_signatures.add(sig)
                days_used = len({a.day for a in w_sim.active(pid)})
                alternatives.append({
                    "titulo": title,
                    "world_sim": w_sim,
                    "nuevas_citas": res.appts,
                    "dias_presenciales": days_used,
                    "impacto": f"Reprograma {len(res.appts)} actividad(es). Total días paciente: {days_used}. Otros participantes: 0 cambios."
                })
    return alternatives

# ==============================================================================
# 4. RENDERIZADO DE PANELES SEGÚN ROL
# ==============================================================================

# ------------------------------------------------------------------------------
# PANEL A: COORDINACIÓN (TORRE DE CONTROL)
# ------------------------------------------------------------------------------
if role == "Coordinación":
    st.title("🎛️ Torre de Control — Coordinación")

    df_all = get_visible_appointments(w, role)
    violations = validate_all(w, complete=True)

    # KPIs superiores
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Citas Activas", len(df_all))
    c2.metric("Pendientes Confirmar", len(df_all[df_all["Estado"] == "PROPOSED"]) if not df_all.empty else 0)
    c3.metric("Alertas / Violaciones", len(violations))
    c4.metric("Propuestas Repro", len(st.session_state.proposals))

    tab_cal, tab_repro, tab_alerts, tab_log = st.tabs([
        "📅 Calendario Global", "🔄 Reprogramación y Validación", "⚠️ Alertas y Saturación", "📜 Historial (Auditoría)"
    ])

    with tab_cal:
        col_f1, col_f2 = st.columns(2)
        study_filter = col_f1.multiselect("Filtrar Estudio:", sorted(w.protocols.keys()), default=sorted(w.protocols.keys()))
        pid_filter = col_f2.multiselect("Filtrar Participante:", sorted(w.participants.keys()))

        df_view = df_all[df_all["Estudio"].isin(study_filter)] if not df_all.empty else df_all
        if pid_filter and not df_view.empty:
            df_view = df_view[df_view["Participante"].isin(pid_filter)]

        if not df_view.empty:
            fig = px.timeline(
                df_view, x_start="Start_DT", x_end="End_DT", y="Participante",
                color="Servicio", hover_data=["Visita", "Actividad", "Recursos", "Estado"],
                title="Cronograma por Participante y Servicio"
            )
            fig.update_yaxes(autorange="reversed")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(df_view.drop(columns=["Start_DT", "End_DT", "raw"]), use_container_width=True)

    with tab_repro:
        st.subheader("Simular Cancelación / Reprogramación")
        if not df_all.empty:
            col1, col2, col3 = st.columns([2, 2, 1])
            appt_choices = {f"{r['ID']} | {r['Participante']} - {r['Actividad']} ({r['Fecha']} {r['Inicio']})": r['ID'] for _, r in df_all.iterrows()}
            sel_appt_label = col1.selectbox("Seleccionar cita afectada:", list(appt_choices.keys()))
            motivo = col2.text_input("Motivo de la incidencia:", "Avería de equipo / Solicitud participante")
            if col3.button("Calcular Alternativas", type="primary"):
                alts = generate_repro_options(w, appt_choices[sel_appt_label], motivo)
                st.session_state.current_alts = (appt_choices[sel_appt_label], motivo, alts)

        if "current_alts" in st.session_state:
            target_id, mot, alts = st.session_state.current_alts
            st.markdown(f"**Alternativas calculadas para {target_id}** *(nada se aplica hasta confirmar)*:")
            if not alts:
                st.error("No existe combinación válida dentro de ventana con los recursos actuales. Valora abrir franjas extraordinarias.")
            else:
                cols = st.columns(len(alts))
                for idx, alt in enumerate(alts):
                    with cols[idx]:
                        st.info(f"**{alt['titulo']}**")
                        st.write(alt["impacto"])
                        for na in alt["nuevas_citas"]:
                            st.caption(f"• {na.visit} {na.act}: {fmt_date(na.start)} {fmt_hm(na.start)} ({','.join(na.res)})")
                        if st.button(f"✅ Validar y Aplicar ({idx+1})", key=f"apply_{idx}"):
                            st.session_state.world = alt["world_sim"]
                            log_event("Coordinación", "Coord. Principal", "Reprogramación Validada", f"Cita {target_id} ({mot}) -> {alt['titulo']}")
                            del st.session_state.current_alts
                            st.success("Agenda actualizada y notificaciones enviadas a paciente, sala y equipo.")
                            st.rerun()

    with tab_alerts:
        st.subheader("Incidencias de partida y validación de reglas")
        if violations:
            for v in violations:
                st.error(f"[{v.rule}] {v.msg}")
        else:
            st.success("0 violaciones de protocolo en la planificación actual.")
        if w.incidents:
            st.markdown("**Incidencias registradas en CSV:**")
            st.dataframe(pd.DataFrame(w.incidents), use_container_width=True)

    with tab_log:
        if st.session_state.audit_log:
            st.dataframe(pd.DataFrame(st.session_state.audit_log), use_container_width=True)
        else:
            st.caption("Aún no se han registrado modificaciones manuales en esta sesión.")

# ------------------------------------------------------------------------------
# PANEL B: RESPONSABLE DE SECCIÓN
# ------------------------------------------------------------------------------
elif role == "Responsable de Sección":
    st.title(f"🏢 Panel de Sección — {selected_service}")

    sec_resources = [r for r in w.resources.values() if RES_SERVICES.get(r.id) == selected_service]
    df_sec = get_visible_appointments(w, role, service=selected_service)

    col1, col2 = st.columns([2, 1])
    with col1:
        st.subheader("Agenda de la Sección")
        if not df_sec.empty:
            st.dataframe(df_sec.drop(columns=["Start_DT", "End_DT", "raw"]), use_container_width=True)
        else:
            st.info("No hay pruebas programadas en esta sección.")

    with col2:
        st.subheader("Bloquear Disponibilidad / Sala")
        res_map = {f"{r.name} ({r.id})": r.id for r in sec_resources}
        b_res = st.selectbox("Recurso / Sala:", list(res_map.keys()))
        b_date = st.date_input("Fecha bloqueo:", value=datetime(2027, 1, 15))
        b_ini = st.text_input("Hora inicio (HH:MM):", "08:00")
        b_fin = st.text_input("Hora fin (HH:MM):", "14:00")
        b_motivo = st.text_input("Motivo:", "Mantenimiento preventivo")
        if st.button("Registrar Bloqueo y Avisar Coordinación"):
            from planbetter.timeutil import abs_dt
            s_abs = abs_dt(b_date, b_ini)
            e_abs = abs_dt(b_date, b_fin)
            w.cal.add_block(res_map[b_res], s_abs, e_abs)
            log_event("Responsable Sección", selected_service, "Bloqueo Recurso", f"{b_res} el {b_date} ({b_ini}-{b_fin}): {b_motivo}")
            st.warning("Bloqueo aplicado. Se ha enviado alerta a Coordinación para revisar posibles colisiones.")

# ------------------------------------------------------------------------------
# PANEL C: PROFESIONAL (MÉDICO / NEUROPSICÓLOGO / ENFERMERÍA)
# ------------------------------------------------------------------------------
elif role == "Profesional":
    res_obj = w.resources[selected_res_id]
    st.title(f"🩺 Panel Profesional — {res_obj.name}")

    df_prof = get_visible_appointments(w, role, res_id=selected_res_id)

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
            if st.button("Enviar Solicitud de Cambio"):
                log_event("Profesional", res_obj.name, "Solicitud Reprogramación", f"Cita {c_id}: {c_mot}")
                st.success("Solicitud enviada a Coordinación.")

    with col_visita:
        st.subheader("📋 Vista de Visita y Continuidad Clínica")
        pids_prof = sorted(df_prof["Participante"].unique()) if not df_prof.empty else sorted(w.participants.keys())
        sel_p = st.selectbox("Seleccionar Participante:", pids_prof)
        p_obj = w.participants[sel_p]
        proto = w.protocols[p_obj.study]

        # 1. Recorrido visual del protocolo (SoA)
        p_appts = w.active(sel_p)
        by_visit = {}
        for a in p_appts:
            by_visit.setdefault(a.visit, []).append(a)

        st.markdown(f"**Recorrido Protocolo {proto.id}** (Preferencia: *{p_obj.preference}* | Acompañante: *{'Sí' if p_obj.companion else 'No'}*)")
        v_cols = st.columns(len(proto.visits))
        for i, v in enumerate(proto.visits):
            v_apps = by_visit.get(v.id, [])
            done = sum(1 for x in v_apps if x.status == "COMPLETED")
            total = len(v_apps)
            badge = "✅" if total > 0 and done == total else ("🔵" if total > 0 else "⚪")
            v_cols[i].metric(f"{badge} {v.id}", f"{done}/{total} pruebas", v.name[:15])

        # 2. Datos clínicos previos y revisión pendiente
        clin_rows = [r for r in w.clinical if r.get("participant_id") == sel_p]
        if clin_rows:
            st.markdown("**Continuidad Clínica y Revisión Previa:**")
            st.dataframe(pd.DataFrame(clin_rows), use_container_width=True)

        # 3. Borrador de curso clínico editable
        st.markdown("**Borrador Curso Clínico (Revisable):**")
        draft = (
            f"Paciente {sel_p} ({p_obj.study}). Situación actual: {p_obj.status}.\n"
            f"Procedimientos programados/realizados: {', '.join(f'{a.visit}-{a.act} ({a.status})' for a in p_appts)}.\n"
            f"Revisión de seguridad: Pendiente confirmar ausencia de efectos adversos activos y resultados de neuroimagen antes de siguiente administración."
        )
        edited_note = st.text_area("Editar curso clínico antes de validar:", value=draft, height=130)
        if st.button("Guardar y Validar Curso Clínico"):
            log_event("Profesional", res_obj.name, "Curso Clínico Validado", f"Participante {sel_p} actualizado.")
            st.success("Curso clínico guardado en el historial.")

# ------------------------------------------------------------------------------
# PANEL D: PARTICIPANTE (PORTAL DEL PACIENTE)
# ------------------------------------------------------------------------------
elif role == "Participante":
    st.title(f"👤 Portal del Participante — {selected_pid}")
    p_obj = w.participants[selected_pid]
    proto = w.protocols[p_obj.study]
    df_pac = get_visible_appointments(w, role, pid=selected_pid)

    col_citas, col_faq = st.columns([1.5, 1])
    with col_citas:
        st.subheader("Mis Próximas Citas")
        if df_pac.empty:
            st.info("No tienes citas programadas.")
        else:
            for _, row in df_pac.iterrows():
                with st.container(border=True):
                    c1, c2 = st.columns([3, 1])
                    c1.markdown(f"**{row['Fecha']} · {row['Inicio']} - {row['Fin']}**")
                    c1.write(f"Prueba: {row['Actividad']} (Visita {row['Visita']})")
                    c1.caption(f"Estado actual: {row['Estado']}")
                    if row["Estado"] == "PROPOSED":
                        if c2.button("Confirmar", key=f"conf_{row['ID']}"):
                            row["raw"].status = "CONFIRMED"
                            log_event("Participante", selected_pid, "Cita Confirmada", f"Cita {row['ID']}")
                            st.rerun()
                    if c2.button("Pedir Cambio", key=f"req_{row['ID']}"):
                        log_event("Participante", selected_pid, "Solicitud Cambio Cita", f"Cita {row['ID']} ({row['Fecha']})")
                        st.toast("Solicitud enviada a Coordinación. Te contactaremos pronto.")

    with col_faq:
        st.subheader(f"ℹ️ Información del Estudio ({proto.id})")
        with st.expander("¿Debo venir acompañado/a?"):
            st.write("Sí, especialmente para las evaluaciones neuropsicológicas y administraciones." if p_obj.companion else "No es estrictamente obligatorio, aunque siempre es recomendable.")
        with st.expander("¿Qué pruebas incluye este ensayo?"):
            for act in proto.activities.values():
                st.write(f"• **{act.name}** ({act.dur} min): {act.note or 'Sin preparación especial.'}")
        with st.expander("¿Qué hago si tengo un efecto adverso o malestar?"):
            st.write("Contacta directamente con el teléfono de guardia de la Unitat de Memòria (Sant Pau) antes de tu próxima visita.")