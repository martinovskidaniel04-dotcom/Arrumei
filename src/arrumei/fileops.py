"""Filesystem primitives that never overwrite files nor leave the target folder."""

from __future__ import annotations

import contextlib
import errno
import os
import shutil
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from arrumei.errors import MoveError, UnsafePathError

#: Multi-part extensions kept together when numbering a file name.
COMPOUND_EXTENSIONS = (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst")
_MAX_ATTEMPTS = 10_000


def split_name(
    name: str, compound_extensions: Iterable[str] = COMPOUND_EXTENSIONS
) -> tuple[str, str]:
    """Split a file name into stem and extension.

    Args:
        name: File name, such as ``backup.tar.gz``.
        compound_extensions: Multi-part extensions (with leading dot) to keep
            together, longest first.

    Returns:
        ``(stem, extension)``, e.g. ``("backup", ".tar.gz")``.
    """
    lowered = name.lower()
    for extension in compound_extensions:
        if lowered.endswith(extension) and len(name) > len(extension):
            return name[: -len(extension)], name[-len(extension) :]
    suffix = PurePosixPath(name).suffix
    if suffix:
        return name[: -len(suffix)], suffix
    return name, ""


def numbered_name(
    name: str, number: int, compound_extensions: Iterable[str] = COMPOUND_EXTENSIONS
) -> str:
    """Return ``name`` with a ``(number)`` suffix before its extension.

    Args:
        name: Original file name.
        number: Counter to insert.
        compound_extensions: Multi-part extensions to keep together.

    Returns:
        For example ``foto (2).jpg``.
    """
    stem, extension = split_name(name, compound_extensions)
    return f"{stem} ({number}){extension}"


def lexists(path: Path) -> bool:
    """Tell whether anything (even a broken link) exists at ``path``.

    Args:
        path: Path to check.

    Returns:
        True if the path is taken.
    """
    try:
        path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True  # Unknown state: be conservative and treat it as taken.
    return True


def ensure_within(root: Path, relative: str | PurePosixPath) -> Path:
    """Join ``relative`` to ``root`` refusing anything that escapes ``root``.

    Args:
        root: The target folder (absolute).
        relative: POSIX-style relative path.

    Returns:
        The absolute path inside ``root``.

    Raises:
        UnsafePathError: If the path is absolute, uses ``..`` or resolves
            (through links) outside ``root``.
    """
    rel = PurePosixPath(relative)
    parts = rel.parts
    bad_part = any(part in ("", ".", "..") for part in parts)
    if os.name == "nt":  # pragma: no cover - Windows only
        bad_part = bad_part or any(":" in part or "\\" in part for part in parts)
    if not parts or rel.is_absolute() or bad_part:
        raise UnsafePathError(f"Caminho fora da pasta alvo recusado: {relative}")
    candidate = root.joinpath(*parts)
    if not candidate.resolve().is_relative_to(root.resolve()):
        raise UnsafePathError(f"Caminho fora da pasta alvo recusado: {relative}")
    return candidate


def to_relative(root: Path, path: Path) -> PurePosixPath:
    """Express ``path`` relative to ``root`` using forward slashes.

    Args:
        root: The target folder.
        path: A path inside ``root``.

    Returns:
        The relative POSIX path.
    """
    return PurePosixPath(path.relative_to(root).as_posix())


def make_dirs(root: Path, relative_dir: PurePosixPath) -> list[PurePosixPath]:
    """Create ``relative_dir`` under ``root`` and report what was created.

    Args:
        root: The target folder.
        relative_dir: Folder to create, relative to ``root``.

    Returns:
        Every folder that did not exist before, parents first.

    Raises:
        MoveError: If a path component exists but is not a real folder.
    """
    created: list[PurePosixPath] = []
    current_rel = PurePosixPath()
    for part in relative_dir.parts:
        current_rel = current_rel / part
        current = ensure_within(root, current_rel)
        try:
            current.mkdir()
        except FileExistsError:
            if current.is_symlink() or not current.is_dir():
                raise MoveError(f"'{current_rel}' já existe e não é uma pasta.") from None
            continue
        created.append(current_rel)
    return created


def safe_move(
    source: Path,
    destination: Path,
    compound_extensions: Iterable[str] = COMPOUND_EXTENSIONS,
) -> Path:
    """Move ``source`` to ``destination`` without ever overwriting a file.

    The destination name is first reserved atomically (exclusive creation);
    if it is taken, ``name (1).ext``, ``name (2).ext``... are tried. The
    reserved placeholder is then replaced by the source file. Moves across
    filesystems fall back to copy + delete.

    Args:
        source: Existing file to move.
        destination: Desired destination path (its folder must exist).
        compound_extensions: Multi-part extensions kept together when numbering.

    Returns:
        The final destination, which may differ from ``destination``.

    Raises:
        MoveError: If no free name could be found.
        OSError: If the move itself fails; the source is left untouched.
    """
    extensions = tuple(compound_extensions)
    for attempt in range(_MAX_ATTEMPTS):
        candidate = (
            destination
            if attempt == 0
            else destination.with_name(numbered_name(destination.name, attempt, extensions))
        )
        try:
            candidate.touch(exist_ok=False)
        except FileExistsError:
            continue
        except OSError:
            if lexists(candidate):
                continue
            raise
        try:
            _replace_or_copy(source, candidate)
        except BaseException:
            with contextlib.suppress(OSError):
                candidate.unlink()
            raise
        return candidate
    raise MoveError(f"Não há nome livre para '{destination.name}'.")


def _replace_or_copy(source: Path, target: Path) -> None:
    """Replace ``target`` (our placeholder) with ``source``."""
    try:
        source.replace(target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.copy2(source, target)
        source.unlink()


def remove_empty_dirs(
    root: Path, relative_dirs: Iterable[str | PurePosixPath]
) -> list[PurePosixPath]:
    """Remove the given folders when empty, deepest first.

    Args:
        root: The target folder.
        relative_dirs: Folders (relative to ``root``) that may be removed.

    Returns:
        The folders actually removed.
    """
    removed: list[PurePosixPath] = []
    unique = {PurePosixPath(item) for item in relative_dirs}
    for rel in sorted(unique, key=lambda item: (len(item.parts), item.as_posix()), reverse=True):
        try:
            path = ensure_within(root, rel)
        except UnsafePathError:
            continue
        if path.is_symlink() or not path.is_dir():
            continue
        try:
            path.rmdir()
        except OSError:
            continue
        removed.append(rel)
    return removed
