"""Tests unitarios para context_builder y filtro de seguridad."""

import os
import tempfile
from pathlib import Path

import pytest

from senior.config import SeniorConfig, SecurityConfig, DEFAULT_SENSITIVE_PATTERNS
from senior.context_builder import ContextBuilder, SENSITIVE_PATTERNS


@pytest.fixture
def tmp_project(tmp_path):
    """Crea un proyecto temporal con archivos normales y sensibles."""
    (tmp_path / "README.md").write_text("# Test Project\n\nContent here.", encoding="utf-8")
    (tmp_path / "main.py").write_text("print('hello')", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET_KEY=abc123", encoding="utf-8")
    (tmp_path / "secrets.yaml").write_text("password: hunter2", encoding="utf-8")
    (tmp_path / "id_rsa").write_text("PRIVATE KEY DATA", encoding="utf-8")
    (tmp_path / "app.pem").write_text("CERT DATA", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("foo: bar", encoding="utf-8")
    return tmp_path


@pytest.fixture
def config():
    return SeniorConfig.default()


class TestSensitivePatterns:
    """Test _is_sensitive con patrones default y custom."""

    def test_env_is_sensitive(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._is_sensitive(".env") is True
        assert builder._is_sensitive(".env.production") is True

    def test_pem_is_sensitive(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._is_sensitive("server.pem") is True

    def test_key_is_sensitive(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._is_sensitive("private.key") is True

    def test_id_rsa_is_sensitive(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._is_sensitive("id_rsa") is True

    def test_secrets_yaml_is_sensitive(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._is_sensitive("secrets.yaml") is True

    def test_credentials_json_is_sensitive(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._is_sensitive("credentials.json") is True

    def test_normal_file_not_sensitive(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._is_sensitive("main.py") is False
        assert builder._is_sensitive("README.md") is False
        assert builder._is_sensitive("config.yaml") is False

    def test_npmrc_is_sensitive(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._is_sensitive(".npmrc") is True

    def test_p12_is_sensitive(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._is_sensitive("cert.p12") is True

    def test_custom_pattern_is_sensitive(self, tmp_project):
        """Patron custom agregado por el usuario."""
        config = SeniorConfig.default()
        config.security = SecurityConfig(
            sensitive_patterns=DEFAULT_SENSITIVE_PATTERNS + ["*.wasm"]
        )
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._is_sensitive("binary.wasm") is True
        assert builder._is_sensitive("main.py") is False


class TestCollectFiles:
    """Test que _collect_files excluye archivos sensibles."""

    def test_env_excluded_from_context(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        files = builder._collect_files()
        paths = [f.path for f in files]
        assert ".env" not in paths
        assert "secrets.yaml" not in paths
        assert "id_rsa" not in paths
        assert "app.pem" not in paths

    def test_normal_files_included(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        files = builder._collect_files()
        paths = [f.path for f in files]
        assert "README.md" in paths

    def test_readme_can_be_excluded_via_config(self, tmp_project):
        config = SeniorConfig.default()
        config.context.include_readme = False
        builder = ContextBuilder(config, project_dir=tmp_project)
        files = builder._collect_files()
        paths = [f.path for f in files]
        assert "README.md" not in paths

    def test_custom_pattern_excludes_file(self, tmp_project):
        """Un patron custom excluye un archivo que normalmente pasaria."""
        (tmp_project / "binary.wasm").write_text("wasm binary", encoding="utf-8")
        config = SeniorConfig.default()
        config.security = SecurityConfig(
            sensitive_patterns=DEFAULT_SENSITIVE_PATTERNS + ["*.wasm"]
        )
        builder = ContextBuilder(config, project_dir=tmp_project)
        files = builder._collect_files()
        paths = [f.path for f in files]
        assert "binary.wasm" not in paths

    def test_build_for_review_rejects_sensitive_file(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        with pytest.raises(PermissionError, match="sensible"):
            builder.build_for_review(".env")


class TestDiffFiltering:
    """Test que _filter_diff_sensitive excluye secciones de archivos sensibles."""

    def test_env_diff_filtered(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        diff = """diff --git a/.env b/.env
index 123..456 100644
--- a/.env
+++ b/.env
@@ -1,1 +1,2 @@
-OLD_KEY=secret
+NEW_KEY=secret
+EXTRA=leaked
diff --git a/main.py b/main.py
index abc..def 100644
--- a/main.py
+++ b/main.py
@@ -1,1 +1,1 @@
-print('hello')
+print('world')
"""
        filtered = builder._filter_diff_sensitive(diff)
        assert ".env" not in filtered
        assert "NEW_KEY" not in filtered
        assert "leaked" not in filtered
        assert "main.py" in filtered
        assert "print('world')" in filtered

    def test_key_diff_filtered(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        diff = """diff --git a/private.key b/private.key
new file mode 100644
--- /dev/null
+++ b/private.key
@@ -0,0 +1,3 @@
+-----BEGIN PRIVATE KEY-----
+MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQ...
+-----END PRIVATE KEY-----
diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1,1 +1,1 @@
-old
+new
"""
        filtered = builder._filter_diff_sensitive(diff)
        assert "PRIVATE KEY" not in filtered
        assert "README.md" in filtered

    def test_empty_diff_returns_empty(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        assert builder._filter_diff_sensitive("") == ""

    def test_all_sensitive_diff_returns_empty(self, config, tmp_project):
        builder = ContextBuilder(config, project_dir=tmp_project)
        diff = """diff --git a/.env b/.env
--- a/.env
+++ b/.env
@@ -1,1 +1,1 @@
-old
+new
"""
        filtered = builder._filter_diff_sensitive(diff)
        assert filtered == ""

    def test_git_diff_uses_current_changes_only(self, config, tmp_project, monkeypatch):
        builder = ContextBuilder(config, project_dir=tmp_project)
        calls = []

        def fake_git_run(args):
            calls.append(tuple(args))
            if args == ["diff"]:
                return "diff --git a/main.py b/main.py\n"
            return ""

        monkeypatch.setattr(builder, "_git_run", fake_git_run)
        monkeypatch.setattr(builder, "_git_has_commits", lambda: True)
        out = builder._git_diff()
        assert "main.py" in out
        assert calls == [("diff",)]

    def test_git_diff_full_history_opt_in(self, config, tmp_project, monkeypatch):
        builder = ContextBuilder(config, project_dir=tmp_project)
        calls = []

        def fake_git_run(args):
            calls.append(tuple(args))
            if args == ["diff", "HEAD~1"]:
                return "diff --git a/old.py b/old.py\n"
            if args == ["diff"]:
                return ""
            if args == ["diff", "--cached"]:
                return ""
            return ""

        monkeypatch.setattr(builder, "_git_run", fake_git_run)
        monkeypatch.setattr(builder, "_git_has_commits", lambda: True)
        out = builder._git_diff(full_history=True)
        assert "old.py" in out
        assert calls[0] == ("diff", "HEAD~1")


class TestConfigSecurity:
    """Test que SecurityConfig se carga desde YAML."""

    def test_default_patterns_match(self):
        config = SeniorConfig.default()
        assert config.security.sensitive_patterns == DEFAULT_SENSITIVE_PATTERNS

    def test_custom_patterns_from_yaml(self, tmp_path):
        import yaml
        config_path = tmp_path / "config.yaml"
        config_path.write_text(yaml.dump({
            "security": {
                "sensitive_patterns": [".env", "*.key", "my_custom_secret"]
            }
        }), encoding="utf-8")
        config = SeniorConfig.load(config_path=config_path)
        assert "my_custom_secret" in config.security.sensitive_patterns
        assert ".env" in config.security.sensitive_patterns

    def test_no_security_section_uses_defaults(self, tmp_path):
        import yaml
        config_path = tmp_path / "config.yaml"
        config_path.write_text(yaml.dump({
            "default_provider": "deepseek"
        }), encoding="utf-8")
        config = SeniorConfig.load(config_path=config_path)
        assert config.security.sensitive_patterns == DEFAULT_SENSITIVE_PATTERNS
