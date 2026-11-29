"""JSON execution log that makes every run reversible."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from arrumei import __version__
from arrumei.errors import JournalError

JOURNAL_VERSION = 1
STATE_DIR_NAME = ".arrumei"
HISTORY_DIR_NAME = "history"


def utc_now() -> str:
    """Return the current UTC time in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RunStatus(str, Enum):
    """Lifecycle of a run."""

    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    INTERRUPTED = "interrupted"
    UNDONE = "undone"


@dataclass
class JournalEntry:
    """One move performed by a run (paths relative to the target folder)."""

    source: str
    destination: str
    size: int
    kind: str
    undone: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable view."""
        return {
            "source": self.source,
            "destination": self.destination,
            "size": self.size,
            "kind": self.kind,
            "undone": self.undone,
        }

    @classmethod
    def from_dict(cls, data: object) -> JournalEntry:
        """Build an entry from parsed JSON.

        Args:
            data: Parsed JSON object.

        Returns:
            The entry.

        Raises:
            JournalError: If fields are missing or have the wrong type.
        """
        if not isinstance(data, Mapping):
            raise JournalError("entrada de log inválida")
        source, destination = data.get("source"), data.get("destination")
        size, kind, undone = data.get("size"), data.get("kind"), data.get("undone", False)
        if not (isinstance(source, str) and isinstance(destination, str)):
            raise JournalError("entrada de log sem origem/destino")
        if not isinstance(size, int) or not isinstance(kind, str) or not isinstance(undone, bool):
            raise JournalError("entrada de log com campos inválidos")
        return cls(source=source, destination=destination, size=size, kind=kind, undone=undone)


@dataclass
class Journal:
    """Log of a single run.

    Attributes:
        id: Sortable identifier (UTC timestamp), also the file name.
        started_at: ISO 8601 start time.
        status: Current status.
        options: Options used by the run.
        tool_version: arrumei version that wrote the log.
        finished_at: ISO 8601 end time.
        undone_at: ISO 8601 time of the undo.
        created_dirs: Folders created by the run, relative to the root.
        entries: Moves performed, in order.
    """

    id: str
    started_at: str
    status: RunStatus
    options: dict[str, Any] = field(default_factory=dict)
    tool_version: str = __version__
    finished_at: str | None = None
    undone_at: str | None = None
    created_dirs: list[str] = field(default_factory=list)
    entries: list[JournalEntry] = field(default_factory=list)

    @property
    def pending_entries(self) -> list[JournalEntry]:
        """Entries that have not been undone yet."""
        return [entry for entry in self.entries if not entry.undone]

    @property
    def is_undoable(self) -> bool:
        """Whether an undo would still restore something."""
        return self.status is not RunStatus.UNDONE and bool(self.pending_entries)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable view."""
        return {
            "version": JOURNAL_VERSION,
            "id": self.id,
            "tool_version": self.tool_version,
            "status": self.status.value,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "undone_at": self.undone_at,
            "options": self.options,
            "created_dirs": self.created_dirs,
            "entries": [entry.to_dict() for entry in self.entries],
        }

    @classmethod
    def from_dict(cls, data: object) -> Journal:
        """Build a journal from parsed JSON.

        Args:
            data: Parsed JSON object.

        Returns:
            The journal.

        Raises:
            JournalError: If the structure is invalid or the version unknown.
        """
        if not isinstance(data, Mapping):
            raise JournalError("o log não é um objeto JSON")
        version = data.get("version")
        if version != JOURNAL_VERSION:
            raise JournalError(f"versão de log não suportada: {version!r}")
        try:
            status = RunStatus(data["status"])
            raw_entries = data["entries"]
            raw_dirs = data.get("created_dirs", [])
            options = data.get("options", {})
            if not isinstance(raw_entries, list) or not isinstance(raw_dirs, list):
                raise JournalError("listas do log inválidas")
            if not isinstance(options, dict) or not all(isinstance(d, str) for d in raw_dirs):
                raise JournalError("campos do log inválidos")
            return cls(
                id=str(data["id"]),
                started_at=str(data["started_at"]),
                status=status,
                options=options,
                tool_version=str(data.get("tool_version", "")),
                finished_at=_optional_str(data.get("finished_at")),
                undone_at=_optional_str(data.get("undone_at")),
                created_dirs=list(raw_dirs),
                entries=[JournalEntry.from_dict(item) for item in raw_entries],
            )
        except (KeyError, ValueError) as exc:
            raise JournalError(f"campo ausente ou inválido: {exc}") from exc


def _optional_str(value: object) -> str | None:
    return None if value is None else str(value)


class JournalStore:
    """Reads and writes the logs kept in ``<root>/.arrumei/history``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.directory = root / STATE_DIR_NAME / HISTORY_DIR_NAME

    def start(self, options: Mapping[str, Any]) -> Journal:
        """Create and persist a new journal in the *running* state.

        Args:
            options: Options of the run, stored for reference.

        Returns:
            The new journal.
        """
        now = datetime.now(timezone.utc)
        base_id = now.strftime("%Y%m%dT%H%M%S%fZ")
        journal_id = base_id
        counter = 1
        while self.path_for_id(journal_id).exists():
            journal_id = f"{base_id}-{counter}"
            counter += 1
        journal = Journal(
            id=journal_id,
            started_at=now.isoformat(timespec="seconds"),
            status=RunStatus.RUNNING,
            options=dict(options),
        )
        self.save(journal)
        return journal

    def path_for_id(self, journal_id: str) -> Path:
        """Return the file that stores the journal ``journal_id``."""
        return self.directory / f"{journal_id}.json"

    def path_for(self, journal: Journal) -> Path:
        """Return the file that stores ``journal``."""
        return self.path_for_id(journal.id)

    def save(self, journal: Journal) -> Path:
        """Write ``journal`` atomically.

        Args:
            journal: Journal to persist.

        Returns:
            The file written.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.path_for(journal)
        temporary = path.with_name(f"{path.name}.tmp")
        text = json.dumps(journal.to_dict(), ensure_ascii=False, indent=2)
        temporary.write_text(f"{text}\n", encoding="utf-8")
        temporary.replace(path)
        return path

    def discard(self, journal: Journal) -> None:
        """Delete the file of a journal that recorded nothing."""
        self.path_for(journal).unlink(missing_ok=True)

    def load(self, path: Path) -> Journal:
        """Read a journal file.

        Args:
            path: File to read.

        Returns:
            The journal.

        Raises:
            JournalError: If the file cannot be read or parsed.
        """
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return Journal.from_dict(data)
        except (OSError, ValueError, JournalError) as exc:
            raise JournalError(f"Não foi possível ler o log '{path.name}': {exc}") from exc

    def history(self) -> list[Path]:
        """Return the journal files, oldest first."""
        if not self.directory.is_dir():
            return []
        return sorted(self.directory.glob("*.json"))

    def latest_undoable(self) -> Journal | None:
        """Return the most recent journal that can still be undone.

        Raises:
            JournalError: If a newer log is corrupted (it is never skipped).
        """
        for path in reversed(self.history()):
            journal = self.load(path)
            if journal.is_undoable:
                return journal
        return None
