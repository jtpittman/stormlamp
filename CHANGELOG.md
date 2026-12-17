# Stormlamp release notes

## v0.2.0 (unreleased)

### Household planning

- Fill out a Stay plan and Leave plan, estimate supplies, and print the answers. Download the planning tools for offline use.
- Changes to weather and household counts carry between Home, Stay, Leave, and the Supply Planner in the same browser. The 14-day water example uses the planner’s calculation. Existing answers still print after a household changes its travel plans.
- The printable binder remembers card choices, page size, and filled-in details. The calculators include a way to estimate battery use across several devices.

### Library and chat

- Every installation includes a world overview at `/maps`. Existing regional maps still open first. [Add a North America map, streets, or terrain](CUSTOMIZE_WITH_AI.md#maps).
- Search titles of PDFs inside installed Zimgit collections in the library or encyclopedia. Open **Browse 107 PDFs** in the May 2024 Post Disaster collection to see the list.
- [Download Gardenology, Energypedia, or Vikidia](docs/offline-reference.md) individually or with `full`. Together they add about 990 MB. The `starter` and `standard` downloads are unchanged.
- The starter library now includes ten water, sanitation, and hygiene guides. Search for water advisories, flooded wells, emergency toilets, sewer backups, or mold cleanup. [Existing installations can add just this pack](README.md#set-up-the-library).
- Search the starter library for refrigerator and freezer charts, flood damage, emergency refills, dialysis, and backup power for medical devices. The [two new packs](SOURCES.md#food-and-household-safety) also cover flooded roads, earthquakes, tornadoes, and frozen pipes.
- Search shows water warnings before treatment instructions and opens the USDA snap bean tables for green beans. The printed water card and Stay plan now explain how to store bagged waste until local collection.
- Install the starter library with `./stormlamp fetch --preset starter`. Stormlamp checks all 39 PDFs against the SHA-256 hashes in the manifest. If a publisher changes a file, the download stops and keeps the old copy.
- Search now distinguishes questions about recognizing dehydration from questions about mixing rehydration salts. A question about an unidentified pill keeps the symptoms you typed without adding a drug name to the search.
- Search manuals and encyclopedias, jump to a scanned page on a phone, and manage personal manuals and content packs from the browser on a writable installation.
- Stormlamp serves its own chat page at `/emergency/chat`. Profiles, conversation history, Fast and Deep modes, and instant card previews replace the separate Open WebUI service. Household plans and Gear pages stay out of chat retrieval.
- Library search and instant chat previews now give the same first card for the tested newborn and infant queries. Both show the card’s existing “Use when” text. Offline answers and the text supplied to the model include it too.

### Upgrading a self-hosted installation

1. Keep your existing `.env` and data directories. Review [the setup instructions](README.md#set-up-the-library) before downloading models. New installations can run `./stormlamp init` to prepare the directories and a private `.env` without starting containers.
2. Run `./stormlamp fetch --preset starter --update` to check your manuals and fetch the configured search models. Then run `./stormlamp ingest` to refresh the index, including the corrected title of the WHO COVID-19 home care guide. For Lite, set `LLM_MODE=none`, `EMBED_MODEL_NAME=hashed`, and `RERANK_MODEL_NAME=none` before downloading. Regional maps are a [separate download](CUSTOMIZE_WITH_AI.md).
3. Run `./stormlamp doctor`. It now returns a failure when there are no searchable manual sections. Use `--allow-empty` for a cards-only setup. Both evaluation modes honor `--min-pass-rate`.
4. Run `./stormlamp up` while online. If you use systemd, update [the unit](systemd/stormlamp.service) and its paths. It uses the launcher’s Compose settings and requires the images to be cached at boot.
