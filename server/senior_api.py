#!/usr/bin/env python3
"""
senior_api.py — Endpoint HTTP para SENIOR (consultor experto formal).

Expone el CLI de senior (ask/quant/review/context/graham) como un servicio
HTTP asincrónico con jobs + polling, pensado para consultas que pueden tardar
minutos (LLM reasoner). Los clientes (opencode/pi desde LAN/Windows) hacen
POST y reciben un job_id (202), luego hacen GET /status/{job_id} hasta que
el job termina.

NO importa internals de senior.main: spawnea el binario canónico del venv
(~/.senior venv) como subproceso con --json. Asi el server solo necesita
fastapi+uvicorn y queda desacoplado del runtime de senior.

Ejecutar:
    <venv>/bin/uvicorn senior_api:app --host 0.0.0.0 --port 8787
Requiere el paquete senior instalado en el venv de la misma maquina.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import urllib.request
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ConfigDict

app = FastAPI(title="SENIOR API", version="1.0.0", docs_url="/swagger")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

def _resolve_senior_bin() -> str:
    env_bin = os.environ.get("SENIOR_BIN")
    if env_bin and Path(env_bin).exists():
        return env_bin

    candidates = [
        Path(__file__).resolve().parents[1] / ".venv" / "bin" / "senior",
        Path("S:/agentes/senior_cli/senior_cli/.venv/bin/senior"),
        Path.home() / "shared" / "agentes" / "senior_cli" / "senior_cli" / ".venv" / "bin" / "senior",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return str(candidates[0])


# Binario canonico de senior. Sobrescribible con SENIOR_BIN env.
SENIOR_BIN = _resolve_senior_bin()
GRAHAM_API_BASE = os.environ.get("GRAHAM_API_BASE", "http://192.168.1.89:8788")

# Limite de consultas concurrentes (cada una es un subproceso LLM).
MAX_CONCURRENT = int(os.environ.get("SENIOR_MAX_CONCURRENT", "2"))
TIMEOUT_S = int(os.environ.get("SENIOR_TIMEOUT_S", "900"))  # 15 min default
REMOTE_POLL_INTERVAL = float(os.environ.get("SENIOR_REMOTE_POLL_INTERVAL", "1.5"))

_jobs: dict[str, dict] = {}
_semaphore = threading.Semaphore(MAX_CONCURRENT)
_lock = threading.Lock()


class ConsultaIn(BaseModel):
    question: str = Field(..., description="Pregunta o consulta.")
    subcommand: str = Field("ask", description="ask | quant | review | doc")
    provider: str | None = None
    project: str | None = None
    session: str | None = None
    user: str | None = None
    graham_context: str | None = None
    project_dir: str | None = None
    save: bool = True
    file_path: str | None = None  # solo para review


class JobOut(BaseModel):
    job_id: str
    status: str
    location: str


class A2AIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    version: str = "a2a-1"
    message_id: str = Field(..., alias="id")
    from_agent: str = Field(..., alias="from")
    to_agent: str = Field(..., alias="to")
    intent: str = Field(..., description="consult | request_review | queue | notify | ack")
    priority: str = "normal"
    reply_to: str | None = None
    correlation_id: str | None = None
    timestamp: str | None = None
    deadline: str | None = None
    payload: dict = Field(default_factory=dict)
    attachments: list[dict] = Field(default_factory=list)


def _request_json(method: str, url: str, payload: dict | None = None, timeout: int = 15) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _build_cmd(payload: ConsultaIn) -> list[str]:
    """Construye el comando del CLI. Para review, 'question' se usa como path."""
    sub = payload.subcommand
    if sub in ("ask", "quant", "doc"):
        cmd = [SENIOR_BIN, sub, payload.question]
    elif sub == "review":
        target = payload.file_path or payload.question
        cmd = [SENIOR_BIN, "review", target]
    else:
        raise ValueError(f"subcommand no soportado: {sub}")

    if payload.provider:
        cmd += ["--provider", payload.provider]
    if payload.project:
        cmd += ["--project", payload.project]
    if payload.session:
        cmd += ["--session", payload.session]
    if payload.user:
        cmd += ["--user", payload.user]
    if payload.graham_context:
        cmd += ["--graham-context", payload.graham_context]
    if payload.project_dir:
        cmd += ["--project-dir", payload.project_dir]
    cmd += ["--json"]
    if not payload.save:
        cmd += ["--no-save"]
    return cmd


def _enqueue_job(job_id: str, cmd: list[str], extra: dict | None = None) -> JobOut:
    with _lock:
        _jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "cmd": " ".join(cmd),
            "created_at": time.time(),
        }
        if extra:
            _jobs[job_id].update(extra)
    threading.Thread(target=_run_job, args=(job_id, cmd), daemon=True).start()
    return JobOut(job_id=job_id, status="queued", location=f"/status/{job_id}")


def _enqueue_graham_job(job_id: str, envelope: A2AIn) -> JobOut:
    with _lock:
        _jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "cmd": f"POST {GRAHAM_API_BASE.rstrip('/')} /a2a",
            "created_at": time.time(),
            "a2a": envelope.model_dump(by_alias=True),
        }
    threading.Thread(target=_run_graham_job, args=(job_id, envelope), daemon=True).start()
    return JobOut(job_id=job_id, status="queued", location=f"/status/{job_id}")


def _run_job(job_id: str, cmd: list[str]) -> None:
    try:
        _semaphore.acquire()
        with _lock:
            _jobs[job_id]["status"] = "running"
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PAGER": "cat"},
        )
        stdout = proc.stdout or ""
        try:
            parsed = json.loads(stdout)
        except Exception:
            parsed = {
                "success": False,
                "error": (
                    f"JSON parse failed. stdout: {stdout[:400]} "
                    f"| stderr: {(proc.stderr or '')[:300]}"
                ),
            }
        with _lock:
            _jobs[job_id].update({"status": "done", "result": parsed})
    except subprocess.TimeoutExpired:
        with _lock:
            _jobs[job_id].update(
                {"status": "error", "result": {"success": False, "error": f"Timeout tras {TIMEOUT_S}s"}}
            )
    except Exception as e:  # noqa: BLE001
        with _lock:
            _jobs[job_id].update(
                {"status": "error", "result": {"success": False, "error": str(e)}}
            )
    finally:
        _semaphore.release()
        # Retener jobs terminados un rato para que el cliente pueda leerlos.
        _jobs[job_id]["finished_at"] = time.time()


def _run_graham_job(job_id: str, envelope: A2AIn) -> None:
    try:
        _semaphore.acquire()
        with _lock:
            _jobs[job_id]["status"] = "running"
        remote = _request_json(
            "POST",
            GRAHAM_API_BASE.rstrip("/") + "/a2a",
            envelope.model_dump(by_alias=True),
            timeout=TIMEOUT_S,
        )
        remote_job_id = remote["job_id"]
        final = None
        deadline = time.time() + TIMEOUT_S
        while time.time() < deadline:
            final = _request_json(
                "GET",
                GRAHAM_API_BASE.rstrip("/") + f"/status/{remote_job_id}",
                timeout=TIMEOUT_S,
            )
            if final.get("status") in {"done", "error"}:
                break
            time.sleep(REMOTE_POLL_INTERVAL)
        if not final:
            raise TimeoutError(f"Timeout esperando job remoto {remote_job_id}")
        if final.get("status") == "error":
            with _lock:
                _jobs[job_id].update({"status": "error", "result": final})
        else:
            with _lock:
                _jobs[job_id].update({"status": "done", "result": final.get("result", final)})
    except Exception as e:  # noqa: BLE001
        with _lock:
            _jobs[job_id].update({"status": "error", "result": {"success": False, "error": str(e)}})
    finally:
        _semaphore.release()
        _jobs[job_id]["finished_at"] = time.time()


@app.post("/consulta")
async def crear_consulta(payload: ConsultaIn) -> JobOut:
    if payload.subcommand not in ("ask", "quant", "review", "doc"):
        raise HTTPException(status_code=400, detail="subcommand invalido")
    if not payload.question and payload.subcommand != "review":
        raise HTTPException(status_code=400, detail="question requerido")

    try:
        cmd = _build_cmd(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    job_id = uuid.uuid4().hex
    return _enqueue_job(job_id, cmd)


@app.post("/a2a")
async def crear_a2a(payload: A2AIn) -> JobOut:
    intent = payload.intent.lower().strip()
    if payload.to_agent.lower().strip() == "graham":
        job_id = uuid.uuid4().hex
        return _enqueue_graham_job(job_id, payload)

    if intent == "notify":
        job_id = uuid.uuid4().hex
        cmd = [SENIOR_BIN, "ask", payload.payload.get("question", payload.payload.get("summary", "")), "--json", "--no-save"]
        return _enqueue_job(job_id, cmd, extra={"a2a": payload.model_dump(by_alias=True)})

    subcommand_map = {
        "consult": "ask",
        "ask": "ask",
        "request_review": "review",
        "review": "review",
        "queue": "ask",
        "handoff": "ask",
        "ack": "ask",
    }
    sub = subcommand_map.get(intent)
    if not sub:
        raise HTTPException(status_code=400, detail=f"intent no soportado: {payload.intent}")

    consulta = ConsultaIn(
        question=payload.payload.get("question") or payload.payload.get("prompt") or payload.payload.get("summary") or "",
        subcommand=sub,
        provider=payload.payload.get("provider"),
        project=payload.payload.get("project"),
        session=payload.payload.get("session"),
        user=payload.payload.get("user", payload.from_agent),
        graham_context=payload.payload.get("graham_context"),
        project_dir=payload.payload.get("project_dir"),
        save=bool(payload.payload.get("save", False)),
        file_path=payload.payload.get("file_path"),
    )
    if consulta.subcommand != "review" and not consulta.question:
        raise HTTPException(status_code=400, detail="A2A payload requiere question/prompt/summary")

    cmd = _build_cmd(consulta)
    job_id = uuid.uuid4().hex
    return _enqueue_job(job_id, cmd, extra={"a2a": payload.model_dump(by_alias=True)})


@app.get("/status/{job_id}")
async def status_job(job_id: str) -> dict:
    with _lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job no encontrado")
        resp = {
            "job_id": job["job_id"],
            "status": job["status"],
            "created_at": job["created_at"],
        }
        if job.get("a2a"):
            resp["a2a"] = job.get("a2a")
        if job["status"] == "done":
            resp["result"] = job.get("result")
        elif job["status"] == "error":
            resp["error"] = job.get("result", {}).get("error")
        return resp


@app.get("/docs", include_in_schema=False)
async def docs() -> dict:
    return {
        "servicio": "SENIOR API — Consultor experto formal del ecosistema Tolosa",
        "version": "1.1.0",
        "que_hace": (
            "Expone a SENIOR (DeepSeek Reasoner/OpenAI/Anthropic/gateway con contexto "
            "automatico del proyecto + KB de Graham + historial multi-turno) como un "
            "servicio HTTP async con jobs + polling."
        ),
        "endpoints": {
            "GET /docs": "Este documento (resumen del servicio).",
            "GET /swagger": "(interactivo) Swagger UI de FastAPI — proba las consultas.",
            "GET /redoc": "ReDoc (documentacion interactiva alternativa).",
            "POST /consulta": (
                "Crea una consulta. Body: {\"subcommand\":\"ask|quant|review|doc\","
                "\"question\":\"...\",\"project\":null,\"session\":null,\"user\":null,"
                "\"provider\":null,\"graham_context\":null,\"project_dir\":null,"
                "\"file_path\":null,\"save\":true}. "
                "Responde 202 con job_id."
            ),
            "GET /status/{job_id}": "Polling del job: queued | running | done | error.",
            "GET /health": "Liveness + carga actual (running/queued).",
        },
        "flujo_de_uso": [
            "1. POST /consulta  ->  obtienes {job_id}",
            "2. GET /status/{job_id}  ->  hasta que status==\"done\"",
            "3. Lee el resultado en result.response (o result.error).",
        ],
        "campos_por_subcommand": {
            "ask": "Consulta general. question obligatorio.",
            "quant": "Trading cuantitativo (BYMA/Merval). question obligatorio.",
            "review": "Critica de un archivo del host. Usar file_path (ruta en .89).",
            "doc": "Genera/mejora documentacion. question obligatorio.",
        },
        "jobs_recientes": (
            "Los jobs terminados se retienen en memoria (mas recientes primero) para consulta "
            "y luego se descartan. No hay persistencia de jobs tras reinicio del servicio."
        ),
        "notas": [
            "Cada consulta tarda de segundos a minutos (LLM reasoner): usar polling, no conexiones bloqueantes.",
            "Timeout por job: {}s (env SENIOR_TIMEOUT_S, default 900).".format(TIMEOUT_S),
            "Max concurrentes: {} (env SENIOR_MAX_CONCURRENT, default 2).".format(MAX_CONCURRENT),
            "Provider default del CLI: 'gateway' (senior-auto, auto-router por complejidad). Fallback: openai.",
            "Rutas del gateway senior-auto: SIMPLE=qwen3-8b-ollama, MEDIUM=kimi-k3, COMPLEX=minimax-m3/qwen3-14b-ollama. En prompts largos el router puede tardar MAS del timeout; para prompts <= 500 chars responde rapido.",
            "A2A to_agent=graham reenvia el sobre a GRAHAM_API_BASE para consulta bibliotecaria remota.",
            "IMPORT: review toma file_path en el filesystem de la MAQUINA .89 (Tato-Ryzen), no paths de Windows.",
            "Ejemplo curl: curl -X POST http://192.168.1.20:8787/consulta -H 'Content-Type: application/json' -d '{\"question\":\"...\",\"subcommand\":\"ask\"}'",
            "Documentacion OpenAPI autogenerada en /openapi.json.",
        ],
        "changelog": {
            "1.1.0": [
                "GET /docs agrega campo jobs_recientes y notas expandidas.",
                "Se explicita que review usa paths de .89 y que el gateway senior-auto puede tardar con prompts largos.",
                "LITELLM_MASTER_KEY cargada desde .env del senior_cli (agregada 2026-09-02).",
            ],
            "1.1.1": [
                "A2A reconoce to_agent=graham y reenvia el sobre al Graham API.",
                "Se agrega GRAHAM_API_BASE y el relay remoto por polling.",
            ],
        },
    }


@app.get("/health")
async def health() -> dict:
    ok = os.path.exists(SENIOR_BIN)
    with _lock:
        active = sum(1 for j in _jobs.values() if j["status"] == "running")
        queued = sum(1 for j in _jobs.values() if j["status"] == "queued")
    return {
        "status": "ok" if ok else "degraded",
        "senior_bin": SENIOR_BIN,
        "senior_bin_exists": ok,
        "running": active,
        "queued": queued,
        "max_concurrent": MAX_CONCURRENT,
    }
