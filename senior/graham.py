"""Integracion read-only con el KB canonico de Graham via SSH."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from typing import Any, Optional

GRAHAM_HOST = "tato@192.168.1.89"
GRAHAM_KB_PATH = "~/proyectos/portfolio/Graham"
KB_QUERY_SCRIPT = "scripts/kb_query.py"
SSH_TIMEOUT = 60


@dataclass
class GrahamResult:
    """Resultado de una consulta al KB de Graham."""
    success: bool
    query: str = ""
    total_hits: int = 0
    truncado: bool = False
    resultados: list[dict[str, Any]] = field(default_factory=list)
    error: Optional[str] = None
    version: str = ""
    raw_json: Optional[dict[str, Any]] = None

    def format_for_prompt(self) -> str:
        """Formatea los resultados para incluir en el prompt del LLM."""
        if not self.success:
            return f"[Error consultando KB de Graham: {self.error}]"

        if self.total_hits == 0:
            return f"[KB de Graham: sin resultados para '{self.query}']"

        lines: list[str] = []
        lines.append(f"ANTECEDENTES DEL KB DE GRAHAM ({self.total_hits} hits, version {self.version}):")
        lines.append("")

        for r in self.resultados:
            archivo = r.get("archivo", "?")
            titulo = r.get("titulo", "") or archivo
            commit = r.get("commit", "")
            commit_fecha = r.get("commit_fecha", "")
            created = r.get("created", "")
            updated = r.get("updated", "")
            tags = r.get("tags", [])
            snippet = r.get("snippet", "")

            lines.append(f"### {titulo}")
            lines.append(f"- Archivo: {archivo}")
            if created:
                lines.append(f"- Creado: {created}")
            if updated:
                lines.append(f"- Actualizado: {updated}")
            if commit:
                lines.append(f"- Commit: {commit} ({commit_fecha})")
            if tags:
                lines.append(f"- Tags: {', '.join(tags)}")
            lines.append("")
            if snippet:
                lines.append(snippet[:2000])
                lines.append("")
            lines.append("---")
            lines.append("")

        if self.truncado:
            lines.append(f"[Resultados truncados. Total real: {self.total_hits} hits]")

        return "\n".join(lines)


def query_kb(
    tema: str,
    dirs: Optional[list[str]] = None,
    estrategia: bool = False,
    proyecto: bool = False,
    max_results: int = 10,
    max_chars: int = 3000,
    snippet: bool = True,
) -> GrahamResult:
    """
    Ejecuta kb_query.py query via SSH contra el KB canonico de Graham en .89.
    Read-only: nunca escribe, solo busca.
    """
    remote_cmd = [
        "cd", GRAHAM_KB_PATH, "&&",
        "python3", KB_QUERY_SCRIPT, "query", f"'{tema}'", "--json",
        "--max-results", str(max_results),
        "--max-chars", str(max_chars),
    ]

    if dirs:
        remote_cmd.extend(["--dir", ",".join(dirs)])
    if estrategia:
        remote_cmd.append("--estrategia")
    if proyecto:
        remote_cmd.append("--proyecto")
    if not snippet:
        remote_cmd.append("--no-snippet")

    ssh_args = [
        "ssh", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
        GRAHAM_HOST, " ".join(remote_cmd),
    ]

    try:
        result = subprocess.run(
            ssh_args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=SSH_TIMEOUT,
        )

        stdout = result.stdout.strip()
        stderr = result.stderr.strip()

        if result.returncode == 2:
            try:
                err_data = json.loads(stdout)
                return GrahamResult(
                    success=False,
                    query=tema,
                    error=err_data.get("error", {}).get("mensaje", stderr or "Error en kb_query"),
                )
            except json.JSONDecodeError:
                return GrahamResult(
                    success=False,
                    query=tema,
                    error=stderr or f"kb_query exit code 2: {stdout[:300]}",
                )

        if not stdout:
            return GrahamResult(
                success=False,
                query=tema,
                error=stderr or "Respuesta vacia de kb_query",
            )

        try:
            data = json.loads(stdout)
        except json.JSONDecodeError as exc:
            return GrahamResult(
                success=False,
                query=tema,
                error=f"JSON invalido: {exc}. Raw: {stdout[:300]}",
            )

        return GrahamResult(
            success=True,
            query=tema,
            total_hits=data.get("total_hits", 0),
            truncado=data.get("truncado", False),
            resultados=data.get("resultados", []),
            version=data.get("version", ""),
            raw_json=data,
        )

    except subprocess.TimeoutExpired:
        return GrahamResult(
            success=False,
            query=tema,
            error=f"SSH timeout ({SSH_TIMEOUT}s)",
        )
    except Exception as exc:
        return GrahamResult(
            success=False,
            query=tema,
            error=str(exc),
        )
