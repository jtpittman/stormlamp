"""Configuration loading and clinical safety bounds for Stormlamp."""

from __future__ import annotations

import os
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

DEFAULT_OPENAI_BASE_URL = "http://127.0.0.1:11434/v1"
# Empty string emits root-relative `/emergency/...` and `/kiwix/...` URLs so HTTPS Open WebUI,
# plain-HTTP `:8081`, `.local` mDNS, wired LAN, and Wi-Fi AP IPs never break or mix content.
DEFAULT_PUBLIC_BASE_URL = ""
DEFAULT_CORPUS_ROOT = Path("/data/stormlamp-corpus")
DEFAULT_MODELS_EMBED_ROOT = Path("/data/models/embeddings")
MAX_CLINICAL_TEMPERATURE = 0.85
VALID_LLM_MODES = frozenset({"local", "none", "cloud", "hybrid", "navigator"})
PLACEHOLDER_API_KEYS = frozenset(
    {
        "replace-with-local-random-32byte-hex-before-compose-up",
        "change-me",
    }
)


def split_llm_base_url(raw_url: str) -> tuple[str, str, str]:
    """Normalize an LLM URL into `(v1_base_url, origin, base_path_before_v1)`.

    Accepts either `https://openrouter.ai/api/v1` or `http://192.168.1.50:11434` (auto-appending `/v1`).
    """
    cleaned = raw_url.strip().rstrip("/")
    if not cleaned:
        return ("", "", "")
    parsed = urllib.parse.urlsplit(cleaned)
    if not parsed.scheme or not parsed.netloc:
        return (cleaned, cleaned, "")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path.rstrip("/")
    if path.endswith("/v1"):
        base_prefix = path[: -len("/v1")]
        v1_path = path
    elif path == "":
        base_prefix = ""
        v1_path = "/v1"
    else:
        base_prefix = path
        v1_path = f"{path}/v1"
    return (f"{origin}{v1_path}", origin, base_prefix)


def repo_root() -> Path:
    """Locate repository/app root whether installed editable or inside `/app` container."""
    env_root = os.environ.get("STORMLAMP_ROOT")
    if env_root:
        return Path(env_root).resolve()
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "manifest.toml").is_file():
            return parent
    return Path.cwd().resolve()


def parse_dotenv_file(dotenv_path: Path) -> dict[str, str]:
    """Minimal deterministic .env parser with zero external dependency."""
    values: dict[str, str] = {}
    if not dotenv_path.is_file():
        return values
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            values[key] = val
    return values


@dataclass(frozen=True, slots=True)
class StormlampSettings:
    """Validated runtime configuration for CLI, tool server, and eval suite."""

    corpus_root: Path
    models_embed_root: Path
    manifest_path: Path
    binder_dir: Path
    plans_path: Path
    gear_path: Path
    eval_cases_path: Path
    llm_mode: str
    openai_base_url: str
    openai_api_key: str
    openai_model: str
    openai_vision_model: str
    fallback_openai_base_url: str
    fallback_openai_api_key: str
    fallback_openai_model: str
    offline_search_fallback: bool
    llm_connect_timeout_seconds: float
    llm_probe_timeout_seconds: float
    tool_server_api_key: str
    upload_api_key: str
    admin_passcode: str
    allow_unsafe_models: bool
    allow_unsafe_vision_model: bool
    allow_private_corpus_cloud_egress: bool
    public_base_url: str
    bind_ip: str
    chat_http_port: int
    clinical_temperature: float
    clinical_top_p: float
    clinical_reasoning_effort: str
    clinical_max_tokens: int
    clinical_timeout_seconds: float
    clinical_ttft_warn_seconds: float
    clinical_ttft_max_seconds: float
    max_agent_steps: int
    embed_model_name: str
    rerank_model_name: str
    pdf_render_dpi: int
    offline_mode: bool
    search_model_precision: str = "auto"

    @property
    def index_db_path(self) -> Path:
        return self.corpus_root / "index" / "catalog.sqlite"

    @property
    def chats_db_path(self) -> Path:
        return self.corpus_root / "index" / "chats.sqlite"

    @property
    def lockfile_path(self) -> Path:
        return self.corpus_root / "corpus-lock.json"

    @property
    def pdfs_dir(self) -> Path:
        return self.corpus_root / "pdfs"

    @property
    def pages_dir(self) -> Path:
        return self.corpus_root / "pages"

    @property
    def tables_dir(self) -> Path:
        return self.corpus_root / "tables"

    @property
    def zims_dir(self) -> Path:
        return self.corpus_root / "zims"

    @property
    def maps_dir(self) -> Path:
        return self.corpus_root / "maps"

    @property
    def upstream_llm_origin(self) -> str:
        return split_llm_base_url(self.openai_base_url)[1]

    @property
    def upstream_llm_base_path(self) -> str:
        return split_llm_base_url(self.openai_base_url)[2]


# Clean type alias for internal callers
OffgridSettings = StormlampSettings


def load_settings(
    *,
    dotenv_path: Path | None = None,
    overrides: dict[str, str] | None = None,
) -> StormlampSettings:
    """Load settings from optional .env, os.environ, and explicit overrides."""
    root = repo_root()
    file_env = parse_dotenv_file(dotenv_path if dotenv_path is not None else root / ".env")
    merged: dict[str, str] = {**file_env, **os.environ}
    if overrides:
        merged.update({k: v for k, v in overrides.items() if v is not None})

    def get_str(name: str, default: str) -> str:
        val = merged.get(name)
        return val.strip() if val is not None and val.strip() != "" else default

    llm_mode = get_str("LLM_MODE", "local").lower()
    if llm_mode not in VALID_LLM_MODES:
        raise ValueError(
            f"LLM_MODE={llm_mode!r} is invalid; expected one of {sorted(VALID_LLM_MODES)}"
        )

    chat_http_port_raw = get_str("CHAT_HTTP_PORT", "8084")
    if not chat_http_port_raw.isdigit() or not 1 <= int(chat_http_port_raw) <= 65535:
        raise ValueError(
            f"CHAT_HTTP_PORT={chat_http_port_raw!r} is invalid; expected a port number "
            "from 1 to 65535 (the host port the AI chat is published on, default 8084)"
        )

    temperature = float(get_str("CLINICAL_TEMPERATURE", "0.40"))
    if temperature < 0.0 or temperature > MAX_CLINICAL_TEMPERATURE:
        raise ValueError(
            f"CLINICAL_TEMPERATURE={temperature} exceeds safe range "
            f"[0.0, {MAX_CLINICAL_TEMPERATURE}]"
        )

    top_p = float(get_str("CLINICAL_TOP_P", "0.95"))
    if not (0.0 < top_p <= 1.0):
        raise ValueError(f"CLINICAL_TOP_P={top_p} must be in (0.0, 1.0]")

    reasoning_effort = get_str("CLINICAL_REASONING_EFFORT", "medium").lower()
    if reasoning_effort not in {"minimal", "low", "medium", "high", "none"}:
        raise ValueError(
            f"CLINICAL_REASONING_EFFORT={reasoning_effort!r} is unsafe or unbounded; "
            "use 'minimal', 'low', 'medium', 'high', or 'none'."
        )

    max_tokens = int(get_str("CLINICAL_MAX_TOKENS", "32768"))
    if max_tokens < 64 or max_tokens > 65536:
        raise ValueError(f"CLINICAL_MAX_TOKENS={max_tokens} must be between 64 and 65536")

    dpi = int(get_str("PDF_RENDER_DPI", "200"))
    if dpi < 100 or dpi > 400:
        raise ValueError(f"PDF_RENDER_DPI={dpi} must be between 100 and 400")

    search_precision = get_str("SEARCH_MODEL_PRECISION", "auto").strip().lower() or "auto"
    if search_precision not in ("auto", "float32", "bfloat16"):
        raise ValueError(
            f"SEARCH_MODEL_PRECISION={search_precision} must be auto, float32, or bfloat16"
        )

    timeout_s = float(get_str("CLINICAL_TIMEOUT_SECONDS", "300.0"))
    ttft_warn_s = float(get_str("CLINICAL_TTFT_WARN_SECONDS", "8.0"))
    ttft_max_s = float(get_str("CLINICAL_TTFT_MAX_SECONDS", "30.0"))
    default_connect_s = "2.5" if llm_mode in {"cloud", "hybrid"} else "8.0"
    connect_timeout_s = float(get_str("LLM_CONNECT_TIMEOUT_SECONDS", default_connect_s))
    default_probe_s = "2.5" if llm_mode in {"cloud", "hybrid"} else "5.0"
    probe_timeout_s = float(get_str("LLM_PROBE_TIMEOUT_SECONDS", default_probe_s))
    if (
        timeout_s <= 0
        or ttft_warn_s <= 0
        or ttft_max_s <= 0
        or connect_timeout_s <= 0
        or probe_timeout_s <= 0
    ):
        raise ValueError("Timeout and TTFT thresholds must be positive")

    max_agent_steps = int(get_str("MAX_AGENT_STEPS", "5"))
    if max_agent_steps < 1 or max_agent_steps > 12:
        raise ValueError(f"MAX_AGENT_STEPS={max_agent_steps} must be between 1 and 12")

    raw_primary_url = (
        merged.get("OPENAI_BASE_URL", "").strip()
        or merged.get("LLM_BASE_URL", "").strip()
        or DEFAULT_OPENAI_BASE_URL
    )
    base_url, _, _ = split_llm_base_url(raw_primary_url)
    raw_fb_url = (
        merged.get("FALLBACK_OPENAI_BASE_URL", "").strip()
        or merged.get("FALLBACK_LLM_BASE_URL", "").strip()
    )
    fallback_base_url = split_llm_base_url(raw_fb_url)[0] if raw_fb_url else ""
    public_url = get_str("PUBLIC_BASE_URL", DEFAULT_PUBLIC_BASE_URL).rstrip("/")

    def get_bool(name: str, default: bool) -> bool:
        raw_b = get_str(name, "true" if default else "false").lower()
        return raw_b in {"1", "true", "yes", "on"}

    offline_mode = get_bool("OFFLINE_MODE", True)
    offline_search_fallback = get_bool("OFFLINE_SEARCH_FALLBACK", True)
    allow_unsafe_models = get_bool("ALLOW_UNSAFE_MODELS", False)
    allow_unsafe_vision_model = get_bool("ALLOW_UNSAFE_VISION_MODEL", False)
    allow_private_corpus_cloud_egress = get_bool("ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS", False)
    tool_server_api_key = merged.get("TOOL_SERVER_API_KEY", "").strip()
    if tool_server_api_key in PLACEHOLDER_API_KEYS:
        raise ValueError(
            "TOOL_SERVER_API_KEY / WEBUI_SECRET_KEY is still set to the example placeholder; "
            "run './stormlamp up' or generate a random 32-byte hex secret in .env."
        )
    upload_api_key = merged.get("UPLOAD_API_KEY", "").strip()
    if upload_api_key in PLACEHOLDER_API_KEYS:
        raise ValueError(
            "UPLOAD_API_KEY is still set to an example placeholder; "
            "leave UPLOAD_API_KEY empty for frictionless LAN uploads or set a real passcode."
        )
    raw_admin_passcode = merged.get("ADMIN_PASSCODE", "").strip()
    if raw_admin_passcode in PLACEHOLDER_API_KEYS:
        raise ValueError(
            "ADMIN_PASSCODE is still set to an example placeholder; "
            "leave ADMIN_PASSCODE empty for open LAN settings or set a real passcode."
        )
    admin_passcode = raw_admin_passcode or upload_api_key

    manifest_path = Path(get_str("STORMLAMP_MANIFEST", str(root / "manifest.toml"))).resolve()
    binder_dir = Path(get_str("STORMLAMP_BINDER_DIR", str(root / "binder"))).resolve()
    plans_path = Path(get_str("STORMLAMP_PLANS", str(root / "plans" / "plans.toml"))).resolve()
    gear_path = Path(get_str("STORMLAMP_GEAR", str(root / "gear" / "gear.toml"))).resolve()
    eval_cases_path = Path(
        get_str("STORMLAMP_EVAL_CASES", str(root / "evals" / "emergency_cases.toml"))
    ).resolve()

    return StormlampSettings(
        corpus_root=Path(get_str("CORPUS_ROOT", str(DEFAULT_CORPUS_ROOT))).resolve(),
        models_embed_root=Path(get_str("MODELS_EMBED_ROOT", str(DEFAULT_MODELS_EMBED_ROOT))).resolve(),
        manifest_path=manifest_path,
        binder_dir=binder_dir,
        plans_path=plans_path,
        gear_path=gear_path,
        eval_cases_path=eval_cases_path,
        llm_mode=llm_mode,
        openai_base_url=base_url,
        openai_api_key=get_str("OPENAI_API_KEY", "local-stormlamp"),
        openai_model=merged.get("OPENAI_MODEL", "").strip(),
        openai_vision_model=merged.get("OPENAI_VISION_MODEL", "").strip(),
        fallback_openai_base_url=fallback_base_url,
        fallback_openai_api_key=get_str("FALLBACK_OPENAI_API_KEY", "local-stormlamp"),
        fallback_openai_model=merged.get("FALLBACK_OPENAI_MODEL", "").strip(),
        offline_search_fallback=offline_search_fallback,
        llm_connect_timeout_seconds=connect_timeout_s,
        llm_probe_timeout_seconds=probe_timeout_s,
        tool_server_api_key=tool_server_api_key,
        upload_api_key=upload_api_key,
        admin_passcode=admin_passcode,
        allow_unsafe_models=allow_unsafe_models,
        allow_unsafe_vision_model=allow_unsafe_vision_model,
        allow_private_corpus_cloud_egress=allow_private_corpus_cloud_egress,
        public_base_url=public_url,
        bind_ip=get_str("BIND_IP", "127.0.0.1"),
        chat_http_port=int(chat_http_port_raw),
        clinical_temperature=temperature,
        clinical_top_p=top_p,
        clinical_reasoning_effort=reasoning_effort,
        clinical_max_tokens=max_tokens,
        clinical_timeout_seconds=timeout_s,
        clinical_ttft_warn_seconds=ttft_warn_s,
        clinical_ttft_max_seconds=ttft_max_s,
        max_agent_steps=max_agent_steps,
        embed_model_name=get_str("EMBED_MODEL_NAME", "BAAI/bge-small-en-v1.5"),
        rerank_model_name=get_str("RERANK_MODEL_NAME", "BAAI/bge-reranker-base"),
        pdf_render_dpi=dpi,
        offline_mode=offline_mode,
        search_model_precision=search_precision,
    )
