# Pedido t1-001: testes da Fase 0 que exigem o stub da T1

- **Trilha:** T1
- **Arquivo(s) fora dos caminhos da trilha:** `tests/unit/f0/test_stubs.py`, `tests/unit/f0/test_cli.py`
- **Tipo:** outro (testes da Fase 0)
- **Bloqueia:** tarefa T1-20 de `docs/planos/t1.md` (trocar o corpo de `app/services/ingestion/importer.py`) e, por ela, os quatro cenários `@R16` de `importacao_empresas.feature` e `importacao_radarlead.feature`
- **Estado:** aprovado pelo dono (2026-12-22); aplicado na T1-20. Além das duas edições, saiu o `import io` de `test_stubs.py`, que ficou sem uso (ruff F401).

## O que falta

Dois testes da Fase 0 afirmam que `import_companies` e `import_review_decisions` **ainda são stubs**. Quando a T1 trocar o corpo (que é o que a spec 00 §5.9 manda), eles ficam vermelhos, e a T1 não pode editar `tests/unit/f0/`:

- `tests/unit/f0/test_stubs.py`, lista `N_STUBS`: as duas entradas de `app.services.ingestion.importer` esperam `NotImplementedError("T1: …")`.
- `tests/unit/f0/test_cli.py::test_import_stub_nao_implementado`: espera código 1 e `not implemented` ao rodar `import-companies` com `build_deps` trocado por `object()`.

As outras sete trilhas vão bater no mesmo ponto com os próprios stubs.

## Mudança proposta

Autorizar a T1 a fazer, **no mesmo commit** em que troca o corpo de `importer.py`, exatamente estas duas edições (nada mais em `tests/unit/f0/`):

```python
# tests/unit/f0/test_stubs.py — remover de N_STUBS as duas entradas da T1
#   ("app.services.ingestion.importer", "import_companies", "T1", ...)
#   ("app.services.ingestion.importer", "import_review_decisions", "T1", ...)
# A lista de assinaturas (as linhas com "deps, *, stream, filename") NÃO muda:
# o teste de assinatura continua valendo para os dois símbolos.

# tests/unit/f0/test_cli.py — test_import_stub_nao_implementado passa a simular o stub,
# para o caminho "not implemented" da CLI continuar coberto sem depender da T1:
def test_import_stub_nao_implementado(cli, tmp_path, monkeypatch, capsys):
    async def stub(*_a: object, **_k: object) -> None:
        raise NotImplementedError("T1: import_companies")

    monkeypatch.setattr(cli, "import_companies", stub)
    arq = tmp_path / "empresas.csv"
    arq.write_bytes(b"cnpj\n")
    assert cli.main(["import-companies", "--file", str(arq)]) == 1
    err = capsys.readouterr().err
    assert "not implemented" in err
    assert "Traceback" not in err
```

Regra geral sugerida para a spec 00 §12 ("Não precisa de pedido"): ao substituir um stub `N`, a trilha dona remove a entrada correspondente de `N_STUBS` e ajusta o teste de CLI que dependia dele, no mesmo commit.

## Por que não dá para resolver dentro da trilha

Os dois arquivos ficam em `tests/unit/f0/`, fora dos caminhos da spec 01. Sem a edição, `make test` não fica verde com o stub substituído.

## Impacto em outras trilhas

Nenhum agora. Se a regra geral for aceita, T2, T3, T5, T6, T7 e T8 fazem a mesma coisa com os próprios stubs, sem pedido.

## Migração

Nenhuma.
