from __future__ import annotations

import errno
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from arrumei import fileops
from arrumei.errors import MoveError, UnsafePathError
from arrumei.fileops import (
    ensure_within,
    lexists,
    make_dirs,
    numbered_name,
    remove_empty_dirs,
    safe_move,
    split_name,
    to_relative,
)

from .helpers import make, symlink_or_skip


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("foto.jpg", ("foto", ".jpg")),
        ("backup.TAR.GZ", ("backup", ".TAR.GZ")),
        ("README", ("README", "")),
        ("minha.foto.png", ("minha.foto", ".png")),
    ],
)
def test_split_name(name: str, expected: tuple[str, str]) -> None:
    assert split_name(name) == expected


def test_numbered_name() -> None:
    assert numbered_name("foto.jpg", 2) == "foto (2).jpg"
    assert numbered_name("backup.tar.gz", 1) == "backup (1).tar.gz"
    assert numbered_name("LEIAME", 3) == "LEIAME (3)"


def test_lexists(root: Path) -> None:
    file = make(root, "a.txt")
    assert lexists(file)
    assert not lexists(root / "b.txt")
    assert not lexists(file / "dentro")  # NotADirectoryError
    symlink_or_skip(root / "quebrado", root / "inexistente")
    assert lexists(root / "quebrado")


def test_lexists_is_conservative_on_unknown_errors(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied(self: Path) -> Any:
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "lstat", denied)
    assert lexists(root / "x")


def test_ensure_within_accepts_relative_paths(root: Path) -> None:
    assert ensure_within(root, "Imagens/foto.jpg") == root / "Imagens" / "foto.jpg"
    assert ensure_within(root, PurePosixPath("a")) == root / "a"


@pytest.mark.parametrize("bad", ["../fora.txt", "a/../../fora.txt", "/etc/passwd", "", "."])
def test_ensure_within_rejects_escapes(root: Path, bad: str) -> None:
    with pytest.raises(UnsafePathError):
        ensure_within(root, bad)


def test_ensure_within_rejects_links_that_leave_the_root(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "fora"
    outside.mkdir()
    symlink_or_skip(root / "Imagens", outside, directory=True)
    with pytest.raises(UnsafePathError):
        ensure_within(root, "Imagens/foto.jpg")


def test_to_relative(root: Path) -> None:
    assert to_relative(root, root / "a" / "b.txt") == PurePosixPath("a/b.txt")


def test_make_dirs_reports_only_new_folders(root: Path) -> None:
    (root / "Imagens").mkdir()
    created = make_dirs(root, PurePosixPath("Imagens/2024/03"))
    assert created == [PurePosixPath("Imagens/2024"), PurePosixPath("Imagens/2024/03")]
    assert (root / "Imagens" / "2024" / "03").is_dir()
    assert make_dirs(root, PurePosixPath("Imagens/2024/03")) == []


def test_make_dirs_refuses_a_file_in_the_way(root: Path) -> None:
    make(root, "Imagens")
    with pytest.raises(MoveError, match="não é uma pasta"):
        make_dirs(root, PurePosixPath("Imagens"))


def test_safe_move_moves_the_file(root: Path) -> None:
    source = make(root, "foto.jpg", "conteudo")
    (root / "Imagens").mkdir()
    final = safe_move(source, root / "Imagens" / "foto.jpg")
    assert final == root / "Imagens" / "foto.jpg"
    assert final.read_text() == "conteudo"
    assert not source.exists()


def test_safe_move_never_overwrites(root: Path) -> None:
    make(root, "Imagens/foto.jpg", "antiga")
    make(root, "Imagens/foto (1).jpg", "outra")
    source = make(root, "foto.jpg", "nova")
    final = safe_move(source, root / "Imagens" / "foto.jpg")
    assert final.name == "foto (2).jpg"
    assert (root / "Imagens" / "foto.jpg").read_text() == "antiga"
    assert (root / "Imagens" / "foto (1).jpg").read_text() == "outra"
    assert final.read_text() == "nova"


def test_safe_move_keeps_compound_extensions(root: Path) -> None:
    make(root, "Compactados/backup.tar.gz", "a")
    source = make(root, "backup.tar.gz", "b")
    final = safe_move(source, root / "Compactados" / "backup.tar.gz")
    assert final.name == "backup (1).tar.gz"


def test_safe_move_copies_across_filesystems(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = make(root, "filme.mp4", "dados")
    original_replace = Path.replace

    def cross_device(self: Path, target: Any) -> Path:
        if self == source:
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return original_replace(self, target)

    monkeypatch.setattr(Path, "replace", cross_device)
    final = safe_move(source, root / "filme-movido.mp4")
    assert final.read_text() == "dados"
    assert not source.exists()


def test_safe_move_failure_leaves_everything_as_it_was(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = make(root, "foto.jpg", "dados")

    def denied(self: Path, target: Any) -> Path:
        raise PermissionError(13, "em uso")

    monkeypatch.setattr(Path, "replace", denied)
    with pytest.raises(PermissionError):
        safe_move(source, root / "destino.jpg")
    assert source.read_text() == "dados"
    assert not (root / "destino.jpg").exists()


def test_safe_move_skips_names_that_cannot_be_reserved(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (root / "foto.jpg").mkdir()  # a folder with the desired name
    source = make(root, "origem.jpg")
    original_touch = Path.touch

    def touch(self: Path, *args: Any, **kwargs: Any) -> None:
        if self.name == "foto.jpg":
            raise PermissionError(13, "is a directory (Windows)")
        original_touch(self, *args, **kwargs)

    monkeypatch.setattr(Path, "touch", touch)
    assert safe_move(source, root / "foto.jpg").name == "foto (1).jpg"


def test_safe_move_reraises_unexpected_reservation_errors(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = make(root, "origem.jpg")

    def touch(self: Path, *args: Any, **kwargs: Any) -> None:
        raise PermissionError(13, "read-only folder")

    monkeypatch.setattr(Path, "touch", touch)
    with pytest.raises(PermissionError):
        safe_move(source, root / "destino.jpg")
    assert source.exists()


def test_safe_move_gives_up_after_too_many_attempts(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fileops, "_MAX_ATTEMPTS", 2)
    make(root, "a.txt")
    make(root, "a (1).txt")
    with pytest.raises(MoveError, match="nome livre"):
        safe_move(make(root, "sub/a.txt"), root / "a.txt")


def test_remove_empty_dirs(root: Path) -> None:
    (root / "Imagens" / "2024" / "03").mkdir(parents=True)
    make(root, "Documentos/2024/manter.pdf")
    make(root, "arquivo-solto")
    removed = remove_empty_dirs(
        root,
        [
            "Imagens",
            "Imagens/2024",
            "Imagens/2024/03",
            "Documentos",
            "Documentos/2024",
            "nao-existe",
            "arquivo-solto",
            "../fora",
        ],
    )
    assert removed == [
        PurePosixPath("Imagens/2024/03"),
        PurePosixPath("Imagens/2024"),
        PurePosixPath("Imagens"),
    ]
    assert (root / "Documentos" / "2024" / "manter.pdf").exists()
