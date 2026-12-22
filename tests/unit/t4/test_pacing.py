"""R14: ritmo por host (funções puras e relógio explícito, sem sleep)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.providers.http.pacing import HostPacer, exceeds_ceiling

T = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)
HOST = "empresa.example"


def test_primeira_requisicao_ao_host_nao_espera() -> None:
    pacer = HostPacer()
    assert pacer.wait_seconds(HOST, 0.0, now=T) == 0.0


def test_pausa_minima_de_um_segundo_logo_apos_a_leitura() -> None:
    pacer = HostPacer()
    pacer.mark(HOST, now=T)
    assert pacer.wait_seconds(HOST, 0.0, now=T) == 1.0


def test_pausa_diminui_com_o_tempo_decorrido() -> None:
    pacer = HostPacer()
    pacer.mark(HOST, now=T)
    assert pacer.wait_seconds(HOST, 0.0, now=T + timedelta(seconds=0.4)) == 0.6


def test_pausa_zera_depois_do_intervalo_minimo() -> None:
    pacer = HostPacer()
    pacer.mark(HOST, now=T)
    assert pacer.wait_seconds(HOST, 0.0, now=T + timedelta(seconds=2)) == 0.0


def test_crawl_delay_de_cinco_segundos_vale_cinco() -> None:
    pacer = HostPacer()
    pacer.mark(HOST, now=T)
    assert pacer.wait_seconds(HOST, 5.0, now=T) == 5.0


def test_crawl_delay_acima_do_teto_vale_dez_segundos() -> None:
    pacer = HostPacer()
    pacer.mark(HOST, now=T)
    assert pacer.wait_seconds(HOST, 60.0, now=T) == 10.0


def test_exceeds_ceiling_no_limite_e_falso() -> None:
    assert exceeds_ceiling(10.0) is False


def test_exceeds_ceiling_acima_do_limite_e_verdadeiro() -> None:
    assert exceeds_ceiling(10.5) is True


def test_max_hosts_descarta_o_host_mais_antigo() -> None:
    pacer = HostPacer(max_hosts=2)
    pacer.mark("a.example", now=T)
    pacer.mark("b.example", now=T + timedelta(seconds=1))
    pacer.mark("c.example", now=T + timedelta(seconds=2))
    # "a" saiu do registro: volta a não ter pausa.
    assert pacer.wait_seconds("a.example", 0.0, now=T + timedelta(seconds=2)) == 0.0
    # "c" continua registrado.
    assert pacer.wait_seconds("c.example", 0.0, now=T + timedelta(seconds=2)) == 1.0
