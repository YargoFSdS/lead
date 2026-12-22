"""R1-R3: validação sintática da URL (spec 04, seção 8)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.providers.http.codes import FetchCode
from app.providers.http.url_guard import GuardedUrl, guard_url

C = FetchCode


def test_normaliza_host_ponto_final_e_remove_fragmento() -> None:
    assert guard_url("https://Empresa.Example./a?b=1#c") == GuardedUrl(
        "https", "empresa.example", 443, "/a?b=1"
    )


def test_caminho_padrao() -> None:
    assert guard_url("http://empresa.example") == GuardedUrl("http", "empresa.example", 80, "/")


def test_query_sem_caminho() -> None:
    assert guard_url("http://empresa.example?x=1") == GuardedUrl(
        "http", "empresa.example", 80, "/?x=1"
    )


def test_esquema_em_maiusculas() -> None:
    result = guard_url("HTTP://empresa.example/")
    assert isinstance(result, GuardedUrl)
    assert result.scheme == "http"


@pytest.mark.parametrize(
    "url",
    ["https://empresa.example:443/", "http://empresa.example:80/", "http://empresa.example:/"],
)
def test_portas_padrao_aceitas(url: str) -> None:
    assert isinstance(guard_url(url), GuardedUrl)


def test_idna() -> None:
    result = guard_url("https://münchen.example/")
    assert isinstance(result, GuardedUrl)
    assert result.host == "xn--mnchen-3ya.example"


@pytest.mark.parametrize(
    ("url", "code"),
    [
        # R1
        ("file:///etc/passwd", C.SCHEME_NOT_ALLOWED),
        ("ftp://empresa.example/a", C.SCHEME_NOT_ALLOWED),
        ("gopher://empresa.example/", C.SCHEME_NOT_ALLOWED),
        ("javascript:alert(1)", C.SCHEME_NOT_ALLOWED),
        ("data:text/html,oi", C.SCHEME_NOT_ALLOWED),
        ("//empresa.example/sem-esquema", C.SCHEME_NOT_ALLOWED),
        ("empresa.example/a", C.SCHEME_NOT_ALLOWED),
        ("/relativa", C.SCHEME_NOT_ALLOWED),
        # R2
        ("https://usuario:senha-ficticia@empresa.example/", C.CREDENTIALS_IN_URL),
        ("https://usuario@empresa.example/", C.CREDENTIALS_IN_URL),
        ("http://empresa.example@127.0.0.1/", C.CREDENTIALS_IN_URL),
        ("http://@empresa.example/", C.CREDENTIALS_IN_URL),
        ("http://empresa.example\\@127.0.0.1/", C.CREDENTIALS_IN_URL),
        ("http://127.0.0.1:80@empresa.example/", C.CREDENTIALS_IN_URL),
        # R3
        ("http://127.0.0.1/", C.HOST_NOT_ALLOWED),
        ("http://203.0.113.10/", C.HOST_NOT_ALLOWED),
        ("http://2130706433/", C.HOST_NOT_ALLOWED),
        ("http://0x7f.0.0.1/", C.HOST_NOT_ALLOWED),
        ("http://017700000001/", C.HOST_NOT_ALLOWED),
        ("http://127.1/", C.HOST_NOT_ALLOWED),
        ("http://[::1]/", C.HOST_NOT_ALLOWED),
        ("http://[::ffff:127.0.0.1]/", C.HOST_NOT_ALLOWED),
        ("http://localhost/", C.HOST_NOT_ALLOWED),
        ("http://intranet/", C.HOST_NOT_ALLOWED),
        ("http://servico.internal/", C.HOST_NOT_ALLOWED),
        ("http://impressora.local/", C.HOST_NOT_ALLOWED),
        ("http://painel.localhost/", C.HOST_NOT_ALLOWED),
        ("https://empresa.example:8443/", C.PORT_NOT_ALLOWED),
        ("http://empresa.example:22/", C.PORT_NOT_ALLOWED),
        ("http://empresa.example:6379/", C.PORT_NOT_ALLOWED),
        ("http://empresa.example:443/", C.PORT_NOT_ALLOWED),
        ("https://empresa.example:80/", C.PORT_NOT_ALLOWED),
        ("http://empresa.example:0/", C.PORT_NOT_ALLOWED),
        # redirecionamento inseguro: host antes da porta
        ("http://169.254.169.254/latest/meta-data/", C.HOST_NOT_ALLOWED),
        ("http://127.0.0.1:8000/admin", C.HOST_NOT_ALLOWED),
        # tabela da seção 8
        ("", C.INVALID_URL),
        ("   ", C.INVALID_URL),
        ("http://", C.INVALID_URL),
        ("http:///a", C.INVALID_URL),
        ("http://exa mple.example/", C.INVALID_URL),
        ("http://empresa.example/\r\nX: y", C.INVALID_URL),
        ("http://empresa.example/" + "a" * 1978, C.INVALID_URL),  # 2001 caracteres
        ("http://[fe80::1%25eth0]/", C.HOST_NOT_ALLOWED),
        ("http://0/", C.HOST_NOT_ALLOWED),
        ("http://1.1/", C.HOST_NOT_ALLOWED),
        ("http://empresa.123/", C.HOST_NOT_ALLOWED),
        ("http://a..example/", C.HOST_NOT_ALLOWED),
        (f"http://{'a' * 64}.example/", C.HOST_NOT_ALLOWED),
        ("http://" + ".".join(["a" * 63] * 3 + ["b" * 62]) + "/", C.HOST_NOT_ALLOWED),
        # adversariais
        ("http://empresa.example/\x00", C.INVALID_URL),
        ("http://empresa.example/\x7f", C.INVALID_URL),
        ("http://empresa.example/\x85", C.INVALID_URL),
        ("http://empresa.example/\u00a0", C.INVALID_URL),
        ("http://empresa.example/\u2028", C.INVALID_URL),
        ("http://empresa.example/\t", C.INVALID_URL),
        ("http:empresa.example", C.INVALID_URL),
        ("http://:80/", C.INVALID_URL),
        ("http://.", C.INVALID_URL),
        ("http://[::1", C.INVALID_URL),
        ("http://[x]/", C.INVALID_URL),
        ("http://empresa.example:abc/", C.INVALID_URL),
        ("http://empresa.example:99999/", C.INVALID_URL),
        ("http://empresa.example:-1/", C.INVALID_URL),
        ("http://empresa.example../", C.HOST_NOT_ALLOWED),
        ("http://127.0.0.1./", C.HOST_NOT_ALLOWED),
        ("http://127。0。0。1/", C.HOST_NOT_ALLOWED),
        ("http://127．0．0．1/", C.HOST_NOT_ALLOWED),
        ("http://１２７.0.0.1/", C.HOST_NOT_ALLOWED),
        ("http://127\u200b.0.0.1/", C.HOST_NOT_ALLOWED),
        ("http://0x7f.1/", C.HOST_NOT_ALLOWED),
        ("http://127.0.0.0x1/", C.HOST_NOT_ALLOWED),
        ("http://LOCALHOST./", C.HOST_NOT_ALLOWED),
        ("http://a.b.localhost./", C.HOST_NOT_ALLOWED),
        ("http://nas.home.arpa/", C.HOST_NOT_ALLOWED),
        ("http://x.in-addr.arpa/", C.HOST_NOT_ALLOWED),
        ("http://servico.onion/", C.HOST_NOT_ALLOWED),
        ("http://empresa.example\\.127.0.0.1/", C.HOST_NOT_ALLOWED),
        ("http://empresa.example%2f.127.0.0.1/", C.HOST_NOT_ALLOWED),
        ("http://127.0.0.1%2e/", C.HOST_NOT_ALLOWED),
        ("http://a:b:80/", C.HOST_NOT_ALLOWED),
        ("http://empresa.example\uff20127.0.0.1/", C.INVALID_URL),
        ("http://" + "ü" * 64 + ".example/", C.HOST_NOT_ALLOWED),
        ("http://ü..example/", C.HOST_NOT_ALLOWED),
        ("http://\ud800.example/", C.INVALID_URL),
    ],
)
def test_recusas(url: str, code: FetchCode) -> None:
    assert guard_url(url) == code


def test_host_sublocal_nao_confunde_com_sufixo() -> None:
    assert isinstance(guard_url("http://localidade.example/"), GuardedUrl)
    assert isinstance(guard_url("http://meulocal.com.br/"), GuardedUrl)
    assert isinstance(guard_url("http://empresa_x.example/"), GuardedUrl)


@given(st.text())
def test_nunca_levanta(text: str) -> None:
    result = guard_url(text)
    assert isinstance(result, GuardedUrl | FetchCode)


@given(st.text(alphabet="http:/\\@[]%.0123456789xf-ü。ab ?#", max_size=60))
def test_nunca_levanta_alfabeto_hostil(text: str) -> None:
    assert isinstance(guard_url(text), GuardedUrl | FetchCode)


@pytest.mark.parametrize(
    ("entrada", "caminho"),
    [
        ("/public/../private/x", "/private/x"),
        ("/./private/x", "/private/x"),
        ("/%23/../private/x", "/private/x"),
        ("/a/b/../../c?q=1", "/c?q=1"),
        ("/../x", "/x"),
        ("/a/.", "/a/"),
        ("/a/..", "/"),
    ],
)
def test_dot_segments_sao_removidos_do_caminho(entrada: str, caminho: str) -> None:
    guarded = guard_url(f"https://empresa.example{entrada}")
    assert isinstance(guarded, GuardedUrl)
    assert guarded.path_and_query == caminho


@pytest.mark.parametrize("url", ["https://empresa.example/\ud800", "https://\ud800.example/"])
def test_surrogate_solto_e_url_invalida(url: str) -> None:
    assert guard_url(url) is C.INVALID_URL


@pytest.mark.parametrize(
    "path",
    ["/a%2fb", "/a%2Fb", "/a%5cb", "/a%5Cb", "/a\\b", "/%2f", "/..%2fx"],
)
def test_separador_codificado_ou_barra_invertida_no_caminho_e_invalido(path: str) -> None:
    assert guard_url(f"https://empresa.example{path}") is FetchCode.INVALID_URL
