# Stormlamp

[![CI](https://github.com/jtpittman/stormlamp/actions/workflows/ci.yml/badge.svg)](https://github.com/jtpittman/stormlamp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Plan how your household will manage if the power, water, or stores are out for days or weeks.** Decide what you’ll need at home, when you’ll leave, and where you’ll go. Print your plans while you have power.

[Start with your household](https://jtpittman.github.io/stormlamp/) · [Stay plan](https://jtpittman.github.io/stormlamp/stay/) · [Leave plan](https://jtpittman.github.io/stormlamp/leave/) · [Supply planner](https://jtpittman.github.io/stormlamp/prep/)

The planning tools run in your browser. Your answers stay in that browser on that device. Use the download link on the site to save an offline copy. Open it and check your printed plans before you need them.

You can also [print emergency cards](https://jtpittman.github.io/stormlamp/binder/), use the [calculators](https://jtpittman.github.io/stormlamp/calc/), and browse the [gear guide](https://jtpittman.github.io/stormlamp/gear/).

**Self-host Stormlamp** to share a searchable library of manuals, maps, and Kiwix encyclopedias over your home network. The library runs without internet or an AI model after setup. Chat is available in the AI modes. It doesn’t read your plans or Gear pages.

> [!WARNING]
> AI can misread a table or invent an answer. Check the original manual page before you act. When chat uses a manual, open **Sources & Original Manual Pages** to see the scan. Use `LLM_MODE=navigator` for verbatim excerpts or `LLM_MODE=none` for the library without AI.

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

## What you can use offline

- **Plans and supplies.** Open `/emergency/plan`. Choose your weather and household, fill out your Stay and Leave plans, and use `/emergency/prep` to estimate supplies. The Stay plan’s water example covers 14 days. Changing the example inputs leaves your written answers intact.
- **Manuals.** Search `/emergency` and open the original page scan to check a diagram or table. `./stormlamp ingest` keeps the PDFs and creates searchable text, tables, and page images. In a writable installation, add and manage your own files in [Add Manuals](http://127.0.0.1:8081/emergency/upload) and manage packs under Settings & Admin.
- **Maps.** Every installation includes a [world overview](CUSTOMIZE_WITH_AI.md#maps) under `/maps`. Choose **Directory → North America** to zoom in. [Add regional streets, local pins, and specialized maps](CUSTOMIZE_WITH_AI.md#maps) before going offline.
- **Encyclopedias.** Open `/kiwix/` to search downloaded archives. With the Post Disaster collection installed, you can also browse its PDFs by title. [Choose reference packs](docs/offline-reference.md) for gardening, repairs, power, or school.
- **Emergency cards.** Pick the cards that fit your household at `/emergency/binder`. Print full pages or half sheets. You can also open the [standalone binder](binder/golden-minute-binder.html) in a browser.
- **Chat.** The server includes its own chat page at `/emergency/chat`. Household profiles and chat history are stored on the server. In cloud modes, messages go to the configured provider.

---

## Operating Modes

Stormlamp runs CPU containers on `linux/amd64` and `linux/arm64`. Set `LLM_MODE` in `.env`. If you want AI, point `LLM_BASE_URL` at a separate OpenAI-compatible `/v1` server.

| Mode | What runs |
| --- | --- |
| `none` | Lite starts three services and mounts the library read-only. Search, plans, original page scans, maps, and Kiwix work without AI. Add files with the host CLI. |
| `navigator` | A model rewrites search terms. The answer contains library excerpts, scans, and checklists. |
| `local` | A local model answers questions. If it stops, chat falls back to library search by default. |
| `cloud` or `hybrid` | A cloud model answers while online. Set `FALLBACK_LLM_BASE_URL` for a local fallback. Otherwise Stormlamp can fall back to library search. Private manuals and map pins are excluded from cloud requests by default. |

In AI modes the launcher also enables internet access for web search and downloads. Set `AIRGAP_ONLY=true` to omit that connection. Use a local model endpoint if you want to keep inference offline too.

---

## Set up the library

### With a coding agent

Clone the repository and ask your agent to read [CUSTOMIZE_WITH_AI.md](CUSTOMIZE_WITH_AI.md) and onboard Stormlamp for your household. The guide covers the local corpus, map files, and equipment manuals.

### With Docker

Install Docker with Compose. On Windows, run these commands in WSL2. The launcher uses Docker when there’s no local Python environment.

```bash
git clone https://github.com/jtpittman/stormlamp.git
cd stormlamp
./stormlamp init
```

`init` creates `.env` with a local API key and prepares the data directories. It starts no services. Choose your mode **before you download**. The default is local AI with two search models. For Lite, change these three lines in `.env` to skip both model downloads.

```dotenv
LLM_MODE=none
EMBED_MODEL_NAME=hashed
RERANK_MODEL_NAME=none
```

Run these commands while you have internet access.

```bash
./stormlamp fetch --preset starter
./stormlamp ingest
./stormlamp doctor
./stormlamp up
```

The 40 starter manuals take about 163 MB to download and about 1.3 GB on disk after indexing. The default search models add about 1.3 GB. Stormlamp checks both against SHA-256 hashes in [the manifest](manifest.toml). If indexing stops, run `./stormlamp ingest` again. It skips finished manuals.

The starter library includes ten [water, sanitation, and hygiene guides](SOURCES.md#water-sanitation-and-hygiene-wash). They cover water advisories, flooded wells, water tanks, emergency toilets, sewage backups, and mold cleanup. To add just these guides to an existing installation, update Stormlamp and run

```bash
./stormlamp fetch --pack tier1_wash --skip-search-models
./stormlamp verify --pack tier1_wash --require-present
./stormlamp ingest --pack tier1_wash
```

The [food and household safety packs](SOURCES.md#food-and-household-safety) include refrigerator and freezer charts, guidance on flooded food and medicines, and a workbook for home medical devices. You can print the [household health guide](binder/household-health.pdf), [first aid guide](binder/household-first-aid.pdf), and [home hazards guide](binder/household-hazards.pdf) from this checkout.

To add both packs to an existing installation, update Stormlamp and run

```bash
./stormlamp fetch --pack tier1_food_outages --pack tier1_household_safety --skip-search-models
./stormlamp verify --pack tier1_food_outages --pack tier1_household_safety --require-present
./stormlamp ingest
```

The full ingest also refreshes older manuals whose page layouts changed. Keep your prescriptions, device manuals, and contacts in your own household records.

The `standard` preset adds ZIM archives and takes about 35 GB. The `full` preset includes illustrated English Wikipedia and all the [reference packs](docs/offline-reference.md). Allow about 150 GB or more as archives grow. Add `--trust-first-use` on the first download to record their hashes locally. Regional street maps are separate in every preset.

Open [your household plans](http://127.0.0.1:8081/emergency/plan) and [the library](http://127.0.0.1:8081/emergency) on the host. To use a phone on your home network, set `BIND_IP` to the host’s LAN address in `.env`, run `./stormlamp up` again, and use that address in place of `127.0.0.1`.

`./stormlamp doctor` fails if no manual sections are searchable. For an intentional cards-only installation, use `./stormlamp doctor --allow-empty`. This leaves checks for the configured models and host tools in place. `/healthz` reports `index_ready` separately from server availability.

#### Start at boot on Linux

Run `./stormlamp up` once to build and cache the images before enabling [the systemd unit](systemd/stormlamp.service). Adjust its `/opt/stormlamp` paths for your checkout. For a writable library, set `STORMLAMP_UID` and `STORMLAMP_GID` in `.env` to the non-root user and group that own the data. The service uses the same mode selection as the launcher and starts with `--no-build --pull never`. Run `./stormlamp up` again after updating the code while you have internet access.

#### Single-URL LLM Configuration (`.env`)

Edit `.env` to point `LLM_BASE_URL` at any OpenAI-compatible `/v1` endpoint:

- **macOS / Windows (`Ollama` or `LM Studio`):** Works out of the box (`LLM_MODE=local`, `LLM_BASE_URL=http://host.docker.internal:11434/v1`, or `:1234/v1` for LM Studio).
- **Linux with `127.0.0.1` Ollama / `llama.cpp`:** Set `LLM_BASE_URL=http://127.0.0.1:11434/v1` (`./stormlamp up` automatically enables `compose.linux-hostnet.yaml`).
- **OpenRouter / OpenAI + Local Blackout Failover:** Set `LLM_MODE=hybrid`, `LLM_BASE_URL=https://openrouter.ai/api/v1`, `OPENAI_API_KEY=sk-or-v1-...`, `OPENAI_MODEL=anthropic/claude-sonnet-4`, and optional `FALLBACK_LLM_BASE_URL=http://host.docker.internal:11434/v1`. Browser clients never receive your cloud `OPENAI_API_KEY`.

#### Library Search Models (`.env`)

The default search combines keywords with semantic matches and reorders the results with a second model. `./stormlamp fetch` checks each model file against the SHA-256 digest in the manifest. These earlier measurements used the starter set and private manuals on a 16-core desktop with 14,761 indexed sections. Scores refer to the 54-case suite at the time of measurement.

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

#### Check retrieval and answers

Both modes honor `--min-pass-rate` (default `0.85`). A failed hard gate fails the suite at any threshold. Retrieval runs the original question and its alternate wording. It checks the first matching card, the first manual page and passage when specified, and any required diagram on that page. A page-only case fails if a card also matches. The report lists answer-only cases under `skipped_case_ids`. They still run in `e2e` mode.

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
| **[Internet-in-a-Box (IIAB)](https://internet-in-a-box.org/)** | Broad community & school offline servers (Kolibri, Moodle, Nextcloud, Kiwix, OSM) | Households can print Stay and Leave plans, estimate supplies, and search their own manuals alongside reference books. |
| **Local-LLM survival stacks** *(e.g. Project NOMAD)* | All-in-one bundled local AI + offline knowledge appliances | Completely decouples inference (**zero LLM required** in `none` mode, verbatim-only `navigator` mode, or any local/cloud `/v1` server with `<=2.5s` blackout failover) and anchors answers to verbatim 200-DPI manual page scans so you never have to trust AI prose alone. |

---

## Off-Grid LiFePO4 Power Conservation (Linux Hosts)

1. Open `/emergency/binder`, pick your household preset, pre-fill local emergency numbers and shutoffs, and print/laminate your cards (**0 watts**).
2. Copy [`systemd/avahi-stormlamp.service`](systemd/avahi-stormlamp.service) to `/etc/avahi/services/stormlamp.service` so `<hostname>.local` resolves over mDNS when router/ISP DNS fails.
3. During extended solar/battery outages, `sudo touch /run/stormlamp-battery-saver` and enable [`systemd/stormlamp-idle-suspend.timer`](systemd/stormlamp-idle-suspend.timer) to suspend the server after 20 minutes of inactivity, stretching a 1–2 kWh LiFePO4 pack across **1–2+ weeks**.

## License

Code in this repository is licensed under the [MIT License](LICENSE). Third-party redistribution notices for vendored zero-CDN map viewer assets (MapLibre GL JS, PMTiles, Protomaps basemaps/sprites, and Google Noto Sans PBF glyphs) are included in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Downloaded clinical, agency, and encyclopedia packs retain their respective upstream terms documented in [`SOURCES.md`](SOURCES.md).
