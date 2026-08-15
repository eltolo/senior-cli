"""Proveedores de modelos de lenguaje."""

from __future__ import annotations

from typing import Dict, Type

from .base import BaseProvider
from .openai_provider import OpenAIProvider
from .anthropic_provider import AnthropicProvider
from .deepseek_provider import DeepSeekProvider

_PROVIDER_REGISTRY: Dict[str, Type[BaseProvider]] = {
    "openai": OpenAIProvider,
    "anthropic": AnthropicProvider,
    "deepseek": DeepSeekProvider,
}


def get_provider(name: str) -> Type[BaseProvider]:
    """Retorna la clase de proveedor correspondiente al nombre."""
    key = name.lower().strip()
    if key not in _PROVIDER_REGISTRY:
        raise ValueError(
            f"Proveedor '{name}' no soportado. "
            f"Disponibles: {', '.join(_PROVIDER_REGISTRY.keys())}"
        )
    return _PROVIDER_REGISTRY[key]
