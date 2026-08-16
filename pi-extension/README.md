# Pi Extension: Senior CLI

This directory contains a TypeScript extension for [Pi](https://pi.dev) that integrates `senior-cli` as custom tools.

## Installation

Install the CLI, then copy `senior-cli.ts` to your Pi extensions directory:

```bash
# Windows
copy senior-cli.ts %USERPROFILE%\.pi\agent\extensions\senior-cli.ts

# Linux/macOS
python -m pip install -e .
mkdir -p ~/.pi/agent/extensions
cp senior-cli.ts ~/.pi/agent/extensions/senior-cli.ts

# If Pi uses a different PATH, point the extension at the executable:
# export SENIOR_CLI_COMMAND="$PWD/.venv/bin/python"  # module mode
```

Pi uses `jiti` to load TypeScript extensions without compilation. No build step required.

## Tools Registered

| Tool | Description |
|------|-------------|
| `senior_ask` | General consultation with the senior advisor |
| `senior_quant` | Quantitative trading consultation (BYMA/Merval) |
| `senior_review` | Critical review of a specific file |
| `senior_context` | Audit context without calling any API |
| `senior_graham_search` | Read-only search in the Graham knowledge base |

## Command

`/senior <question>` — quick access from Pi interactive mode.

Subcommands:
- `/senior quant <trading question>`
- `/senior review <file path>`
- `/senior context`
- `/senior graham <topic>`

## Requirements

- `senior-cli` installed: `pip install -e .`
- Environment variables: `DEEPSEEK_API_KEY`, `OPENAI_API_KEY`
- The `senior` executable accessible in Pi's PATH (or set `SENIOR_CLI_COMMAND`)

## How It Works

The extension calls `python -m senior.main <command> --json` via `execSync`, parses the JSON output, and returns it to the LLM as tool content. All API keys stay managed by `senior-cli` — the extension does not handle credentials.
