"""Terminal output with optional ANSI colors."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from typing import TextIO

_ANSI_CODES: dict[str, str] = {
    "bold": "1",
    "dim": "2",
    "red": "31",
    "green": "32",
    "yellow": "33",
    "blue": "34",
    "magenta": "35",
    "cyan": "36",
}


def should_use_color(stream: TextIO, environ: Mapping[str, str] | None = None) -> bool:
    """Decide whether to colorize output written to ``stream``.

    Honors the `NO_COLOR <https://no-color.org>`_ and ``FORCE_COLOR``
    conventions, then falls back to checking for a terminal.

    Args:
        stream: Destination stream.
        environ: Environment variables (defaults to ``os.environ``).

    Returns:
        True if ANSI colors should be used.
    """
    env = os.environ if environ is None else environ
    if env.get("NO_COLOR"):
        return False
    if env.get("FORCE_COLOR"):
        return True
    if env.get("TERM") == "dumb":
        return False
    try:
        return stream.isatty()
    except (AttributeError, OSError, ValueError):
        return False


def can_encode(stream: TextIO, text: str) -> bool:
    """Tell whether ``stream`` can represent ``text`` in its encoding.

    Args:
        stream: Destination stream.
        text: Text to check.

    Returns:
        True if encoding works.
    """
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


class Console:
    """Small wrapper around output streams with styling helpers."""

    def __init__(
        self,
        stream: TextIO | None = None,
        err_stream: TextIO | None = None,
        *,
        color: bool | None = None,
        verbose: bool = False,
    ) -> None:
        self.stream = stream if stream is not None else sys.stdout
        self.err_stream = err_stream if err_stream is not None else sys.stderr
        self.color = should_use_color(self.stream) if color is None else color
        self.err_color = should_use_color(self.err_stream) if color is None else color
        self.verbose = verbose
        if (self.color or self.err_color) and sys.platform == "win32":  # pragma: no cover
            _enable_windows_ansi()

    def symbol(self, preferred: str, fallback: str) -> str:
        """Return ``preferred`` if the stream can encode it, else ``fallback``."""
        return preferred if can_encode(self.stream, preferred) else fallback

    @property
    def arrow(self) -> str:
        """Arrow used between source and destination."""
        return self.symbol("→", "->")

    def style(self, text: str, *styles: str, stream_color: bool | None = None) -> str:
        """Wrap ``text`` in ANSI codes when colors are enabled.

        Args:
            text: Text to style.
            *styles: Names such as ``bold``, ``green`` or ``dim``.
            stream_color: Override the color decision (used for stderr).

        Returns:
            The styled (or untouched) text.
        """
        enabled = self.color if stream_color is None else stream_color
        if not enabled or not styles:
            return text
        codes = ";".join(_ANSI_CODES[name] for name in styles)
        return f"\033[{codes}m{text}\033[0m"

    def print(self, text: str = "") -> None:
        """Write a line to standard output."""
        self.stream.write(f"{text}\n")

    def detail(self, text: str) -> None:
        """Write a dimmed line, only in verbose mode."""
        if self.verbose:
            self.print(self.style(text, "dim"))

    def error(self, text: str) -> None:
        """Write an error message to standard error."""
        prefix = self.style("erro:", "red", "bold", stream_color=self.err_color)
        self.err_stream.write(f"{prefix} {text}\n")


def _enable_windows_ansi() -> None:  # pragma: no cover - Windows only
    """Turn on ANSI escape processing in the legacy Windows console."""
    if sys.platform == "win32":
        import ctypes

        try:
            kernel32 = ctypes.windll.kernel32
            for handle_id in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
                handle = kernel32.GetStdHandle(handle_id)
                mode = ctypes.c_uint32()
                if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                    kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except (AttributeError, OSError):
            pass
