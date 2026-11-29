from __future__ import annotations

from datetime import datetime
from pathlib import Path, PurePosixPath

from arrumei.config import Rules
from arrumei.planner import (
    UNKNOWN_DATE_FOLDER,
    ActionKind,
    MoveAction,
    NameAllocator,
    Options,
    Plan,
    build_plan,
    date_folder,
    find_duplicates,
)
from arrumei.scanner import FileInfo

from .helpers import make
from .test_scanner import FakeProbe

MAY_2023 = datetime(2023, 5, 15, 12, 0).timestamp()
JAN_2021 = datetime(2021, 1, 10, 12, 0).timestamp()


def plan_for(root: Path, rules: Rules, **options: object) -> Plan:
    return build_plan(root, rules, Options(**options), probe=FakeProbe())  # type: ignore[arg-type]


def destinations(plan: Plan) -> dict[str, str]:
    return {a.file.relative.as_posix(): a.destination.as_posix() for a in plan.actions}


def info(root: Path, relative: str, content: str, mtime: float) -> FileInfo:
    path = make(root, relative, content, mtime=mtime)
    return FileInfo(path, PurePosixPath(relative), path.stat().st_size, mtime)


def test_files_go_to_their_category(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg", "1")
    make(root, "relatorio.pdf", "22")
    make(root, "setup.exe", "333")
    plan = plan_for(root, rules)
    assert destinations(plan) == {
        "foto.jpg": "Imagens/foto.jpg",
        "relatorio.pdf": "Documentos/relatorio.pdf",
        "setup.exe": "Outros/setup.exe",
    }
    assert plan.analyzed == 3
    assert plan.total_bytes == 6
    assert [folder for folder, _ in plan.grouped()] == ["Imagens", "Documentos", "Outros"]
    assert all(a.kind is ActionKind.ORGANIZE and not a.renamed for a in plan.actions)


def test_planning_does_not_touch_the_disk(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg")
    plan_for(root, rules)
    assert sorted(p.name for p in root.iterdir()) == ["foto.jpg"]


def test_by_date_uses_the_modification_month(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg", mtime=MAY_2023)
    make(root, "nota.txt", mtime=JAN_2021)
    plan = plan_for(root, rules, by_date=True)
    assert destinations(plan) == {
        "foto.jpg": "Imagens/2023/05/foto.jpg",
        "nota.txt": "Documentos/2021/01/nota.txt",
    }


def test_date_folder_handles_impossible_timestamps() -> None:
    assert date_folder(MAY_2023) == PurePosixPath("2023/05")
    assert date_folder(1e20) == UNKNOWN_DATE_FOLDER


def test_existing_destination_gets_a_numeric_suffix(root: Path, rules: Rules) -> None:
    make(root, "Imagens/foto.jpg", "antiga")
    make(root, "Compactados/backup.tar.gz", "antigo")
    make(root, "foto.jpg", "nova")
    make(root, "backup.tar.gz", "novo")
    plan = plan_for(root, rules)
    assert destinations(plan) == {
        "foto.jpg": "Imagens/foto (1).jpg",
        "backup.tar.gz": "Compactados/backup (1).tar.gz",
    }
    assert all(action.renamed for action in plan.actions)


def test_conflicts_inside_the_plan_are_resolved(root: Path, rules: Rules) -> None:
    make(root, "viagem/foto.jpg", "1")
    make(root, "festa/foto.jpg", "22")
    plan = plan_for(root, rules, recursive=True)
    assert destinations(plan) == {
        "festa/foto.jpg": "Imagens/foto.jpg",
        "viagem/foto.jpg": "Imagens/foto (1).jpg",
    }


def test_name_allocator_ignores_case(root: Path) -> None:
    allocator = NameAllocator(root)
    assert allocator.allocate(PurePosixPath("Imagens/Foto.JPG")) == (
        PurePosixPath("Imagens/Foto.JPG"),
        False,
    )
    assert allocator.allocate(PurePosixPath("imagens/foto.jpg")) == (
        PurePosixPath("imagens/foto (1).jpg"),
        True,
    )


def test_find_duplicates_prefers_the_oldest_file(root: Path) -> None:
    newer = info(root, "foto (1).jpg", "mesmo", JAN_2021 + 100)
    older = info(root, "foto.jpg", "mesmo", JAN_2021)
    other = info(root, "outra.jpg", "outro", JAN_2021)  # same size, different content
    unique = info(root, "unica.jpg", "tamanho diferente", JAN_2021)
    index = find_duplicates([newer, older, other, unique])
    assert index.originals == {newer.relative: older.relative}
    assert index.hashed == 3  # the file with a unique size is never hashed


def test_find_duplicates_prefers_already_organized_files(root: Path) -> None:
    organized = info(root, "Imagens/foto.jpg", "igual", MAY_2023)
    candidate = info(root, "foto.jpg", "igual", JAN_2021)
    unrelated_reference = info(root, "Imagens/grande.jpg", "x" * 50, JAN_2021)
    index = find_duplicates([candidate], [organized, unrelated_reference])
    assert index.originals == {candidate.relative: organized.relative}


def test_find_duplicates_ignores_empty_and_unreadable_files(root: Path) -> None:
    empty_a = info(root, "a.txt", "", JAN_2021)
    empty_b = info(root, "b.txt", "", JAN_2021)
    c = info(root, "c.txt", "z", JAN_2021)
    d = info(root, "d.txt", "z", JAN_2021)

    def broken_hasher(path: Path) -> str:
        raise OSError("ilegível")

    assert find_duplicates([empty_a, empty_b]).originals == {}
    index = find_duplicates([c, d], hasher=broken_hasher)
    assert index.originals == {}
    assert index.hashed == 0


def test_duplicates_are_flagged_but_organized_by_default(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg", "igual", mtime=JAN_2021)
    make(root, "foto copia.jpg", "igual", mtime=MAY_2023)
    plan = plan_for(root, rules)
    assert destinations(plan) == {
        "foto copia.jpg": "Imagens/foto copia.jpg",
        "foto.jpg": "Imagens/foto.jpg",
    }
    [duplicate] = plan.duplicates
    assert duplicate.file.relative == PurePosixPath("foto copia.jpg")
    assert duplicate.duplicate_of == PurePosixPath("foto.jpg")
    assert duplicate.kind is ActionKind.ORGANIZE
    assert plan.duplicate_bytes == 5
    assert plan.hashed == 2


def test_move_duplicates_sends_them_to_the_duplicates_folder(root: Path, rules: Rules) -> None:
    make(root, "foto.jpg", "igual", mtime=JAN_2021)
    make(root, "foto copia.jpg", "igual", mtime=MAY_2023)
    plan = plan_for(root, rules, move_duplicates=True, by_date=True)
    assert destinations(plan) == {
        "foto copia.jpg": "_Duplicados/foto copia.jpg",
        "foto.jpg": "Imagens/2021/01/foto.jpg",
    }
    assert [folder for folder, _ in plan.grouped()] == ["Imagens", "_Duplicados"]
    assert plan.duplicates[0].kind is ActionKind.DUPLICATE


def test_options_to_dict() -> None:
    options = Options(by_date=True, ignore=("*.iso",))
    assert options.to_dict() == {
        "by_date": True,
        "recursive": False,
        "move_duplicates": False,
        "ignore": ["*.iso"],
    }


def test_grouped_puts_unknown_folders_last(root: Path, rules: Rules) -> None:
    plan = plan_for(root, rules)
    item = info(root, "a.bin", "x", JAN_2021)
    plan.actions = [
        MoveAction(item, PurePosixPath("Estranha/a.bin"), "Estranha"),
        MoveAction(item, PurePosixPath("Outros/a.bin"), "Outros"),
    ]
    assert [name for name, _ in plan.grouped()] == ["Outros", "Estranha"]


def test_custom_rules_drive_the_plan(root: Path) -> None:
    rules = Rules(categories={"Planilhas": frozenset({"csv"})})
    make(root, "a.csv")
    make(root, "b.bin")
    plan = plan_for(root, rules)
    assert destinations(plan) == {"a.csv": "Planilhas/a.csv", "b.bin": "Outros/b.bin"}
