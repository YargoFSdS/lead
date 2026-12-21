"""Testes de docker/egress-rules.sh com iptables/ip6tables/ip falsos (sem rede, sem root)."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "docker" / "egress-rules.sh"

FAKE = """#!/usr/bin/env bash
echo "$(basename "$0") $*" >> "$FAKE_LOG"
case " $* " in
  *" -C "*) exit 1 ;;
esac
me="$(basename "$0")"
if [[ -n "${FAKE_FAIL_ON:-}" && "$me" == "iptables" && "$*" == *"$FAKE_FAIL_ON"* ]]; then
  exit 1
fi
exit 0
"""


def _run(tmp_path: Path, resolver: str, fail_on: str = "") -> tuple[int, list[str]]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("iptables", "ip6tables", "ip"):
        f = bindir / name
        f.write_text(FAKE)
        f.chmod(0o755)
    log = tmp_path / "calls.log"
    env = {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "FAKE_LOG": str(log),
        "FAKE_FAIL_ON": fail_on,
    }
    proc = subprocess.run(  # noqa: S603
        ["/usr/bin/env", "bash", str(SCRIPT), "br-leads-egress", resolver],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return proc.returncode, calls


def test_falha_no_primeiro_append_nao_liga_cadeia_vazia(tmp_path: Path) -> None:
    rc, calls = _run(tmp_path, "1.1.1.1", fail_on="-A LEADS-EGRESS-NEW")
    assert rc != 0
    assert not [c for c in calls if " -I DOCKER-USER" in c or " -R DOCKER-USER" in c]
    assert not [c for c in calls if " -F LEADS-EGRESS " in c + " " and "NEW" not in c]


def test_cadeia_final_termina_em_drop(tmp_path: Path) -> None:
    rc, calls = _run(tmp_path, "1.1.1.1")
    assert rc == 0
    for chain in ("LEADS-EGRESS-NEW", "LEADS-EGRESS-IN-NEW"):
        appends = [c for c in calls if c.startswith("iptables") and f"-A {chain} " in c]
        assert appends[-1].endswith("-j DROP")
    # troca só depois de a cadeia nova estar montada
    last_append = max(i for i, c in enumerate(calls) if " -A LEADS-EGRESS-NEW " in c)
    first_jump = min(i for i, c in enumerate(calls) if " -I DOCKER-USER" in c)
    assert last_append < first_jump


def test_regra_em_input_e_ipv6(tmp_path: Path) -> None:
    rc, calls = _run(tmp_path, "1.1.1.1")
    assert rc == 0
    assert any(
        c.startswith("iptables")
        and "-I INPUT" in c
        and "-i br-leads-egress" in c
        and "LEADS-EGRESS-IN" in c
        for c in calls
    )
    assert all(" -w 5 " in c for c in calls if c.startswith(("iptables", "ip6tables")))
    for parent in ("DOCKER-USER", "INPUT"):
        assert any(
            c.startswith("ip6tables") and f"-I {parent}" in c and c.endswith("-j DROP")
            for c in calls
        )


@pytest.mark.parametrize("resolver", ["300.1.1.1", "1.1.1.256", "1.1.1"])
def test_resolvedor_invalido_sai_antes_de_alterar(tmp_path: Path, resolver: str) -> None:
    rc, calls = _run(tmp_path, resolver)
    assert rc != 0
    assert calls == []
