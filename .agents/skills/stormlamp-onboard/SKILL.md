---
name: stormlamp-onboard
description: "Interactive household & regional onboarding workflow for Stormlamp. Interviews the user on operating mode (none/navigator/local/cloud/hybrid), disk preset (starter/standard/full), cloud privacy opt-in, region, household medical/pet needs, hazards, and equipment models; configures .env with single LLM_BASE_URL; extracts regional .pmtiles basemaps; generates $CORPUS_ROOT/maps/landmarks.json and optional $CORPUS_ROOT/binder/custom_cards.toml; fetches verified PDF manuals & custom Markdown guides into local_custom_pdfs/; and runs ./stormlamp ingest + ./stormlamp up."
---

# Stormlamp Household & Regional Onboarding Skill

Use this workflow whenever a user asks to set up, customize, or tailor Stormlamp for their home, clinic, cabin, boat, or region.

## Privacy & Cloud Egress Boundary (Mandatory)

- **Never write personal addresses, medical notes, pet profiles, radio frequencies, or custom landmarks into tracked Git files.**
- All household-specific artifacts live strictly inside `$CORPUS_ROOT` (default `./stormlamp-data/corpus` or user-chosen path in `.env`):
  - Regional vector basemaps: `$CORPUS_ROOT/maps/*.pmtiles`
  - Regional emergency pins & quick-jumps: `$CORPUS_ROOT/maps/landmarks.json`
  - Custom equipment PDFs & tailored Markdown guides: `$CORPUS_ROOT/pdfs/local_custom_pdfs/`
  - Optional household printable prep cards: `$CORPUS_ROOT/binder/custom_cards.toml`
- **Cloud Egress Consent (`ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS`):** Before enabling `LLM_MODE=cloud` or `hybrid`, explain clearly that public manuals/ZIMs ground cloud queries, whereas private `$CORPUS_ROOT/pdfs/local_custom_pdfs/` notes and `$CORPUS_ROOT/maps/landmarks.json` pins stay strictly local (`ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS=false`) unless the user explicitly asks to share them with their cloud LLM provider.
- Keep the Git working tree 100% clean so `git pull` updates upstream Stormlamp without merge conflicts or accidental privacy leaks.

---

## Step 1: Probe the Host Environment First

Before interviewing the user, run a fast read-only check so your recommendations fit their actual machine:

1. Check OS/arch (`uname -sm`), available disk space (`df -h`), RAM, `docker` (`./stormlamp` works with Docker alone!), optional `uv`/Poppler, and optional `pmtiles` CLI.
2. Probe common local `/v1` ports (`127.0.0.1:11434` Ollama, `127.0.0.1:1234` LM Studio, `127.0.0.1:8080` llama.cpp, `127.0.0.1:8000` vLLM) to see if a local LLM is already running.

---

## Step 2: Conduct a Concise Household & Regional Interview

Ask the user concise, grouped questions (skipping anything they already stated):

1. **Operating Mode & Storage Preset:**
   - Disk preset for `./stormlamp fetch --preset`:
     - `starter` includes the printable binder and 39 PDFs (about 163 MB before indexing). Every installation includes a world overview, even before the first fetch.
     - `standard` (`~35 GB`): Adds core WikiMed, iFixit, survival, and StackExchange ZIMs.
     - `full` (about 150 GB or more) adds illustrated English Wikipedia and all the other ZIMs. For a smaller library, [choose individual packs](../../../docs/offline-reference.md) such as Gardenology, Energypedia, and Vikidia.
     - Every preset also downloads the library search models named in `.env` (`~1.3 GB` with the defaults; nothing with `EMBED_MODEL_NAME=hashed` and `RERANK_MODEL_NAME=none`).
   - Which AI mode (`LLM_MODE` in `.env`) fits their hardware and trust preference?
     - `none`: Read-only 3-container Lite mode (`~73 MiB` RAM with `EMBED_MODEL_NAME=hashed`, `RERANK_MODEL_NAME=none`), zero LLM.
     - `navigator`: LLM translates lay questions into search terms only; returns verbatim manual pages & scans with zero AI-generated prose.
     - `local`: Local Ollama / LM Studio / llama.cpp / vLLM with lightweight ~8-line prompt and automatic `Sources & Original Manual Pages` drawers.
     - `hybrid` / `cloud`: OpenRouter or OpenAI when online, failing over in `<=2.5s` to `FALLBACK_LLM_BASE_URL` (`hybrid`) or offline search (`cloud`) during blackouts.
2. **Primary Region & Secondary Evacuation Corridor:**
   - City/metro/county (no exact street address needed!) plus any secondary evacuation region for `.pmtiles` bounding boxes and `landmarks.json`.
3. **Household Life-Safety Modules (for `/emergency/binder` & custom guides):**
   - Infants/children (`infant`), pregnancy/birth (`birth`), chronic meds/devices like insulin/EpiPen/asthma/CPAP (`medical`), apartment/elevator building (`housing`), generator/solar/LiFePO4 (`power`), extreme heat/cold/wildfire/fallout (`climate`), or pets (`pets`).
4. **Exact Household Equipment & Gear Models:**
   - Portable power stations / solar inverters / LiFePO4 batteries + solar panels (**always check max solar input `Voc` vs. series/parallel wiring!**), generators, water filters, radios (`Meshtastic`, VHF/UHF/GMRS/HF transceivers), vehicles, or stoves.

---

## Step 3: Configure `.env`

Run `./stormlamp init` to prepare `.env` and the data directories without starting services. Set `CORPUS_ROOT`, `BIND_IP`, `LLM_MODE`, and the single `LLM_BASE_URL`:
- **macOS / Windows Docker Desktop:** `LLM_BASE_URL=http://host.docker.internal:11434/v1`
- **Linux host with `127.0.0.1` Ollama / `llama.cpp`:** `LLM_BASE_URL=http://127.0.0.1:11434/v1` (`./stormlamp up` auto-selects `compose.linux-hostnet.yaml`).
- **Lite / No-LLM mode (`LLM_MODE=none`):** Set `EMBED_MODEL_NAME=hashed` and `RERANK_MODEL_NAME=none` in `.env` BEFORE running `./stormlamp ingest`.
- **Library search models:** Keep the defaults (`EMBED_MODEL_NAME=BAAI/bge-small-en-v1.5`, `RERANK_MODEL_NAME=BAAI/bge-reranker-base`) on a PC or mini-PC. They need about 2 GB of RAM for search; on a 16-core desktop each search took about 1.8 s. On a Raspberry Pi or a host with less RAM, set `EMBED_MODEL_NAME=hashed` and `RERANK_MODEL_NAME=none`. If searches feel slow on a small CPU, set only `RERANK_MODEL_NAME=none` (well under a second per search, with 2 more misses on the 54-case check). Decide before Step 5: `fetch` downloads the models `.env` names, and a different `EMBED_MODEL_NAME` later means running `./stormlamp ingest` again.
- **AI modes:** Ensure `WEBUI_SECRET_KEY` is a fresh random 32-byte hex string.

---

## Step 4: Extract Regional Offline Vector Maps (`maps/*.pmtiles` & `maps/landmarks.json`)

1. **Choose regional maps.** Open `/maps` for the built-in world overview. Offer [regional downloads and specialized map instructions](../../../CUSTOMIZE_WITH_AI.md#maps) for more detail. Only extract `.pmtiles` files for the requested regions. Check the size with `--dry-run` first.
   Protomaps removes older daily builds, so look up the newest one instead of hard-coding a date. Use the Docker image when the `pmtiles` binary is not installed.
   ```bash
   BUILD="$(curl -fsSL https://build-metadata.protomaps.dev/builds.json | grep -o '[0-9]\{8\}\.pmtiles' | sort | tail -1)"
   docker run --rm --user "$(id -u):$(id -g)" -v "$CORPUS_ROOT/maps:/maps" \
     protomaps/go-pmtiles extract "https://build.protomaps.com/$BUILD" \
     "/maps/<region-slug>.pmtiles" \
     --bbox="<west_lon>,<south_lat>,<east_lon>,<north_lat>"
   ```
   Verify the file starts with magic bytes `PMTiles`.
2. **Generate `$CORPUS_ROOT/maps/landmarks.json`:**
   Follow [`examples/landmarks.example.json`](../../../examples/landmarks.example.json) and verify coordinates/addresses carefully for nearest Level 1/2 Trauma Centers, 24/7 Labor & Delivery / NICU hospitals, 24/7 Emergency Vets, fire/flood refuges, and local VHF/UHF/GMRS repeaters (with frequency, offset, and PL/DCS tone).

---

## Step 5: Fetch Preset Packs, Gear Manuals & Optional Custom Prep Cards

1. Fetch the chosen preset:
   ```bash
   ./stormlamp fetch --preset starter
   ```
   For `standard` or `full`, add `--trust-first-use` on the first download to record the rotating ZIM hashes. Fetch individual packs with a separate command, such as `./stormlamp fetch --pack opt_zim_veterinary_pets --trust-first-use`.
   This also downloads the search models named in `.env` from Hugging Face at the commit pinned in `manifest.toml` and checks every file's SHA-256. If `ingest` later stops with "Search model ... can't be loaded", run `./stormlamp fetch` again or follow the fix it prints.
2. **Fetch Official `%PDF-` Hardware Manuals & Tailored `.md` Guides:**
   ```bash
   ./stormlamp add-doc --filename "<clean-slug>.pdf" "https://..."
   ```
   Author concise Markdown guides into `$CORPUS_ROOT/pdfs/local_custom_pdfs/` when helpful, and optionally add household-specific equipment/shutoff cards to `$CORPUS_ROOT/binder/custom_cards.toml` (`module = "local"`), then run `./stormlamp ingest`.

---

## Step 6: Launch, Export Backup & Verify End-to-End

1. Run `./scripts/check-security.sh` and `./stormlamp up`.
2. Verify live endpoints:
   - `curl -fsS http://127.0.0.1:8083/healthz` (`search_models.ok` must be `true`; otherwise `search_models.problems` says what's wrong and what to run)
   - `./stormlamp doctor` (its `search` block reports the same checks)
   - `curl -fsS http://127.0.0.1:8083/emergency/maps/catalog.json`
   - `./stormlamp binder lint`
   - `./stormlamp eval --mode retrieval`
3. Give the user their URLs (`http://<lan-ip>:8081/emergency`, `http://<lan-ip>:8081/emergency/binder?preset=<matching-preset>`, `http://<lan-ip>:8081/maps`, and `http://<lan-ip>:8084` for AI chat), show them `./stormlamp bundle export ./household-backup.tar.gz`, and remind them to **print their selected `/emergency/binder` cards** (0 watts) right away.
