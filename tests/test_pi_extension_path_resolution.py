from pathlib import Path


def test_extension_no_hardcoded_repo_path():
    ts = Path(__file__).resolve().parents[1] / "pi-extension" / "senior-cli.ts"
    text = ts.read_text(encoding="utf-8")
    assert "shared/agentes/senior_cli/senior_cli/.venv/bin/senior" not in text
    assert 'const command = process.env.SENIOR_CLI_COMMAND || "senior";' in text
