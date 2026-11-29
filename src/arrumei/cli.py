"""Command-line interface."""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TextIO

from arrumei import __version__
from arrumei.config import default_config_text, load_rules
from arrumei.console import Console
from arrumei.errors import ArrumeiError
from arrumei.executor import apply_plan
from arrumei.planner import Options, build_plan
from arrumei.report import (
    render_failures,
    render_header,
    render_organize_footer,
    render_plan,
    render_summary,
    render_undo,
)
from arrumei.safety import validate_target
from arrumei.undo import undo_last

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130

COMMANDS = ("organize", "undo", "config")
_TOP_LEVEL_FLAGS = ("-h", "--help", "-V", "--version")

EXAMPLES = """\
exemplos:
  arrumei ~/Downloads                      simula (nada é movido)
  arrumei ~/Downloads --apply              organiza de verdade
  arrumei ~/Downloads --by-date --apply    Imagens/2024/03/...
  arrumei ~/Downloads --move-duplicates    separa duplicatas em _Duplicados
  arrumei undo ~/Downloads                 desfaz a última execução
  arrumei config -o regras.yaml            exporta as regras padrão
"""


class _HelpFormatter(argparse.RawDescriptionHelpFormatter):
    """Help formatter with a Portuguese usage prefix."""

    def add_usage(
        self,
        usage: str | None,
        actions: Iterable[argparse.Action],
        groups: Iterable[argparse._MutuallyExclusiveGroup],
        prefix: str | None = None,
    ) -> None:
        super().add_usage(usage, actions, groups, prefix if prefix is not None else "uso: ")


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser.

    Returns:
        The configured parser.
    """
    parser = argparse.ArgumentParser(
        prog="arrumei",
        description="Organiza os arquivos de uma pasta em subpastas por categoria.\n"
        "Sem --apply, apenas simula: nada é movido.",
        epilog=EXAMPLES,
        formatter_class=_HelpFormatter,
        add_help=False,
    )
    _localize(parser)
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="mostra a versão e sai",
    )

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "-v", "--verbose", action="store_true", help="mostra detalhes (ignorados, tamanhos...)"
    )
    common.add_argument("--no-color", action="store_true", help="desativa as cores")

    commands = parser.add_subparsers(dest="command", metavar="COMANDO", title="comandos")

    organize = commands.add_parser(
        "organize",
        parents=[common],
        formatter_class=_HelpFormatter,
        add_help=False,
        help="organiza a pasta (comando padrão)",
        description="Organiza a PASTA. Sem --apply, apenas mostra o que seria feito.",
        epilog=EXAMPLES,
    )
    _localize(organize)
    organize.add_argument("folder", type=Path, metavar="PASTA", help="pasta a organizar")
    mode = organize.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        dest="apply",
        action="store_false",
        help="apenas mostra o que seria feito (padrão)",
    )
    mode.add_argument("--apply", dest="apply", action="store_true", help="move os arquivos")
    organize.set_defaults(apply=False)
    organize.add_argument(
        "--by-date",
        action="store_true",
        help="cria subpastas por ano/mês de modificação (ex.: Imagens/2024/03)",
    )
    organize.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="inclui arquivos das subpastas (achata a estrutura)",
    )
    organize.add_argument(
        "-i",
        "--ignore",
        action="append",
        default=[],
        metavar="PADRÃO",
        help="padrão glob a ignorar; pode repetir (ex.: --ignore '*.iso')",
    )
    organize.add_argument(
        "-d",
        "--move-duplicates",
        action="store_true",
        help="move duplicatas (mesmo SHA-256) para _Duplicados",
    )
    organize.add_argument(
        "-c",
        "--config",
        type=Path,
        metavar="ARQUIVO",
        help="arquivo YAML com regras (padrão: .arrumei.yaml na pasta ou regras embutidas)",
    )

    undo = commands.add_parser(
        "undo",
        parents=[common],
        formatter_class=_HelpFormatter,
        add_help=False,
        help="desfaz a última execução",
        description="Desfaz a última execução de --apply na PASTA, usando o log JSON.",
    )
    _localize(undo)
    undo.add_argument("folder", type=Path, metavar="PASTA", help="pasta organizada antes")
    undo.add_argument("--dry-run", action="store_true", help="apenas mostra o que seria desfeito")

    config = commands.add_parser(
        "config",
        formatter_class=_HelpFormatter,
        add_help=False,
        help="mostra (ou salva) as regras padrão em YAML",
        description="Mostra as regras padrão em YAML, prontas para personalizar.",
    )
    _localize(config)
    config.add_argument(
        "-o",
        "--output",
        type=Path,
        metavar="ARQUIVO",
        help="salva as regras em ARQUIVO (UTF-8; nunca sobrescreve)",
    )
    return parser


def _localize(parser: argparse.ArgumentParser) -> None:
    """Apply Portuguese section titles and help option to a subparser."""
    parser._positionals.title = "argumentos"
    parser._optionals.title = "opções"
    parser.add_argument("-h", "--help", action="help", help="mostra esta ajuda e sai")


def _normalize_argv(argv: list[str]) -> list[str]:
    """Make ``organize`` the default command (``arrumei PASTA``)."""
    if argv and argv[0] not in COMMANDS and argv[0] not in _TOP_LEVEL_FLAGS:
        return ["organize", *argv]
    return argv


def _configure_streams() -> None:
    """Never crash on characters the terminal encoding cannot show."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command-line interface.

    Args:
        argv: Arguments without the program name (defaults to ``sys.argv``).

    Returns:
        The process exit code.
    """
    _configure_streams()
    arguments = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    if not arguments:
        parser.print_help()
        return EXIT_USAGE
    args = parser.parse_args(_normalize_argv(arguments))
    console = Console(
        color=False if getattr(args, "no_color", False) else None,
        verbose=getattr(args, "verbose", False),
    )
    try:
        if args.command == "config":
            return _run_config(args, console)
        if args.command == "undo":
            return _run_undo(args, console)
        return _run_organize(args, console)
    except ArrumeiError as exc:
        console.error(str(exc))
        return EXIT_ERROR
    except KeyboardInterrupt:
        console.error("interrompido pelo usuário (o log foi salvo; use 'arrumei undo').")
        return EXIT_INTERRUPTED


def write_utf8(stream: TextIO, text: str) -> None:
    """Write ``text`` as UTF-8 bytes when the stream allows it.

    Keeps ``arrumei config > regras.yaml`` in UTF-8 even where the terminal
    encoding is a legacy code page (as on Windows).

    Args:
        stream: Text stream, usually standard output.
        text: Text to write.
    """
    buffer = getattr(stream, "buffer", None)
    if buffer is None:
        stream.write(text)
        return
    stream.flush()
    buffer.write(text.encode("utf-8"))
    buffer.flush()


def _run_config(args: argparse.Namespace, console: Console) -> int:
    """Handle ``arrumei config``."""
    text = default_config_text()
    output: Path | None = args.output
    if output is None:
        write_utf8(console.stream, text)
        return EXIT_OK
    try:
        with output.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except FileExistsError:
        raise ArrumeiError(f"O arquivo {output} já existe; escolha outro nome.") from None
    except OSError as exc:
        raise ArrumeiError(f"Não foi possível salvar {output}: {exc.strerror or exc}") from exc
    console.print(f"Regras salvas em {output}.")
    console.print(f"Edite o arquivo e use: arrumei PASTA --config {output}")
    return EXIT_OK


def _run_organize(args: argparse.Namespace, console: Console) -> int:
    """Handle ``arrumei organize``."""
    root = validate_target(args.folder)
    rules = load_rules(args.config, root)
    options = Options(
        by_date=args.by_date,
        recursive=args.recursive,
        move_duplicates=args.move_duplicates,
        ignore=tuple(args.ignore),
    )
    render_header(console, root, mode="ORGANIZANDO", simulated=not args.apply)
    console.detail(f"Regras: {rules.source}")
    plan = build_plan(root, rules, options)
    console.detail(f"Hash SHA-256 calculado para {plan.hashed} arquivo(s).")
    render_plan(console, plan)

    if not args.apply or not plan.actions:
        if plan.analyzed:
            render_summary(console, plan)
        render_organize_footer(console, plan, None, target=str(args.folder))
        return EXIT_OK

    result = apply_plan(plan)
    render_failures(console, result)
    render_summary(console, plan, result)
    render_organize_footer(console, plan, result, target=str(args.folder))
    return EXIT_ERROR if result.failures else EXIT_OK


def _run_undo(args: argparse.Namespace, console: Console) -> int:
    """Handle ``arrumei undo``."""
    root = validate_target(args.folder)
    render_header(console, root, mode="DESFAZENDO", simulated=args.dry_run)
    result = undo_last(root, dry_run=args.dry_run)
    render_undo(console, result)
    failed = any(item.reason for item in result.items)
    return EXIT_ERROR if failed else EXIT_OK
