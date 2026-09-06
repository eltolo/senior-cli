"""Construccion de contexto automatico: git, archivos prioritarios y limites."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .config import SeniorConfig, DEFAULT_SENSITIVE_PATTERNS


# Orden de prioridad para archivos de contexto (spec)
PRIORITY_FILES: List[str] = [
    "README.md",
    "AGENTS.md",
    "CLAUDE.md",
    "OPENCODE.md",
    "CONTEXT.md",
]

PRIORITY_GLOBS: List[str] = [
    "docs/*.md",
    "tickets/*.md",
    "labs/*.md",
]

# Archivos y patrones excluidos por seguridad (fallback si no hay config)
SENSITIVE_PATTERNS: List[str] = list(DEFAULT_SENSITIVE_PATTERNS)


@dataclass
class FileEntry:
    """Representa un archivo detectado para contexto."""

    path: str
    chars: int
    truncated: bool
    content: str


@dataclass
class BuiltContext:
    """Resultado del builder de contexto."""

    project_name: str
    git_branch: str
    git_diff: str
    files: List[FileEntry] = field(default_factory=list)
    total_chars: int = 0
    total_tokens_approx: int = 0
    stack_hints: List[str] = field(default_factory=list)

    def render_summary(self) -> str:
        """Retorna un resumen legible del contexto construido."""
        lines: List[str] = []
        lines.append(f"Proyecto: {self.project_name}")
        lines.append(f"Rama Git: {self.git_branch}")
        lines.append(f"Archivos detectados: {len(self.files)}")
        lines.append(f"Total caracteres: {self.total_chars}")
        lines.append(f"Tokens aproximados: {self.total_tokens_approx}")
        if self.stack_hints:
            lines.append(f"Stack probable: {', '.join(self.stack_hints)}")
        if self.git_diff:
            lines.append(f"Git diff incluido: {len(self.git_diff)} chars")
        else:
            lines.append("Git diff: (no disponible o vacio)")
        return "\n".join(lines)

    def render_file_tree(self) -> str:
        """Retorna un arbol simple de los archivos detectados."""
        lines: List[str] = []
        for fe in self.files:
            tag = " [truncado]" if fe.truncated else ""
            lines.append(f"  {fe.path} ({fe.chars} chars{tag})")
        return "\n".join(lines) if lines else "  (sin archivos)"


class ContextBuilder:
    """Construye contexto automatico respetando limites estrictos."""

    def __init__(self, config: SeniorConfig, project_dir: Optional[Path] = None) -> None:
        self.config = config
        self.project_dir = project_dir or Path.cwd()

    # ------------------------------------------------------------------
    # API publica
    # ------------------------------------------------------------------

    def build(self, full_diff: bool = False) -> BuiltContext:
        """Construye el contexto completo respetando limites."""
        project_name = self._detect_project_name()
        git_branch = self._git_current_branch()
        git_diff = self._git_diff(full_history=full_diff) if self.config.context.include_git_diff else ""
        stack_hints = self._detect_stack()

        files = self._collect_files()

        # Aplicar limites estrictos (pasando el tamano del diff ya calculado)
        files = self._enforce_limits(files, len(git_diff))

        total_chars = sum(f.chars for f in files) + len(git_diff)
        total_tokens_approx = total_chars // 4  # aproximacion 4 chars ~= 1 token

        return BuiltContext(
            project_name=project_name,
            git_branch=git_branch,
            git_diff=git_diff,
            files=files,
            total_chars=total_chars,
            total_tokens_approx=total_tokens_approx,
            stack_hints=stack_hints,
        )

    def build_for_review(self, file_path: str) -> Tuple[BuiltContext, FileEntry]:
        """Construye contexto enfocado en un archivo especifico para `senior review`."""
        base_ctx = self.build()
        target = Path(file_path)
        if not target.is_absolute():
            target = self.project_dir / target

        if not target.exists():
            raise FileNotFoundError(f"Archivo no encontrado: {file_path}")

        rel = str(target.relative_to(self.project_dir)) if target.is_relative_to(self.project_dir) else str(target)
        if self._is_sensitive(rel):
            raise PermissionError(f"Archivo sensible excluido del contexto: {rel}")

        raw_content = target.read_text(encoding="utf-8", errors="replace")
        max_per = self.config.limits.max_chars_per_file
        truncated = len(raw_content) > max_per
        content = raw_content[:max_per] if truncated else raw_content

        entry = FileEntry(
            path=rel,
            chars=len(content),
            truncated=truncated,
            content=content,
        )
        return base_ctx, entry

    # ------------------------------------------------------------------
    # Deteccion de proyecto y git
    # ------------------------------------------------------------------

    def _detect_project_name(self) -> str:
        # Intentar desde git
        name = self._git_run(["rev-parse", "--show-toplevel"])
        if name:
            return Path(name.strip()).name
        # Fallback: nombre del directorio actual
        return self.project_dir.name

    def _git_current_branch(self) -> str:
        branch = self._git_run(["branch", "--show-current"])
        return branch.strip() if branch else "(desconocida)"

    def _git_diff(self, full_history: bool = False) -> str:
        # Diff de los cambios actuales (unstaged + staged) por defecto.
        # Si se pide full_history, agrega HEAD~1 como histórico opcional.
        diff = self._git_run(["diff", "HEAD~1"]) if full_history and self._git_has_commits() else ""
        if not diff:
            diff = self._git_run(["diff"])
        if not diff:
            diff = self._git_run(["diff", "--cached"])
        return self._filter_diff_sensitive(diff.strip())

    def _filter_diff_sensitive(self, diff: str) -> str:
        """Filtra secciones del diff que corresponden a archivos sensibles."""
        if not diff:
            return ""
        import re
        sections = re.split(r'(?=^diff --git )', diff, flags=re.MULTILINE)
        filtered: list[str] = []
        for section in sections:
            section = section.strip()
            if not section:
                continue
            # Extraer el path del archivo del diff
            match = re.match(r'^diff --git a/(.+?) b/(.+)$', section, re.MULTILINE)
            if match:
                filepath = match.group(2)
                if self._is_sensitive(filepath):
                    continue
            filtered.append(section)
        return "\n".join(filtered)

    def _git_modified_files(self) -> List[str]:
        out = self._git_run(["status", "--porcelain", "--untracked-files=no"])
        files: List[str] = []
        for line in out.splitlines():
            if not line.strip():
                continue
            # Formato: XY filename
            parts = line.strip().split(maxsplit=1)
            if len(parts) == 2:
                files.append(parts[1])
        return files

    def _git_run(self, args: List[str]) -> str:
        try:
            result = subprocess.run(
                ["git"] + args,
                cwd=str(self.project_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            if result.returncode != 0:
                return ""
            return result.stdout
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            return ""

    def _git_has_commits(self) -> bool:
        out = self._git_run(["rev-list", "-n", "1", "HEAD"])
        return bool(out.strip())

    # ------------------------------------------------------------------
    # Deteccion de stack
    # ------------------------------------------------------------------

    def _detect_stack(self) -> List[str]:
        hints: List[str] = []
        markers: Dict[str, List[str]] = {
            "Python": ["requirements.txt", "pyproject.toml", "setup.py", "Pipfile"],
            "Node.js": ["package.json", "node_modules"],
            "Rust": ["Cargo.toml"],
            "Go": ["go.mod"],
            "TypeScript": ["tsconfig.json"],
            "Docker": ["Dockerfile", "docker-compose.yml"],
        }
        for stack, files in markers.items():
            for f in files:
                if (self.project_dir / f).exists():
                    hints.append(stack)
                    break
        return hints

    # ------------------------------------------------------------------
    # Recoleccion de archivos prioritarios
    # ------------------------------------------------------------------

    def _is_sensitive(self, rel_path: str) -> bool:
        """Verifica si un archivo coincide con patrones sensibles."""
        import fnmatch
        patterns = self.config.security.sensitive_patterns
        name = Path(rel_path).name.lower()
        for pattern in patterns:
            if fnmatch.fnmatch(name, pattern.lower()) or fnmatch.fnmatch(rel_path.lower(), pattern.lower()):
                return True
        return False

    def _load_gitignore(self) -> List[str]:
        """Carga patrones del .gitignore del proyecto si existe."""
        gi_path = self.project_dir / ".gitignore"
        if not gi_path.exists():
            return []
        try:
            lines = gi_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        patterns: List[str] = []
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            patterns.append(line)
        return patterns

    def _is_gitignored(self, rel_path: str, patterns: List[str]) -> bool:
        """Verifica si un path coincide con patrones de .gitignore."""
        if not patterns:
            return False
        import fnmatch
        name = Path(rel_path).name.lower()
        rel = rel_path.lower().replace("\\", "/")
        for pattern in patterns:
            p = pattern.lower().replace("\\", "/")
            if fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, p):
                return True
            # Match directorios: pattern sin slash que coincide como prefix
            if not p.endswith("/") and "/" not in p:
                parts = rel.split("/")
                for part in parts:
                    if fnmatch.fnmatch(part, p):
                        return True
        return False

    def _collect_files(self) -> List[FileEntry]:
        """Recolecta archivos prioritarios y modificados segun config.
        Filtra archivos sensibles (.env, keys, secrets) y respeta .gitignore."""
        collected: List[FileEntry] = []
        seen: set[str] = set()

        max_per = self.config.limits.max_chars_per_file
        gitignore_patterns = self._load_gitignore()

        # 1) Archivos prioritarios por nombre
        for fname in PRIORITY_FILES:
            if fname == "README.md" and not self.config.context.include_readme:
                continue
            candidate = self.project_dir / fname
            if candidate.exists() and candidate.is_file():
                rel = str(candidate.relative_to(self.project_dir))
                if self._is_sensitive(rel):
                    continue
                if self._is_gitignored(rel, gitignore_patterns):
                    continue
                if rel not in seen:
                    entry = self._read_file_entry(candidate, rel, max_per)
                    collected.append(entry)
                    seen.add(rel)

        # 2) Glob patterns prioritarios
        import fnmatch

        for pattern in PRIORITY_GLOBS:
            for p in self.project_dir.glob(pattern):
                if p.is_file() and p.suffix == ".md":
                    rel = str(p.relative_to(self.project_dir))
                    if rel == "README.md" and not self.config.context.include_readme:
                        continue
                    if self._is_sensitive(rel):
                        continue
                    if self._is_gitignored(rel, gitignore_patterns):
                        continue
                    if rel not in seen:
                        entry = self._read_file_entry(p, rel, max_per)
                        collected.append(entry)
                        seen.add(rel)

        # 3) Archivos modificados por git
        if self.config.context.include_modified_files:
            for modpath in self._git_modified_files():
                candidate = self.project_dir / modpath
                if candidate.exists() and candidate.is_file():
                    rel = str(candidate.relative_to(self.project_dir))
                    if rel == "README.md" and not self.config.context.include_readme:
                        continue
                    if self._is_sensitive(rel):
                        continue
                    if rel not in seen:
                        entry = self._read_file_entry(candidate, rel, max_per)
                        collected.append(entry)
                        seen.add(rel)

        return collected

    def _read_file_entry(self, path: Path, rel_path: str, max_chars: int) -> FileEntry:
        """Lee un archivo y lo trunca si excede max_chars_per_file."""
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            content = ""
        truncated = len(content) > max_chars
        if truncated:
            content = content[:max_chars]
        return FileEntry(
            path=rel_path,
            chars=len(content),
            truncated=truncated,
            content=content,
        )

    # ------------------------------------------------------------------
    # Aplicacion estricta de limites
    # ------------------------------------------------------------------

    def _enforce_limits(self, files: List[FileEntry], git_diff_size: int = 0) -> List[FileEntry]:
        """
        Aplica limites estrictos:
        - max_files: numero maximo de archivos
        - max_total_chars: limite global de caracteres (incluyendo git diff)
        Trunca archivos si es necesario para no exceder max_total_chars.
        """
        max_files = self.config.limits.max_files
        max_total = self.config.limits.max_total_chars

        budget = max_total - git_diff_size
        if budget < 0:
            budget = 0

        result: List[FileEntry] = []
        accumulated = 0

        for fe in files:
            if len(result) >= max_files:
                break

            remaining = budget - accumulated
            if remaining <= 0:
                # No hay mas presupuesto - truncar a vacio
                result.append(FileEntry(
                    path=fe.path,
                    chars=0,
                    truncated=True,
                    content="",
                ))
                continue

            if fe.chars <= remaining:
                result.append(fe)
                accumulated += fe.chars
            else:
                # Truncar contenido para entrar en el presupuesto
                truncated_content = fe.content[:remaining]
                result.append(FileEntry(
                    path=fe.path,
                    chars=len(truncated_content),
                    truncated=True,
                    content=truncated_content,
                ))
                accumulated += len(truncated_content)

        return result
