#!/usr/bin/env bash
# Filtro de destino do worker (spec 00 §3.3, camada 2; ADR-0006 D3). NÃO é executado pela
# Fase 0: o dono aplica no host, como root, antes do piloto.
#
# Uso: sudo docker/egress-rules.sh <interface-da-ponte> <ip-do-resolvedor-dns>
#   ex.: sudo docker/egress-rules.sh br-leads-egress 1.1.1.1
#
# Duas cadeias por ponte, com o hash curto da interface no nome (pontes diferentes não se pisam):
#   LEADS-EG-<hash> em DOCKER-USER (FORWARD): tráfego do worker para fora.
#   LEADS-IN-<hash> em INPUT: tráfego do worker para o próprio host.
# Transação: as duas cadeias (declaradas e preenchidas) entram num único `iptables-restore
# --noflush`, que aplica tudo ou nada; redeclarar uma cadeia existente a substitui de uma vez.
# Depois, o salto é garantido com `-C || -I`. Nenhuma cadeia referenciada recebe `-F`. Se algo
# falhar, o filtro anterior continua como estava; rodar de novo é seguro.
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
# Quatro octetos decimais, sem zero à esquerda (evita leitura octal) e no máximo 255.
OCT='(0|[1-9][0-9]{0,2})'
if [[ ! "$RESOLVER" =~ ^$OCT\.$OCT\.$OCT\.$OCT$ ]]; then
  echo "resolvedor deve ser um IPv4 sem zeros à esquerda: $RESOLVER" >&2
  exit 2
fi
for octet in "${BASH_REMATCH[@]:1:4}"; do
  if ((octet > 255)); then
    echo "resolvedor com octeto > 255: $RESOLVER" >&2
    exit 2
  fi
done
if [[ "$RESOLVER" == "0.0.0.0" ]]; then
  echo "resolvedor 0.0.0.0 não é aceito" >&2
  exit 2
fi
if ! ip link show "$IFACE" >/dev/null 2>&1; then
  echo "interface não existe: $IFACE" >&2
  exit 2
fi

ipt() { iptables -w 5 "$@"; }
ipt6() { ip6tables -w 5 "$@"; }

HASH="$(printf '%s' "$IFACE" | sha1sum | cut -c1-8)"
CHAIN="LEADS-EG-$HASH"
CHAIN_IN="LEADS-IN-$HASH"

PRIVATE_NETS=(
  10.0.0.0/8
  172.16.0.0/12
  192.168.0.0/16
  169.254.0.0/16 # inclui metadados de nuvem (169.254.169.254)
  100.64.0.0/10
  127.0.0.0/8
  0.0.0.0/8
  192.0.0.0/24
  198.18.0.0/15
  224.0.0.0/4
  240.0.0.0/4
  168.63.129.16/32 # serviço de plataforma de um provedor de nuvem
)

# exists <comando...>: 0 se o comando sai com 0, 1 se sai com 1 (não existe);
# qualquer outro código é erro e aborta o script (o filtro anterior fica intacto).
exists() {
  local rc=0
  "$@" >/dev/null 2>&1 || rc=$?
  case "$rc" in
    0) return 0 ;;
    1) return 1 ;;
    *)
      echo "erro ($rc) ao consultar: $*" >&2
      exit 1
      ;;
  esac
}

# ensure_jump <pai> <cadeia>: salto da ponte para a cadeia, no topo do pai, sem duplicar.
ensure_jump() {
  local parent="$1" chain="$2"
  if ! exists ipt -C "$parent" -i "$IFACE" -j "$chain"; then
    ipt -I "$parent" 1 -i "$IFACE" -j "$chain"
  fi
}

# ensure_drop6 <pai>: descarta IPv6 vindo da ponte.
ensure_drop6() {
  local parent="$1"
  if ! exists ipt6 -C "$parent" -i "$IFACE" -j DROP; then
    ipt6 -I "$parent" 1 -i "$IFACE" -j DROP
  fi
}

# O resolvedor é um IP do próprio host? Então o DNS precisa passar também por INPUT.
RESOLVER_IS_HOST=false
if ip -4 -o addr show 2>/dev/null | grep -qF " $RESOLVER/"; then
  RESOLVER_IS_HOST=true
fi

# Pré-condição do IPv6, conferida antes de qualquer alteração.
HAVE_V6=false
if command -v ip6tables >/dev/null 2>&1; then
  HAVE_V6=true
  if ! exists ipt6 -S DOCKER-USER; then
    echo "ip6tables sem a cadeia DOCKER-USER: IPv6 da ponte $IFACE não seria filtrado" >&2
    exit 1
  fi
else
  echo "aviso: ip6tables não encontrado; IPv6 da ponte $IFACE não filtrado" >&2
fi

# --- Transação IPv4: as duas cadeias de uma vez ---
{
  echo "*filter"
  echo ":$CHAIN - [0:0]"
  echo ":$CHAIN_IN - [0:0]"
  # 1. DNS só para o resolvedor configurado (antes dos DROP: o resolvedor pode ser privado).
  echo "-A $CHAIN -p udp -d $RESOLVER/32 --dport 53 -j RETURN"
  echo "-A $CHAIN -p tcp -d $RESOLVER/32 --dport 53 -j RETURN"
  # 2. Redes privadas, reservadas e de metadados: DROP.
  for net in "${PRIVATE_NETS[@]}"; do
    echo "-A $CHAIN -d $net -j DROP"
  done
  # 3. Só TCP 80 e 443 para o resto.
  echo "-A $CHAIN -p tcp --dport 80 -j RETURN"
  echo "-A $CHAIN -p tcp --dport 443 -j RETURN"
  # 4. Todo o resto vindo da ponte é descartado.
  echo "-A $CHAIN -j DROP"
  # INPUT (worker -> próprio host: gateway da ponte, IPs do host)
  echo "-A $CHAIN_IN -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT"
  if [[ "$RESOLVER_IS_HOST" == "true" ]]; then
    echo "-A $CHAIN_IN -p udp -d $RESOLVER/32 --dport 53 -j ACCEPT"
    echo "-A $CHAIN_IN -p tcp -d $RESOLVER/32 --dport 53 -j ACCEPT"
  fi
  echo "-A $CHAIN_IN -j DROP"
  echo "COMMIT"
} | iptables-restore --noflush -w 5

ensure_jump DOCKER-USER "$CHAIN"
ensure_jump INPUT "$CHAIN_IN"

# --- IPv6: nada sai nem entra pela ponte ---
if [[ "$HAVE_V6" == "true" ]]; then
  ensure_drop6 DOCKER-USER
  ensure_drop6 INPUT
fi

echo "regras de saída aplicadas: ponte=$IFACE resolvedor=$RESOLVER cadeias=$CHAIN,$CHAIN_IN"
