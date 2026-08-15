# Pi Extension: Senior CLI

This directory contains a TypeScript extension for [Pi](https://pi.dev) that integrates `senior-cli` as custom tools.

## Installation

Copy `senior-cli.ts` to your Pi extensions directory:

```bash
# Windows
copy senior-cli.ts %USERPROFILE%\.pi\agent\extensions\senior-cli.ts

# Linux/macOS
cp senior-cli.ts ~/.pi/agent/extensions/senior-cli.ts
```

Pi uses `jiti` to load TypeScript extensions without compilation. No build step required.

## Tools Registered

| Tool | Description |
|------|-------------|
| `senior_ask` | General consultation with the senior advisor |
| `senior_quant` | Quantitative trading consultation (BYMA/Merval) |
| `senior_review` | Critical review of a specific file |
| `senior_context` | Audit context without calling any API |

## Command

`/senior <question>` — quick access from Pi interactive mode.

Subcommands:
- `/senior quant <trading question>`
- `/senior review <file path>`
- `/senior context`

## Requirements

- `senior-cli` installed: `pip install -e .`
- Environment variables: `DEEPSEEK_API_KEY`, `OPENAI_API_KEY`
- Python accessible as `python` in PATH

## How It Works

The extension calls `python -m senior.main <command> --json` via `execSync`, parses the JSON output, and returns it to the LLM as tool content. All API keys stay managed by `senior-cli` — the extension does not handle credentials.
