"""Registro auditable de uso y control de limites diarios."""

from __future__ import annotations

import datetime as _dt
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional

from .config import SeniorConfig

try:
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover - Windows
    fcntl = None

try:
    import msvcrt  # type: ignore
except ImportError:  # pragma: no cover - Unix
    msvcrt = None


def _usage_path() -> Path:
    return Path.home() / ".senior" / "usage.json"


@contextmanager
def _usage_lock():
    lock_path = _usage_path().with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as fh:
        try:
            if msvcrt is not None:
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            elif fcntl is not None:
                fcntl.flock(fh, fcntl.LOCK_EX)
            yield
        finally:
            try:
                if msvcrt is not None:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(fh, fcntl.LOCK_UN)
            except OSError:
                pass


def _load_usage() -> dict[str, Any]:
    p = _usage_path()
    if not p.exists():
        return {"requests": []}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"requests": []}


def _save_usage(data: dict[str, Any]) -> None:
    p = _usage_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def count_today() -> int:
    """Cuenta cuantas requests se hicieron hoy."""
    today = _dt.date.today().isoformat()
    with _usage_lock():
        data = _load_usage()
        return sum(1 for r in data.get("requests", []) if r.get("date") == today)


def record_request(command: str, provider: str, model: str) -> None:
    """Registra una request en el log auditable."""
    with _usage_lock():
        data = _load_usage()
        now = _dt.datetime.now()
        data.setdefault("requests", []).append({
            "date": now.date().isoformat(),
            "timestamp": now.isoformat(),
            "command": command,
            "provider": provider,
            "model": model,
        })
        _save_usage(data)


def check_and_record_request(
    config: SeniorConfig, command: str, provider: str, model: str
) -> Optional[str]:
    """Reserva y registra una request de forma atomica.

    Retorna None si la request queda registrada, o un mensaje de error si el
    limite diario ya fue alcanzado.
    """
    max_per_day = config.cost.max_requests_per_day
    if max_per_day is None or max_per_day <= 0:
        record_request(command, provider, model)
        return None
    today = _dt.date.today().isoformat()
    with _usage_lock():
        data = _load_usage()
        today_count = sum(1 for r in data.get("requests", []) if r.get("date") == today)
        if today_count >= max_per_day:
            return (
                f"Limite diario alcanzado: {today_count}/{max_per_day} requests. "
                f"El limite se reinicia a medianoche."
            )
        now = _dt.datetime.now()
        data.setdefault("requests", []).append({
            "date": now.date().isoformat(),
            "timestamp": now.isoformat(),
            "command": command,
            "provider": provider,
            "model": model,
        })
        _save_usage(data)
    return None


def check_limit(config: SeniorConfig) -> Optional[str]:
    """
    Verifica si se excedio el limite diario.
    Retorna None si OK, o mensaje de error si se excedio.
    """
    max_per_day = config.cost.max_requests_per_day
    if max_per_day is None or max_per_day <= 0:
        return None
    today_count = count_today()
    if today_count >= max_per_day:
        return (
            f"Limite diario alcanzado: {today_count}/{max_per_day} requests. "
            f"El limite se reinicia a medianoche."
        )
    return None
