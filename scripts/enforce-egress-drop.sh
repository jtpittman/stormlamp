#!/usr/bin/env bash
# Enforce zero outbound WAN/LAN connections initiated from stormlamp-ingress (br-stormlamp-in)
# while permitting stateful replies to inbound LAN HTTP library (:8081) and chat (:8084) requests,
# AND block RFC1918 / loopback / link-local / CGNAT lateral movement on stormlamp-wan (br-stormlamp-wan)
# when the optional compose.wan.yaml overlay is active.
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  exec sudo -n "$0" "$@"
fi

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
read_dotenv_var() {
  local target="$1"
  [[ -f "${repo_dir}/.env" ]] || return 0
  awk -F= -v k="$target" '
    /^[[:space:]]*(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*=/ {
      line=$0
      sub(/^[[:space:]]*export[[:space:]]+/, "", line)
      sub(/^[[:space:]]+/, "", line)
      key=substr(line, 1, index(line, "=")-1)
      gsub(/[[:space:]]/, "", key)
      if (key == k) {
        val=substr(line, index(line, "=")+1)
        gsub(/^[[:space:]"\x27]+|[[:space:]"\x27]+$/, "", val)
        last=val
      }
    }
    END { if (last != "") print last }
  ' "${repo_dir}/.env"
}

default_in_br="${STORMLAMP_INGRESS_BRIDGE:-$(read_dotenv_var STORMLAMP_INGRESS_BRIDGE)}"
BR="${1:-${default_in_br:-br-stormlamp-in}}"

if ! ip link show "$BR" >/dev/null 2>&1; then
  printf 'ERROR: bridge interface %s does not exist (start Stormlamp compose stack first)\n' "$BR" >&2
  exit 1
fi

if ! iptables -C DOCKER-USER -i "$BR" -m conntrack ! --ctstate ESTABLISHED,RELATED -j REJECT 2>/dev/null; then
  iptables -I DOCKER-USER 1 -i "$BR" -m conntrack ! --ctstate ESTABLISHED,RELATED -j REJECT
fi

if command -v ip6tables >/dev/null 2>&1; then
  if ip6tables -L DOCKER-USER >/dev/null 2>&1; then
    if ! ip6tables -C DOCKER-USER -i "$BR" -m conntrack ! --ctstate ESTABLISHED,RELATED -j REJECT 2>/dev/null; then
      ip6tables -I DOCKER-USER 1 -i "$BR" -m conntrack ! --ctstate ESTABLISHED,RELATED -j REJECT
    fi
  fi
fi

echo "Enforced zero-egress DOCKER-USER rules on $BR"

default_wan_br="${STORMLAMP_WAN_BRIDGE:-$(read_dotenv_var STORMLAMP_WAN_BRIDGE)}"
WAN_BR="${2:-${default_wan_br:-br-stormlamp-wan}}"

if ip link show "$WAN_BR" >/dev/null 2>&1; then
  for cidr in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 127.0.0.0/8 100.64.0.0/10; do
    if ! iptables -C DOCKER-USER -i "$WAN_BR" -d "$cidr" -m conntrack ! --ctstate ESTABLISHED,RELATED -j REJECT 2>/dev/null; then
      iptables -I DOCKER-USER 1 -i "$WAN_BR" -d "$cidr" -m conntrack ! --ctstate ESTABLISHED,RELATED -j REJECT
    fi
  done
  if command -v ip6tables >/dev/null 2>&1 && ip6tables -L DOCKER-USER >/dev/null 2>&1; then
    for cidr6 in ::1/128 fc00::/7 fe80::/10 64:ff9b::/96; do
      if ! ip6tables -C DOCKER-USER -i "$WAN_BR" -d "$cidr6" -m conntrack ! --ctstate ESTABLISHED,RELATED -j REJECT 2>/dev/null; then
        ip6tables -I DOCKER-USER 1 -i "$WAN_BR" -d "$cidr6" -m conntrack ! --ctstate ESTABLISHED,RELATED -j REJECT
      fi
    done
  fi
  echo "Enforced LAN/RFC1918/CGNAT denial DOCKER-USER rules on $WAN_BR"
fi
