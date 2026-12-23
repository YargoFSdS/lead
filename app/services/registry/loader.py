"""Carga do registro a partir da lista do RadarLead (spec 02 Parte I, R10, R17 a R22; I.5 e I.10).

`load_registry` é a assinatura congelada da spec 00. `run_load` recebe o provedor gratuito por
parâmetro, para os testes injetarem um fictício (I.5).

Nada é escrito fora de `registry_records` (R21). Nenhuma chamada a provedor (R13). Nada do que
vem da lista (CNPJ, e-mail, domínio, caminho, linha) vai para o log (I.10).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.logging import get_logger
from app.core.normalize import CnpjError, is_free_email_domain, normalize_cnpj
from app.domain.deps import Deps
from app.domain.enums import EmailDomainKind
from app.domain.models import RegistryLoadSummary
from app.repositories import registry as registry_repo
from app.repositories.types import RegistryRecordUpsert
from app.services.registry.errors import REGISTRY_SNAPSHOT_INVALID, RegistryLoadError
from app.services.registry.list_files import find_list_files
from app.services.registry.list_reader import ListLead, iter_list_batches
from app.services.registry.queries import load_imported_cnpjs, shared_domain_fqdns
from app.services.registry.records import build_record, clean_list_cell

REGISTRY_WRITE_BATCH = 1_000  # R20: gravação em lotes de até 1.000, uma transação por lote

_SNAPSHOT_RE = re.compile(r"\d{4}-(0[1-9]|1[0-2])", re.ASCII)
_log = get_logger(__name__)


async def load_registry(deps: Deps, *, directory: Path, snapshot: str) -> RegistryLoadSummary:
    return await run_load(deps, directory=directory, snapshot=snapshot)


async def run_load(
    deps: Deps,
    *,
    directory: Path,
    snapshot: str,
    is_free_domain: Callable[[str], bool] = is_free_email_domain,
) -> RegistryLoadSummary:
    started = deps.clock.monotonic()
    run = _LoadRun(deps, snapshot=snapshot, is_free_domain=is_free_domain)
    try:
        if _SNAPSHOT_RE.fullmatch(snapshot) is None:
            raise RegistryLoadError(REGISTRY_SNAPSHOT_INVALID)
        files = await asyncio.to_thread(find_list_files, directory)
        _log.info("registry.load.started", extra={"snapshot": snapshot})
        await run.prepare()
        for arquivo in files.accepted:
            await run.read_file(arquivo)
            _log.info(
                "registry.load.pass_completed",
                extra={"snapshot": snapshot, "rows_scanned": run.totals.rows_scanned},
            )
        await run.flush()
    except RegistryLoadError:
        _log.error("registry.load.failed", exc_info=True, extra={"snapshot": snapshot})
        raise
    totais = run.totals
    _log.info(
        "registry.load.completed",
        extra={
            "snapshot": snapshot,
            "list_files": len(files.accepted),
            "files_ignored": files.ignored,
            "rows_malformed": totais.rows_malformed,
            "imported_without_record": len(run.wanted - run.seen),
            "upserted": totais.upserted,
            "skipped_older_snapshot": totais.skipped_older_snapshot,
            "email_domain_invalid": totais.email_domain_invalid,
            "domains_corporate": totais.domains_corporate,
            "domains_free": totais.domains_free,
            "domains_shared": totais.domains_shared,
            "duration_seconds": round(deps.clock.monotonic() - started, 3),
        },
    )
    return RegistryLoadSummary(
        snapshot=snapshot,
        files_read=len(files.accepted),
        rows_scanned=totais.rows_scanned,
        rows_matched=len(run.seen),
    )


@dataclass
class _Totals:
    rows_scanned: int = 0
    rows_malformed: int = 0
    upserted: int = 0
    skipped_older_snapshot: int = 0
    email_domain_invalid: int = 0
    domains_corporate: int = 0
    domains_free: int = 0
    domains_shared: int = 0


class _LoadRun:
    """Estado de uma carga: CNPJs importados, já cruzados e fila de gravação."""

    def __init__(
        self,
        deps: Deps,
        *,
        snapshot: str,
        is_free_domain: Callable[[str], bool],
    ) -> None:
        self._deps = deps
        self._snapshot = snapshot
        self._is_free_domain = is_free_domain
        self.totals = _Totals()
        self.wanted: set[str] = set()
        self.seen: set[str] = set()
        self._shared: frozenset[str] = frozenset()
        self._pending: list[RegistryRecordUpsert] = []

    async def prepare(self) -> None:
        async with self._deps.session_factory() as session, session.begin():
            self.wanted = await load_imported_cnpjs(session)
            self._shared = await shared_domain_fqdns(session)

    async def read_file(self, path: Path) -> None:
        lotes = iter_list_batches(path)
        while (lote := await asyncio.to_thread(next, lotes, None)) is not None:
            for linha in lote:
                registro = self._ingest(linha)
                if registro is not None:
                    self._pending.append(registro)
                    if len(self._pending) >= REGISTRY_WRITE_BATCH:
                        await self.flush()

    async def flush(self) -> None:
        if not self._pending:
            return
        lote, self._pending = self._pending, []
        async with self._deps.session_factory() as session, session.begin():
            gravadas = await registry_repo.bulk_upsert_registry_records(
                session, lote, now=self._deps.clock.now()
            )
        self.totals.upserted += gravadas
        self.totals.skipped_older_snapshot += len(lote) - gravadas

    def _ingest(self, linha: ListLead) -> RegistryRecordUpsert | None:
        """Conta a linha e devolve o registro a gravar, ou None se ela não entra."""
        totais = self.totals
        totais.rows_scanned += 1
        cnpj = _cnpj_or_none(linha["cnpj"])
        if cnpj is None:
            totais.rows_malformed += 1
            return None
        if cnpj not in self.wanted or cnpj in self.seen:
            return None
        self.seen.add(cnpj)
        registro, sinal = build_record(
            cnpj=cnpj,
            email_cell=linha["e-mail"],
            snapshot=self._snapshot,
            is_free_domain=self._is_free_domain,
            shared_domains=self._shared,
        )
        if sinal.invalid:
            totais.email_domain_invalid += 1
        elif sinal.kind is EmailDomainKind.FREE_PROVIDER:
            totais.domains_free += 1
        elif sinal.kind is EmailDomainKind.SHARED:
            totais.domains_shared += 1
        elif sinal.kind is EmailDomainKind.CORPORATE:
            totais.domains_corporate += 1
        return registro


def _cnpj_or_none(celula: str | None) -> str | None:
    """CNPJ normalizado, ou None se a célula é vazia ou inválida (o valor nunca é logado)."""
    limpa = clean_list_cell(celula)
    if limpa is None:
        return None
    try:
        return normalize_cnpj(limpa)
    except CnpjError:
        return None
