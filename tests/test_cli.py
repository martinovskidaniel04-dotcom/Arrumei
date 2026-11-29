from __future__ import annotations

import io
import os
import runpy
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from arrumei import __version__, cli
from arrumei.cli import EXIT_ERROR, EXIT_INTERRUPTED, EXIT_OK, EXIT_USAGE, main, write_utf8
from arrumei.config import default_config_text

from .helpers import make, tree

Capture = pytest.CaptureFixture[str]


def run(capsys: Capture, *args: str | Path) -> tuple[int, str, str]:
    code = main([str(arg) for arg in args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.fixture
def messy(root: Path) -> Path:
    make(root, "ferias.jpg", "foto")
    make(root, "ferias (1).jpg", "foto")
    make(root, "contrato.pdf", "pdf")
    make(root, "musica.mp3", "mp3")
    make(root, "instalador.exe", "exe")
    make(root, ".config-oculta", "x")
    return root


def test_no_arguments_shows_help(capsys: Capture) -> None:
    code, out, _ = run(capsys)
    assert code == EXIT_USAGE
    assert "uso: arrumei" in out
    assert "exemplos:" in out


def test_version(capsys: Capture) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_help_of_subcommands(capsys: Capture) -> None:
    for command in ("organize", "undo", "config"):
        with pytest.raises(SystemExit):
            main([command, "--help"])
        assert "opções" in capsys.readouterr().out


def test_dry_run_is_the_default_and_changes_nothing(capsys: Capture, messy: Path) -> None:
    before = tree(messy)
    code, out, err = run(capsys, messy)
    assert code == EXIT_OK
    assert err == ""
    assert tree(messy) == before
    assert not (messy / ".arrumei").exists()
    assert "SIMULAÇÃO" in out
    assert "ferias.jpg" in out
    assert "Imagens/ferias.jpg" in out
    assert "duplicata de ferias.jpg" in out
    assert "Documentos/contrato.pdf" in out
    assert "Outros/instalador.exe" in out
    assert "Ignorados (1)" in out
    assert "--move-duplicates" in out
    assert "--apply" in out
    assert "\033[" not in out


def test_explicit_dry_run_flag(capsys: Capture, messy: Path) -> None:
    before = tree(messy)
    code, _, _ = run(capsys, "organize", messy, "--dry-run")
    assert code == EXIT_OK
    assert tree(messy) == before


def test_apply_then_undo(capsys: Capture, messy: Path) -> None:
    before = tree(messy)
    code, out, _ = run(capsys, messy, "--apply", "--move-duplicates")
    assert code == EXIT_OK
    assert tree(messy) == {
        ".config-oculta",
        "Imagens/ferias.jpg",
        "_Duplicados/ferias (1).jpg",
        "Documentos/contrato.pdf",
        "Áudio/musica.mp3",
        "Outros/instalador.exe",
    }
    assert "Movidos" in out
    assert "Espaço liberável" in out
    assert "arrumei undo" in out
    assert "Pronto!" in out

    code, out, _ = run(capsys, "undo", messy)
    assert code == EXIT_OK
    assert tree(messy) == before
    assert "Restaurados" in out
    assert "Pronto! Execução desfeita." in out


def test_undo_dry_run(capsys: Capture, messy: Path) -> None:
    run(capsys, messy, "--apply")
    organized = tree(messy)
    code, out, _ = run(capsys, "undo", messy, "--dry-run")
    assert code == EXIT_OK
    assert tree(messy) == organized
    assert "A restaurar" in out
    assert "Simulação" in out


def test_undo_with_nothing_to_undo(capsys: Capture, root: Path) -> None:
    code, _, err = run(capsys, "undo", root)
    assert code == EXIT_ERROR
    assert "Nada para desfazer" in err


def test_undo_reports_failures(
    capsys: Capture, messy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(capsys, messy, "--apply")

    def denied(source: Path, destination: Path, *args: Any) -> Path:
        raise PermissionError(13, "denied")

    monkeypatch.setattr("arrumei.undo.safe_move", denied)
    code, out, _ = run(capsys, "undo", messy)
    assert code == EXIT_ERROR
    assert "Desfeito parcialmente" in out


def test_undo_reports_renamed_and_missing_files(capsys: Capture, root: Path) -> None:
    make(root, "a.txt")
    make(root, "b.txt")
    run(capsys, root, "--apply")
    make(root, "a.txt", "novo")
    (root / "Documentos" / "b.txt").unlink()
    code, out, _ = run(capsys, "undo", root)
    assert code == EXIT_OK
    assert "restaurado com outro nome" in out
    assert "não encontrado" in out


def test_by_date_recursive_and_ignore(capsys: Capture, root: Path) -> None:
    make(root, "fotos/praia.jpg", mtime=1_700_000_000)
    make(root, "fotos/lista.iso")
    code, _, _ = run(capsys, root, "--apply", "--by-date", "--recursive", "--ignore", "*.iso")
    assert code == EXIT_OK
    files = tree(root)
    assert "fotos/lista.iso" in files
    [moved] = [name for name in files if name.startswith("Imagens/")]
    assert moved.endswith("/praia.jpg")
    assert len(moved.split("/")) == 4  # Imagens/YYYY/MM/praia.jpg


def test_verbose_lists_details(capsys: Capture, messy: Path) -> None:
    code, out, _ = run(capsys, messy, "-v")
    assert code == EXIT_OK
    assert "Regras: regras padrão" in out
    assert "Hash SHA-256 calculado" in out
    assert ".config-oculta (oculto)" in out


def test_custom_config(capsys: Capture, root: Path, tmp_path: Path) -> None:
    config = tmp_path / "regras.yaml"
    config.write_text("categories:\n  Instaladores: [exe]\n", encoding="utf-8")
    make(root, "setup.exe")
    code, out, _ = run(capsys, root, "--config", config)
    assert code == EXIT_OK
    assert "Instaladores/setup.exe" in out


def test_invalid_config_is_reported(capsys: Capture, root: Path, tmp_path: Path) -> None:
    config = tmp_path / "ruim.yaml"
    config.write_text("categorias: {}\n", encoding="utf-8")
    code, _, err = run(capsys, root, "-c", config)
    assert code == EXIT_ERROR
    assert "chave(s) desconhecida(s)" in err


def test_missing_folder(capsys: Capture, tmp_path: Path) -> None:
    code, _, err = run(capsys, tmp_path / "nao-existe")
    assert code == EXIT_ERROR
    assert "não existe" in err


def test_apply_and_dry_run_are_mutually_exclusive(capsys: Capture, root: Path) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([str(root), "--apply", "--dry-run"])
    assert exit_info.value.code == EXIT_USAGE
    capsys.readouterr()


def test_empty_folder(capsys: Capture, root: Path) -> None:
    code, out, _ = run(capsys, root, "--apply")
    assert code == EXIT_OK
    assert "Nada para organizar" in out
    assert "Resumo" not in out


def test_failures_set_the_exit_code(
    capsys: Capture, messy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied(source: Path, destination: Path, *args: Any) -> Path:
        raise PermissionError(13, "denied")

    monkeypatch.setattr("arrumei.executor.safe_move", denied)
    code, out, _ = run(capsys, messy, "--apply")
    assert code == EXIT_ERROR
    assert "Falhas (5)" in out
    assert "Concluído com falhas" in out


def test_keyboard_interrupt(capsys: Capture, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupted(*args: Any, **kwargs: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "build_plan", interrupted)
    code, _, err = run(capsys, root)
    assert code == EXIT_INTERRUPTED
    assert "interrompido" in err


def test_config_command_prints_default_rules(capsys: Capture) -> None:
    code, out, _ = run(capsys, "config")
    assert code == EXIT_OK
    assert "Imagens" in yaml.safe_load(out)["categories"]


def test_config_command_saves_to_a_file(capsys: Capture, tmp_path: Path) -> None:
    target = tmp_path / "regras.yaml"
    code, out, _ = run(capsys, "config", "--output", target)
    assert code == EXIT_OK
    assert "Regras salvas" in out
    assert target.read_text(encoding="utf-8") == default_config_text()

    code, _, err = run(capsys, "config", "-o", target)
    assert code == EXIT_ERROR
    assert "já existe" in err

    code, _, err = run(capsys, "config", "-o", tmp_path / "sem-pasta" / "r.yaml")
    assert code == EXIT_ERROR
    assert "Não foi possível salvar" in err


def test_write_utf8_with_and_without_a_byte_buffer() -> None:
    text_only = io.StringIO()
    write_utf8(text_only, "Vídeos")
    assert text_only.getvalue() == "Vídeos"
    legacy = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    write_utf8(legacy, "Vídeos")
    assert legacy.buffer.getvalue() == "Vídeos".encode()


def test_colors(capsys: Capture, messy: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")
    _, colored, _ = run(capsys, messy)
    assert "\033[" in colored
    _, plain, _ = run(capsys, messy, "--no-color")
    assert "\033[" not in plain


def test_folder_named_like_a_command_can_use_organize(capsys: Capture, root: Path) -> None:
    folder = root / "undo"
    folder.mkdir()
    make(folder, "a.txt")
    code, out, _ = run(capsys, "organize", folder)
    assert code == EXIT_OK
    assert "Documentos/a.txt" in out


def test_module_entry_point(capsys: Capture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["arrumei", "config"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("arrumei", run_name="__main__")
    assert exit_info.value.code == EXIT_OK
    assert "categories:" in capsys.readouterr().out


def test_python_dash_m_with_unicode_names(root: Path) -> None:
    make(root, "日本語のファイル.txt")
    make(root, "relatório.pdf")
    env = {key: value for key, value in os.environ.items() if key != "PYTHONIOENCODING"}
    completed = subprocess.run(
        [sys.executable, "-m", "arrumei", str(root), "--apply"],
        capture_output=True,
        check=False,
        env=env,
    )
    assert completed.returncode == EXIT_OK, completed.stderr
    assert tree(root) == {"Documentos/日本語のファイル.txt", "Documentos/relatório.pdf"}
