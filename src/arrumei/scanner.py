"""Discovery of the files that are safe to organize."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import Enum
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

from arrumei.config import Rules, normalize_name
from arrumei.errors import ArrumeiError
from arrumei.safety import (
    OpenFileProbe,
    is_hidden,
    is_link,
    is_partial_download,
    is_system_file,
)


@dataclass(frozen=True)
class FileInfo:
    """A regular file found during the scan.

    Attributes:
        path: Absolute path.
        relative: Path relative to the target folder.
        size: Size in bytes.
        mtime: Modification time (seconds since the epoch).
    """

    path: Path
    relative: PurePosixPath
    size: int
    mtime: float


class SkipReason(Enum):
    """Why a file is left untouched."""

    HIDDEN = "oculto"
    SYSTEM = "arquivo de sistema"
    IN_USE = "em uso ou incompleto"
    LINK = "link simbólico"
    IGNORED = "ignorado por padrão"
    SPECIAL = "não é um arquivo comum"
    UNREADABLE = "sem acesso"


@dataclass(frozen=True)
class SkippedFile:
    """A file (or unreadable folder) that will not be moved."""

    relative: PurePosixPath
    reason: SkipReason


@dataclass
class ScanResult:
    """Outcome of scanning the target folder.

    Attributes:
        candidates: Files that can be organized.
        references: Files already inside managed folders; only used to
            recognize duplicates, never moved.
        skipped: Files left untouched, with the reason.
    """

    candidates: list[FileInfo] = field(default_factory=list)
    references: list[FileInfo] = field(default_factory=list)
    skipped: list[SkippedFile] = field(default_factory=list)


class IgnoreMatcher:
    """Case-insensitive glob matching against a file name or relative path."""

    def __init__(self, patterns: Iterable[str]) -> None:
        cleaned: list[str] = []
        for pattern in patterns:
            normalized = pattern.strip().replace("\\", "/")
            while normalized.startswith("./"):
                normalized = normalized[2:]
            normalized = normalized.rstrip("/")
            if normalized:
                cleaned.append(normalized.casefold())
        self.patterns = tuple(cleaned)

    def matches(self, relative: PurePosixPath) -> bool:
        """Tell whether ``relative`` matches any pattern.

        Args:
            relative: Path relative to the target folder.

        Returns:
            True if the name or the full relative path matches.
        """
        if not self.patterns:
            return False
        full = relative.as_posix().casefold()
        name = relative.name.casefold()
        return any(fnmatchcase(name, p) or fnmatchcase(full, p) for p in self.patterns)


def scan(
    root: Path,
    rules: Rules,
    *,
    recursive: bool = False,
    ignore: Sequence[str] = (),
    probe: OpenFileProbe | None = None,
) -> ScanResult:
    """Scan ``root`` for files to organize.

    Links are never followed, hidden folders are never entered and the
    folders managed by arrumei (categories, fallback and duplicates) are not
    reorganized; files inside them are only used as duplicate references.

    Args:
        root: Absolute, resolved target folder.
        rules: Effective rules (managed folders and ignore patterns).
        recursive: Also look inside subfolders.
        ignore: Extra glob patterns to leave untouched.
        probe: Detector of in-use files (created on demand).

    Returns:
        Candidates, references and skipped files, in a stable order.

    Raises:
        ArrumeiError: If the target folder cannot be read.
    """
    probe = probe if probe is not None else OpenFileProbe(root)
    matcher = IgnoreMatcher([*rules.ignore, *ignore])
    managed = rules.managed_folders
    duplicates_key = normalize_name(rules.duplicates_folder)
    result = ScanResult()
    pending: list[tuple[Path, PurePosixPath]] = [(root, PurePosixPath())]

    while pending:
        directory, rel_dir = pending.pop()
        at_root = not rel_dir.parts
        entries = _list_directory(directory)
        if entries is None:
            if at_root:
                raise ArrumeiError(f"Não foi possível ler a pasta {root}.")
            result.skipped.append(SkippedFile(rel_dir, SkipReason.UNREADABLE))
            continue
        siblings = frozenset(entry.name.lower() for entry in entries)

        for entry in entries:
            relative = rel_dir / entry.name
            path = Path(entry.path)
            try:
                st = _lstat(entry)
                linked = is_link(entry.is_symlink(), st)
            except OSError:
                result.skipped.append(SkippedFile(relative, SkipReason.UNREADABLE))
                continue
            if linked:
                result.skipped.append(SkippedFile(relative, SkipReason.LINK))
                continue
            if stat.S_ISDIR(st.st_mode):
                if is_hidden(entry.name, st) or is_system_file(entry.name, st):
                    continue
                key = normalize_name(entry.name)
                if at_root and key in managed:
                    if key != duplicates_key:
                        _collect_references(path, relative, result.references)
                    continue
                if recursive and not matcher.matches(relative):
                    pending.append((path, relative))
                continue

            reason = _skip_reason(entry.name, path, relative, st, siblings, matcher, probe)
            if reason is not None:
                result.skipped.append(SkippedFile(relative, reason))
            else:
                result.candidates.append(FileInfo(path, relative, st.st_size, st.st_mtime))

    result.candidates.sort(key=lambda item: item.relative.as_posix().casefold())
    result.skipped.sort(key=lambda item: item.relative.as_posix().casefold())
    return result


def _skip_reason(
    name: str,
    path: Path,
    relative: PurePosixPath,
    st: os.stat_result,
    siblings: frozenset[str],
    matcher: IgnoreMatcher,
    probe: OpenFileProbe,
) -> SkipReason | None:
    """Return why a non-directory entry must be skipped, if it must."""
    if not stat.S_ISREG(st.st_mode):
        return SkipReason.SPECIAL
    if is_hidden(name, st):
        return SkipReason.HIDDEN
    if is_system_file(name, st):
        return SkipReason.SYSTEM
    if matcher.matches(relative):
        return SkipReason.IGNORED
    if is_partial_download(name, siblings) or probe.is_open(path):
        return SkipReason.IN_USE
    return None


def _collect_references(directory: Path, rel_dir: PurePosixPath, out: list[FileInfo]) -> None:
    """Collect regular files inside an already organized folder."""
    pending = [(directory, rel_dir)]
    while pending:
        current, current_rel = pending.pop()
        for entry in _list_directory(current) or []:
            try:
                st = _lstat(entry)
                if is_link(entry.is_symlink(), st):
                    continue
            except OSError:
                continue
            if is_hidden(entry.name, st) or is_system_file(entry.name, st):
                continue
            relative = current_rel / entry.name
            if stat.S_ISDIR(st.st_mode):
                pending.append((Path(entry.path), relative))
            elif stat.S_ISREG(st.st_mode):
                out.append(FileInfo(Path(entry.path), relative, st.st_size, st.st_mtime))


def _list_directory(directory: Path) -> list[os.DirEntry[str]] | None:
    """List a folder sorted by name, or return None if it cannot be read."""
    try:
        with os.scandir(directory) as iterator:
            return sorted(iterator, key=lambda entry: entry.name)
    except OSError:
        return None


def _lstat(entry: os.DirEntry[str]) -> os.stat_result:
    """Stat an entry without following links, with full data on Windows."""
    st = entry.stat(follow_symlinks=False)
    if getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        st = Path(entry.path).lstat()  # pragma: no cover - Windows only (reparse tag)
    return st
