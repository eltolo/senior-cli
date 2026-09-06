"""Proveedor NVIDIA NIM usando SDK de OpenAI con base_url custom.

La API de NVIDIA (integrate.api.nvidia.com/v1) es compatible con OpenAI,
por lo que reutilizamos el SDK oficial apuntando al base_url de NIM.
Maneja modelos razonadores (kimi, step, nemotron, minimax) que devuelven
reasoning_content separado y consumen tokens de razonamiento del max_tokens.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .openai_provider import OpenAIProvider

_REASONERS = ("kimi", "step", "nemotron", "minimax", "thinking")


class NvidiaProvider(OpenAIProvider):
    """Integracion con NVIDIA NIM via SDK de OpenAI (base_url custom)."""

    NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"

    def __init__(self, api_key: str, model: str, **kwargs: Any) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise ImportError(
                "El paquete 'openai' no esta instalado. "
                "Instalar con: pip install openai"
            ) from exc
        self.api_key = api_key
        self.model = model
        self.extra = kwargs
        self._client = OpenAI(api_key=api_key, base_url=self.NVIDIA_BASE_URL)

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
        Los modelos razonadores de NIM consumen tokens del max_tokens en
        razonamiento interno (reasoning_content), por lo que se multiplica
        el presupuesto y se omite temperature si no la soportan bien.
        """
        is_reasoner = any(k in self.model.lower() for k in _REASONERS)
        effective_max = min(max_tokens * 3, 16384) if is_reasoner else max_tokens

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
        if not is_reasoner:
            kwargs["temperature"] = temperature

        if timeout_seconds is not None:
            kwargs["timeout"] = timeout_seconds
        response = self._client.chat.completions.create(**kwargs)
        msg = response.choices[0].message
        content = msg.content or ""

        # Si content esta vacio pero hay reasoning_content, usarlo
        if not content and getattr(msg, "reasoning_content", None):
            content = msg.reasoning_content

        return content

    @staticmethod
    def name() -> str:
        return "nvidia"
