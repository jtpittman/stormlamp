# Customize Stormlamp for Your Household (`CUSTOMIZE_WITH_AI.md`)

Out of the box, Stormlamp ships **universal clinical, obstetric, trauma, water/food safety, printable prep card, and encyclopedia packs** ([`manifest.toml`](manifest.toml) + [`binder/cards.toml`](binder/cards.toml)).

What makes an outage appliance genuinely indispensable in a real emergency is the **last 10% specific to your household and neighborhood**—all stored cleanly inside `$CORPUS_ROOT` (outside Git):

- **Your exact regional vector basemap** (`$CORPUS_ROOT/maps/<region>.pmtiles`) so street-level maps load in 0 ms with zero internet or CDN.
- **Your local emergency directory** (`$CORPUS_ROOT/maps/landmarks.json`): nearest Level 1/2 Trauma Centers, 24/7 Labor & Delivery / NICU hospitals, 24/7 emergency vets, wildfire/flood refuges, and local VHF/UHF/GMRS radio repeaters with exact PL/DCS tones.
- **Your exact equipment manuals** (`$CORPUS_ROOT/pdfs/local_custom_pdfs/`): solar generators & inverters (max solar `Voc` & parallel/series wiring rules!), LiFePO4 batteries, water filters, radios, vehicles, and household medical/pet guides—parsed with full tables, 200-DPI page scans, and exact `/emergency/reader/<doc>/<page>` links.
- **Optional custom printable prep cards** (`$CORPUS_ROOT/binder/custom_cards.toml`): household-specific shutoff or equipment cards merged automatically into `/emergency/binder` without touching tracked files.

> **Cloud Privacy Boundary (`ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS=false` by default):**
> If you choose `LLM_MODE=cloud` or `hybrid`, Stormlamp grounds cloud answers using curated public manuals (MSF, WHO, USDA, FEMA) and Kiwix ZIMs while **withholding** your private `$CORPUS_ROOT/pdfs/local_custom_pdfs/` documents and `$CORPUS_ROOT/maps/landmarks.json` coordinates from cloud providers unless you explicitly opt in with `ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS=true` in `.env`. Local LLMs (`LLM_MODE=local`, `navigator`, and `hybrid` fallback) and local `/emergency` + `/maps` portals always have full access.

---

## 1. Zero-LLM Customization (Built Right In)

You do **not** need an AI agent to customize Stormlamp:

1. **Printable 0-Watt Prep Cards (`/emergency/binder`):** Click one or more household presets to add their cards (`Family w/ Infant & Kids`, `Expecting / Birth`, `Apartment / High-Rise`, `Rural / Off-Grid Power`, `Household w/ Pets`; `Reset to Default Core` starts over), toggle individual modules or cards, pre-fill your address/shutoffs/hospital numbers directly in the browser, choose **Full-Page** or **Compact** (2 cards per landscape sheet, smaller text), and print.
2. **Drag-and-Drop Manual Upload (`/emergency/upload`):** Open `http://127.0.0.1:8083/emergency/upload` (or `http://127.0.0.1:8084/emergency/upload`) and drop any `.pdf`, `.md`, or `.txt` manual from your computer or phone.
3. **Disk-Budget Presets (`./stormlamp fetch --preset {starter,standard,full}`):** Pick `starter` (`~1 GB`), `standard` (`~35 GB`), or `full` (`~150 GB`) with only Docker installed. No preset includes maps; section 3A below cuts out your region.

---

## 2. One-Prompt Deep Setup with Any AI Coding Agent

Clone this repo, open **Claude Code, Codex, OpenCode, Cursor, or Antigravity** in the repo root, and paste:

```text
Read CUSTOMIZE_WITH_AI.md and .agents/skills/stormlamp-onboard/SKILL.md, check my machine, and interview me to set up and customize Stormlamp for my household.
```

The agent will:
1. Check your OS, free disk space, RAM, Docker setup, and any running local LLM (`Ollama`, `LM Studio`, `llama.cpp`, `vLLM`) to configure `.env` (`LLM_MODE=none`, `navigator`, `local`, `cloud`, or `hybrid` + single `LLM_BASE_URL`).
2. Interview you briefly about your **region(s)**, **household clinical/pet priorities**, **local natural hazards**, and **exact gear model numbers**.
3. Slice your regional `.pmtiles` vector map and write a verified `$CORPUS_ROOT/maps/landmarks.json`.
4. Download official `%PDF-` manuals (verifying `%PDF-` headers), author tailored `.md` field guides into `$CORPUS_ROOT/pdfs/local_custom_pdfs/`, and optionally add custom household cards to `$CORPUS_ROOT/binder/custom_cards.toml`.
5. Run `./stormlamp ingest`, launch `./stormlamp up`, and verify `http://127.0.0.1:8083/healthz`, `/emergency/binder`, `/maps`, and retrieval evals.

---

## 3. Manual Customization Reference

### A. Slice a Regional Offline Vector Map (`.pmtiles`)

Extract any city, state, or evacuation corridor into `$CORPUS_ROOT/maps/` with the [`go-pmtiles`](https://docs.protomaps.com/pmtiles/cli) tool. Protomaps publishes a new world map most days and removes older ones, so look up the newest build first. You need only Docker:

```bash
# Run from the Stormlamp folder. Bounding box format: --bbox=WEST_LON,SOUTH_LAT,EAST_LON,NORTH_LAT
BUILD="$(curl -fsSL https://build-metadata.protomaps.dev/builds.json | grep -o '[0-9]\{8\}\.pmtiles' | sort | tail -1)"
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD/stormlamp-data/corpus/maps:/maps" \
  protomaps/go-pmtiles extract "https://build.protomaps.com/$BUILD" \
  /maps/regional-metro.pmtiles \
  --bbox="-105.35,39.50,-104.60,40.05"
```

The Denver box above downloads 83 MB in about 10 seconds on a fast connection. All of Colorado is about 520 MB and all of California about 1.5 GB; add `--dry-run` to see the size before downloading. If you have the `pmtiles` binary installed ([releases](https://github.com/protomaps/go-pmtiles/releases)), replace the `docker run … protomaps/go-pmtiles` part with `pmtiles` and write to `./stormlamp-data/corpus/maps/regional-metro.pmtiles`.

Drop one or more `.pmtiles` files into `$CORPUS_ROOT/maps/`; Stormlamp discovers them automatically and serves byte-range tiles at `/maps` with zero container restart.

### B. Configure Regional Landmarks & Quick-Jumps (`maps/landmarks.json`)

Copy [`examples/landmarks.example.json`](examples/landmarks.example.json) to `$CORPUS_ROOT/maps/landmarks.json` and edit your local hospitals, vets, refuges, and repeaters. Changes are picked up automatically (`mtime`-cached) on the next page reload or `lookup_offline_map` tool call.

### C. Add Custom Equipment Manuals & Guides (`pdfs/local_custom_pdfs/`)

```bash
# Download & index a PDF URL (validates %PDF- magic header automatically):
./stormlamp add-doc https://example.com/inverter-user-manual.pdf

# Or index a local PDF or Markdown guide:
./stormlamp add-doc ~/Downloads/radio-repeater-plan.md
```

---

## 4. Backing Up or Sharing Your Household Pack (`./stormlamp bundle`)

Export all private household files (`maps/landmarks.json`, `binder/custom_cards.toml`, and `pdfs/local_custom_pdfs/*`) into a single portable archive for encrypted backup or restoring onto a second cabin/vehicle mini-PC:

```bash
./stormlamp bundle export ./household-backup.tar.gz
./stormlamp bundle import ./household-backup.tar.gz
```
