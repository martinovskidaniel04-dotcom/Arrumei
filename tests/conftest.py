from __future__ import annotations

from pathlib import Path

import pytest

from arrumei.config import Rules, default_rules


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A messy folder inside pytest's temporary directory."""
    folder = tmp_path / "bagunca"
    folder.mkdir()
    return folder.resolve()


@pytest.fixture
def rules() -> Rules:
    return default_rules()


@pytest.fixture(autouse=True)
def _deterministic_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NO_COLOR", "FORCE_COLOR", "TERM"):
        monkeypatch.delenv(name, raising=False)
