import os
import re
import sys
from datetime import date, timedelta
import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from planbetter.workflow import PlanBetterService
from planbetter.timeutil import fmt_date, fmt_hm, DAY

st.set_page_config(page_title="Plan Better · Unitat de Memòria", layout="wide", initial_sidebar_state="expanded")

st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
:root{
  color-scheme:light;
  --navy:#0B2A4A; --navy2:#12466E; --teal:#0F6E8C; --teal-dark:#0B5870;
  --bg:#F4F6F9; --card:#FFFFFF; --line:#DDE3EA; --ink:#0B2A4A; --muted:#0B2A4A;
}
html, body, .stApp, [class*="css"]{ font-family:'Inter','Segoe UI',system-ui,-apple-system,sans-serif; color:var(--navy); }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"]{ background:var(--bg) !important; }
.block-container{ padding-top:1.6rem; padding-bottom:3rem; max-width:1440px; }
footer, #MainMenu, [data-testid="stDecoration"], [data-testid="stToolbar"]{ display:none !important; }
header[data-testid="stHeader"]{ background:transparent; }

/* Titulares y textos generales en Navy Blue */
h1,h2,h3,h4,h5,h6,p,span,label,small,li{ color:var(--navy); }
h1,h2,h3,h4,h5{ letter-spacing:-0.01em; font-weight:650; }
h3{ font-size:1.15rem; } h4{ font-size:1.02rem; }

/* Etiquetas de inputs, captions y textos auxiliares -> Navy Blue nítido */
.stApp [data-testid="stWidgetLabel"],
.stApp [data-testid="stWidgetLabel"] *,
.stApp [data-testid="stWidgetLabel"] p,
.stApp [data-testid="stWidgetLabel"] label,
.stApp [data-testid="stCaptionContainer"],
.stApp [data-testid="stCaptionContainer"] *,
.stApp [data-testid="stMarkdownContainer"] p,
.stApp small{
  color:var(--navy) !important;
  opacity:1 !important;
}

/* Cabecera de página (fondo navy -> texto siempre blanco) */
.pb-header{ background:linear-gradient(100deg,var(--navy) 0%,var(--navy2) 100%) !important; color:#FFFFFF !important;
  border-radius:12px; padding:22px 28px; margin:0 0 20px 0; display:flex; justify-content:space-between;
  align-items:center; gap:24px; }
.pb-header *, .pb-header .pb-title, .pb-header .pb-meta b{ color:#FFFFFF !important; }
.pb-header .pb-title{ font-size:1.5rem; font-weight:650; letter-spacing:-0.015em; line-height:1.2; }
.pb-header .pb-sub, .pb-header .pb-meta{ color:#D6E4F0 !important; font-size:.9rem; margin-top:4px; }
.pb-header .pb-meta{ text-align:right; font-size:.78rem; line-height:1.5; white-space:nowrap; }

/* Barra lateral */
[data-testid="stSidebar"], [data-testid="stSidebar"] > div{ background:#FFFFFF !important; border-right:1px solid var(--line); }
[data-testid="stSidebar"] p, [data-testid="stSidebar"] span, [data-testid="stSidebar"] label, [data-testid="stSidebar"] small{
  color:var(--navy) !important;
  opacity:1 !important;
}
.pb-brand{ padding:2px 0 14px 0; border-bottom:1px solid var(--line); margin-bottom:14px; }
.pb-brand .t{ font-weight:700; font-size:1.2rem; color:var(--navy) !important; letter-spacing:-0.015em; }
.pb-brand .s{ font-size:.78rem; color:var(--navy2) !important; margin-top:2px; font-weight:500; }
.pb-clock{ display:flex; flex-direction:column; background:#F4F6F9; border:1px solid var(--line);
  border-radius:8px; padding:8px 12px; margin-bottom:10px; }
.pb-clock span{ font-size:.68rem; text-transform:uppercase; letter-spacing:.06em; color:var(--navy2) !important; font-weight:600; }
.pb-clock b{ font-size:.95rem; color:var(--navy) !important; font-weight:650; font-variant-numeric:tabular-nums; }

/* Cajas st.info / avisos en sidebar y paneles con fondo navy -> texto blanco */
[data-testid="stSidebar"] [data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]),
.stApp [data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]){
  background:var(--navy) !important;
  border:1px solid var(--navy2) !important;
  color:#FFFFFF !important;
}
[data-testid="stSidebar"] [data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]) *,
.stApp [data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]) *,
[data-testid="stSidebar"] [data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]) p,
.stApp [data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]) p,
[data-testid="stSidebar"] [data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]) strong,
.stApp [data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]) strong{
  color:#FFFFFF !important;
  fill:#FFFFFF !important;
}

/* Indicadores */
[data-testid="stMetric"]{ background:var(--card); border:1px solid var(--line); border-radius:10px;
  padding:14px 16px; box-shadow:0 1px 2px rgba(16,24,40,.04); }
[data-testid="stMetricLabel"] p, [data-testid="stMetricDelta"] *{ font-size:.72rem; text-transform:uppercase; letter-spacing:.05em;
  color:var(--navy2) !important; font-weight:600; }
[data-testid="stMetricValue"]{ color:var(--navy) !important; font-weight:650; font-variant-numeric:tabular-nums; }

/* Pestañas */
.stTabs [data-baseweb="tab-list"]{ gap:2px; border-bottom:1px solid var(--line); }
.stTabs [data-baseweb="tab"]{ height:44px; padding:0 16px; font-weight:550; color:var(--navy2) !important; background:transparent; }
.stTabs [data-baseweb="tab"] p{ color:var(--navy2) !important; }
.stTabs [aria-selected="true"], .stTabs [aria-selected="true"] p{ color:var(--navy) !important; font-weight:700; }
.stTabs [data-baseweb="tab"]:hover, .stTabs [data-baseweb="tab"]:hover p{ color:var(--teal) !important; }
.stTabs [data-baseweb="tab-highlight"]{ background-color:var(--teal); height:2px; }
.stTabs [data-baseweb="tab-border"]{ background-color:var(--line); }

/* Botones */
.stButton > button, .stDownloadButton > button{ border-radius:8px; font-weight:550; border:1px solid var(--line);
  background:#FFFFFF !important; color:var(--navy) !important; padding:.45rem .95rem; transition:background .12s, border-color .12s; }
.stButton > button p, .stDownloadButton > button p{ color:var(--navy) !important; }
.stButton > button:hover{ border-color:var(--teal) !important; color:var(--teal-dark) !important; }
.stButton > button[kind="primary"], button[data-testid="stBaseButton-primary"]{
  background:var(--navy) !important; border-color:var(--navy) !important; color:#FFFFFF !important; }
.stButton > button[kind="primary"] *, button[data-testid="stBaseButton-primary"] *,
.stButton > button[kind="primary"] p, button[data-testid="stBaseButton-primary"] p{
  color:#FFFFFF !important; fill:#FFFFFF !important; }
.stButton > button[kind="primary"]:hover, button[data-testid="stBaseButton-primary"]:hover{
  background:var(--navy2) !important; border-color:var(--navy2) !important; color:#FFFFFF !important; }

/* Selectboxes / Dropdowns (cajas navy con texto y flecha SVG en blanco) */
.stApp [data-baseweb="select"] > div{
  background:var(--navy) !important;
  border:1px solid var(--navy2) !important;
  border-radius:8px !important;
  color:#FFFFFF !important;
}
.stApp [data-baseweb="select"] > div *,
.stApp [data-baseweb="select"] [data-baseweb="value-container"],
.stApp [data-baseweb="select"] [data-baseweb="value-container"] *{
  color:#FFFFFF !important;
}
.stApp [data-baseweb="select"] svg,
.stApp [data-baseweb="select"] svg path,
[data-testid="stSelectbox"] svg,
[data-testid="stMultiSelect"] svg{
  fill:#FFFFFF !important;
  color:#FFFFFF !important;
}
/* Tags dentro de multiselect con fondo navy */
.stApp [data-baseweb="tag"]{ background:var(--teal) !important; border:none !important; }
.stApp [data-baseweb="tag"] *, .stApp [data-baseweb="tag"] svg{ color:#FFFFFF !important; fill:#FFFFFF !important; }

/* Inputs de texto / fecha / número */
.stApp input, .stApp textarea, .stApp [data-baseweb="input"],
.stApp [data-baseweb="base-input"], .stApp [data-baseweb="textarea"]{
  background:#FFFFFF !important; color:var(--navy) !important; border-color:var(--line) !important; border-radius:8px !important; }
.stApp input::placeholder, .stApp textarea::placeholder{ color:var(--navy2) !important; opacity:0.75 !important; }
.stApp [data-testid="stNumberInput"] button{ background:#F4F6F9 !important; color:var(--navy) !important; }
.stApp [data-testid="stNumberInput"] svg{ fill:var(--navy) !important; color:var(--navy) !important; }

/* Menús desplegables abiertos y calendarios */
[data-baseweb="popover"], [data-baseweb="popover"] > div, [data-baseweb="menu"], [data-baseweb="calendar"],
ul[role="listbox"]{ background:#FFFFFF !important; color:var(--navy) !important; border:1px solid var(--line) !important; }
[data-baseweb="popover"] *, [data-baseweb="menu"] li, ul[role="listbox"] li{ color:var(--navy) !important; }
ul[role="listbox"] li:hover, [data-baseweb="menu"] li:hover{ background:#EEF4F8 !important; }
ul[role="listbox"] li[aria-selected="true"], [data-baseweb="menu"] li[aria-selected="true"]{
  background:var(--navy) !important; color:#FFFFFF !important;
}
ul[role="listbox"] li[aria-selected="true"] *{ color:#FFFFFF !important; }
[data-baseweb="calendar"] [aria-selected="true"], [data-baseweb="calendar"] [aria-selected="true"] *{
  background-color:var(--navy) !important; color:#FFFFFF !important;
}

/* Radio / checkbox / toggle */
.stApp [data-testid="stRadio"] label p, .stApp [data-testid="stCheckbox"] label p, .stApp [data-testid="stToggle"] label p{
  color:var(--navy) !important;
}

/* Expanders */
[data-testid="stExpander"]{ background:var(--card); border:1px solid var(--line); border-radius:10px; overflow:hidden; }
.stApp [data-testid="stExpander"] summary{
  background:var(--navy) !important; color:#FFFFFF !important; padding:0.6rem 0.9rem;
}
.stApp [data-testid="stExpander"] summary *,
.stApp [data-testid="stExpander"] summary p,
.stApp [data-testid="stExpander"] summary svg{
  color:#FFFFFF !important; fill:#FFFFFF !important;
}
.stApp [data-testid="stExpander"] details{ background:#FFFFFF; }

/* Alertas restantes (Error, Warning, Success) */
[data-testid="stAlert"]{ border-radius:8px; }
.stApp [data-testid="stAlert"]:has([data-testid="stAlertContentError"]){ background:#FBE7E5 !important; border:1px solid #F3C3BE !important; }
.stApp [data-testid="stAlert"]:has([data-testid="stAlertContentError"]) *{ color:#9A1C12 !important; }
.stApp [data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]){ background:#FBF1DC !important; border:1px solid #F0D9A6 !important; }
.stApp [data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]) *{ color:#8A5A0B !important; }
.stApp [data-testid="stAlert"]:has([data-testid="stAlertContentSuccess"]){ background:#E3F4EC !important; border:1px solid #BFE3D2 !important; }
.stApp [data-testid="stAlert"]:has([data-testid="stAlertContentSuccess"]) *{ color:#14694B !important; }

/* Estados y tablas */
.pb-pill{ display:inline-block; padding:2px 10px; border-radius:999px; font-size:.7rem; font-weight:650;
  letter-spacing:.04em; text-transform:uppercase; border:1px solid transparent; vertical-align:middle; }
.pb-info{ background:#E6F1F6; color:#0B5870 !important; border-color:#C6DFEA; }
.pb-ok{ background:#E3F4EC; color:#14694B !important; border-color:#BFE3D2; }
.pb-warn{ background:#FBF1DC; color:#8A5A0B !important; border-color:#F0D9A6; }
.pb-bad{ background:#FBE7E5; color:#9A1C12 !important; border-color:#F3C3BE; }
.pb-muted{ background:#EEF1F5; color:#0B2A4A !important; border-color:#DDE3EA; }
[data-testid="stDataFrame"]{ border:1px solid var(--line); border-radius:8px; overflow:hidden; }
.stApp code{ background:#EEF1F5; color:#0B2A4A !important; }

/* Tarjetas de subpanel */
[class*="st-key-pb-card"]{ background:#FFFFFF; border:1px solid #C5CED9; border-radius:12px;
  padding:20px 22px 18px; box-shadow:0 1px 3px rgba(16,24,40,.07); margin-bottom:14px; }
[class*="st-key-pb-card"] [data-testid="stVerticalBlockBorderWrapper"]{ border-color:var(--line); }
</style>
""",
    unsafe_allow_html=True,
)

# ==============================================================================
# 1. INSTANCIA DEL SERVICIO DE NEGOCIO DESACOPLADO (CON PERSISTENCIA SQLITE)
# ==============================================================================
if "svc" not in st.session_state:
    st.session_state.svc = PlanBetterService(ROOT)

svc: PlanBetterService = st.session_state.svc
w = svc.world

PALETTE = ["#0F5C7A", "#2A9D8F", "#E0A03A", "#7A5C99", "#C8553D", "#4C6A92", "#7FA36F", "#B5838D"]
_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2300-\u23FF\u25A0-\u25FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200d]+[ \t]?")


def clean_text(value):
    """Quita pictogramas de los textos que genera el servicio (workflow.py) antes de mostrarlos."""
    return _EMOJI_RE.sub("", value).strip() if isinstance(value, str) else value


def clean_df(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in out.select_dtypes(include="object").columns:
        out[col] = out[col].map(clean_text)
    return out


def card(key: str):
    """Subpanel con contorno. st.container(key=...) requiere Streamlit >= 1.39."""
    try:
        return st.container(key=f"pb-card-{key}")
    except TypeError:
        return st.container(border=True)


def pill(text: str, kind: str = "info") -> str:
    return f'<span class="pb-pill pb-{kind}">{text}</span>'


def page_header(title: str, subtitle: str = ""):
    st.markdown(
        f'<div class="pb-header"><div><div class="pb-title">{title}</div>'
        f'<div class="pb-sub">{subtitle}</div></div>'
        f'<div class="pb-meta">Fecha simulada<br><b>{fmt_date(w.now)} {fmt_hm(w.now)}</b></div></div>',
        unsafe_allow_html=True,
    )


def style_fig(fig):
    fig.update_layout(
        template="plotly_white",
        font=dict(family="Inter, Segoe UI, sans-serif", size=12, color="#0B2A4A"),
        title=dict(font=dict(size=15, color="#0B2A4A")),
        margin=dict(l=8, r=8, t=48, b=8),
        legend_title_text="",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#FFFFFF",
    )
    fig.update_xaxes(gridcolor="#E9EDF2")
    fig.update_yaxes(gridcolor="#E9EDF2")
    return fig


def sync_completed_appointments():
    """Marca automáticamente como COMPLETED las citas cuya hora de fin ya ha pasado respecto a w.now."""
    changed = False
    for ap in w.appts.values():
        if ap.status in ("PROPOSED", "CONFIRMED") and ap.end <= w.now:
            ap.status = "COMPLETED"
            changed = True
    if changed:
        svc.log_event("Sistema", "Reloj Simulado", "Citas Completadas", f"Actualizado hasta {fmt_date(w.now)} {fmt_hm(w.now)}")


# ==============================================================================
# 2. SELECTOR DE ROL Y VISIBILIDAD (RBAC) + RELOJ SIMULADO
# ==============================================================================
st.sidebar.markdown(
    '<div class="pb-brand"><div class="t">Plan Better</div>'
    '<div class="s">Unitat de Memòria · Sant Pau</div></div>',
    unsafe_allow_html=True,
)
st.sidebar.markdown(
    f'<div class="pb-clock"><span>Fecha simulada</span><b>{fmt_date(w.now)} {fmt_hm(w.now)}</b></div>',
    unsafe_allow_html=True,
)
c_clk1, c_clk2 = st.sidebar.columns(2)
if c_clk1.button("+2 días", use_container_width=True):
    if hasattr(svc, "advance_time"):
        svc.advance_time(2 * DAY)
    else:
        w.now += 2 * DAY
        sync_completed_appointments()
        svc.persist()
    st.rerun()

if c_clk2.button("+7 días", use_container_width=True):
    if hasattr(svc, "advance_time"):
        svc.advance_time(7 * DAY)
    else:
        w.now += 7 * DAY
        sync_completed_appointments()
        svc.persist()
    st.rerun()

pending_count = svc.get_pending_requests_count()
forecast_data = svc.get_capacity_forecast(horizon_days=21, saturation_threshold=0.85)
risk_count = len(forecast_data["resource_risks"]) + len(forecast_data["window_risks"])

if pending_count > 0:
    st.sidebar.warning(f"{pending_count} solicitud(es)/colisión(es) pendientes en Coordinación")
if risk_count > 0:
    st.sidebar.error(f"{risk_count} alerta(s) proactivas de capacidad/ventana")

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
    st.sidebar.info("Acceso global: todas las agendas, previsión de saturación, control de asistencia y auditoría.")
elif role == "Responsable de Sección":
    st.sidebar.info(f"Visibilidad limitada a **{selected_service}**. Bloqueos notifican colisiones a Coordinación.")
elif role == "Profesional":
    st.sidebar.info("Visibilidad de tus citas asignadas y acceso clínico completo a tus pacientes.")
elif role == "Participante":
    st.sidebar.info("Agenda personal, solicitud de cambio de fecha y preguntas frecuentes autorizadas.")

st.sidebar.divider()
st.sidebar.caption("Persistencia SQLite activa")
if st.sidebar.button("Resetear Demo a Estado Inicial", use_container_width=True):
    svc.reset_demo()
    for k in ("active_incident_res", "active_req_id", "sim_panel_res", "noshow_incident_res", "last_applied_msg"):
        st.session_state.pop(k, None)
    st.rerun()


def render_incident_result(res, source_request_id: str = None, state_key_to_clear: str = "active_incident_res"):
    """Renderiza el resultado de evaluación del motor con comparativa de métricas y confirmación."""
    st.markdown(f"#### Diagnóstico del Motor (`{res.scenario['scenario_id']}`)")
    for n in res.notes:
        st.caption(f"• {clean_text(n)}")

    if res.affected:
        with st.expander(f"Ver {len(res.affected)} cita(s) afectada(s) directamente", expanded=False):
            st.dataframe(pd.DataFrame(res.affected), use_container_width=True)

    if res.capacity_alert:
        st.error(f"**ALERTA DE CAPACIDAD:** {res.capacity_alert['message']}")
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
                    st.caption(f"Motivo: {fail.text()}")

                if alt.feasible:
                    if st.button("Confirmar y Aplicar", key=f"apply_{state_key_to_clear}_{res.scenario['scenario_id']}_{alt.key}_{idx}"):
                        svc.apply_reprogramming(res, alt.key, source_request_id=source_request_id)
                        st.session_state.pop(state_key_to_clear, None)
                        st.session_state.pop("active_incident_res", None)
                        st.session_state.pop("active_req_id", None)
                        st.session_state.last_applied_msg = (
                            f"**Reprogramación aplicada correctamente** ({res.scenario['scenario_id']} — *{title}*). "
                            "El calendario global ha sido actualizado, persistido en SQLite y se han enviado las notificaciones."
                        )
                        st.rerun()


# ==============================================================================
# PANEL A: COORDINACIÓN (TORRE DE CONTROL)
# ==============================================================================
if role == "Coordinación":
    page_header("Torre de control", "Coordinación · agendas, capacidad e incidencias de todos los estudios")

    if "last_applied_msg" in st.session_state:
        st.success(st.session_state.pop("last_applied_msg"))

    df_all = pd.DataFrame(svc.get_visible_appointments(role))
    violations = svc.validate_schedule()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Citas Activas", len(df_all))
    c2.metric("Solicitudes / Colisiones", pending_count)
    c3.metric("Alertas Proactivas (21d)", risk_count)
    c4.metric("Violaciones Protocolo", len(violations))

    tab_cal, tab_req, tab_noshow, tab_forecast, tab_sim, tab_log = st.tabs([
        "Calendario Global (Gantt)",
        f"Bandeja Solicitudes ({pending_count})",
        "Control Asistencia / No-Show",
        f"Saturación y Ventanas ({risk_count})",
        "Escenarios e Incidencias",
        "Historial de Auditoría"
    ])

    # --- TAB 1: GANTT CON CALENDARIO Y FILTRO DE PROFESIONAL ---
    with tab_cal:
        with card("cal"):
            if not df_all.empty:
                min_d = date.fromisoformat(df_all["Fecha"].min())
                max_d = date.fromisoformat(df_all["Fecha"].max())

                f1, f2, f3, f4 = st.columns([1.2, 1.2, 1.2, 1.4])
                date_range = f1.date_input(
                    "Rango de fechas (Calendario):",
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
                        color="Servicio", color_discrete_sequence=PALETTE, hover_data=["ID", "Participante", "Visita", "Actividad", "Recursos", "Estado"],
                        title="Planificación Visual de Citas"
                    )
                    fig.update_yaxes(autorange="reversed")
                    st.plotly_chart(style_fig(fig), use_container_width=True, theme=None)
                    st.dataframe(df_view.drop(columns=["Start_DT", "End_DT", "Recursos_IDs"]), use_container_width=True)
                else:
                    st.info("No hay citas que coincidan con los filtros seleccionados.")

    # --- TAB 2: BANDEJA DE SOLICITUDES Y COLISIONES ---
    with tab_req:
        with card("req"):
            st.subheader("Solicitudes de Participantes y Alertas de Sección")
            if not svc.requests:
                st.info("No hay solicitudes pendientes ni colisiones reportadas en este momento.")
            else:
                for req in svc.requests:
                    with st.container(border=True):
                        col_info, col_act = st.columns([3, 1.2])
                        kind = {"PENDIENTE": "warn", "RESUELTA": "ok"}.get(req["status"], "bad")
                        col_info.markdown(
                            f"{pill(req['status'], kind)} &nbsp; **{req['tipo']}** &nbsp;·&nbsp; `{req['id']}` ({req['created_at']})",
                            unsafe_allow_html=True,
                        )
                        col_info.write(clean_text(req["detalle"]))
                        if req.get("preferencia_paciente"):
                            col_info.info(f"**Opciones preferidas por el paciente:**\n{req['preferencia_paciente']}")

                        if req["status"] == "PENDIENTE":
                            if col_act.button("Calcular Reprogramación", key=f"sim_{req['id']}", type="primary"):
                                st.session_state.active_incident_res = svc.evaluate_scenario(req["scenario"])
                                st.session_state.active_req_id = req["id"]

                            reject_reason = col_act.text_input("Motivo rechazo:", key=f"rej_txt_{req['id']}", placeholder="Ej. Fuera de ventana")
                            if col_act.button("Rechazar Solicitud", key=f"rej_{req['id']}"):
                                svc.reject_request(req["id"], reject_reason)
                                st.session_state.pop("active_incident_res", None)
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
        with card("noshow"):
            st.subheader("Registro de Citas Completadas y Gestión de Ausencias (No-Show)")
            st.caption(
                "Las citas cuya fecha/hora ya ha pasado respecto al reloj simulado pasan automáticamente a COMPLETED. "
                "Si un participante no asistió, márcalo aquí: se recalculará la prueba y también las citas posteriores "
                "dependientes (incluso si ya estaban CONFIRMED, como una consulta médica tras un escáner)."
            )

            df_comp = df_all[df_all["Estado"] == "COMPLETED"] if not df_all.empty else pd.DataFrame()
            if df_comp.empty:
                st.info("Aún no hay citas en estado COMPLETED. Usa '+2 días' o '+7 días' en la barra lateral para avanzar el reloj simulado.")
            else:
                for _, row in df_comp.iterrows():
                    ap_id = row["ID"]
                    with st.container(border=True):
                        c_info, c_btn = st.columns([3.2, 1.3])
                        c_info.markdown(f"**`{ap_id}` · {row['Participante']}** — {row['Actividad']} (Visita {row['Visita']})")
                        c_info.caption(f"Fecha prevista: {row['Fecha']} ({row['Inicio']}-{row['Fin']}) · Recursos: {row['Recursos']}")

                        if c_btn.button("No asistió (Reprogramar)", key=f"noshow_{ap_id}", type="primary"):
                            w_noshow = w.copy()
                            ap_target = w_noshow.appts[ap_id]
                            ap_target.status = "PROPOSED"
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
                            st.session_state.noshow_incident_res = svc.evaluate_scenario(sc_noshow)
                            svc.log_event(
                                "Coordinación", "Coord. Principal", "No-Show Reportado",
                                f"{ap_target.pid} no asistió a {ap_id} ({row['Fecha']}). Calculando alternativas."
                            )

            if "noshow_incident_res" in st.session_state:
                st.divider()
                render_incident_result(st.session_state.noshow_incident_res, state_key_to_clear="noshow_incident_res")

    # --- TAB 4: PREVISIÓN PROACTIVA DE SATURACIÓN Y VENTANAS ---
    with tab_forecast:
        st.subheader("Previsión Proactiva de Saturación y Ventanas (Próximos 21 días)")
        col_f_res, col_f_win = st.columns(2)

        with col_f_res:
            with card("f-res"):
                st.markdown("#### Recursos al Límite de Capacidad (≥ 85%)")
                if forecast_data["resource_risks"]:
                    for rr in forecast_data["resource_risks"]:
                        with st.container(border=True):
                            st.warning(f"**{rr['recurso']}** ({rr['servicio']}) — Ocupación media: **{rr['ocupacion_pct']}%** (Pico: {rr['ocupacion_pico_pct']}% el {rr['dia_pico']})")
                            st.caption(f"**Recomendación:** {clean_text(rr['recomendacion'])}")
                    st.dataframe(pd.DataFrame(forecast_data["resource_risks"]), use_container_width=True)
                else:
                    st.success("Ningún recurso supera el 85% de ocupación en los próximos 21 días.")

        with col_f_win:
            with card("f-win"):
                st.markdown("#### Participantes en Riesgo de Ventana (< 3 días de `dmax`)")
                if forecast_data["window_risks"]:
                    for wr in forecast_data["window_risks"]:
                        with st.container(border=True):
                            st.error(f"**{wr['pid']}** ({wr['visita']} - {wr['actividad']}) — Margen: **{wr['margen_dias']} día(s)**")
                            st.caption(clean_text(wr["alerta"]))
                    st.dataframe(pd.DataFrame(forecast_data["window_risks"]), use_container_width=True)
                else:
                    st.success("Todos los participantes tienen margen holgado respecto a sus ventanas legales.")

    # --- TAB 5: ESCENARIOS PRECARGADOS Y NUEVAS INCIDENCIAS ---
    with tab_sim:
        col_sc1, col_sc2 = st.columns(2)

        with col_sc1:
            with card("sc1"):
                st.subheader("1. Escenarios de Prueba (`incidencies.csv`)")
                if w.incidents:
                    sc_map = {f"{s['scenario_id']} | {s['type']} ({s['target_id']}) - {s['accio'][:45]}...": s for s in w.incidents}
                    sel_sc_lbl = st.selectbox("Seleccionar escenario precargado:", list(sc_map.keys()))
                    sel_sc = sc_map[sel_sc_lbl]
                    st.caption(f"**Detalle completo:** {sel_sc['accio']} | Trigger: `{sel_sc['trigger_at']}`")
                    if st.button("Ejecutar Escenario", type="primary"):
                        st.session_state.sim_panel_res = svc.evaluate_scenario(sel_sc)
                else:
                    st.info("No hay escenarios en incidencies.csv.")

        with col_sc2:
            with card("sc2"):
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

                if st.button("Simular Nueva Incidencia"):
                    st.session_state.sim_panel_res = svc.evaluate_scenario(new_sc)

        if "sim_panel_res" in st.session_state:
            with card("sim-res"):
                render_incident_result(st.session_state.sim_panel_res, state_key_to_clear="sim_panel_res")

    # --- TAB 6: AUDITORÍA ---
    with tab_log:
        with card("log"):
            if svc.audit_log:
                st.dataframe(clean_df(pd.DataFrame(svc.audit_log)), use_container_width=True)
            else:
                st.caption("Sin cambios registrados aún.")

# ==============================================================================
# PANEL B: RESPONSABLE DE SECCIÓN (CON GANTT DE SERVICIO + BLOQUEO)
# ==============================================================================
elif role == "Responsable de Sección":
    page_header("Panel de sección", selected_service)

    sec_risks = [r for r in forecast_data["resource_risks"] if r["servicio"] == selected_service]
    for sr in sec_risks:
        st.warning(f"**Alerta de saturación en tu sección:** {clean_text(sr['recomendacion'])}")

    res_services = svc.get_resource_services()
    sec_resources = [r for r in w.resources.values() if res_services.get(r.id) == selected_service]
    df_sec = pd.DataFrame(svc.get_visible_appointments(role, service=selected_service))

    col1, col2 = st.columns([2.2, 1])
    with col1:
        with card("sec-plan"):
            st.subheader(f"Planificación Visual y Agenda — {selected_service}")
            if not df_sec.empty:
                min_s = date.fromisoformat(df_sec["Fecha"].min())
                max_s = date.fromisoformat(df_sec["Fecha"].max())
                sec_range = st.date_input(
                    "Filtrar fechas de la sección:",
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
                        color="Participante", color_discrete_sequence=PALETTE, hover_data=["ID", "Visita", "Actividad", "Estado"],
                        title=f"Ocupación de Recursos y Salas ({selected_service})"
                    )
                    fig_sec.update_yaxes(autorange="reversed")
                    st.plotly_chart(style_fig(fig_sec), use_container_width=True, theme=None)
                    st.dataframe(df_sec_view.drop(columns=["Start_DT", "End_DT", "Recursos_IDs"]), use_container_width=True)
                else:
                    st.info("No hay citas en el rango de fechas seleccionado.")
            else:
                st.info("No hay pruebas programadas en esta sección.")

    with col2:
        with card("sec-block"):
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
                    st.error(f"¡Colisión detectada! Afecta a {len(outcome['colliding'])} cita(s) ({c_ids}). Alerta enviada a Coordinación.")
                else:
                    st.success("Bloqueo registrado correctamente. No afecta a ninguna cita programada.")

# ==============================================================================
# PANEL C: PROFESIONAL (DISPOSICIÓN VERTICAL: AGENDA ARRIBA, VISITA ABAJO)
# ==============================================================================
elif role == "Profesional":
    res_obj = w.resources[selected_res_id]
    page_header("Panel profesional", res_obj.name)

    df_prof = pd.DataFrame(svc.get_visible_appointments(role, res_id=selected_res_id))

    # --- BLOQUE SUPERIOR: MIS CITAS ASIGNADAS ---
    with card("prof-citas"):
        st.subheader("Mis Citas Asignadas")
        if df_prof.empty:
            st.info("No tienes citas asignadas actualmente.")
        else:
            st.dataframe(
                df_prof[["ID", "Fecha", "Inicio", "Fin", "Participante", "Estudio", "Visita", "Actividad", "Estado"]],
                use_container_width=True
            )
            with st.expander("Solicitar Reprogramación de una Cita a Coordinación"):
                c_col1, c_col2, c_col3 = st.columns([1.5, 2, 1])
                c_id = c_col1.selectbox("Cita a mover:", df_prof["ID"].tolist())
                c_mot = c_col2.text_input("Motivo:", "Imprevisto asistencia profesional")
                if c_col3.button("Enviar Solicitud", type="primary"):
                    svc.request_professional_reschedule(selected_res_id, c_id, c_mot)
                    st.success("Solicitud enviada a la bandeja de Coordinación.")


    # --- BLOQUE INFERIOR: VISTA DE VISITA Y CONTINUIDAD CLÍNICA ---
    with card("prof-visita"):
        st.subheader("Vista de Visita y Continuidad Clínica")
        pids_prof = sorted(df_prof["Participante"].unique()) if not df_prof.empty else sorted(w.participants.keys())
        sel_p = st.selectbox("Seleccionar Participante para revisar visita:", pids_prof)

        prog = svc.get_patient_protocol_progress(sel_p)
        p_obj = prog["participant"]
        proto = prog["protocol"]

        st.markdown(f"**Recorrido Protocolo {proto.id}** — Preferencia: *{p_obj.preference}* | Acompañante: *{'Sí' if p_obj.companion else 'No'}*")
        v_cols = st.columns(len(prog["visits_summary"]))
        for i, vs in enumerate(prog["visits_summary"]):
            state = "completada" if vs["completed"] else ("en curso" if vs["total"] > 0 else "sin pruebas")
            v_cols[i].metric(f"{vs['visit_id']} · {state}", f"{vs['done']}/{vs['total']} pruebas", vs["visit_name"][:15], delta_color="off")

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
    page_header("Portal del participante", selected_pid)
    p_obj = w.participants[selected_pid]
    proto = w.protocols[p_obj.study]
    df_pac = pd.DataFrame(svc.get_visible_appointments(role, pid=selected_pid))

    if selected_pid in svc.patient_notices:
        notice = svc.patient_notices[selected_pid]
        if notice.lstrip().startswith("\u2705"):
            st.success(clean_text(notice))
        else:
            st.error(clean_text(notice))

    pending_appt_ids = svc.get_pending_appt_ids_for_patient(selected_pid)

    col_citas, col_faq = st.columns([1.6, 1])
    with col_citas:
        with card("pac-citas"):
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

                        if has_pending_req:
                            c1.warning("**Solicitud de cambio enviada a Coordinación** (Confirmación bloqueada hasta resolución)")
                        else:
                            c1.caption(f"Estado actual: **{row['Estado']}**")

                        if not has_pending_req and row["Estado"] == "PROPOSED":
                            if c2.button("Confirmar Asistencia", key=f"conf_{ap_id}"):
                                svc.confirm_appointment(selected_pid, ap_id)
                                st.rerun()

                        if not has_pending_req and row["Estado"] != "COMPLETED":
                            with c2.expander("Solicitar Cambio"):
                                st.warning(
                                    "**Aviso importante:** Cambiar la fecha de esta cita puede obligar a "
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
        with card("pac-faq"):
            st.subheader(f"Información del Estudio ({proto.id})")
            with st.expander("¿Debo venir acompañado/a?"):
                st.write("Sí, es necesario acudir con acompañante para las evaluaciones." if p_obj.companion else "No es obligatorio acudir con acompañante.")
            with st.expander("¿Qué pruebas incluye este ensayo?"):
                for act in proto.activities.values():
                    st.write(f"• **{act.name}** ({act.dur} min): {act.note or 'Sin preparación especial.'}")
            with st.expander("¿Qué ocurre si pido cambiar una cita?"):
                st.write("Tu solicitud pasa al equipo de Coordinación. Como las pruebas siguen un orden médico estricto, mover una cita puede desplazar las siguientes visitas. Te avisaremos en cuanto esté confirmada.")