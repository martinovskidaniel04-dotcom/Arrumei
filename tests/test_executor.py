from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from arrumei import executor
from arrumei.config import Rules
from arrumei.errors import MoveError
from arrumei.executor import ApplyResult, MoveRecord, apply_plan, describe_error
from arrumei.fileops import safe_move
from arrumei.journal import JournalStore, RunStatus
from arrumei.planner import ActionKind, MoveAction, Options, Plan, build_plan

from .helpers import make, symlink_or_skip, tree
from .test_scanner import FakeProbe


def plan_for(root: Path, rules: Rules, **options: Any) -> Plan:
    return build_plan(root, rules, Options(**options), probe=FakeProbe())


def read_journal(result: ApplyResult) -> dict[str, Any]:
    assert result.journal_path is not None
    data: dict[str, Any] = json.loads(result.journal_path.read_text(encoding="utf-8"))
    return data


def test_apply_moves_files_and_writes_the_journal(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg", "abc")
    make(root, "nota.txt", "de")
    (root / "Imagens").mkdir()
    result = apply_plan(plan_for(root, rules))

    assert tree(root) == {"Imagens/foto.jpg", "Documentos/nota.txt"}
    assert result.failures == []
    assert result.bytes_moved == 5
    assert result.duplicates_moved == []
    data = read_journal(result)
    assert data["status"] == RunStatus.COMPLETED.value
    assert data["created_dirs"] == ["Documentos"]
    assert data["finished_at"]
    assert [(e["source"], e["destination"]) for e in data["entries"]] == [
        ("foto.jpg", "Imagens/foto.jpg"),
        ("nota.txt", "Documentos/nota.txt"),
    ]


def test_empty_plan_writes_nothing(root: Path, rules: Rules) -> None:
    result = apply_plan(plan_for(root, rules))
    assert result == ApplyResult()
    assert not (root / ".arrumei").exists()


def test_duplicates_are_moved_aside(root: Path, rules: Rules) -> None:
    make(root, "a.jpg", "mesmo")
    make(root, "b.jpg", "mesmo")
    os.utime(root / "b.jpg", (2_000_000_000, 2_000_000_000))
    result = apply_plan(plan_for(root, rules, move_duplicates=True))
    assert tree(root) == {"Imagens/a.jpg", "_Duplicados/b.jpg"}
    assert [record.kind for record in result.duplicates_moved] == [ActionKind.DUPLICATE]


def test_files_changed_after_planning_are_not_moved(root: Path, rules: Rules) -> None:
    make(root, "sumiu.jpg")
    make(root, "mudou.jpg", "antes")
    make(root, "virou-pasta.jpg")
    make(root, "ok.jpg")
    plan = plan_for(root, rules)
    (root / "sumiu.jpg").unlink()
    (root / "mudou.jpg").write_text("depois, maior")
    (root / "virou-pasta.jpg").unlink()
    (root / "virou-pasta.jpg").mkdir()

    result = apply_plan(plan)
    reasons = {f.action.file.relative.name: f.reason for f in result.failures}
    assert reasons == {
        "sumiu.jpg": "o arquivo não existe mais",
        "mudou.jpg": "o arquivo foi modificado desde a análise (em uso?)",
        "virou-pasta.jpg": "não é mais um arquivo comum",
    }
    assert [r.source.name for r in result.moved] == ["ok.jpg"]
    assert read_journal(result)["status"] == RunStatus.PARTIAL.value


def test_destination_created_after_planning_is_not_overwritten(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg", "minha")
    plan = plan_for(root, rules)
    make(root, "Imagens/foto.jpg", "de outro programa")
    result = apply_plan(plan)
    assert (root / "Imagens" / "foto.jpg").read_text() == "de outro programa"
    assert (root / "Imagens" / "foto (1).jpg").read_text() == "minha"
    assert result.moved[0].destination.as_posix() == "Imagens/foto (1).jpg"


def test_file_in_place_of_a_category_folder(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg")
    plan = plan_for(root, rules)
    make(root, "Imagens", "sou um arquivo")
    result = apply_plan(plan)
    assert "não é uma pasta" in result.failures[0].reason
    assert result.journal_path is None  # nothing was done, so nothing to undo
    assert not (root / ".arrumei" / "history").exists() or not any(
        (root / ".arrumei" / "history").iterdir()
    )


def test_category_folder_linking_outside_is_refused(
    root: Path, rules: Rules, tmp_path: Path
) -> None:
    outside = tmp_path / "fora"
    outside.mkdir()
    make(root, "foto.jpg")
    symlink_or_skip(root / "Imagens", outside, directory=True)
    result = apply_plan(plan_for(root, rules))
    assert "fora da pasta alvo" in result.failures[0].reason
    assert list(outside.iterdir()) == []
    assert (root / "foto.jpg").exists()


def test_move_errors_are_reported_and_the_run_continues(
    root: Path, rules: Rules, monkeypatch: pytest.MonkeyPatch
) -> None:
    make(root, "a.jpg")
    make(root, "b.jpg")

    def flaky_move(source: Path, destination: Path, *args: Any) -> Path:
        if source.name == "a.jpg":
            raise PermissionError(13, "Permission denied")
        return safe_move(source, destination, *args)

    monkeypatch.setattr(executor, "safe_move", flaky_move)
    calls: list[tuple[str, str | None]] = []

    def progress(action: MoveAction, record: MoveRecord | None, error: str | None) -> None:
        calls.append((action.file.relative.name, error))

    result = apply_plan(plan_for(root, rules), progress=progress)
    assert calls == [("a.jpg", "permissão negada ou arquivo em uso"), ("b.jpg", None)]
    assert len(result.failures) == 1
    assert tree(root) == {"a.jpg", "Imagens/b.jpg"}


def test_journal_is_saved_periodically_and_on_interruption(
    root: Path, rules: Rules, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(executor, "SAVE_EVERY", 1)
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        make(root, name)
    store = JournalStore(root)

    def interrupt_after_second(
        action: MoveAction, record: MoveRecord | None, error: str | None
    ) -> None:
        if action.file.relative.name == "b.jpg":
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        apply_plan(plan_for(root, rules), store=store, progress=interrupt_after_second)
    journal = store.latest_undoable()
    assert journal is not None
    assert journal.status is RunStatus.INTERRUPTED
    assert [entry.source for entry in journal.entries] == ["a.jpg", "b.jpg"]
    assert tree(root) == {"Imagens/a.jpg", "Imagens/b.jpg", "c.jpg"}


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (MoveError("motivo"), "motivo"),
        (PermissionError(13, "x"), "permissão negada ou arquivo em uso"),
        (OSError(28, "No space left on device"), "No space left on device"),
        (OSError("sem strerror"), "sem strerror"),
    ],
)
def test_describe_error(error: BaseException, expected: str) -> None:
    assert describe_error(error) == expected
