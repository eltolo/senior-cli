# SENIOR CLI

Consultor externo de alto nivel para OpenCode. Permite realizar consultas puntuales a modelos de razonamiento avanzado (OpenAI, DeepSeek, Anthropic, NVIDIA NIM y gateway local) desde el entorno de desarrollo local, sin sustituir al modelo económico principal de codificación.

**Proveedor principal:** DeepSeek (`deepseek-reasoner`) con **fallback automático** a OpenAI (`gpt-4o`) si el principal falla. También soporta perfiles `nvidia-*` y `gateway` para rutas locales/alternativas.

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

security:
  sensitive_patterns:
    - ".env"
    - ".env.*"
    - "*.pem"
    - "*.key"
    # ... (ver lista completa con senior init)

cost:
  max_requests_per_day: null   # null = sin límite; un número entero lo activa
  fallback_economic: true      # si false, no hace fallback a proveedor más caro

# Política de cupo:
# - cuenta cuando la consulta ya fue aceptada y entra a procesamiento
# - no reintegra por timeout/fallo del provider
# - errores locales previos a consultar nada no consumen cupo
```

## Modalidad de trabajo con tickets

Cuando este repo se trabaja por tandas, la regla es:

1. Crear/actualizar el ticket en `tickets.json`.
2. Hacer un cambio por vez.
3. Ejecutar tests después de cada modificación.
4. Registrar el evento en `~/shared/bita/` como índice.
5. Cerrar el ticket solo con evidencia (tests + docs si aplica).

¿Por qué?
- trazabilidad: queda claro qué se hizo y por qué
- control de riesgo: evita mezclar fixes grandes
- auditabilidad: el estado vive en `tickets.json`, el detalle en docs y el índice en bita
- continuidad: otro agente puede retomar sin reconstruir contexto

Detalle operativo: `docs/proceso_tickets.md`.

## Comandos

### `senior ask`

Consulta general al consultor senior.

```bash
senior ask "¿esta arquitectura tiene sentido?"
senior ask "cómo debería estructurar el módulo de backtest" --provider anthropic
senior ask "diseña el módulo de datos" --project myapp --session design --user jorge
senior ask "¿patrón repository aquí?" --project-dir /home/user/myapp --graham-context "repository pattern"
```

### `senior quant`

Consulta especializada en trading cuantitativo (BYMA / Merval).
Carga automáticamente el contexto del **Graham bibliotecario** como base de memoria del ecosistema.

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
senior context --full-diff
senior context --project-dir /path/to/project --json
```

- `--full-diff` agrega el diff histórico (`HEAD~1`) además de los cambios actuales.
- Por defecto se priorizan solo los cambios actuales para ahorrar tokens.

### `senior graham`

Consulta read-only al Knowledge Base canónico de Graham (servidor remoto `.89`) sobre trading, estrategias e hipótesis. No hace llamada al LLM — solo busca documentos `.md` y devuelve metadata + snippets.

### `SENIOR API` + A2A relay

```bash
uvicorn server.senior_api:app --host 0.0.0.0 --port 8787
```

- `POST /a2a` acepta envelopes canónicos.
- Si `to_agent == "graham"`, el relay usa `GRAHAM_API_BASE` y hace polling remoto.
- El launcher canónico `S:/agentes/graham/launch_a2a.py` levanta ambos servicios juntos.

```bash
senior graham "pairs trading" --json
senior graham "triple ma" --estrategia --json
senior graham "GGAL" --proyecto --max-results 5 --json
senior graham "mean reversion" --no-snippet --json
```

**Opciones:**

| Flag | Descripción |
|------|-------------|
| `--estrategia` | Busca solo en estrategias + hipótesis + experimentos |
| `--proyecto` | Busca solo en resultados + decisiones + logs |
| `--max-results N` | Máximo de documentos (default 10, máx 50) |
| `--max-chars N` | Límite de chars por snippet (default 3000) |
| `--no-snippet` | Solo metadata, sin snippet de contenido |
| `--json` | Salida JSON machine-readable |

### `senior init`

Crea el archivo de configuración por defecto en `~/.senior/config.yaml`.

### `senior usage`

Muestra consumo diario e histórico de requests.

### `senior config-show`

Muestra la configuración activa.

### `senior --version`

Imprime la versión instalada.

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
tickets.json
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
    │   ├── anthropic_provider.py
    │   ├── nvidia_provider.py
    │   └── gateway_provider.py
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

> **Nota:** DeepSeek, NVIDIA NIM y el gateway local usan el SDK de `openai` con `base_url` custom (`https://api.deepseek.com/v1`, `https://integrate.api.nvidia.com/v1`, `http://127.0.0.1:4000/v1`). No requieren un paquete adicional.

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
| `senior_graham_search` | Buscar antecedentes en el KB de Graham antes de consultar (read-only, sin LLM) |

### Flujo recomendado para Pi

1. **Buscar antecedentes**: el LLM llama `senior_graham_search` para ver si hay investigación previa en el KB de Graham
2. **Auditar contexto**: el LLM llama `senior_context` con `--project-dir` para ver qué se enviará
3. **Consultar**: el LLM llama `senior_ask` o `senior_quant` con `--project-dir` y `--graham-context` si hay antecedentes relevantes
4. **Multi-turno**: usar `--project`, `--session` y `--user` para mantener contexto entre consultas
5. **Revisar archivo**: el LLM llama `senior_review` con la ruta del archivo y `--project-dir`

### Reducir contexto

Si la consulta desde Pi no necesita contexto del proyecto (pregunta teórica):

```bash
# Desde la extensión, el LLM puede omitir contexto usando el comando directo
python -m senior.main ask "pregunta teórica" --json
```

El contexto siempre se construye desde el `cwd` del proyecto. Para consultas puramente teóricas, considerar ejecutar desde un directorio vacío.

## Opciones adicionales

### `--user` (identidad del consultante)

Separa la identidad de quien pregunta del proyecto y la sesión. El historial se namespaced como `{user}/{project}` para que dos usuarios con el mismo `--project` no mezclen conversaciones.

```bash
senior ask "¿qué patrones usar?" --user jorge --project myapp --session design
senior ask "¿qué patrones usar?" --user agente_pi --project myapp --session design
```

### `--project-dir` (raíz del proyecto)

Construye el contexto desde un directorio explícito en lugar del `cwd`. Útil cuando Pi invoca SENIOR desde otro directorio.

```bash
senior ask "revisa la arquitectura" --project-dir /home/user/myapp --json
senior context --project-dir /home/user/myapp --json
```

### `--graham-context` (antecedentes del KB)

Consulta el KB de Graham por tema e incluye los resultados como antecedentes en el prompt, con fuente, fecha y commit.

```bash
senior ask "¿pairs trading en GGAL?" --graham-context "pairs trading GGAL" --json
senior quant "critica mi estrategia de mean reversion" --graham-context "mean reversion" --json
```

## Seguridad y Control de Costos

### Patrones sensibles configurables

Los patrones de archivos sensibles se configuran en `config.yaml` bajo `security.sensitive_patterns`. Los defaults excluyen `.env`, claves, secretos y credenciales. Se pueden agregar patrones propios:

```yaml
security:
  sensitive_patterns:
    - ".env"
    - "*.key"
    - "*.pem"
    - "my_custom_secret.*"
```

El filtro aplica tanto a la lista de archivos como al git diff.

### Control de costos

```yaml
cost:
  max_requests_per_day: 50       # límite diario de consultas
  fallback_economic: true         # si false, no hace fallback a proveedor más caro
```

- El contador se reinicia a medianoche
- Cada petición se registra en `.senior/usage.json` con fecha, comando y proveedor
- Al alcanzar el límite, SENIOR rechaza la petición con error claro en JSON y consola

## Notas

- La herramienta no guarda claves API en el código ni en archivos de configuración.
- `senior context` es la forma de auditar qué se envía antes de gastar tokens.
- Los archivos grandes se truncan automáticamente según los límites configurados.
- **Fallback automático:** si el proveedor principal (DeepSeek `deepseek-reasoner`) falla, se intenta automáticamente con OpenAI `gpt-4o`. Usar `--provider` para forzar un proveedor específico (en ese caso no hay fallback). Si `cost.fallback_economic` es `false`, no hay fallback.
- **Modo JSON:** `--json` separa stdout (respuesta) de stderr (progreso). Incluye provider/modelo efectivo, metadata de contexto, `user` y `project_dir`.
- **Filtro de seguridad:** `.env`, claves, secretos y credenciales nunca se envían al LLM. Patrones configurables en `config.yaml`.
- **Graham KB:** `senior graham` y `--graham-context` consultan read-only vía SSH al KB canónico en `.89`. Cada resultado incluye archivo, commit y fecha.
- **Control de costos:** `cost.max_requests_per_day` limita consultas diarias con log auditable en `.senior/usage.json`.
