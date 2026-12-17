"""Manifest, Tier 0 binder card loader, and SHA-256 lockfile management."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,120}$")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,180}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
HF_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
GIT_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
# Model files may sit one folder deep (sentence-transformers keeps `1_Pooling/config.json`).
MODEL_FILE_RE = re.compile(r"^(?:[A-Za-z0-9_][A-Za-z0-9._-]{0,120}/)?[A-Za-z0-9_][A-Za-z0-9._-]{0,180}$")
# Weights, configs, and tokenizers only: no pickle (.bin/.pt/.pkl) or ONNX graphs.
MODEL_FILE_SUFFIXES = (".safetensors", ".json", ".txt", ".model")

PackKind = Literal["binder", "pdf", "zim", "pmtiles", "custom_dir"]
TrustLevel = Literal["curated_clinical", "official_agency", "community_zim", "user_local"]
SearchModelRole = Literal["embedder", "reranker"]

# Each band gives its bottom (% height), then column starts (% width) in reading order.
PageBands = tuple[tuple[float, ...], ...]


@dataclass(frozen=True, slots=True)
class PageLayout:
    bands: PageBands
    scan_only: tuple[float, float, float, float] | None = None
    scan_label: str = ""
    # One list per band. Nonempty lists give internal row boundaries (% of page height).
    table_rows: PageBands = ()


def _page_layout(raw: object, doc_id: str) -> dict[int, PageLayout]:
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid page_layout for {doc_id}")
    pages: dict[int, PageLayout] = {}
    for key, layout in raw.items():
        if not re.fullmatch(r"[1-9][0-9]*", key) or not isinstance(layout, dict):
            raise ValueError(f"Invalid page_layout for {doc_id}, page {key}")
        bands = layout.get("bands")
        if not isinstance(bands, list) or set(layout) - {"bands", "scan_only", "scan_label", "table_rows"}:
            raise ValueError(f"Invalid page_layout for {doc_id}, page {key}")
        rows = layout.get("table_rows", [])
        if not isinstance(rows, list) or (rows and len(rows) != len(bands)):
            raise ValueError(f"Invalid table_rows for {doc_id}, page {key}")
        top = 0.0
        for i, band in enumerate(bands):
            if (
                not isinstance(band, list)
                or not band
                or any(type(n) not in (int, float) for n in band)
                or not top < band[0] <= 100
                or (len(band) > 1 and 0 not in band[1:])
                or len(set(band[1:])) != len(band) - 1
                or any(not 0 <= x < 100 for x in band[1:])
            ):
                raise ValueError(f"Invalid page band for {doc_id}, page {key}: {band!r}")
            cuts = rows[i] if rows else []
            if not isinstance(cuts, list) or (
                cuts
                and (
                    len(band) < 3
                    or band[1:] != sorted(band[1:])
                    or any(type(y) not in (int, float) or not top < y < band[0] for y in cuts)
                    or cuts != sorted(set(cuts))
                )
            ):
                raise ValueError(f"Invalid table_rows for {doc_id}, page {key}")
            top = band[0]
        if top != 100:
            raise ValueError(f"Page bands must end at 100 for {doc_id}, page {key}")
        box = layout.get("scan_only")
        if box is not None and (
            not isinstance(box, list)
            or len(box) != 4
            or any(type(n) not in (int, float) for n in box)
            or not 0 <= box[0] < box[2] <= 100
            or not 0 <= box[1] < box[3] <= 100
        ):
            raise ValueError(f"Invalid scan_only box for {doc_id}, page {key}")
        label = layout.get("scan_label", "")
        if not isinstance(label, str) or (label and (not box or "\n" in label)):
            raise ValueError(f"Invalid scan_label for {doc_id}, page {key}")
        pages[int(key)] = PageLayout(
            tuple(tuple(band) for band in bands),
            tuple(box) if box else None,
            label,
            tuple(tuple(row) for row in rows),
        )
    return pages


def validate_safe_slug(value: str, field_name: str = "id") -> str:
    cleaned = value.strip()
    if not SAFE_ID_RE.match(cleaned) or ".." in cleaned:
        raise ValueError(f"Unsafe or malformed {field_name}: {value!r}")
    return cleaned


def validate_safe_filename(value: str) -> str:
    cleaned = value.strip()
    if (
        not SAFE_FILENAME_RE.match(cleaned)
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or "\x00" in cleaned
    ):
        raise ValueError(f"Unsafe artifact filename: {value!r}")
    return cleaned


@dataclass(frozen=True, slots=True)
class ManifestArtifact:
    doc_id: str
    filename: str
    url: str
    sha256: str = ""
    title: str = ""
    category: str = ""
    page_layout: dict[int, PageLayout] = field(default_factory=dict, hash=False)


@dataclass(frozen=True, slots=True)
class ManifestPack:
    id: str
    title: str
    tier: int
    kind: PackKind
    category: str
    trust_level: TrustLevel
    default_enabled: bool
    estimated_size_mb: int
    publisher: str
    license: str
    description: str
    artifacts: tuple[ManifestArtifact, ...] = field(default_factory=tuple)

    def target_subdir(self, corpus_root: Path) -> Path:
        if self.kind in ("pdf", "custom_dir"):
            return corpus_root / "pdfs" / self.id
        if self.kind == "zim":
            return corpus_root / "zims" / self.id
        if self.kind == "pmtiles":
            return corpus_root / "maps" / self.id
        if self.kind == "binder":
            return corpus_root / "binder"
        raise ValueError(f"Unsupported pack kind: {self.kind}")


@dataclass(frozen=True, slots=True)
class ManifestModelFile:
    path: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class ManifestSearchModel:
    """A search model `stormlamp fetch` downloads from Hugging Face at a pinned commit."""

    name: str
    role: SearchModelRole
    revision: str
    license: str
    description: str
    files: tuple[ManifestModelFile, ...]

    @property
    def dir_name(self) -> str:
        """Folder under `MODELS_EMBED_ROOT`; the first place the search loaders look."""
        return self.name.split("/")[-1]

    @property
    def total_bytes(self) -> int:
        return sum(f.size_bytes for f in self.files)

    def file_url(self, model_file: ManifestModelFile) -> str:
        return f"https://huggingface.co/{self.name}/resolve/{self.revision}/{model_file.path}"


@dataclass(frozen=True, slots=True)
class CorpusManifest:
    schema_version: int
    profile_name: str
    description: str
    packs: tuple[ManifestPack, ...]
    search_models: tuple[ManifestSearchModel, ...] = ()

    def get_pack(self, pack_id: str) -> ManifestPack:
        for pack in self.packs:
            if pack.id == pack_id:
                return pack
        raise KeyError(f"Unknown pack id {pack_id!r}")

    def find_search_model(self, name: str) -> ManifestSearchModel | None:
        wanted = name.strip().lower()
        for model in self.search_models:
            if model.name.lower() == wanted:
                return model
        return None

    def select_packs(
        self,
        *,
        pack_ids: list[str] | None = None,
        include_optional: bool = False,
        kinds: set[str] | None = None,
    ) -> list[ManifestPack]:
        if pack_ids:
            selected = [self.get_pack(pid) for pid in pack_ids]
        elif include_optional:
            selected = list(self.packs)
        else:
            selected = [p for p in self.packs if p.default_enabled]
        if kinds is not None:
            selected = [p for p in selected if p.kind in kinds]
        return selected


@dataclass(frozen=True, slots=True)
class BinderModule:
    id: str
    label: str
    default_on: bool = False


@dataclass(frozen=True, slots=True)
class GoldenMinuteCard:
    id: str
    title: str
    category: str
    urgency: str
    sources: tuple[str, ...]
    summary: str
    never_do: tuple[str, ...]
    steps: tuple[str, ...]
    code: str = ""
    module: str = "core"
    default_selected: bool = True
    placement: str = "First-Aid Kit"
    use_when: str = ""
    first_action: str = ""
    table_headers: tuple[str, ...] = ()
    table_rows: tuple[tuple[str, ...], ...] = ()
    fill_in_fields: tuple[str, ...] = ()
    deeper_refs: tuple[str, ...] = ()
    origin: str = "builtin"


@dataclass(frozen=True, slots=True)
class LockEntry:
    doc_id: str
    pack_id: str
    relpath: str
    sha256: str
    size_bytes: int
    resolved_url: str = ""


def load_manifest(path: Path) -> CorpusManifest:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    schema_version = int(raw.get("schema_version", 1))
    if schema_version != 1:
        raise ValueError(f"Unsupported manifest schema_version={schema_version}")

    seen_pack_ids: set[str] = set()
    seen_doc_ids: set[str] = set()
    packs: list[ManifestPack] = []

    for p_raw in raw.get("packs", []):
        pack_id = validate_safe_slug(str(p_raw["id"]), "pack.id")
        if pack_id in seen_pack_ids:
            raise ValueError(f"Duplicate pack id in manifest: {pack_id}")
        seen_pack_ids.add(pack_id)

        tier = int(p_raw["tier"])
        if tier not in (0, 1, 2, 3):
            raise ValueError(f"Invalid tier {tier} in pack {pack_id}")

        kind_raw = str(p_raw["kind"])
        if kind_raw not in {"binder", "pdf", "zim", "pmtiles", "custom_dir"}:
            raise ValueError(f"Invalid kind {kind_raw!r} in pack {pack_id}")
        kind: PackKind = kind_raw  # type: ignore[assignment]

        trust_raw = str(p_raw["trust_level"])
        if trust_raw not in {"curated_clinical", "official_agency", "community_zim", "user_local"}:
            raise ValueError(f"Invalid trust_level {trust_raw!r} in pack {pack_id}")
        trust: TrustLevel = trust_raw  # type: ignore[assignment]

        artifacts: list[ManifestArtifact] = []
        for a_raw in p_raw.get("artifacts", []):
            doc_id = validate_safe_slug(str(a_raw["doc_id"]), "artifact.doc_id")
            if doc_id in seen_doc_ids:
                raise ValueError(f"Duplicate artifact doc_id in manifest: {doc_id}")
            seen_doc_ids.add(doc_id)

            filename = validate_safe_filename(str(a_raw["filename"]))
            sha = str(a_raw.get("sha256", "")).strip().lower()
            if sha and not SHA256_RE.match(sha):
                raise ValueError(f"Invalid sha256 digest for {doc_id}: {sha!r}")

            art_cat_raw = str(a_raw.get("category") or "").strip()
            art_cat = validate_safe_slug(art_cat_raw, "artifact.category") if art_cat_raw else ""
            page_layout = _page_layout(a_raw.get("page_layout", {}), doc_id)
            if page_layout and (kind != "pdf" or not sha):
                raise ValueError(f"Page layouts require a pinned PDF for {doc_id}")

            artifacts.append(
                ManifestArtifact(
                    doc_id=doc_id,
                    filename=filename,
                    url=str(a_raw["url"]).strip(),
                    sha256=sha,
                    title=str(a_raw.get("title") or doc_id).strip(),
                    category=art_cat,
                    page_layout=page_layout,
                )
            )

        packs.append(
            ManifestPack(
                id=pack_id,
                title=str(p_raw["title"]).strip(),
                tier=tier,
                kind=kind,
                category=str(p_raw["category"]).strip(),
                trust_level=trust,
                default_enabled=bool(p_raw.get("default_enabled", True)),
                estimated_size_mb=int(p_raw.get("estimated_size_mb", 0)),
                publisher=str(p_raw.get("publisher", "")).strip(),
                license=str(p_raw.get("license", "")).strip(),
                description=str(p_raw.get("description", "")).strip(),
                artifacts=tuple(artifacts),
            )
        )

    return CorpusManifest(
        schema_version=schema_version,
        profile_name=str(raw.get("profile_name", "core")),
        description=str(raw.get("description", "")),
        packs=tuple(packs),
        search_models=_parse_search_models(raw.get("search_models", [])),
    )


def _parse_search_models(raw_models: list[dict[str, object]]) -> tuple[ManifestSearchModel, ...]:
    models: list[ManifestSearchModel] = []
    seen: set[str] = set()
    for m_raw in raw_models:
        name = str(m_raw["name"]).strip()
        if not HF_REPO_RE.match(name) or ".." in name:
            raise ValueError(f"Invalid search model name {name!r} (expected org/name)")
        if name.lower() in seen:
            raise ValueError(f"Duplicate search model in manifest: {name}")
        seen.add(name.lower())
        role = str(m_raw["role"]).strip()
        if role not in ("embedder", "reranker"):
            raise ValueError(f"Invalid role {role!r} for search model {name}")
        revision = str(m_raw["revision"]).strip().lower()
        if not GIT_COMMIT_RE.match(revision):
            raise ValueError(f"Search model {name} must pin a 40-character commit, not {revision!r}")
        files: list[ManifestModelFile] = []
        files_raw = m_raw.get("files", [])
        if not isinstance(files_raw, list):
            raise ValueError(f"Search model {name}: files must be a list")
        for f_raw in files_raw:
            path = str(f_raw["path"]).strip()
            if not MODEL_FILE_RE.match(path) or ".." in path or not path.endswith(MODEL_FILE_SUFFIXES):
                raise ValueError(f"Search model {name}: unsafe or unsupported file {path!r}")
            sha = str(f_raw["sha256"]).strip().lower()
            if not SHA256_RE.match(sha):
                raise ValueError(f"Search model {name}: invalid sha256 for {path}")
            files.append(ManifestModelFile(path=path, sha256=sha, size_bytes=int(f_raw["size_bytes"])))
        paths = {f.path for f in files}
        if "config.json" not in paths or not any(p.endswith(".safetensors") for p in paths):
            raise ValueError(f"Search model {name} must list config.json and .safetensors weights")
        models.append(
            ManifestSearchModel(
                name=name,
                role=role,  # type: ignore[arg-type]
                revision=revision,
                license=str(m_raw.get("license", "")).strip(),
                description=str(m_raw.get("description", "")).strip(),
                files=tuple(files),
            )
        )
    return tuple(models)


def _parse_single_card(
    c_raw: dict[str, object],
    *,
    origin: str,
    default_mod_on: dict[str, bool],
) -> GoldenMinuteCard:
    cid = validate_safe_slug(str(c_raw["id"]), "card.id")
    module = validate_safe_slug(str(c_raw.get("module") or "core"), "card.module")
    default_sel_raw = c_raw.get("default_selected")
    default_sel = (
        bool(default_sel_raw)
        if default_sel_raw is not None
        else default_mod_on.get(module, origin == "household")
    )
    raw_headers = c_raw.get("table_headers")
    headers = (
        tuple(str(h) for h in raw_headers) if isinstance(raw_headers, list) else ()
    )
    raw_rows = c_raw.get("table_rows")
    rows: list[tuple[str, ...]] = []
    if isinstance(raw_rows, list):
        for r in raw_rows:
            if isinstance(r, list):
                rows.append(tuple(str(cell) for cell in r))
    raw_sources = c_raw.get("sources")
    sources = tuple(str(s) for s in raw_sources) if isinstance(raw_sources, list) else ()
    raw_never = c_raw.get("never_do")
    never_do = tuple(str(x) for x in raw_never) if isinstance(raw_never, list) else ()
    raw_steps = c_raw.get("steps")
    steps = tuple(str(x) for x in raw_steps) if isinstance(raw_steps, list) else ()
    raw_fill = c_raw.get("fill_in_fields")
    fill_in = tuple(str(f) for f in raw_fill) if isinstance(raw_fill, list) else ()
    raw_deeper = c_raw.get("deeper_refs")
    deeper = tuple(str(d) for d in raw_deeper) if isinstance(raw_deeper, list) else ()
    summary = str(c_raw.get("summary") or "").strip()
    use_when = str(c_raw.get("use_when") or summary).strip()
    first_action = str(c_raw.get("first_action") or (steps[0] if steps else summary)).strip()

    return GoldenMinuteCard(
        id=cid,
        title=str(c_raw["title"]).strip(),
        category=str(c_raw.get("category") or "general").strip(),
        urgency=str(c_raw.get("urgency") or "immediate").strip(),
        sources=sources,
        summary=summary,
        never_do=never_do,
        steps=steps,
        code=str(c_raw.get("code") or cid[:4].upper()).strip(),
        module=module,
        default_selected=default_sel,
        placement=str(c_raw.get("placement") or "First-Aid Kit").strip(),
        use_when=use_when,
        first_action=first_action,
        table_headers=headers,
        table_rows=tuple(rows),
        fill_in_fields=fill_in,
        deeper_refs=deeper,
        origin=origin,
    )


def load_binder_modules_and_cards(
    binder_dir: Path,
    *,
    custom_binder_dir: Path | None = None,
) -> tuple[list[BinderModule], list[GoldenMinuteCard]]:
    cards_file = binder_dir / "cards.toml"
    if not cards_file.is_file():
        return ([], [])
    raw = tomllib.loads(cards_file.read_text(encoding="utf-8"))
    modules: list[BinderModule] = []
    default_mod_on: dict[str, bool] = {}
    for m_raw in raw.get("modules", []):
        mid = validate_safe_slug(str(m_raw["id"]), "module.id")
        def_on = bool(m_raw.get("default_on", False))
        default_mod_on[mid] = def_on
        modules.append(
            BinderModule(
                id=mid,
                label=str(m_raw["label"]).strip(),
                default_on=def_on,
            )
        )

    seen_ids: set[str] = set()
    cards: list[GoldenMinuteCard] = []
    for c_raw in raw.get("cards", []):
        card = _parse_single_card(c_raw, origin="builtin", default_mod_on=default_mod_on)
        if card.id in seen_ids:
            raise ValueError(f"Duplicate binder card id: {card.id!r}")
        seen_ids.add(card.id)
        cards.append(card)

    if custom_binder_dir is not None:
        custom_file = custom_binder_dir / "custom_cards.toml"
        if custom_file.is_file():
            custom_raw = tomllib.loads(custom_file.read_text(encoding="utf-8"))
            custom_cards: list[GoldenMinuteCard] = []
            for c_raw in custom_raw.get("cards", []):
                c_copy = dict(c_raw)
                c_copy.setdefault("module", "local")
                c_copy.setdefault("code", "LOC")
                card = _parse_single_card(
                    c_copy, origin="household", default_mod_on={"local": True}
                )
                if not card.id.startswith("local-"):
                    raise ValueError(
                        f"Custom household card id {card.id!r} in {custom_file} must start with 'local-'"
                    )
                if card.id in seen_ids:
                    raise ValueError(f"Duplicate custom binder card id: {card.id!r}")
                seen_ids.add(card.id)
                custom_cards.append(card)
            if custom_cards:
                modules.insert(
                    0,
                    BinderModule(
                        id="local",
                        label="My Household Custom Cards",
                        default_on=True,
                    ),
                )
                cards = [*custom_cards, *cards]

    if not modules and cards:
        modules.append(
            BinderModule(id="core", label="Core Emergency Cards", default_on=True)
        )
    return (modules, cards)


def load_golden_minute_cards(
    binder_dir: Path,
    *,
    custom_binder_dir: Path | None = None,
) -> list[GoldenMinuteCard]:
    _, cards = load_binder_modules_and_cards(binder_dir, custom_binder_dir=custom_binder_dir)
    return cards


def load_lockfile(lockfile_path: Path) -> dict[str, LockEntry]:
    if not lockfile_path.is_file():
        return {}
    raw = json.loads(lockfile_path.read_text(encoding="utf-8"))
    entries: dict[str, LockEntry] = {}
    for doc_id, item in raw.get("artifacts", {}).items():
        sha = str(item["sha256"]).lower()
        if not SHA256_RE.match(sha):
            raise ValueError(f"Corrupt lockfile sha256 for {doc_id}: {sha!r}")
        entries[doc_id] = LockEntry(
            doc_id=doc_id,
            pack_id=str(item["pack_id"]),
            relpath=str(item["relpath"]),
            sha256=sha,
            size_bytes=int(item["size_bytes"]),
            resolved_url=str(item.get("resolved_url") or ""),
        )
    return entries


def save_lockfile(lockfile_path: Path, entries: dict[str, LockEntry]) -> None:
    lockfile_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "artifacts": {
            doc_id: {
                "pack_id": entry.pack_id,
                "relpath": entry.relpath,
                "sha256": entry.sha256,
                "size_bytes": entry.size_bytes,
                **({"resolved_url": entry.resolved_url} if entry.resolved_url else {}),
            }
            for doc_id, entry in sorted(entries.items())
        },
    }
    tmp_path = lockfile_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_path.replace(lockfile_path)
