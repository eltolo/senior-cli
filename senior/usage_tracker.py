"""Registro auditable de uso y control de limites diarios."""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Optional

from .config import SeniorConfig


def _usage_path() -> Path:
    return Path.home() / ".senior" / "usage.json"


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
    data = _load_usage()
    return sum(1 for r in data.get("requests", []) if r.get("date") == today)


def record_request(command: str, provider: str, model: str) -> None:
    """Registra una request en el log auditable."""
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
