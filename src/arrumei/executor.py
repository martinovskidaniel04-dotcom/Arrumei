"""Applies a plan to disk, recording every move in the journal."""

from __future__ import annotations

import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from arrumei.errors import ArrumeiError, MoveError
from arrumei.fileops import ensure_within, make_dirs, safe_move, to_relative
from arrumei.journal import Journal, JournalEntry, JournalStore, RunStatus, utc_now
from arrumei.planner import ActionKind, MoveAction, Plan

#: The journal is flushed to disk every this many moves.
SAVE_EVERY = 25
_MTIME_TOLERANCE = 0.001


@dataclass(frozen=True)
class MoveRecord:
    """A move that was actually performed."""

    source: PurePosixPath
    destination: PurePosixPath
    size: int
    kind: ActionKind


@dataclass(frozen=True)
class MoveFailure:
    """A planned move that could not be performed."""

    action: MoveAction
    reason: str


@dataclass
class ApplyResult:
    """Outcome of applying a plan."""

    moved: list[MoveRecord] = field(default_factory=list)
    failures: list[MoveFailure] = field(default_factory=list)
    journal_path: Path | None = None

    @property
    def bytes_moved(self) -> int:
        """Total size of the files moved."""
        return sum(record.size for record in self.moved)

    @property
    def duplicates_moved(self) -> list[MoveRecord]:
        """Moves that set a duplicate aside."""
        return [record for record in self.moved if record.kind is ActionKind.DUPLICATE]


ProgressCallback = Callable[[MoveAction, MoveRecord | None, str | None], None]


def describe_error(exc: BaseException) -> str:
    """Turn an exception into a short, user-facing reason.

    Args:
        exc: The error raised while moving.

    Returns:
        A message in Portuguese.
    """
    if isinstance(exc, ArrumeiError):
        return str(exc)
    if isinstance(exc, PermissionError):
        return "permissão negada ou arquivo em uso"
    if isinstance(exc, OSError):
        return exc.strerror or str(exc)
    return str(exc)  # pragma: no cover - defensive


def apply_plan(
    plan: Plan,
    *,
    store: JournalStore | None = None,
    progress: ProgressCallback | None = None,
) -> ApplyResult:
    """Execute every action of ``plan``.

    Each file is re-checked right before moving; failures are collected and
    do not stop the run. The journal is saved periodically and always at the
    end, even on errors or ``Ctrl+C``, so the run can be undone.

    Args:
        plan: Plan to execute.
        store: Where to keep the journal (defaults to the plan's root).
        progress: Called after each action with the record or the error.

    Returns:
        What was moved and what failed.
    """
    result = ApplyResult()
    if not plan.actions:
        return result
    store = store if store is not None else JournalStore(plan.root)
    journal = store.start(plan.options.to_dict())
    result.journal_path = store.path_for(journal)
    status = RunStatus.INTERRUPTED
    try:
        for index, action in enumerate(plan.actions, start=1):
            try:
                record = _execute(plan, action, journal)
            except (OSError, ArrumeiError) as exc:
                reason = describe_error(exc)
                result.failures.append(MoveFailure(action, reason))
                if progress is not None:
                    progress(action, None, reason)
                continue
            result.moved.append(record)
            journal.entries.append(
                JournalEntry(
                    source=record.source.as_posix(),
                    destination=record.destination.as_posix(),
                    size=record.size,
                    kind=record.kind.value,
                )
            )
            if progress is not None:
                progress(action, record, None)
            if index % SAVE_EVERY == 0:
                store.save(journal)
        status = RunStatus.PARTIAL if result.failures else RunStatus.COMPLETED
    finally:
        journal.status = status
        journal.finished_at = utc_now()
        if journal.entries or journal.created_dirs:
            store.save(journal)
        else:
            store.discard(journal)
            result.journal_path = None
    return result


def _execute(plan: Plan, action: MoveAction, journal: Journal) -> MoveRecord:
    """Move one file after checking it did not change since the scan."""
    source = action.file.path
    try:
        st = source.stat(follow_symlinks=False)
    except FileNotFoundError:
        raise MoveError("o arquivo não existe mais") from None
    if not stat.S_ISREG(st.st_mode):
        raise MoveError("não é mais um arquivo comum")
    if st.st_size != action.file.size or abs(st.st_mtime - action.file.mtime) > _MTIME_TOLERANCE:
        raise MoveError("o arquivo foi modificado desde a análise (em uso?)")

    destination = ensure_within(plan.root, action.destination)
    for created in make_dirs(plan.root, action.destination.parent):
        journal.created_dirs.append(created.as_posix())
    final = safe_move(source, destination, plan.rules.compound_extensions)
    return MoveRecord(
        source=action.file.relative,
        destination=to_relative(plan.root, final),
        size=st.st_size,
        kind=action.kind,
    )
