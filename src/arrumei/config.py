"""Categorization rules: built-in defaults and user YAML configuration."""

from __future__ import annotations

import codecs
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from arrumei.errors import ConfigError

DEFAULTS_RESOURCE = "defaults.yaml"
LOCAL_CONFIG_NAME = ".arrumei.yaml"
DEFAULT_FALLBACK = "Outros"
DEFAULT_DUPLICATES_FOLDER = "_Duplicados"
DEFAULTS_ORIGIN = "regras padrão"

_ALLOWED_KEYS = frozenset(
    {"extend_defaults", "fallback", "duplicates_folder", "categories", "ignore"}
)
_FORBIDDEN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{number}" for number in range(1, 10)),
        *(f"LPT{number}" for number in range(1, 10)),
    }
)
_MAX_NAME_LENGTH = 100


def normalize_name(name: str) -> str:
    """Return a key to compare names regardless of letter case and Unicode form.

    Args:
        name: A file or folder name.

    Returns:
        The NFC-normalized, case-folded name.
    """
    return unicodedata.normalize("NFC", name).casefold()


def validate_folder_name(value: object, *, what: str) -> str:
    """Validate a folder name coming from the configuration.

    The name must be a single, portable path component so that a rule can
    never point outside the target folder.

    Args:
        value: The raw value read from YAML.
        what: Description of the value, used in error messages.

    Returns:
        The cleaned, NFC-normalized name.

    Raises:
        ConfigError: If the name is empty, unsafe or not portable.
    """
    if not isinstance(value, str):
        raise ConfigError(f"{what} deve ser um texto (recebido: {value!r}).")
    name = unicodedata.normalize("NFC", value.strip())
    if not name:
        raise ConfigError(f"{what} não pode ser vazio.")
    if name.startswith("."):
        raise ConfigError(f"{what} '{name}' não pode começar com ponto.")
    if _FORBIDDEN_CHARS.search(name):
        raise ConfigError(f"{what} '{name}' contém caracteres não permitidos (<>:\"/\\|?*).")
    if name.endswith("."):
        raise ConfigError(f"{what} '{name}' não pode terminar com ponto.")
    if name.split(".")[0].strip().upper() in _WINDOWS_RESERVED:
        raise ConfigError(f"{what} '{name}' é um nome reservado no Windows.")
    if len(name) > _MAX_NAME_LENGTH:
        raise ConfigError(f"{what} '{name[:20]}...' é longo demais (máx. {_MAX_NAME_LENGTH}).")
    return name


def normalize_extension(value: object, *, category: str) -> str:
    """Normalize an extension such as ``.JPG`` into ``jpg``.

    Args:
        value: The raw value read from YAML.
        category: Category that lists the extension, used in error messages.

    Returns:
        The lowercase extension without the leading dot.

    Raises:
        ConfigError: If the value is not a valid extension.
    """
    if not isinstance(value, str):
        raise ConfigError(
            f"Extensão inválida em '{category}': {value!r}. Use texto (coloque entre aspas)."
        )
    extension = value.strip().lower().lstrip(".")
    if not extension or any(char in extension for char in "/\\") or extension.endswith("."):
        raise ConfigError(f"Extensão inválida em '{category}': {value!r}.")
    if any(char.isspace() for char in extension):
        raise ConfigError(f"Extensão inválida em '{category}': {value!r} (contém espaços).")
    return extension


@dataclass(frozen=True)
class Rules:
    """Resolved categorization rules.

    Attributes:
        categories: Category (folder) names mapped to the extensions they hold,
            in display order.
        fallback: Folder for files whose extension matches no category.
        duplicates_folder: Folder that receives duplicates when requested.
        ignore: Glob patterns of files that must never be moved.
        source: Human-readable description of where the rules came from.
    """

    categories: Mapping[str, frozenset[str]]
    fallback: str = DEFAULT_FALLBACK
    duplicates_folder: str = DEFAULT_DUPLICATES_FOLDER
    ignore: tuple[str, ...] = ()
    source: str = DEFAULTS_ORIGIN
    _by_extension: dict[str, str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        mapping: dict[str, str] = {}
        for category, extensions in self.categories.items():
            for extension in extensions:
                mapping[extension] = category
        object.__setattr__(self, "_by_extension", mapping)

    def category_for(self, filename: str) -> str:
        """Return the category of a file, preferring the longest known extension.

        ``backup.tar.gz`` matches ``tar.gz`` before ``gz``.

        Args:
            filename: The file name (not a path).

        Returns:
            The category name, or the fallback folder when nothing matches.
        """
        parts = filename.lower().split(".")
        for start in range(1, len(parts)):
            category = self._by_extension.get(".".join(parts[start:]))
            if category is not None:
                return category
        return self.fallback

    @property
    def compound_extensions(self) -> tuple[str, ...]:
        """Known multi-part extensions (like ``.tar.gz``), longest first."""
        compound = (f".{ext}" for ext in self._by_extension if "." in ext)
        return tuple(sorted(compound, key=len, reverse=True))

    @property
    def folder_order(self) -> tuple[str, ...]:
        """All destination folders in display order."""
        return (*self.categories, self.fallback, self.duplicates_folder)

    @property
    def managed_folders(self) -> frozenset[str]:
        """Normalized names of every folder that arrumei writes into."""
        return frozenset(normalize_name(name) for name in self.folder_order)


def default_config_text() -> str:
    """Return the built-in rules as YAML text.

    Returns:
        The contents of the packaged ``defaults.yaml``.
    """
    return resources.files("arrumei").joinpath(DEFAULTS_RESOURCE).read_text(encoding="utf-8")


def default_rules() -> Rules:
    """Return the built-in rules.

    Returns:
        Rules parsed from the packaged ``defaults.yaml``.
    """
    data = parse_yaml(default_config_text(), origin=DEFAULTS_ORIGIN)
    return rules_from_mapping(data, base=None, origin=DEFAULTS_ORIGIN)


def load_rules(config_path: Path | None = None, root: Path | None = None) -> Rules:
    """Load the effective rules.

    Precedence: an explicit ``config_path``, then ``.arrumei.yaml`` inside
    ``root``, then the built-in defaults.

    Args:
        config_path: Explicit YAML file given by the user.
        root: Target folder, searched for a local ``.arrumei.yaml``.

    Returns:
        The effective rules.

    Raises:
        ConfigError: If the configuration file cannot be read or is invalid.
    """
    base = default_rules()
    path = config_path
    if path is None and root is not None:
        local = root / LOCAL_CONFIG_NAME
        if local.is_file():
            path = local
    if path is None:
        return base
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise ConfigError(f"Arquivo de configuração não encontrado: {path}") from None
    except OSError as exc:
        raise ConfigError(f"Não foi possível ler {path}: {exc.strerror or exc}") from exc
    data = parse_yaml(decode_config(raw, origin=str(path)), origin=str(path))
    return rules_from_mapping(data, base=base, origin=str(path))


def decode_config(raw: bytes, *, origin: str) -> str:
    """Decode a configuration file.

    UTF-8 is expected; a byte order mark selects UTF-8 or UTF-16 instead, so
    files saved by Windows tools (e.g. PowerShell redirection) also work.

    Args:
        raw: File contents.
        origin: Where the bytes came from, used in error messages.

    Returns:
        The decoded text.

    Raises:
        ConfigError: If the bytes are not valid in the detected encoding.
    """
    encoding = (
        "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
    )
    try:
        return raw.decode(encoding)
    except UnicodeDecodeError:
        raise ConfigError(f"O arquivo {origin} não está em UTF-8.") from None


def parse_yaml(text: str, *, origin: str) -> Mapping[str, Any]:
    """Parse YAML text that must contain a mapping.

    Args:
        text: YAML document.
        origin: Where the text came from, used in error messages.

    Returns:
        The parsed mapping (empty for an empty document).

    Raises:
        ConfigError: If the YAML is malformed or not a mapping.
    """
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML inválido em {origin}:\n{exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, Mapping):
        raise ConfigError(f"{origin}: o conteúdo deve ser um mapeamento (chave: valor).")
    return data


def rules_from_mapping(data: Mapping[str, Any], *, base: Rules | None, origin: str) -> Rules:
    """Build rules from parsed YAML, optionally extending ``base``.

    Args:
        data: Parsed YAML mapping.
        base: Rules to extend when ``extend_defaults`` is true (the default).
        origin: Where the data came from, used in messages and ``Rules.source``.

    Returns:
        The resulting rules.

    Raises:
        ConfigError: If any value is invalid.
    """
    unknown = sorted(str(key) for key in data if key not in _ALLOWED_KEYS)
    if unknown:
        allowed = ", ".join(sorted(_ALLOWED_KEYS))
        raise ConfigError(
            f"{origin}: chave(s) desconhecida(s): {', '.join(unknown)}. Use: {allowed}."
        )

    extend = data.get("extend_defaults", True)
    if not isinstance(extend, bool):
        raise ConfigError(f"{origin}: 'extend_defaults' deve ser true ou false.")

    categories: dict[str, set[str]] = {}
    fallback = DEFAULT_FALLBACK
    duplicates_folder = DEFAULT_DUPLICATES_FOLDER
    ignore: list[str] = []
    if base is not None and extend:
        categories = {name: set(exts) for name, exts in base.categories.items()}
        fallback = base.fallback
        duplicates_folder = base.duplicates_folder
        ignore = list(base.ignore)

    _merge_categories(categories, data.get("categories"), origin=origin)

    if "fallback" in data:
        fallback = validate_folder_name(data["fallback"], what="'fallback'")
    if "duplicates_folder" in data:
        duplicates_folder = validate_folder_name(
            data["duplicates_folder"], what="'duplicates_folder'"
        )
    ignore.extend(_parse_ignore(data.get("ignore"), origin=origin))

    duplicates_key = normalize_name(duplicates_folder)
    if duplicates_key in {normalize_name(name) for name in (*categories, fallback)}:
        raise ConfigError(
            f"{origin}: 'duplicates_folder' ({duplicates_folder}) não pode ter o mesmo nome "
            "de uma categoria ou do fallback."
        )

    return Rules(
        categories={name: frozenset(exts) for name, exts in categories.items()},
        fallback=fallback,
        duplicates_folder=duplicates_folder,
        ignore=tuple(dict.fromkeys(ignore)),
        source=origin,
    )


def _merge_categories(categories: dict[str, set[str]], raw: object, *, origin: str) -> None:
    """Merge user categories into ``categories`` in place."""
    if raw is None:
        return
    if not isinstance(raw, Mapping):
        raise ConfigError(f"{origin}: 'categories' deve mapear nome -> lista de extensões.")
    owner: dict[str, str] = {}
    for raw_name, raw_extensions in raw.items():
        name = validate_folder_name(raw_name, what="Nome de categoria")
        if raw_extensions is None:
            raw_extensions = []
        if not isinstance(raw_extensions, list):
            raise ConfigError(f"{origin}: a categoria '{name}' deve ter uma lista de extensões.")
        extensions: set[str] = set()
        for raw_extension in raw_extensions:
            extension = normalize_extension(raw_extension, category=name)
            previous = owner.setdefault(extension, name)
            if normalize_name(previous) != normalize_name(name):
                raise ConfigError(
                    f"{origin}: a extensão '{extension}' aparece em '{previous}' e em '{name}'."
                )
            extensions.add(extension)
        for other in categories.values():
            other.difference_update(extensions)
        existing = next(
            (key for key in categories if normalize_name(key) == normalize_name(name)), None
        )
        if existing is not None:
            # Keep the original position but adopt the user's spelling.
            categories_items = list(categories.items())
            categories.clear()
            for key, value in categories_items:
                categories[name if key == existing else key] = value
        categories[name] = extensions


def _parse_ignore(raw: object, *, origin: str) -> list[str]:
    """Validate the ``ignore`` list."""
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise ConfigError(f"{origin}: 'ignore' deve ser uma lista de padrões (texto).")
    return [item.strip() for item in raw if item.strip()]
