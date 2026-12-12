import os
import shutil
import sys
from datetime import date
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from planbetter.workflow import PlanBetterService
from planbetter.timeutil import fmt_date, fmt_hm


@pytest.fixture
def svc(tmp_path):
    """Crea una instancia aislada de PlanBetterService en una carpeta temporal para cada test."""
    shutil.copytree(os.path.join(ROOT, "data"), tmp_path / "data")
    shutil.copytree(os.path.join(ROOT, "studies"), tmp_path / "studies")
    return PlanBetterService(str(tmp_path))


def test_inicializacion_y_validacion_sin_violaciones(svc):
    """Comprueba que el motor CP-SAT planifica inicialmente sin violar reglas del protocolo."""
    violations = svc.validate_schedule()
    assert len(violations) == 0, f"Se encontraron violaciones iniciales: {[v.msg for v in violations]}"
    assert len(svc.world.appts) > 0


def test_visibilidad_rbac_por_rol(svc):
    """Verifica que cada rol solo ve los datos autorizados."""
    all_citas = svc.get_visible_appointments("Coordinación")
    assert len(all_citas) > 0

    # Participante solo ve sus propias citas
    pid_ejemplo = all_citas[0]["Participante"]
    citas_pac = svc.get_visible_appointments("Participante", pid=pid_ejemplo)
    assert len(citas_pac) > 0
    assert all(c["Participante"] == pid_ejemplo for c in citas_pac)

    # Responsable de sección solo ve citas de su servicio
    servicio_ejemplo = all_citas[0]["Servicio"]
    citas_sec = svc.get_visible_appointments("Responsable de Sección", service=servicio_ejemplo)
    assert len(citas_sec) > 0
    assert all(c["Servicio"] == servicio_ejemplo for c in citas_sec)


def test_flujo_paciente_solicita_cambio_y_bloquea_confirmacion(svc):
    """Si un paciente pide cambio de cita, no puede confirmarla hasta que Coordinación resuelva."""
    # Buscar una cita PROPOSED
    proposed = [ap for ap in svc.world.appts.values() if ap.status == "PROPOSED"]
    assert len(proposed) > 0, "Debe haber al menos una cita PROPOSED en el estado base"
    ap = proposed[0]

    # 1. Paciente solicita cambio
    req_id = svc.request_patient_change(
        pid=ap.pid,
        appt_id=ap.id,
        preferred_date=date(2027, 2, 10),
        preferred_slot="Mañana (08:00 - 11:00)",
        reason="Motivo personal"
    )
    assert svc.get_pending_requests_count() == 1
    assert ap.id in svc.get_pending_appt_ids_for_patient(ap.pid)

    # 2. Intentar confirmar debe lanzar ValueError
    with pytest.raises(ValueError):
        svc.confirm_appointment(ap.pid, ap.id)

    # 3. Coordinación rechaza la solicitud -> se desbloquea y llega aviso al paciente
    svc.reject_request(req_id, "Fuera de ventana médica")
    assert svc.get_pending_requests_count() == 0
    assert ap.id not in svc.get_pending_appt_ids_for_patient(ap.pid)
    assert "rechazada" in svc.patient_notices[ap.pid]


def test_bloqueo_seccion_detecta_colision_y_reprograma(svc):
    """Bloquear un recurso ocupado genera alerta en Coordinación y permite aplicar alternativa CP-SAT."""
    # Elegir una cita activa cualquiera para provocar colisión sobre su primer recurso
    ap_target = next(ap for ap in svc.world.appts.values() if ap.status != "CANCELLED" and len(ap.res) > 0)
    res_id = ap_target.res[0]
    service_name = svc.get_resource_services()[res_id]
    block_d = date.fromisoformat(fmt_date(ap_target.start))

    # 1. Responsable de sección bloquea esa franja
    outcome = svc.block_resource(
        service_name=service_name,
        res_id=res_id,
        block_date=block_d,
        start_hm=fmt_hm(ap_target.start),
        end_hm=fmt_hm(ap_target.end),
        reason="Avería técnica urgente"
    )
    assert outcome["has_collision"] is True
    req_id = outcome["req_id"]
    assert svc.get_pending_requests_count() == 1

    # 2. Coordinación evalúa el escenario con CP-SAT
    req_obj = next(r for r in svc.requests if r["id"] == req_id)
    res_sim = svc.evaluate_scenario(req_obj["scenario"])
    viable_alts = [a for a in res_sim.alternatives if a.feasible]
    assert len(viable_alts) > 0, "CP-SAT debería encontrar al menos una alternativa viable"

    # 3. Coordinación aplica la primera alternativa viable
    svc.apply_reprogramming(res_sim, viable_alts[0].key, source_request_id=req_id)
    assert svc.get_pending_requests_count() == 0
    assert len(svc.validate_schedule()) == 0


def test_persistencia_sqlite_entre_reinicios(tmp_path):
    """Comprueba que los cambios sobreviven al instanciar un nuevo servicio (simulando reinicio)."""
    shutil.copytree(os.path.join(ROOT, "data"), tmp_path / "data")
    shutil.copytree(os.path.join(ROOT, "studies"), tmp_path / "studies")

    svc1 = PlanBetterService(str(tmp_path))
    proposed = next(ap for ap in svc1.world.appts.values() if ap.status == "PROPOSED")
    svc1.confirm_appointment(proposed.pid, proposed.id)

    # Instanciar nuevo servicio apuntando al mismo directorio (carga desde SQLite)
    svc2 = PlanBetterService(str(tmp_path))
    assert svc2.world.appts[proposed.id].status == "CONFIRMED"
    assert any("Cita Confirmada" in log["Acción"] for log in svc2.audit_log)