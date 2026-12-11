# Stormlamp

[![CI](https://github.com/jtpittman/stormlamp/actions/workflows/ci.yml/badge.svg)](https://github.com/jtpittman/stormlamp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Self-hosted emergency medical manuals, zero-CDN offline vector maps, Kiwix encyclopedias, printable prep cards that need no power, and resilient AI — built to keep working when power, cell towers, and the internet go dark.**

> **Try Stormlamp right now in your browser (zero install, 100% client-side):** Open the [live offline web suite](https://jtpittman.github.io/stormlamp/) — [**Print Cards**](https://jtpittman.github.io/stormlamp/binder/) (also standalone at [`binder/golden-minute-binder.html`](binder/golden-minute-binder.html)), [**Household Supply Planner**](https://jtpittman.github.io/stormlamp/prep/), [**Emergency Calculators**](https://jtpittman.github.io/stormlamp/calc/), and [**Hardware & Gear Guide**](https://jtpittman.github.io/stormlamp/gear/). Nothing leaves your device.

Stormlamp scales gracefully across whatever hardware and connectivity you have left:

> **Cloud AI** *(when internet works)* $\rightarrow$ **Local LLM** *(Ollama / LM Studio / llama.cpp / vLLM)* $\rightarrow$ **Offline Library + Exact Page Scans + Maps + Kiwix** *(any Pi 5 / mini-PC / laptop, `~73 MiB` RAM, no LLM)* $\rightarrow$ **0-Watt Printable Prep Cards** *(no power at all)*

> [!WARNING]
> **Life-Safety & AI Hallucination Notice:** *Every* AI model—from a 4B laptop model to a frontier cloud model—can misread tables or hallucinate dangerous medical, electrical, or food-safety instructions. Never treat AI prose as a standalone source of truth. Whenever Stormlamp searches your library, it attaches a deterministic **`Sources & Original Manual Pages`** drawer linking to the exact 200-DPI manual page scan (`/emergency/reader/<doc>/<page>`). Always verify dosages, units, pressures, and wiring directly on the original manual page—or set `LLM_MODE=navigator` / `LLM_MODE=none` to return verbatim manual pages with zero AI-generated prose.

---

## Screenshots

| Zero-CDN Offline Vector Maps (`/maps`) | Printable Emergency Cards (`/emergency/binder`) |
| :---: | :---: |
| ![Stormlamp Offline Vector Maps](docs/screenshots/offline-maps.png) | ![Stormlamp Printable Emergency Cards](docs/screenshots/binder-builder.png) |
| **Plain-HTTP Emergency Library (`:8081/emergency`)** | **Mobile-Safe Exact Page Reader (`/emergency/reader`)** |
| ![Stormlamp Emergency Library](docs/screenshots/emergency-portal.png) | ![Stormlamp Exact Manual Page Reader](docs/screenshots/page-reader.png) |
| **Household Supply Planner (`/emergency/prep`)** | **Drag-and-Drop Manual Upload (`/emergency/upload`)** |
| ![Stormlamp Household Supply Planner](docs/screenshots/supply-planner.png) | ![Stormlamp Drag-and-Drop Manual Upload](docs/screenshots/manual-upload.png) |

---

## Why Stormlamp Exists

During multi-day storms, earthquakes, wildfires, or telecom blackouts, cloud apps and CDNs fail right when households need exact answers—severe bleeding, infant choking, unexpected childbirth, pediatric `mg/kg` dosing tables, safe water chlorination, pressure-canning PSI/altitude tables, solar/battery `Voc` wiring limits, radio repeaters, and offline hospital routing.

1. **Zero-Watt Prep Cards $\rightarrow$ Unified Plain-HTTP `:8081` Library & Native Grounded AI Chat:**
   - **Modular Printable Prep Cards ([`binder/`](binder/golden-minute-binder.html) & `/emergency/binder`)**: 25 print-beforehand, zero-watt cards across 12 household modules (`Core Trauma`, `Home Shutoffs`, `Water/CO`, `Infant/Child`, `Child Fever & Pain Doses`, `Unexpected Birth`, `Chronic Meds`, `Apartment/High-Rise`, `Off-Grid Power/Radio`, `Climate/Fallout`, `Pets`, `5-Minute Evacuation`) with 1-click household presets, Full-Page vs. Half-Sheet print layouts, pure B&W / red-headlamp-safe borders, `FIRST:` action above `DO NOT:`, and Sharpie/browser pre-fill boxes.
   - **Plain-HTTP `:8081` (`/emergency`, `/emergency/plan`, `/emergency/prep`, `/emergency/calc`, `/maps`, `/kiwix/`)**: Zero-CDN portal that opens instantly on **any** household phone or tablet with no certificate warnings—even when no LLM is running—including Stay & Leave household plans, the Supply Planner, and 6 offline emergency calculators (EPA water chlorination, WHO ORS, weight-based dosing math, USDA pressure canning, LiFePO4 battery autonomy, and instant unit conversion).
   - **Page-Exact Mobile Reader (`/emergency/reader/<doc_id>/<page_num>`)**: Mobile browsers like iOS Safari often ignore `#page=N` on 400-page PDFs. Stormlamp's page reader opens directly to the exact 200-DPI `.webp` page scan + verbatim Markdown table with `← Prev` / `Next →` and `Ask AI` controls.
   - **Native Grounded AI Chat (`/emergency/chat`) & 1-Tap Household Profiles (`/emergency/admin`)**: Zero-CDN chat UI built directly into `tool-server` on `:8081` (with `:8084` redirecting to `:8081/emergency/chat`), server-synced SQLite chat history across devices, 1-tap household profiles (`Shared`, `Mom`, `Dad`, `Kids`) with no registration wall, phone photo upload with automatic VLM routing, deterministic `Sources & Original Manual Pages` drawers, and an optional passcode-gated `Settings & Admin` page (`/emergency/admin`).
2. **Table-Preserving PDFs + Browser Drag-and-Drop Upload (`/emergency/upload`):**
   - `stormlamp ingest` verifies SHA-256 digests, extracts verbatim Markdown pipe tables (`Docling` or coordinate-clustered `pdftohtml -xml`), and renders every page to a 200-DPI `.webp` scan.
   - Add your own generator, solar inverter, radio, or household PDFs/notes anytime via drag-and-drop at `/emergency/upload` — files automatically index in the background with live progress and can be removed anytime from `/emergency/upload` or `/emergency/manuals` (while curated reference manuals stay protected).
3. **Zero-CDN Offline Vector Maps (`/maps`):**
   - Vendored MapLibre GL JS + PMTiles + Protomaps v4 dark/light styles + local Unicode PBF fonts/sprites with HTTP `206` byte-range streaming, GPS locator, custom `$CORPUS_ROOT/maps/landmarks.json` pins, and a two-click distance / HF-VHF antenna azimuth / walking & cargo-bike ETA ruler.

---

## Operating Modes

Stormlamp has **no NVIDIA/CUDA container dependency** (`linux/amd64` + `linux/arm64` CPU containers) and never blocks your chosen model checkpoint with `403` refusals. Pick the mode that matches your hardware and trust preference in `.env`:

| Mode (`LLM_MODE`) | Hardware Needed | How It Works |
| :--- | :--- | :--- |
| **`none`** *(Offline Library Only)* | Any Raspberry Pi 5, `$150` N100 mini-PC, NAS, Mac, or old laptop (`~73 MiB` measured RSS across 3 containers with `compose.lite.yaml`) | Read-only 3-container stack serving `:8081`/`:8084` manuals, SQLite FTS5 BM25 + clinical-synonym + vector search, 200-DPI page scans, `/maps`, and `/kiwix/` with zero LLM. |
| **`navigator`** *(LLM Search Rewriter Only)* | Any 3B–8B local model or cloud API | Uses the LLM strictly to translate lay phrasing into manual index terms, then returns **only** verbatim manual excerpts, exact page scans, and checklists—zero AI-generated prose. |
| **`local`** *(100% Self-Hosted AI)* | Any Mac (`Ollama` / `LM Studio`) or Linux/Windows box (`Ollama`, `llama.cpp`, `vLLM`) | Unhandicapped multi-step `/v1` agent with live `<think>` reasoning, VLM image routing, and deterministic `Sources & Original Manual Pages` drawers. Stopping the LLM to save battery automatically falls back to offline search. |
| **`hybrid` / `cloud`** *(Online AI $\rightarrow$ Blackout Failover)* | Any tiny PC/Pi/Mac + OpenRouter or OpenAI API key (+ optional local `Ollama` fallback) | Uses cloud models grounded in curated public manuals & ZIMs while internet works (`ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS=false` keeps private household notes & landmarks off cloud servers by default). Fails over in `<=2.5s` to your local LLM (`hybrid`) or offline search (`cloud`) when internet drops. |

---

## Quickstart (Docker Is All You Need)

### Option A: One-Prompt Setup with an AI Coding Agent

Clone the repository, open **Claude Code, Codex, OpenCode, Cursor, or Antigravity** inside the directory, and paste:

> **`Read CUSTOMIZE_WITH_AI.md and onboard Stormlamp for my household.`**

The onboarding skill ([`CUSTOMIZE_WITH_AI.md`](CUSTOMIZE_WITH_AI.md)) interviews you on your region, household priorities, local hazards, and gear models, configures `.env`, slices your regional `.pmtiles` basemap, builds `$CORPUS_ROOT/maps/landmarks.json`, fetches official `%PDF-` device manuals, indexes everything, and starts the stack.

---

### Option B: 3-Command Docker Quickstart (`./stormlamp`)

You only need **Docker** installed (macOS, Windows WSL2, Linux, or NAS—no local Python, `uv`, or Poppler installation required; `./stormlamp` runs inside `stormlamp/tool-server:0.1.0` automatically when `.venv` is absent):

```bash
git clone https://github.com/jtpittman/stormlamp.git && cd stormlamp

# 1. Download verified manuals by disk budget:
#    --preset starter  (~150 MB download, ~1.3 GB on disk after step 2: printable binder + 22 clinical/survival PDFs)
#    --preset standard (~35 GB: starter + WikiMed, iFixit, survival & StackExchange ZIMs)
#    --preset full     (~150 GB: standard + full English Wikipedia & the optional ZIMs)
#    Maps aren't in any preset: cut out your own region (CUSTOMIZE_WITH_AI.md, section 3A).
#    Every preset also downloads the library search models (~1.3 GB; see "Library Search Models").
./stormlamp fetch --preset starter --trust-first-use

# 2. Build the table-preserving FTS5 + vector index & 200-DPI page scans.
#    The starter set took about 15 minutes on a 16-core desktop PC; a small board like a
#    Raspberry Pi will take longer. It prints progress as it goes. You can stop it and run it
#    again: finished manuals are skipped.
./stormlamp ingest

# 3. Auto-create .env (with random TOOL_SERVER_API_KEY) and start containers
./stormlamp up
```

#### Single-URL LLM Configuration (`.env`)

Edit `.env` to point `LLM_BASE_URL` at any OpenAI-compatible `/v1` endpoint:

- **macOS / Windows (`Ollama` or `LM Studio`):** Works out of the box (`LLM_MODE=local`, `LLM_BASE_URL=http://host.docker.internal:11434/v1`, or `:1234/v1` for LM Studio).
- **Linux with `127.0.0.1` Ollama / `llama.cpp`:** Set `LLM_BASE_URL=http://127.0.0.1:11434/v1` (`./stormlamp up` automatically enables `compose.linux-hostnet.yaml`).
- **No LLM (`~73 MiB` RAM Lite mode):** Run `./stormlamp up` once to create `.env`, set `LLM_MODE=none`, `EMBED_MODEL_NAME=hashed`, `RERANK_MODEL_NAME=none` in it before step 1 (so `fetch` skips the search models), then run the three steps (`./stormlamp up` automatically enables `compose.lite.yaml`).
- **OpenRouter / OpenAI + Local Blackout Failover:** Set `LLM_MODE=hybrid`, `LLM_BASE_URL=https://openrouter.ai/api/v1`, `OPENAI_API_KEY=sk-or-v1-...`, `OPENAI_MODEL=anthropic/claude-sonnet-4`, and optional `FALLBACK_LLM_BASE_URL=http://host.docker.internal:11434/v1`. Browser clients never receive your cloud `OPENAI_API_KEY`.

#### Library Search Models (`.env`)

Library search matches keywords and meaning ("baby not breathing" finds newborn resuscitation pages), then a reranker re-sorts the top results. `./stormlamp fetch` downloads both models from Hugging Face at a pinned commit and checks every file's SHA-256. Measured on a 16-core desktop PC with the starter set plus a household's own manuals (14,761 indexed sections) and the 54-case retrieval check:

| `EMBED_MODEL_NAME` + `RERANK_MODEL_NAME` | Download | Per search | RAM for search | 54-case check |
| :--- | :--- | :--- | :--- | :--- |
| `BAAI/bge-small-en-v1.5` + `BAAI/bge-reranker-base` (default) | 1.3 GB | 1.8 s | 2.0 GB | 52 |
| `BAAI/bge-base-en-v1.5` + `BAAI/bge-reranker-base` | 1.6 GB | 1.8 s | 2.3 GB | 53 |
| `BAAI/bge-small-en-v1.5` + `none` | 0.13 GB | 0.2 s | 0.6 GB | 50 |
| `hashed` + `none` (Raspberry Pi, Lite mode) | none | 0.1 s | 0.3 GB | 49 |

`fetch` also offers `BAAI/bge-large-en-v1.5` and `BAAI/bge-reranker-v2-m3`; they're slower and scored no higher. After changing `EMBED_MODEL_NAME`, run `./stormlamp ingest` again. If a model named in `.env` is missing, `ingest` and `search` stop and say what to run; the running app keeps serving the library and reports the problem at `/healthz` and in `./stormlamp doctor`.

#### Open Your Appliance

- **Plain-HTTP emergency library (any phone/tablet):** `http://127.0.0.1:8081/emergency` (or `http://<lan-ip>:8081/emergency`)
- **Household plan, stay plan, leave plan & gear guide:** `http://127.0.0.1:8081/emergency/plan`, `/emergency/stay`, `/emergency/leave` & `/emergency/gear`
- **Household supply planner & offline calculators:** `http://127.0.0.1:8081/emergency/prep` & `http://127.0.0.1:8081/emergency/calc`
- **Customize & print prep cards:** `http://127.0.0.1:8081/emergency/binder`
- **Offline vector maps & distance/azimuth ruler:** `http://127.0.0.1:8081/maps`
- **Kiwix illustrated ZIM encyclopedias:** `http://127.0.0.1:8081/kiwix/`
- **Drag-and-drop manual uploader (auto-indexes in background):** `http://127.0.0.1:8081/emergency/upload` (or `http://<lan-ip>:8081/emergency/upload`)
- **Grounded AI chat, household profiles & phone photo upload:** `http://127.0.0.1:8081/emergency/chat` (`:8084` also redirects here)
- **Profiles & appliance settings (optional `ADMIN_PASSCODE`):** `http://127.0.0.1:8081/emergency/admin`
- **Loopback health check:** `http://127.0.0.1:8083/healthz`

> **Keep Stormlamp on your own network.** It is built for a household LAN or its own Wi-Fi hotspot and serves plain HTTP only: no certificate a browser trusts can be issued for a box with no public name and no internet. The library, maps, and manual upload have **no login**, so never publish these ports on a public IP or forward them from your router. To reach it from outside, put your own authenticated reverse proxy or VPN (e.g. Tailscale) in front of the loopback port `:8083`.

#### Add Custom Manuals & Export Household Backups

```bash
# Add a local PDF/Markdown file or public URL via CLI:
./stormlamp add-doc ./solar-inverter-manual.pdf

# Back up or migrate all private household files (landmarks.json, custom_cards.toml, local_custom_pdfs):
./stormlamp bundle export ./my-household-pack.tar.gz
./stormlamp bundle import ./my-household-pack.tar.gz
```

#### Run the 54-Case Retrieval & Safety Evaluation Suite

```bash
# Offline retrieval, table & diagram check (no LLM required):
./stormlamp eval --mode retrieval

# Full end-to-end /v1 model answer, citation & latency check:
./stormlamp eval --mode e2e
```

---

## Turnkey Offline Wi-Fi Hotspot (Linux Hosts)

When home routers and cell towers are down, any Linux host with a Wi-Fi adapter and NetworkManager (`nmcli` — standard on Ubuntu, Debian, DGX Spark, and Raspberry Pi OS) can broadcast its own offline Wi-Fi network directly from the host (outside Docker):

```bash
# 1. Make sure BIND_IP=0.0.0.0 is set in .env and restart once so the hotspot IP is reachable
./stormlamp up

# 2. Start the offline Wi-Fi hotspot (prints SSID, passphrase, :8081/emergency URL & QR code)
./stormlamp hotspot up
# Optional: custom name/passphrase or open emergency Wi-Fi:
./stormlamp hotspot up --ssid "Household-Emergency" --password "your-passphrase"
./stormlamp hotspot up --open

# 3. Check status or stop and restore normal Wi-Fi
./stormlamp hotspot status
./stormlamp hotspot down
```

---

## How Stormlamp Compares

| Project | Best At | How Stormlamp Differs |
| :--- | :--- | :--- |
| **[Kiwix](https://kiwix.org/)** | Lightweight offline ZIM reader (Wikipedia, WikiMed, iFixit, StackExchange) | Stormlamp **includes Kiwix** and adds table-preserving PDF manuals with 200-DPI exact page scans, zero-CDN vector maps, 0-watt printable cards, supply planner/calculators, and optional grounded AI. |
| **[Internet-in-a-Box (IIAB)](https://internet-in-a-box.org/)** | Broad community & school offline servers (Kolibri, Moodle, Nextcloud, Kiwix, OSM) | Focused narrowly on **household acute-emergency triage**: printable 0-watt cards, instant plain-HTTP `:8081` clinical manuals + exact page scans, drag-and-drop personal gear manuals, and a `~73 MiB` Lite footprint. |
| **Local-LLM survival stacks** *(e.g. Project NOMAD)* | All-in-one bundled local AI + offline knowledge appliances | Completely decouples inference (**zero LLM required** in `none` mode, verbatim-only `navigator` mode, or any local/cloud `/v1` server with `<=2.5s` blackout failover) and anchors answers to verbatim 200-DPI manual page scans so you never have to trust AI prose alone. |

---

## Off-Grid LiFePO4 Power Conservation (Linux Hosts)

1. Open `/emergency/binder`, pick your household preset, pre-fill local emergency numbers and shutoffs, and print/laminate your cards (**0 watts**).
2. Copy [`systemd/avahi-stormlamp.service`](systemd/avahi-stormlamp.service) to `/etc/avahi/services/stormlamp.service` so `<hostname>.local` resolves over mDNS when router/ISP DNS fails.
3. During extended solar/battery outages, `sudo touch /run/stormlamp-battery-saver` and enable [`systemd/stormlamp-idle-suspend.timer`](systemd/stormlamp-idle-suspend.timer) to suspend the server after 20 minutes of inactivity, stretching a 1–2 kWh LiFePO4 pack across **1–2+ weeks**.

## License

Code in this repository is licensed under the [MIT License](LICENSE). Third-party redistribution notices for vendored zero-CDN map viewer assets (MapLibre GL JS, PMTiles, Protomaps basemaps/sprites, and Google Noto Sans PBF glyphs) are included in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Downloaded clinical, agency, and encyclopedia packs retain their respective upstream terms documented in [`SOURCES.md`](SOURCES.md).
