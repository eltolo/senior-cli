"""Proveedor Gateway (LiteLLM Proxy) usando SDK de OpenAI.

Apunta al gateway unificado del ecosistema Tolosa. La URL se toma de
LITELLM_BASE (default http://127.0.0.1:4000). El proxy maneja routing
por complejidad (modelo senior-auto), fallbacks y retries.
Hereda el manejo de modelos razonadores del provider NVIDIA.
"""

from __future__ import annotations

import os

from .nvidia_provider import NvidiaProvider


class GatewayProvider(NvidiaProvider):
    """Integracion con el LiteLLM Proxy local via SDK de OpenAI."""

    DEFAULT_BASE = "http://127.0.0.1:4000"

    def __init__(self, api_key: str, model: str, **kwargs) -> None:
        base = os.environ.get("LITELLM_BASE", self.DEFAULT_BASE).rstrip("/")
        super().__init__(api_key=api_key, model=model, **kwargs)
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key, base_url=f"{base}/v1")

    @staticmethod
    def name() -> str:
        return "gateway"
