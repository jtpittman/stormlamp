# AGENTS.md — Stormlamp

Self-hosted emergency medical manuals, zero-CDN vector maps, Kiwix encyclopedias, printable 0-watt prep cards, and resilient AI (`none` / `navigator` / `local` / `cloud` / `hybrid`) for `x86_64` and `arm64` hosts (Linux, macOS, Windows).

> **Customizing for a household?** Read [`CUSTOMIZE_WITH_AI.md`](CUSTOMIZE_WITH_AI.md) and `.agents/skills/stormlamp-onboard/SKILL.md`. Keep all personal manuals, medications/pet guides, and regional map pins inside `$CORPUS_ROOT` (outside Git).

## Product Focus: Catastrophe Planning First

Stormlamp helps a household live through days to months without normal services: war, a severe pandemic, a cyber attack on infrastructure, or a natural disaster. Order pages, lists and defaults like this:

1. **Staying alive:** water, food, regular medicines, warmth, sanitation, being ready to leave, and power for medical devices.
2. **Staying informed and in touch:** radio, phone charging, mesh radios.
3. **Comfort and convenience:** everything else.

Everyday emergencies (CPR, choking, severe bleeding) are a supporting section, not the lead. Keep that material; do not mix it into the order above.

**Recommend what has proven useful to people in similar real catastrophes, and link the evidence.** It may be more than a household would normally keep (weeks of stored water, a packed go bag); what counts is whether it helped when it mattered. Read a source before citing it; a summary of sources is not evidence.

**Optimize for quality-adjusted life years (QALYs) saved per pixel, and cut performative prep.** Screen and printout space are scarce: every added card, gadget, or form field competes with water, regular medicines, food, warmth, sanitation, and carbon monoxide safety. Check outcome trials and real-catastrophe evaluations before repeating forward guidance, and drop items that failed empirical tests or address narrow edge cases with low expected benefit per pixel.

## Writing Copy

Write page copy the way FEMA's family plan forms, the Red Cross, New Zealand's Get Ready plan, and fire-service evacuation guides do: short, direct, and concrete. Readers spot machine-written copy quickly and stop trusting it.

- **American English.** Neighbor, liter, gallons first, °F first ("below 50°F (10°C)"), "cash in small bills", "fill out a form", "agree on a plan" (never "agree a plan").
- **Oxford comma.** "Power, water, or stores."
- **Talk to the reader.** Use "you", start instructions with the verb, and use contractions where people would say them. In fill-out plans, write headings in the household's voice: "When we'll leave", "If we can't reach each other".
- **State the fact once, with its number, place, and year, then the action.** "After the Colonial Pipeline shutdown in 2021, 65% of North Carolina's gas stations ran dry within five days." Put uncertainty in the facts ("hours or days"), not in stacked qualifiers.
- **No hedging and no reassurance.** Cut lines like "adding one doesn't mean it's happening", "where we go further, we say so", or "it's important to note". Naming the event and linking the source already qualifies a claim. If the evidence supports a reasonable step, say it plainly.
- **Say who.** Write "Government guides like Ready.gov tell you to store three days to two weeks of supplies", not "official advice stops at two weeks".
- **Scope every "most".** "Most people stay home" is false for Mariupol. Name the event or drop the claim.
- **Avoid the usual AI tells:**
  - "it's X, not Y" or "X rather than Y", unless it rules out a real, common mistake ("Don't wait for an official warning");
  - inflated words: crucial, key, vital, pivotal, practical, matters, prioritize, dependable, robust;
  - "-ing" tails such as ", ensuring…";
  - lists of three used for rhythm;
  - em dashes used for punch;
  - wrap-up sentences;
  - the same sentence length every time.
- **Don't squeeze out the verbs and objects.** Write "recharge batteries", not "recharge power", and "Backup power keeps tap water running for about 3 days", not "Pumped tap water lasts about 3 days on backup".
- **Skip metaphors that make the reader decode them.** Avoid "a separate door", "sets the line", or "while the sun holds up".
- **Vary how evidence is introduced.** If every item runs "In [place] in [year], [percent] [did something]", lead some with the action instead: "Cards stop working when the power goes out. During the 2025 blackout in Spain and Portugal, card payments fell by more than half."
- **Show sources without crowding the text.** Decide per block, not per page. A claim with one to three sources gets a small "Sources:" line under it. A block that cites four or more sources gets a superscript number on each claim, pointing to a numbered source list at the end of its section, folded by default.
- **Don't label things "optional" or call household members "add-ons".** Use "Who's at home (pick any)".
- **Form fields:** short labels ("Who", "Where", "Phone", "How long we can stay"). Show gaps as "Not decided" so they print.

## Review, Walkthrough & Branch Workflow

- **Propose before editing pages:** For page layout and content design, describe what you plan to change and talk it through before editing files.
- **Decisions one at a time:** When walking through multiple suggested copy or design changes, present them one by one (current text next to suggested text with the reason) rather than handing over a long list at once.
- **General-household defaults:** Design page defaults for a general household; keep situation-specific needs (pregnancy, infants, pets, specialized medical gear) as selectable options rather than the default focus.
- **Real-browser walkthroughs:** UX reviews and site walkthroughs must drive a real browser (Playwright or equivalent) — click through pages, fill and toggle form inputs, open folded sections, and capture step screenshots. Reading HTML plus static renders is not a walkthrough.
- **Work on `main` & respect remotes:** Work directly on `main` rather than creating or leaving the checkout on feature branches. Push to `origin` by default; push to `public` (which deploys the live site) only when explicitly asked, and never bypass the push guard.

## 1. Architecture, Isolation & Operating Modes

1. **Decoupled `/v1` inference & first-class operating modes:**
   - Stormlamp's containers are CPU-only (`linux/amd64` + `linux/arm64`) and never bundle heavy CUDA/GPU model-serving images inside `compose.yaml`. The `./stormlamp` wrapper lets Docker-only users run `fetch`, `ingest`, `binder`, `bundle`, and `up` without installing host Python or Poppler.
   - Supported modes via `LLM_MODE` (and single `LLM_BASE_URL` / optional `FALLBACK_LLM_BASE_URL`) in `.env`:
     - `none`: Zero LLM required. Serves Tier 0 printable prep cards, Tier 1 table-preserving PDFs + 200-DPI `.webp` diagrams, CPU semantic/FTS5 hybrid search, `/maps`, and `/kiwix/` (including `compose.lite.yaml` `~73 MiB` RSS mode).
     - `navigator`: Uses any small or cloud LLM strictly to rewrite lay questions into manual search terms, returning verbatim manual excerpts and exact `/emergency/reader/<doc>/<page>` scans with zero AI-generated prose.
     - `local`: Connects to any OpenAI-compatible local `/v1` server (`Ollama`, `LM Studio`, `llama.cpp`, `llama-swap`, `vLLM`).
     - `cloud` / `hybrid`: Connects to a cloud `/v1` endpoint (e.g. OpenRouter or OpenAI) while internet is available and automatically fails over within `<=2.5s` to `FALLBACK_LLM_BASE_URL` (local LLM) or deterministic offline library search when WAN drops.
2. **Air-gap-safe container defaults:**
   - Corpus artifacts (`.pdf`, `.zim`, `.pmtiles`) and the search models named by `EMBED_MODEL_NAME` / `RERANK_MODEL_NAME` (default `BAAI/bge-small-en-v1.5` + `BAAI/bge-reranker-base`; safetensors only, pinned to a Hugging Face commit in `manifest.toml` `[[search_models]]`) are fetched and SHA-256 verified on the host ahead of time (`stormlamp fetch` / `stormlamp verify` / `stormlamp ingest`).
   - A named search model that can't load stops CLI commands with what to run; the server keeps serving the library on the basic built-in model or without re-sorting, and reports the problem in `/healthz` and `stormlamp doctor`. `EMBED_MODEL_NAME=hashed` / `RERANK_MODEL_NAME=none` select the basic setup deliberately (Pi / Lite).
   - `kiwix-serve` runs only on the `internal: true` Docker bridge (`stormlamp_internal`). `tool-server` serves native chat and joins the same bridge with `OFFLINE_MODE=true`, `HF_HUB_OFFLINE=1`, and `TRANSFORMERS_OFFLINE=1`. Never route through Tor (`tor-egress` hangs during WAN blackouts).
   - Stormlamp uses the internet when it's there. In every AI mode, `./stormlamp up` adds `compose.wan.yaml`, which also connects `tool-server` to an egress bridge for live web search (`Exa` / `Brave` / `Kagi` / `DuckDuckGo`) and Settings & Admin downloads (packs, manual URL imports); each web call fast-fails in `<2.2s` when offline. `AIRGAP_ONLY=true` or `STRICT_LOCAL_NO_CLOUD_KEYS=true` leaves it out, and `LLM_MODE=none` never adds it. `compose.ext-wan.yaml` attaches an existing host-fenced bridge instead.
3. **Least-privilege container execution:**
   - Mount `MODELS_EMBED_ROOT` **read-only (`:ro`)** into runtime containers, mount `/corpus:ro` on `kiwix-serve` and `compose.lite.yaml`, and mount `/corpus:rw` on `tool-server` in standard `compose.yaml` so browser uploads, manual URL imports, content pack installs/updates, and custom ZIM curation work without host CLI steps (while LLM-callable `save_to_offgrid_library` stays fenced in Python to `pdfs/local_custom_pdfs/` with `os.link` no-overwrite).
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
4. **AI chat answers from the library only:**
   - The plan pages are for a household to print and work through ahead of time. The chat page sends nothing from them, and the AI's tools (`search_library`, `/tools/*`, the system prompt) never read the Stay/Leave plans or the Gear pages. Keep the two sides separate enough to deploy apart; the human `/emergency/search` page may still link plan and Gear pages.

## 3. Verification

Run before committing changes:

```bash
uv run ruff check src tests
uv run mypy src
uv run pytest -q
./scripts/check-security.sh
```
