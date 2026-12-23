"""Dublês de `ApiServices` dos cenários da T8 (spec 08, §7).

Importador, estimador e função de score são fakes locais: a spec 00 negou `FakeCsvImporter` e
`FakeJobEstimator`. Cada um anota as chamadas em `calls` para o `Então` conferir.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import BinaryIO, Literal
from uuid import UUID

from app.api.post_import import PostImportResult
from app.core.errors import PermanentError
from app.core.hashing import sha256_hex
from app.domain.deps import Deps
from app.domain.enums import ImportKind, ImportStatus, Step
from app.domain.models import ContactScoreInput, ImportSummary, JobEstimate, JobOptions
from app.repositories import imports as imports_repo


def _sem_custo() -> dict[str, Decimal]:
    return {
        "search": Decimal("0"),
        "llm": Decimal("0"),
        "email_verification": Decimal("0"),
        "total": Decimal("0"),
    }


@dataclass
class FakeImporter:
    """Substitui `import_companies` e `import_review_decisions` (T1) em `ApiServices`."""

    accepted: int = 0
    rejected: list[tuple[int, str]] = field(default_factory=list)
    file_error: str | None = None
    calls: list[tuple[str, str]] = field(default_factory=list)

    async def companies(self, deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary:
        return await self._importa(ImportKind.COMPANIES, deps, stream=stream, filename=filename)

    async def review(self, deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary:
        return await self._importa(
            ImportKind.REVIEW_DECISIONS, deps, stream=stream, filename=filename
        )

    async def _importa(
        self, kind: ImportKind, deps: Deps, *, stream: BinaryIO, filename: str
    ) -> ImportSummary:
        self.calls.append((kind.value, filename))
        if self.file_error is not None:
            raise PermanentError("", error_code=self.file_error)  # sem gravar nada
        sha256 = sha256_hex(stream.read())
        agora = deps.clock.now()
        total = self.accepted + len(self.rejected)
        relatorio: Sequence[Mapping[str, int | str]] = [
            {"line": linha, "reason": motivo} for linha, motivo in self.rejected
        ]
        async with deps.session_factory() as sessao, sessao.begin():
            import_id, criado = await imports_repo.create_import(
                sessao, kind=kind, filename=filename, sha256=sha256, now=agora
            )
            if not criado and kind is ImportKind.COMPANIES:
                # reenvio de COMPANIES já importado: nada é regravado (spec 08, R5 e R6)
                ja = await imports_repo.get_import(sessao, import_id)
                assert ja is not None
                return ImportSummary(
                    import_id=import_id,
                    row_count=ja.row_count,
                    accepted_count=ja.accepted_count,
                    rejected_count=ja.rejected_count,
                    already_imported=True,
                )
            await imports_repo.finish_import(
                sessao,
                import_id,
                status=ImportStatus.COMPLETED,
                row_count=total,
                accepted_count=self.accepted,
                rejected_count=len(self.rejected),
                rejected_report=relatorio,
            )
        return ImportSummary(
            import_id=import_id,
            row_count=total,
            accepted_count=self.accepted,
            rejected_count=len(self.rejected),
            already_imported=False,
        )


@dataclass
class FakeEstimator:
    """Substitui `estimate_job` (T7) em `ApiServices`; devolve o `JobEstimate` configurado."""

    companies: int = 0
    by_step: dict[Step, int] = field(default_factory=dict)
    estimated_cost_usd: dict[str, Decimal] = field(default_factory=_sem_custo)
    assumptions: tuple[str, ...] = ()
    calls: list[tuple[UUID, int | None, JobOptions]] = field(default_factory=list)

    async def __call__(
        self,
        deps: Deps,
        *,
        import_id: UUID,
        max_companies: int | None,
        options: JobOptions,
    ) -> JobEstimate:
        self.calls.append((import_id, max_companies, options))
        return JobEstimate(
            companies=self.companies,
            by_step=dict(self.by_step),
            estimated_cost_usd=dict(self.estimated_cost_usd),
            assumptions=self.assumptions,
        )


@dataclass
class FakeScore:
    """Substitui `score_contact` (T5) em `ApiServices`.

    `modo="fixo"` devolve `valor` (padrão 50). `modo="confiança"` devolve a confiança do
    departamento em 0 a 100, para o cenário que põe um score diferente por contato.
    """

    modo: Literal["fixo", "confiança"] = "fixo"
    valor: int = 50
    calls: list[ContactScoreInput] = field(default_factory=list)

    def __call__(self, data: ContactScoreInput) -> int:
        self.calls.append(data)
        if self.modo == "confiança":
            return round(data.department_confidence * 100)
        return self.valor


@dataclass
class FakePostImport:
    """Substitui `after_companies_import` (spec 08, R4 item 8) em `ApiServices`.

    `modo="nao_reconhece"` (padrão) devolve `registry_loaded=False`; `"carrega"` devolve True;
    `"falha"` levanta `PermanentError` com `codigo`, sem gravar nada.
    """

    modo: Literal["nao_reconhece", "carrega", "falha"] = "nao_reconhece"
    codigo: str = ""
    calls: list[UUID] = field(default_factory=list)

    async def __call__(self, deps: Deps, *, import_id: UUID, stream: BinaryIO) -> PostImportResult:
        self.calls.append(import_id)
        if self.modo == "falha":
            raise PermanentError("", error_code=self.codigo)
        return PostImportResult(registry_loaded=self.modo == "carrega")
