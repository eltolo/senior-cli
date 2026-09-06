"""Pruebas sinteticas end-to-end con provider mockeado.

Ejercita: --user, --project-dir, cost control, security filter, JSON output,
fallback economic, y registro de uso auditable.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Dict, List, Optional
from unittest.mock import patch, MagicMock

import pytest
from typer.testing import CliRunner

from senior.providers.base import BaseProvider
from senior.providers import _PROVIDER_REGISTRY
from senior.config import SeniorConfig, CostConfig, SecurityConfig
from senior.usage_tracker import count_today, record_request, check_limit, _usage_path


# ------------------------------------------------------------------
# Provider mock
# ------------------------------------------------------------------


class MockProvider(BaseProvider):
    """Provider que retorna texto fijo sin llamar a ninguna API."""

    def __init__(self, api_key: str, model: str, **kwargs) -> None:
        self.api_key = api_key
        self.model = model
        self.call_count = 0
        self.last_system: str = ""
        self.last_user: str = ""
        self.last_history: Optional[List[Dict]] = None

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
        max_tokens: int = 4096,
        history_messages: Optional[List[Dict[str, str]]] = None,
        timeout_seconds: Optional[float] = None,
    ) -> str:
        self.call_count += 1
        self.last_system = system_prompt
        self.last_user = user_prompt
        self.last_history = history_messages
        return f"[MOCK] Respuesta sintetica para: {user_prompt[:80]}"

    @staticmethod
    def name() -> str:
        return "mock"


class FailingMockProvider(BaseProvider):
    """Provider que siempre falla para probar fallback."""

    def __init__(self, api_key: str, model: str, **kwargs) -> None:
        self.api_key = api_key
        self.model = model

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
        max_tokens: int = 4096,
        history_messages: Optional[List[Dict[str, str]]] = None,
        timeout_seconds: Optional[float] = None,
    ) -> str:
        raise RuntimeError("Provider primario simulando fallo")

    @staticmethod
    def name() -> str:
        return "failing_mock"


class SlowMockProvider(BaseProvider):
    """Provider que simula timeout sin dormir de verdad."""

    def __init__(self, api_key: str, model: str, **kwargs) -> None:
        self.api_key = api_key
        self.model = model

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
        max_tokens: int = 4096,
        history_messages: Optional[List[Dict[str, str]]] = None,
        timeout_seconds: Optional[float] = None,
    ) -> str:
        if timeout_seconds is not None and timeout_seconds < 5:
            raise TimeoutError(f"timeout simulado en {timeout_seconds}s")
        return "[SLOW] ok"

    @staticmethod
    def name() -> str:
        return "slow_mock"


# ------------------------------------------------------------------
# Fixtures
# ------------------------------------------------------------------


@pytest.fixture
def tmp_project(tmp_path: Path) -> Path:
    """Crea un proyecto temporal con archivos y .env sensible."""
    (tmp_path / "README.md").write_text("# Test Project\n\nProyecto de prueba.", encoding="utf-8")
    (tmp_path / "main.py").write_text("print('hello')\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET_KEY=super_secret_value\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("foo: bar\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def mock_config(tmp_project: Path) -> SeniorConfig:
    """Config con provider mock, sin limite diario."""
    cfg = SeniorConfig.default()
    cfg.providers["mock"] = cfg.providers["deepseek"].__class__(
        name="mock", api_key_env="MOCK_API_KEY", model="mock-model"
    )
    cfg.providers["mock_fallback"] = cfg.providers["deepseek"].__class__(
        name="mock_fallback", api_key_env="MOCK_FB_KEY", model="mock-fb-model"
    )
    cfg.default_provider = "mock"
    cfg.fallback_provider = "mock_fallback"
    cfg.cost = CostConfig(max_requests_per_day=None, fallback_economic=True)
    return cfg


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------


class TestMockProvider:
    """Verifica que el mock provider funciona correctamente."""

    def test_mock_returns_response(self):
        p = MockProvider(api_key="fake", model="mock-model")
        result = p.chat("system", "user question")
        assert "[MOCK]" in result
        assert p.call_count == 1

    def test_failing_mock_raises(self):
        p = FailingMockProvider(api_key="fake", model="fail-model")
        with pytest.raises(RuntimeError, match="simulando fallo"):
            p.chat("system", "user")


class TestCallProviderWithMock:
    """Ejercita _call_provider con mock inyectado en el registry."""

    def test_call_provider_success(self, mock_config, monkeypatch):
        monkeypatch.setenv("MOCK_API_KEY", "fake-key")
        mock_instance = MockProvider(api_key="fake", model="mock-model")

        with patch.dict(_PROVIDER_REGISTRY, {"mock": lambda **kw: mock_instance}):
            from senior.main import _call_provider

            result = _call_provider(
                mock_config, "system prompt", "user prompt",
                json_mode=False, command_name="ask"
            )
            assert "[MOCK]" in result.response
            assert result.provider == "mock"
            assert result.fallback_used is False

    def test_call_provider_fallback(self, mock_config, monkeypatch):
        monkeypatch.setenv("MOCK_API_KEY", "fake-key")
        monkeypatch.setenv("MOCK_FB_KEY", "fake-fb-key")
        failing = FailingMockProvider(api_key="fake", model="fail")
        success = MockProvider(api_key="fake", model="ok")

        with patch.dict(_PROVIDER_REGISTRY, {
            "mock": lambda **kw: failing,
            "mock_fallback": lambda **kw: success,
        }):
            from senior.main import _call_provider

            result = _call_provider(
                mock_config, "system", "user",
                json_mode=False, command_name="ask"
            )
            assert result.fallback_used is True
            assert result.provider == "mock_fallback"
            assert "[MOCK]" in result.response

    def test_call_provider_timeout_passed_and_fallbacks(self, mock_config, monkeypatch):
        monkeypatch.setenv("MOCK_API_KEY", "fake-key")
        monkeypatch.setenv("MOCK_FB_KEY", "fake-fb-key")
        mock_config.cost.timeout_seconds = 1
        slow = SlowMockProvider(api_key="fake", model="slow")
        success = MockProvider(api_key="fake", model="ok")

        with patch.dict(_PROVIDER_REGISTRY, {
            "mock": lambda **kw: slow,
            "mock_fallback": lambda **kw: success,
        }):
            from senior.main import _call_provider

            result = _call_provider(
                mock_config, "system", "user",
                json_mode=False, command_name="ask"
            )
            assert result.fallback_used is True
            assert result.provider == "mock_fallback"
            assert "[MOCK]" in result.response


class TestCostControl:
    """Verifica control de costos con limite diario."""

    def test_check_limit_none_when_no_limit(self, mock_config):
        mock_config.cost.max_requests_per_day = None
        assert check_limit(mock_config) is None

    def test_check_limit_blocks_when_exceeded(self, mock_config, monkeypatch, tmp_path):
        mock_config.cost.max_requests_per_day = 2

        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("senior.usage_tracker._usage_path", lambda: tmp_path / ".senior" / "usage.json")

        record_request("ask", "mock", "mock-model")
        record_request("ask", "mock", "mock-model")

        error = check_limit(mock_config)
        assert error is not None
        assert "2/2" in error

    def test_check_limit_allows_below_limit(self, mock_config, monkeypatch, tmp_path):
        mock_config.cost.max_requests_per_day = 5

        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("senior.usage_tracker._usage_path", lambda: tmp_path / ".senior" / "usage.json")

        record_request("ask", "mock", "mock-model")
        assert check_limit(mock_config) is None

    def test_record_request_stores_metadata(self, monkeypatch, tmp_path):
        monkeypatch.setattr("senior.usage_tracker._usage_path", lambda: tmp_path / ".senior" / "usage.json")

        record_request("quant", "deepseek", "deepseek-reasoner")
        record_request("review", "openai", "gpt-4o")

        data = json.loads((tmp_path / ".senior" / "usage.json").read_text(encoding="utf-8"))
        assert len(data["requests"]) == 2
        assert data["requests"][0]["command"] == "quant"
        assert data["requests"][1]["command"] == "review"

    def test_count_today_resets(self, monkeypatch, tmp_path):
        monkeypatch.setattr("senior.usage_tracker._usage_path", lambda: tmp_path / ".senior" / "usage.json")

        record_request("ask", "mock", "mock-model")
        record_request("ask", "mock", "mock-model")
        assert count_today() == 2


class TestSecurityFilter:
    """Verifica que .env y secretos se excluyen del contexto."""

    def test_env_excluded_from_context(self, tmp_project, mock_config):
        from senior.context_builder import ContextBuilder

        builder = ContextBuilder(mock_config, project_dir=tmp_project)
        ctx = builder.build()

        paths = [f.path for f in ctx.files]
        assert ".env" not in paths
        assert "main.py" in paths or "README.md" in paths

    def test_custom_pattern_excludes_file(self, tmp_project):
        from senior.context_builder import ContextBuilder

        cfg = SeniorConfig.default()
        cfg.security = SecurityConfig(sensitive_patterns=["*.yaml", ".env", ".env.*"])

        builder = ContextBuilder(cfg, project_dir=tmp_project)
        ctx = builder.build()

        paths = [f.path for f in ctx.files]
        assert "config.yaml" not in paths
        assert ".env" not in paths


class TestUserNamespacing:
    """Verifica que --user namespaces el project en chat history."""

    def test_user_namespaced_project_key(self):
        from senior.main import _resolve_chat_session

        # Sin user: project_key = project
        result = _resolve_chat_session("myapp", "default", user=None)
        assert result is not None

        # Con user: project_key = user/project
        result2 = _resolve_chat_session("myapp", "default", user="jorge")
        assert result2 is not None

        # Las sessions deben ser diferentes (distinto project_key)
        chat1, sess1 = result
        chat2, sess2 = result2
        assert sess1 != sess2


class TestConfigCostParsing:
    """Verifica que CostConfig se parsea correctamente desde YAML."""

    def test_cost_section_parsed(self, tmp_path):
        import yaml

        cfg_file = tmp_path / "config.yaml"
        cfg_file.write_text(yaml.dump({
            "default_provider": "mock",
            "cost": {
                "max_requests_per_day": 50,
                "fallback_economic": False,
            },
        }), encoding="utf-8")

        cfg = SeniorConfig.load(cfg_file)
        assert cfg.cost.max_requests_per_day == 50
        assert cfg.cost.fallback_economic is False

    def test_cost_defaults_when_missing(self, tmp_path):
        cfg_file = tmp_path / "empty.yaml"
        cfg_file.write_text("default_provider: mock\n", encoding="utf-8")

        cfg = SeniorConfig.load(cfg_file)
        assert cfg.cost.max_requests_per_day is None
        assert cfg.cost.fallback_economic is True

    def test_cost_null_means_unlimited(self, tmp_path):
        import yaml

        cfg_file = tmp_path / "config.yaml"
        cfg_file.write_text(yaml.dump({
            "cost": {"max_requests_per_day": None},
        }), encoding="utf-8")

        cfg = SeniorConfig.load(cfg_file)
        assert cfg.cost.max_requests_per_day is None


class TestFallbackEconomic:
    """Verifica que fallback_economic=False bloquea el fallback."""

    def test_no_fallback_when_economic_false(self, mock_config, monkeypatch):
        monkeypatch.setenv("MOCK_API_KEY", "fake-key")
        monkeypatch.setenv("MOCK_FB_KEY", "fake-fb-key")
        mock_config.cost.fallback_economic = False

        failing = FailingMockProvider(api_key="fake", model="fail")
        success = MockProvider(api_key="fake", model="ok")

        with patch.dict(_PROVIDER_REGISTRY, {
            "mock": lambda **kw: failing,
            "mock_fallback": lambda **kw: success,
        }):
            from senior.main import _call_provider

            with pytest.raises(RuntimeError, match="simulando fallo"):
                _call_provider(
                    mock_config, "system", "user",
                    json_mode=False, command_name="ask"
                )


class TestProjectDirContext:
    """Verifica que --project-dir construye contexto desde otro directorio."""

    def test_project_dir_changes_context_root(self, tmp_project, mock_config):
        from senior.context_builder import ContextBuilder

        builder = ContextBuilder(mock_config, project_dir=tmp_project)
        ctx = builder.build()

        assert "Test Project" in ctx.project_name or "test" in ctx.project_name.lower()
        assert any(f.path == "README.md" for f in ctx.files)


class TestGrahamBibliotecarioContext:
    """Verifica que SENIOR carga el contexto bibliotecario canónico de Graham."""

    def test_bibliotecario_context_uses_canonical_query(self, monkeypatch):
        from senior.main import _build_graham_bibliotecario_context, _GRAHAM_BIBLIOTECARIO_QUERY
        from senior.graham import GrahamResult

        calls = []

        def fake_query_kb(topic, **kwargs):
            calls.append((topic, kwargs))
            return GrahamResult(
                success=True,
                query=topic,
                total_hits=1,
                truncado=False,
                resultados=[{"archivo": "kb/estrategias/canonico.md", "titulo": "canonico", "snippet": "familias prometedoras"}],
                version="v1",
            )

        monkeypatch.setattr("senior.main.query_kb", fake_query_kb)
        ctx = _build_graham_bibliotecario_context()
        assert ctx is not None
        assert "CONTEXTO BIBLIOTECARIO DE GRAHAM" in ctx
        assert calls and calls[0][0] == _GRAHAM_BIBLIOTECARIO_QUERY


class TestJsonOutputFields:
    """Verifica que el JSON output incluye los campos nuevos."""

    def test_ask_json_includes_user_and_project_dir(self, mock_config, monkeypatch, tmp_project):
        monkeypatch.setenv("MOCK_API_KEY", "fake-key")
        monkeypatch.chdir(tmp_project)

        mock_instance = MockProvider(api_key="fake", model="mock-model")

        with patch.dict(_PROVIDER_REGISTRY, {"mock": lambda **kw: mock_instance}):
            with patch("senior.main.SeniorConfig.load", return_value=mock_config):
                from senior.main import app

                runner = CliRunner()
                result = runner.invoke(app, [
                    "ask", "pregunta de prueba",
                    "--json",
                    "--user", "jorge",
                    "--project-dir", str(tmp_project),
                ])

                assert result.exit_code == 0, f"CLI failed: {result.output}"
                # Extraer JSON del output (puede tener texto de Rich mezclado)
                raw = result.output
                start = raw.find("{")
                assert start != -1, f"No JSON found in output: {raw}"
                decoder = json.JSONDecoder()
                payload, _end = decoder.raw_decode(raw[start:])
                assert payload["success"] is True
                assert payload["user"] == "jorge"
                assert payload["project_dir"] == str(tmp_project)
                assert "response" in payload
                assert payload["provider"] == "mock"

    def test_context_json_includes_project_dir(self, mock_config, monkeypatch, tmp_project):
        monkeypatch.chdir(tmp_project)

        with patch("senior.main.SeniorConfig.load", return_value=mock_config):
            from senior.main import app

            runner = CliRunner()
            result = runner.invoke(app, [
                "context", "--json",
                "--project-dir", str(tmp_project),
            ])

            assert result.exit_code == 0, f"CLI failed: {result.output}"
            payload = json.loads(result.output)
            assert payload["success"] is True
            assert "project_dir" in payload
            assert payload["project_dir"] == str(tmp_project)
            assert payload["full_diff"] is False

    def test_context_json_allows_full_diff(self, mock_config, monkeypatch, tmp_project):
        monkeypatch.chdir(tmp_project)

        with patch("senior.main.SeniorConfig.load", return_value=mock_config):
            from senior.main import app

            runner = CliRunner()
            result = runner.invoke(app, [
                "context", "--json", "--full-diff",
                "--project-dir", str(tmp_project),
            ])

            assert result.exit_code == 0, f"CLI failed: {result.output}"
            payload = json.loads(result.output)
            assert payload["success"] is True
            assert payload["full_diff"] is True
    def test_quant_loads_graham_bibliotecario_context(self, mock_config, monkeypatch, tmp_project):
        monkeypatch.setenv("MOCK_API_KEY", "fake-key")
        monkeypatch.chdir(tmp_project)
        mock_instance = MockProvider(api_key="fake", model="mock-model")

        with patch.dict(_PROVIDER_REGISTRY, {"mock": lambda **kw: mock_instance}):
            with patch("senior.main.SeniorConfig.load", return_value=mock_config):
                with patch("senior.main._build_graham_bibliotecario_context", return_value="AUTO_GRAHAM"):
                    from senior.main import app

                    runner = CliRunner()
                    result = runner.invoke(app, ["quant", "critica esta estrategia", "--project-dir", str(tmp_project)])

                    assert result.exit_code == 0, f"CLI failed: {result.output}"
                    assert mock_instance.last_user is not None
                    assert "AUTO_GRAHAM" in mock_instance.last_user


class TestCostLimitBlocksCLI:
    """Verifica que el limite diario bloquea la CLI con error claro."""

    def test_cli_blocked_when_limit_reached(self, mock_config, monkeypatch, tmp_project):
        monkeypatch.setenv("MOCK_API_KEY", "fake-key")
        monkeypatch.chdir(tmp_project)
        mock_config.cost.max_requests_per_day = 1

        monkeypatch.setattr(
            "senior.usage_tracker._usage_path",
            lambda: tmp_project / ".senior" / "usage.json"
        )

        record_request("ask", "mock", "mock-model")

        mock_instance = MockProvider(api_key="fake", model="mock-model")

        with patch.dict(_PROVIDER_REGISTRY, {"mock": lambda **kw: mock_instance}):
            with patch("senior.main.SeniorConfig.load", return_value=mock_config):
                from senior.main import app

                runner = CliRunner()
                result = runner.invoke(app, [
                    "ask", "pregunta bloqueada",
                    "--json",
                ])

                assert result.exit_code == 1
                # Extraer JSON del output (puede tener texto de Rich mezclado)
                raw = result.output
                decoder = json.JSONDecoder()
                # Puede haber dos JSONs: el del limite y el del except.
                # Buscar el que tenga success=false y error con "limite".
                payload = None
                idx = 0
                while idx < len(raw):
                    brace = raw.find("{", idx)
                    if brace == -1:
                        break
                    try:
                        obj, end = decoder.raw_decode(raw[brace:])
                        if obj.get("success") is False and "limite" in str(obj.get("error", "")).lower():
                            payload = obj
                            break
                    except json.JSONDecodeError:
                        pass
                    idx = brace + 1
                assert payload is not None, f"Could not find limit error JSON in: {raw}"
                assert payload["success"] is False
                assert "limite" in payload["error"].lower()
