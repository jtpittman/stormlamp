#!/usr/bin/env bash
set -euo pipefail

# Checks active SSH sessions, established HTTP/HTTPS/LLM sockets (both host and DNAT'd container
# namespaces), and optional GPU activity, enforcing a full 20-minute (1200s) awake inactivity
# window AND post-resume grace period before suspending during battery-saver blackout operations.
mode="${1:---status}"
state_file="${STORMLAMP_POWER_STATE_FILE:-/run/stormlamp-power.state}"
idle_threshold_sec="${STORMLAMP_IDLE_SECONDS:-1200}"
resume_gap_sec="${STORMLAMP_RESUME_GAP_SECONDS:-450}"
flag_file="${STORMLAMP_BATTERY_FLAG_FILE:-/run/stormlamp-battery-saver}"

now_epoch="$(date +%s)"
active_ssh="$({ who || true; } | wc -l | tr -d ' ')"
host_http="$({ ss -Htan state established '( sport = :443 or sport = :8443 or sport = :8081 or sport = :11434 or sport = :8888 or sport = :8889 or sport = :8080 or sport = :8000 or sport = :8001 )' 2>/dev/null || true; } | wc -l | tr -d ' ')"

# Inspect DNAT'd container network namespaces via /proc/[0-9]*/net/tcp* (deduplicated by socket inode)
# for established external client sockets on :443 (01BB), :8443 (20FB), or :8081 (1F91), plus conntrack if available.
netns_http="$({
  awk '
    $4 == "01" && $10 != "0" {
      split($2, lp, ":")
      p = toupper(lp[2])
      if ((p == "01BB" || p == "20FB" || p == "1F91") && !seen[$10]++) {
        count++
      }
    }
    END { print count + 0 }
  ' /proc/[0-9]*/net/tcp /proc/[0-9]*/net/tcp6 2>/dev/null || echo 0
})"
[[ "${netns_http:-}" =~ ^[0-9]+$ ]] || netns_http=0

ct_http=0
if command -v conntrack >/dev/null 2>&1; then
  ct_http="$({ conntrack -L -p tcp --state ESTABLISHED 2>/dev/null | grep -Ec 'dport=(443|8443|8081)\b' || true; } | tr -d ' ')"
  [[ "${ct_http:-}" =~ ^[0-9]+$ ]] || ct_http=0
fi

active_http=$(( host_http + netns_http + ct_http ))

gpu_busy="0"
if command -v nvidia-smi >/dev/null 2>&1; then
  util="$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits 2>/dev/null | awk 'BEGIN{m=0} /^[[:space:]]*[0-9]+/{if ($1+0 > m) m=$1+0} END{print m}' || echo 0)"
  if [[ "${util:-0}" =~ ^[0-9]+$ ]] && (( util > 5 )); then
    gpu_busy="1"
  fi
fi

prev_tick=0
last_active=0
if [[ -f "$state_file" ]]; then
  read -r prev_tick last_active < "$state_file" || true
  [[ "${prev_tick:-}" =~ ^[0-9]+$ ]] || prev_tick=0
  [[ "${last_active:-}" =~ ^[0-9]+$ ]] || last_active=0
fi

# Reset activity clock if busy, on first observation, or immediately after waking from suspend
if (( active_ssh > 0 || active_http > 0 || gpu_busy > 0 || last_active == 0 || prev_tick == 0 || (now_epoch - prev_tick) > resume_gap_sec )); then
  last_active="$now_epoch"
fi

idle_seconds=$(( now_epoch - last_active ))
if [[ -w "$(dirname "$state_file")" ]]; then
  printf '%s %s\n' "$now_epoch" "$last_active" > "${state_file}.tmp" && mv "${state_file}.tmp" "$state_file"
fi

printf '{"active_ssh":%s,"active_http":%s,"gpu_busy":%s,"idle_seconds":%s}\n' \
  "$active_ssh" "$active_http" "$gpu_busy" "$idle_seconds"

if [[ "$mode" == "--suspend-if-idle" ]]; then
  if [[ ! -e "$flag_file" ]]; then
    exit 0
  fi
  if (( active_ssh == 0 && active_http == 0 && gpu_busy == 0 && idle_seconds >= idle_threshold_sec )); then
    exec /usr/bin/systemctl suspend
  fi
fi
