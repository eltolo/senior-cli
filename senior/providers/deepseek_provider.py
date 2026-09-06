"""Proveedor DeepSeek usando SDK de OpenAI con base_url custom.

DeepSeek es compatible con la API de OpenAI, por lo que reutilizamos
el SDK oficial de openai apuntando a https://api.deepseek.com/v1
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .openai_provider import OpenAIProvider


class DeepSeekProvider(OpenAIProvider):
    """Integracion con DeepSeek via SDK de OpenAI (base_url custom)."""

    DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"

    def __init__(self, api_key: str, model: str, **kwargs: Any) -> None:
        # Reusamos la inicializacion del padre pero con base_url custom
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise ImportError(
                "El paquete 'openai' no esta instalado. "
                "Instalar con: pip install openai"
            ) from exc
        # No llamamos a super().__init__ para evitar crear el cliente dos veces
        self.api_key = api_key
        self.model = model
        self.extra = kwargs
        self._client = OpenAI(api_key=api_key, base_url=self.DEEPSEEK_BASE_URL)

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
        DeepSeek-reasoner consume tokens del max_tokens en razonamiento interno.
        Se aumenta max_tokens y se omite temperature (no soportada en reasoner).
        Tambien maneja el campo reasoning_content separado de content.
        """
        is_reasoner = "reasoner" in self.model.lower()

        # Reasoner necesita muchos mas tokens porque el razonamiento consume parte
        effective_max = max_tokens * 4 if is_reasoner else max_tokens

        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt},
        ]
        if history_messages:
            messages.extend(history_messages)
        messages.append({"role": "user", "content": user_prompt})

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": effective_max,
        }
        # deepseek-reasoner no soporta temperature
        if not is_reasoner:
            kwargs["temperature"] = temperature

        if timeout_seconds is not None:
            kwargs["timeout"] = timeout_seconds
        response = self._client.chat.completions.create(**kwargs)
        msg = response.choices[0].message
        content = msg.content or ""

        # Si content esta vacio pero hay reasoning_content, usarlo
        if not content and hasattr(msg, "reasoning_content") and msg.reasoning_content:
            content = msg.reasoning_content

        return content

    @staticmethod
    def name() -> str:
        return "deepseek"
