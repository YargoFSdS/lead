"""R4: política de IP (SSRF). Nenhum endereço público real."""

from __future__ import annotations

import pytest

from app.providers.http.ip_policy import IpPolicy

BLOCKED = [
    "127.0.0.1",
    "127.255.255.254",
    "10.0.0.5",
    "172.16.0.1",
    "172.31.255.255",
    "192.168.1.1",
    "169.254.169.254",
    "169.254.0.1",
    "100.64.0.1",
    "0.0.0.0",  # noqa: S104
    "0.1.2.3",
    "198.18.0.1",
    "198.19.255.255",
    "224.0.0.1",
    "239.255.255.255",
    "240.0.0.1",
    "255.255.255.255",
    "::1",
    "::",
    "fe80::1",
    "fc00::1",
    "fd12:3456:789a::1",
    "ff02::1",
    "::ffff:127.0.0.1",
    "::ffff:10.0.0.5",
    "::ffff:169.254.169.254",
    "::ffff:7f00:1",
    "::ffff:a00:5",
    "64:ff9b::7f00:1",
    "64:ff9b::a00:5",
    "64:ff9b:1::1",
    "64:ff9b:1:ffff::1",
    "2002:7f00:1::1",
    "2002:a00:5::1",
    "2002::",
    "2001::1",
    "2001:0:7f00:1::1",
    # extras adversariais
    "::127.0.0.1",
    "::10.0.0.5",
    "::7f00:1",
    "fec0::1",
    "100::1",
    "192.0.0.1",
    "192.0.0.9",
    "192.88.99.1",
    "2001:1::1",
    "2001:10::1",
    "::ffff:0:7f00:1",
    "2001:db8::1",
    "192.0.2.1",
    "198.51.100.7",
    "203.0.113.10",
]
INVALID = [
    "abc",
    "",
    "1.2.3",
    "fe80::1%eth0",
    "127.1",
    "0177.0.0.1",
    "0x7f.0.0.1",
    "2130706433",
    "017700000001",
    " 127.0.0.1",
    "127.0.0.1 ",
    "127.0.0.1\n",
    "1.2.3.4.5",
    "::ffff:127.0.0.1%1",
    "[::1]",
    "1.1.1.1/32",
    "١٢٧.٠.٠.١",
    "256.1.1.1",
    "01.1.1.1",
    "::g",
]
PUBLIC = ["1.1.1.1", "8.8.8.8", "2606:4700:4700::1111", "93.184.216.34", "::ffff:8.8.8.8"]
DOC_OK = ["203.0.113.10", "198.51.100.7", "192.0.2.1", "2001:db8::10"]
STILL_BLOCKED = [
    "127.0.0.1",
    "10.0.0.5",
    "169.254.169.254",
    "::1",
    "::ffff:10.0.0.5",
    "64:ff9b::7f00:1",
]


def test_default_flag_is_false() -> None:
    assert IpPolicy().allow_documentation_ranges is False


@pytest.mark.parametrize("address", BLOCKED)
def test_blocked_with_production_policy(address: str) -> None:
    assert IpPolicy().is_allowed(address) is False


@pytest.mark.parametrize(
    "address",
    [a for a in BLOCKED if a not in {"2001:db8::1", "192.0.2.1", "198.51.100.7", "203.0.113.10"}],
)
def test_blocked_with_test_policy(address: str) -> None:
    assert IpPolicy(allow_documentation_ranges=True).is_allowed(address) is False


@pytest.mark.parametrize("address", INVALID)
@pytest.mark.parametrize("flag", [False, True])
def test_invalid_text_is_false_without_exception(address: str, flag: bool) -> None:
    assert IpPolicy(allow_documentation_ranges=flag).is_allowed(address) is False


@pytest.mark.parametrize("bad", [None, 2130706433, b"1.1.1.1"])
def test_non_string_is_false(bad: object) -> None:
    assert IpPolicy().is_allowed(bad) is False  # type: ignore[arg-type]


@pytest.mark.parametrize("address", PUBLIC)
def test_public_allowed(address: str) -> None:
    assert IpPolicy().is_allowed(address) is True


@pytest.mark.parametrize("address", DOC_OK)
def test_documentation_ranges(address: str) -> None:
    assert IpPolicy(allow_documentation_ranges=True).is_allowed(address) is True
    assert IpPolicy().is_allowed(address) is False


def test_documentation_mapped_ipv4_follows_flag() -> None:
    assert IpPolicy(allow_documentation_ranges=True).is_allowed("::ffff:203.0.113.10") is True
    assert IpPolicy().is_allowed("::ffff:203.0.113.10") is False


@pytest.mark.parametrize("address", STILL_BLOCKED)
def test_flag_does_not_open_other_ranges(address: str) -> None:
    assert IpPolicy(allow_documentation_ranges=True).is_allowed(address) is False


def test_choose_blocks_whole_name() -> None:
    p = IpPolicy(allow_documentation_ranges=True)
    assert p.choose(["203.0.113.10", "10.0.0.5"]) is None
    assert p.choose(["10.0.0.5", "203.0.113.10"]) is None
    assert p.choose([]) is None
    assert p.choose(["203.0.113.10", "abc"]) is None


def test_choose_prefers_first_ipv4() -> None:
    p = IpPolicy(allow_documentation_ranges=True)
    assert p.choose(["2001:db8::10", "203.0.113.10"]) == "203.0.113.10"
    assert p.choose(["2001:db8::10"]) == "2001:db8::10"
    assert p.choose(["198.51.100.7", "203.0.113.10"]) == "198.51.100.7"
    assert p.choose(["2001:db8::10", "2001:db8::11"]) == "2001:db8::10"


def test_choose_mapped_counts_as_ipv6() -> None:
    p = IpPolicy()
    assert p.choose(["::ffff:8.8.8.8", "1.1.1.1"]) == "1.1.1.1"
    assert p.choose(["::ffff:8.8.8.8"]) == "::ffff:8.8.8.8"


def test_choose_production_blocks_documentation() -> None:
    assert IpPolicy().choose(["203.0.113.10"]) is None
