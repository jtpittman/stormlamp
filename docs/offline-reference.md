# Choose offline references

Start with the [39 starter manuals](../README.md#set-up-the-library) and the [built-in world overview](../CUSTOMIZE_WITH_AI.md#maps). Keep a copy of the instructions for your own well pump, power equipment, and appliances. A general encyclopedia may describe the parts but miss the controls on your model.

## Add one collection

Run the line you want in the Stormlamp folder while online. These commands add to an existing library and leave your search models alone. The first download records a SHA-256 digest locally. Kiwix updates its archives, so sizes can change.

```bash
# Gardening, about 113 MB
./stormlamp fetch --pack opt_zim_gardenology --trust-first-use --skip-search-models

# Renewable energy and pumping, about 800 MB
./stormlamp fetch --pack opt_zim_energypedia --trust-first-use --skip-search-models

# Children's encyclopedia, about 78 MB
./stormlamp fetch --pack opt_zim_vikidia --trust-first-use --skip-search-models

# Disaster, food, medicine, and water PDFs, about 834 MB in the tested editions
./stormlamp fetch --pack tier2_zim_survival_collections --trust-first-use --skip-search-models
```

The first three are included in `full`. The fourth is in both `standard` and `full`. The starter download includes no Kiwix archives. To see all pack IDs, run `./stormlamp packs --all`.

Open [Encyclopedia](http://127.0.0.1:8081/kiwix/) on the host. Select a collection, try one of the searches below, and open an article. Repeat with the internet disconnected. You can also [add a PDF](http://127.0.0.1:8081/emergency/upload) on a writable installation. On Lite, use `./stormlamp add-doc ./my-manual.pdf` on the host. Open a page with a diagram and check the scan.

If a scanned manual has no searchable text, save a short index of topics and PDF page numbers as a separate `.md` file. Add it alongside the original. Check each number against the scan. The page printed on the paper can be different from the page number in the viewer.

### Find the disaster PDFs

On the Post Disaster Resource Library card, choose **Browse 107 PDFs**. Try `seed saving`, `food preservation`, or `drying fruit`. The library and encyclopedia both search the titles and categories. The links open the original PDFs. Words that appear only inside a PDF won't match.

In the May 2024 Post Disaster edition, 108 entries had 107 distinct PDF hashes. The smaller Water, Medicine, and Food Preparation archives contained 36 of the same files, sometimes with better titles. The list combines repeated entries. Filter by collection to see the titles in that edition. Check the publication date before using an older guide.

## What the searches turned up

On December 17, 2026, we tried 20 searches across an installation with 35 English archives, including Wikipedia. The table describes the first three results for each search, plus follow-up checks in individual collections. A miss near the top doesn't establish that a book is absent. The three new archives were tested separately.

| Topic and searches | What we found | What to save or try next |
| --- | --- | --- |
| Gardening · `seed saving`, `tomato leaf spot` | Seed saving surfaced in Wikipedia. A disease article covered bacterial spot only. | In Gardenology, try `seed saving` and `list of tomato diseases`. Save a local diagnostic guide, such as [Minnesota Extension's tomato guide](https://extension.umn.edu/garden-and-home/yard-and-garden/gardening-in-minnesota/yard-and-garden-problems/tomato-leaf-spot-diseases). |
| Livestock · `goat nutrition`, `chicken coop` | The results included a winter care chapter and a coop door project. Neither was a husbandry manual. | `opt_zim_veterinary_pets` includes WikiVet. Save a species guide, such as [Mississippi State's 4-H goat guide](https://extension.msstate.edu/publications/4-h-club-goat-guide), and your veterinarian's care plan. |
| Water and home repairs · `well pump`, `leaking faucet`, `circuit breaker` | A medical pump ranked first for the well. The faucet and breaker results mixed individual fixes with discussion indexes. | Save [Minnesota's Well Owner's Handbook](https://ephidsweb.web.illinois.edu/files/pwc/hosted/3_Well%20Owners%20Handbook_Minnesota%20Department%20of%20Health.pdf?ver=2018-03-20-155704-753), your pump and faucet parts diagrams, panel schedule, and local service numbers. The handbook's rules apply in Minnesota. |
| Power · `solar charge controller`, `battery bank`, `small engine carburetor` | The first two searches found discussion threads. The third missed a repair manual. | In Energypedia try `solar charge controller` and `solar pumping`. Save the battery and inverter manuals. Use the engine model number to find a [manual and illustrated parts list](https://www.briggsandstratton.com/na/en_us/support/manuals.html) from the manufacturer. |
| Food preservation · `drying fruit`, `fermentation` | The top articles covered fruit intake and industrial fermentation. The disaster PDF catalog has guides on drying fruit and vegetables. | Try `drying fruit` in the encyclopedia. Save the [National Center for Home Food Preservation drying guides](https://nchfp.uga.edu/how/dry/) for the foods you store. |
| Construction and structural damage · `roof repair`, `foundation cracks` | A roof discussion appeared. The foundation search missed the topic. | Keep repair records, drawings, and local inspection contacts. [FEMA's Earthquake Safety at Home](https://cdn.ready.venturacounty.gov/wp-content/uploads/2022/05/EARTHQUAKE.fema_earthquakes_fema-p-530-earthquake-safety-at-home-march-2020.pdf#page=77) has an inspection checklist and explains when to request an evaluation. |
| Regional plants · `poison hemlock`, `wild edible plants` | General foraging articles appeared. A local poisonous look-alike guide didn't. | Save an illustrated guide from your regional extension office, such as [Minnesota's poison hemlock guide](https://extension.umn.edu/natural-resources/forestry-and-wildlife/invasive-species/poison-hemlock). A search result can't establish that a plant is safe to eat. |
| School · `long division`, `phonics` | Wikibooks had arithmetic and phonics material, but no sequence for an individual child's grade. | In Vikidia try `fractions`, `multiplication`, and `photosynthesis`. Save the school’s assignments and answer keys. [Khan Academy's mobile app](https://www.khanacademy.org/downloads) can download lessons for offline viewing. |
| Language · `Spanish dictionary`, `English Spanish translation` | An article about a dictionary appeared. The search didn't translate phrases. | Choose a dictionary and download the languages you use on the phone. Test both directions offline. |

### Dictionaries and translation

For word lookup in Stormlamp, choose an edition from [Kiwix's Wiktionary downloads](https://download.kiwix.org/zim/wiktionary/). Check the size first. The November 2026 English edition without images was listed at 14 GB. To import a downloaded copy, use its actual filename in this command.

```bash
./stormlamp add-zim ./wiktionary_en_all_nopic_2026-11.zim
```

For sentences, [download supported languages in Google Translate](https://support.google.com/translate/answer/6142473?hl=en) on the phone. In airplane mode, try a phrase you already know. Keep a reviewed copy of medical instructions in the languages your household needs.
