"""Clase abstracta base para proveedores de modelos."""

from __future__ import annotations

import abc
from typing import Any, Dict, List, Optional


class BaseProvider(abc.ABC):
    """Interfaz comun para todos los proveedores de LLM."""

    def __init__(
        self,
        api_key: str,
        model: str,
        **kwargs: Any,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.extra: Dict[str, Any] = kwargs

    @abc.abstractmethod
    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
        max_tokens: int = 4096,
        history_messages: Optional[List[Dict[str, str]]] = None,
        timeout_seconds: Optional[float] = None,
    ) -> str:
        """
        Envia system + user prompt al modelo y retorna la respuesta texto.
        history_messages: mensajes previos de la sesion para contexto multi-turno.
        """
        ...

    @staticmethod
    def name() -> str:
        """Nombre corto del proveedor."""
        return "base"
