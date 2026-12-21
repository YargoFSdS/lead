"""Linha de comando (spec 00, §5.10). `python -m app.cli <comando>`."""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger
from app.core.settings import get_settings
from app.services.domain_discovery.evaluation import evaluate_domains
from app.services.ingestion.importer import import_companies
from app.services.registry.loader import load_registry
from app.wiring import build_deps

logger = get_logger(__name__)

_SNAPSHOT = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")


def _snapshot(valor: str) -> str:
    if not _SNAPSHOT.match(valor):
        raise argparse.ArgumentTypeError("use AAAA-MM (mês de 01 a 12)")
    return valor


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    imp = sub.add_parser("import-companies")
    imp.add_argument("--file", type=Path, required=True)

    reg = sub.add_parser("registry").add_subparsers(dest="registry_command", required=True)
    load = reg.add_parser("load")
    load.add_argument("--dir", type=Path, required=True)
    load.add_argument("--snapshot", type=_snapshot, required=True)

    ev = sub.add_parser("eval-domains")
    ev.add_argument("--golden", type=Path, required=True)
    return parser


async def _run(args: argparse.Namespace) -> str:
    deps = build_deps()
    if args.command == "import-companies":
        with args.file.open("rb") as stream:
            imported = await import_companies(deps, stream=stream, filename=args.file.name)
        return imported.model_dump_json()
    elif args.command == "registry":
        loaded = await load_registry(deps, directory=args.dir, snapshot=args.snapshot)
        return loaded.model_dump_json()
    report = await evaluate_domains(deps, golden=args.golden)
    return report.model_dump_json()


def _log_level() -> str:
    try:
        return str(get_settings().log_level)
    except Exception:  # configuração inválida: o erro aparece depois, com o código certo
        return "INFO"


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    caminho: Path | None = getattr(args, "file", None) or getattr(args, "dir", None)
    caminho = caminho or getattr(args, "golden", None)
    if caminho is None or not (
        caminho.is_dir() if args.command == "registry" else caminho.is_file()
    ):
        print("error: arquivo ou diretório inexistente", file=sys.stderr)
        return 2
    configure_logging(_log_level())
    try:
        saida = asyncio.run(_run(args))
    except AppError as exc:
        print(exc.code, file=sys.stderr)
        return 1
    except NotImplementedError as exc:
        print(f"not implemented: {exc}", file=sys.stderr)
        return 1
    except Exception:  # o traceback pode carregar dado pessoal: só o tipo vai ao log
        logger.error("cli.unexpected_error", exc_info=True)
        print("UNEXPECTED", file=sys.stderr)
        return 1
    print(saida)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
