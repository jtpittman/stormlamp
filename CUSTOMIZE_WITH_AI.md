# Customize Stormlamp for Your Household (`CUSTOMIZE_WITH_AI.md`)

Out of the box, Stormlamp ships **universal clinical, obstetric, trauma, water/food safety, printable prep card, and encyclopedia packs** ([`manifest.toml`](manifest.toml) + [`binder/cards.toml`](binder/cards.toml)).

What makes an outage appliance genuinely indispensable in a real emergency is the **last 10% specific to your household and neighborhood**—all stored cleanly inside `$CORPUS_ROOT` (outside Git):

- **Regional street maps** (`$CORPUS_ROOT/maps/<region>.pmtiles`) to use alongside the built-in world overview.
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
3. **Library size.** Choose `starter`, `standard`, or `full` with `./stormlamp fetch --preset`. Every installation includes the world overview. [Add your own region](#maps) or [download individual reference packs](docs/offline-reference.md).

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

<a id="maps"></a>

### A. Choose offline maps

Open [Maps](http://127.0.0.1:8081/maps) on the host. The **World overview** shows countries, selected cities, major rivers, and lakes. On a phone, open **Directory** to jump to North America. The overview comes with the app, even on Lite. It has no streets or routing. If you add a regional map, Stormlamp opens it first. Use the map selector to switch back.

#### Add streets or more detail across North America

Choose an area large enough to cover your route, a detour, and your destination. Download it while you have internet. Protomaps [rotates world builds](https://docs.protomaps.com/basemaps/downloads). These commands look up the latest one and estimate the size before saving a file. Run them in Bash in the Stormlamp folder with Docker and curl. Set `MAPS` to the `maps` directory under your configured `CORPUS_ROOT` if you changed it.

```bash
MAPS="$PWD/stormlamp-data/corpus/maps"
mkdir -p "$MAPS"
BUILD="$(curl -fsSL https://build-metadata.protomaps.dev/builds.json | grep -o '[0-9]\{8\}\.pmtiles' | sort | tail -1)"
stormlamp_region() {
  [[ -n "$BUILD" ]] || { echo "No Protomaps build found. Check your connection." >&2; return 1; }
  docker run --rm --user "$(id -u):$(id -g)" -v "$MAPS:/maps" \
    protomaps/go-pmtiles extract "https://build.protomaps.com/$BUILD" "$@"
}

# Street detail for Denver. Replace the four limits with west, south, east, north.
stormlamp_region /maps/denver.pmtiles --bbox="-105.35,39.50,-104.60,40.05" --dry-run

# More detail across most of North America, without street-level zoom.
stormlamp_region /maps/north-america.pmtiles --bbox="-179,7,-50,84" --maxzoom=8 --dry-run
```

**Run the line you want again without `--dry-run`.** Keep `--maxzoom=8` on the continental map. On December 17, 2026, the estimates were 83 MB for Denver and 148 MB for the continental map. The latter includes mainland Alaska, Canada, Mexico, Central America, and the contiguous U.S. The box cuts off parts of Greenland and the Aleutians. See the [PMTiles extraction options](https://docs.protomaps.com/pmtiles/cli) for other areas and zoom levels.

Reload `/maps` and select the new file. Disconnect the host from the internet, keep your phone on the local network, and check the route at several zoom levels. Save or print directions before leaving the network. The ruler measures a straight line.

#### Get terrain, water, and route maps

Use the following sources while online. Save the files on the device you'll carry. Open PDFs in a PDF reader and GIS data in a mapping app such as QGIS. Stormlamp's map selector reads Protomaps vector `.pmtiles` files. It doesn't import these other formats or give turn-by-turn directions.

| What you need | What to save |
| --- | --- |
| Topographic maps, contours, and elevation | In [USGS National Map](https://www.usgs.gov/the-national-map-data-delivery), zoom to your U.S. route and download the US Topo sheets on both sides of any sheet boundary. For elevation data, choose a 3DEP digital elevation model. On a phone, [OsmAnd terrain maps](https://osmand.net/docs/user/plugins/topography/) include contour and hillshade options. |
| Rivers and watersheds | In the same National Map download tool, select hydrography for streams and rivers. Download [Watershed Boundary Dataset](https://www.usgs.gov/national-hydrography/watershed-boundary-dataset) files for the drainage areas. Save a PDF of the view you need from your GIS app. |
| Flood zones | Enter the address at the [FEMA Map Service Center](https://msc.fema.gov/portal/home). Choose **Print Map/FIRMette** for a PDF or download the full map panel. Keep the effective date and legend. These are mapped flood hazards. They don't show current flooding or road closures. [FEMA instructions](https://msc.fema.gov/msccontent/FEMA_How_to_Find_Your_FIRM_and_Make_a_FIRMette_03_2021.pdf) |
| Public land and hiking trails | Find the local office or recreation area in [BLM maps](https://www.blm.gov/maps) and [Forest Service maps](https://www.fs.usda.gov/visit/maps). Download the area's visitor or trail map and check local access restrictions before leaving. |
| Driving and walking directions | In [OsmAnd](https://osmand.net/docs/user/start-with/download-maps/), open **Menu → Maps & Resources** and download the standard maps for each region along the route. Try both car and walking [navigation](https://osmand.net/docs/user/navigation/) in airplane mode. [Organic Maps](https://organicmaps.app/) also offers offline routing. |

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
