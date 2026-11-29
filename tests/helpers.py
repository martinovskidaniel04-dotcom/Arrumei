"""Helpers shared by the test-suite."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


def make(
    root: Path, relative: str, content: bytes | str = b"x", *, mtime: float | None = None
) -> Path:
    """Create ``root/relative`` with ``content`` and an optional modification time."""
    path = root.joinpath(*relative.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def tree(root: Path) -> set[str]:
    """Return every file under ``root`` (relative, POSIX style), ignoring the journal."""
    return {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and ".arrumei" not in path.relative_to(root).parts
    }


def symlink_or_skip(link: Path, target: Path, *, directory: bool = False) -> None:
    """Create a symbolic link, skipping the test where that is not allowed."""
    try:
        link.symlink_to(target, target_is_directory=directory)
    except (OSError, NotImplementedError) as exc:  # pragma: no cover - Windows without privilege
        pytest.skip(f"symlinks indisponíveis: {exc}")
