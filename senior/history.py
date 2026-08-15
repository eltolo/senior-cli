"""Gestion de historial de chat con jerarquia proyecto > sesion > mensajes.

Usa SQLite para persistencia relacional y aislamiento de contexto.
"""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


# Numero maximo de mensajes historicos a inyectar en el contexto
MAX_HISTORY_MESSAGES = 10


@dataclass
class ChatMessage:
    """Un mensaje individual en el historial."""

    id: int
    session_id: int
    role: str  # "system", "user", "assistant"
    content: str
    created_at: str


@dataclass
class ChatSession:
    """Una sesion de conversacion dentro de un proyecto."""

    id: int
    project_id: int
    session_name: str
    created_at: str


@dataclass
class ChatProject:
    """Un proyecto que agrupa conversaciones."""

    id: int
    project_name: str
    description: str
    created_at: str


class ChatHistory:
    """Gestor de historial de chat con SQLite."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        if db_path is None:
            db_path = Path.cwd() / ".senior" / "chat_history.db"
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    # ------------------------------------------------------------------
    # Inicializacion
    # ------------------------------------------------------------------

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_name TEXT UNIQUE NOT NULL,
                    description TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    session_name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (project_id) REFERENCES projects(id),
                    UNIQUE (project_id, session_name)
                );

                CREATE TABLE IF NOT EXISTS mensajes_chat (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id)
                );

                CREATE INDEX IF NOT EXISTS idx_session_msgs
                    ON mensajes_chat(session_id, id DESC);
            """)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    # ------------------------------------------------------------------
    # Proyectos
    # ------------------------------------------------------------------

    def get_or_create_project(
        self, project_name: str, description: str = ""
    ) -> ChatProject:
        """Crea o recupera un proyecto por nombre."""
        now = _dt.datetime.now().isoformat()
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE project_name = ?", (project_name,)
            ).fetchone()
            if row:
                return ChatProject(
                    id=row["id"],
                    project_name=row["project_name"],
                    description=row["description"],
                    created_at=row["created_at"],
                )
            cursor = conn.execute(
                "INSERT INTO projects (project_name, description, created_at) VALUES (?, ?, ?)",
                (project_name, description, now),
            )
            return ChatProject(
                id=cursor.lastrowid,
                project_name=project_name,
                description=description,
                created_at=now,
            )

    # ------------------------------------------------------------------
    # Sesiones
    # ------------------------------------------------------------------

    def get_or_create_session(
        self, project_id: int, session_name: str
    ) -> ChatSession:
        """Crea o recupera una sesion dentro de un proyecto."""
        now = _dt.datetime.now().isoformat()
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE project_id = ? AND session_name = ?",
                (project_id, session_name),
            ).fetchone()
            if row:
                return ChatSession(
                    id=row["id"],
                    project_id=row["project_id"],
                    session_name=row["session_name"],
                    created_at=row["created_at"],
                )
            cursor = conn.execute(
                "INSERT INTO sessions (project_id, session_name, created_at) VALUES (?, ?, ?)",
                (project_id, session_name, now),
            )
            return ChatSession(
                id=cursor.lastrowid,
                project_id=project_id,
                session_name=session_name,
                created_at=now,
            )

    # ------------------------------------------------------------------
    # Mensajes
    # ------------------------------------------------------------------

    def add_message(self, session_id: int, role: str, content: str) -> ChatMessage:
        """Agrega un mensaje al historial de la sesion."""
        now = _dt.datetime.now().isoformat()
        with self._conn() as conn:
            cursor = conn.execute(
                "INSERT INTO mensajes_chat (session_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?)",
                (session_id, role, content, now),
            )
            return ChatMessage(
                id=cursor.lastrowid,
                session_id=session_id,
                role=role,
                content=content,
                created_at=now,
            )

    def get_recent_messages(
        self, session_id: int, limit: int = MAX_HISTORY_MESSAGES
    ) -> List[ChatMessage]:
        """
        Recupera los ultimos N mensajes de una sesion.
        Ordenados de mas antiguo a mas reciente para inyectar en el LLM.
        """
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM mensajes_chat WHERE session_id = ? "
                "ORDER BY id DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
            # Invertir para orden cronologico
            messages = [
                ChatMessage(
                    id=row["id"],
                    session_id=row["session_id"],
                    role=row["role"],
                    content=row["content"],
                    created_at=row["created_at"],
                )
                for row in reversed(rows)
            ]
            return messages

    # ------------------------------------------------------------------
    # API de alto nivel
    # ------------------------------------------------------------------

    def resolve_session(
        self,
        project_name: str,
        session_name: str,
        project_description: str = "",
    ) -> tuple[ChatProject, ChatSession]:
        """Resuelve proyecto y sesion, creandolos si no existen."""
        project = self.get_or_create_project(project_name, project_description)
        session = self.get_or_create_session(project.id, session_name)
        return project, session

    def build_history_messages(
        self,
        session_id: int,
        limit: int = MAX_HISTORY_MESSAGES,
    ) -> List[Dict[str, str]]:
        """
        Retorna los ultimos N mensajes en formato OpenAI/Anthropic:
        [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]
        """
        msgs = self.get_recent_messages(session_id, limit)
        return [{"role": m.role, "content": m.content} for m in msgs]

    def save_turn(
        self,
        session_id: int,
        user_content: str,
        assistant_content: str,
    ) -> None:
        """Guarda un turno completo (user + assistant) en el historial."""
        self.add_message(session_id, "user", user_content)
        self.add_message(session_id, "assistant", assistant_content)

    # ------------------------------------------------------------------
    # Listados
    # ------------------------------------------------------------------

    def list_projects(self) -> List[ChatProject]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM projects ORDER BY created_at DESC"
            ).fetchall()
            return [
                ChatProject(
                    id=row["id"],
                    project_name=row["project_name"],
                    description=row["description"],
                    created_at=row["created_at"],
                )
                for row in rows
            ]

    def list_sessions(self, project_id: int) -> List[ChatSession]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
            return [
                ChatSession(
                    id=row["id"],
                    project_id=row["project_id"],
                    session_name=row["session_name"],
                    created_at=row["created_at"],
                )
                for row in rows
            ]
