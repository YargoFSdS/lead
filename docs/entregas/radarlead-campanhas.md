# Entrega: campanhas no RadarLead (ADR-0009, passo 1)

> Data: 2026-12-22 · Repositório: `/home/usuario/Documentos/radarlead`, ramo `campanhas-passo1` (12 commits sobre `main` `10021ab`, sem push) · Plano: `docs/planos/radarlead-campanhas.md` · Status: **pronto para a revisão do Pedro**

## O que foi feito
- **Definição:** campanha definida em `campanhas/<slug>.toml`, com os campos:
  - `slug`, `nome`;
  - `cnaes`: até 200;
  - `ufs`: lista ou `"todas"`;
  - `municipios`: opcional, no formato `"Nome/UF"`;
  - `teto_empresas`: padrão 5.000, máximo 300.000;
  - `repeticao`: `uma_vez` ou `semanal`;
  - `perfil_nicho`: opcional.
- **Perfil genérico por CNAE:** empresa com o CNAE como principal ou secundário entra como `indício`. A regra 7 da auditoria tem um campo novo, `secundario_sem_prova_explicita`, que vem desligado. Desligado, nada muda para os nichos que já existem.
- **Comando:** `radarlead campanha listar | validar <slug> | rodar <slug>`. O `rodar` estima o volume e para acima de 300.000 empresas, a não ser com `--forcar-volume`. Depois roda a Porta 1 e o cruzamento com o mapa local e audita (CPF bloqueia, a não ser com `--forcar`).
- **Arquivo:** o mesmo CSV de 34 colunas da exportação normal, com o nome `campanha-<slug>-<UF>-<AAAAMMDD>.csv`. A gravação é atômica: o arquivo só aparece depois que a execução fica registrada.
- **Semanal:** cada execução traz só empresas novas ou alteradas. "Alterada" é mudança em uma das 14 colunas de identidade e contato, medida por hash. O disparo continua manual.
- **Privacidade:**
  - os nomes de sócios são apagados do banco da campanha depois da exportação;
  - o banco e o CSV ficam com permissão 0600 e as pastas com 0700;
  - CPF em qualquer célula de texto bloqueia a exportação;
  - não é gerado JSON nem XLSX.

## Evidência
- **Testes do RadarLead** (`.venv/bin/python -m unittest discover -s testes`):
  - os 131 testes das campanhas passam;
  - a suíte inteira tem só a falha que já existia, `test_ssrf_host_seguro_e_url_segura` (ver abaixo);
  - `scripts/verificar_seguranca.py` passa: 125 arquivos, 0 erros.
- **Ponta a ponta, conferido pelo orquestrador:**
  - `campanha rodar` com o Postgres falso dos testes gerou `campanha-teste-SC-20261222.csv`;
  - o nosso `import-companies` reconheceu o formato `radarlead` e gravou 2 empresas e 4 contatos, com o estado `hint`;
  - o reenvio do mesmo arquivo devolveu `already_imported: true`.

## Revisões
- **`revisor`:** APROVADO. Achou 2 MÉDIO e 3 BAIXO, todos sobre testes faltando ou avisos ao usuário. Foram corrigidos.
- **`revisor-seguranca`:** 3 ALTO, 5 MÉDIO e 6 BAIXO. Todos os ALTO e MÉDIO foram corrigidos com teste vermelho antes da correção, no commit `271667c`:
  - `rodar` sem `--banco` quebrava;
  - a guarda de volume não enxergava o CNAE secundário;
  - um teto gigante gravava o CSV sem registrar a execução.
- A RC-11 achou de forma independente o mesmo defeito do `--banco`.

## Para o Pedro revisar
1. **Auditoria:** a regra 7 tem o campo novo `secundario_sem_prova_explicita` (P1).
2. **Banco de cada campanha:** cada campanha tem o banco próprio, `RADAR_DADOS/campanhas/<slug>.sqlite` (P2), com as tabelas novas `campanha_execucoes` e `campanha_entregas` (P6).
3. **Memória da Porta 1:** com `"todas"` as UFs, ela continua carregando tudo na memória. A guarda de 300.000 é o freio (P3).
4. **Sites:** a leitura de sites ficou fora (P4).

### Fora do escopo, só para avisar
- **Teste de SSRF que já falhava:** um IPv4 público escrito como IPv6 (`::ffff:93.184.216.34`) passa pelo filtro, mas não dá para explorar. Correção barata: recusar endereço IPv4 escrito como IPv6. Há dois pontos fracos que ninguém testou:
  - quando a consulta de DNS falha, o endereço é liberado;
  - a consulta de DNS é separada da conexão, o que abre espaço para *DNS rebinding*.
- **Neutralização de fórmula:** não cobre `\n=`, NBSP, ZWSP nem `＝` de largura total. O risco é baixo.
- **Auditoria de CPF:** só olha seis campos (`auditoria.py`). A campanha agora confere todas as células, mas a exportação normal continua igual.

## Limitações conhecidas
- **`uma_vez` com teto:** as empresas que passam do teto não saem depois. Isso segue a decisão D2 e está no guia.
- **`perfil_nicho`:** a estimativa de volume usa só os CNAEs da campanha, e a Porta 1 usa os do nicho. A estimativa pode ficar abaixo do real.
- **Contagem real:** a consulta de estimativa só foi testada contra o Postgres falso.
