#!/usr/bin/env bash
set -euo pipefail

# Static supply-chain, least-privilege, and isolation audit for Stormlamp compose.yaml + .env
repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="${repo_dir}/compose.yaml"

if [[ ! -f "$compose_file" ]]; then
  printf 'ERROR: missing %s\n' "$compose_file" >&2
  exit 1
fi

fail() {
  printf 'SECURITY AUDIT FAILED: %s\n' "$1" >&2
  exit 1
}

active_yaml="$(sed '/^[[:space:]]*#/d' "$compose_file")"

# 1. Never mount Docker socket, SSH keys, GPG/SOPS secrets, or a full user home directory
if grep -Eq '(/var/run/docker\.sock|\.ssh|\.gnupg|\.config/sops|/home/[^/:]+:|/Users/[^/:]+:)' <<< "$active_yaml"; then
  fail "Forbidden host credential or docker.sock volume mount detected in compose.yaml"
fi

# 2. Never route through tor-egress (hangs indefinitely during a WAN blackout)
if grep -qi 'tor-egress' <<< "$active_yaml"; then
  fail "tor-egress reference detected; Stormlamp must fail fast during blackouts without Tor"
fi

# 3. Keep heavy GPU model serving decoupled from Stormlamp's corpus/UI compose stack
if grep -Eiq 'image:.*(vllm|llama\.cpp|tensorfold|ollama)' <<< "$active_yaml"; then
  fail "GPU serving image found in compose.yaml; run Ollama/vLLM/llama.cpp separately and connect over /v1"
fi

# 4. Require internal: true network definition, OFFLINE_MODE / HF_HUB_OFFLINE, and Open WebUI key isolation
grep -Eq 'internal:\s*true' <<< "$active_yaml" || fail "Missing internal: true Docker bridge network"
grep -Eq 'OFFLINE_MODE:\s*"true"' <<< "$active_yaml" || fail "Missing OFFLINE_MODE: \"true\""
grep -Eq 'HF_HUB_OFFLINE:\s*"1"' <<< "$active_yaml" || fail "Missing HF_HUB_OFFLINE: \"1\""
grep -Eq 'no-new-privileges:true' <<< "$active_yaml" || fail "Missing no-new-privileges:true"
grep -Eq '65534:65534' <<< "$active_yaml" || fail "Missing 65534:65534 non-root user on stateless services"
grep -Eq 'OPENAI_API_BASE_URL:\s*"http://tool-server:8090/v1"' <<< "$active_yaml" || fail "open-webui OPENAI_API_BASE_URL must route through grounded tool-server:8090/v1"
grep -Eq 'ENABLE_PERSISTENT_CONFIG:\s*"false"' <<< "$active_yaml" || fail "open-webui ENABLE_PERSISTENT_CONFIG must be \"false\" so webui.db cannot override grounded /v1 routing"

# Ensure open-webui's OPENAI_API_KEY uses internal TOOL_SERVER_API_KEY / WEBUI_SECRET_KEY, never ${OPENAI_API_KEY...}
ow_block="$(awk '/^  open-webui:/{flag=1; next} /^  [a-zA-Z0-9_-]+:/{flag=0} flag' "$compose_file")"
if grep -Eq 'OPENAI_API_KEY:.*\$\{OPENAI_API_KEY' <<< "$ow_block"; then
  fail "open-webui must not receive upstream cloud OPENAI_API_KEY; use TOOL_SERVER_API_KEY instead"
fi

# 5. Parse .env + process environment using the same precedence as config.py and Docker Compose
declare -A cfg=()
if [[ -f "${repo_dir}/.env" ]]; then
  if grep -Eq '(hvs\.[A-Za-z0-9]{15,}|BEGIN [A-Z0-9 ]*PRIVATE KEY)' "${repo_dir}/.env"; then
    fail "Private key or vault token detected in .env"
  fi
  while IFS= read -r raw_line || [[ -n "$raw_line" ]]; do
    line="${raw_line#"${raw_line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    [[ -z "$line" || "$line" == \#* ]] && continue
    if [[ "$line" == export[[:space:]]* ]]; then
      line="${line#export}"
      line="${line#"${line%%[![:space:]]*}"}"
    fi
    [[ "$line" != *=* ]] && continue
    key="${line%%=*}"
    val="${line#*=}"
    key="${key%"${key##*[![:space:]]}"}"
    val="${val#"${val%%[![:space:]]*}"}"
    val="${val%"${val##*[![:space:]]}"}"
    if [[ ${#val} -ge 2 ]]; then
      if [[ ( "${val:0:1}" == '"' && "${val: -1}" == '"' ) || ( "${val:0:1}" == "'" && "${val: -1}" == "'" ) ]]; then
        val="${val:1:${#val}-2}"
      fi
    fi
    if [[ -n "$key" ]]; then
      cfg["$key"]="$val"
    fi
  done < "${repo_dir}/.env"
fi

tracked_vars=(
  STRICT_LOCAL_NO_CLOUD_KEYS
  ALLOW_WEB_SEARCH_KEYS_IN_STRICT_LOCAL
  ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS
  LLM_MODE
  LLM_BASE_URL
  UPSTREAM_LLM_ORIGIN
  OPENAI_BASE_URL
  FALLBACK_LLM_BASE_URL
  FALLBACK_LLM_ORIGIN
  FALLBACK_OPENAI_BASE_URL
  OPENAI_API_KEY
  FALLBACK_OPENAI_API_KEY
  OPENROUTER_API_KEY
  ANTHROPIC_API_KEY
  HF_TOKEN
  HUGGING_FACE_HUB_TOKEN
  EXA_API_KEY
  KAGI_API_KEY
  BRAVE_API_KEY
)
for k in "${tracked_vars[@]}"; do
  if [[ -n "${!k+x}" ]]; then
    cfg["$k"]="${!k}"
  fi
done

is_truthy() {
  local v="${1:-}"
  v="$(printf '%s' "$v" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')"
  [[ "$v" == "true" || "$v" == "1" || "$v" == "yes" || "$v" == "on" ]]
}

if is_truthy "${cfg[STRICT_LOCAL_NO_CLOUD_KEYS]:-}"; then
  eff_mode="$(printf '%s' "${cfg[LLM_MODE]:-local}" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')"
  [[ -z "$eff_mode" ]] && eff_mode="local"
  if [[ "$eff_mode" != "local" && "$eff_mode" != "none" && "$eff_mode" != "navigator" ]]; then
    fail "LLM_MODE=${eff_mode} is forbidden while STRICT_LOCAL_NO_CLOUD_KEYS=true (must be local, navigator, or none)"
  fi

  if is_truthy "${cfg[ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS]:-}"; then
    fail "ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS=true is forbidden while STRICT_LOCAL_NO_CLOUD_KEYS=true"
  fi

  for url_var in LLM_BASE_URL UPSTREAM_LLM_ORIGIN OPENAI_BASE_URL FALLBACK_LLM_BASE_URL FALLBACK_LLM_ORIGIN FALLBACK_OPENAI_BASE_URL; do
    uval="${cfg[$url_var]:-}"
    if [[ "$uval" =~ ^https:// ]]; then
      fail "${url_var} points to an https:// endpoint while STRICT_LOCAL_NO_CLOUD_KEYS=true"
    fi
  done

  if [[ -f "${repo_dir}/.env" ]] && grep -Eq '(hf_[A-Za-z0-9]{16,}|sk-[A-Za-z0-9_-]{16,})' "${repo_dir}/.env"; then
    fail "Cloud API token detected in .env while STRICT_LOCAL_NO_CLOUD_KEYS=true"
  fi

  for llm_key_var in OPENAI_API_KEY FALLBACK_OPENAI_API_KEY; do
    kval="${cfg[$llm_key_var]:-}"
    if [[ -n "$kval" && ! "$kval" =~ ^local-[A-Za-z0-9._-]+$ ]]; then
      fail "${llm_key_var} contains a non-local credential while STRICT_LOCAL_NO_CLOUD_KEYS=true (expected local-*)"
    fi
  done

  for cloud_var in OPENROUTER_API_KEY ANTHROPIC_API_KEY HF_TOKEN HUGGING_FACE_HUB_TOKEN; do
    if [[ -n "${cfg[$cloud_var]:-}" ]]; then
      fail "${cloud_var} is populated while STRICT_LOCAL_NO_CLOUD_KEYS=true"
    fi
  done

  if ! is_truthy "${cfg[ALLOW_WEB_SEARCH_KEYS_IN_STRICT_LOCAL]:-}"; then
    for search_var in EXA_API_KEY KAGI_API_KEY BRAVE_API_KEY; do
      if [[ -n "${cfg[$search_var]:-}" ]]; then
        fail "${search_var} is populated while STRICT_LOCAL_NO_CLOUD_KEYS=true (set ALLOW_WEB_SEARCH_KEYS_IN_STRICT_LOCAL=true if opportunistic web search is intentional)"
      fi
    done
  fi
fi

printf 'OK: Stormlamp compose.yaml passed container isolation and offline-safety checks.\n'
