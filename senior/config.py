"""Carga y validacion de configuracion desde ~/.senior/config.yaml."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


@dataclass
class ProviderConfig:
    """Configuracion de un proveedor individual."""

    name: str
    api_key_env: str
    model: str


@dataclass
class LimitsConfig:
    """Limites de contexto."""

    max_files: int = 5
    max_chars_per_file: int = 20000
    max_total_chars: int = 80000


@dataclass
class ContextConfig:
    """Que incluir en el contexto automatico."""

    include_git_diff: bool = True
    include_readme: bool = True
    include_modified_files: bool = True


DEFAULT_SENSITIVE_PATTERNS: List[str] = [
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "secrets.*",
    "*secret*",
    "*credential*",
    "id_rsa",
    "id_ed25519",
    "*.keystore",
    "*.jks",
    ".npmrc",
    ".pypirc",
    ".netrc",
]


@dataclass
class SecurityConfig:
    """Patrones de archivos sensibles a excluir del contexto."""

    sensitive_patterns: List[str] = field(
        default_factory=lambda: list(DEFAULT_SENSITIVE_PATTERNS)
    )


@dataclass
class CostConfig:
    """Control de costos y limites de uso."""

    max_requests_per_day: Optional[int] = None
    fallback_economic: bool = True
    timeout_seconds: int = 120


@dataclass
class SeniorConfig:
    """Configuracion global de SENIOR CLI."""

    default_provider: str = "deepseek"
    default_model: str = "deepseek-reasoner"
    fallback_provider: Optional[str] = "openai"
    # Cadena ordenada de fallbacks [segundo, tercero, ...]. Si esta definida,
    # reemplaza a fallback_provider. El primero de la cadena se usa si el default
    # falla; el ultimo es el recurso final (p.ej. gateway LiteLLM).
    fallback_chain: List[str] = field(default_factory=list)
    providers: Dict[str, ProviderConfig] = field(default_factory=dict)
    limits: LimitsConfig = field(default_factory=LimitsConfig)
    context: ContextConfig = field(default_factory=ContextConfig)
    security: SecurityConfig = field(default_factory=SecurityConfig)
    cost: CostConfig = field(default_factory=CostConfig)

    # ------------------------------------------------------------------
    # Metodos de carga
    # ------------------------------------------------------------------

    @classmethod
    def default(cls) -> "SeniorConfig":
        """Retorna configuracion por defecto con valores del spec."""
        cfg = cls()
        cfg.providers = {
            "deepseek": ProviderConfig(
                name="deepseek",
                api_key_env="DEEPSEEK_API_KEY",
                model="deepseek-reasoner",
            ),
            "openai": ProviderConfig(
                name="openai",
                api_key_env="OPENAI_API_KEY",
                model="gpt-4o",
            ),
            "anthropic": ProviderConfig(
                name="anthropic",
                api_key_env="ANTHROPIC_API_KEY",
                model="claude-opus-4-20250514",
            ),
            "nvidia": ProviderConfig(
                name="nvidia",
                api_key_env="NVIDIA_API_KEY",
                model="deepseek-ai/deepseek-v4-flash-0731",
            ),
            "gateway": ProviderConfig(
                name="gateway",
                api_key_env="LITELLM_MASTER_KEY",
                model="senior-auto",
            ),
        }
        return cfg

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "SeniorConfig":
        """Carga configuracion desde YAML o devuelve defaults."""
        if config_path is None:
            config_path = cls._default_path()

        if not config_path.exists():
            return cls.default()

        with open(config_path, "r", encoding="utf-8") as f:
            raw: Dict[str, Any] = yaml.safe_load(f) or {}

        return cls._from_dict(raw)

    # ------------------------------------------------------------------
    # Helpers internos
    # ------------------------------------------------------------------

    @staticmethod
    def _default_path() -> Path:
        return Path.home() / ".senior" / "config.yaml"

    @classmethod
    def _from_dict(cls, raw: Dict[str, Any]) -> "SeniorConfig":
        cfg = cls.default()

        if "default_provider" in raw:
            cfg.default_provider = str(raw["default_provider"])
        if "default_model" in raw:
            cfg.default_model = str(raw["default_model"])
        if "fallback_provider" in raw:
            fb = raw["fallback_provider"]
            cfg.fallback_provider = str(fb) if fb else None
        if "fallback_chain" in raw:
            chain = raw["fallback_chain"]
            cfg.fallback_chain = [str(c) for c in chain if c] if chain else []
        elif cfg.fallback_provider:
            cfg.fallback_chain = [cfg.fallback_provider]

        # Providers
        raw_providers = raw.get("providers", {})
        for pname, pdata in raw_providers.items():
            cfg.providers[pname] = ProviderConfig(
                name=pname,
                api_key_env=str(pdata.get("api_key_env", "")),
                model=str(pdata.get("model", cfg.default_model)),
            )

        # Limits
        raw_limits = raw.get("limits", {})
        if raw_limits:
            cfg.limits = LimitsConfig(
                max_files=int(raw_limits.get("max_files", cfg.limits.max_files)),
                max_chars_per_file=int(
                    raw_limits.get("max_chars_per_file", cfg.limits.max_chars_per_file)
                ),
                max_total_chars=int(
                    raw_limits.get("max_total_chars", cfg.limits.max_total_chars)
                ),
            )

        # Context
        raw_ctx = raw.get("context", {})
        if raw_ctx:
            cfg.context = ContextConfig(
                include_git_diff=bool(
                    raw_ctx.get("include_git_diff", cfg.context.include_git_diff)
                ),
                include_readme=bool(
                    raw_ctx.get("include_readme", cfg.context.include_readme)
                ),
                include_modified_files=bool(
                    raw_ctx.get("include_modified_files", cfg.context.include_modified_files)
                ),
            )

        # Security
        raw_sec = raw.get("security", {})
        if raw_sec:
            patterns = raw_sec.get("sensitive_patterns")
            if patterns and isinstance(patterns, list):
                cfg.security = SecurityConfig(
                    sensitive_patterns=[str(p) for p in patterns]
                )

        # Cost
        raw_cost = raw.get("cost", {})
        if raw_cost:
            max_req = raw_cost.get("max_requests_per_day")
            cfg.cost = CostConfig(
                max_requests_per_day=int(max_req) if max_req else None,
                fallback_economic=bool(raw_cost.get("fallback_economic", True)),
                timeout_seconds=int(raw_cost.get("timeout_seconds", 120)),
            )

        return cfg

    # ------------------------------------------------------------------
    # API key resolution
    # ------------------------------------------------------------------

    def get_api_key(self, provider_name: Optional[str] = None) -> str:
        """Resuelve la API key desde la variable de entorno configurada."""
        pname = provider_name or self.default_provider
        if pname not in self.providers:
            raise ValueError(
                f"Proveedor '{pname}' no encontrado en configuracion. "
                f"Disponibles: {', '.join(self.providers.keys())}"
            )
        pconfig = self.providers[pname]
        key = os.environ.get(pconfig.api_key_env, "")
        if not key:
            raise RuntimeError(
                f"Falta la variable de entorno '{pconfig.api_key_env}' "
                f"para el proveedor '{pname}'. "
                f"Definila antes de ejecutar senior."
            )
        return key

    def get_model(self, provider_name: Optional[str] = None) -> str:
        """Retorna el modelo configurado para el proveedor."""
        pname = provider_name or self.default_provider
        if pname not in self.providers:
            raise ValueError(
                f"Proveedor '{pname}' no encontrado en configuracion."
            )
        return self.providers[pname].model
