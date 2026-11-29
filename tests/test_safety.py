from __future__ import annotations

import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from arrumei.errors import ArrumeiError, UnsafeTargetError
from arrumei.safety import (
    IO_REPARSE_TAG_MOUNT_POINT,
    IO_REPARSE_TAG_SYMLINK,
    OpenFileProbe,
    is_hidden,
    is_link,
    is_partial_download,
    is_system_file,
    linux_open_files,
    validate_target,
    windows_file_locked,
)

from .helpers import make, symlink_or_skip


def fake_stat(**fields: int) -> os.stat_result:
    return cast(os.stat_result, SimpleNamespace(**fields))


PLAIN = fake_stat()


@pytest.mark.parametrize(
    ("name", "st", "expected"),
    [
        (".bashrc", PLAIN, True),
        ("foto.jpg", PLAIN, False),
        ("foto.jpg", fake_stat(st_file_attributes=stat.FILE_ATTRIBUTE_HIDDEN), True),
        ("foto.jpg", fake_stat(st_flags=stat.UF_HIDDEN), True),
    ],
)
def test_is_hidden(name: str, st: os.stat_result, expected: bool) -> None:
    assert is_hidden(name, st) is expected


@pytest.mark.parametrize(
    ("name", "st", "expected"),
    [
        ("desktop.ini", PLAIN, True),
        ("Thumbs.db", PLAIN, True),
        ("$RECYCLE.BIN", PLAIN, True),
        ("notas.txt", PLAIN, False),
        ("notas.txt", fake_stat(st_file_attributes=stat.FILE_ATTRIBUTE_SYSTEM), True),
    ],
)
def test_is_system_file(name: str, st: os.stat_result, expected: bool) -> None:
    assert is_system_file(name, st) is expected


REPARSE = stat.FILE_ATTRIBUTE_REPARSE_POINT


@pytest.mark.parametrize(
    ("is_symlink", "st", "expected"),
    [
        (True, PLAIN, True),
        (False, PLAIN, False),
        (False, fake_stat(st_file_attributes=REPARSE, st_reparse_tag=IO_REPARSE_TAG_SYMLINK), True),
        (
            False,
            fake_stat(st_file_attributes=REPARSE, st_reparse_tag=IO_REPARSE_TAG_MOUNT_POINT),
            True,
        ),
        # OneDrive placeholders are reparse points too, but they are real files.
        (False, fake_stat(st_file_attributes=REPARSE, st_reparse_tag=0x9000001A), False),
    ],
)
def test_is_link(is_symlink: bool, st: os.stat_result, expected: bool) -> None:
    assert is_link(is_symlink, st) is expected


@pytest.mark.parametrize(
    ("name", "siblings", "expected"),
    [
        ("filme.mp4.crdownload", set(), True),
        ("filme.mp4.PART", set(), True),
        ("instalador.exe.download", set(), True),
        ("~$relatorio.docx", set(), True),
        (".~lock.planilha.ods#", set(), True),
        ("filme.mp4", {"filme.mp4.part"}, True),
        ("filme.mp4", {"filme.mp4"}, False),
        ("relatorio.docx", set(), False),
    ],
)
def test_is_partial_download(name: str, siblings: set[str], expected: bool) -> None:
    assert is_partial_download(name, siblings) is expected


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="usa /proc")
def test_linux_probe_detects_files_open_by_a_process(root: Path) -> None:
    busy = make(root, "baixando.iso")
    idle = make(root, "pronto.iso")
    with busy.open("rb"):
        probe = OpenFileProbe(root)
    assert probe.is_open(busy)
    assert not probe.is_open(idle)


@pytest.mark.skipif(sys.platform == "win32", reason="readlink usa outro formato no Windows")
def test_linux_open_files_with_fake_procfs(root: Path, tmp_path: Path) -> None:
    target = make(root, "video.mp4")
    outside = make(tmp_path, "fora.txt")
    fd_dir = tmp_path / "proc" / "123" / "fd"
    fd_dir.mkdir(parents=True)
    symlink_or_skip(fd_dir / "3", target)
    symlink_or_skip(fd_dir / "4", outside)
    (fd_dir / "5").write_text("not a link")
    (tmp_path / "proc" / "456").mkdir()  # process without a readable fd folder
    (tmp_path / "proc" / "self").mkdir()  # not a pid
    found = linux_open_files(root, tmp_path / "proc")
    assert found == frozenset({str(target)})


def test_linux_open_files_without_procfs(root: Path, tmp_path: Path) -> None:
    assert linux_open_files(root, tmp_path / "sem-proc") == frozenset()


def test_probe_on_platform_without_detection(root: Path) -> None:
    probe = OpenFileProbe(root, platform="darwin")
    assert not probe.is_open(make(root, "a.txt"))


def test_probe_on_windows_tries_to_open_the_file(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make(root, "a.docx")
    probe = OpenFileProbe(root, platform="win32")
    assert not probe.is_open(path)

    def locked(self: Path, *args: Any, **kwargs: Any) -> Any:
        raise PermissionError(13, "sharing violation")

    monkeypatch.setattr(Path, "open", locked)
    assert probe.is_open(path)


def test_windows_file_locked_other_errors_and_read_only(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read_only = make(root, "somente-leitura.txt")
    read_only.chmod(stat.S_IREAD)
    try:
        assert not windows_file_locked(read_only)
    finally:
        read_only.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert not windows_file_locked(root / "sumiu.txt")
    other = make(root, "b.txt")

    def broken(self: Path, *args: Any, **kwargs: Any) -> Any:
        raise OSError(5, "I/O error")

    monkeypatch.setattr(Path, "open", broken)
    assert not windows_file_locked(other)


def test_validate_target_accepts_a_normal_folder(root: Path) -> None:
    assert validate_target(root) == root.resolve()


def test_validate_target_rejects_missing_and_files(root: Path) -> None:
    with pytest.raises(ArrumeiError, match="não existe"):
        validate_target(root / "nada")
    with pytest.raises(ArrumeiError, match="não é uma pasta"):
        validate_target(make(root, "arquivo.txt"))


def test_validate_target_rejects_filesystem_root(root: Path) -> None:
    with pytest.raises(UnsafeTargetError, match="raiz"):
        validate_target(Path(root.anchor))


def test_validate_target_rejects_home(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))
    with pytest.raises(UnsafeTargetError, match="pessoal"):
        validate_target(root)


def test_validate_target_without_home(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_home(cls: type[Path]) -> Path:
        raise RuntimeError("no home")

    monkeypatch.setattr(Path, "home", classmethod(no_home))
    assert validate_target(root) == root
