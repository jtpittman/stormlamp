"""Direct Tier 2 `.zim` lookup via `python-libzim` (never dumped into vector DBs)."""

from __future__ import annotations

import re
import threading
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import cached_property
from html.parser import HTMLParser
from pathlib import Path
from typing import Protocol

from stormlamp.household_search import ready_article

SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
BARE_NON_TAG_LT_RE = re.compile(r"<(?![A-Za-z/!?])")
HTML_TAG_PROBE_RE = re.compile(r"</?[A-Za-z][A-Za-z0-9:-]*(?:\s[^<>]*)?>")
XAPIAN_UNSAFE_CHARS_RE = re.compile(r'["()\[\]{}^~*\\]+')
_TITLE_TOKEN_RE = re.compile(r"[a-z0-9]+")
_NON_ENGLISH_TITLE_RE = re.compile(
    r"\((?:bahasa\s+\w+|espa[ñn]ol|fran[çc]ais|deutsch|italiano|portugu[êe]s|"
    r"nederlands|polski|t[üu]rk[çc]e|ti[ếe]ng\s+vi[ệe]t|русский|中文|日本語|한국어|العربية)\)",
    re.IGNORECASE,
)

_QUERY_DOMAIN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "vet",
        re.compile(
            r"\b(dog|dogs|cat|cats|pet|pets|vet|veterinary|puppy|puppies|kitten|kittens|"
            r"canine|feline|livestock|goat|goats|cow|cattle|horse|horses|"
            r"chicken|chickens|sheep|pig|pigs|animal|animals)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "tech",
        re.compile(
            r"\b(linux|ubuntu|archlinux|arch\s+linux|python|bash|shell|systemd|docker|"
            r"ssh|nginx|caddy|git|kernel|apt|pacman|serverfault|sql|sqlite|terminal|"
            r"programming|javascript|typescript|compiler)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "bicycles",
        re.compile(
            r"\b(bike|bikes|bicycle|bicycles|derailleur|spoke|spokes|cassette|chainring|"
            r"cycling|pedal|pedals|handlebar|handlebars|brake\s+bleed\w*)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "repair_radio",
        re.compile(
            r"\b(radio|ham|vhf|uhf|hf|gmrs|frs|repeater|antenna|transceiver|walkie|"
            r"meshtastic|solar|battery|lifepo4|inverter|generator|solder|wiring|circuit|"
            r"voltage|amperage|watt|repair|ifixit|3d\s+print|woodworking|plumbing)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "food_garden",
        re.compile(
            r"\b(recipe|cooking|bake|baking|sourdough|ferment\w*|canning|garden\w*|"
            r"compost|seed|seeds|soil|vegetable|vegetables|preserve|preserving)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "medical",
        re.compile(
            r"\b(bleed\w*|hemorrhag\w*|haemorrhag\w*|tourniquet|burn|burns|scald\w*|"
            r"chok\w*|cpr|wound|wounds|fracture|broken|sprain|stitch\w*|suture|"
            r"infect\w*|sepsis|fever|antibiotic|amoxicillin|doxycycline|ibuprofen|"
            r"acetaminophen|paracetamol|epinephrine|epipen|naloxone|narcan|allergic|"
            r"anaphylax\w*|asthma|insulin|diabet\w*|seizure|stroke|heart\s+attack|"
            r"poison\w*|overdose|dehydrat\w*|diarrhea|vomit\w*|ors|rehydrat\w*|"
            r"pregnan\w*|birth|childbirth|labor|labour|midwife|dystocia|postpartum|"
            r"newborn|infant|baby|pediatric|dose|dosage|mg/kg|hypotherm\w*|heatstroke|"
            r"tooth|dental|rash|snakebite|tick|rabies|tetanus|shock|splint|crush|"
            r"virus|viral|pandemic|outbreak|airborne|respiratory|n95\w*|p100|respirator\w*|"
            r"elastomeric|ppe|quarantine|isolation|contagion|pathogen|pneumonia|oximeter|spo2|hypoxi\w*)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "disaster",
        re.compile(
            r"\b(water|bleach|chlorin\w*|boil|filter|purif\w*|disinfect\w*|sanit\w*|"
            r"toilet|shelter|evacuat\w*|earthquake|hurricane|wildfire|smoke|fallout|"
            r"radiation|radiological|nuclear|plume|hazmat|decontaminat\w*|airlock|hepa|"
            r"blackout|outage|grid[- ]down|emergency|survival|prep|supplies)\b",
            re.IGNORECASE,
        ),
    ),
)


def classify_zim_domain(zim_id: str) -> str:
    """Classify a ZIM archive identifier into a coarse subject domain for cross-archive ranking."""
    low = zim_id.lower()
    if any(k in low for k in ("wikivet", "pets.", "_pets", "veterinary")):
        return "vet"
    if any(
        k in low
        for k in (
            "mdwiki",
            "wikimed",
            "medlineplus",
            "military-medicine",
            "zimgit-medicine",
            "medicalsciences",
            "clinical",
        )
    ):
        return "medical"
    if any(
        k in low
        for k in (
            "ready.gov",
            "zimgit-post-disaster",
            "zimgit-water",
            "zimgit-food",
            "water_",
            "water-",
            "appropedia",
            "outdoors",
            "sustainability",
        )
    ):
        return "disaster"
    if any(
        k in low
        for k in (
            "askubuntu",
            "archlinux",
            "devdocs",
            "serverfault",
            "unix.",
            "stackoverflow",
            "superuser",
        )
    ):
        return "tech"
    if "bicycles." in low or "bicycle" in low:
        return "bicycles"
    if any(
        k in low
        for k in ("ifixit", "ham.", "electronics.", "engineering.", "diy.", "woodworking.", "energypedia")
    ):
        return "repair_radio"
    if any(k in low for k in ("cooking.", "gardening.", "gardenology.")):
        return "food_garden"
    if any(k in low for k in ("biology.", "chemistry.", "earthscience.")):
        return "science"
    if any(k in low for k in ("wikipedia", "wikibooks", "wiktionary", "lifehacks", "vikidia")):
        return "general"
    return "other"


def detect_query_domains(query: str) -> set[str]:
    """Identify high-level subject intents present in a search query."""
    from stormlamp.search import detect_patient_species

    found: set[str] = set()
    for domain, pat in _QUERY_DOMAIN_PATTERNS:
        if pat.search(query):
            found.add(domain)
    if "vet" in found:
        species = detect_patient_species(query)
        if species == "human":
            # Human patient injured by an animal (e.g. 'child bitten by a dog') -> medical, not vet.
            found.discard("vet")
            found.add("medical")
        elif species == "neutral":
            found.discard("vet")
            found.add("vet_neutral")
    return found


def _zim_domain_multiplier(zim_domain: str, query_domains: set[str]) -> float:
    if "vet" in query_domains:
        if zim_domain == "vet":
            return 1.45
        if zim_domain == "general":
            return 1.0
        if zim_domain in ("medical", "science"):
            return 0.80
        if zim_domain in ("tech", "bicycles"):
            return 0.25
        return 0.75

    if "vet_neutral" in query_domains:
        if zim_domain in ("medical", "vet"):
            return 1.18
        if zim_domain in ("disaster", "general"):
            return 1.05
        if zim_domain in ("tech", "bicycles"):
            return 0.25
        return 0.85

    if "tech" in query_domains and "medical" not in query_domains:
        if zim_domain == "tech":
            return 1.45
        if zim_domain in ("general", "repair_radio"):
            return 1.0
        if zim_domain in ("vet", "bicycles"):
            return 0.30
        return 0.80

    if "bicycles" in query_domains:
        if zim_domain == "bicycles":
            return 1.45
        if zim_domain == "repair_radio":
            return 1.15
        if zim_domain in ("tech", "vet"):
            return 0.30
        return 0.85

    if "repair_radio" in query_domains and "medical" not in query_domains:
        if zim_domain == "repair_radio":
            return 1.38
        if zim_domain == "disaster":
            return 1.15
        if zim_domain == "general":
            return 1.0
        if zim_domain in ("vet", "tech", "bicycles"):
            return 0.35
        return 0.85

    # Default & emergency/medical/disaster queries: strongly prefer medical/disaster
    # encyclopedias ahead of general Wikipedia and demote Linux/StackExchange/DIY/bike/vet noise.
    has_med_or_dis = "medical" in query_domains or "disaster" in query_domains
    table = {
        "medical": 1.62 if "medical" in query_domains else 1.22,
        "disaster": 1.55 if "disaster" in query_domains else 1.20,
        "general": 0.95 if has_med_or_dis else 1.12,
        "food_garden": 1.28 if "food_garden" in query_domains else (0.55 if has_med_or_dis else 0.72),
        "science": 0.50 if has_med_or_dis else 0.88,
        "repair_radio": (
            0.45
            if ("medical" in query_domains and "repair_radio" not in query_domains)
            else 0.72
        ),
        "other": 0.85 if has_med_or_dis else 1.0,
        "vet": 0.25,
        "tech": 0.20,
        "bicycles": 0.20,
    }
    return table.get(zim_domain, 1.0)


def _title_relevance_bonus(
    query: str,
    title: str,
    core_tokens: list[str],
    extra_tokens: list[str],
) -> float:
    norm_q = " ".join(_TITLE_TOKEN_RE.findall(query.lower()))
    title_tokens = _TITLE_TOKEN_RE.findall(title.lower())
    if not title_tokens:
        return 0.0
    norm_title = " ".join(title_tokens)
    title_set = set(title_tokens)

    bonus = 0.0
    if norm_q and norm_title == norm_q:
        bonus += 0.45
    elif core_tokens:
        matched_core = sum(
            1
            for tok in core_tokens
            if tok in title_set or any(t.startswith(tok) for t in title_tokens if len(tok) >= 4)
        )
        if matched_core == len(core_tokens):
            bonus += 0.30
        elif matched_core > 0:
            bonus += 0.18 * (matched_core / len(core_tokens))

    if extra_tokens and any(
        tok in title_set or any(t.startswith(tok) for t in title_tokens if len(tok) >= 4)
        for tok in extra_tokens
    ):
        bonus += 0.16

    if _NON_ENGLISH_TITLE_RE.search(title):
        bonus -= 0.45
    return bonus


@dataclass(frozen=True, slots=True)
class ZimHit:
    zim_id: str
    zim_filename: str
    entry_path: str
    title: str
    snippet: str
    kiwix_url: str
    score: float


@dataclass(frozen=True, slots=True)
class ZimArticle:
    zim_id: str
    zim_filename: str
    entry_path: str
    title: str
    markdown_text: str
    kiwix_url: str


@dataclass(frozen=True, slots=True)
class ZimArchiveInfo:
    zim_id: str
    filename: str
    title: str
    description: str
    domain: str
    article_count: int
    browse_url: str
    pdf_count: int = 0


@dataclass(frozen=True, slots=True)
class ArchivePdf:
    title: str
    category: str
    path: str
    size: int
    url: str


# In these ZIMs Xapian sees just the landing page. Read only the literal catalog
# rows used by the offline viewer. Never execute JavaScript from an archive.
_PDF_ROW = re.compile(
    r"\{'_id': '\d+', 'ti': '([^']{1,240})', 'dsc': '([^']{0,512})', 'aut': '[^']{0,180}', "
    r"'fp': \['([a-zA-Z0-9 -]{1,80}) \((\d{1,5})\)\.pdf'\]\},?"
)

# The May 2024 Post Disaster catalog uses filenames for some titles. These
# labels come from the covers. Match the original label, never a row number.
_COVER_TITLES = {
    "checklist_1_72_hr._kit": "Emergency Supply List",
    "family list1": "Family Supply List",
    "GUIDE06_HomeCan_rev0715": "Home Canning Guide 6, Fermented Foods and Pickled Vegetables",
    "MoreJerky": "More Jerky Recipes",
    "almanac-start-a-garden": "How to Start a Vegetable Garden",
    "seed_saving_guide": "A Seed Saving Guide for Gardeners and Farmers",
    "Student_manual_2005": "Trapper Education Manual",
    "wdfw01803": "The Basics of Turkey Hunting in Washington",
    "wdfw01807": "The Basics of Elk Hunting in Washington",
    "_173165": "Nuclear Winter: The Anthropology of Human Survival",
    "MP-15.fam_.1959": "The Family Fallout Shelter (1959)",
}


def _distinct_pdfs(pdfs: list[ArchivePdf]) -> list[ArchivePdf]:
    # The smaller collections reuse numbered files from Post Disaster. One
    # guide there also appears in two categories with the same title.
    by_title = {(pdf.size, pdf.title): pdf for pdf in pdfs}
    by_path = {(pdf.size, pdf.path): pdf for pdf in by_title.values()}
    return sorted(by_path.values(), key=lambda pdf: pdf.title.casefold())


_DOMAIN_LISTING_ORDER: dict[str, int] = {
    "medical": 0,
    "disaster": 1,
    "vet": 2,
    "repair_radio": 3,
    "food_garden": 4,
    "bicycles": 5,
    "general": 6,
    "science": 7,
    "tech": 8,
    "other": 9,
}


def humanize_zim_id(zim_id: str) -> str:
    """Format a raw ZIM stem into a readable title when embedded metadata is absent."""
    clean = re.sub(r"_(?:en|all|maxi|nopic|mini)(?=_|$)", "", zim_id, flags=re.IGNORECASE)
    clean = clean.replace(".stackexchange.com", " Q&A").replace(".com", "").replace(".org", "")
    parts = [p for p in re.split(r"[_\-]+", clean) if p]
    if not parts:
        return zim_id
    return " ".join(p.upper() if p.lower() in ("mdwiki", "diy", "unix") else p.capitalize() for p in parts)


class ZimArchiveBackend(Protocol):
    """Protocol allowing real `python-libzim` archives and deterministic test doubles."""

    @property
    def zim_id(self) -> str: ...

    @property
    def filename(self) -> str: ...

    def search(self, query: str, limit: int = 5) -> list[tuple[str, str, float]]: ...

    def read_entry(self, entry_path: str) -> tuple[str, str]: ...


class _HTMLToMarkdownExtractor(HTMLParser):
    """Lightweight offline HTML -> clean text/table extractor for ZIM entries."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._in_cell = False
        self._current_row: list[str] = []
        self._cell_buf: list[str] = []
        self._table_rows_emitted = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        _ = attrs
        t = tag.lower()
        if t in ("h1", "h2", "h3", "h4"):
            self._chunks.append("\n\n## ")
        elif t in ("p", "div", "section", "article", "br"):
            self._chunks.append("\n")
        elif t == "li":
            self._chunks.append("\n- ")
        elif t == "table":
            self._table_rows_emitted = 0
            self._chunks.append("\n")
        elif t == "tr":
            self._current_row = []
        elif t in ("td", "th"):
            self._in_cell = True
            self._cell_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self._in_cell:
            cell_txt = " ".join("".join(self._cell_buf).split()).replace("|", r"\|")
            self._current_row.append(cell_txt)
            self._in_cell = False
            self._cell_buf = []
        elif t == "tr" and self._current_row:
            if any(self._current_row):
                self._chunks.append("\n| " + " | ".join(self._current_row) + " |")
                if self._table_rows_emitted == 0:
                    sep = " | ".join(["---"] * len(self._current_row))
                    self._chunks.append(f"\n| {sep} |")
                self._table_rows_emitted += 1
            self._current_row = []
        elif t in ("h1", "h2", "h3", "h4", "p", "table", "ul", "ol"):
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell_buf.append(data)
        else:
            self._chunks.append(data)

    def get_markdown(self) -> str:
        raw = "".join(self._chunks)
        lines = [" ".join(line.split()) if not line.startswith("| ") else line for line in raw.splitlines()]
        cleaned: list[str] = []
        blank_streak = 0
        for ln in lines:
            if not ln.strip():
                blank_streak += 1
                if blank_streak <= 1:
                    cleaned.append("")
            else:
                blank_streak = 0
                cleaned.append(ln)
        return "\n".join(cleaned).strip()


def html_to_clean_markdown(raw_html: str, max_chars: int = 12_000) -> str:
    stripped = SCRIPT_STYLE_RE.sub(" ", raw_html)
    safe_input = BARE_NON_TAG_LT_RE.sub("&lt;", stripped)
    parser = _HTMLToMarkdownExtractor()
    parser.feed(safe_input)
    parser.close()
    md = parser.get_markdown()
    if len(md) > max_chars:
        return md[:max_chars].rsplit(" ", 1)[0] + " ... [truncated]"
    return md


def build_kiwix_url(public_base_url: str, zim_filename: str, entry_path: str) -> str:
    stem = zim_filename[:-4] if zim_filename.lower().endswith(".zim") else zim_filename
    clean_path = entry_path.lstrip("/")
    if not clean_path:
        return f"{public_base_url.rstrip('/')}/kiwix/content/{urllib.parse.quote(stem)}"
    quoted_path = urllib.parse.quote(clean_path, safe="/:@-._~")
    return f"{public_base_url.rstrip('/')}/kiwix/content/{urllib.parse.quote(stem)}/{quoted_path}"


NON_ARTICLE_MIMETYPE_PREFIXES = (
    "image/",
    "audio/",
    "video/",
    "font/",
    "text/css",
    "text/javascript",
    "application/javascript",
    "application/x-javascript",
    "application/octet-stream",
)


def _extract_result_paths(result_set: object, offset: int, count: int) -> list[str]:
    """Extract entry paths across both `libzim>=4` (`get_results` -> `SearchResult`/str) and 3.x."""
    getter = getattr(result_set, "get_results", None) or getattr(result_set, "getResults", None)
    if getter is None or count <= 0:
        return []
    paths: list[str] = []
    for item in getter(offset, count):
        path_attr = getattr(item, "path", None)
        paths.append(str(path_attr) if path_attr is not None else str(item))
    return paths


def _is_readable_article_mimetype(mimetype: str) -> bool:
    low = mimetype.strip().lower()
    if not low:
        return True
    return not any(low.startswith(prefix) for prefix in NON_ARTICLE_MIMETYPE_PREFIXES)


class LibzimArchiveAdapter:
    """Native `python-libzim` wrapper querying embedded Xapian full-text + title indexes."""

    def __init__(self, zim_path: Path) -> None:
        try:
            from libzim import Archive
        except ImportError:
            from libzim.archive import Archive
        from libzim.search import Query, Searcher
        from libzim.suggestion import SuggestionSearcher

        self._path = zim_path
        self._zim_id = zim_path.stem
        self._archive = Archive(str(zim_path))
        self._query_cls = Query
        self._searcher_cls = Searcher
        self._suggest_cls = SuggestionSearcher
        meta_keys = set(getattr(self._archive, "metadata_keys", ()) or ())
        self._title = self._read_meta("Title", meta_keys) or humanize_zim_id(self._zim_id)
        self._description = self._read_meta("Description", meta_keys)
        self._article_count = int(getattr(self._archive, "article_count", 0) or 0)

    def _read_meta(self, key: str, available_keys: set[str]) -> str:
        if key not in available_keys:
            return ""
        try:
            return bytes(self._archive.get_metadata(key)).decode("utf-8", errors="replace").strip()
        except Exception:
            return ""

    @property
    def zim_id(self) -> str:
        return self._zim_id

    @property
    def filename(self) -> str:
        return self._path.name

    @property
    def title(self) -> str:
        return self._title

    @property
    def description(self) -> str:
        return self._description

    @property
    def article_count(self) -> int:
        return self._article_count

    @cached_property
    def pdf_catalog(self) -> list[ArchivePdf]:
        if not self.zim_id.startswith("zimgit-"):
            return []
        try:
            catalog = self._archive.get_entry_by_path("database.js").get_item()
            if catalog.size > 256 * 1024:
                return []
            lines = bytes(catalog.content).decode("utf-8").splitlines()
        except (KeyError, RuntimeError, UnicodeError):
            return []
        pdfs = []
        for line in lines:
            match = _PDF_ROW.fullmatch(line.strip())
            if not match:
                continue
            raw, description, category, number = match.groups()
            path = f"files/{category} ({number}).pdf"
            try:
                item = self._archive.get_entry_by_path(path).get_item()
            except (KeyError, RuntimeError):
                continue
            if item.mimetype != "application/pdf" or not item.size:
                continue
            # Three food sections share the "Food Preparation" filename prefix.
            section = description.partition("_")[0]
            if category == "Food Preparation" and section in {"Food Preservation", "Food Production"}:
                category = section
            title = _COVER_TITLES.get(raw) or re.sub(r"[-_\s]+", " ", raw).strip() or path
            pdfs.append(
                ArchivePdf(title, category, path, item.size, build_kiwix_url("", self.filename, path))
            )
        return pdfs

    def _resolve_readable_entry(self, path: str) -> tuple[str, str] | None:
        try:
            entry = self._archive.get_entry_by_path(path.lstrip("/"))
            if entry.is_redirect:
                entry = entry.get_redirect_entry()
            item = entry.get_item()
            mime = str(getattr(item, "mimetype", "text/html") or "text/html")
            if not _is_readable_article_mimetype(mime):
                return None
            return entry.path, entry.title or entry.path
        except Exception:
            return None

    def search(self, query: str, limit: int = 5) -> list[tuple[str, str, float]]:
        from stormlamp.search import expand_query_tokens, focus_search_tokens

        hits: list[tuple[str, str, float]] = []
        seen_paths: set[str] = set()
        fetch_window = max(limit * 3, 12)
        core_tokens, extra_tokens = expand_query_tokens(query)
        focused_core = focus_search_tokens(core_tokens)
        clean_q = " ".join(XAPIAN_UNSAFE_CHARS_RE.sub(" ", query).split())

        # The English Ready.gov pages have stable paths, but not every capture
        # contains every topic. Check the archive itself before suggesting a link.
        if self.zim_id.startswith("ready.gov_en_") and (path := ready_article(query)):
            resolved = self._resolve_readable_entry(path)
            if resolved is not None:
                entry_path, title = resolved
                seen_paths.add(entry_path)
                hits.append((entry_path, title, 2.0))

        if getattr(self._archive, "has_fulltext_index", False):
            # Stage 1: Exact / multi-word OP_AND queries (`libzim` Query.set_query uses OP_AND
            # and does NOT enable Xapian FLAG_BOOLEAN, so literal "OR" fails as a required word).
            candidate_queries: list[tuple[str, float]] = []
            if clean_q and len(core_tokens) <= 6:
                candidate_queries.append((clean_q, 1.0))
            if len(focused_core) >= 2:
                core_phrase = " ".join(focused_core[:5])
                if core_phrase.lower() != clean_q.lower():
                    candidate_queries.append((core_phrase, 0.96))
            if len(focused_core) >= 3:
                lead_pair = " ".join(focused_core[:3])
                if lead_pair.lower() not in {q.lower() for q, _ in candidate_queries}:
                    candidate_queries.append((lead_pair, 0.92))
            if len(extra_tokens) >= 2:
                candidate_queries.append((" ".join(extra_tokens[:2]), 0.90))
            elif len(focused_core) == 1 and focused_core[0].lower() != clean_q.lower():
                candidate_queries.append((focused_core[0], 0.92))

            searcher = self._searcher_cls(self._archive)
            for q_text, weight in candidate_queries:
                if len(hits) >= limit:
                    break
                try:
                    q_inst = self._query_cls()
                    q_ret = q_inst.set_query(q_text)
                    q_obj = q_ret if q_ret is not None else q_inst
                    raw_paths = _extract_result_paths(searcher.search(q_obj), 0, fetch_window)
                except Exception:
                    continue
                for rank, path in enumerate(raw_paths):
                    resolved = self._resolve_readable_entry(path)
                    if resolved is None:
                        continue
                    epath, etitle = resolved
                    if epath in seen_paths:
                        continue
                    seen_paths.add(epath)
                    hits.append((epath, etitle, weight / (rank + 1)))
                    if len(hits) >= limit:
                        break

            # Stage 2: Multi-term coordination across focused domain keywords + clinical synonyms
            # (rejecting single-word body noise on multi-term conversational prompts).
            if len(hits) < limit:
                coord_terms: list[tuple[str, float]] = []
                seen_terms: set[str] = set()
                for tok in focused_core[:8]:
                    if len(tok) >= 3 and tok not in seen_terms:
                        seen_terms.add(tok)
                        coord_terms.append((tok, 0.48 if len(tok) >= 4 else 0.32))
                for tok in extra_tokens[:6]:
                    if len(tok) >= 3 and tok not in seen_terms:
                        seen_terms.add(tok)
                        coord_terms.append((tok, 0.42))

                coord_scores: dict[str, float] = {}
                coord_counts: dict[str, int] = {}
                coord_titles: dict[str, str] = {}
                coord_title_hit: dict[str, bool] = {}
                for tok, tok_weight in coord_terms:
                    try:
                        q_inst = self._query_cls()
                        q_ret = q_inst.set_query(tok)
                        q_obj = q_ret if q_ret is not None else q_inst
                        raw_paths = _extract_result_paths(searcher.search(q_obj), 0, fetch_window)
                    except Exception:
                        continue
                    for rank, path in enumerate(raw_paths):
                        resolved = self._resolve_readable_entry(path)
                        if resolved is None:
                            continue
                        epath, etitle = resolved
                        if epath in seen_paths:
                            continue
                        coord_scores[epath] = coord_scores.get(epath, 0.0) + tok_weight / (rank + 2)
                        coord_counts[epath] = coord_counts.get(epath, 0) + 1
                        coord_titles[epath] = etitle
                        if len(tok) >= 4 and tok in _TITLE_TOKEN_RE.findall(etitle.lower()):
                            coord_title_hit[epath] = True

                core_coord_count = sum(1 for tok in focused_core[:8] if len(tok) >= 3)
                min_coord = 2 if core_coord_count >= 5 else 1
                for epath, cscore in sorted(coord_scores.items(), key=lambda kv: (-kv[1], kv[0])):
                    if len(hits) >= limit:
                        break
                    if coord_counts.get(epath, 0) < min_coord and not coord_title_hit.get(epath):
                        continue
                    seen_paths.add(epath)
                    hits.append((epath, coord_titles[epath], min(0.88, round(cscore, 6))))

        if len(hits) < limit and getattr(self._archive, "has_title_index", True):
            suggest_terms: list[str] = []
            if len(core_tokens) <= 4 and (clean_q or query.strip()):
                suggest_terms.append(clean_q or query.strip())
            for tok in [*focused_core[:3], *extra_tokens[:3]]:
                if len(tok) >= 4 and tok not in suggest_terms:
                    suggest_terms.append(tok)
            for s_idx, s_term in enumerate(suggest_terms):
                if len(hits) >= limit or not s_term:
                    break
                try:
                    sug = self._suggest_cls(self._archive).suggest(s_term)
                    sug_paths = _extract_result_paths(sug, 0, fetch_window)
                except Exception:
                    sug_paths = []
                s_weight = 0.5 if s_idx == 0 else 0.35
                for rank, path in enumerate(sug_paths):
                    resolved = self._resolve_readable_entry(path)
                    if resolved is None:
                        continue
                    epath, etitle = resolved
                    if epath in seen_paths:
                        continue
                    seen_paths.add(epath)
                    hits.append((epath, etitle, s_weight / (rank + 1)))
                    if len(hits) >= limit:
                        break

        return hits[:limit]

    def read_entry(self, entry_path: str) -> tuple[str, str]:
        clean = entry_path.lstrip("/")
        entry = self._archive.get_entry_by_path(clean)
        if entry.is_redirect:
            entry = entry.get_redirect_entry()
        item = entry.get_item()
        mime = str(getattr(item, "mimetype", "text/html") or "text/html").lower()
        if not (mime.startswith("text/") or "html" in mime or "xml" in mime or "json" in mime):
            title = entry.title or clean
            return title, f"[Embedded {mime} resource: {title}]"
        raw_bytes = bytes(item.content)
        raw_html = raw_bytes.decode("utf-8", errors="replace")
        return entry.title or clean, html_to_clean_markdown(raw_html)


class ZimCorpusManager:
    """Discovers `.zim` files under `zims/` and serves native Xapian searches."""

    def __init__(
        self,
        zims_dir: Path,
        *,
        public_base_url: str,
        injected_archives: list[ZimArchiveBackend] | None = None,
    ) -> None:
        self._zims_dir = zims_dir
        self._public_base_url = public_base_url.rstrip("/")
        self._injected = injected_archives is not None
        self._lock = threading.Lock()
        self._archives: dict[str, ZimArchiveBackend] = {}
        self._discovered_files: dict[Path, tuple[tuple[int, int], LibzimArchiveAdapter]] = {}

        if injected_archives is not None:
            for arch in injected_archives:
                self._archives[arch.zim_id] = arch
        else:
            self._discover()

    def _discover(self) -> None:
        if self._injected:
            return
        with self._lock:
            if not self._zims_dir.is_dir():
                self._discovered_files.clear()
                self._archives.clear()
                return
            try:
                import libzim  # noqa: F401
            except ImportError:
                return
            current_files = [
                p for p in sorted(self._zims_dir.rglob("*.zim")) if not p.name.startswith(".")
            ]
            current_set = set(current_files)
            for gone in [p for p in list(self._discovered_files) if p not in current_set]:
                _, old = self._discovered_files.pop(gone)
                if self._archives.get(old.zim_id) is old:
                    self._archives.pop(old.zim_id, None)
            for zim_file in current_files:
                try:
                    st = zim_file.stat()
                    sig = (st.st_mtime_ns, int(st.st_size))
                except OSError:
                    continue
                prev = self._discovered_files.get(zim_file)
                if prev is not None and prev[0] == sig:
                    continue
                try:
                    adapter = LibzimArchiveAdapter(zim_file)
                except Exception:
                    continue
                if prev is not None and self._archives.get(prev[1].zim_id) is prev[1]:
                    self._archives.pop(prev[1].zim_id, None)
                self._discovered_files[zim_file] = (sig, adapter)
                self._archives[adapter.zim_id] = adapter

    @property
    def archive_ids(self) -> list[str]:
        self._discover()
        return sorted(self._archives.keys())

    def list_archives(self) -> list[ZimArchiveInfo]:
        self._discover()
        infos: list[ZimArchiveInfo] = []
        for zim_id, arch in self._archives.items():
            title = str(getattr(arch, "title", "") or "").strip() or humanize_zim_id(zim_id)
            desc = str(getattr(arch, "description", "") or "").strip()
            count = int(getattr(arch, "article_count", 0) or 0)
            domain = classify_zim_domain(zim_id)
            infos.append(
                ZimArchiveInfo(
                    zim_id=zim_id,
                    filename=arch.filename,
                    title=title,
                    description=desc,
                    domain=domain,
                    article_count=count,
                    browse_url=build_kiwix_url(self._public_base_url, arch.filename, ""),
                    pdf_count=len(_distinct_pdfs(getattr(arch, "pdf_catalog", []))),
                )
            )
        infos.sort(key=lambda info: (_DOMAIN_LISTING_ORDER.get(info.domain, 99), info.title.lower()))
        return infos

    def find_pdfs(self, query: str, *, zim_id: str = "") -> list[ArchivePdf]:
        """Title and category links for readers only. Never return PDF bytes as article text."""
        self._discover()
        words = set(_TITLE_TOKEN_RE.findall(query.casefold()))
        if query and not words:
            return []
        matches = []
        for key, arch in self._archives.items():
            if zim_id and key != zim_id:
                continue
            for pdf in getattr(arch, "pdf_catalog", []):
                tokens = _TITLE_TOKEN_RE.findall(f"{pdf.title} {pdf.category}".casefold())
                if all(w in tokens or w + "s" in tokens or w.removesuffix("s") in tokens for w in words):
                    matches.append(pdf)
        return _distinct_pdfs(matches)

    def search_all(
        self,
        query: str,
        *,
        limit: int = 5,
        zim_id: str | None = None,
    ) -> list[ZimHit]:
        from stormlamp.search import expand_query_tokens, focus_search_tokens

        self._discover()
        if not query.strip() or not self._archives or limit <= 0:
            return []

        if zim_id:
            target_arch = self._archives.get(zim_id)
            if target_arch is None:
                return []
            archive_items: list[tuple[str, ZimArchiveBackend]] = [(zim_id, target_arch)]
        else:
            archive_items = sorted(self._archives.items())

        core_tokens, extra_tokens = expand_query_tokens(query)
        focused_core = focus_search_tokens(core_tokens)
        query_domains = detect_query_domains(query)
        per_archive = max(2, min(limit, 18 if zim_id else 12))

        # Rank lightweight candidates across all archives BEFORE extracting article HTML/Markdown
        # so domain affinity and title relevance break ties instead of alphabetical zim_id order.
        candidates: list[tuple[float, str, ZimArchiveBackend, str, str]] = []
        for cur_zim_id, arch in archive_items:
            z_domain = classify_zim_domain(cur_zim_id)
            domain_mult = 1.0 if zim_id else _zim_domain_multiplier(z_domain, query_domains)
            for entry_path, title, raw_score in arch.search(query, limit=per_archive):
                t_bonus = _title_relevance_bonus(query, title, focused_core, extra_tokens)
                qa_factor = 0.88 if ".stackexchange." in cur_zim_id.lower() else 1.0
                combined = max(0.01, (raw_score + t_bonus) * domain_mult * qa_factor)
                candidates.append((combined, cur_zim_id, arch, entry_path, title))

        candidates.sort(key=lambda item: (-item[0], item[1], item[3]))

        # Soft per-archive cap (allows 1-2 matching archives to still fill `limit` via overflow)
        distinct_archives = len({item[1] for item in candidates})
        max_per_archive = 2 if distinct_archives > 1 and limit >= 3 else limit
        selected: list[tuple[float, str, ZimArchiveBackend, str, str]] = []
        overflow: list[tuple[float, str, ZimArchiveBackend, str, str]] = []
        counts: dict[str, int] = {}
        for cand in candidates:
            zid = cand[1]
            if counts.get(zid, 0) < max_per_archive:
                counts[zid] = counts.get(zid, 0) + 1
                selected.append(cand)
            else:
                overflow.append(cand)
            if len(selected) >= limit:
                break
        if len(selected) < limit:
            selected.extend(overflow[: limit - len(selected)])

        collected: list[ZimHit] = []
        for score, zim_id, arch, entry_path, title in selected:
            try:
                _, raw_text = arch.read_entry(entry_path)
                md_text = (
                    html_to_clean_markdown(raw_text) if HTML_TAG_PROBE_RE.search(raw_text) else raw_text
                )
            except Exception:
                md_text = ""
            clean_md = re.sub(r"(?:^|\s)##+\s*", " ", md_text)
            snippet = " ".join(clean_md.split())[:360]
            collected.append(
                ZimHit(
                    zim_id=zim_id,
                    zim_filename=arch.filename,
                    entry_path=entry_path,
                    title=title,
                    snippet=snippet,
                    kiwix_url=build_kiwix_url(self._public_base_url, arch.filename, entry_path),
                    score=round(score, 6),
                )
            )
        return collected

    def read_article(self, zim_id: str, entry_path: str) -> ZimArticle:
        self._discover()
        arch = self._archives.get(zim_id)
        if arch is None:
            raise KeyError(f"Unknown or unavailable ZIM archive {zim_id!r}")
        title, raw_text = arch.read_entry(entry_path)
        md = html_to_clean_markdown(raw_text) if HTML_TAG_PROBE_RE.search(raw_text) else raw_text
        return ZimArticle(
            zim_id=zim_id,
            zim_filename=arch.filename,
            entry_path=entry_path,
            title=title,
            markdown_text=md,
            kiwix_url=build_kiwix_url(self._public_base_url, arch.filename, entry_path),
        )


def _extract_zim_uuid(zim_file: Path, rel_str: str) -> str:
    """Read the 16-byte ZIM v4 header UUID (bytes 32..48) or derive deterministic UUIDv5."""
    try:
        with zim_file.open("rb") as fh:
            header = fh.read(48)
        if len(header) >= 48 and header.startswith(b"ZIM\x04"):
            return str(uuid.UUID(bytes=header[32:48]))
    except OSError:
        pass
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"stormlamp:{rel_str}"))


def write_kiwix_library_xml(zims_dir: Path) -> Path:
    """Generate `zims/library.xml` incrementally from all present `.zim` files for `kiwix-serve`."""
    zims_dir.mkdir(parents=True, exist_ok=True)
    root = ET.Element("library", version="20110515")
    for zim_file in sorted(zims_dir.rglob("*.zim")):
        if zim_file.name.startswith("."):
            continue
        rel = zim_file.resolve().relative_to(zims_dir.resolve())
        book_id = _extract_zim_uuid(zim_file, str(rel))
        ET.SubElement(root, "book", id=book_id, path=str(rel))
    out_path = zims_dir / "library.xml"
    tmp_path = zims_dir / ".library.xml.tmp"
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    tree.write(tmp_path, encoding="utf-8", xml_declaration=True)
    tmp_path.chmod(0o644)
    tmp_path.replace(out_path)
    return out_path
