"""Proveedor OpenAI usando SDK oficial."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import BaseProvider


class OpenAIProvider(BaseProvider):
    """Integracion con OpenAI via SDK oficial."""

    def __init__(self, api_key: str, model: str, **kwargs: Any) -> None:
        super().__init__(api_key, model, **kwargs)
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise ImportError(
                "El paquete 'openai' no esta instalado. "
                "Instalar con: pip install openai"
            ) from exc
        self._client = OpenAI(api_key=api_key)

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
        max_tokens: int = 4096,
        history_messages: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt},
        ]
        if history_messages:
            messages.extend(history_messages)
        messages.append({"role": "user", "content": user_prompt})

        response = self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return response.choices[0].message.content or ""

    @staticmethod
    def name() -> str:
        return "openai"
