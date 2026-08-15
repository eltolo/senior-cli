"""Punto de entrada Typer CLI para SENIOR."""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Optional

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

app = typer.Typer(
    name="senior",
    help="Consultor externo de alto nivel para OpenCode.",
    no_args_is_help=True,
)
console = Console()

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


def _build_context(config: SeniorConfig) -> BuiltContext:
    """Construye contexto usando config y directorio actual."""
    builder = ContextBuilder(config)
    return builder.build()


def _format_user_prompt(
    ctx: BuiltContext,
    user_question: str,
    extra_file: Optional[FileEntry] = None,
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

    parts.append("PREGUNTA:")
    parts.append(user_question)

    return "\n".join(parts)


def _call_provider(
    config: SeniorConfig,
    system_prompt: str,
    user_prompt: str,
    provider: Optional[str] = None,
    history_messages: Optional[list[dict[str, str]]] = None,
) -> str:
    """
    Instancia el proveedor y ejecuta la llamada.
    Si falla el proveedor principal y hay fallback configurado, intenta el fallback.
    """
    pname = provider or config.default_provider

    # Construir cadena de proveedores a intentar: [principal] + [fallback]
    chain: list[str] = [pname]
    if not provider and config.fallback_provider and config.fallback_provider != pname:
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
                console.print(f"[yellow]Proveedor '{chain[0]}' fallo. Usando fallback '{current_name}'...[/yellow]")
            return instance.chat(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                history_messages=history_messages,
            )
        except Exception as exc:
            last_error = exc
            if is_fallback:
                # El fallback tambien fallo
                raise
            # Si no es fallback, continuar al siguiente en la cadena
            continue

    # Si llegamos aqui, el primer proveedor fallo y no habia fallback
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
) -> Optional[tuple[ChatHistory, int]]:
    """
    Resuelve proyecto y sesion de chat si se especifican.
    Retorna (ChatHistory, session_id) o None si no hay proyecto/sesion.
    """
    if not project:
        return None
    session_name = session or "default"
    chat = ChatHistory()
    _, sess = chat.resolve_session(project, session_name)
    return chat, sess.id


def _print_response(text: str) -> None:
    """Imprime la respuesta con formato Markdown rich."""
    console.print()
    console.print(Markdown(text))
    console.print()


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
    save: bool = typer.Option(
        True, "--save/--no-save", help="Guardar respuesta en .senior/history/."
    ),
) -> None:
    """Consulta general al consultor senior."""
    config = SeniorConfig.load()
    ctx = _build_context(config)
    system_prompt = _load_prompt("ask")
    user_prompt = _format_user_prompt(ctx, question)

    # Resolver sesion de chat si hay proyecto
    chat_session = _resolve_chat_session(project, session)
    history_messages = None
    if chat_session:
        chat, sess_id = chat_session
        history_messages = chat.build_history_messages(sess_id)
        if history_messages:
            console.print(f"[dim]Historial cargado: {len(history_messages)} mensajes previos[/dim]")

    console.print("[dim]Enviando consulta al modelo...[/dim]")
    try:
        response = _call_provider(config, system_prompt, user_prompt, provider, history_messages)
    except Exception as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    _print_response(response)

    # Guardar en chat history si hay proyecto
    if chat_session:
        chat, sess_id = chat_session
        chat.save_turn(sess_id, user_prompt, response)
        console.print(f"[dim]Turno guardado en proyecto '{project}' / sesion '{session or 'default'}'[/dim]")

    if save:
        _save_history("ask", response)
        console.print("[dim]Respuesta guardada en .senior/history/[/dim]")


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
    save: bool = typer.Option(
        True, "--save/--no-save", help="Guardar respuesta en .senior/history/."
    ),
) -> None:
    """Consulta especializada en trading cuantitativo (BYMA / Merval)."""
    config = SeniorConfig.load()
    ctx = _build_context(config)
    system_prompt = _load_prompt("quant")
    user_prompt = _format_user_prompt(ctx, question)

    # Resolver sesion de chat si hay proyecto
    chat_session = _resolve_chat_session(project, session)
    history_messages = None
    if chat_session:
        chat, sess_id = chat_session
        history_messages = chat.build_history_messages(sess_id)
        if history_messages:
            console.print(f"[dim]Historial cargado: {len(history_messages)} mensajes previos[/dim]")

    console.print("[dim]Enviando consulta quant al modelo...[/dim]")
    try:
        response = _call_provider(config, system_prompt, user_prompt, provider, history_messages)
    except Exception as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    _print_response(response)

    # Guardar en chat history si hay proyecto
    if chat_session:
        chat, sess_id = chat_session
        chat.save_turn(sess_id, user_prompt, response)
        console.print(f"[dim]Turno guardado en proyecto '{project}' / sesion '{session or 'default'}'[/dim]")

    if save:
        _save_history("quant", response)
        console.print("[dim]Respuesta guardada en .senior/history/[/dim]")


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
    save: bool = typer.Option(
        True, "--save/--no-save", help="Guardar respuesta en .senior/history/."
    ),
) -> None:
    """Revision critica de un archivo especifico."""
    config = SeniorConfig.load()
    builder = ContextBuilder(config)

    try:
        ctx, file_entry = builder.build_for_review(file_path)
    except FileNotFoundError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    system_prompt = _load_prompt("review")
    user_prompt = _format_user_prompt(ctx, f"Revisar el archivo: {file_path}", extra_file=file_entry)

    # Resolver sesion de chat si hay proyecto
    chat_session = _resolve_chat_session(project, session)
    history_messages = None
    if chat_session:
        chat, sess_id = chat_session
        history_messages = chat.build_history_messages(sess_id)
        if history_messages:
            console.print(f"[dim]Historial cargado: {len(history_messages)} mensajes previos[/dim]")

    console.print(f"[dim]Revisando {file_entry.path} ({file_entry.chars} chars)...[/dim]")
    try:
        response = _call_provider(config, system_prompt, user_prompt, provider, history_messages)
    except Exception as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    _print_response(response)

    # Guardar en chat history si hay proyecto
    if chat_session:
        chat, sess_id = chat_session
        chat.save_turn(sess_id, user_prompt, response)
        console.print(f"[dim]Turno guardado en proyecto '{project}' / sesion '{session or 'default'}'[/dim]")

    if save:
        _save_history("review", response)
        console.print("[dim]Respuesta guardada en .senior/history/[/dim]")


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
    save: bool = typer.Option(
        True, "--save/--no-save", help="Guardar respuesta en .senior/history/."
    ),
) -> None:
    """Generacion o mejora de documentacion en Markdown."""
    config = SeniorConfig.load()
    ctx = _build_context(config)
    system_prompt = _load_prompt("doc")
    user_prompt = _format_user_prompt(ctx, instruction)

    # Resolver sesion de chat si hay proyecto
    chat_session = _resolve_chat_session(project, session)
    history_messages = None
    if chat_session:
        chat, sess_id = chat_session
        history_messages = chat.build_history_messages(sess_id)
        if history_messages:
            console.print(f"[dim]Historial cargado: {len(history_messages)} mensajes previos[/dim]")

    console.print("[dim]Generando documentacion...[/dim]")
    try:
        response = _call_provider(config, system_prompt, user_prompt, provider, history_messages)
    except Exception as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    _print_response(response)

    # Guardar en chat history si hay proyecto
    if chat_session:
        chat, sess_id = chat_session
        chat.save_turn(sess_id, user_prompt, response)
        console.print(f"[dim]Turno guardado en proyecto '{project}' / sesion '{session or 'default'}'[/dim]")

    if save:
        _save_history("doc", response)
        console.print("[dim]Respuesta guardada en .senior/history/[/dim]")


@app.command()
def context(
    show_diff: bool = typer.Option(
        True, "--diff/--no-diff", help="Mostrar el diff de git completo."
    ),
) -> None:
    """
    Muestra el contexto que se enviaria al modelo.
    No realiza ninguna llamada a la API.
    """
    config = SeniorConfig.load()
    ctx = _build_context(config)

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
