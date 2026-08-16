"""Punto de entrada Typer CLI para SENIOR."""

from __future__ import annotations

import datetime as _dt
import json as _json
import sys as _sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.tree import Tree
from rich.syntax import Syntax

from .config import SeniorConfig
from .context_builder import ContextBuilder, BuiltContext, FileEntry
from .providers import get_provider
from .history import ChatHistory
from .graham import query_kb, GrahamResult
from .usage_tracker import check_limit, record_request

app = typer.Typer(
    name="senior",
    help="Consultor externo de alto nivel para OpenCode.",
    no_args_is_help=True,
)
console = Console()
_stderr_console = Console(stderr=True)


@dataclass
class ProviderResult:
    """Resultado de una llamada al provider con metadata."""
    response: str
    provider: str
    model: str
    fallback_used: bool = False
    error: Optional[str] = None

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

_PROMPTS_DIR = Path(__file__).parent / "prompts"


def _load_prompt(name: str) -> str:
    """Carga un prompt template desde prompts/<name>.md."""
    path = _PROMPTS_DIR / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"Prompt no encontrado: {path}")
    return path.read_text(encoding="utf-8")


def _build_context(config: SeniorConfig, project_dir: Optional[Path] = None) -> BuiltContext:
    """Construye contexto usando config y directorio actual o project_dir."""
    builder = ContextBuilder(config, project_dir=project_dir)
    return builder.build()


def _format_user_prompt(
    ctx: BuiltContext,
    user_question: str,
    extra_file: Optional[FileEntry] = None,
    graham_context: Optional[str] = None,
) -> str:
    """Compone el prompt del usuario con contexto + pregunta."""
    parts: list[str] = []

    parts.append("CONTEXTO DEL PROYECTO:")
    parts.append(f"- Proyecto: {ctx.project_name}")
    parts.append(f"- Rama: {ctx.git_branch}")
    if ctx.stack_hints:
        parts.append(f"- Stack: {', '.join(ctx.stack_hints)}")
    parts.append("")

    # Archivos de contexto
    if ctx.files:
        parts.append("ARCHIVOS RELEVANTES:")
        for fe in ctx.files:
            tag = " [truncado]" if fe.truncated else ""
            parts.append(f"### {fe.path} ({fe.chars} chars{tag})")
            parts.append("```")
            parts.append(fe.content)
            parts.append("```")
            parts.append("")
    else:
        parts.append("ARCHIVOS RELEVANTES: (ninguno detectado)")
        parts.append("")

    # Git diff
    if ctx.git_diff:
        parts.append("GIT DIFF (ultimos cambios):")
        parts.append("```diff")
        parts.append(ctx.git_diff)
        parts.append("```")
        parts.append("")

    # Archivo extra (para review)
    if extra_file:
        parts.append(f"ARCHIVO A REVISAR: {extra_file.path}")
        parts.append("```")
        parts.append(extra_file.content)
        parts.append("```")
        parts.append("")

    # Contexto de Graham KB
    if graham_context:
        parts.append(graham_context)
        parts.append("")

    parts.append("PREGUNTA:")
    parts.append(user_question)

    return "\n".join(parts)


def _call_provider(
    config: SeniorConfig,
    system_prompt: str,
    user_prompt: str,
    provider: Optional[str] = None,
    history_messages: Optional[list[dict[str, str]]] = None,
    json_mode: bool = False,
    command_name: str = "ask",
) -> ProviderResult:
    """
    Instancia el proveedor y ejecuta la llamada.
    Si falla el proveedor principal y hay fallback configurado, intenta el fallback.
    Retorna ProviderResult con response, provider, model y fallback_used.
    """
    # Control de costos: verificar limite diario
    limit_error = check_limit(config)
    if limit_error:
        if json_mode:
            _emit_json_error(command_name, limit_error)
        console.print(f"[red]Limite de costos:[/red] {limit_error}")
        raise typer.Exit(1)

    pname = provider or config.default_provider
    out = _stderr_console.print if json_mode else console.print

    # Construir cadena de proveedores a intentar: [principal] + [fallback]
    chain: list[str] = [pname]
    if not provider and config.fallback_provider and config.fallback_provider != pname:
        if config.cost.fallback_economic:
            chain.append(config.fallback_provider)

    last_error: Optional[Exception] = None
    for idx, current_name in enumerate(chain):
        is_fallback = idx > 0
        try:
            api_key = config.get_api_key(current_name)
            model = config.get_model(current_name)
            provider_cls = get_provider(current_name)
            instance = provider_cls(api_key=api_key, model=model)
            if is_fallback:
                out(f"[yellow]Proveedor '{chain[0]}' fallo. Usando fallback '{current_name}'...[/yellow]")
            response_text = instance.chat(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                history_messages=history_messages,
            )
            # Registrar uso auditable
            record_request(command_name, current_name, model)
            return ProviderResult(
                response=response_text,
                provider=current_name,
                model=model,
                fallback_used=is_fallback,
            )
        except Exception as exc:
            last_error = exc
            if is_fallback:
                raise
            continue

    if last_error:
        raise last_error
    raise RuntimeError("No se pudo completar la llamada a ningun proveedor.")


def _save_history(role: str, content: str) -> None:
    """Guarda la respuesta en .senior/history/ (archivo markdown)."""
    history_dir = Path.cwd() / ".senior" / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{ts}_{role}.md"
    filepath = history_dir / filename
    filepath.write_text(content, encoding="utf-8")


def _resolve_chat_session(
    project: Optional[str],
    session: Optional[str],
    user: Optional[str] = None,
) -> Optional[tuple[ChatHistory, int]]:
    """
    Resuelve proyecto y sesion de chat si se especifican.
    El user namespaced el proyecto para evitar mezcla entre usuarios.
    Retorna (ChatHistory, session_id) o None si no hay proyecto/sesion.
    """
    if not project:
        return None
    session_name = session or "default"
    # Namespace por usuario: dos usuarios pueden tener el mismo project sin mezclar
    if user:
        project_key = f"{user}/{project}"
    else:
        project_key = project
    chat = ChatHistory()
    _, sess = chat.resolve_session(project_key, session_name)
    return chat, sess.id


def _print_response(text: str) -> None:
    """Imprime la respuesta con formato Markdown rich."""
    console.print()
    console.print(Markdown(text))
    console.print()


def _emit_json(payload: dict[str, Any]) -> None:
    """Imprime JSON a stdout. Usado cuando --json esta activo."""
    _sys.stdout.write(_json.dumps(payload, ensure_ascii=False, indent=2))
    _sys.stdout.write("\n")
    _sys.stdout.flush()


def _emit_json_error(command: str, error: str, **extra: Any) -> None:
    """Imprime un error en formato JSON a stdout y termina con exit 1."""
    payload: dict[str, Any] = {
        "command": command,
        "error": error,
        "success": False,
        "timestamp": _dt.datetime.now().isoformat(),
    }
    payload.update(extra)
    _emit_json(payload)
    raise typer.Exit(1)


def _progress(msg: str, json_mode: bool = False) -> None:
    """Imprime mensaje de progreso. Va a stderr en modo JSON."""
    if json_mode:
        _stderr_console.print(f"[dim]{msg}[/dim]")
    else:
        console.print(f"[dim]{msg}[/dim]")


# ------------------------------------------------------------------
# Comandos
# ------------------------------------------------------------------


@app.command()
def ask(
    question: str = typer.Argument(..., help="Pregunta o consulta general."),
    provider: Optional[str] = typer.Option(
        None, "--provider", "-p", help="Proveedor a usar (deepseek, openai, anthropic)."
    ),
    project: Optional[str] = typer.Option(
        None, "--project", help="Proyecto de chat para contexto multi-turno."
    ),
    session: Optional[str] = typer.Option(
        None, "--session", help="Sesion de chat dentro del proyecto (default: 'default')."
    ),
    user: Optional[str] = typer.Option(
        None, "--user", help="Identidad del consultante (namespace del historial)."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Salida en formato JSON (machine-readable)."
    ),
    graham_context: Optional[str] = typer.Option(
        None, "--graham-context", help="Consultar KB de Graham por tema e incluir antecedentes en el prompt."
    ),
    project_dir: Optional[str] = typer.Option(
        None, "--project-dir", help="Directorio raiz del proyecto para construir contexto."
    ),
    save: bool = typer.Option(
        True, "--save/--no-save", help="Guardar respuesta en .senior/history/."
    ),
) -> None:
    """Consulta general al consultor senior."""
    config = SeniorConfig.load()
    _pdir = Path(project_dir) if project_dir else None
    ctx = _build_context(config, project_dir=_pdir)
    system_prompt = _load_prompt("ask")

    # Consultar KB de Graham si se solicita
    graham_text: Optional[str] = None
    graham_meta: Optional[dict] = None
    if graham_context:
        _progress(f"Consultando KB de Graham: '{graham_context}'...", json_output)
        gresult = query_kb(graham_context)
        graham_text = gresult.format_for_prompt()
        graham_meta = {
            "graham_query": gresult.query,
            "graham_hits": gresult.total_hits,
            "graham_truncado": gresult.truncado,
            "graham_version": gresult.version,
            "graham_error": gresult.error,
        }
        if gresult.success:
            _progress(f"KB de Graham: {gresult.total_hits} hits", json_output)
        else:
            _progress(f"KB de Graham error: {gresult.error}", json_output)

    user_prompt = _format_user_prompt(ctx, question, graham_context=graham_text)

    # Resolver sesion de chat si hay proyecto
    chat_session = _resolve_chat_session(project, session, user=user)
    history_messages = None
    if chat_session:
        chat, sess_id = chat_session
        history_messages = chat.build_history_messages(sess_id)
        if history_messages:
            _progress(f"Historial cargado: {len(history_messages)} mensajes previos", json_output)

    _progress("Enviando consulta al modelo...", json_output)
    try:
        result = _call_provider(config, system_prompt, user_prompt, provider, history_messages, json_mode=json_output, command_name="ask")
    except Exception as exc:
        if json_output:
            _emit_json_error("ask", str(exc))
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    if json_output:
        payload = {
            "command": "ask",
            "success": True,
            "provider": result.provider,
            "model": result.model,
            "fallback_used": result.fallback_used,
            "project": ctx.project_name,
            "project_dir": str(_pdir) if _pdir else None,
            "user": user,
            "git_branch": ctx.git_branch,
            "context_chars": ctx.total_chars,
            "context_tokens_approx": ctx.total_tokens_approx,
            "history_messages": len(history_messages) if history_messages else 0,
            "response": result.response,
            "timestamp": _dt.datetime.now().isoformat(),
        }
        if graham_meta:
            payload.update(graham_meta)
        _emit_json(payload)
    else:
        _print_response(result.response)

    # Guardar en chat history si hay proyecto
    if chat_session:
        chat, sess_id = chat_session
        chat.save_turn(sess_id, user_prompt, result.response)
        _progress(f"Turno guardado en proyecto '{project}' / sesion '{session or 'default'}'", json_output)

    if save:
        _save_history("ask", result.response)
        _progress("Respuesta guardada en .senior/history/", json_output)


@app.command()
def quant(
    question: str = typer.Argument(..., help="Consulta de trading cuantitativo."),
    provider: Optional[str] = typer.Option(
        None, "--provider", "-p", help="Proveedor a usar (deepseek, openai, anthropic)."
    ),
    project: Optional[str] = typer.Option(
        None, "--project", help="Proyecto de chat para contexto multi-turno."
    ),
    session: Optional[str] = typer.Option(
        None, "--session", help="Sesion de chat dentro del proyecto (default: 'default')."
    ),
    user: Optional[str] = typer.Option(
        None, "--user", help="Identidad del consultante (namespace del historial)."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Salida en formato JSON (machine-readable)."
    ),
    graham_context: Optional[str] = typer.Option(
        None, "--graham-context", help="Consultar KB de Graham por tema e incluir antecedentes en el prompt."
    ),
    project_dir: Optional[str] = typer.Option(
        None, "--project-dir", help="Directorio raiz del proyecto para construir contexto."
    ),
    save: bool = typer.Option(
        True, "--save/--no-save", help="Guardar respuesta en .senior/history/."
    ),
) -> None:
    """Consulta especializada en trading cuantitativo (BYMA / Merval)."""
    config = SeniorConfig.load()
    _pdir = Path(project_dir) if project_dir else None
    ctx = _build_context(config, project_dir=_pdir)
    system_prompt = _load_prompt("quant")

    # Consultar KB de Graham si se solicita
    graham_text: Optional[str] = None
    graham_meta: Optional[dict] = None
    if graham_context:
        _progress(f"Consultando KB de Graham: '{graham_context}'...", json_output)
        gresult = query_kb(graham_context, estrategia=True)
        graham_text = gresult.format_for_prompt()
        graham_meta = {
            "graham_query": gresult.query,
            "graham_hits": gresult.total_hits,
            "graham_truncado": gresult.truncado,
            "graham_version": gresult.version,
            "graham_error": gresult.error,
        }
        if gresult.success:
            _progress(f"KB de Graham: {gresult.total_hits} hits", json_output)
        else:
            _progress(f"KB de Graham error: {gresult.error}", json_output)

    user_prompt = _format_user_prompt(ctx, question, graham_context=graham_text)

    # Resolver sesion de chat si hay proyecto
    chat_session = _resolve_chat_session(project, session, user=user)
    history_messages = None
    if chat_session:
        chat, sess_id = chat_session
        history_messages = chat.build_history_messages(sess_id)
        if history_messages:
            _progress(f"Historial cargado: {len(history_messages)} mensajes previos", json_output)

    _progress("Enviando consulta quant al modelo...", json_output)
    try:
        result = _call_provider(config, system_prompt, user_prompt, provider, history_messages, json_mode=json_output, command_name="quant")
    except Exception as exc:
        if json_output:
            _emit_json_error("quant", str(exc))
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    if json_output:
        payload = {
            "command": "quant",
            "success": True,
            "provider": result.provider,
            "model": result.model,
            "fallback_used": result.fallback_used,
            "project": ctx.project_name,
            "project_dir": str(_pdir) if _pdir else None,
            "user": user,
            "git_branch": ctx.git_branch,
            "context_chars": ctx.total_chars,
            "context_tokens_approx": ctx.total_tokens_approx,
            "history_messages": len(history_messages) if history_messages else 0,
            "response": result.response,
            "timestamp": _dt.datetime.now().isoformat(),
        }
        if graham_meta:
            payload.update(graham_meta)
        _emit_json(payload)
    else:
        _print_response(result.response)

    # Guardar en chat history si hay proyecto
    if chat_session:
        chat, sess_id = chat_session
        chat.save_turn(sess_id, user_prompt, result.response)
        _progress(f"Turno guardado en proyecto '{project}' / sesion '{session or 'default'}'", json_output)

    if save:
        _save_history("quant", result.response)
        _progress("Respuesta guardada en .senior/history/", json_output)


@app.command()
def review(
    file_path: str = typer.Argument(..., help="Ruta del archivo a revisar."),
    provider: Optional[str] = typer.Option(
        None, "--provider", "-p", help="Proveedor a usar (deepseek, openai, anthropic)."
    ),
    project: Optional[str] = typer.Option(
        None, "--project", help="Proyecto de chat para contexto multi-turno."
    ),
    session: Optional[str] = typer.Option(
        None, "--session", help="Sesion de chat dentro del proyecto (default: 'default')."
    ),
    user: Optional[str] = typer.Option(
        None, "--user", help="Identidad del consultante (namespace del historial)."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Salida en formato JSON (machine-readable)."
    ),
    graham_context: Optional[str] = typer.Option(
        None, "--graham-context", help="Consultar KB de Graham por tema e incluir antecedentes en el prompt."
    ),
    project_dir: Optional[str] = typer.Option(
        None, "--project-dir", help="Directorio raiz del proyecto para construir contexto."
    ),
    save: bool = typer.Option(
        True, "--save/--no-save", help="Guardar respuesta en .senior/history/."
    ),
) -> None:
    """Revision critica de un archivo especifico."""
    config = SeniorConfig.load()
    _pdir = Path(project_dir) if project_dir else None
    builder = ContextBuilder(config, project_dir=_pdir)

    try:
        ctx, file_entry = builder.build_for_review(file_path)
    except FileNotFoundError as exc:
        if json_output:
            _emit_json_error("review", str(exc), file_path=file_path)
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    system_prompt = _load_prompt("review")

    # Consultar KB de Graham si se solicita
    graham_text: Optional[str] = None
    graham_meta: Optional[dict] = None
    if graham_context:
        _progress(f"Consultando KB de Graham: '{graham_context}'...", json_output)
        gresult = query_kb(graham_context)
        graham_text = gresult.format_for_prompt()
        graham_meta = {
            "graham_query": gresult.query,
            "graham_hits": gresult.total_hits,
            "graham_truncado": gresult.truncado,
            "graham_version": gresult.version,
            "graham_error": gresult.error,
        }
        if gresult.success:
            _progress(f"KB de Graham: {gresult.total_hits} hits", json_output)
        else:
            _progress(f"KB de Graham error: {gresult.error}", json_output)

    user_prompt = _format_user_prompt(ctx, f"Revisar el archivo: {file_path}", extra_file=file_entry, graham_context=graham_text)

    # Resolver sesion de chat si hay proyecto
    chat_session = _resolve_chat_session(project, session, user=user)
    history_messages = None
    if chat_session:
        chat, sess_id = chat_session
        history_messages = chat.build_history_messages(sess_id)
        if history_messages:
            _progress(f"Historial cargado: {len(history_messages)} mensajes previos", json_output)

    _progress(f"Revisando {file_entry.path} ({file_entry.chars} chars)...", json_output)
    try:
        result = _call_provider(config, system_prompt, user_prompt, provider, history_messages, json_mode=json_output, command_name="review")
    except Exception as exc:
        if json_output:
            _emit_json_error("review", str(exc), file_path=file_path)
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    if json_output:
        payload = {
            "command": "review",
            "success": True,
            "provider": result.provider,
            "model": result.model,
            "fallback_used": result.fallback_used,
            "file_path": file_entry.path,
            "file_chars": file_entry.chars,
            "project": ctx.project_name,
            "project_dir": str(_pdir) if _pdir else None,
            "user": user,
            "git_branch": ctx.git_branch,
            "context_chars": ctx.total_chars,
            "context_tokens_approx": ctx.total_tokens_approx,
            "history_messages": len(history_messages) if history_messages else 0,
            "response": result.response,
            "timestamp": _dt.datetime.now().isoformat(),
        }
        if graham_meta:
            payload.update(graham_meta)
        _emit_json(payload)
    else:
        _print_response(result.response)

    # Guardar en chat history si hay proyecto
    if chat_session:
        chat, sess_id = chat_session
        chat.save_turn(sess_id, user_prompt, result.response)
        _progress(f"Turno guardado en proyecto '{project}' / sesion '{session or 'default'}'", json_output)

    if save:
        _save_history("review", result.response)
        _progress("Respuesta guardada en .senior/history/", json_output)


@app.command()
def doc(
    instruction: str = typer.Argument(..., help="Instruccion de documentacion."),
    provider: Optional[str] = typer.Option(
        None, "--provider", "-p", help="Proveedor a usar (deepseek, openai, anthropic)."
    ),
    project: Optional[str] = typer.Option(
        None, "--project", help="Proyecto de chat para contexto multi-turno."
    ),
    session: Optional[str] = typer.Option(
        None, "--session", help="Sesion de chat dentro del proyecto (default: 'default')."
    ),
    user: Optional[str] = typer.Option(
        None, "--user", help="Identidad del consultante (namespace del historial)."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Salida en formato JSON (machine-readable)."
    ),
    project_dir: Optional[str] = typer.Option(
        None, "--project-dir", help="Directorio raiz del proyecto para construir contexto."
    ),
    save: bool = typer.Option(
        True, "--save/--no-save", help="Guardar respuesta en .senior/history/."
    ),
) -> None:
    """Generacion o mejora de documentacion en Markdown."""
    config = SeniorConfig.load()
    _pdir = Path(project_dir) if project_dir else None
    ctx = _build_context(config, project_dir=_pdir)
    system_prompt = _load_prompt("doc")
    user_prompt = _format_user_prompt(ctx, instruction)

    # Resolver sesion de chat si hay proyecto
    chat_session = _resolve_chat_session(project, session, user=user)
    history_messages = None
    if chat_session:
        chat, sess_id = chat_session
        history_messages = chat.build_history_messages(sess_id)
        if history_messages:
            _progress(f"Historial cargado: {len(history_messages)} mensajes previos", json_output)

    _progress("Generando documentacion...", json_output)
    try:
        result = _call_provider(config, system_prompt, user_prompt, provider, history_messages, json_mode=json_output, command_name="doc")
    except Exception as exc:
        if json_output:
            _emit_json_error("doc", str(exc))
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    if json_output:
        _emit_json({
            "command": "doc",
            "success": True,
            "provider": result.provider,
            "model": result.model,
            "fallback_used": result.fallback_used,
            "project": ctx.project_name,
            "project_dir": str(_pdir) if _pdir else None,
            "user": user,
            "git_branch": ctx.git_branch,
            "context_chars": ctx.total_chars,
            "context_tokens_approx": ctx.total_tokens_approx,
            "history_messages": len(history_messages) if history_messages else 0,
            "response": result.response,
            "timestamp": _dt.datetime.now().isoformat(),
        })
    else:
        _print_response(result.response)

    # Guardar en chat history si hay proyecto
    if chat_session:
        chat, sess_id = chat_session
        chat.save_turn(sess_id, user_prompt, result.response)
        _progress(f"Turno guardado en proyecto '{project}' / sesion '{session or 'default'}'", json_output)

    if save:
        _save_history("doc", result.response)
        _progress("Respuesta guardada en .senior/history/", json_output)


@app.command()
def context(
    show_diff: bool = typer.Option(
        True, "--diff/--no-diff", help="Mostrar el diff de git completo."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Salida en formato JSON (machine-readable)."
    ),
    project_dir: Optional[str] = typer.Option(
        None, "--project-dir", help="Directorio raiz del proyecto para construir contexto."
    ),
) -> None:
    """
    Muestra el contexto que se enviaria al modelo.
    No realiza ninguna llamada a la API.
    """
    config = SeniorConfig.load()
    _pdir = Path(project_dir) if project_dir else None
    ctx = _build_context(config, project_dir=_pdir)

    if json_output:
        _emit_json({
            "command": "context",
            "success": True,
            "project": ctx.project_name,
            "project_dir": str(_pdir) if _pdir else None,
            "git_branch": ctx.git_branch,
            "stack_hints": ctx.stack_hints,
            "total_chars": ctx.total_chars,
            "total_tokens_approx": ctx.total_tokens_approx,
            "max_total_chars": config.limits.max_total_chars,
            "max_files": config.limits.max_files,
            "files": [
                {"path": fe.path, "chars": fe.chars, "truncated": fe.truncated}
                for fe in ctx.files
            ],
            "git_diff": ctx.git_diff if show_diff else None,
            "timestamp": _dt.datetime.now().isoformat(),
        })
        return

    # Panel de resumen
    summary = ctx.render_summary()
    console.print()
    console.print(Panel(summary, title="[bold cyan]SENIOR Context Audit[/bold cyan]", border_style="cyan"))

    # Arbol de archivos
    console.print()
    tree = Tree("[bold]Archivos detectados[/bold]")
    for fe in ctx.files:
        label = f"{fe.path} "
        if fe.truncated:
            label += f"[yellow]({fe.chars} chars, truncado)[/yellow]"
        else:
            label += f"[green]({fe.chars} chars)[/green]"
        tree.add(label)
    if not ctx.files:
        tree.add("[dim](sin archivos detectados)[/dim]")
    console.print(tree)

    # Git diff
    console.print()
    if show_diff and ctx.git_diff:
        console.print("[bold]Git Diff:[/bold]")
        syntax = Syntax(ctx.git_diff, "diff", theme="monokai", line_numbers=False)
        console.print(syntax)
    elif not ctx.git_diff:
        console.print("[dim]Git diff: (no disponible o sin cambios)[/dim]")

    # Totales
    console.print()
    console.print(
        Panel(
            f"[bold]Total aproximado:[/bold] {ctx.total_chars} caracteres "
            f"~ {ctx.total_tokens_approx} tokens\n"
            f"[bold]Limite configurado:[/bold] {config.limits.max_total_chars} caracteres "
            f"({config.limits.max_files} archivos max)",
            title="[bold]Estimacion de costo[/bold]",
            border_style="yellow",
        )
    )
    console.print()


@app.command()
def graham(
    tema: str = typer.Argument(..., help="Tema a buscar en el KB de Graham."),
    dirs: Optional[str] = typer.Option(
        None, "--dir", help="Subdirectorios del KB separados por coma (ej: 05_estrategias,08_resultados)."
    ),
    estrategia: bool = typer.Option(
        False, "--estrategia", help="Alias para buscar en estrategias+hipotesis+experimentos."
    ),
    proyecto: bool = typer.Option(
        False, "--proyecto", help="Alias para buscar en resultados+decisiones+logs."
    ),
    max_results: int = typer.Option(
        10, "--max-results", help="Maximo de documentos a retornar (1-50)."
    ),
    max_chars: int = typer.Option(
        3000, "--max-chars", help="Limite de chars por snippet."
    ),
    no_snippet: bool = typer.Option(
        False, "--no-snippet", help="Solo metadata, sin snippet de contenido."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Salida en formato JSON (machine-readable)."
    ),
) -> None:
    """
    Consulta read-only el KB canonico de Graham en .89 via SSH.
    No llama a ningun LLM. Solo busca antecedentes.
    """
    _progress(f"Consultando KB de Graham: '{tema}'...", json_output)

    dir_list = dirs.split(",") if dirs else None
    gresult = query_kb(
        tema=tema,
        dirs=dir_list,
        estrategia=estrategia,
        proyecto=proyecto,
        max_results=max_results,
        max_chars=max_chars,
        snippet=not no_snippet,
    )

    if json_output:
        if gresult.success:
            _emit_json({
                "command": "graham",
                "success": True,
                "query": gresult.query,
                "total_hits": gresult.total_hits,
                "truncado": gresult.truncado,
                "version": gresult.version,
                "resultados": gresult.resultados,
                "timestamp": _dt.datetime.now().isoformat(),
            })
        else:
            _emit_json_error("graham", gresult.error or "Error desconocido", query=tema)
    else:
        if gresult.success:
            console.print()
            console.print(Panel(
                f"[bold]Query:[/bold] {gresult.query}\n"
                f"[bold]Hits:[/bold] {gresult.total_hits}"
                f" {'(truncado)' if gresult.truncado else ''}\n"
                f"[bold]Version:[/bold] {gresult.version}",
                title="[bold cyan]KB de Graham[/bold cyan]",
                border_style="cyan",
            ))
            console.print()
            for r in gresult.resultados:
                archivo = r.get("archivo", "?")
                titulo = r.get("titulo", "") or archivo
                commit = r.get("commit", "")
                commit_fecha = r.get("commit_fecha", "")
                tags = r.get("tags", [])
                snippet = r.get("snippet", "")

                console.print(f"[bold]### {titulo}[/bold]")
                console.print(f"[dim]Archivo: {archivo}[/dim]")
                if commit:
                    console.print(f"[dim]Commit: {commit} ({commit_fecha})[/dim]")
                if tags:
                    console.print(f"[dim]Tags: {', '.join(tags)}[/dim]")
                console.print()
                if snippet:
                    console.print(Markdown(snippet[:2000]))
                console.print()
                console.print("[dim]---[/dim]")
                console.print()
        else:
            console.print(f"[red]Error:[/red] {gresult.error}")
            raise typer.Exit(1)


@app.command()
def init() -> None:
    """Crea el archivo de configuracion por defecto en ~/.senior/config.yaml."""
    import yaml

    config_dir = Path.home() / ".senior"
    config_dir.mkdir(parents=True, exist_ok=True)
    config_path = config_dir / "config.yaml"

    if config_path.exists():
        console.print(f"[yellow]Ya existe:[/yellow] {config_path}")
        raise typer.Exit(0)

    default_config = {
        "default_provider": "deepseek",
        "default_model": "deepseek-reasoner",
        "fallback_provider": "openai",
        "providers": {
            "deepseek": {
                "api_key_env": "DEEPSEEK_API_KEY",
                "model": "deepseek-reasoner",
            },
            "openai": {
                "api_key_env": "OPENAI_API_KEY",
                "model": "gpt-4o",
            },
            "anthropic": {
                "api_key_env": "ANTHROPIC_API_KEY",
                "model": "claude-opus-4-20250514",
            },
        },
        "limits": {
            "max_files": 5,
            "max_chars_per_file": 20000,
            "max_total_chars": 80000,
        },
        "context": {
            "include_git_diff": True,
            "include_readme": True,
            "include_modified_files": True,
        },
        "security": {
            "sensitive_patterns": [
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
            ],
        },
        "cost": {
            "max_requests_per_day": None,
            "fallback_economic": True,
        },
    }

    with open(config_path, "w", encoding="utf-8") as f:
        yaml.dump(default_config, f, default_flow_style=False, allow_unicode=True)

    console.print(f"[green]Configuracion creada:[/green] {config_path}")
    console.print("[dim]Edita el archivo para configurar tu modelo y API keys.[/dim]")


def main() -> None:
    """Entry point para el comando senior."""
    app()


if __name__ == "__main__":
    main()
