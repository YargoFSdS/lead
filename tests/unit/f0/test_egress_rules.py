"""Testes de docker/egress-rules.sh com um iptables falso COM ESTADO (sem rede, sem root).

O falso guarda cadeias e regras num JSON, entende -N -F -X -E -A -I -D -C -S -L e
`iptables-restore --noflush` (atômico: tudo ou nada) e permite injetar falha na k-ésima chamada.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "docker" / "egress-rules.sh"

NETS = [
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "169.254.0.0/16",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "0.0.0.0/8",
    "192.0.0.0/24",
    "198.18.0.0/15",
    "224.0.0.0/4",
    "240.0.0.0/4",
    "168.63.129.16/32",
]

FAKE = r"""#!__PYTHON__
import json, os, sys

STATE = os.environ["FAKE_STATE"]
INJECT_FAIL = 4  # código distinto de 1 ("não existe")


def load():
    with open(STATE) as fh:
        return json.load(fh)


def save(st):
    with open(STATE, "w") as fh:
        json.dump(st, fh)


def main():
    me = os.path.basename(sys.argv[0])
    args = sys.argv[1:]
    if me == "ip":
        sys.exit(0)
    st = load()
    st["calls"] += 1
    st["log"].append([me] + args)
    save(st)
    if st["calls"] == st["fail_at"]:
        sys.stderr.write("falha injetada\n")
        sys.exit(INJECT_FAIL)
    # remove "-w [N]"
    clean = []
    i = 0
    while i < len(args):
        if args[i] == "-w":
            i += 1
            if i < len(args) and args[i].isdigit():
                i += 1
            continue
        clean.append(args[i])
        i += 1
    args = clean
    table = st["tables"][{"iptables": "v4", "iptables-restore": "v4", "ip6tables": "v6"}[me]]
    if me == "iptables-restore":
        sys.exit(restore(st, table, args))
    sys.exit(run(st, table, args))


def referenced(table, chain):
    return any(
        r.split()[-2:] == ["-j", chain] for rules in table.values() for r in rules
    )


def run(st, table, a, commit=True):
    op, rest = a[0], a[1:]
    if op == "-N":
        if rest[0] in table:
            return 1
        table[rest[0]] = []
    elif op == "-F":
        if rest[0] not in table:
            return 1
        table[rest[0]] = []
    elif op == "-X":
        c = rest[0]
        if c not in table or table[c] or referenced(table, c) or c in st["builtin"]:
            return 1
        del table[c]
    elif op == "-E":
        old, new = rest
        if old not in table or new in table:
            return 1
        table[new] = table.pop(old)
        for rules in table.values():
            for k, r in enumerate(rules):
                if r.endswith("-j " + old):
                    rules[k] = r[: -len(old)] + new
    elif op == "-A":
        if rest[0] not in table:
            return 1
        table[rest[0]].append(" ".join(rest[1:]))
    elif op == "-I":
        if rest[0] not in table:
            return 1
        pos = 1
        body = rest[1:]
        if body and body[0].isdigit():
            pos, body = int(body[0]), body[1:]
        table[rest[0]].insert(pos - 1, " ".join(body))
    elif op == "-D":
        if rest[0] not in table or " ".join(rest[1:]) not in table[rest[0]]:
            return 1
        table[rest[0]].remove(" ".join(rest[1:]))
    elif op == "-C":
        if rest[0] not in table or " ".join(rest[1:]) not in table[rest[0]]:
            return 1
        return 0
    elif op in ("-S", "-L"):
        if rest and rest[0] not in table:
            return 1
        return 0
    else:
        return 2
    if commit:
        save(st)
    return 0


def restore(st, table, args):
    if "--noflush" not in args and "-n" not in args:
        return 2
    work = {k: list(v) for k, v in table.items()}
    committed = False
    for raw in sys.stdin.read().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line == "*filter":
            continue
        if line == "COMMIT":
            committed = True
            break
        if line.startswith(":"):
            name = line[1:].split()[0]
            work[name] = []  # declarar cadeia existente a esvazia dentro da transação
            continue
        if run(st, work, line.split(), commit=False) != 0:
            return 1
    if not committed:
        return 1
    st["tables"]["v4" if True else "v6"] = work
    save(st)
    return 0


main()
"""


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.state = tmp_path / "state.json"
        bindir = tmp_path / "bin"
        bindir.mkdir()
        fake = FAKE.replace("__PYTHON__", sys.executable)
        for name in ("iptables", "ip6tables", "ip", "iptables-restore"):
            f = bindir / name
            f.write_text(fake)
            f.chmod(0o755)
        self.bindir = bindir
        self.state.write_text(
            json.dumps(
                {
                    "calls": 0,
                    "fail_at": 0,
                    "log": [],
                    "builtin": ["INPUT", "FORWARD", "OUTPUT", "DOCKER-USER"],
                    "tables": {
                        "v4": {"INPUT": [], "FORWARD": [], "OUTPUT": [], "DOCKER-USER": []},
                        "v6": {"INPUT": [], "FORWARD": [], "OUTPUT": [], "DOCKER-USER": []},
                    },
                }
            )
        )

    def read(self) -> dict[str, object]:
        data: dict[str, object] = json.loads(self.state.read_text())
        return data

    def set(self, **kw: object) -> None:
        st = self.read()
        st.update(kw)
        self.state.write_text(json.dumps(st))

    def run(
        self, iface: str = "br-leads-egress", resolver: str = "1.1.1.1", fail_at: int = 0
    ) -> subprocess.CompletedProcess[str]:
        self.set(calls=0, fail_at=fail_at, log=[])
        env = {
            **os.environ,
            "PATH": f"{self.bindir}:{os.environ['PATH']}",
            "FAKE_STATE": str(self.state),
        }
        return subprocess.run(  # noqa: S603
            ["/usr/bin/env", "bash", str(SCRIPT), iface, resolver],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self) -> int:
        return int(self.read()["calls"])  # type: ignore[call-overload]

    def v4(self) -> dict[str, list[str]]:
        return self.read()["tables"]["v4"]  # type: ignore[index,return-value]

    def v6(self) -> dict[str, list[str]]:
        return self.read()["tables"]["v6"]  # type: ignore[index,return-value]


def _jump_target(table: dict[str, list[str]], parent: str, iface: str) -> list[str]:
    targets = [
        r.split()[-1]
        for r in table[parent]
        if r.split()[:2] == ["-i", iface] and r.split()[2:3] == ["-j"]
    ]
    assert len(targets) == 1, (parent, table[parent])
    return table[targets[0]]


def _assert_filter_ok(env: Env, iface: str) -> None:
    v4 = env.v4()
    for parent in ("DOCKER-USER", "INPUT"):
        rules = _jump_target(v4, parent, iface)
        assert rules[-1] == "-j DROP"
    forward = _jump_target(v4, "DOCKER-USER", iface)
    for net in NETS:
        assert f"-d {net} -j DROP" in forward
    for parent in ("DOCKER-USER", "INPUT"):
        assert f"-i {iface} -j DROP" in env.v6()[parent]


def test_aplica_filtro_completo(tmp_path: Path) -> None:
    env = Env(tmp_path)
    proc = env.run()
    assert proc.returncode == 0, proc.stderr
    _assert_filter_ok(env, "br-leads-egress")
    forward = _jump_target(env.v4(), "DOCKER-USER", "br-leads-egress")
    assert forward[0].startswith("-p udp -d 1.1.1.1")
    assert "--dport 53" in forward[0]
    assert "-p tcp --dport 443 -j RETURN" in forward
    log = env.read()["log"]
    assert all(" ".join(c).find("-w 5") >= 0 for c in log if c[0] != "ip")
    assert not [c for c in log if c[0] == "iptables" and "-F" in c]


def test_reexecucao_nao_duplica_saltos(tmp_path: Path) -> None:
    env = Env(tmp_path)
    assert env.run().returncode == 0
    assert env.run().returncode == 0
    _assert_filter_ok(env, "br-leads-egress")
    assert len(env.v4()["DOCKER-USER"]) == 1
    assert len(env.v4()["INPUT"]) == 1


def test_falha_em_qualquer_chamada_e_nova_execucao_deixam_filtro_completo(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    probe = Env(tmp_path_factory.mktemp("probe"))
    assert probe.run().returncode == 0
    total = probe.calls()
    assert total >= 5
    for k in range(1, total + 1):
        env = Env(tmp_path_factory.mktemp(f"k{k}"))
        failed = env.run(fail_at=k)
        assert failed.returncode != 0, k
        again = env.run()
        assert again.returncode == 0, (k, again.stderr)
        _assert_filter_ok(env, "br-leads-egress")


def test_falha_com_filtro_anterior_nao_o_deixa_aberto(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    probe = Env(tmp_path_factory.mktemp("probe"))
    assert probe.run().returncode == 0
    assert probe.run(resolver="8.8.8.8").returncode == 0  # reaplicação: saltos já existem
    total = probe.calls()
    for k in range(1, total + 1):
        env = Env(tmp_path_factory.mktemp(f"p{k}"))
        assert env.run(resolver="1.1.1.1").returncode == 0
        failed = env.run(resolver="8.8.8.8", fail_at=k)
        assert failed.returncode != 0, k
        # mesmo interrompido, o filtro que já estava ligado continua completo
        _assert_filter_ok(env, "br-leads-egress")
        assert env.run(resolver="8.8.8.8").returncode == 0
        _assert_filter_ok(env, "br-leads-egress")


def test_duas_interfaces_nao_se_pisam(tmp_path: Path) -> None:
    env = Env(tmp_path)
    assert env.run(iface="br-a").returncode == 0
    assert env.run(iface="br-b", resolver="8.8.8.8").returncode == 0
    _assert_filter_ok(env, "br-a")
    _assert_filter_ok(env, "br-b")
    chain_a = _jump_target(env.v4(), "DOCKER-USER", "br-a")
    chain_b = _jump_target(env.v4(), "DOCKER-USER", "br-b")
    assert "-p udp -d 1.1.1.1/32 --dport 53 -j RETURN" in chain_a
    assert "-p udp -d 8.8.8.8/32 --dport 53 -j RETURN" in chain_b
    assert len(env.v4()["DOCKER-USER"]) == 2


def test_resolvedor_que_e_ip_do_host_libera_dns_em_input(tmp_path: Path) -> None:
    env = Env(tmp_path)
    ip = env.bindir / "ip"
    ip.write_text(
        "#!/usr/bin/env bash\n[[ \"$1\" == -4 ]] && echo '2: eth0 inet 1.1.1.1/24'\nexit 0\n"
    )
    assert env.run().returncode == 0
    inp = _jump_target(env.v4(), "INPUT", "br-leads-egress")
    assert "-p udp -d 1.1.1.1/32 --dport 53 -j ACCEPT" in inp


def test_sem_docker_user_no_ipv6_sai_com_erro_sem_alterar(tmp_path: Path) -> None:
    env = Env(tmp_path)
    st = env.read()
    del st["tables"]["v6"]["DOCKER-USER"]  # type: ignore[attr-defined]
    env.state.write_text(json.dumps(st))
    proc = env.run()
    assert proc.returncode != 0
    assert env.v4()["DOCKER-USER"] == []
    assert env.v4()["INPUT"] == []


@pytest.mark.parametrize(
    "resolver",
    ["300.1.1.1", "1.1.1.256", "1.1.1", "01.1.1.1", "1.1.1.01", "1.1.1.001", "0.0.0.0", "a.b.c.d"],  # noqa: S104
)
def test_resolvedor_invalido_sai_antes_de_alterar(tmp_path: Path, resolver: str) -> None:
    env = Env(tmp_path)
    proc = env.run(resolver=resolver)
    assert proc.returncode != 0
    assert env.calls() == 0
