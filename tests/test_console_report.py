from __future__ import annotations

import io
from typing import TextIO, cast

import pytest

from arrumei.console import Console, can_encode, should_use_color
from arrumei.report import _local_time, format_size, plural


class TTY(io.StringIO):
    def isatty(self) -> bool:
        return True


class BrokenStream(io.StringIO):
    def isatty(self) -> bool:
        raise ValueError("I/O operation on closed file")


class UnknownEncoding:
    encoding = "nao-existe"


@pytest.mark.parametrize(
    ("environ", "stream", "expected"),
    [
        ({}, TTY(), True),
        ({}, io.StringIO(), False),
        ({"NO_COLOR": "1"}, TTY(), False),
        ({"NO_COLOR": ""}, TTY(), True),
        ({"FORCE_COLOR": "1"}, io.StringIO(), True),
        ({"TERM": "dumb"}, TTY(), False),
        ({}, BrokenStream(), False),
    ],
)
def test_should_use_color(environ: dict[str, str], stream: io.StringIO, expected: bool) -> None:
    assert should_use_color(stream, environ) is expected


def test_should_use_color_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert should_use_color(io.StringIO())


def test_can_encode() -> None:
    ascii_stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    assert can_encode(ascii_stream, "->")
    assert not can_encode(ascii_stream, "→")
    assert not can_encode(cast(TextIO, UnknownEncoding()), "a")


def test_console_styles_only_when_colored() -> None:
    plain = Console(io.StringIO(), io.StringIO(), color=False)
    colored = Console(io.StringIO(), io.StringIO(), color=True)
    assert plain.style("oi", "bold") == "oi"
    assert colored.style("oi", "bold", "green") == "\033[1;32moi\033[0m"
    assert colored.style("oi") == "oi"


def test_console_arrow_falls_back_to_ascii() -> None:
    ascii_stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    assert Console(ascii_stream, color=False).arrow == "->"
    assert Console(io.StringIO(), color=False).arrow == "→"


def test_console_detail_error_and_defaults() -> None:
    out, err = io.StringIO(), io.StringIO()
    quiet = Console(out, err, color=False)
    quiet.detail("escondido")
    quiet.error("falhou")
    assert out.getvalue() == ""
    assert err.getvalue() == "erro: falhou\n"
    loud = Console(out, err, color=False, verbose=True)
    loud.detail("visível")
    assert out.getvalue() == "visível\n"
    auto = Console()
    assert auto.color is False  # pytest's captured stdout is not a terminal


@pytest.mark.parametrize(
    ("size", "text"),
    [
        (0, "0 B"),
        (1023, "1023 B"),
        (1024, "1,0 KB"),
        (1536, "1,5 KB"),
        (5 * 1024**2, "5,0 MB"),
        (int(2.5 * 1024**3), "2,5 GB"),
        (3 * 1024**5, "3072,0 TB"),
    ],
)
def test_format_size(size: int, text: str) -> None:
    assert format_size(size) == text


def test_plural() -> None:
    assert plural(1, "pasta", "pastas") == "1 pasta"
    assert plural(2, "pasta", "pastas") == "2 pastas"


def test_local_time() -> None:
    assert _local_time("isso não é data") == "isso não é data"
    assert len(_local_time("2026-01-01T12:00:00+00:00")) == len("01/01/2026 12:00")
