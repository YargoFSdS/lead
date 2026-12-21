#!/usr/bin/env bash
# Filtro de destino do worker (spec 00 §3.3, camada 2). NÃO é executado pela Fase 0:
# o dono aplica no host, como root, antes do piloto.
#
# Uso: sudo docker/egress-rules.sh <interface-da-ponte> <ip-do-resolvedor-dns>
#   ex.: sudo docker/egress-rules.sh br-leads-egress 1.1.1.1
#
# Idempotente: recria a cadeia LEADS-EGRESS a cada execução e mantém um único
# salto para ela no topo de DOCKER-USER (cadeia reservada pelo Docker para
# regras do usuário; avaliada antes das regras do próprio Docker).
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
if [[ ! "$RESOLVER" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
  echo "resolvedor deve ser um IPv4: $RESOLVER" >&2
  exit 2
fi

CHAIN="LEADS-EGRESS"
PRIVATE_NETS=(
  10.0.0.0/8
  172.16.0.0/12
  192.168.0.0/16
  169.254.0.0/16 # inclui metadados de nuvem (169.254.169.254)
  100.64.0.0/10
  127.0.0.0/8
)

iptables -N "$CHAIN" 2>/dev/null || true
iptables -F "$CHAIN"

# Mantém no máximo um salto, no topo de DOCKER-USER, só para tráfego vindo da ponte.
while iptables -C DOCKER-USER -i "$IFACE" -j "$CHAIN" 2>/dev/null; do
  iptables -D DOCKER-USER -i "$IFACE" -j "$CHAIN"
done
iptables -I DOCKER-USER 1 -i "$IFACE" -j "$CHAIN"

# 1. DNS só para o resolvedor configurado (antes dos DROP: o resolvedor pode ser privado).
iptables -A "$CHAIN" -p udp -d "$RESOLVER" --dport 53 -j RETURN
iptables -A "$CHAIN" -p tcp -d "$RESOLVER" --dport 53 -j RETURN
# 2. Redes privadas, loopback, link-local e CGNAT: DROP.
for net in "${PRIVATE_NETS[@]}"; do
  iptables -A "$CHAIN" -d "$net" -j DROP
done
# 3. Só TCP 80 e 443 para o resto.
iptables -A "$CHAIN" -p tcp --dport 80 -j RETURN
iptables -A "$CHAIN" -p tcp --dport 443 -j RETURN
# 4. Todo o resto vindo da ponte é descartado.
iptables -A "$CHAIN" -j DROP

echo "regras de saída aplicadas: ponte=$IFACE resolvedor=$RESOLVER cadeia=$CHAIN"
