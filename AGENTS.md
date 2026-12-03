# AGENTS.md — Stormlamp

Self-hosted emergency medical manuals, zero-CDN vector maps, Kiwix encyclopedias, printable 0-watt prep cards, and resilient AI (`none` / `navigator` / `local` / `cloud` / `hybrid`) for `x86_64` and `arm64` hosts (Linux, macOS, Windows).

> **Customizing for a household?** Read [`CUSTOMIZE_WITH_AI.md`](CUSTOMIZE_WITH_AI.md) and `.agents/skills/stormlamp-onboard/SKILL.md`. Keep all personal manuals, medications/pet guides, and regional map pins inside `$CORPUS_ROOT` (outside Git).

## 1. Architecture, Isolation & Operating Modes

1. **Decoupled `/v1` inference & first-class operating modes:**
   - Stormlamp's containers are CPU-only (`linux/amd64` + `linux/arm64`) and never bundle heavy CUDA/GPU model-serving images inside `compose.yaml`. The `./stormlamp` wrapper lets Docker-only users run `fetch`, `ingest`, `binder`, `bundle`, and `up` without installing host Python or Poppler.
   - Supported modes via `LLM_MODE` (and single `LLM_BASE_URL` / optional `FALLBACK_LLM_BASE_URL`) in `.env`:
     - `none`: Zero LLM required. Serves Tier 0 printable prep cards, Tier 1 table-preserving PDFs + 200-DPI `.webp` diagrams, CPU semantic/FTS5 hybrid search, `/maps`, and `/kiwix/` (including `compose.lite.yaml` `~73 MiB` RSS mode).
     - `navigator`: Uses any small or cloud LLM strictly to rewrite lay questions into manual search terms, returning verbatim manual excerpts and exact `/emergency/reader/<doc>/<page>` scans with zero AI-generated prose.
     - `local`: Connects to any OpenAI-compatible local `/v1` server (`Ollama`, `LM Studio`, `llama.cpp`, `llama-swap`, `vLLM`).
     - `cloud` / `hybrid`: Connects to a cloud `/v1` endpoint (e.g. OpenRouter or OpenAI) while internet is available and automatically fails over within `<=2.5s` to `FALLBACK_LLM_BASE_URL` (local LLM) or deterministic offline library search when WAN drops.
2. **Air-gap-safe container defaults:**
   - Corpus artifacts (`.pdf`, `.zim`, `.pmtiles`) and embedding checkpoints (`BAAI/bge-m3`, `BAAI/bge-reranker-v2-m3`) are fetched and SHA-256 verified on the host ahead of time (`stormlamp fetch` / `stormlamp verify` / `stormlamp ingest`).
   - By default, `tool-server`, `kiwix-serve`, and `open-webui` run on an `internal: true` Docker bridge (`stormlamp_internal`) with `OFFLINE_MODE=true`, `HF_HUB_OFFLINE=1`, and `TRANSFORMERS_OFFLINE=1`. Never route through Tor (`tor-egress` hangs during WAN blackouts).
   - Optional live web search (`Exa` / `Brave` / `Kagi` / `DuckDuckGo`) is enabled via explicit Compose overlays (`compose.wan.yaml` or `compose.ext-wan.yaml`) and fast-fails in `<2.2s` when offline.
3. **Least-privilege container execution:**
   - Mount `CORPUS_ROOT` and `MODELS_EMBED_ROOT` **read-only (`:ro`)** into runtime containers, with only `pdfs/local_custom_pdfs`, `index`, `pages`, and `tables` mounted writable on `tool-server` so browser uploads auto-index and custom manuals can be removed while curated upstream packs (`pdfs/<pack>/`, `zims/`, `maps/`, `binder/`) stay read-only (`compose.lite.yaml` mounts `/corpus` strictly `:ro`).
   - Run stateless corpus containers non-root (`65534:65534` by default, or non-root host UID/GID via `STORMLAMP_UID`/`STORMLAMP_GID` on `tool-server`) with `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, and `read_only: true` root filesystems.
   - Never mount `/var/run/docker.sock`, `~/.ssh`, `~/.gnupg`, `~/.config/sops`, or a full user home directory into any container.

## 2. Clinical & Life-Safety Engineering Invariants

1. **Static non-AI access comes first:**
   - Tier 0 physical/printable "Golden Minute" cards (`binder/`) and the plain-HTTP `:8081` zero-TLS static emergency library (`/emergency`, `/maps`, `/kiwix`) MUST remain functional even if every LLM server is down, unreachable, or powered off.
2. **Never use naive plain-text PDF sharding (`pdftotext`):**
   - Plain-text character sharding destroys obstetric/trauma hand-placement diagrams and scrambles multi-column pediatric `mg/kg` drug dosing and USDA pressure-canning PSI/altitude tables.
   - Every Tier 1 manual retains its intact SHA-256-verified PDF, pre-rendered 150–200 DPI `.webp` page images, and table-preserving Markdown extraction (`Docling` or coordinate-clustered `pdftohtml -xml`), returning `[doc_id, p. N]` citations plus `#page=N` and `.webp` diagram links.
3. **Unhandicapped agent loop & deterministic source anchoring:**
   - Keep the system prompt concise (~8 lines) and `<think>` / `reasoning_effort="medium"` enabled on user turns (using `reasoning_effort="none"` only for Open WebUI background JSON housekeeping).
   - Never hard-block user-selected models with HTTP `403` refusals: surface advisory `stormlamp_safety` metadata on `/v1/models`, deterministically append a collapsible `Sources & Original Manual Pages` drawer linking to `/emergency/reader/<doc_id>/<page_num>` whenever corpus tools are called, and offer `LLM_MODE=navigator` for verbatim-only output.
   - Auto-route multimodal `image_url` turns to a vision-capable model when the primary text checkpoint is text-only.

## 3. Verification

Run before committing changes:

```bash
uv run ruff check src tests
uv run mypy src
uv run pytest -q
./scripts/check-security.sh
```
