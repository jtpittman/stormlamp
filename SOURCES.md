# SOURCES.md — Corpus Provenance, Clinical Scope & Licensing

`Stormlamp` separates **authoritative procedural protocols (Tier 0 & Tier 1)** from **encyclopedic & community archives (Tier 2)**. Encyclopedia dumps explain pathophysiology, whereas emergency childbirth, shoulder dystocia, neonatal resuscitation, prolonged tourniquet management, pediatric `mg/kg` drug dosing, and low-acid pressure canning require verbatim tables and anatomical line drawings from primary clinical/agency manuals.

> [!IMPORTANT]
> **Redistribution vs. Personal Local Storage:**
> Several Tier 1 clinical manuals (MSF Medical Guidelines, Hesperian Health Guides, AAP/WHO Helping Babies Breathe, WHO IMPAC) are published free of charge for personal/humanitarian download and offline clinical reference under non-commercial terms. Do **not** mirror or redistribute downloaded PDFs commercially; keep `CORPUS_ROOT` (`/data/stormlamp-corpus`) outside Git.

---

## Tier 0: Zero-Watt Printable "Golden Minute" Action Binder (`binder/`)

| Card ID | Title | Primary Clinical Basis | Why Zero-Watt First |
| :--- | :--- | :--- | :--- |
| `ob-normal-delivery` | Uncomplicated Emergency Childbirth & 3rd Stage | MSF EONC, Hesperian *A Book for Midwives* | Immediate crowning leaves zero time to boot a server. |
| `ob-shoulder-dystocia` | Shoulder Dystocia ("Turtle Sign") | MSF EONC Ch. 7, WHO IMPAC | Enforces **McRoberts + Suprapubic Pressure** and forbids **Fundal Pressure**. |
| `ob-pph` | Postpartum Hemorrhage (PPH) | MSF EONC Ch. 8 | Uterine massage, bladder emptying, uterotonics, bimanual compression. |
| `ob-newborn-hbb` | Newborn Not Breathing (`<= 60s` Golden Minute) | AAP / WHO *Helping Babies Breathe (2nd Ed.)* | Bag-mask room-air ventilation at 40–60 breaths/min within 60 seconds. |
| `ob-cord-breech` | Umbilical Cord Prolapse & Breech Delivery | MSF EONC Ch. 6–7, US DoD SOF Medical Handbook | Knee-chest cord decompression; hands-off breech until scapulae. |
| `trauma-hemorrhage-pcc` | CoTCCC Tourniquet & JTS >2h Prolonged Casualty Care | CoTCCC / JTS PCC CPG ID: 91 | Immediate limb tourniquet; 2–6h conversion window; **never release >6h**. |
| `grid-hazards-water-peds` | Downed Power Lines, CO, Water Chlorination & WHO ORS | CDC, EPA, FEMA, WHO Pocket Pediatrics | `>=35 ft` downed wire rule, `>=20 ft` generator CO rule, exact 6 tsp sugar + 1/2 tsp salt / 1L ORS. |
| `offgrid-power-wol` | Blackout Battery Conservation & On-Demand Server Wake | Stormlamp operational runbook | Stretches 1–2 kWh LiFePO4 battery across 1–2+ weeks via on-demand wake + `:8081` fallback. |

---

The printable cards cite the following guidance. The links open the publishers' sites. Print the cards before an outage.

| Card | References |
| --- | --- |
| B1, drinking water and sanitation | [CDC water notices](https://www.cdc.gov/water-emergency/about/drinking-water-advisories-an-overview.html), [CDC emergency water](https://www.cdc.gov/water-emergency/about/index.html), [EPA disinfection table](https://www.epa.gov/ground-water-and-drinking-water/emergency-disinfection-drinking-water), and [RDPO emergency toilets](https://rdpo.net/emergency-toilet) |
| C0, household contacts | [American Red Cross family plan](https://www.redcross.org/get-help/how-to-prepare-for-emergencies/make-a-plan.html) |
| H1 and O1, gas leaks and generator exhaust | [PHMSA gas leaks](https://www.phmsa.dot.gov/safety-awareness/pipeline/pipeline-leak-recognition-and-what-do) and [CPSC generator hazards](https://www.cpsc.gov/s3fs-public/5123_SafetyAlert_PortableGenerators_102021_0.pdf) |
| H2, electrical hazards | ESFI on [downed lines](https://www.esfi.org/downed-power-lines/) and [lines touching a vehicle](https://www.esfi.org/overhead-power-line-car-crash/) |
| K2, chemical releases | [CDC shelter instructions](https://www.cdc.gov/chemical-emergencies/response/shelter-in-place.html) |
| P1, pets | [AVMA first aid](https://ebusiness.avma.org/files/productdownloads/LR_COM_ClientBroch_FirstAid_010816.pdf) |

B1 uses the EPA's 5,000-foot threshold for longer boiling. CDC uses 6,500 feet. For bleach, B1 gives the EPA's specific row for 8.25% and uses CDC's table for other strengths from 5% through 9%. Follow the product's drinking water directions when provided.

Search also checks for [bleach mixed with other cleaners](https://doh.wa.gov/community-and-environment/contaminants/bleach-mixing-dangers) and displays the [CDC guidance for getting away from fumes](https://www.cdc.gov/chemical-emergencies/chemical-fact-sheets/chlorine.html) before the cleanup manual.

## Tier 1: Layout-Aware Hybrid RAG + Full PDFs & 200-DPI Page WebPs

| Pack ID | Document ID | Publisher & Title | License / Terms | Key Safety Content Preserved |
| :--- | :--- | :--- | :--- | :--- |
| `tier1_obstetrics_midwifery` | `msf-eonc` | Médecins Sans Frontières — *Essential Obstetric and Newborn Care* | Free personal/humanitarian download | Obstetric maneuvers, PPH algorithms, eclampsia `MgSO4` tables, maternal sepsis. |
| `tier1_obstetrics_midwifery` | `hesperian-midwives` | Hesperian Health Guides — *A Book for Midwives* | Hesperian Open Copyright (Non-Commercial) | Step-by-step anatomical hand-position drawings for lay/austere attendants. |
| `tier1_obstetrics_midwifery` | `hesperian-wwhnd` | Hesperian Health Guides — *Where Women Have No Doctor* | Hesperian Open Copyright (Non-Commercial) | Pregnancy danger signs, postpartum care, mastitis/infection management. |
| `tier1_obstetrics_midwifery` | `dod-sof-medical-obgyn` | US DoD — *Special Operations Forces Medical Handbook* | US Gov Public Domain | Written specifically for isolated medical personnel unable to evacuate patients (emergency OB/GYN, neonatal, trauma). |
| `tier1_obstetrics_midwifery` | `who-impac-pregnancy` | WHO — *Managing Complications in Pregnancy and Childbirth (2nd Ed.)* | CC BY-NC-SA 3.0 IGO | Comprehensive hospital-level emergency obstetric management tables. |
| `tier1_prolonged_casualty_trauma` | `jts-pcc-cpg-91` | US DoD Joint Trauma System — *Prolonged Casualty Care (CPG ID: 91)* | US Gov Public Domain | Care beyond hour 2 when EMS will not come: airway, shock, nursing, tourniquet conversion. |
| `tier1_prolonged_casualty_trauma` | `jts-burn-care` | US DoD JTS — *Burn Care CPG* | US Gov Public Domain | Rule of Tens & oral burn resuscitation without infusion pumps. |
| `tier1_prolonged_casualty_trauma` | `jts-crush-syndrome` | US DoD JTS — *Crush Syndrome PFC CPG* | US Gov Public Domain | Pre-extrication fluid loading & fatal hyperkalemia prevention before lifting rubble. |
| `tier1_prolonged_casualty_trauma` | `jts-austere-resuscitative` | US DoD JTS — *Austere Resuscitative and Surgical Care CPG* | US Gov Public Domain | Resource-constrained wound, infection, and damage-control protocols. |
| `tier1_clinical_pharmacology_peds_dental` | `msf-clinical-guidelines` | MSF — *Clinical Guidelines: Diagnosis and Treatment Manual* | Free personal/humanitarian download | Syndrome-based outpatient/inpatient clinical protocols & antibiotic choices. |
| `tier1_clinical_pharmacology_peds_dental` | `msf-essential-drugs` | MSF — *Essential Drugs* | Free personal/humanitarian download | Multi-column adult & pediatric `mg/kg` dosing, reconstitution, contraindications. |
| `tier1_clinical_pharmacology_peds_dental` | `who-pocket-pediatrics` | WHO — *Pocket Book of Hospital Care for Children (2nd Ed.)* | CC BY-NC-SA 3.0 IGO | Weight-band pediatric drug tables, severe dehydration Plan C, pneumonia/croup/meningitis. |
| `tier1_clinical_pharmacology_peds_dental` | `hesperian-wtind` | Hesperian — *Where There Is No Doctor* | Hesperian Open Copyright (Non-Commercial) | Foundational austere primary care, wound care, ORS, sanitation. |
| `tier1_clinical_pharmacology_peds_dental` | `hesperian-dentist` | Hesperian — *Where There Is No Dentist* | Hesperian Open Copyright (Non-Commercial) | Avulsed teeth, temporary fillings, abscess drainage, extraction red flags. |
| `tier1_clinical_pharmacology_peds_dental` | `usphs-ships-medicine-chest` | USPHS — *The Ship's Medicine Chest and Medical Aid at Sea* | US Gov Public Domain | Isolated non-hospital trauma, orthopedic splinting, and acute illness care. |
| `tier1_water_food_canning_comms` | `usda-home-canning-539` | USDA — *Complete Guide to Home Canning (Bull. 539)* | US Gov Public Domain | Exact dial-gauge & weighted-gauge PSI/altitude/minute tables preventing *C. botulinum*. |
| `tier1_water_food_canning_comms` | `fema-food-water-emergency` | FEMA — *Food and Water in an Emergency* (1994) | US Gov Public Domain | Household water and food storage. See the newer FoodSafety.gov charts for outage times. |
| `tier1_water_food_canning_comms` | `epa-emergency-water` | US EPA — *Emergency Disinfection of Drinking Water* | US Gov Public Domain | `5%–6%` vs `8.25%` sodium hypochlorite bleach drop tables & boiling altitudes. |
| `tier1_water_food_canning_comms` | `dhs-nifog` | DHS CISA — *National Interoperability Field Operations Guide* | US Gov Public Domain | Nationwide VHF/UHF/HF emergency interoperability channels & CTCSS tones. |

> [!NOTE]
> **Optional Manual Browser Download (`aap-who-hbb-2e`):** AAP's *Helping Babies Breathe (2nd Ed.)* PDF on `aap.org` is gated behind a Cloudflare browser challenge and is intentionally excluded from automated `stormlamp fetch`. Stormlamp's built-in 0-watt `OB2` Golden Minute card plus `msf-eonc` and `who-impac-pregnancy` already cover 60-second newborn resuscitation; if you also want the illustrated AAP provider guide offline, download it directly in a browser from AAP and drop it into `$CORPUS_ROOT/pdfs/local_custom_pdfs/`, then run `./stormlamp ingest`.

---

### Water, sanitation, and hygiene (WASH)

The starter pack `tier1_wash` downloads ten PDFs (8.7 MB, 30 pages) from the links below. The [CDC emergency WASH directory](https://www.cdc.gov/water-emergency/php/training/index.html) also lists courses and planning material for water utilities and hospitals. The pack focuses on tasks households can do during an outage or after a flood.

| Document ID | PDF | Source or terms | Coverage |
| :--- | :--- | :--- | :--- |
| `cdc-make-water-safe` | [CDC Make Water Safe During an Emergency](https://www.cdc.gov/water-emergency/media/pdfs/make-water-safe-during-emergency-p.pdf) | CDC | Boiling, filters, disinfection, and chemical contamination. |
| `cdc-use-safe-water` | [CDC Use Safe Water During an Emergency](https://www.cdc.gov/water-emergency/media/pdfs/334749-B_UseSafeWater-OnePager-508.pdf) | CDC | Water advisories, feeding infants, and personal hygiene. |
| `vce-drinking-water-advisories` | [Virginia Cooperative Extension Drinking Water Advisories](https://www.pubs.ext.vt.edu/content/dam/pubs_ext_vt_edu/BSE/bse-388/BSE-388.pdf) | Virginia Cooperative Extension | Boil water, do not drink, and do not use notices. |
| `epa-flooded-wells` | [EPA What to Do After the Flood: Private Wells](https://www.epa.gov/sites/default/files/2015-05/documents/epa816f05021.pdf) | EPA | Well inspection, disinfection, and water testing. |
| `cdc-cisterns-after-floods` | [CDC Cleaning and Disinfecting Water Cisterns After Floods and Heavy Rains](https://www.cdc.gov/water-emergency/media/pdfs/cistern-factsheet-eng-H.pdf) | CDC | Rain catchments, cisterns, and plumbing. |
| `who-water-storage-tanks` | [WHO Cleaning and Disinfecting Water Storage Tanks and Tankers](https://cdn.who.int/media/docs/default-source/wash-documents/who-tn-03-cleaning-and-disinfecting-water-storage-tanks-and-tankers.pdf) | © WHO 2013, all rights reserved | Tank cleaning, disinfection, testing, and wastewater disposal. |
| `rdpo-emergency-toilets` | [RDPO Emergency Toilet Guidebook](https://www.neighborsready.org/uploads/1/4/2/8/142830157/emergency_toilet_guidebook.pdf) | RDPO, noncommercial with attribution | Twin buckets, waste storage, and septic systems. |
| `cdc-prevent-diarrhea` | [CDC Preventing Diarrhea After a Disaster](https://www.cdc.gov/natural-disasters/media/pdfs/2024/08/preventing-diarrheal-illness-after-disaster-english-H.pdf) | CDC | Handwashing, sanitation, and safe food and water. |
| `indiana-sewer-backups` | [Indiana Department of Health Cleaning Up After Residential Sanitary Sewer Backups](https://www.in.gov/health/eph/files/FloodSewageCleanup.pdf) | Indiana Department of Health | Sewage cleanup and which household materials to discard. |
| `cdc-mold-cleanup` | [CDC Homeowner’s and Renter’s Guide to Mold Cleanup After Disasters](https://www.cdc.gov/mold/pdfs/Homeowners_and_Renters_Guide.pdf) | Hurricane Sandy Rebuilding Task Force, hosted by CDC | Flood cleanup, protective equipment, and when to get help. |

Neighbors Ready hosts the copy of the guidebook linked above. The [Emergency Toilet Project](https://rdpo.net/emergency-toilet) permits noncommercial use with the following credit.

> Regional Disaster Preparedness Organization of the Portland Metropolitan Region, with funding from the U.S. Department of Homeland Security/Urban Areas Security Initiative (UASI) grant program.

For a new edition, compare each page with its extracted text before updating the hash. The `page_layout` settings in [the manifest](manifest.toml) tell the default parser how to read pages that change column layout. On the CDC cistern sheet, the table below the two columns must keep all five cells in each row. The WHO tank guide keeps the formulas in Box 3.1 in the scan because the text extractor separates a fraction from its denominator.

---

### Food and household safety

Two starter packs add eight PDFs (6.7 MB, 51 pages). The U.S. agency publications download from government sites. The three Stormlamp guides ship with this project under its license. All three have printable space for local information and link to their sources on each page.

| Pack | Publication | What to open |
| --- | --- | --- |
| `tier1_food_outages` | [FoodSafety.gov charts, 2024 copy hosted by Porter County, Indiana](https://www.in.gov/localhealth/portercounty/files/Food-Safety-During-Power-Outage-_-FoodSafety.gov.pdf) | Refrigerator on pp. 1–6 and freezer on pp. 6–8. Compare new editions with the [publisher's charts](https://www.foodsafety.gov/food-safety-charts/food-safety-during-power-outage). |
| | [FDA food and water safety during outages and floods](https://www.fda.gov/media/72124/download) | Flooded packages and damaged cans on pp. 3–4 |
| | [CPSC portable generator hazards](https://www.cpsc.gov/s3fs-public/5123_SafetyAlert_PortableGenerators_102021_0.pdf) | Placement and exhaust on p. 1 |
| `tier1_household_safety` | [Stormlamp household health](binder/household-health.pdf) | U.S. prescription access, medicine damage, insulin storage, dialysis, and home oxygen on pp. 1–5. Respiratory illness and flood wounds on pp. 6–7. |
| | [Medicare disaster coverage, May 2026](https://www.medicare.gov/publications/11377-getting-care-and-drugs-in-a-disaster-or-emergency.pdf) | Medicare rules for refills on pp. 1–2 and dialysis on p. 3 |
| | [FDA home use devices and power outages](https://www.fda.gov/media/80782/download) | Equipment and supplier workbook with backup power on p. 9 |
| | [Stormlamp first aid](binder/household-first-aid.pdf) | Crush injury on p. 1 ([ANZCOR 9.1.7](https://www.anzcor.org/assets/generated-anzcor-guideline-pdfs/guideline-9-1-7-first-aid-management-of-crush-injury-260.pdf?v=1790669234)). Open chest wounds and U.S. and Canadian snakebites on pp. 2–3 ([American Heart Association and American Red Cross](https://cpr.heart.org/en/resuscitation-science/2024-first-aid-guidelines)). |
| | [Stormlamp home hazards](binder/household-hazards.pdf) | Flooded roads on p. 1, earthquakes on p. 2, tornadoes on p. 3, and frozen pipes on p. 4 |

The household health guide preserves the [FDA's exceptions for lifesaving medicines](https://www.fda.gov/drugs/emergency-preparedness-drugs/safe-drug-use-after-natural-disaster). The two insulin examples are for pens already in use. Check the exact label for your product. Keep personal labels and equipment instructions outside Git.

During Hurricane Florence in North Carolina in 2018, 58 of 185 hurricane-related emergency department visits during the storm involved medication refills. [CDC investigation](https://www.cdc.gov/mmwr/volumes/68/wr/mm6828a3.htm). During the 2003 blackout, one Manhattan emergency department recorded 23 visits for home device failure among 255 patients in the first 24 hours studied. [Hospital study](https://virtualcare.weill.cornell.edu/research/publications/emergency-department-visits-home-medical-device-failure-during-2003-north-america-blackout).

To regenerate the two local PDFs, run `uv run --extra dev python scripts/build_household_guide.py`. Review the pages and links, then update the hashes in [the manifest](manifest.toml). Check the destinations in [household search](src/stormlamp/household_search.py) and run the [retrieval cases](evals/emergency_cases.toml) against the indexed editions.

When the manifest specifies a page layout, Stormlamp uses Poppler XML for that PDF even if Docling was selected. The chart's `table_rows` boundaries keep wrapped food names together with their decisions. When text extraction would split a table or mix up headings, search points to the scan. Check USDA p. 118, WHO Pocket Book p. 152, and MSF Clinical Guidelines p. 228 when changing editions. The original PDFs and page images remain intact.

## Tier 2: Bulk `.ZIM` Archives (`kiwix-serve` + Direct `python-libzim` Xapian Search)

Queried natively via Xapian full-text/title search in `python-libzim` and served with full images via `kiwix-serve` (never dumped into vector DBs). Retrieved passages are tagged `trust="community_zim"` inside `<retrieved_reference>` wrappers so Tier 1 clinical guidelines always take precedence on medical/dosing conflicts.

* **`tier2_zim_wikimed`**: `mdwiki_en_all_maxi` (CC BY-SA 4.0, ~2.1 GB)
* **`tier2_zim_survival_collections`**: `zimgit-medicine`, `zimgit-post-disaster`, `zimgit-water`, `zimgit-food-preparation` (~834 MB)
* **`tier2_zim_repair_and_stackexchange`**: `ifixit_en_all` (CC BY-NC-SA 3.0), `wikibooks_en_all_maxi`, and StackExchange dumps (`medicalsciences`, `ham`, `electronics`, `diy`, `outdoors`, `gardening`, `cooking`) (~24.5 GB)
* **Optional additive packs (`default_enabled = false`)**:
  * `opt_wikipedia_en_all_maxi` (~109 GB, CC BY-SA 4.0)
  * `opt_zim_veterinary_pets` (~140 MB — `wikivet.net_en_all_maxi`, `pets.stackexchange`)
  * `opt_zim_clinical_civil_defense` (~3.9 GB — `medlineplus.gov_en_all`, `ready.gov_en_all`, `irp.fas.org_en_military-medicine`)
  * `opt_zim_appropedia_field_engineering` (~2.4 GB — `appropedia_en_all_maxi`, plus `bicycles`, `engineering`, `biology`, `chemistry`, `woodworking`, `sustainability`, `earthscience`, and `lifehacks` StackExchange)
  * `opt_zim_gardenology` ([Gardenology](https://www.gardenology.org/wiki/Copyright), 113 MB, CC BY-SA for text with exceptions)
  * `opt_zim_energypedia` ([Energypedia](https://energypedia.info/wiki/Terms_of_Use), 800 MB, CC BY-SA 3.0 with exceptions)
  * `opt_zim_vikidia` ([Vikidia](https://en.vikidia.org/), 78 MB, CC BY-SA 3.0 with exceptions)
  * `opt_zim_linux_sysadmin_dev` (~5.5 GB — `archlinux_en_all_maxi`, `unix.stackexchange`, `askubuntu.com`, `serverfault.com`, `devdocs_en_python`, `devdocs_en_bash`)
  * `local_custom_pdfs` (operator-supplied hardware/radio/solar/firearms/foraging manuals in `pdfs/local_custom_pdfs/`)

The [offline reference guide](docs/offline-reference.md) lists search examples and coverage gaps. For supported Zimgit archives the library and encyclopedia pages also read PDF titles from the local `database.js` catalog. These links open the files in Kiwix. Stormlamp doesn't index the embedded PDF text or use the title list to answer AI questions.

## Offline maps

The app includes a 959 KB compressed [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) world overview in the public domain. [The build script](scripts/build_world_map.py) checks the SHA-256 digests of five source layers from [version 5.1.2](https://github.com/nvkelso/natural-earth-vector/tree/v5.1.2/geojson) and writes `src/stormlamp/static/maps/world.geojson.gz`. Run `python scripts/build_world_map.py` from the checkout to reproduce it.

For streets, [extract a region](CUSTOMIZE_WITH_AI.md#maps) from Protomaps (OpenStreetMap contributors, ODbL 1.0). The viewer reads local `.pmtiles` files under `$CORPUS_ROOT/maps/`. The overview stays available with every preset.

---

## Checksum Verification & Lockfile Policy

`./stormlamp fetch --preset starter` checks all 40 PDFs and the configured search models against SHA-256 hashes in [the manifest](manifest.toml). On December 11, 2026, we checked the original 22 PDFs’ title pages and page counts and compared their digests with four previous installations. On December 16, we checked the ten WASH guides against fresh downloads and verified all 30 pages in the offline reader. On December 17, we verified a clean install of both new packs and indexed the original 39 manuals. We added the first aid guide after reviewing emergency searches. The binder comes from this checkout.

Kiwix rotates its ZIM archives. For downloads without a manifest hash, `--trust-first-use` records the initial digest in `$CORPUS_ROOT/corpus-lock.json`. A manifest hash takes precedence over that record, even with `--trust-first-use`.

If a publisher replaces a PDF, check the new edition before updating its hash. Once the manifest lists the new hash, run `./stormlamp fetch --preset starter --update`, then `./stormlamp ingest`. A failed download or digest check leaves the previous file in place.
