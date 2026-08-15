# SENIOR CLI

Consultor externo de alto nivel para OpenCode. Permite realizar consultas puntuales a modelos de razonamiento avanzado (OpenAI, DeepSeek, Anthropic) desde el entorno de desarrollo local, sin sustituir al modelo económico principal de codificación.

**Proveedor principal:** DeepSeek (`deepseek-reasoner`) con **fallback automático** a OpenAI (`gpt-4o`) si el principal falla.

## Instalación

```bash
cd senior_cli
python -m venv .venv
.\.venv\Scripts\activate.ps1   # Windows PowerShell
# source .venv/bin/activate     # Linux/Mac
pip install -e .
```

Esto instala el comando `senior` en el sistema.

## Configuración

### 1. Crear archivo de configuración

```bash
senior init
```

Esto crea `~/.senior/config.yaml` con valores por defecto.

### 2. Configurar API keys

```powershell
# Windows PowerShell
$env:OPENAI_API_KEY = "sk-..."
$env:DEEPSEEK_API_KEY = "sk-..."
$env:ANTHROPIC_API_KEY = "sk-ant-..."

# Linux/Mac
export OPENAI_API_KEY="sk-..."
export DEEPSEEK_API_KEY="sk-..."
export ANTHROPIC_API_KEY="sk-ant-..."
```

### 3. Editar configuración (opcional)

Editar `~/.senior/config.yaml`:

```yaml
default_provider: deepseek
default_model: deepseek-reasoner
fallback_provider: openai

providers:
  deepseek:
    api_key_env: DEEPSEEK_API_KEY
    model: deepseek-reasoner
  openai:
    api_key_env: OPENAI_API_KEY
    model: gpt-4o
  anthropic:
    api_key_env: ANTHROPIC_API_KEY
    model: claude-opus-4-20250514

limits:
  max_files: 5
  max_chars_per_file: 20000
  max_total_chars: 80000

context:
  include_git_diff: true
  include_readme: true
  include_modified_files: true
```

## Comandos

### `senior ask`

Consulta general al consultor senior.

```bash
senior ask "¿esta arquitectura tiene sentido?"
senior ask "cómo debería estructurar el módulo de backtest" --provider anthropic
```

### `senior quant`

Consulta especializada en trading cuantitativo (BYMA / Merval).

```bash
senior quant "critica esta estrategia de momentum en Merval"
```

### `senior review`

Revisión crítica de un archivo específico.

```bash
senior review src/backtest.py
senior review senior/main.py --provider anthropic
```

### `senior doc`

Generación o mejora de documentación en Markdown.

```bash
senior doc "crea un README para el módulo de datos"
```

### `senior context`

**No llama a la API.** Muestra exactamente qué contexto se enviaría al modelo: árbol de archivos detectados, diff de git, y totales aproximados de tokens/caracteres.

```bash
senior context
senior context --no-diff
```

### `senior init`

Crea el archivo de configuración por defecto en `~/.senior/config.yaml`.

## Contexto Automático

La herramienta detecta automáticamente:

- Nombre del proyecto (desde git o directorio)
- Rama git actual
- Últimos cambios (git diff)
- Archivos modificados
- Archivos Markdown prioritarios (README, AGENTS.md, CLAUDE.md, etc.)
- Stack tecnológico probable (Python, Node.js, Rust, Go, etc.)

### Archivos prioritarios (en orden)

```text
README.md
AGENTS.md
CLAUDE.md
OPENCODE.md
CONTEXT.md
docs/*.md
tickets/*.md
labs/*.md
```

## Límites de Contexto

Los límites se respetan de forma estricta:

- `max_files`: número máximo de archivos a enviar
- `max_chars_per_file`: cada archivo se trunca si excede este límite
- `max_total_chars`: presupuesto global (incluyendo git diff); los archivos se truncan para no excederlo

## Historial

Las respuestas se guardan opcionalmente en `.senior/history/` con formato:

```text
YYYYMMDD_HHMMSS_role.md
```

Usar `--no-save` para desactivar el guardado.

## Estructura del Proyecto

```text
senior_cli/
├── pyproject.toml
├── README.md
└── senior/
    ├── __init__.py
    ├── main.py
    ├── config.py
    ├── context_builder.py
    ├── providers/
    │   ├── __init__.py
    │   ├── base.py
    │   ├── openai_provider.py
    │   └── anthropic_provider.py
    └── prompts/
        ├── ask.md
        ├── quant.md
        ├── review.md
        └── doc.md
```

## Dependencias

```text
typer
rich
pyyaml
python-dotenv
openai
anthropic
gitpython
```

> **Nota:** DeepSeek usa el SDK de `openai` con `base_url` custom (`https://api.deepseek.com/v1`), no requiere un paquete adicional.

## Salida JSON (--json)

Todos los comandos (`ask`, `quant`, `review`, `doc`, `context`) soportan `--json` para integraciones machine-readable. En modo JSON:

- **stdout** contiene únicamente el JSON (respuesta + metadata)
- **stderr** contiene mensajes de progreso (Rich)
- Exit code 0 = éxito, exit code 1 = error (con JSON de error en stdout)

### Esquema de respuesta exitosa

```json
{
  "command": "ask",
  "success": true,
  "provider": "deepseek",
  "model": "deepseek-reasoner",
  "fallback_used": false,
  "project": "mi_proyecto",
  "git_branch": "main",
  "context_chars": 12345,
  "context_tokens_approx": 3086,
  "history_messages": 4,
  "response": "Respuesta del modelo...",
  "timestamp": "2026-08-15T18:57:06.627344"
}
```

### Esquema de error

```json
{
  "command": "ask",
  "error": "Descripción del error",
  "success": false,
  "timestamp": "2026-08-15T18:57:06.627344"
}
```

### Ejemplo de consumo desde Pi

```bash
python -m senior.main quant "critica esta estrategia" --json | jq .response
```

### Ejemplo: context --json

```bash
python -m senior.main context --json --no-diff
```

```json
{
  "command": "context",
  "success": true,
  "project": "senior_cli",
  "git_branch": "main",
  "stack_hints": ["Python"],
  "total_chars": 46421,
  "total_tokens_approx": 11605,
  "max_total_chars": 80000,
  "max_files": 5,
  "files": [
    {"path": "README.md", "chars": 4635, "truncated": false}
  ],
  "git_diff": null,
  "timestamp": "2026-08-15T18:57:06.627344"
}
```

## Política de Contexto y Seguridad

### Qué archivos se envían al LLM

SENIOR construye contexto automáticamente desde el directorio de trabajo:

1. **Archivos prioritarios** (por nombre): `README.md`, `AGENTS.md`, `CLAUDE.md`, `OPENCODE.md`, `CONTEXT.md`
2. **Glob patterns**: `docs/*.md`, `tickets/*.md`, `labs/*.md`
3. **Archivos modificados por Git**: archivos con cambios staged o unstaged
4. **Git diff**: diff de los últimos cambios (`git diff HEAD~1` o `git diff`)

### Límites estrictos

- **max_files**: 5 archivos máximo (configurable)
- **max_chars_per_file**: 20.000 caracteres por archivo (configurable)
- **max_total_chars**: 80.000 caracteres total incluyendo git diff (configurable)
- Archivos que exceden el límite se truncan automáticamente

### Filtro de seguridad

Los siguientes patrones **nunca** se incluyen en el contexto enviado al LLM:

| Patrón | Tipo |
|--------|------|
| `.env`, `.env.*` | Variables de entorno con secrets |
| `*.pem`, `*.key`, `*.p12`, `*.pfx` | Claves criptográficas |
| `secrets.*`, `*secret*`, `*credential*` | Archivos de secretos |
| `id_rsa`, `id_ed25519` | Claves SSH |
| `*.keystore`, `*.jks` | Keystores Java |
| `.npmrc`, `.pypirc`, `.netrc` | Credenciales de package managers |

### Auditoría con `senior context`

Antes de enviar cualquier consulta, ejecutar:

```bash
senior context              # ver contexto completo
senior context --json       # salida machine-readable
senior context --no-diff    # sin git diff
```

Esto muestra exactamente qué archivos, cuántos caracteres y tokens se enviarán.

### Cuándo usar cada comando desde Pi

| Comando | Cuándo usar |
|---------|-------------|
| `senior_ask` | Decisiones de arquitectura, debugging general, opiniones de diseño |
| `senior_quant` | Estrategias de trading, pricing de opciones, análisis cuantitativo BYMA/Merval |
| `senior_review` | Revisión crítica de un archivo específico antes de mergear |
| `senior_context` | Auditar contexto antes de consultar (no gasta tokens) |

### Flujo recomendado para Pi

1. **Auditar contexto primero**: el LLM llama `senior_context` para ver qué se enviará
2. **Consultar**: el LLM llama `senior_ask` o `senior_quant` con la pregunta
3. **Multi-turno**: usar `--project` y `--session` para mantener contexto entre consultas
4. **Revisar archivo**: el LLM llama `senior_review` con la ruta del archivo

### Reducir contexto

Si la consulta desde Pi no necesita contexto del proyecto (pregunta teórica):

```bash
# Desde la extensión, el LLM puede omitir contexto usando el comando directo
python -m senior.main ask "pregunta teórica" --json
```

El contexto siempre se construye desde el `cwd` del proyecto. Para consultas puramente teóricas, considerar ejecutar desde un directorio vacío.

## Notas

- La herramienta no guarda claves API en el código ni en archivos de configuración.
- `senior context` es la forma de auditar qué se envía antes de gastar tokens.
- Los archivos grandes se truncan automáticamente según los límites configurados.
- **Fallback automático:** si el proveedor principal (DeepSeek `deepseek-reasoner`) falla, se intenta automáticamente con OpenAI `gpt-4o`. Usar `--provider` para forzar un proveedor específico (en ese caso no hay fallback).
- **Modo JSON:** `--json` separa stdout (respuesta) de stderr (progreso). Incluye provider/modelo efectivo y metadata de contexto.
- **Filtro de seguridad:** `.env`, claves, secretos y credenciales nunca se envían al LLM.
