"""Persistencia en SQLite para el estado de World, solicitudes, bloqueos y auditoría."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Tuple

from .incidents import prepare_base
from .models import Appointment
from .planner import plan_all
from .timeutil import fmt_date, fmt_hm
from .world import World, load_world


def _db_path(root: str) -> str:
    out_dir = os.path.join(root, "output")
    os.makedirs(out_dir, exist_ok=True)
    return os.path.join(out_dir, "planbetter_state.db")


def init_db(root: str) -> None:
    """Crea las tablas SQLite si no existen."""
    with sqlite3.connect(_db_path(root)) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta_state (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS appointments (
                id TEXT PRIMARY KEY,
                pid TEXT NOT NULL,
                study TEXT NOT NULL,
                visit TEXT NOT NULL,
                act TEXT NOT NULL,
                start_min INTEGER NOT NULL,
                end_min INTEGER NOT NULL,
                res_json TEXT NOT NULL,
                status TEXT NOT NULL,
                note TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS resource_blocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rid TEXT NOT NULL,
                day INTEGER NOT NULL,
                start_min INTEGER NOT NULL,
                end_min INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY,
                tipo TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                pid TEXT,
                appt_id TEXT,
                preferencia_paciente TEXT,
                detalle TEXT NOT NULL,
                scenario_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha_hora TEXT NOT NULL,
                rol TEXT NOT NULL,
                usuario TEXT NOT NULL,
                accion TEXT NOT NULL,
                detalle TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS patient_notices (
                pid TEXT PRIMARY KEY,
                message TEXT NOT NULL
            );
            
            CREATE TABLE IF NOT EXISTS participant_attrs (
                pid TEXT PRIMARY KEY,
                accepta_tau TEXT NOT NULL,
                elegible_tau TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clinical_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                row_json TEXT NOT NULL
            );
            
            """
        )


def save_state(
    root: str,
    w: World,
    requests: List[dict],
    audit_log: List[dict],
    patient_notices: Dict[str, str],
) -> None:
    """Guarda de forma atómica todo el estado actual en SQLite."""
    init_db(root)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Serializar estado auxiliar de World (avail, report_extra, closures, _next_id)
    meta_payload = {
        "next_id": w._next_id,
        "closures": {str(k): v for k, v in w.closures.items()},
        "report_extra": {f"{k[0]}|{k[1]}|{k[2]}": v for k, v in w.report_extra.items()},
        "avail": {
            pid: {str(wd): intervals for wd, intervals in wd_map.items()}
            for pid, wd_map in w.avail.items()
        },
    }

    with sqlite3.connect(_db_path(root)) as conn:
        cur = conn.cursor()

        # 1. Meta state
        cur.execute(
            "INSERT OR REPLACE INTO meta_state (key, value_json, updated_at) VALUES (?, ?, ?)",
            ("world_meta", json.dumps(meta_payload), now_str),
        )

        # 2. Citas
        cur.execute("DELETE FROM appointments")
        cur.executemany(
            """
            INSERT INTO appointments (id, pid, study, visit, act, start_min, end_min, res_json, status, note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    ap.id,
                    ap.pid,
                    ap.study,
                    ap.visit,
                    ap.act,
                    ap.start,
                    ap.end,
                    json.dumps(list(ap.res)),
                    ap.status,
                    ap.note,
                )
                for ap in w.appts.values()
            ],
        )

        # 3. Bloqueos de calendario
        cur.execute("DELETE FROM resource_blocks")
        blocks_rows = []
        for rid, day_map in w.cal.blocks.items():
            for day, intervals in day_map.items():
                for s, e in intervals:
                    blocks_rows.append((rid, day, s, e))
        cur.executemany(
            "INSERT INTO resource_blocks (rid, day, start_min, end_min) VALUES (?, ?, ?, ?)",
            blocks_rows,
        )

        # 4. Solicitudes y colisiones
        cur.execute("DELETE FROM requests")
        cur.executemany(
            """
            INSERT INTO requests (id, tipo, status, created_at, pid, appt_id, preferencia_paciente, detalle, scenario_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["id"],
                    r["tipo"],
                    r["status"],
                    r["created_at"],
                    r.get("pid"),
                    r.get("appt_id"),
                    r.get("preferencia_paciente"),
                    r["detalle"],
                    json.dumps(r["scenario"]),
                )
                for r in requests
            ],
        )

        # 5. Log de auditoría (se guarda en orden cronológico ascendente y se lee descendente)
        cur.execute("DELETE FROM audit_log")
        cur.executemany(
            "INSERT INTO audit_log (fecha_hora, rol, usuario, accion, detalle) VALUES (?, ?, ?, ?, ?)",
            [
                (item["Fecha/Hora"], item["Rol"], item["Usuario"], item["Acción"], item["Detalle"])
                for item in reversed(audit_log)
            ],
        )

        # 6. Avisos a pacientes
        cur.execute("DELETE FROM patient_notices")
        cur.executemany(
            "INSERT INTO patient_notices (pid, message) VALUES (?, ?)",
            list(patient_notices.items()),
        )

        # 7. Participantes y guardados clínicos
        cur.execute("DELETE FROM participant_attrs")
        for pid, p_obj in w.participants.items():
            cur.execute(
                "INSERT INTO participant_attrs (pid, accepta_tau, elegible_tau) VALUES (?, ?, ?)",
                (pid, p_obj.attrs.get("accepta_tau", "NO"), p_obj.attrs.get("elegible_tau", "NO")),
            )
        cur.execute("DELETE FROM clinical_records")
        for row in w.clinical:
            cur.execute("INSERT INTO clinical_records (row_json) VALUES (?)", (json.dumps(row, ensure_ascii=False),))

        conn.commit()


def reset_to_baseline(
    root: str, only_neuro_ruta: bool = True
) -> Tuple[World, List[dict], List[dict], Dict[str, str]]:
    """Recarga los CSV/YAML originales. Si only_neuro_ruta=True, deja solo NEURO-RUTA-02 (0 violaciones)."""
    w_raw = load_world(root)

    if only_neuro_ruta:
        kept_pids = {
            pid for pid, p_obj in w_raw.participants.items() if p_obj.study == "NEURO-RUTA-02"
        }
        for pid in list(w_raw.participants.keys()):
            if pid not in kept_pids:
                w_raw.participants.pop(pid, None)
                w_raw.avail.pop(pid, None)
                for ap_id in [a.id for a in w_raw.appts.values() if a.pid == pid]:
                    w_raw.remove(ap_id)
        w_raw.clinical = [r for r in w_raw.clinical if r.get("participant_id") in kept_pids]
        mode_desc = f"Solo NEURO-RUTA-02 ({len(kept_pids)} participantes)"
    else:
        mode_desc = f"Todos los estudios ({len(w_raw.participants)} participantes)"

    plan_all(w_raw, strategy="compact", d0_order="pref")
    w = prepare_base(w_raw)

    requests: List[dict] = []
    audit_log: List[dict] = [
        {
            "Fecha/Hora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "Rol": "Sistema",
            "Usuario": "SQLite Storage",
            "Acción": "Inicialización / Reset Baseline",
            "Detalle": f"Planificación base cargada ({mode_desc}) y guardada en disco.",
        }
    ]
    patient_notices: Dict[str, str] = {}

    save_state(root, w, requests, audit_log, patient_notices)
    return w, requests, audit_log, patient_notices


def load_or_init_state(root: str) -> Tuple[World, List[dict], List[dict], Dict[str, str]]:
    """Carga el estado persistido en SQLite si existe; si no, inicializa desde baseline."""
    db_file = _db_path(root)
    if not os.path.exists(db_file):
        return reset_to_baseline(root)

    init_db(root)
    with sqlite3.connect(db_file) as conn:
        cur = conn.cursor()
        row_meta = cur.execute("SELECT value_json FROM meta_state WHERE key = 'world_meta'").fetchone()
        if not row_meta:
            return reset_to_baseline(root)

        # Cargar estructura base (protocolos, recursos, disponibilidad base del calendario)
        w = load_world(root)
        # Limpiar las citas iniciales de CSV para restaurar exactamente las persistidas en SQLite
        for ap_id in list(w.appts.keys()):
            w.remove(ap_id)
        w.cal.blocks.clear()

        meta = json.loads(row_meta[0])
        w._next_id = int(meta.get("next_id", 1))
        w.closures = {int(k): v for k, v in meta.get("closures", {}).items()}
        w.report_extra = {
            tuple(k.split("|")): int(v) for k, v in meta.get("report_extra", {}).items()
        }
        w.avail = {
            pid: {int(wd): [tuple(iv) for iv in intervals] for wd, intervals in wd_map.items()}
            for pid, wd_map in meta.get("avail", {}).items()
        }

        # Restaurar bloqueos de recursos
        for rid, day, s, e in cur.execute("SELECT rid, day, start_min, end_min FROM resource_blocks"):
            w.cal.add_block(rid, s, e)

        # Restaurar citas y reservarlas en el calendario
        for row in cur.execute(
            "SELECT id, pid, study, visit, act, start_min, end_min, res_json, status, note FROM appointments"
        ):
            ap = Appointment(
                id=row[0],
                pid=row[1],
                study=row[2],
                visit=row[3],
                act=row[4],
                start=int(row[5]),
                end=int(row[6]),
                res=tuple(json.loads(row[7])),
                status=row[8],
                note=row[9],
            )
            w.book(ap)

        # Restaurar solicitudes
        requests: List[dict] = []
        for row in cur.execute(
            "SELECT id, tipo, status, created_at, pid, appt_id, preferencia_paciente, detalle, scenario_json FROM requests"
        ):
            requests.append(
                {
                    "id": row[0],
                    "tipo": row[1],
                    "status": row[2],
                    "created_at": row[3],
                    "pid": row[4],
                    "appt_id": row[5],
                    "preferencia_paciente": row[6],
                    "detalle": row[7],
                    "scenario": json.loads(row[8]),
                }
            )

        # Restaurar log de auditoría
        audit_log: List[dict] = []
        for row in cur.execute(
            "SELECT fecha_hora, rol, usuario, accion, detalle FROM audit_log ORDER BY id DESC"
        ):
            audit_log.append(
                {
                    "Fecha/Hora": row[0],
                    "Rol": row[1],
                    "Usuario": row[2],
                    "Acción": row[3],
                    "Detalle": row[4],
                }
            )

        # Restaurar avisos de pacientes
        patient_notices: Dict[str, str] = {
            row[0]: row[1] for row in cur.execute("SELECT pid, message FROM patient_notices")
        }

        # Restaurar cambios clínicos
        for pid, acc, elg in cur.execute("SELECT pid, accepta_tau, elegible_tau FROM participant_attrs"):
            if pid in w.participants:
                w.participants[pid].attrs["accepta_tau"] = acc
                w.participants[pid].attrs["elegible_tau"] = elg
        clin_rows = [json.loads(r[0]) for r in cur.execute("SELECT row_json FROM clinical_records ORDER BY id ASC")]
        if clin_rows:
            w.clinical = clin_rows

    return w, requests, audit_log, patient_notices