"""Proveedor Anthropic usando SDK oficial."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import BaseProvider


class AnthropicProvider(BaseProvider):
    """Integracion con Anthropic via SDK oficial."""

    def __init__(self, api_key: str, model: str, **kwargs: Any) -> None:
        super().__init__(api_key, model, **kwargs)
        try:
            import anthropic
        except ImportError as exc:
            raise ImportError(
                "El paquete 'anthropic' no esta instalado. "
                "Instalar con: pip install anthropic"
            ) from exc
        self._client = anthropic.Anthropic(api_key=api_key)

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
        max_tokens: int = 4096,
        history_messages: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        messages: list[dict[str, str]] = []
        if history_messages:
            messages.extend(history_messages)
        messages.append({"role": "user", "content": user_prompt})

        response = self._client.messages.create(
            model=self.model,
            system=system_prompt,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        # Anthropic devuelve una lista de content blocks
        parts: list[str] = []
        for block in response.content:
            if hasattr(block, "text"):
                parts.append(block.text)
        return "".join(parts)

    @staticmethod
    def name() -> str:
        return "anthropic"
