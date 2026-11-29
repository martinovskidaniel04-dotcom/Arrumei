from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from arrumei import scanner
from arrumei.config import Rules
from arrumei.errors import ArrumeiError
from arrumei.safety import OpenFileProbe
from arrumei.scanner import IgnoreMatcher, ScanResult, SkipReason, scan

from .helpers import make, symlink_or_skip


class FakeProbe(OpenFileProbe):
    """Reports a fixed set of file names as open."""

    def __init__(self, busy: set[str] | None = None) -> None:
        self.busy = busy or set()

    def is_open(self, path: Path) -> bool:
        return path.name in self.busy


def run_scan(root: Path, rules: Rules, **kwargs: Any) -> ScanResult:
    kwargs.setdefault("probe", FakeProbe())
    return scan(root, rules, **kwargs)


def names(items: list[Any]) -> list[str]:
    return [item.relative.as_posix() for item in items]


def skipped(result: ScanResult) -> dict[str, SkipReason]:
    return {item.relative.as_posix(): item.reason for item in result.skipped}


def test_non_recursive_scan_only_sees_top_level_files(root: Path, rules: Rules) -> None:
    make(root, "b.pdf", "pdf")
    make(root, "a.jpg", "jpg")
    make(root, "projeto/main.py")
    result = run_scan(root, rules)
    assert names(result.candidates) == ["a.jpg", "b.pdf"]
    first = result.candidates[0]
    assert first.path == root / "a.jpg"
    assert first.size == 3
    assert result.skipped == []


def test_recursive_scan_walks_subfolders(root: Path, rules: Rules) -> None:
    make(root, "a.jpg")
    make(root, "projeto/src/main.py")
    make(root, "projeto/.git/config")
    result = run_scan(root, rules, recursive=True)
    assert names(result.candidates) == ["a.jpg", "projeto/src/main.py"]


def test_managed_folders_are_references_not_candidates(root: Path, rules: Rules) -> None:
    make(root, "Imagens/2024/foto.jpg")
    make(root, "Imagens/.thumbs/oculto.jpg")
    make(root, "imagens-soltas/Imagens/nested.jpg")
    make(root, "_Duplicados/copia.jpg")
    make(root, "OUTROS/setup.exe")
    result = run_scan(root, rules, recursive=True)
    assert names(result.candidates) == ["imagens-soltas/Imagens/nested.jpg"]
    assert sorted(names(result.references)) == ["Imagens/2024/foto.jpg", "OUTROS/setup.exe"]


def test_hidden_system_and_partial_files_are_skipped(root: Path, rules: Rules) -> None:
    make(root, ".bashrc")
    make(root, "desktop.ini")
    make(root, "filme.mp4.crdownload")
    make(root, "filme2.mp4")
    make(root, "filme2.mp4.part")
    make(root, "~$relatorio.docx")
    make(root, "ok.txt")
    result = run_scan(root, rules)
    assert names(result.candidates) == ["ok.txt"]
    assert skipped(result) == {
        ".bashrc": SkipReason.HIDDEN,
        "desktop.ini": SkipReason.SYSTEM,
        "filme.mp4.crdownload": SkipReason.IN_USE,
        "filme2.mp4": SkipReason.IN_USE,
        "filme2.mp4.part": SkipReason.IN_USE,
        "~$relatorio.docx": SkipReason.IN_USE,
    }


def test_open_files_are_skipped(root: Path, rules: Rules) -> None:
    make(root, "aberto.docx")
    make(root, "fechado.docx")
    result = run_scan(root, rules, probe=FakeProbe({"aberto.docx"}))
    assert names(result.candidates) == ["fechado.docx"]
    assert skipped(result) == {"aberto.docx": SkipReason.IN_USE}


def test_default_probe_is_created(root: Path, rules: Rules) -> None:
    make(root, "a.txt")
    assert names(scan(root, rules).candidates) == ["a.txt"]


def test_ignore_patterns(root: Path, rules: Rules) -> None:
    make(root, "Filme.ISO")
    make(root, "notas.txt")
    make(root, "privado/segredo.txt")
    make(root, "trabalho/relatorio.pdf")
    make(root, "trabalho/foto.jpg")
    result = run_scan(
        root,
        rules,
        recursive=True,
        ignore=["*.iso", "privado/", ".\\trabalho/*.pdf"],
    )
    assert names(result.candidates) == ["notas.txt", "trabalho/foto.jpg"]
    assert skipped(result) == {
        "Filme.ISO": SkipReason.IGNORED,
        "trabalho/relatorio.pdf": SkipReason.IGNORED,
    }


def test_ignore_patterns_from_rules(root: Path) -> None:
    rules = Rules(categories={}, ignore=("*.torrent",))
    make(root, "linux.torrent")
    result = run_scan(root, rules)
    assert skipped(result) == {"linux.torrent": SkipReason.IGNORED}


def test_ignore_matcher_without_patterns() -> None:
    matcher = IgnoreMatcher(["", "  ", "/"])
    assert matcher.patterns == ()
    assert not matcher.matches(PurePosixPath("a.txt"))


def test_symlinks_are_never_followed(root: Path, rules: Rules, tmp_path: Path) -> None:
    outside = tmp_path / "fora"
    make(outside, "segredo.txt")
    symlink_or_skip(root / "atalho.txt", outside / "segredo.txt")
    symlink_or_skip(root / "pasta-link", outside, directory=True)
    result = run_scan(root, rules, recursive=True)
    assert result.candidates == []
    assert skipped(result) == {"atalho.txt": SkipReason.LINK, "pasta-link": SkipReason.LINK}


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs indisponíveis")
def test_special_files_are_skipped(root: Path, rules: Rules) -> None:
    os.mkfifo(root / "fila")
    result = run_scan(root, rules)
    assert skipped(result) == {"fila": SkipReason.SPECIAL}


def test_unreadable_subfolder_is_reported(
    root: Path, rules: Rules, monkeypatch: pytest.MonkeyPatch
) -> None:
    make(root, "trancada/a.txt")
    make(root, "b.txt")
    real_list = scanner._list_directory

    def fake_list(directory: Path) -> list[os.DirEntry[str]] | None:
        return None if directory.name == "trancada" else real_list(directory)

    monkeypatch.setattr(scanner, "_list_directory", fake_list)
    result = run_scan(root, rules, recursive=True)
    assert names(result.candidates) == ["b.txt"]
    assert skipped(result) == {"trancada": SkipReason.UNREADABLE}


def test_unreadable_root_is_an_error(
    root: Path, rules: Rules, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scanner, "_list_directory", lambda directory: None)
    with pytest.raises(ArrumeiError, match="Não foi possível ler"):
        run_scan(root, rules)


def test_list_directory_handles_errors(root: Path) -> None:
    assert scanner._list_directory(root / "nao-existe") is None


def test_entries_that_cannot_be_inspected_are_reported(
    root: Path, rules: Rules, monkeypatch: pytest.MonkeyPatch
) -> None:
    make(root, "estranho.txt")
    make(root, "normal.txt")
    make(root, "Imagens/estranho.jpg")
    make(root, "Imagens/ok.jpg")
    real_lstat = scanner._lstat

    def flaky(entry: os.DirEntry[str]) -> os.stat_result:
        if entry.name.startswith("estranho"):
            raise OSError(5, "I/O error")
        return real_lstat(entry)

    monkeypatch.setattr(scanner, "_lstat", flaky)
    result = run_scan(root, rules)
    assert names(result.candidates) == ["normal.txt"]
    assert names(result.references) == ["Imagens/ok.jpg"]
    assert skipped(result) == {"estranho.txt": SkipReason.UNREADABLE}


def test_links_and_special_entries_inside_references_are_ignored(
    root: Path, rules: Rules, tmp_path: Path
) -> None:
    make(root, "Imagens/real.jpg")
    symlink_or_skip(root / "Imagens" / "link.jpg", tmp_path)
    if hasattr(os, "mkfifo"):
        os.mkfifo(root / "Imagens" / "fila")
    result = run_scan(root, rules)
    assert names(result.references) == ["Imagens/real.jpg"]
