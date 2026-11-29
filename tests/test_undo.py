from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from arrumei import undo as undo_module
from arrumei.config import Rules
from arrumei.errors import JournalError, NothingToUndoError
from arrumei.executor import apply_plan
from arrumei.journal import JournalEntry, JournalStore, RunStatus
from arrumei.planner import Options, build_plan
from arrumei.undo import UndoOutcome, undo_last

from .helpers import make, tree
from .test_scanner import FakeProbe


def organize(root: Path, rules: Rules, **options: Any) -> None:
    plan = build_plan(root, rules, Options(**options), probe=FakeProbe())
    result = apply_plan(plan)
    assert result.failures == []


def test_undo_restores_files_and_removes_created_folders(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg", "a")
    make(root, "nota.txt", "b")
    make(root, "Imagens/antiga.jpg", "c")
    before = tree(root)
    organize(root, rules, by_date=True)
    assert tree(root) != before

    result = undo_last(root)
    assert tree(root) == before
    assert result.count(UndoOutcome.RESTORED) == 2
    assert not (root / "Documentos").exists()
    assert (root / "Imagens").is_dir()  # it existed before, so it stays
    removed = [d.as_posix() for d in result.removed_dirs]
    # Imagens/YYYY/MM, Imagens/YYYY, Documentos/YYYY/MM, Documentos/YYYY, Documentos
    assert len(removed) == 5
    assert removed[-1] == "Documentos"
    assert "Imagens" not in removed
    journal = result.journal
    assert journal.status is RunStatus.UNDONE
    assert journal.undone_at is not None


def test_undo_walks_back_through_history(root: Path, rules: Rules) -> None:
    make(root, "a.jpg")
    organize(root, rules)
    make(root, "b.pdf")
    organize(root, rules)
    assert tree(root) == {"Imagens/a.jpg", "Documentos/b.pdf"}

    undo_last(root)
    assert tree(root) == {"Imagens/a.jpg", "b.pdf"}
    undo_last(root)
    assert tree(root) == {"a.jpg", "b.pdf"}
    with pytest.raises(NothingToUndoError):
        undo_last(root)


def test_undo_restores_recursive_runs(root: Path, rules: Rules) -> None:
    make(root, "viagem/dia1/foto.jpg")
    organize(root, rules, recursive=True)
    (root / "viagem" / "dia1").rmdir()  # the user cleaned up the empty folder
    undo_last(root)
    assert tree(root) == {"viagem/dia1/foto.jpg"}


def test_dry_run_changes_nothing(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg")
    make(root, "nota.txt")
    organize(root, rules)
    make(root, "nota.txt", "novo arquivo com o mesmo nome")
    snapshot = tree(root)

    result = undo_last(root, dry_run=True)
    assert tree(root) == snapshot
    outcomes = {item.original: item.outcome for item in result.items}
    assert outcomes == {"foto.jpg": UndoOutcome.RESTORED, "nota.txt": UndoOutcome.RENAMED}
    assert result.dry_run
    assert JournalStore(root).latest_undoable() is not None


def test_occupied_original_location_gets_a_new_name(root: Path, rules: Rules) -> None:
    make(root, "nota.txt", "original")
    organize(root, rules)
    make(root, "nota.txt", "novo")
    result = undo_last(root)
    assert (root / "nota.txt").read_text() == "novo"
    assert (root / "nota (1).txt").read_text() == "original"
    assert result.items[0].outcome is UndoOutcome.RENAMED
    assert result.items[0].final == "nota (1).txt"


def test_missing_files_are_reported(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg")
    make(root, "nota.txt")
    organize(root, rules)
    (root / "Imagens" / "foto.jpg").unlink()
    result = undo_last(root)
    assert result.count(UndoOutcome.MISSING) == 1
    assert result.journal.status is RunStatus.UNDONE
    assert tree(root) == {"nota.txt"}


def test_tampered_journal_cannot_escape_the_folder(
    root: Path, tmp_path: Path, rules: Rules
) -> None:
    make(root, "foto.jpg")
    organize(root, rules)
    store = JournalStore(root)
    journal = store.latest_undoable()
    assert journal is not None
    journal.entries.append(JournalEntry("../fora.jpg", "Imagens/foto.jpg", 1, "organize"))
    store.save(journal)

    result = undo_last(root)
    assert result.count(UndoOutcome.FAILED) == 1
    assert not (tmp_path / "fora.jpg").exists()
    assert tree(root) == {"foto.jpg"}
    assert result.journal.status is RunStatus.COMPLETED  # the bad entry stays pending


def test_failed_moves_keep_the_run_undoable(
    root: Path, rules: Rules, monkeypatch: pytest.MonkeyPatch
) -> None:
    make(root, "foto.jpg")
    organize(root, rules)

    def denied(source: Path, destination: Path, *args: Any) -> Path:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(undo_module, "safe_move", denied)
    result = undo_last(root)
    assert result.items[0].outcome is UndoOutcome.FAILED
    assert result.items[0].reason == "permissão negada ou arquivo em uso"
    monkeypatch.undo()
    undo_last(root)
    assert tree(root) == {"foto.jpg"}


def test_folders_with_new_files_are_kept(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg")
    organize(root, rules)
    make(root, "Imagens/adicionada-depois.png")
    result = undo_last(root)
    assert result.removed_dirs == []
    assert tree(root) == {"foto.jpg", "Imagens/adicionada-depois.png"}


def test_nothing_to_undo_and_corrupted_logs(root: Path) -> None:
    with pytest.raises(NothingToUndoError, match="Nada para desfazer"):
        undo_last(root)
    store = JournalStore(root)
    store.directory.mkdir(parents=True)
    (store.directory / "99999999T000000000000Z.json").write_text("[]", encoding="utf-8")
    with pytest.raises(JournalError):
        undo_last(root)
