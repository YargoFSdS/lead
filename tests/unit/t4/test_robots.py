"""R13: interpretação do robots.txt e cache em memória."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.providers.http.robots import (
    ROBOTS_CACHE_MAX_ORIGINS,
    RobotsCache,
    RobotsPolicy,
    policy_from_response,
    product_token,
    unavailable,
)

T0 = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
AGENT = "LeadIntelBot"


def _ok(text: str, agent: str = AGENT) -> RobotsPolicy:
    return policy_from_response(http_status=200, content_type="text/plain", text=text, agent=agent)


@pytest.mark.parametrize(
    ("user_agent", "token"),
    [
        ("LeadIntelBot/0.1 (+https://operador.example/bot)", "LeadIntelBot"),
        ("Bot/1.0 (+url)", "Bot"),
        ("Bot", "Bot"),
        ("Bot (+url)", "Bot"),
    ],
)
def test_product_token(user_agent: str, token: str) -> None:
    assert product_token(user_agent) == token


@pytest.mark.parametrize(
    ("status", "ctype", "text", "expected"),
    [
        (200, "text/plain", "User-agent: *\nDisallow:\n", "OK"),
        (200, None, "User-agent: *\nDisallow:\n", "OK"),
        (200, "text/plain", "", "ABSENT"),
        (200, "text/plain", "   \n", "ABSENT"),
        (200, "text/html; charset=utf-8", "<html>erro</html>", "ABSENT"),
        (404, "text/plain", "x", "ABSENT"),
        (410, None, "", "ABSENT"),
        (400, None, "", "ABSENT"),
        (401, None, "", "FORBIDDEN"),
        (403, None, "", "FORBIDDEN"),
        (429, None, "", "UNAVAILABLE"),
        (500, None, "", "UNAVAILABLE"),
        (503, None, "", "UNAVAILABLE"),
    ],
)
def test_status_table(status: int, ctype: str | None, text: str, expected: str) -> None:
    policy = policy_from_response(http_status=status, content_type=ctype, text=text, agent=AGENT)
    assert policy.status == expected


def test_disallow_and_allow() -> None:
    policy = _ok("User-agent: *\nDisallow: /privado\n")
    assert not policy.allows("https://h.example/privado/x")
    assert policy.allows("https://h.example/")


def test_specific_group_beats_star() -> None:
    text = "User-agent: *\nDisallow: /\n\nUser-agent: LeadIntelBot\nDisallow: /x\n"
    policy = _ok(text)
    assert policy.allows("https://h.example/contato")
    assert not policy.allows("https://h.example/x")


def test_allow_before_disallow_is_respected() -> None:
    text = "User-agent: *\nAllow: /privado/publico\nDisallow: /privado\n"
    policy = _ok(text)
    assert policy.allows("https://h.example/privado/publico/x")
    assert not policy.allows("https://h.example/privado/y")


@pytest.mark.parametrize(
    ("line", "delay"),
    [("Crawl-delay: 5", 5.0), ("Crawl-delay: 60", 60.0), ("Crawl-delay: abc", 0.0), ("", 0.0)],
)
def test_crawl_delay(line: str, delay: float) -> None:
    assert _ok(f"User-agent: *\n{line}\nDisallow:\n").crawl_delay == delay


def test_absent_allows_all() -> None:
    policy = policy_from_response(http_status=404, content_type=None, text="", agent=AGENT)
    assert policy.allows("https://h.example/qualquer")
    assert policy.crawl_delay == 0.0


@pytest.mark.parametrize("status", [401, 403, 503])
def test_forbidden_and_unavailable_block_all(status: int) -> None:
    policy = policy_from_response(http_status=status, content_type=None, text="", agent=AGENT)
    assert not policy.allows("https://h.example/")
    assert not policy.allows("https://h.example/contato")


def test_unavailable_helper() -> None:
    policy = unavailable()
    assert policy.status == "UNAVAILABLE"
    assert not policy.allows("https://h.example/")


def test_repr_hides_robots_text() -> None:
    policy = _ok("User-agent: *\nDisallow: /segredo-interno\n")
    assert "segredo-interno" not in repr(policy)


def test_cache_ttl_by_status() -> None:
    cache = RobotsCache()
    cache.put("https://a.example", _ok("User-agent: *\nDisallow:\n"), now=T0)
    cache.put("https://b.example", unavailable(), now=T0)
    assert cache.get("https://a.example", now=T0 + timedelta(seconds=3599)) is not None
    assert cache.get("https://a.example", now=T0 + timedelta(seconds=3600)) is None
    assert cache.get("https://b.example", now=T0 + timedelta(seconds=59)) is not None
    assert cache.get("https://b.example", now=T0 + timedelta(seconds=60)) is None


@pytest.mark.parametrize("status", [404, 403])
def test_cache_long_ttl_for_absent_and_forbidden(status: int) -> None:
    cache = RobotsCache()
    policy = policy_from_response(http_status=status, content_type=None, text="", agent=AGENT)
    cache.put("https://a.example", policy, now=T0)
    assert cache.get("https://a.example", now=T0 + timedelta(seconds=3599)) is not None
    assert cache.get("https://a.example", now=T0 + timedelta(seconds=3600)) is None


def test_cache_miss() -> None:
    assert RobotsCache().get("https://x.example", now=T0) is None


def test_cache_evicts_oldest_beyond_limit() -> None:
    cache = RobotsCache()
    for i in range(ROBOTS_CACHE_MAX_ORIGINS + 1):
        cache.put(f"https://h{i}.example", unavailable(), now=T0)
    assert ROBOTS_CACHE_MAX_ORIGINS == 2048
    assert cache.get("https://h0.example", now=T0) is None
    assert cache.get("https://h1.example", now=T0) is not None
    assert cache.get(f"https://h{ROBOTS_CACHE_MAX_ORIGINS}.example", now=T0) is not None


@pytest.mark.parametrize(
    "linha",
    ["Crawl-delay: ²", "Crawl-delay: " + "9" * 4400, "Request-rate: ²/³", "Request-rate: 1/²"],
)
def test_valores_numericos_nao_ascii_nao_levantam(linha: str) -> None:
    policy = _ok(f"User-agent: *\n{linha}\nDisallow: /privado\n")
    assert policy.status in ("OK", "UNAVAILABLE")
    if policy.status == "OK":
        assert policy.crawl_delay == 0.0
        assert policy.allows("https://x.example/privado") is False
