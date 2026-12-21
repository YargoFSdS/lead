#!/usr/bin/env bash
# Filtro de destino do worker (spec 00 §3.3, camada 2). NÃO é executado pela Fase 0:
# o dono aplica no host, como root, antes do piloto.
#
# Uso: sudo docker/egress-rules.sh <interface-da-ponte> <ip-do-resolvedor-dns>
#   ex.: sudo docker/egress-rules.sh br-leads-egress 1.1.1.1
#
# Duas cadeias, ambas idempotentes e atômicas (montadas como <nome>-NEW, trocadas
# no salto e só então renomeadas; se um passo falhar, o salto antigo continua
# apontando para a cadeia antiga, que está completa):
#   LEADS-EGRESS    em DOCKER-USER (FORWARD): tráfego do worker para fora.
#   LEADS-EGRESS-IN em INPUT: tráfego do worker para o próprio host.
# IPv6: tudo vindo da ponte é descartado em DOCKER-USER e INPUT.
set -euo pipefail

IFACE="${1:-}"
RESOLVER="${2:-}"
if [[ -z "$IFACE" || -z "$RESOLVER" ]]; then
  echo "uso: $0 <interface-da-ponte> <ip-do-resolvedor-dns>" >&2
  exit 2
fi
if [[ ! "$IFACE" =~ ^[A-Za-z0-9_.-]{1,15}$ ]]; then
  echo "interface inválida: $IFACE" >&2
  exit 2
fi
if [[ ! "$RESOLVER" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]]; then
  echo "resolvedor deve ser um IPv4: $RESOLVER" >&2
  exit 2
fi
for octet in "${BASH_REMATCH[@]:1}"; do
  if ((10#$octet > 255)); then
    echo "resolvedor com octeto > 255: $RESOLVER" >&2
    exit 2
  fi
done
if ! ip link show "$IFACE" >/dev/null 2>&1; then
  echo "interface não existe: $IFACE" >&2
  exit 2
fi

ipt() { iptables -w 5 "$@"; }
ipt6() { ip6tables -w 5 "$@"; }

PRIVATE_NETS=(
  10.0.0.0/8
  172.16.0.0/12
  192.168.0.0/16
  169.254.0.0/16 # inclui metadados de nuvem (169.254.169.254)
  100.64.0.0/10
  127.0.0.0/8
)

# O resolvedor é um IP do próprio host? Então o DNS precisa passar também por INPUT.
RESOLVER_IS_HOST=false
if ip -4 -o addr show 2>/dev/null | grep -qF " $RESOLVER/"; then
  RESOLVER_IS_HOST=true
fi

# swap_chain <cadeia-pai> <cadeia>: o salto para <cadeia>-NEW entra no topo do pai,
# os saltos antigos saem, a cadeia antiga é apagada e a nova ganha o nome definitivo.
swap_chain() {
  local parent="$1" chain="$2" new="$2-NEW"
  ipt -I "$parent" 1 -i "$IFACE" -j "$new"
  while ipt -C "$parent" -i "$IFACE" -j "$chain" 2>/dev/null; do
    ipt -D "$parent" -i "$IFACE" -j "$chain"
  done
  if ipt -S "$chain" >/dev/null 2>&1; then
    ipt -F "$chain"
    ipt -X "$chain"
  fi
  ipt -E "$new" "$chain"
}

# new_chain <cadeia>: cria <cadeia>-NEW vazia (descarta sobra de execução interrompida).
new_chain() {
  local new="$1-NEW"
  if ipt -S "$new" >/dev/null 2>&1; then
    ipt -F "$new"
    ipt -X "$new"
  fi
  ipt -N "$new"
}

# --- FORWARD (via DOCKER-USER) ---
CHAIN="LEADS-EGRESS"
NEW="$CHAIN-NEW"
new_chain "$CHAIN"
# 1. DNS só para o resolvedor configurado (antes dos DROP: o resolvedor pode ser privado).
ipt -A "$NEW" -p udp -d "$RESOLVER" --dport 53 -j RETURN
ipt -A "$NEW" -p tcp -d "$RESOLVER" --dport 53 -j RETURN
# 2. Redes privadas, loopback, link-local e CGNAT: DROP.
for net in "${PRIVATE_NETS[@]}"; do
  ipt -A "$NEW" -d "$net" -j DROP
done
# 3. Só TCP 80 e 443 para o resto.
ipt -A "$NEW" -p tcp --dport 80 -j RETURN
ipt -A "$NEW" -p tcp --dport 443 -j RETURN
# 4. Todo o resto vindo da ponte é descartado.
ipt -A "$NEW" -j DROP
swap_chain DOCKER-USER "$CHAIN"

# --- INPUT (worker -> próprio host: gateway da ponte, IPs do host) ---
CHAIN_IN="LEADS-EGRESS-IN"
NEW_IN="$CHAIN_IN-NEW"
new_chain "$CHAIN_IN"
ipt -A "$NEW_IN" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
if [[ "$RESOLVER_IS_HOST" == "true" ]]; then
  ipt -A "$NEW_IN" -p udp -d "$RESOLVER" --dport 53 -j ACCEPT
  ipt -A "$NEW_IN" -p tcp -d "$RESOLVER" --dport 53 -j ACCEPT
fi
ipt -A "$NEW_IN" -j DROP
swap_chain INPUT "$CHAIN_IN"

# --- IPv6: nada sai nem entra pela ponte ---
drop_v6() {
  local parent="$1"
  if ipt6 -C "$parent" -i "$IFACE" -j DROP 2>/dev/null; then
    return 0
  fi
  if ! ipt6 -S "$parent" >/dev/null 2>&1; then
    echo "aviso: ip6tables sem a cadeia $parent; IPv6 não filtrado nela" >&2
    return 0
  fi
  ipt6 -I "$parent" 1 -i "$IFACE" -j DROP
}
if command -v ip6tables >/dev/null 2>&1; then
  drop_v6 DOCKER-USER
  drop_v6 INPUT
else
  echo "aviso: ip6tables não encontrado; IPv6 da ponte $IFACE não filtrado" >&2
fi

echo "regras de saída aplicadas: ponte=$IFACE resolvedor=$RESOLVER cadeias=$CHAIN,$CHAIN_IN"
