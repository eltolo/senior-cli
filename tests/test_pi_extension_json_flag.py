from pathlib import Path


def test_runSenior_dedupes_json_flag():
    ts = Path(__file__).resolve().parents[1] / "pi-extension" / "senior-cli.ts"
    text = ts.read_text(encoding="utf-8")
    assert 'const cliArgs = args.includes("--json") ? [...args] : [...args, "--json"];' in text
    assert 'const cliArgs = [...args, "--json"];' not in text
