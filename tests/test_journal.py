from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from arrumei import journal as journal_module
from arrumei.errors import JournalError
from arrumei.journal import Journal, JournalEntry, JournalStore, RunStatus


def sample() -> Journal:
    return Journal(
        id="20260101T000000000000Z",
        started_at="2026-01-01T00:00:00+00:00",
        status=RunStatus.COMPLETED,
        options={"by_date": True},
        finished_at="2026-01-01T00:00:01+00:00",
        created_dirs=["Imagens"],
        entries=[JournalEntry("foto.jpg", "Imagens/foto.jpg", 10, "organize")],
    )


def test_round_trip() -> None:
    original = sample()
    assert Journal.from_dict(json.loads(json.dumps(original.to_dict()))) == original


def test_pending_entries_and_undoable() -> None:
    assert sample().is_undoable
    all_undone = sample()
    all_undone.entries[0].undone = True
    assert all_undone.pending_entries == []
    assert not all_undone.is_undoable
    marked = sample()
    marked.status = RunStatus.UNDONE
    assert not marked.is_undoable


def mutate(**changes: Any) -> dict[str, Any]:
    data = sample().to_dict()
    data.update(changes)
    return data


@pytest.mark.parametrize(
    "data",
    [
        [],
        mutate(version=99),
        mutate(status="desconhecido"),
        mutate(entries="nao-e-lista"),
        mutate(created_dirs=[1]),
        mutate(options=[]),
        {key: value for key, value in mutate().items() if key != "id"},
        mutate(entries=["texto"]),
        mutate(entries=[{"source": 1, "destination": "a", "size": 1, "kind": "organize"}]),
        mutate(entries=[{"source": "a", "destination": "b", "size": "1", "kind": "organize"}]),
    ],
)
def test_invalid_journals_are_rejected(data: object) -> None:
    with pytest.raises(JournalError):
        Journal.from_dict(data)


def test_store_start_save_load_and_history(root: Path) -> None:
    store = JournalStore(root)
    assert store.history() == []
    assert store.latest_undoable() is None

    journal = store.start({"recursive": False})
    path = store.path_for(journal)
    assert path.parent == root / ".arrumei" / "history"
    assert store.load(path).status is RunStatus.RUNNING
    assert store.latest_undoable() is None  # running but empty

    journal.entries.append(JournalEntry("a.txt", "Documentos/a.txt", 1, "organize"))
    store.save(journal)
    loaded = store.latest_undoable()
    assert loaded is not None
    assert loaded.id == journal.id
    assert not list(path.parent.glob("*.tmp"))

    store.discard(journal)
    assert store.history() == []


def test_store_generates_unique_ids(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = datetime(2026, 1, 1, tzinfo=timezone.utc)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> FrozenDatetime:
            return cls.fromtimestamp(fixed.timestamp(), tz)

    monkeypatch.setattr(journal_module, "datetime", FrozenDatetime)
    store = JournalStore(root)
    first, second, third = (store.start({}) for _ in range(3))
    assert second.id == f"{first.id}-1"
    assert third.id == f"{first.id}-2"


def test_latest_undoable_skips_undone_runs(root: Path) -> None:
    store = JournalStore(root)
    older = sample()
    store.save(older)
    newer = sample()
    newer.id = "20260102T000000000000Z"
    newer.status = RunStatus.UNDONE
    store.save(newer)
    latest = store.latest_undoable()
    assert latest is not None
    assert latest.id == older.id


def test_corrupted_journal_is_reported(root: Path) -> None:
    store = JournalStore(root)
    store.directory.mkdir(parents=True)
    (store.directory / "20260101T000000000000Z.json").write_text("{ quebrado", encoding="utf-8")
    with pytest.raises(JournalError, match="Não foi possível ler o log"):
        store.latest_undoable()
