"""Reverting the most recent run using its journal."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path, PurePosixPath

from arrumei.errors import ArrumeiError, NothingToUndoError
from arrumei.executor import describe_error
from arrumei.fileops import (
    ensure_within,
    lexists,
    make_dirs,
    remove_empty_dirs,
    safe_move,
    to_relative,
)
from arrumei.journal import Journal, JournalStore, RunStatus, utc_now


class UndoOutcome(Enum):
    """What happened to one journal entry."""

    RESTORED = "restaurado"
    RENAMED = "restaurado com outro nome"
    MISSING = "não encontrado"
    FAILED = "falhou"


@dataclass(frozen=True)
class UndoItem:
    """Result for one journal entry.

    Attributes:
        current: Where the file was (relative to the root).
        original: Where it originally was.
        outcome: What happened.
        final: Where it ended up, if it was moved.
        reason: Error message, for failures.
    """

    current: str
    original: str
    outcome: UndoOutcome
    final: str | None = None
    reason: str | None = None


@dataclass
class UndoResult:
    """Outcome of an undo."""

    journal: Journal
    dry_run: bool
    items: list[UndoItem] = field(default_factory=list)
    removed_dirs: list[PurePosixPath] = field(default_factory=list)

    def count(self, outcome: UndoOutcome) -> int:
        """Number of entries with the given outcome."""
        return sum(1 for item in self.items if item.outcome is outcome)


def undo_last(
    root: Path, *, dry_run: bool = False, store: JournalStore | None = None
) -> UndoResult:
    """Undo the most recent run in ``root`` that has not been undone yet.

    Files go back to their original location in reverse order. If that
    location is now taken, the file is restored as ``name (1).ext``; nothing
    is ever overwritten. Empty folders created by the run are removed.

    Args:
        root: Absolute, resolved target folder.
        dry_run: Only report what would be done.
        store: Journal store (defaults to the root's).

    Returns:
        What was (or would be) restored.

    Raises:
        NothingToUndoError: If there is no run to undo.
        JournalError: If the newest log is corrupted.
    """
    store = store if store is not None else JournalStore(root)
    journal = store.latest_undoable()
    if journal is None:
        raise NothingToUndoError(f"Nada para desfazer em {root}.")
    result = UndoResult(journal=journal, dry_run=dry_run)

    for entry in reversed(journal.pending_entries):
        try:
            current = ensure_within(root, entry.destination)
            original = ensure_within(root, entry.source)
        except ArrumeiError as exc:
            result.items.append(
                UndoItem(entry.destination, entry.source, UndoOutcome.FAILED, reason=str(exc))
            )
            continue
        if not lexists(current):
            result.items.append(UndoItem(entry.destination, entry.source, UndoOutcome.MISSING))
            if not dry_run:
                entry.undone = True
            continue
        if dry_run:
            outcome = UndoOutcome.RENAMED if lexists(original) else UndoOutcome.RESTORED
            result.items.append(UndoItem(entry.destination, entry.source, outcome, entry.source))
            continue
        try:
            make_dirs(root, PurePosixPath(entry.source).parent)
            final = safe_move(current, original)
        except (OSError, ArrumeiError) as exc:
            result.items.append(
                UndoItem(
                    entry.destination, entry.source, UndoOutcome.FAILED, reason=describe_error(exc)
                )
            )
            continue
        entry.undone = True
        final_rel = to_relative(root, final).as_posix()
        outcome = UndoOutcome.RESTORED if final_rel == entry.source else UndoOutcome.RENAMED
        result.items.append(UndoItem(entry.destination, entry.source, outcome, final_rel))

    if not dry_run:
        result.removed_dirs = remove_empty_dirs(root, journal.created_dirs)
        if not journal.pending_entries:
            journal.status = RunStatus.UNDONE
            journal.undone_at = utc_now()
        store.save(journal)
    return result
