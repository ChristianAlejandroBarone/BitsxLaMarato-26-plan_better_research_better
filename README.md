# MediPlan

### BitsxLaMarato-26 · plan_better_research_better
### Unitat de Memòria (Hospital de la Santa Creu i Sant Pau)

Sistema inteligente de planificación, optimización y gestión clínica de ensayos clínicos neurológicos basado en programación con restricciones (**CP-SAT / OR-Tools**), persistencia en **SQLite** e interfaz interactiva multi-rol (**RBAC**) en **Streamlit**.

---

## Características Principales

#### 1. Motor de Planificación y Reprogramación (CP-SAT)
* **Cumplimiento estricto de protocolo (Reglas R01–R12):** Respeta ventanas legales por visita (`dmin`/`dmax`), precedencias clínicas (`before`), tiempos de emisión de informes (`needs_report`), descansos obligatorios entre pruebas, límite diario de actividad del paciente (`max_daily`) y tiempos de traslado entre **Edificio A (5 min)** y **Edificio B (15 min)** (Regla R08).
* **Comparador Multi-Criterio de Alternativas (Regla P01):** Ante cancelaciones, bloqueos o incomparecencias (*No-Shows*), calcula y clasifica soluciones según prioridad operativa:
  * ⭐ *Minimizar días presenciales (agrupar pruebas en una misma jornada)*
  * ⭐ *Minimizar retraso (primera fecha disponible)*
  * ⭐ *Cero / mínimo impacto en otros participantes*
* **Arrastre en cascada:** Recalcula automáticamente todas las citas posteriores dependientes respetando el orden clínico del ensayo.

#### 2. Continuidad Clínica y Plantillas Dinámicas (Escenario E12 · Sección 06.03)
* **Formularios adaptados por rol y visita:** Lee dinámicamente la sección `capture` de `protocol.yaml` según la especialidad del profesional activo (*Neurologia*, *Infermeria*, *Neuropsicologia*, *Imatge*) y deduplica campos redundantes en una única plantilla consolidada.
* **Seguimiento de Eventos Adversos (AE):** Recupera automáticamente los registros activos (`ACTIU` / `VIGENT`) de visitas previas como alertas obligatorias de revisión y preserva el historial cerrado (`TANCAT`).

#### 3. Gestión Dinámica de Subestudios Opcionales (Sección 02 · Regla R06)
* Permite activar o revocar en vivo la elegibilidad (`elegible_tau`) y consentimiento (`accepta_tau`) de pruebas opcionales (como **PET Tau**) tras la visita de consentimiento, programando o cancelando automáticamente las citas asociadas y registrando la trazabilidad en auditoría.

#### 4. Gobernanza de Secciones y Previsión Proactiva (Escenarios E07 y E08)
* **Edición de disponibilidad futura (E07):** Los responsables de sección pueden modificar franjas horarias o bloquear salas/equipos con detección inmediata de colisiones sin confirmar cambios conflictivos automáticamente.
* **Control de frescura de calendario (E08):** Monitoriza qué servicios tienen disponibilidad cargada a menos de 30 días vista y permite enviar recordatorios o escalar incidencias a Coordinación.
* **Previsión de saturación (21 días):** Identifica recursos con ocupación $\ge 85\%$ y participantes con menos de 3 días de margen respecto a su ventana legal.

#### 5. Portal Multi-Rol (RBAC) y Persistencia SQLite
* **Coordinación (Torre de Control):** Calendario Gantt global, bandeja de solicitudes/colisiones, control de asistencia (*No-Shows*), previsión de capacidad, simulador de incidencias y log de auditoría.
* **Responsable de Sección:** Agenda por servicio, bloqueo de recursos y gestión de disponibilidad futura.
* **Profesional:** Agenda semanal filtrada, vista de progreso SoA del paciente, plantillas clínicas unificadas y revisión de continuidad de AE.
* **Participante:** Agenda cronológica con filtro por estado (`CONFIRMED` activado por defecto), confirmación de asistencia habilitada $\le 48\text{h}$ antes de la cita, solicitud de cambio con hasta 3 fechas/franjas alternativas, disponibilidad semanal y preferencias de visita.

---

## Instalación y Ejecución

**Requisitos previos:**

* Python 3.10 o superior
* Dependencias principales: `streamlit`, `pandas`, `plotly`, `ortools`, `pyyaml`

#### 1. Clonar el repositorio

```bash
git clone https://github.com/ChristianAlejandroBarone/BitsxLaMarato-26-plan_better_research_better.git
```

#### 2. Crear y activar entorno virtual (opcional pero recomendado)

```bash
python -m venv .venv
```

Activar en Linux / macOS:

```bash
source .venv/bin/activate
```

Activar en Windows:

```bash
.venv\Scripts\activate
```

#### 3. Instalar dependencias

```bash
pip install streamlit pandas plotly ortools pyyaml
```

#### 4. Ejecutar la aplicación

```bash
streamlit run app.py
```
