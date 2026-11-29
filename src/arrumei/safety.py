"""Safety checks: hidden, system, linked and in-use files, and protected folders."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Collection
from pathlib import Path

from arrumei.config import normalize_name
from arrumei.errors import ArrumeiError, UnsafeTargetError

#: Well-known operating system files that must never be moved.
SYSTEM_FILE_NAMES = frozenset(
    normalize_name(name)
    for name in (
        "desktop.ini",
        "thumbs.db",
        "ehthumbs.db",
        "ehthumbs_vista.db",
        "iconcache.db",
        "icon\r",
        ".ds_store",
        ".localized",
        ".directory",
        "pagefile.sys",
        "hiberfil.sys",
        "swapfile.sys",
        "ntuser.dat",
        "$recycle.bin",
        "system volume information",
    )
)

#: Suffixes used by browsers and download managers for unfinished files.
PARTIAL_DOWNLOAD_SUFFIXES = (
    ".crdownload",
    ".part",
    ".partial",
    ".download",
    ".opdownload",
    ".filepart",
    ".aria2",
    ".!ut",
    ".!qb",
    ".tmp",
)

#: Prefixes of lock files created by office suites while a document is open.
LOCK_FILE_PREFIXES = ("~$", ".~lock.")

# Windows reparse tags for symbolic links and junctions (the ``stat`` module
# only exposes them on Windows, so the documented values are used here).
IO_REPARSE_TAG_SYMLINK = 0xA000000C
IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003
_LINK_REPARSE_TAGS = frozenset({IO_REPARSE_TAG_SYMLINK, IO_REPARSE_TAG_MOUNT_POINT})


def is_hidden(name: str, st: os.stat_result) -> bool:
    """Tell whether a file or folder is hidden.

    Dot-files are hidden everywhere; Windows uses the *hidden* attribute and
    macOS the ``UF_HIDDEN`` flag.

    Args:
        name: Entry name.
        st: Result of ``lstat`` for the entry.

    Returns:
        True if the entry is hidden.
    """
    if name.startswith("."):
        return True
    if getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN:
        return True
    return bool(getattr(st, "st_flags", 0) & stat.UF_HIDDEN)


def is_system_file(name: str, st: os.stat_result) -> bool:
    """Tell whether an entry belongs to the operating system.

    Args:
        name: Entry name.
        st: Result of ``lstat`` for the entry.

    Returns:
        True for well-known system files or entries with the Windows
        *system* attribute.
    """
    if normalize_name(name) in SYSTEM_FILE_NAMES:
        return True
    return bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_SYSTEM)


def is_link(is_symlink: bool, st: os.stat_result) -> bool:
    """Tell whether an entry is a symbolic link or a Windows junction.

    Other reparse points (such as OneDrive placeholders) are regular files
    for our purposes.

    Args:
        is_symlink: Whether the platform already reports a symlink.
        st: Result of ``lstat`` for the entry.

    Returns:
        True if the entry points somewhere else.
    """
    if is_symlink:
        return True
    attributes = getattr(st, "st_file_attributes", 0)
    if not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    return getattr(st, "st_reparse_tag", 0) in _LINK_REPARSE_TAGS


def is_partial_download(name: str, siblings: Collection[str]) -> bool:
    """Tell whether a file looks like an unfinished download or a lock file.

    Besides temporary suffixes, a file is considered in progress when a
    sibling with the same name plus a temporary suffix exists (Firefox, for
    instance, writes ``video.mp4.part`` next to an empty ``video.mp4``).

    Args:
        name: File name.
        siblings: Lowercase names of every entry in the same folder.

    Returns:
        True if the file should be left alone.
    """
    lowered = name.lower()
    if lowered.endswith(PARTIAL_DOWNLOAD_SUFFIXES) or lowered.startswith(LOCK_FILE_PREFIXES):
        return True
    return any(f"{lowered}{suffix}" in siblings for suffix in PARTIAL_DOWNLOAD_SUFFIXES)


class OpenFileProbe:
    """Best-effort detection of files currently opened by other programs.

    * Linux: inspects ``/proc/<pid>/fd`` once, for the processes we can see.
    * Windows: tries to open the file; a sharing violation means it is locked.
    * Elsewhere: no check (the move itself still fails safely if needed).
    """

    def __init__(
        self, root: Path, *, platform: str | None = None, proc_dir: Path | None = None
    ) -> None:
        self._platform = sys.platform if platform is None else platform
        self._open_paths: frozenset[str] = frozenset()
        if self._platform.startswith("linux"):
            self._open_paths = linux_open_files(root, proc_dir or Path("/proc"))

    def is_open(self, path: Path) -> bool:
        """Tell whether ``path`` seems to be in use by another program.

        Args:
            path: Absolute path of a regular file.

        Returns:
            True if the file is open elsewhere.
        """
        if str(path) in self._open_paths:
            return True
        if self._platform == "win32":
            return windows_file_locked(path)
        return False


def linux_open_files(root: Path, proc_dir: Path) -> frozenset[str]:
    """List files under ``root`` that some visible process holds open.

    Args:
        root: Folder whose files matter.
        proc_dir: The procfs mount point (``/proc``).

    Returns:
        Absolute paths of open files located under ``root``.
    """
    prefix = str(root).rstrip(os.sep) + os.sep
    found: set[str] = set()
    try:
        processes = [entry for entry in proc_dir.iterdir() if entry.name.isdigit()]
    except OSError:
        return frozenset()
    for process in processes:
        try:
            descriptors = list((process / "fd").iterdir())
        except OSError:
            continue
        for descriptor in descriptors:
            try:
                target = str(descriptor.readlink())
            except OSError:
                continue
            if target.startswith(prefix):
                found.add(target)
    return frozenset(found)


def windows_file_locked(path: Path) -> bool:
    """Tell whether Windows refuses to open ``path`` because it is in use.

    Args:
        path: Absolute path of a regular file.

    Returns:
        True on a sharing violation (``PermissionError``).
    """
    try:
        writable = bool(path.stat().st_mode & stat.S_IWRITE)
        with path.open("r+b" if writable else "rb"):
            pass
    except PermissionError:
        return True
    except OSError:
        return False
    return False


def validate_target(folder: Path) -> Path:
    """Check that ``folder`` can be organized and return its resolved path.

    The filesystem root and the user's home folder are refused: organizing
    them could scatter configuration and application files.

    Args:
        folder: Folder given by the user.

    Returns:
        The absolute, resolved folder.

    Raises:
        ArrumeiError: If the folder does not exist or is not a directory.
        UnsafeTargetError: If the folder is protected.
    """
    if not folder.exists():
        raise ArrumeiError(f"A pasta '{folder}' não existe.")
    if not folder.is_dir():
        raise ArrumeiError(f"'{folder}' não é uma pasta.")
    resolved = folder.resolve()
    if resolved == Path(resolved.anchor):
        raise UnsafeTargetError(
            f"Por segurança, o arrumei não organiza a raiz do sistema ({resolved})."
        )
    try:
        home = Path.home().resolve()
    except (RuntimeError, OSError, KeyError):
        home = None
    if home is not None and resolved == home:
        raise UnsafeTargetError(
            "Por segurança, o arrumei não organiza a pasta pessoal inteira. "
            "Escolha uma subpasta, como Downloads."
        )
    return resolved
