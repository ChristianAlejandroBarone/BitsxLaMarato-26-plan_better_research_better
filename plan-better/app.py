import os
import re
import sys
from datetime import date, datetime, timedelta
import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from planbetter.workflow import PlanBetterService
from planbetter.timeutil import DAY, fmt_date, fmt_hm, hm2m, iso_wd

st.set_page_config(page_title="MediPlan · IR Sant Pau", layout="wide", initial_sidebar_state="expanded")

DAYS_ES = {1: "Lunes", 2: "Martes", 3: "Miércoles", 4: "Jueves", 5: "Viernes", 6: "Sábado", 7: "Domingo"}
DAYS_CA_REV = {1: "dilluns", 2: "dimarts", 3: "dimecres", 4: "dijous", 5: "divendres", 6: "dissabte", 7: "diumenge"}

st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

:root {
  --sp-green: #006B54;
  --sp-green-deep: #004738;
  --sp-green-mid: #008568;
  --sp-mint: #E6F4F0;
  --sp-mint-border: #A7D7C9;
  --bg: #F3F7F5;
  --card: #FFFFFF;
  --line: #CBD8D3;
  --ink: #0B2922;
  --ink-soft: #244D42;
}

html, body, .stApp, [class*="css"] {
  font-family: 'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif;
}

.block-container {
  padding-top: 1.5rem;
  padding-bottom: 3rem;
  max-width: 1440px;
}

footer, #MainMenu, [data-testid="stDecoration"], [data-testid="stToolbarActions"],
[data-testid="stMainMenu"], [data-testid="stAppDeployButton"], [data-testid="stStatusWidget"] {
  display: none !important;
}

/* Botón para reabrir la barra lateral: siempre visible */
[data-testid="stExpandSidebarButton"], [data-testid="collapsedControl"], [data-testid="stSidebarCollapsedControl"] {
  display: flex !important;
  visibility: visible !important;
  opacity: 1 !important;
  z-index: 999990;
}
[data-testid="stExpandSidebarButton"] button, [data-testid="collapsedControl"] button,
[data-testid="stSidebarCollapsedControl"] button, [data-testid="stSidebarCollapseButton"] button {
  background: #FFFFFF !important;
  border: 1px solid var(--line) !important;
  border-radius: 8px;
  color: var(--ink) !important;
}
[data-testid="stExpandSidebarButton"] svg, [data-testid="collapsedControl"] svg,
[data-testid="stSidebarCollapsedControl"] svg, [data-testid="stSidebarCollapseButton"] svg {
  fill: var(--ink) !important;
  color: var(--ink) !important;
}
header[data-testid="stHeader"] {
  background: transparent;
}

/* Cabecera principal verde IR Sant Pau (unificada con o sin campana) */
.pb-header,
[class*="st-key-pb-hdr-bar"] {
  background: linear-gradient(100deg, var(--sp-green-deep) 0%, var(--sp-green-mid) 100%) !important;
  border-radius: 12px !important;
  padding: 18px 26px !important;
  margin: 0 0 18px 0 !important;
  border: none !important;
  box-shadow: 0 2px 8px rgba(0, 71, 56, 0.14) !important;
}
.pb-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 20px;
}
.pb-header .pb-title, .pb-header .pb-meta b,
[class*="st-key-pb-hdr-bar"] .pb-title, [class*="st-key-pb-hdr-bar"] .pb-meta b {
  color: #FFFFFF !important;
}
.pb-header .pb-title,
[class*="st-key-pb-hdr-bar"] .pb-title {
  font-size: 1.48rem;
  font-weight: 700;
  line-height: 1.2;
}
.pb-header .pb-sub, .pb-header .pb-meta,
[class*="st-key-pb-hdr-bar"] .pb-sub, [class*="st-key-pb-hdr-bar"] .pb-meta {
  color: #E2F3EE !important;
  font-size: .9rem;
  margin-top: 4px;
}
.pb-header .pb-meta,
[class*="st-key-pb-hdr-bar"] .pb-meta {
  text-align: right;
  font-size: .78rem;
  line-height: 1.5;
  white-space: nowrap;
}

/* Botón campana blanco integrado dentro de la barra verde */
[class*="st-key-pb-hdr-bell"] {
  display: flex;
  justify-content: flex-end;
}
[class*="st-key-pb-hdr-bell"] [data-testid="stPopover"] > button {
  background-color: #FFFFFF !important;
  color: var(--sp-green-deep) !important;
  border: 1px solid rgba(255, 255, 255, 0.9) !important;
  border-radius: 10px !important;
  font-weight: 700 !important;
  padding: 0.48rem 0.95rem !important;
  box-shadow: 0 2px 6px rgba(0, 35, 27, 0.22) !important;
  white-space: nowrap !important;
}
[class*="st-key-pb-hdr-bell"] [data-testid="stPopover"] > button * {
  color: var(--sp-green-deep) !important;
  fill: var(--sp-green-deep) !important;
}
[class*="st-key-pb-hdr-bell"] [data-testid="stPopover"] > button:hover {
  background-color: var(--sp-mint) !important;
  border-color: #FFFFFF !important;
}

/* Barra lateral con logo */
.pb-brand {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 2px 0 14px 0;
  border-bottom: 1px solid var(--line);
  margin-bottom: 14px;
}
.pb-brand-logo {
  flex-shrink: 0;
  width: 38px;
  height: 38px;
  border-radius: 9px;
  background: linear-gradient(135deg, var(--sp-green-deep) 0%, var(--sp-green-mid) 100%);
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 2px 5px rgba(0, 71, 56, 0.22);
}
.pb-brand .t {
  font-weight: 700;
  font-size: 1.15rem;
  color: var(--ink) !important;
  line-height: 1.15;
}
.pb-brand .s {
  font-size: .76rem;
  color: var(--ink-soft) !important;
  margin-top: 2px;
  font-weight: 600;
}
.pb-clock {
  display: flex;
  flex-direction: column;
  background: var(--sp-mint);
  border: 1px solid var(--sp-mint-border);
  border-radius: 8px;
  padding: 9px 12px;
  margin-bottom: 10px;
}
.pb-clock span {
  font-size: .68rem;
  text-transform: uppercase;
  letter-spacing: .06em;
  color: var(--ink-soft) !important;
  font-weight: 700;
}
.pb-clock b {
  font-size: .98rem;
  color: var(--ink) !important;
  font-weight: 700;
}

/* Métricas */
[data-testid="stMetric"] {
  background-color: var(--card);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 14px 16px;
  box-shadow: 0 1px 2px rgba(11, 41, 34, .05);
}

/* Botones primarios y secundarios en verde Sant Pau */
.stButton > button[kind="primary"], button[data-testid="stBaseButton-primary"],
[data-testid="stFormSubmitButton"] button {
  background-color: var(--sp-green) !important;
  border-color: var(--sp-green) !important;
  color: #FFFFFF !important;
}
.stButton > button[kind="primary"] *, button[data-testid="stBaseButton-primary"] *,
[data-testid="stFormSubmitButton"] button * {
  color: #FFFFFF !important;
  fill: #FFFFFF !important;
}
.stButton > button[kind="primary"]:hover, button[data-testid="stBaseButton-primary"]:hover,
[data-testid="stFormSubmitButton"] button:hover {
  background-color: var(--sp-green-deep) !important;
  border-color: var(--sp-green-deep) !important;
}
.stButton > button:disabled {
  background-color: #E5ECE9 !important;
  border-color: #CBD8D3 !important;
  opacity: 0.85 !important;
}
.stButton > button:disabled * {
  color: #4D665F !important;
}

/* Tags seleccionados en multiselect y su degradado de desbordamiento */
.stApp [data-baseweb="tag"],
span[data-baseweb="tag"] {
  background-color: var(--sp-green) !important;
  border-color: var(--sp-green-deep) !important;
}
.stApp [data-baseweb="tag"]::after,
span[data-baseweb="tag"]::after {
  background: linear-gradient(90deg, rgba(0, 107, 84, 0) 0%, var(--sp-green) 100%) !important;
}
.stApp [data-baseweb="tag"]:hover,
span[data-baseweb="tag"]:hover {
  background-color: var(--sp-green-deep) !important;
}
.stApp [data-baseweb="tag"] span,
.stApp [data-baseweb="tag"] span span {
  color: #FFFFFF !important;
  -webkit-text-fill-color: #FFFFFF !important;
}
.stApp [data-baseweb="tag"] svg {
  fill: #FFFFFF !important;
  color: #FFFFFF !important;
}

/* Alertas limpias sin doble recuadro */
[data-testid="stAlert"] > div {
  background: transparent !important;
  border: none !important;
  box-shadow: none !important;
}

/* Expanders */
[data-testid="stExpander"] {
  background-color: var(--card);
  border: 1px solid var(--line);
  border-radius: 10px;
}
[data-testid="stExpander"] summary {
  background-color: var(--sp-mint);
  color: var(--ink);
}

/* Pills, clave-valor y tarjetas */
.pb-pill {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: .7rem;
  font-weight: 700;
  letter-spacing: .04em;
  text-transform: uppercase;
  border: 1px solid transparent;
}
.pb-info { background: #E0F2FE; color: #075985 !important; border-color: #7DD3FC; }
.pb-ok { background: #DCFCE7; color: #065F46 !important; border-color: #6EE7B7; }
.pb-warn { background: #FEF3C7; color: #78350F !important; border-color: #FCD34D; }
.pb-bad { background: #FEE2E2; color: #7F1D1D !important; border-color: #FCA5A5; }
.pb-muted { background: #E5ECE9; color: #0B2922 !important; border-color: #CBD8D3; }

.pb-kv-label {
  font-size: .72rem;
  text-transform: uppercase;
  letter-spacing: .05em;
  color: var(--ink-soft) !important;
  font-weight: 700;
  margin-bottom: 2px;
}
.pb-kv-val {
  font-size: .98rem;
  color: var(--ink) !important;
  font-weight: 600;
  line-height: 1.35;
}

[class*="st-key-pb-card"] {
  background-color: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 20px 22px 18px;
  box-shadow: 0 1px 3px rgba(11, 41, 34, .07);
  margin-bottom: 14px;
}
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

PALETTE = ["#006B54", "#2A9D8F", "#D97706", "#3B7A57", "#C8553D", "#4F8A8B", "#6B8E23", "#8F6593"]
_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2300-\u23FF\u25A0-\u25FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200d]+[ \t]?")
_RULE_PAREN_RE = re.compile(r"\s*\((?:regla|secci[oó]n|escenario)?\s*[EPR]\d+[^)]*\)", re.IGNORECASE)

CA_TO_ES_TERMS = {
    "ACTIU": "ACTIVO",
    "TANCAT": "CERRADO",
    "VIGENT": "VIGENTE",
    "dilluns": "lunes",
    "dimarts": "martes",
    "dimecres": "miércoles",
    "dijous": "jueves",
    "divendres": "viernes",
    "dissabte": "sábado",
    "diumenge": "domingo",
    "només": "solo",
    "dies": "días",
    "dia": "día",
    "hores": "horas",
    "hora": "hora",
    "setmana": "semana",
    "matí": "mañana",
    "tarda": "tarde",
    "migdia": "mediodía",
    "tot el dia": "todo el día",
    "Equip i personal": "Equipo y personal",
    "Infermeria": "Enfermería",
    "Neurologia": "Neurología",
    "Neuropsicologia": "Neuropsicología",
    "Imatge": "Imagen",
    "Farmàcia": "Farmacia",
    "Hospital de Dia": "Hospital de Día",
}


def to_spanish(text: str) -> str:
    if not isinstance(text, str):
        return text
    out = _EMOJI_RE.sub("", text)
    out = _RULE_PAREN_RE.sub("", out)
    for ca, es in CA_TO_ES_TERMS.items():
        out = re.sub(rf"\b{re.escape(ca)}\b", es, out)
    return out.strip()


def clean_text(value):
    return to_spanish(value) if isinstance(value, str) else value


def clean_df(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in out.select_dtypes(include="object").columns:
        out[col] = out[col].map(clean_text)
    return out


def card(key: str):
    try:
        return st.container(key=f"pb-card-{key}")
    except TypeError:
        return st.container(border=True)


def pill(text: str, kind: str = "info") -> str:
    return f'<span class="pb-pill pb-{kind}">{clean_text(text)}</span>'


def status_pill(status: str) -> str:
    label_es = {
        "COMPLETED": "COMPLETADA",
        "CONFIRMED": "CONFIRMADA",
        "PROPOSED": "PROPUESTA",
        "CANCELLED": "CANCELADA",
        "PENDIENTE": "PENDIENTE",
        "RESUELTA": "RESUELTA",
        "RECHAZADA": "RECHAZADA",
    }.get(status, status)
    kind = {
        "COMPLETED": "ok",
        "CONFIRMED": "info",
        "PROPOSED": "warn",
        "CANCELLED": "bad",
        "PENDIENTE": "warn",
        "RESUELTA": "ok",
        "RECHAZADA": "bad",
    }.get(status, "muted")
    return pill(label_es, kind)


def render_bell_popover(key: str, badge_count: int, items: list[dict], empty_msg: str = "No tienes avisos pendientes."):
    """Botón blanco con icono de campana y desplegable de tamaño razonable."""
    bell_label = f"🔔 Avisos ({badge_count})" if badge_count > 0 else "🔔 Avisos"
    with st.container(key=f"pb-hdr-bell-{key}"):
        with st.popover(bell_label, width=440):
            st.markdown("#### Centro de avisos y estado")
            if not items:
                st.info(empty_msg)
            else:
                with st.container(height=360, border=False):
                    for it in items:
                        lvl = it.get("level", "info")
                        st_badge = it.get("badge")
                        header_line = f"**{clean_text(it['title'])}**"
                        if it.get("timestamp"):
                            header_line += f" · `{it['timestamp']}`"
                        if st_badge:
                            st.markdown(f"{header_line} &nbsp; {st_badge}", unsafe_allow_html=True)
                        else:
                            st.markdown(header_line)
                        body = clean_text(it.get("message", ""))
                        if lvl == "error":
                            st.error(body)
                        elif lvl == "warning":
                            st.warning(body)
                        elif lvl == "success":
                            st.success(body)
                        else:
                            st.caption(body)
                        if it.get("extra"):
                            st.caption(clean_text(it["extra"]))
                        st.divider()


def page_header(title: str, subtitle: str = "", bell_cfg: dict = None):
    """Cabecera corporativa verde unificada con botón campana blanco integrado a la izquierda de fecha simulada."""
    if bell_cfg is not None:
        with st.container(key=f"pb-hdr-bar-{bell_cfg['key']}"):
            col_title, col_bell, col_meta = st.columns([5.2, 1.35, 1.35], vertical_alignment="center")
            with col_title:
                st.markdown(
                    f'<div><div class="pb-title">{clean_text(title)}</div>'
                    f'<div class="pb-sub">{clean_text(subtitle)}</div></div>',
                    unsafe_allow_html=True,
                )
            with col_bell:
                render_bell_popover(
                    key=bell_cfg["key"],
                    badge_count=bell_cfg["count"],
                    items=bell_cfg["items"],
                    empty_msg=bell_cfg.get("empty_msg", "Sin avisos recientes."),
                )
            with col_meta:
                st.markdown(
                    f'<div class="pb-meta">Fecha simulada<br><b>{fmt_date(w.now)} {fmt_hm(w.now)}</b></div>',
                    unsafe_allow_html=True,
                )
    else:
        st.markdown(
            f'<div class="pb-header"><div><div class="pb-title">{clean_text(title)}</div>'
            f'<div class="pb-sub">{clean_text(subtitle)}</div></div>'
            f'<div class="pb-meta">Fecha simulada<br><b>{fmt_date(w.now)} {fmt_hm(w.now)}</b></div></div>',
            unsafe_allow_html=True,
        )


def style_fig(fig):
    fig.update_layout(
        template="plotly_white",
        font=dict(family="Inter, Segoe UI, sans-serif", size=12, color="#0B2922"),
        title=dict(font=dict(size=15, color="#0B2922")),
        margin=dict(l=8, r=8, t=48, b=8),
        legend_title_text="",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#FFFFFF",
    )
    fig.update_xaxes(gridcolor="#E6EFEA")
    fig.update_yaxes(gridcolor="#E6EFEA")
    return fig


def short_text(text: str, n: int = 24) -> str:
    text = clean_text(str(text))
    if len(text) <= n:
        return text
    out = ""
    for word in text.split():
        if len(out) + len(word) + (1 if out else 0) > n - 1:
            break
        out = f"{out} {word}".strip()
    return (out or text[: n - 1]) + "…"


def short_resources(rids) -> str:
    rids = list(rids or [])
    equip = [r for r in rids if r in w.resources and not w.resources[r].name.lower().startswith("sala")]
    rooms = [clean_text(w.resources[r].name) for r in rids if r in w.resources and w.resources[r].name.lower().startswith("sala")]
    return ", ".join(equip + rooms) if rids else "-"


def is_human_professional(res) -> bool:
    """Filtra únicamente personas reales (excluye salas, boxes, consultas y equipos)."""
    name_low = res.name.strip().lower()
    rid_low = res.id.strip().lower()
    non_human_tokens = ("sala", "box", "consulta", "equip", "equipo", "scanner", "escáner", "pet", "rm_", "rm0", "lab")
    if any(tok in name_low for tok in non_human_tokens):
        return False
    if rid_low.startswith(("rm", "pet", "box", "sala")):
        return False
    return True


def add_short_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if out.empty:
        return out
    out["Recursos_corto"] = out["Recursos_IDs"].apply(short_resources)
    out["Actividad_corta"] = out["Actividad"].apply(lambda x: short_text(x, 22))
    start = pd.to_datetime(out["Start_DT"])
    end = pd.to_datetime(out["End_DT"])
    out["Duracion"] = ((end - start).dt.total_seconds() // 60).astype(int)
    return out


GANTT_HOURS = [f"{h:02d}:00" for h in range(24)]


def gantt_scope(key: str, df: pd.DataFrame):
    today = date.fromisoformat(fmt_date(w.now))
    start_default = today
    if not df.empty:
        fechas = sorted(date.fromisoformat(f) for f in df["Fecha"].unique())
        start_default = next((f for f in fechas if f >= today), fechas[0])
    c1, c2, c3, c4 = st.columns([1.3, 0.9, 1.3, 0.9])
    d_ini = c1.date_input("Desde (día):", value=start_default, key=f"{key}_d0")
    h_ini = c2.selectbox("Hora:", GANTT_HOURS, index=8, key=f"{key}_h0")
    d_fin = c3.date_input("Hasta (día):", value=start_default + timedelta(days=7), key=f"{key}_d1")
    h_fin = c4.selectbox("Hora:", GANTT_HOURS, index=8, key=f"{key}_h1")
    t0 = datetime.combine(d_ini, datetime.strptime(h_ini, "%H:%M").time())
    t1 = datetime.combine(d_fin, datetime.strptime(h_fin, "%H:%M").time())
    if t1 < t0 + timedelta(days=1):
        t1 = t0 + timedelta(days=1)
        st.caption("El ámbito mínimo es de 24 h: se ha ajustado el final.")
    return t0, t1


GANTT_HOVER = (
    "<b>%{customdata[0]} · %{customdata[1]}</b><br>"
    "Actividad: %{customdata[2]}<br>"
    "Visita: %{customdata[3]} · Servicio: %{customdata[4]}<br>"
    "Recursos: %{customdata[5]}<br>"
    "Fecha: %{customdata[6]} · %{customdata[7]}–%{customdata[8]} (%{customdata[9]} min)<br>"
    "Estado: %{customdata[10]}<extra></extra>"
)
GANTT_CUSTOM = [
    "ID", "Participante", "Actividad", "Visita", "Servicio", "Recursos",
    "Fecha", "Inicio", "Fin", "Duracion", "Estado"
]


def render_gantt(df: pd.DataFrame, *, key: str, y: str, color: str, title: str, table_cols=None):
    df = clean_df(add_short_columns(df))
    t0, t1 = gantt_scope(key, df)
    if df.empty:
        st.info("No hay citas que mostrar.")
        return df
    df = df.assign(Start_DT=pd.to_datetime(df["Start_DT"]), End_DT=pd.to_datetime(df["End_DT"]))
    view = df[(df["Start_DT"] < t1) & (df["End_DT"] > t0)].sort_values("Start_DT")
    if view.empty:
        st.info(f"No hay citas entre {t0:%d/%m %H:%M} y {t1:%d/%m %H:%M}.")
        return view
    fig = px.timeline(
        view, x_start="Start_DT", x_end="End_DT", y=y, color=color,
        color_discrete_sequence=PALETTE, custom_data=GANTT_CUSTOM, title=clean_text(title),
    )
    fig.update_traces(hovertemplate=GANTT_HOVER)
    fig.update_yaxes(autorange="reversed", title_text="")
    span_h = (t1 - t0).total_seconds() / 3600
    if span_h <= 48:
        fig.update_xaxes(range=[t0, t1], tickformat="%H:%M<br>%d %b", dtick=3 * 3600 * 1000, title_text="")
    else:
        fig.update_xaxes(range=[t0, t1], tickformat="%a %d/%m", dtick=86400000 * max(1, int(span_h // 24 // 10) + 1), title_text="")
    fig.update_layout(hoverlabel=dict(bgcolor="#FFFFFF", font=dict(size=13, color="#0B2922"), align="left"))
    st.plotly_chart(style_fig(fig), use_container_width=True, theme=None)
    with st.expander("Ver listado detallado en tabla", expanded=False):
        cols = table_cols or [c for c in view.columns if c not in (
            "Start_DT", "End_DT", "Recursos_IDs", "Recursos_corto", "Actividad_corta", "Duracion")]
        st.dataframe(view[cols], use_container_width=True)
    return view


def sync_completed_appointments(persist_now: bool = True):
    svc.sync_completed_appointments(persist_changes=persist_now)


def get_actor_notifications(target_type: str, target_id: str) -> list[dict]:
    return svc.get_notifications_for(target_type, target_id)


sync_completed_appointments(persist_now=False)

# ==============================================================================
# 2. SELECTOR DE ROL Y VISIBILIDAD + RELOJ SIMULADO + LOGO IR SANT PAU
# ==============================================================================
st.sidebar.markdown(
    """
    <div class="pb-brand">
      <div class="pb-brand-logo">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <path d="M12 2L4 6V12C4 17.5 7.4 21.8 12 23C16.6 21.8 20 17.5 20 12V6L12 2Z" stroke="#FFFFFF" stroke-width="2" stroke-linejoin="round"/>
          <path d="M12 7V15M8 11H16" stroke="#A7F3D0" stroke-width="2.2" stroke-linecap="round"/>
        </svg>
      </div>
      <div>
        <div class="t">MediPlan · IR Sant Pau</div>
        <div class="s">Institut de Recerca · Unitat de Memòria</div>
      </div>
    </div>
    """,
    unsafe_allow_html=True,
)
st.sidebar.markdown(
    f'<div class="pb-clock"><span>Fecha simulada</span><b>{fmt_date(w.now)} {fmt_hm(w.now)}</b></div>',
    unsafe_allow_html=True,
)
c_clk1, c_clk2 = st.sidebar.columns(2)
if c_clk1.button("+2 días", use_container_width=True):
    svc.advance_time(2 * DAY)
    st.rerun()

if c_clk2.button("+7 días", use_container_width=True):
    svc.advance_time(7 * DAY)
    st.rerun()

pending_count = svc.get_pending_requests_count()
forecast_data = svc.get_capacity_forecast(horizon_days=21, saturation_threshold=0.85)
freshness_list = svc.check_section_calendar_freshness(min_horizon_days=30)
outdated_sections = [s for s in freshness_list if s["requiere_alerta"]]
risk_count = len(forecast_data["resource_risks"]) + len(forecast_data["window_risks"]) + len(outdated_sections)

if pending_count > 0:
    st.sidebar.warning(f"{pending_count} solicitud(es) o colisión(es) pendientes en Coordinación")
if risk_count > 0:
    st.sidebar.error(f"{risk_count} alerta(s) proactivas de capacidad o calendario")

role = st.sidebar.selectbox(
    "Rol activo:",
    ["Coordinación", "Responsable de Sección", "Profesional", "Participante"]
)

selected_service = None
selected_res_id = None
selected_pid = None

if role == "Responsable de Sección":
    all_srvs = svc.get_all_services()
    selected_service = st.sidebar.selectbox(
        "Tu sección / servicio:",
        all_srvs,
        format_func=clean_text,
    )
elif role == "Profesional":
    human_resources = [r for r in w.resources.values() if is_human_professional(r)]
    if not human_resources:
        human_resources = list(w.resources.values())
    res_options = {f"{clean_text(r.name)}": r.id for r in human_resources}
    label = st.sidebar.selectbox("Tu perfil profesional:", list(res_options.keys()))
    selected_res_id = res_options[label]
elif role == "Participante":
    selected_pid = st.sidebar.selectbox("Participante:", sorted(w.participants.keys()))

st.sidebar.divider()
if role == "Coordinación":
    st.sidebar.info("Acceso global: agendas, previsión de saturación, control de asistencia, subestudios opcionales y auditoría.")
elif role == "Responsable de Sección":
    st.sidebar.info(f"Visibilidad limitada a **{clean_text(selected_service)}**. Edición de disponibilidad futura, estado de calendario y bloqueos.")
elif role == "Profesional":
    st.sidebar.info("Agenda visual semanal, plantillas dinámicas por visita, seguimiento de eventos adversos y subestudios opcionales.")
elif role == "Participante":
    st.sidebar.info("Agenda personal cronológica, confirmación hasta 48 h antes, disponibilidad semanal y preferencias de visita.")

st.sidebar.divider()
st.sidebar.caption("Persistencia SQLite activa")
st.sidebar.divider()
st.sidebar.caption("Persistencia SQLite activa · Reiniciar Demo:")

def _clear_ui_state_and_rerun():
    for k in (
        "active_incident_res",
        "active_req_id",
        "sim_panel_res",
        "noshow_incident_res",
        "noshow_selected_appt",
        "last_applied_msg",
        "ui_notifs",
    ):
        st.session_state.pop(k, None)
    st.rerun()

if st.sidebar.button("Resetear (Solo NEURO-RUTA-02)", type="primary", use_container_width=True):
    svc.reset_demo(only_neuro_ruta=True)
    _clear_ui_state_and_rerun()

if st.sidebar.button("Resetear (Los 3 Estudios)", use_container_width=True):
    svc.reset_demo(only_neuro_ruta=False)
    _clear_ui_state_and_rerun()


def render_incident_result(res, source_request_id: str = None, state_key_to_clear: str = "active_incident_res"):
    """Comparador multi-criterio de alternativas justo debajo de la solicitud seleccionada."""
    st.markdown(f"#### Diagnóstico del motor · {res.scenario['scenario_id']}")
    for n in res.notes:
        st.caption(f"• {clean_text(n)}")

    if res.affected:
        with st.expander(f"Ver {len(res.affected)} cita(s) afectada(s) directamente", expanded=False):
            st.dataframe(clean_df(pd.DataFrame(res.affected)), use_container_width=True)

    if res.capacity_alert:
        st.error(f"**Alerta de capacidad:** {clean_text(res.capacity_alert['message'])}")
        st.caption(clean_text(res.capacity_alert["no_automatic_changes"]))

    if not res.alternatives:
        st.warning("No se han podido generar alternativas automáticamente dentro de la ventana permitida.")
        if source_request_id:
            if st.button("Cancelar y rechazar solicitud", key=f"cancel_empty_{source_request_id}", type="primary"):
                svc.reject_request(source_request_id, "Sin alternativas viables dentro de la ventana del protocolo")
                st.session_state.pop(state_key_to_clear, None)
                st.session_state.pop("active_req_id", None)
                st.rerun()
        return

    viable_count = sum(1 for a in res.alternatives if a.feasible)
    prio_options = {
        "Minimizar días presenciales (agrupar visitas)": "min_days",
        "Minimizar retraso (primera fecha libre)": "earliest",
        "Cero / mínimo impacto en otros pacientes": "least_disruption",
    }
    if viable_count > 1:
        prio_label = st.selectbox(
            "Ordenar y recomendar alternativa según prioridad clínica:",
            list(prio_options.keys()),
            key=f"prio_{state_key_to_clear}_{res.scenario['scenario_id']}"
        )
        selected_prio = prio_options[prio_label]
    else:
        selected_prio = "min_days"

    ranked_items = svc.rank_alternatives_by_priority(res, priority=selected_prio)

    # Fila 1: Tarjetas de opciones
    cols = st.columns(len(ranked_items))
    for idx, item in enumerate(ranked_items):
        alt = item["alternative"]
        is_rec = item["recommended"]
        transfer_min = item["transfer_min"]
        m = alt.metrics
        with cols[idx]:
            with st.container(border=True):
                title = clean_text(" / ".join(alt.labels))
                if is_rec:
                    st.markdown(pill("Recomendada según criterio", "ok"), unsafe_allow_html=True)
                if alt.feasible:
                    st.success(f"**[VIABLE] {title}**")
                else:
                    st.error(f"**[NO VIABLE] {title}**")

                st.write(f"**Citas movidas:** {m['appointments_changed']} (confirmadas: {m['confirmed_affected']})")
                st.write(f"**Otros pacientes afectados:** {m['other_participants_changed']}")
                st.write(f"**Días presenciales:** {m['days_before']} → {m['days_after']}")
                st.write(f"**Espera total:** {m['wait_min_before']} → {m['wait_min_after']} min")
                st.write(f"**Traslado entre edificios:** {transfer_min} min")
                st.write(f"**Retraso máx.:** {m['max_delay_days']} días")

                if alt.changes:
                    st.markdown("**Detalle de cambios (incluye citas dependientes):**")
                    for c in alt.changes:
                        old_s = f"{c['old']['start']}" if c["old"] else "-"
                        new_s = f"{c['new']['start']} ({','.join(c['new']['res'])})" if c["new"] else "SIN SOLUCIÓN"
                        conf_tag = " [Era CONFIRMADA]" if c.get("was_confirmed") else ""
                        st.caption(f"• {c['pid']} {c['visit']}/{c['act']}: {old_s} → {new_s}{conf_tag}")

                for pid_f, fail in alt.failures.items():
                    try:
                        fail_msg = clean_text(fail.text())
                    except ValueError:
                        fail_msg = f"Sin franja válida para {pid_f} dentro de la ventana legal del protocolo."
                    st.caption(f"Motivo: {fail_msg}")

    # Fila 2: Si ninguna opción es viable, mostrar botón único de cancelar; si hay viables, botones alineados debajo de cada columna
    any_feasible = any(item["alternative"].feasible for item in ranked_items)
    if not any_feasible:
        st.warning("Ninguna de las alternativas propuestas es viable dentro de los márgenes del protocolo.")
        c_cancel1, c_cancel2 = st.columns([1.4, 2.6])
        if source_request_id:
            if c_cancel1.button(
                    "Cancelar y rechazar solicitud",
                    key=f"cancel_unfeasible_{source_request_id}",
                    type="primary",
                    use_container_width=True,
            ):
                svc.reject_request(source_request_id, "Cancelada: ninguna alternativa viable dentro del protocolo")
                st.session_state.pop(state_key_to_clear, None)
                st.session_state.pop("active_req_id", None)
                st.rerun()
        else:
            if c_cancel1.button(
                    "Cancelar simulación",
                    key=f"cancel_sim_{state_key_to_clear}_{res.scenario['scenario_id']}",
                    type="primary",
                    use_container_width=True,
            ):
                st.session_state.pop(state_key_to_clear, None)
                st.session_state.pop("noshow_selected_appt", None)
                st.rerun()
    else:
        btn_cols = st.columns(len(ranked_items))
        for idx, item in enumerate(ranked_items):
            alt = item["alternative"]
            is_rec = item["recommended"]
            title = clean_text(" / ".join(alt.labels))
            with btn_cols[idx]:
                if alt.feasible:
                    btn_key = f"apply_{state_key_to_clear}_{res.scenario['scenario_id']}_{alt.key}_{idx}"
                    if st.button(
                            f"Seleccionar y aplicar ({title})",
                            key=btn_key,
                            type="primary" if is_rec else "secondary",
                            use_container_width=True,
                    ):
                        svc.apply_reprogramming(res, alt.key, source_request_id=source_request_id)
                        svc.persist()
                        for k in (
                                state_key_to_clear,
                                "active_incident_res",
                                "noshow_incident_res",
                                "noshow_selected_appt",
                                "sim_panel_res",
                                "active_req_id",
                        ):
                            st.session_state.pop(k, None)
                        st.session_state.last_applied_msg = (
                            f"**Reprogramación aplicada correctamente** ({res.scenario['scenario_id']} — *{title}*). "
                            "El calendario global ha sido actualizado y se han enviado las notificaciones."
                        )
                        st.rerun()
                else:
                    st.button(
                        "Opción no viable",
                        key=f"disabled_{state_key_to_clear}_{res.scenario['scenario_id']}_{alt.key}_{idx}",
                        disabled=True,
                        use_container_width=True,
                    )


# ==============================================================================
# PANEL A: COORDINACIÓN (TORRE DE CONTROL — 4 PESTAÑAS ORGANIZADAS)
# ==============================================================================
if role == "Coordinación":
    page_header("Torre de control", "Coordinación · agendas, capacidad, asistencia e incidencias de todos los estudios")

    if "last_applied_msg" in st.session_state:
        st.success(st.session_state.pop("last_applied_msg"))

    df_all = clean_df(pd.DataFrame(svc.get_visible_appointments(role)))
    violations = svc.validate_schedule()
    completed_count = int((df_all["Estado"] == "COMPLETADA").sum() + (df_all["Estado"] == "COMPLETED").sum()) if not df_all.empty else 0

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Citas activas", len(df_all))
    c2.metric("Completadas", completed_count)
    c3.metric("Solicitudes / colisiones", pending_count)
    c4.metric("Alertas proactivas", risk_count)
    c5.metric("Violaciones de protocolo", len(violations))

    tab_cal, tab_ops, tab_cap_sim, tab_log = st.tabs([
        "Calendario global",
        f"Bandeja y asistencia ({pending_count})",
        f"Capacidad, gobernanza y simulación ({risk_count})",
        "Historial de auditoría"
    ])

    # --- TAB 1: CALENDARIO GLOBAL (GANTT) ---
    with tab_cal:
        with card("cal"):
            if not df_all.empty:
                f2, f3, f4 = st.columns([1, 1, 1.4])
                study_filter = f2.multiselect("Estudio:", sorted(w.protocols.keys()), default=sorted(w.protocols.keys()))
                pid_filter = f3.multiselect("Participante:", sorted(w.participants.keys()))

                all_res_labels = {f"{clean_text(r.name)} ({r.id})": r.id for r in w.resources.values()}
                prof_filter = f4.multiselect("Profesional / sala / equipo:", list(all_res_labels.keys()))

                df_view = df_all[df_all["Estudio"].isin(study_filter)]
                if pid_filter:
                    df_view = df_view[df_view["Participante"].isin(pid_filter)]
                if prof_filter:
                    target_rids = {all_res_labels[lbl] for lbl in prof_filter}
                    df_view = df_view[df_view["Recursos_IDs"].apply(lambda rlist: bool(set(rlist) & target_rids))]

                group_y = st.radio("Agrupar filas del Gantt por:", ["Participante", "Servicio"], horizontal=True)
                render_gantt(df_view, key="g_global", y=group_y, color="Servicio", title="Planificación visual de citas")
            else:
                st.info("No hay citas programadas.")

    # --- TAB 2: BANDEJA DE SOLICITUDES + CONTROL DE ASISTENCIA + SUBESTUDIOS OPCIONALES ---
    with tab_ops:
        vista_ops = st.radio(
            "Seleccionar flujo operativo:",
            [
                f"Bandeja de solicitudes y colisiones ({pending_count})",
                f"Control de asistencia / incomparecencias ({completed_count} completadas)",
                "Gestión de subestudios opcionales"
            ],
            horizontal=True
        )

        if vista_ops.startswith("Bandeja"):
            with card("req"):
                st.subheader("Solicitudes de participantes, profesionales y alertas de sección")
                if not svc.requests:
                    st.info("No hay solicitudes pendientes ni colisiones reportadas en este momento.")
                else:
                    for req in svc.requests:
                        is_selected_req = st.session_state.get("active_req_id") == req["id"]
                        with st.container(border=True):
                            col_info, col_act = st.columns([3, 1.2])
                            col_info.markdown(
                                f"{status_pill(req['status'])} &nbsp; **{clean_text(req['tipo'])}** &nbsp;·&nbsp; **{req['id']}** ({req['created_at']})",
                                unsafe_allow_html=True,
                            )
                            col_info.write(clean_text(req["detalle"]))
                            if req.get("preferencia_paciente"):
                                col_info.info(f"**Opciones preferidas por el paciente:**\n{clean_text(req['preferencia_paciente'])}")
                            if req.get("resolucion"):
                                col_info.caption(f"Resolución: {clean_text(req['resolucion'])}")

                            if req["status"] == "PENDIENTE" and req["scenario"].get("type") != "INFO_ONLY":
                                btn_lbl = "Opciones desplegadas abajo" if is_selected_req else "Calcular reprogramación"
                                if col_act.button(btn_lbl, key=f"sim_{req['id']}", type="primary", disabled=is_selected_req, use_container_width=True):
                                    st.session_state.active_incident_res = svc.evaluate_scenario(req["scenario"])
                                    st.session_state.active_req_id = req["id"]
                                    st.rerun()

                                reject_reason = col_act.text_input("Motivo rechazo:", key=f"rej_txt_{req['id']}", placeholder="Ej. Fuera de ventana")
                                if col_act.button("Rechazar solicitud", key=f"rej_{req['id']}", use_container_width=True):
                                    svc.reject_request(req["id"], reject_reason)
                                    if is_selected_req:
                                        st.session_state.pop("active_incident_res", None)
                                        st.session_state.pop("active_req_id", None)
                                    st.rerun()
                            elif req["status"] == "PENDIENTE":
                                if col_act.button("Marcar como revisada", key=f"ack_{req['id']}", type="primary", use_container_width=True):
                                    req["status"] = "RESUELTA"
                                    req["resolucion"] = "Revisada y gestionada por Coordinación"
                                    svc.persist()
                                    st.rerun()

                            # Desplegable de alternativas justo debajo de la solicitud seleccionada (no al final de la página)
                            if is_selected_req and "active_incident_res" in st.session_state:
                                st.divider()
                                render_incident_result(
                                    st.session_state.active_incident_res,
                                    source_request_id=req["id"],
                                    state_key_to_clear="active_incident_res"
                                )

        elif vista_ops.startswith("Control de asistencia"):
            with card("noshow"):
                st.subheader("Registro de citas completadas y gestión de ausencias")
                st.caption(
                    "Las citas cuya fecha y hora ya han pasado respecto al reloj simulado pasan automáticamente a completadas. "
                    "Si un participante no asistió, márcalo aquí para recalcular esa prueba y sus citas posteriores dependientes."
                )

                selected_ns_id = st.session_state.get("noshow_selected_appt")
                df_comp = df_all[df_all["Estado"].isin(["COMPLETED", "COMPLETADA"])] if not df_all.empty else pd.DataFrame()
                if df_comp.empty:
                    st.info("Aún no hay citas completadas. Usa '+2 días' o '+7 días' en la barra lateral para avanzar el reloj simulado.")
                else:
                    for _, row in df_comp.iterrows():
                        ap_id = row["ID"]
                        is_active_ns = (selected_ns_id == ap_id)
                        with st.container(border=True):
                            c_info, c_btn = st.columns([3.2, 1.4])
                            c_info.markdown(f"**{ap_id} · {row['Participante']}** — {row['Actividad']} (Visita {row['Visita']})")
                            c_info.caption(f"Fecha prevista: {row['Fecha']} ({row['Inicio']}-{row['Fin']}) · Recursos: {row['Recursos']}")

                            if is_active_ns:
                                c_btn.button(
                                    "Opciones desplegadas abajo",
                                    key=f"noshow_{ap_id}",
                                    disabled=True,
                                    use_container_width=True
                                )
                            else:
                                if c_btn.button(
                                        "No asistió (reprogramar)",
                                        key=f"noshow_{ap_id}",
                                        type="primary",
                                        use_container_width=True
                                ):
                                    st.session_state.noshow_selected_appt = ap_id
                                    try:
                                        st.session_state.noshow_incident_res = svc.evaluate_noshow(ap_id)
                                    except ValueError:
                                        st.session_state.pop("noshow_selected_appt", None)
                                        st.error(
                                            f"La cita {ap_id} pertenece a una visita inicial cuya ventana legal ya ha vencido "
                                            "respecto a la fecha simulada actual y no admite replanificación automática."
                                        )
                                    st.rerun()

                            if is_active_ns and "noshow_incident_res" in st.session_state:
                                st.divider()
                                render_incident_result(st.session_state.noshow_incident_res, state_key_to_clear="noshow_incident_res")

        else:
            with card("coord-tau"):
                st.subheader("Activación / revocación dinámica de pruebas opcionales")
                st.caption("Gestiona la elegibilidad y aceptación del subestudio opcional y actualiza automáticamente la agenda del participante.")
                tau_pid = st.selectbox("Seleccionar participante:", sorted(w.participants.keys()), key="coord_tau_pid")
                tp = w.participants[tau_pid]
                cur_elg = tp.attrs.get("elegible_tau", "NO").upper() == "YES"
                cur_acc = tp.attrs.get("accepta_tau", "NO").upper() == "YES"

                tc1, tc2 = st.columns(2)
                new_elg = tc1.checkbox("Participante elegible para subestudio opcional", value=cur_elg, key="coord_elg_chk")
                if not new_elg:
                    tc2.checkbox(
                        "Participante acepta subestudio opcional",
                        value=False,
                        disabled=True,
                        key="coord_acc_chk_disabled",
                    )
                    tc2.caption("Debe ser elegible para poder aceptar el subestudio.")
                    new_acc = False
                else:
                    new_acc = tc2.checkbox("Participante acepta subestudio opcional", value=cur_acc, key="coord_acc_chk")

                if st.button("Actualizar estado opcional y replanificar", type="primary", key="coord_tau_save"):
                    res_tau = svc.set_participant_optional_trial_status(
                        "Coordinación", "Coord. Principal", tau_pid, accepta_tau=new_acc, elegible_tau=new_elg
                    )
                    st.success(
                        f"Estado actualizado para {tau_pid} (elegible={res_tau['elegible_tau']}, acepta={res_tau['accepta_tau']}). "
                        f"Citas canceladas: {len(res_tau['cancelled_appts'])} · Nuevas planificadas: {'Sí' if res_tau['scheduled_new'] else 'No'}."
                    )
                    st.rerun()

    # --- TAB 3: CAPACIDAD PROACTIVA + GOBERNANZA + SIMULADOR DE ESCENARIOS ---
    with tab_cap_sim:
        vista_cap = st.radio(
            "Seleccionar herramienta de planificación:",
            [
                f"Previsión de saturación y ventanas ({len(forecast_data['resource_risks']) + len(forecast_data['window_risks'])} alertas)",
                f"Gobernanza de calendarios por sección ({len(outdated_sections)} alertas)",
                "Simulador de escenarios e incidencias"
            ],
            horizontal=True
        )

        if vista_cap.startswith("Previsión"):
            col_f_res, col_f_win = st.columns(2)

            with col_f_res:
                with card("f-res"):
                    st.markdown("#### Recursos al límite de capacidad (≥ 85%)")
                    st.caption("Salas, equipos o profesionales con alta ocupación en los próximos 21 días.")
                    if forecast_data["resource_risks"]:
                        for rr in forecast_data["resource_risks"]:
                            with st.container(border=True):
                                st.warning(
                                    f"**{clean_text(rr['recurso'])}** ({clean_text(rr['servicio'])}) — Ocupación media: **{rr['ocupacion_pct']}%** "
                                    f"(Pico: {rr['ocupacion_pico_pct']}% el {rr['dia_pico']})"
                                )
                                st.caption(f"**Recomendación:** {clean_text(rr['recomendacion'])}")
                        st.dataframe(clean_df(pd.DataFrame(forecast_data["resource_risks"])), use_container_width=True)
                    else:
                        st.success("Ningún recurso supera el 85% de ocupación en los próximos 21 días.")

            with col_f_win:
                with card("f-win"):
                    st.markdown("#### Participantes cerca de su fecha límite (< 3 días de margen)")
                    st.caption("Pacientes cuya prueba está a menos de 3 días de superar el plazo máximo permitido por el protocolo.")
                    if forecast_data["window_risks"]:
                        for wr in forecast_data["window_risks"]:
                            with st.container(border=True):
                                st.error(f"**{wr['pid']}** ({wr['visita']} · {clean_text(wr['actividad'])}) — Margen restante: **{wr['margen_dias']} día(s)**")
                                st.caption(clean_text(wr["alerta"]))
                        st.dataframe(clean_df(pd.DataFrame(forecast_data["window_risks"])), use_container_width=True)
                    else:
                        st.success("Todos los participantes tienen margen holgado respecto a sus ventanas del protocolo.")

        elif vista_cap.startswith("Gobernanza"):
            with card("gov-e08"):
                st.subheader("Control de actualización de disponibilidad por servicio")
                st.caption("Verifica que cada sección tenga franjas de disponibilidad publicadas a al menos 30 días vista.")
                for item in freshness_list:
                    with st.container(border=True):
                        gc1, gc2, gc3 = st.columns([2, 1.2, 1.4])
                        kind = "bad" if item["requiere_alerta"] else "ok"
                        estado_es = "DESACTUALIZADO" if item["requiere_alerta"] else "AL DÍA"
                        gc1.markdown(
                            f"**{clean_text(item['servicio'])}** &nbsp; {pill(estado_es, kind)}<br>"
                            f"<small>Cubierto hasta: {item['cubierto_hasta']} ({item['dias_horizonte']} días de horizonte)</small>",
                            unsafe_allow_html=True
                        )
                        if item["requiere_alerta"]:
                            if gc2.button("Enviar recordatorio", key=f"rem_{item['servicio']}", use_container_width=True):
                                svc.send_section_calendar_reminder(item["servicio"], escalate_to_coord=False)
                                st.success(f"Recordatorio registrado para {clean_text(item['servicio'])}.")
                            if gc3.button("Escalar a Coordinación", key=f"esc_{item['servicio']}", type="primary", use_container_width=True):
                                req_id = svc.send_section_calendar_reminder(item["servicio"], escalate_to_coord=True)
                                st.warning(f"Incidencia escalada ({req_id}) en bandeja de Coordinación.")
                                st.rerun()
                        else:
                            gc2.caption("Horizonte correcto (≥ 30 días)")

        else:
            col_sc1, col_sc2 = st.columns(2)

            with col_sc1:
                with card("sc1"):
                    st.subheader("1. Escenarios de prueba")
                    if w.incidents:
                        sc_map = {f"{s['scenario_id']} | {s['type']} ({s['target_id']}) - {clean_text(s['accio'])[:45]}...": s for s in w.incidents}
                        sel_sc_lbl = st.selectbox("Seleccionar escenario precargado:", list(sc_map.keys()))
                        sel_sc = sc_map[sel_sc_lbl]
                        st.caption(f"**Detalle completo:** {clean_text(sel_sc['accio'])} · Activación: {sel_sc['trigger_at']}")
                        if st.button("Ejecutar escenario", type="primary"):
                            st.session_state.sim_panel_res = svc.evaluate_scenario(sel_sc)
                    else:
                        st.info("No hay escenarios de prueba cargados.")

            with col_sc2:
                with card("sc2"):
                    st.subheader("2. Registrar nueva incidencia manual")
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
                                       "accio": f"Retraso de {d_delay} días en informe {act_id}"})
                    elif inc_type == "LIMIT_AVAILABILITY":
                        p_id = st.selectbox("Participante:", sorted(w.participants.keys()), key="m_pid2")
                        txt_av = st.text_input("Nueva disponibilidad:", "solo lunes y miércoles 09:00-13:00")
                        txt_av_ca = txt_av.replace("solo", "només").replace("lunes", "dilluns").replace("martes", "dimarts").replace("miércoles", "dimecres").replace("jueves", "dijous").replace("viernes", "divendres").replace(" y ", " i ")
                        new_sc.update({"target_id": p_id, "accio": txt_av_ca})
                    elif inc_type == "BLOCK_GROUP":
                        g_id = st.selectbox("Grupo:", sorted(w.groups.keys()), key="m_grp")
                        d1 = st.date_input("Desde:", value=date(2027, 1, 18), key="m_g1")
                        d2 = st.date_input("Hasta:", value=date(2027, 1, 20), key="m_g2")
                        new_sc.update({"target_id": g_id, "data_o_periode": f"{d1.isoformat()}/{d2.isoformat()}",
                                       "inici": "08:00", "fi": "15:00", "accio": f"Bloqueo grupo {g_id}"})

                    if st.button("Simular nueva incidencia"):
                        st.session_state.sim_panel_res = svc.evaluate_scenario(new_sc)

            if "sim_panel_res" in st.session_state:
                with card("sim-res"):
                    render_incident_result(st.session_state.sim_panel_res, state_key_to_clear="sim_panel_res")

    # --- TAB 4: AUDITORÍA ---
    with tab_log:
        with card("log"):
            if svc.audit_log:
                st.dataframe(clean_df(pd.DataFrame(svc.audit_log)), use_container_width=True)
            else:
                st.caption("Sin cambios registrados aún.")

# ==============================================================================
# PANEL B: RESPONSABLE DE SECCIÓN (CAMPANA EN CABECERA + FEEDBACK SOLICITUDES)
# ==============================================================================
elif role == "Responsable de Sección":
    sec_risks = [r for r in forecast_data["resource_risks"] if r["servicio"] == selected_service]
    sec_fresh = next((s for s in freshness_list if s["servicio"] == selected_service), None)

    # Recopilar solicitudes de disponibilidad / bloqueos de esta sección y avisos en el botón campana
    sec_reqs = [
        r for r in svc.requests
        if r.get("service") == selected_service
           or selected_service in r.get("detalle", "")
           or clean_text(selected_service) in clean_text(r.get("detalle", ""))
    ]

    bell_sec_items: list[dict] = []
    if sec_fresh and sec_fresh["requiere_alerta"]:
        bell_sec_items.append({
            "title": "Calendario de sección desactualizado",
            "message": f"Tu sección solo tiene disponibilidad cargada hasta {sec_fresh['cubierto_hasta']} ({sec_fresh['dias_horizonte']} días). Se requiere cubrir al menos 30 días.",
            "level": "error",
        })
    for sr in sec_risks:
        bell_sec_items.append({
            "title": f"Alerta de saturación · {clean_text(sr['recurso'])}",
            "message": clean_text(sr["recomendacion"]),
            "level": "warning",
        })
    for r in sec_reqs:
        lvl = {"PENDIENTE": "warning", "RESUELTA": "success", "RECHAZADA": "error"}.get(r["status"], "info")
        bell_sec_items.append({
            "title": f"{r['id']} · {clean_text(r['tipo'])}",
            "timestamp": r["created_at"],
            "badge": status_pill(r["status"]),
            "message": clean_text(r["detalle"]),
            "extra": f"Respuesta de Coordinación: {clean_text(r['resolucion'])}" if r.get("resolucion") else "Pendiente de revisión por Coordinación",
            "level": lvl,
        })

    page_header(
        "Panel de sección",
        clean_text(selected_service),
        bell_cfg={
            "key": f"sec_{selected_service}",
            "count": len(bell_sec_items),
            "items": bell_sec_items,
            "empty_msg": "Tu sección no tiene alertas de capacidad ni solicitudes pendientes.",
        },
    )

    res_services = svc.get_resource_services()
    sec_resources = [r for r in w.resources.values() if res_services.get(r.id) == selected_service]
    df_sec = clean_df(pd.DataFrame(svc.get_visible_appointments(role, service=selected_service)))

    col1, col2 = st.columns([2.1, 1.1])
    with col1:
        with card("sec-plan"):
            st.subheader(f"Planificación visual y agenda — {clean_text(selected_service)}")
            if not df_sec.empty:
                render_gantt(
                    df_sec, key="g_sec", y="Recursos_corto", color="Participante",
                    title=f"Ocupación de recursos y salas ({clean_text(selected_service)})",
                )
            else:
                st.info("No hay pruebas programadas en esta sección.")

        # Feedback visible de las solicitudes de cambio de disponibilidad y bloqueos de la sección
        with card("sec-reqs-feedback"):
            st.subheader("Mis solicitudes de cambio de disponibilidad y bloqueos")
            if not sec_reqs:
                st.caption("Aún no se han registrado solicitudes de modificación de disponibilidad o bloqueos en esta sección.")
            else:
                for r in sec_reqs:
                    with st.container(border=True):
                        st.markdown(
                            f"{status_pill(r['status'])} &nbsp; **{r['id']}** · {clean_text(r['tipo'])} ({r['created_at']})",
                            unsafe_allow_html=True,
                        )
                        st.write(clean_text(r["detalle"]))
                        if r.get("resolucion"):
                            if r["status"] == "RESUELTA":
                                st.success(f"**Aceptada / Resuelta por Coordinación:** {clean_text(r['resolucion'])}")
                            elif r["status"] == "RECHAZADA":
                                st.error(f"**Rechazada por Coordinación:** {clean_text(r['resolucion'])}")
                            else:
                                st.info(f"**Respuesta:** {clean_text(r['resolucion'])}")
                        else:
                            st.caption("Estado: En revisión por Coordinación.")

    with col2:
        res_map = {f"{clean_text(r.name)} ({r.id})": r.id for r in sec_resources}

        with card("sec-mod-avail"):
            st.subheader("Modificar disponibilidad futura")
            st.caption("Edita la franja horaria de un recurso o profesional y detecta si afecta a citas ya programadas.")
            m_res_lbl = st.selectbox("Recurso / profesional:", list(res_map.keys()), key="e07_res")
            m_res_id = res_map[m_res_lbl]
            m_date = st.date_input("Fecha a modificar:", value=date(2027, 1, 20), key="e07_date")
            mc1, mc2 = st.columns(2)
            m_ini = mc1.text_input("Nueva hora inicio:", "09:00", key="e07_ini")
            m_fin = mc2.text_input("Nueva hora fin:", "12:00", key="e07_fin")

            if st.button("Actualizar franja horaria", type="primary", key="e07_btn"):
                mod_out = svc.modify_resource_future_availability(selected_service, m_res_id, m_date, m_ini, m_fin)
                if mod_out["has_conflict"]:
                    c_ids = ", ".join(f"{a.id} ({a.pid})" for a in mod_out["affected_appts"])
                    st.error(
                        f"**Conflicto detectado ({mod_out['req_id']}):** {len(mod_out['affected_appts'])} cita(s) ({c_ids}) "
                        "quedan fuera de la nueva franja. Solicitud enviada a Coordinación."
                    )
                else:
                    st.success(f"Disponibilidad actualizada ({mod_out['new_window']}) sin conflictos con citas activas.")

        with card("sec-block"):
            st.subheader("Bloquear disponibilidad / sala")
            b_res_lbl = st.selectbox("Recurso / sala:", list(res_map.keys()), key="blk_res")
            b_res_id = res_map[b_res_lbl]
            b_date = st.date_input("Fecha bloqueo:", value=date(2027, 1, 18), key="blk_date")
            bc1, bc2 = st.columns(2)
            b_ini = bc1.text_input("Inicio (HH:MM):", "08:00", key="blk_ini")
            b_fin = bc2.text_input("Fin (HH:MM):", "14:00", key="blk_fin")
            b_motivo = st.text_input("Motivo:", "Mantenimiento / baja de personal", key="blk_mot")

            if st.button("Registrar bloqueo", type="primary", key="blk_btn"):
                outcome = svc.block_resource(selected_service, b_res_id, b_date, b_ini, b_fin, b_motivo)
                if outcome["has_collision"]:
                    c_ids = ", ".join(f"{a.id} ({a.pid})" for a in outcome["colliding"])
                    st.error(f"¡Colisión detectada! Afecta a {len(outcome['colliding'])} cita(s) ({c_ids}). Solicitud enviada a Coordinación.")
                else:
                    st.success("Bloqueo registrado correctamente. No afecta a ninguna cita programada.")

# ==============================================================================
# PANEL C: PROFESIONAL (CAMPANA EN CABECERA + 2 PESTAÑAS + SIN RECUADRO ANIDADO)
# ==============================================================================
elif role == "Profesional":
    res_obj = w.resources[selected_res_id]
    prof_service = svc.get_resource_services().get(selected_res_id)

    prof_notifs = get_actor_notifications("RES", selected_res_id)
    prof_reqs = [
        r for r in svc.requests
        if r.get("res_id") == selected_res_id or (r["id"].startswith("PROF-") and res_obj.name in r.get("detalle", ""))
    ]

    bell_prof_items: list[dict] = []
    for n in prof_notifs:
        bell_prof_items.append({
            "title": clean_text(n["title"]),
            "timestamp": n["timestamp"],
            "message": clean_text(n["message"]),
            "level": n.get("level", "info"),
        })
    for r in prof_reqs:
        lvl = {"PENDIENTE": "warning", "RESUELTA": "success", "RECHAZADA": "error"}.get(r["status"], "info")
        bell_prof_items.append({
            "title": f"Solicitud {r['id']}",
            "timestamp": r["created_at"],
            "badge": status_pill(r["status"]),
            "message": clean_text(r["detalle"]),
            "extra": f"Respuesta de Coordinación: {clean_text(r['resolucion'])}" if r.get("resolucion") else "Pendiente de respuesta",
            "level": lvl,
        })

    page_header(
        "Panel profesional",
        f"{clean_text(res_obj.name)} · {clean_text(prof_service)}",
        bell_cfg={
            "key": f"prof_{selected_res_id}",
            "count": len(bell_prof_items),
            "items": bell_prof_items,
            "empty_msg": "No tienes avisos ni solicitudes recientes.",
        },
    )

    tab_prof_agenda, tab_prof_visitas = st.tabs([
        "Agenda",
        "Visitas y curso clínico"
    ])

    df_prof = clean_df(pd.DataFrame(svc.get_visible_appointments(role, res_id=selected_res_id)))

    # --- PESTAÑA 1: AGENDA ---
    with tab_prof_agenda:
        with card("prof-gantt"):
            st.subheader("Mi agenda visual")
            if df_prof.empty:
                st.info("No tienes citas asignadas actualmente.")
            else:
                prof_pid_filter = st.multiselect(
                    "Filtrar por participante (opcional):",
                    sorted(df_prof["Participante"].unique()),
                    key="prof_pid_filter"
                )
                df_prof_view = df_prof[df_prof["Participante"].isin(prof_pid_filter)] if prof_pid_filter else df_prof
                render_gantt(
                    df_prof_view, key="g_prof", y="Participante", color="Actividad_corta",
                    title=f"Citas programadas — {clean_text(res_obj.name)}",
                    table_cols=["ID", "Fecha", "Inicio", "Fin", "Participante", "Estudio", "Visita", "Actividad", "Estado"],
                )

                with st.expander("Solicitar reprogramación a Coordinación"):
                    c_id = st.selectbox("Cita a mover:", df_prof["ID"].tolist())
                    c_mot = st.text_input("Motivo:", "Imprevisto de asistencia del profesional")
                    if st.button("Enviar solicitud", type="primary"):
                        svc.request_professional_reschedule(selected_res_id, c_id, c_mot)
                        st.success("Solicitud enviada a la bandeja de Coordinación.")
                        st.rerun()

    # --- PESTAÑA 2: VISITAS (SIN RECUADRO DOBLE EN PLANTILLA CLÍNICA) ---
    with tab_prof_visitas:
        with card("prof-visita"):
            st.subheader("Vista de visita y curso clínico estructurado")
            pids_prof = sorted(df_prof["Participante"].unique()) if not df_prof.empty else sorted(w.participants.keys())
            sel_p = st.selectbox("Seleccionar participante para revisar visita:", pids_prof)

            prog = svc.get_patient_protocol_progress(sel_p)
            p_obj = prog["participant"]
            proto = prog["protocol"]

            with st.container(border=True):
                k1, k2, k3, k4 = st.columns([1, 1.3, 1.7, 1])
                k1.markdown(f'<div class="pb-kv-label">Participante</div><div class="pb-kv-val">{sel_p} · {proto.id}</div>', unsafe_allow_html=True)
                k2.markdown(f'<div class="pb-kv-label">Estado clínico</div><div class="pb-kv-val">{clean_text(p_obj.status)}</div>', unsafe_allow_html=True)
                k3.markdown(f'<div class="pb-kv-label">Preferencia de visitas</div><div class="pb-kv-val">{clean_text(p_obj.preference)}</div>', unsafe_allow_html=True)
                k4.markdown(f'<div class="pb-kv-label">Acompañante</div><div class="pb-kv-val">{"Requerido (Sí)" if p_obj.companion else "No requerido"}</div>', unsafe_allow_html=True)

            with st.expander("Subestudio opcional (PET tau) — elegibilidad y consentimiento", expanded=False):
                cur_elg = p_obj.attrs.get("elegible_tau", "NO").upper() == "YES"
                cur_acc = p_obj.attrs.get("accepta_tau", "NO").upper() == "YES"
                oc1, oc2, oc3 = st.columns([1.2, 1.2, 1.2])
                elg_chk = oc1.checkbox("Elegible para subestudio", value=cur_elg, key=f"prof_elg_{sel_p}")
                if not elg_chk:
                    oc2.checkbox("Acepta subestudio", value=False, disabled=True, key=f"prof_acc_dis_{sel_p}")
                    acc_chk = False
                else:
                    acc_chk = oc2.checkbox("Acepta subestudio", value=cur_acc, key=f"prof_acc_{sel_p}")
                if oc3.button("Guardar estado del subestudio", type="primary", key=f"prof_save_tau_{sel_p}"):
                    out_tau = svc.set_participant_optional_trial_status(
                        "Profesional", res_obj.name, sel_p, accepta_tau=acc_chk, elegible_tau=elg_chk
                    )
                    st.success(
                        f"Consentimiento actualizado (elegible={out_tau['elegible_tau']}, acepta={out_tau['accepta_tau']}). "
                        f"Canceladas: {len(out_tau['cancelled_appts'])} · Nuevas citas: {'Sí' if out_tau['scheduled_new'] else 'No'}."
                    )
                    st.rerun()

            st.markdown("#### Progreso del protocolo")
            visits_list = prog["visits_summary"]
            for row_start in range(0, len(visits_list), 4):
                row_items = visits_list[row_start:row_start + 4]
                v_cols = st.columns(4)
                for idx_col, vs in enumerate(row_items):
                    with v_cols[idx_col]:
                        with st.container(border=True):
                            st_pill = pill("Completada", "ok") if vs["completed"] else (pill("En curso", "info") if vs["total"] > 0 else pill("Sin pruebas", "muted"))
                            st.markdown(f"**{vs['visit_id']} · {clean_text(vs['visit_name'])}** &nbsp; {st_pill}", unsafe_allow_html=True)
                            ratio = (vs["done"] / vs["total"]) if vs["total"] > 0 else 0.0
                            st.progress(ratio)
                            st.caption(f"{vs['done']} de {vs['total']} pruebas completadas")

            visit_ids_avail = [vs["visit_id"] for vs in visits_list]
            sel_visit_id = st.selectbox("Seleccionar visita para plantilla clínica y revisión de eventos adversos:", visit_ids_avail, key=f"prof_vis_{sel_p}")
            tpl_data = svc.get_visit_capture_template(sel_p, sel_visit_id, service=None)

            st.markdown("#### Continuidad clínica entre visitas")
            c_act_ae, c_hist_ae = st.columns([1.3, 1])

            with c_act_ae:
                with st.container(border=True):
                    st.markdown("**Alertas activas (pendientes de revisión obligatoria)**")
                    active_items = tpl_data["active_clinical_items"]
                    if not active_items:
                        st.success("No hay eventos adversos ni medicaciones activas pendientes de revisión.")
                    else:
                        for item in active_items:
                            rec_id = item.get("record_id", "REC")
                            st.warning(
                                f"**{rec_id}** ({clean_text(item.get('tipus', 'AE'))} · Visita {item.get('visit_id', '-')}) — "
                                f"Estado: **ACTIVO**\n\n{clean_text(item.get('valor_sintetic', ''))}"
                            )
                            rc1, rc2 = st.columns([2, 1])
                            rev_note = rc1.text_input("Nota de seguimiento:", key=f"rev_note_{sel_p}_{rec_id}", placeholder="Ej. Resuelto sin secuelas")
                            if rc2.button("Cerrar evento", key=f"close_ae_{sel_p}_{rec_id}", type="primary"):
                                svc.update_clinical_record_status(selected_res_id, sel_p, rec_id, "TANCAT", review_note=rev_note)
                                st.rerun()

            with c_hist_ae:
                with st.container(border=True):
                    st.markdown("**Historial cerrado / registrado**")
                    closed_items = tpl_data["closed_clinical_history"]
                    if not closed_items:
                        st.caption("Sin registros cerrados previos.")
                    else:
                        df_closed = clean_df(pd.DataFrame(closed_items)).rename(columns={
                            "visit_id": "Visita",
                            "tipus": "Tipo",
                            "record_id": "Código",
                            "valor_sintetic": "Detalle / Hallazgo",
                            "estat": "Estado",
                        })
                        cols_show = [c for c in ["Visita", "Tipo", "Código", "Detalle / Hallazgo", "Estado"] if c in df_closed.columns]
                        st.dataframe(df_closed[cols_show], use_container_width=True, hide_index=True)

            # Plantilla dinámica SIN doble recuadro exterior (el propio st.form ya aporta su contenedor)
            st.markdown(f"#### Plantilla dinámica de recogida clínica — visita {sel_visit_id}")
            tpl_by_srv = tpl_data["templates_by_service"]
            my_activities = tpl_by_srv.get(prof_service, [])

            if not my_activities:
                st.info(
                    f"Tu especialidad (**{clean_text(prof_service)}**) no tiene pruebas asignadas en la visita **{sel_visit_id}**."
                )
            else:
                def _canonical_field(raw_name: str) -> tuple[str, str]:
                    low = raw_name.strip().lower()
                    if "observaci" in low:
                        return "observacions", "Observaciones"
                    if "resultat" in low:
                        return "resultats", "Resultados revisados"
                    if "elegibilitat" in low or "autoritzaci" in low:
                        return "elegibilitat", "Elegibilidad / Autorización"
                    if "situaci" in low:
                        return "situacio_clinica", "Situación clínica"
                    if "advers" in low or "ae" in low:
                        return "revisio_ae", "Revisión de eventos adversos activos"
                    if "medicaci" in low:
                        return "medicacio", "Medicación concomitante"
                    if "constant" in low:
                        return "constants", "Constantes vitales"
                    if "extracci" in low:
                        return "extraccio", "Extracción / Analítica"
                    if "administraci" in low:
                        return "administracio", "Administración"
                    if "puntuaci" in low:
                        return "puntuacions", "Puntuaciones neuropsicológicas"
                    return low, clean_text(raw_name.strip().capitalize())

                unique_fields: list[tuple[str, str]] = []
                seen_keys: set[str] = set()
                field_targets: dict[str, list[tuple[str, str]]] = {}

                for act_tpl in my_activities:
                    act_id = act_tpl["activity_id"]
                    for raw_f in act_tpl.get("fields", []):
                        c_key, c_label = _canonical_field(raw_f)
                        if c_key not in seen_keys:
                            seen_keys.add(c_key)
                            unique_fields.append((c_key, c_label))
                        field_targets.setdefault(c_key, []).append((act_id, raw_f))

                with st.form(key=f"unified_form_{selected_res_id}_{sel_p}_{sel_visit_id}"):
                    unified_inputs: dict[str, str] = {}
                    cols_fields = st.columns(3)
                    for idx_f, (c_key, c_label) in enumerate(unique_fields):
                        unified_inputs[c_key] = cols_fields[idx_f % 3].text_input(
                            f"{c_label}:",
                            key=f"uf_{selected_res_id}_{sel_p}_{sel_visit_id}_{c_key}",
                        )

                    new_ae_txt = st.text_input(
                        "Registrar nuevo evento adverso activo (se arrastrará a la siguiente visita, opcional):",
                        key=f"new_ae_{selected_res_id}_{sel_p}_{sel_visit_id}",
                        placeholder="Dejar vacío si no hay nuevos eventos adversos en esta consulta",
                    )

                    submitted = st.form_submit_button(
                        f"Validar y guardar registro completo ({clean_text(prof_service)})",
                        type="primary",
                        use_container_width=True,
                    )

                if submitted:
                    captured_by_act: dict[str, dict[str, str]] = {
                        act_tpl["activity_id"]: {} for act_tpl in my_activities
                    }
                    for c_key, val in unified_inputs.items():
                        for act_id, orig_field_name in field_targets.get(c_key, []):
                            captured_by_act[act_id][orig_field_name] = val

                    saved_ids = []
                    for idx_s, (act_id, vals) in enumerate(captured_by_act.items()):
                        ae_desc = new_ae_txt if idx_s == 0 else ""
                        saved = svc.submit_structured_visit_capture(
                            selected_res_id,
                            sel_p,
                            sel_visit_id,
                            act_id,
                            vals,
                            new_ae_description=ae_desc,
                        )
                        saved_ids.append(saved["record_id"])

                    st.success(
                        f"Registro clínico de **{clean_text(prof_service)}** validado y guardado ({', '.join(saved_ids)})."
                    )
                    st.rerun()

# ==============================================================================
# PANEL D: PARTICIPANTE (CAMPANA EN CABECERA + 2 PESTAÑAS + HORARIO POR DÍA)
# ==============================================================================
elif role == "Participante":
    p_obj = w.participants[selected_pid]
    proto = w.protocols[p_obj.study]
    df_pac = clean_df(pd.DataFrame(svc.get_visible_appointments(role, pid=selected_pid)))

    if not df_pac.empty:
        sort_cols = ["Start_DT"] if "Start_DT" in df_pac.columns else ["Fecha", "Inicio"]
        df_pac = df_pac.sort_values(by=sort_cols, ascending=True).reset_index(drop=True)

    pac_notifs = get_actor_notifications("PID", selected_pid)
    pac_reqs = [r for r in svc.requests if r.get("pid") == selected_pid and (r["id"].startswith("PAC-") or r["id"].startswith("AVAIL-"))]

    bell_pac_items: list[dict] = []
    for n in pac_notifs:
        bell_pac_items.append({
            "title": clean_text(n["title"]),
            "timestamp": n["timestamp"],
            "message": clean_text(n["message"]),
            "level": n.get("level", "info"),
        })
    for r in pac_reqs:
        lvl = {"PENDIENTE": "warning", "RESUELTA": "success", "RECHAZADA": "error"}.get(r["status"], "info")
        bell_pac_items.append({
            "title": f"Solicitud {r['id']} · Cita {r.get('appt_id', '-')}",
            "timestamp": r["created_at"],
            "badge": status_pill(r["status"]),
            "message": clean_text(r["detalle"]),
            "extra": f"Respuesta de Coordinación: {clean_text(r['resolucion'])}" if r.get("resolucion") else clean_text(r.get("preferencia_paciente", "")),
            "level": lvl,
        })

    page_header(
        "Portal del participante",
        selected_pid,
        bell_cfg={
            "key": f"pac_{selected_pid}",
            "count": len(bell_pac_items),
            "items": bell_pac_items,
            "empty_msg": "No tienes avisos ni solicitudes recientes.",
        },
    )

    FAQ_ES_PRUEBAS = {
        "A01": ("Consentimiento informado", "Conversación inicial con el equipo médico para explicar el estudio y resolver dudas antes de comenzar."),
        "A02": ("Visita neurológica y revisión clínica", "Consulta con el neurólogo/a para revisar tu estado general, medicación habitual y posibles molestias."),
        "A03": ("Constantes y extracción de sangre", "Toma de tensión, pulso y analítica de seguridad (los resultados están disponibles en 48 horas)."),
        "A04": ("Evaluación neuropsicológica", "Pruebas de memoria, atención y lenguaje con el neuropsicólogo/a; incluye un descanso posterior de 15 minutos."),
        "A05": ("Resonancia magnética cerebral", "Prueba de imagen cerebral sin radiación; requiere permanecer quieto y retirar objetos metálicos."),
        "A06": ("PET amiloide", "Prueba de imagen cerebral con trazador específico; el equipo te indicará la preparación previa."),
        "A07": ("PET tau", "Prueba de imagen opcional (solo si se ha aceptado y se cumplen los criterios del subestudio)."),
        "A08": ("Validación de elegibilidad / autorización", "Revisión médica de los resultados previos para confirmar que puedes continuar en el ensayo."),
        "A09": ("Administración y observación clínica", "Sesión supervisada en hospital de día con observación clínica posterior."),
        "A10": ("Cierre de visita y revisión", "Revisión final de la jornada y programación de las siguientes citas."),
    }

    tab_pac_citas, tab_pac_avail = st.tabs([
        "Mis citas e información del estudio",
        "Disponibilidad y preferencias de visita"
    ])

    with tab_pac_citas:
        pending_appt_ids = svc.get_pending_appt_ids_for_patient(selected_pid)

        col_citas, col_faq = st.columns([1.75, 1])
        with col_citas:
            with card("pac-citas"):
                hdr_c1, hdr_c2, hdr_c3 = st.columns([1.35, 1, 1.1])
                hdr_c1.subheader("Mis próximas citas")

                status_opts = sorted(df_pac["Estado"].unique().tolist()) if not df_pac.empty else []
                spec_col = "Servicio" if "Servicio" in df_pac.columns else None
                spec_opts = sorted(df_pac[spec_col].unique().tolist()) if (not df_pac.empty and spec_col) else []
                default_status = ["CONFIRMED"] if "CONFIRMED" in status_opts else []

                f_status = hdr_c2.multiselect(
                    "Estado:",
                    options=status_opts,
                    default=default_status,
                    placeholder="Todos los estados",
                    label_visibility="collapsed",
                    key=f"pac_f_status_{selected_pid}"
                )
                f_spec = hdr_c3.multiselect(
                    "Especialidad:",
                    options=spec_opts,
                    default=[],
                    placeholder="Todas las especialidades",
                    label_visibility="collapsed",
                    key=f"pac_f_spec_{selected_pid}"
                )

                df_pac_view = df_pac.copy()
                if not df_pac_view.empty:
                    if f_status:
                        df_pac_view = df_pac_view[df_pac_view["Estado"].isin(f_status)]
                    if f_spec and spec_col:
                        df_pac_view = df_pac_view[df_pac_view[spec_col].isin(f_spec)]

                filter_sig = f"{selected_pid}|{','.join(sorted(f_status))}|{','.join(sorted(f_spec))}"
                if st.session_state.get("pac_list_sig") != filter_sig:
                    st.session_state["pac_list_sig"] = filter_sig
                    st.session_state["pac_visible_limit"] = 5

                visible_limit = st.session_state.get("pac_visible_limit", 5)

                if df_pac_view.empty:
                    st.info("No hay citas que coincidan con los filtros seleccionados.")
                else:
                    total_citas = len(df_pac_view)
                    df_slice = df_pac_view.iloc[:visible_limit]
                    st.caption(f"Mostrando {len(df_slice)} de {total_citas} cita(s) ordenadas cronológicamente.")

                    with st.container(height=580, border=False):
                        for _, row in df_slice.iterrows():
                            ap_id = row["ID"]
                            ap_obj = w.appts[ap_id]
                            has_pending_req = ap_id in pending_appt_ids
                            minutes_until = ap_obj.start - w.now
                            within_2_days = 0 <= minutes_until <= 2 * DAY
                            esp_txt = f" · {row[spec_col]}" if spec_col and pd.notna(row[spec_col]) else ""

                            with st.container(border=True):
                                c1, c2 = st.columns([2.2, 1.8])
                                c1.markdown(f"**{row['Fecha']} · {row['Inicio']} - {row['Fin']}**")
                                c1.write(f"Prueba: {row['Actividad']} (Visita {row['Visita']}{esp_txt})")

                                if has_pending_req:
                                    c1.warning("**Solicitud de cambio enviada a Coordinación** (Confirmación bloqueada hasta resolución)")
                                else:
                                    c1.markdown(f"Estado actual: {status_pill(row['Estado'])}", unsafe_allow_html=True)

                                if not has_pending_req and row["Estado"] == "PROPOSED":
                                    if within_2_days:
                                        if c2.button("Confirmar asistencia", key=f"conf_{ap_id}", type="primary"):
                                            svc.confirm_appointment(selected_pid, ap_id)
                                            st.rerun()
                                    else:
                                        days_left = max(1, minutes_until // DAY)
                                        c2.info(f"Confirmación disponible 2 días antes de la cita (faltan ~{days_left} días)")

                                if not has_pending_req and row["Estado"] != "COMPLETED":
                                    with c2.expander("Solicitar cambio"):
                                        st.warning(
                                            "**Aviso importante:** Cambiar la fecha de esta cita puede obligar a "
                                            "reprogramar tus próximas sesiones del estudio para respetar los tiempos médicos."
                                        )
                                        cur_date = date.fromisoformat(row["Fecha"])
                                        min_d_pac = date.fromisoformat(fmt_date(w.now))
                                        franjas = ["Mañana (08:00 - 11:00)", "Mediodía (11:00 - 14:00)", "Todo el día (08:00 - 14:00)"]

                                        st.markdown("**Opción 1 (preferida):**")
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

                                        if st.button("Enviar solicitud", key=f"send_req_{ap_id}", type="primary"):
                                            preferred_options = [(d1, s1)]
                                            if use_opt2:
                                                preferred_options.append((d2, s2))
                                            if use_opt3:
                                                preferred_options.append((d3, s3))
                                            svc.request_patient_change(selected_pid, ap_id, preferred_options, motivo_pac)
                                            st.rerun()

                        if visible_limit < total_citas:
                            restantes = min(5, total_citas - visible_limit)
                            if st.button(
                                    f"Cargar {restantes} citas más ({total_citas - visible_limit} restantes)",
                                    key=f"load_more_{selected_pid}_{visible_limit}",
                                    use_container_width=True,
                            ):
                                st.session_state["pac_visible_limit"] = visible_limit + 5
                                st.rerun()

        with col_faq:
            with card("pac-faq"):
                st.subheader(f"Información del estudio ({proto.id})")
                with st.expander("¿Debo venir acompañado/a?"):
                    st.write("Sí, es necesario acudir con acompañante para las evaluaciones." if p_obj.companion else "No es obligatorio acudir con acompañante.")
                with st.expander("¿Qué pruebas incluye este ensayo?"):
                    for act_id, act in proto.activities.items():
                        nombre_es, desc_es = FAQ_ES_PRUEBAS.get(
                            act_id,
                            (clean_text(act.name), "Prueba programada según el calendario clínico del estudio.")
                        )
                        st.write(f"• **{nombre_es}** ({act.dur} min): {desc_es}")
                with st.expander("¿Cuándo puedo confirmar mi cita?"):
                    st.write("La confirmación de asistencia se habilita automáticamente 2 días (48 horas) antes de la fecha programada.")

    with tab_pac_avail:
        col_av, col_pref = st.columns(2)

        with col_av:
            with card("pac-avail"):
                st.subheader("Mi disponibilidad semanal por día")
                st.caption("Configura un horario distinto para cada día de la semana (ej. Lunes 08:00-10:00, Martes 18:00-19:00).")

                cur_avail = w.avail.get(selected_pid, {})
                new_day_slots: dict[int, list[tuple[int, int]]] = {}
                summary_parts: list[str] = []
                summary_parts_ca: list[str] = []

                for wd in [1, 2, 3, 4, 5]:
                    day_name = DAYS_ES[wd]
                    existing = cur_avail.get(wd, [])
                    has_slot = bool(existing)
                    def_s = f"{existing[0][0]//60:02d}:{existing[0][0]%60:02d}" if has_slot else "08:00"
                    def_e = f"{existing[0][1]//60:02d}:{existing[0][1]%60:02d}" if has_slot else "14:00"

                    d_col1, d_col2, d_col3 = st.columns([1.2, 1, 1])
                    is_active = d_col1.checkbox(day_name, value=has_slot, key=f"av_chk_{selected_pid}_{wd}")
                    t_ini = d_col2.text_input(
                        "Inicio",
                        value=def_s,
                        disabled=not is_active,
                        label_visibility="collapsed",
                        key=f"av_ini_{selected_pid}_{wd}",
                    )
                    t_fin = d_col3.text_input(
                        "Fin",
                        value=def_e,
                        disabled=not is_active,
                        label_visibility="collapsed",
                        key=f"av_fin_{selected_pid}_{wd}",
                    )
                    if is_active:
                        s_m, e_m = hm2m(t_ini), hm2m(t_fin)
                        if e_m > s_m:
                            new_day_slots[wd] = [(s_m, e_m)]
                            summary_parts.append(f"{day_name} ({t_ini}-{t_fin})")
                            summary_parts_ca.append(f"{DAYS_CA_REV[wd]} {t_ini}-{t_fin}")

                if st.button("Guardar disponibilidad horaria", type="primary", key=f"btn_save_av_{selected_pid}"):
                    if not new_day_slots:
                        st.error("Debes activar al menos un día con una franja horaria válida (Fin > Inicio).")
                    else:
                        w.avail[selected_pid] = new_day_slots
                        conflicts = [
                            ap
                            for ap in w.active(selected_pid)
                            if ap.status != "COMPLETED"
                               and ap.start >= w.now
                               and (
                                       iso_wd(ap.day) not in new_day_slots
                                       or not any((ap.start % DAY) >= s and (ap.end % DAY) <= e for s, e in new_day_slots[iso_wd(ap.day)])
                               )
                        ]
                        desc_es = ", ".join(summary_parts)
                        desc_ca = " i ".join(summary_parts_ca)

                        if conflicts:
                            c_list = ", ".join(f"{a.id} ({fmt_date(a.start)})" for a in conflicts)
                            req_id = f"AVAIL-{len(svc.requests) + 1:03d}"
                            svc.requests.insert(
                                0,
                                {
                                    "id": req_id,
                                    "tipo": "CAMBIO DISPONIBILIDAD PARTICIPANTE (CON CONFLICTO)",
                                    "status": "PENDIENTE",
                                    "created_at": fmt_hm(w.now),
                                    "pid": selected_pid,
                                    "appt_id": conflicts[0].id,
                                    "detalle": f"{selected_pid} actualizó disponibilidad a {desc_es}. Choca con {len(conflicts)} cita(s): {c_list}.",
                                    "scenario": {
                                        "scenario_id": req_id,
                                        "type": "LIMIT_AVAILABILITY",
                                        "target_id": selected_pid,
                                        "trigger_at": f"{fmt_date(w.now)}T{fmt_hm(w.now)}",
                                        "accio": f"només {desc_ca}",
                                    },
                                },
                            )
                            svc.log_event("Participante", selected_pid, "Actualización Disponibilidad", f"{desc_es}. Conflictos: {len(conflicts)}")
                            svc.persist()
                            st.warning(
                                f"Disponibilidad guardada ({desc_es}). {len(conflicts)} cita(s) ({c_list}) quedan fuera de tu nuevo horario "
                                "y se ha notificado a Coordinación para reprogramarlas."
                            )
                        else:
                            svc.log_event("Participante", selected_pid, "Actualización Disponibilidad", f"{desc_es}. Sin conflictos.")
                            svc.persist()
                            st.success(f"Disponibilidad horaria actualizada sin conflictos: {desc_es}.")

        with col_pref:
            with card("pac-pref"):
                st.subheader("Mis preferencias de organización de visitas")
                st.caption("Personaliza cómo prefieres que el sistema agrupe tus pruebas y visitas.")

                pref_options = [
                    "Agrupar pruebas en el menor número de días (compacta)",
                    "Priorizar la primera fecha posible (lo antes posible)",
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

                if st.button("Guardar preferencias de visita", type="primary"):
                    svc.update_patient_preferences(selected_pid, new_pref, new_companion, extra_pref_note)
                    st.success("Preferencias de visita actualizadas y sincronizadas con Coordinación.")