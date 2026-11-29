from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from arrumei.config import (
    LOCAL_CONFIG_NAME,
    Rules,
    default_config_text,
    default_rules,
    load_rules,
    normalize_name,
    parse_yaml,
    rules_from_mapping,
)
from arrumei.errors import ConfigError


def write_config(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_default_rules_have_the_expected_categories(rules: Rules) -> None:
    assert list(rules.categories) == [
        "Imagens",
        "Documentos",
        "Vídeos",
        "Áudio",
        "Compactados",
        "Código",
    ]
    assert rules.fallback == "Outros"
    assert rules.duplicates_folder == "_Duplicados"
    assert rules.ignore == ()
    assert rules.source == "regras padrão"


@pytest.mark.parametrize(
    ("filename", "category"),
    [
        ("foto.JPG", "Imagens"),
        ("ferias.heic", "Imagens"),
        ("relatorio.pdf", "Documentos"),
        ("planilha.xlsx", "Documentos"),
        ("filme.mkv", "Vídeos"),
        ("musica.mp3", "Áudio"),
        ("backup.tar.gz", "Compactados"),
        ("pacote.zip", "Compactados"),
        ("app.py", "Código"),
        ("setup.exe", "Outros"),
        ("README", "Outros"),
        ("estranho.", "Outros"),
        ("minha.foto.de.ferias.png", "Imagens"),
    ],
)
def test_category_for(rules: Rules, filename: str, category: str) -> None:
    assert rules.category_for(filename) == category


def test_compound_extensions_are_longest_first(rules: Rules) -> None:
    assert ".tar.gz" in rules.compound_extensions
    lengths = [len(ext) for ext in rules.compound_extensions]
    assert lengths == sorted(lengths, reverse=True)


def test_folder_order_and_managed_folders(rules: Rules) -> None:
    assert rules.folder_order[-2:] == ("Outros", "_Duplicados")
    assert "vídeos" in rules.managed_folders
    assert normalize_name("_DUPLICADOS") in rules.managed_folders


def test_normalize_name_ignores_case_and_unicode_form() -> None:
    decomposed = "Vídeos"
    assert normalize_name(decomposed) == normalize_name("VÍDEOS") == "vídeos"


def test_default_config_text_is_valid_yaml() -> None:
    data = yaml.safe_load(default_config_text())
    assert "Imagens" in data["categories"]


def test_load_rules_without_config_returns_defaults(root: Path) -> None:
    assert load_rules(None, root) == default_rules()
    assert load_rules() == default_rules()


def test_user_config_extends_defaults(tmp_path: Path) -> None:
    config = write_config(
        tmp_path / "regras.yaml",
        "categories:\n  Planilhas: [xlsx, .CSV]\nignore: ['*.torrent']\n",
    )
    rules = load_rules(config)
    assert rules.category_for("dados.csv") == "Planilhas"
    assert rules.category_for("dados.xlsx") == "Planilhas"
    assert "csv" not in rules.categories["Documentos"]
    assert rules.category_for("foto.png") == "Imagens"
    assert rules.ignore == ("*.torrent",)
    assert rules.source == str(config)
    assert list(rules.categories)[-1] == "Planilhas"


def test_user_config_can_replace_defaults(tmp_path: Path) -> None:
    config = write_config(
        tmp_path / "regras.yaml",
        "extend_defaults: false\n"
        "fallback: Diversos\n"
        "duplicates_folder: Repetidos\n"
        "categories:\n  Fotos: [jpg]\n",
    )
    rules = load_rules(config)
    assert list(rules.categories) == ["Fotos"]
    assert rules.category_for("a.png") == "Diversos"
    assert rules.duplicates_folder == "Repetidos"


def test_category_with_other_case_replaces_the_default(tmp_path: Path) -> None:
    config = write_config(tmp_path / "r.yaml", "categories:\n  imagens: [jpg]\n")
    rules = load_rules(config)
    assert next(iter(rules.categories)) == "imagens"
    assert "Imagens" not in rules.categories
    assert rules.category_for("x.png") == "Outros"


def test_empty_category_sends_its_files_to_the_fallback(tmp_path: Path) -> None:
    config = write_config(tmp_path / "r.yaml", "categories:\n  Código:\n")
    rules = load_rules(config)
    assert rules.category_for("app.py") == "Outros"


def test_local_config_is_discovered(root: Path) -> None:
    write_config(root / LOCAL_CONFIG_NAME, "categories:\n  Livros: [epub]\n")
    assert load_rules(None, root).category_for("a.epub") == "Livros"


def test_explicit_config_wins_over_local(root: Path, tmp_path: Path) -> None:
    write_config(root / LOCAL_CONFIG_NAME, "categories:\n  Livros: [epub]\n")
    explicit = write_config(tmp_path / "x.yaml", "categories:\n  Ebooks: [epub]\n")
    assert load_rules(explicit, root).category_for("a.epub") == "Ebooks"


def test_empty_config_file_means_defaults(tmp_path: Path) -> None:
    config = write_config(tmp_path / "vazio.yaml", "")
    assert load_rules(config).categories == default_rules().categories


def test_missing_config_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="não encontrado"):
        load_rules(tmp_path / "nao-existe.yaml")


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_config_with_byte_order_mark(tmp_path: Path, encoding: str) -> None:
    path = tmp_path / "windows.yaml"
    path.write_bytes("categories:\n  Mídia: [mp3]\n".encode(encoding))
    assert load_rules(path).category_for("a.mp3") == "Mídia"


def test_config_that_is_not_utf8(tmp_path: Path) -> None:
    path = tmp_path / "latin1.yaml"
    path.write_bytes("categories:\n  Mídia: [mp3]\n".encode("latin-1"))
    with pytest.raises(ConfigError, match="UTF-8"):
        load_rules(path)


def test_config_path_that_cannot_be_read(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="Não foi possível ler"):
        load_rules(tmp_path)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("categories: [", "YAML inválido"),
        ("- a\n- b\n", "mapeamento"),
        ("categoria: {}\n", "desconhecida"),
        ("extend_defaults: talvez\n", "extend_defaults"),
        ("categories: [jpg]\n", "categories"),
        ("categories:\n  Fotos: jpg\n", "lista de extensões"),
        ("categories:\n  Fotos: [123]\n", "Extensão inválida"),
        ("categories:\n  Fotos: ['']\n", "Extensão inválida"),
        ("categories:\n  Fotos: ['a/b']\n", "Extensão inválida"),
        ("categories:\n  Fotos: ['j pg']\n", "espaços"),
        ("categories:\n  '../fora': [jpg]\n", "ponto"),
        ("categories:\n  'sub/pasta': [jpg]\n", "caracteres"),
        ("categories:\n  '': [jpg]\n", "vazio"),
        ("categories:\n  '.oculta': [jpg]\n", "ponto"),
        ("categories:\n  'Fotos.': [jpg]\n", "terminar com ponto"),
        ("categories:\n  CON: [jpg]\n", "reservado"),
        ("categories:\n  'C:': [jpg]\n", "caracteres"),
        ("categories:\n  123: [jpg]\n", "texto"),
        (f"categories:\n  {'a' * 101}: [jpg]\n", "longo"),
        ("categories:\n  A: [jpg]\n  B: [JPG]\n", "aparece em"),
        ("duplicates_folder: Imagens\n", "duplicates_folder"),
        ("duplicates_folder: outros\n", "duplicates_folder"),
        ("ignore: '*.iso'\n", "ignore"),
        ("ignore: [1]\n", "ignore"),
    ],
)
def test_invalid_configs_are_rejected(tmp_path: Path, text: str, message: str) -> None:
    config = write_config(tmp_path / "ruim.yaml", text)
    with pytest.raises(ConfigError, match=message):
        load_rules(config)


def test_parse_yaml_and_rules_from_mapping_directly() -> None:
    data = parse_yaml("categories:\n  Fotos: [jpg]\n", origin="teste")
    rules = rules_from_mapping(data, base=None, origin="teste")
    assert rules.categories == {"Fotos": frozenset({"jpg"})}
    assert rules.fallback == "Outros"
