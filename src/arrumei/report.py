"""Human-friendly rendering of plans, results and summaries."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

from arrumei import __version__
from arrumei.console import Console
from arrumei.executor import ApplyResult
from arrumei.planner import ActionKind, Plan
from arrumei.scanner import SkippedFile
from arrumei.undo import UndoOutcome, UndoResult

_UNITS = ("B", "KB", "MB", "GB", "TB")
_MAX_SOURCE_WIDTH = 44


def format_size(num_bytes: int) -> str:
    """Format a size in bytes with Brazilian decimal notation.

    Args:
        num_bytes: Size in bytes.

    Returns:
        For example ``"512 B"`` or ``"12,3 MB"``.
    """
    size = float(num_bytes)
    for unit in _UNITS[:-1]:
        if abs(size) < 1024:
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}".replace(".", ",")
        size /= 1024
    return f"{size:.1f} {_UNITS[-1]}".replace(".", ",")


def plural(count: int, singular: str, plural_form: str) -> str:
    """Return ``"1 arquivo"`` / ``"3 arquivos"`` style text."""
    return f"{count} {singular if count == 1 else plural_form}"


def files(count: int) -> str:
    """Return a count of files in Portuguese."""
    return plural(count, "arquivo", "arquivos")


def render_header(console: Console, root: Path, *, mode: str, simulated: bool) -> None:
    """Print the title line and the target folder.

    Args:
        console: Output console.
        root: Target folder.
        mode: Label of the operation (e.g. ``ORGANIZAR``).
        simulated: Whether nothing will be changed.
    """
    title = console.style(f"arrumei {__version__}", "bold")
    if simulated:
        badge = console.style("SIMULAÇÃO", "yellow", "bold")
        note = console.style(" (nada será alterado)", "dim")
    else:
        badge = console.style(mode, "green", "bold")
        note = ""
    console.print(f"{title}  {badge}{note}")
    console.print(f"{console.style('Pasta:', 'dim')} {root}")


def render_plan(console: Console, plan: Plan) -> None:
    """Print the planned moves grouped by destination folder.

    Args:
        console: Output console.
        plan: Plan to show.
    """
    if plan.actions:
        width = min(
            max(len(action.file.relative.as_posix()) for action in plan.actions),
            _MAX_SOURCE_WIDTH,
        )
        arrow = console.style(console.arrow, "dim")
        for folder, actions in plan.grouped():
            console.print()
            count = console.style(f"({len(actions)})", "dim")
            console.print(f"{console.style(folder, 'bold', 'cyan')} {count}")
            for action in actions:
                color = "yellow" if action.kind is ActionKind.DUPLICATE else "green"
                source = action.file.relative.as_posix().ljust(width)
                line = f"  {source} {arrow} {console.style(action.destination.as_posix(), color)}"
                notes: list[str] = []
                if action.duplicate_of is not None:
                    notes.append(
                        console.style(f"duplicata de {action.duplicate_of.as_posix()}", "yellow")
                    )
                if action.renamed:
                    notes.append(console.style("renomeado", "magenta"))
                if console.verbose:
                    notes.append(console.style(format_size(action.file.size), "dim"))
                if notes:
                    separator = console.style(", ", "dim")
                    line += f"  {console.style('(', 'dim')}{separator.join(notes)}"
                    line += console.style(")", "dim")
                console.print(line)
    render_skipped(console, plan.skipped)


def render_skipped(console: Console, skipped: list[SkippedFile]) -> None:
    """Print files left untouched (the full list only in verbose mode).

    Args:
        console: Output console.
        skipped: Skipped files.
    """
    if not skipped:
        return
    console.print()
    counts = Counter(item.reason for item in skipped)
    detail = ", ".join(f"{reason.value}: {count}" for reason, count in counts.most_common())
    title = console.style(f"Ignorados ({len(skipped)})", "bold")
    console.print(f"{title} {console.style(detail, 'dim')}")
    if console.verbose:
        bullet = console.symbol("•", "-")
        for item in skipped:
            text = f"  {bullet} {item.relative.as_posix()} ({item.reason.value})"
            console.print(console.style(text, "dim"))
    else:
        console.print(console.style("  use --verbose para ver a lista", "dim"))


def _summary_rows(
    console: Console, plan: Plan, result: ApplyResult | None
) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = [("Analisados", files(plan.analyzed), "")]
    if result is None:
        to_move = f"{files(len(plan.actions))} ({format_size(plan.total_bytes)})"
        rows.append(("A mover", to_move, "green"))
    else:
        moved = f"{files(len(result.moved))} ({format_size(result.bytes_moved)})"
        rows.append(("Movidos", moved, "green"))
    duplicates = plan.duplicates
    if duplicates:
        where = ""
        if plan.options.move_duplicates:
            where = f" {console.arrow} {plan.rules.duplicates_folder}"
        rows.append(("Duplicatas", f"{files(len(duplicates))}{where}", "yellow"))
        freed = format_size(plan.duplicate_bytes)
        if plan.options.move_duplicates and result is not None:
            freed += f" (apague {plan.rules.duplicates_folder} após conferir)"
        rows.append(("Espaço liberável", freed, "yellow"))
    rows.append(("Ignorados", files(len(plan.skipped)), ""))
    if result is not None:
        rows.append(("Falhas", str(len(result.failures)), "red" if result.failures else ""))
    return rows


def render_summary(console: Console, plan: Plan, result: ApplyResult | None = None) -> None:
    """Print the final summary table.

    Args:
        console: Output console.
        plan: The plan that was shown or executed.
        result: Outcome of ``--apply``; ``None`` for a simulation.
    """
    console.print()
    console.print(console.style("Resumo", "bold"))
    rows = _summary_rows(console, plan, result)
    width = max(len(label) for label, _, _ in rows)
    for label, value, color in rows:
        styled = console.style(value, color) if color else value
        console.print(f"  {label.ljust(width)}  {styled}")


def render_failures(console: Console, result: ApplyResult) -> None:
    """Print the moves that failed.

    Args:
        console: Output console.
        result: Outcome of ``--apply``.
    """
    if not result.failures:
        return
    console.print()
    console.print(console.style(f"Falhas ({len(result.failures)})", "red", "bold"))
    mark = console.symbol("✗", "x")
    for failure in result.failures:
        source = failure.action.file.relative.as_posix()
        console.print(f"  {console.style(mark, 'red')} {source}: {failure.reason}")


def render_organize_footer(
    console: Console, plan: Plan, result: ApplyResult | None, *, target: str
) -> None:
    """Print the closing hints after organizing or simulating.

    Args:
        console: Output console.
        plan: The plan.
        result: Outcome of ``--apply``; ``None`` for a simulation.
        target: Folder as typed by the user, for copy-paste friendly hints.
    """
    console.print()
    if not plan.actions:
        console.print(console.style("Nada para organizar: a pasta já está arrumada.", "green"))
        return
    if result is None:
        if plan.duplicates and not plan.options.move_duplicates:
            folder = plan.rules.duplicates_folder
            hint = f"Dica: use --move-duplicates para separar duplicatas em {folder}."
            console.print(console.style(hint, "dim"))
        console.print(
            console.style("Simulação concluída: nada foi movido. ", "yellow")
            + "Para aplicar, rode de novo com "
            + console.style("--apply", "bold")
            + "."
        )
        return
    if result.journal_path is not None:
        log = result.journal_path.relative_to(plan.root).as_posix()
        console.print(f"{console.style('Log salvo em', 'dim')} {log}")
        command = console.style(f"arrumei undo {target}", "bold")
        console.print(f"{console.style('Para desfazer:', 'dim')} {command}")
    if result.failures:
        console.print(console.style("Concluído com falhas.", "red", "bold"))
    else:
        console.print(console.style("Pronto! Pasta arrumada.", "green", "bold"))


def render_undo(console: Console, result: UndoResult) -> None:
    """Print the outcome of ``undo``.

    Args:
        console: Output console.
        result: Outcome of the undo.
    """
    journal = result.journal
    started = _local_time(journal.started_at)
    console.print(
        f"{console.style('Execução:', 'dim')} {journal.id} "
        f"{console.style(f'({started}, {files(len(journal.entries))})', 'dim')}"
    )
    console.print()
    arrow = console.style(console.arrow, "dim")
    colors = {
        UndoOutcome.RESTORED: "green",
        UndoOutcome.RENAMED: "magenta",
        UndoOutcome.MISSING: "yellow",
        UndoOutcome.FAILED: "red",
    }
    width = min(max((len(item.current) for item in result.items), default=0), _MAX_SOURCE_WIDTH)
    for item in sorted(result.items, key=lambda entry: entry.original.casefold()):
        color = colors[item.outcome]
        target = item.final or item.original
        line = f"  {item.current.ljust(width)} {arrow} {console.style(target, color)}"
        if item.outcome is not UndoOutcome.RESTORED:
            reason = f": {item.reason}" if item.reason else ""
            line += "  " + console.style(f"({item.outcome.value}{reason})", color)
        console.print(line)

    console.print()
    console.print(console.style("Resumo", "bold"))
    verb = "A restaurar" if result.dry_run else "Restaurados"
    rows = [
        (verb, files(result.count(UndoOutcome.RESTORED) + result.count(UndoOutcome.RENAMED))),
        ("Com outro nome", files(result.count(UndoOutcome.RENAMED))),
        ("Não encontrados", files(result.count(UndoOutcome.MISSING))),
        ("Falhas", str(result.count(UndoOutcome.FAILED))),
    ]
    if not result.dry_run:
        rows.append(("Pastas removidas", str(len(result.removed_dirs))))
    width = max(len(label) for label, _ in rows)
    for label, value in rows:
        console.print(f"  {label.ljust(width)}  {value}")
    console.print()
    if result.dry_run:
        console.print(console.style("Simulação: nada foi alterado.", "yellow"))
    elif result.count(UndoOutcome.FAILED):
        console.print(
            console.style("Desfeito parcialmente; rode undo de novo após corrigir.", "red")
        )
    else:
        console.print(console.style("Pronto! Execução desfeita.", "green", "bold"))


def _local_time(iso_text: str) -> str:
    """Format an ISO timestamp in local time, or return it unchanged."""
    try:
        return datetime.fromisoformat(iso_text).astimezone().strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return iso_text
