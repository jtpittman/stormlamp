"""Zero-CDN offline vector map catalog, configurable emergency gazetteer, and haversine/bearing tools."""

from __future__ import annotations

import json
import math
import re
import struct
import threading
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from stormlamp.config import repo_root

LANDMARKS_FILENAME = "landmarks.json"

DEFAULT_MAP_CATEGORIES: dict[str, dict[str, str]] = {
    "trauma_hospital": {"label": "Trauma / ER", "color": "#ef4444"},
    "obstetrics_hospital": {"label": "OB / NICU", "color": "#ec4899"},
    "emergency_vet": {"label": "24/7 Vet", "color": "#f59e0b"},
    "fire_refuge": {"label": "Refuge / Staging", "color": "#22c55e"},
    "maritime_evac": {"label": "Water / Evac", "color": "#3b82f6"},
    "water_comms": {"label": "Radio / Water", "color": "#a855f7"},
    "regional_hub": {"label": "Regional Hub", "color": "#14b8a6"},
}

CATEGORY_SYNONYM_MAP: dict[str, tuple[str, ...]] = {
    "trauma_hospital": ("trauma", "er", "ed", "emergency_room", "hospital", "medical_center"),
    "obstetrics_hospital": (
        "ob",
        "obstetric",
        "obstetrics",
        "maternity",
        "labor",
        "delivery",
        "nicu",
        "perinatal",
        "birth",
    ),
    "emergency_vet": ("vet", "veterinary", "veterinarian", "animal", "pet", "pets"),
    "fire_refuge": ("refuge", "fire", "wildfire", "shelter", "staging", "evac_staging"),
    "maritime_evac": ("ferry", "maritime", "boat", "landing", "harbor", "pier", "waterfront"),
    "water_comms": (
        "radio",
        "repeater",
        "simplex",
        "comms",
        "water",
        "ham",
        "gmrs",
        "vhf",
        "uhf",
    ),
    "regional_hub": ("hub", "regional_hub", "evacuation_hub"),
}

_REGION_FILLER_WORDS = frozenset({"area", "region", "zone", "corridor", "the", "in", "near"})
_WORD_RE = re.compile(r"[a-z0-9]+")

DEFAULT_MAP_VIEW: dict[str, float] = {
    "lat": 39.50,
    "lon": -98.35,
    "zoom": 3.8,
}


@dataclass(frozen=True, slots=True)
class EmergencyLandmark:
    id: str
    name: str
    category: str
    region: str
    lat: float
    lon: float
    default_zoom: float
    summary: str


@dataclass(frozen=True, slots=True)
class MapGazetteerConfig:
    default_view: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_MAP_VIEW))
    quick_jumps: list[dict[str, Any]] = field(default_factory=list)
    archive_views: dict[str, dict[str, Any]] = field(default_factory=dict)
    categories: dict[str, dict[str, str]] = field(
        default_factory=lambda: {k: dict(v) for k, v in DEFAULT_MAP_CATEGORIES.items()}
    )
    landmarks: tuple[EmergencyLandmark, ...] = ()
    source_path: str | None = None
    last_error: str | None = None


_GAZETTEER_LOCK = threading.Lock()
_GAZETTEER_CACHE: dict[Path, tuple[int, int, MapGazetteerConfig]] = {}

_CARDINAL_16: tuple[str, ...] = (
    "N",
    "NNE",
    "NE",
    "ENE",
    "E",
    "ESE",
    "SE",
    "SSE",
    "S",
    "SSW",
    "SW",
    "WSW",
    "W",
    "WNW",
    "NW",
    "NNW",
)


def _finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError, OverflowError):
        return None
    return num if math.isfinite(num) else None


def _bounded_int(val: Any, *, lo: int = -100_000, hi: int = 100_000) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, float) and not math.isfinite(val):
        return None
    try:
        num = int(val)
    except (TypeError, ValueError, OverflowError):
        return None
    return max(lo, min(hi, num))


def _word_set(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.lower()))


def resolve_bundled_maps_static_dir() -> Path:
    """Return bundled `static/maps` directory across wheel, editable, and Docker `/app` layouts."""
    pkg_dir = (Path(__file__).resolve().parent / "static" / "maps").resolve()
    if pkg_dir.is_dir():
        return pkg_dir
    fallback = (repo_root() / "src" / "stormlamp" / "static" / "maps").resolve()
    return fallback


def _parse_gazetteer_dict(raw: dict[str, Any], *, source_path: str | None = None) -> MapGazetteerConfig:
    default_view = dict(DEFAULT_MAP_VIEW)
    raw_dv = raw.get("default_view")
    if isinstance(raw_dv, dict):
        lat = _finite_float(raw_dv.get("lat"))
        lon = _finite_float(raw_dv.get("lon"))
        zoom = _finite_float(raw_dv.get("zoom", 11.0))
        if (
            lat is not None
            and lon is not None
            and zoom is not None
            and -90.0 <= lat <= 90.0
            and -180.0 <= lon <= 180.0
            and 1.0 <= zoom <= 20.0
        ):
            default_view = {"lat": lat, "lon": lon, "zoom": zoom}

    quick_jumps: list[dict[str, Any]] = []
    raw_jumps = raw.get("quick_jumps")
    if isinstance(raw_jumps, list):
        for item in raw_jumps[:16]:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or "").strip()
            if not label:
                continue
            lat = _finite_float(item.get("lat"))
            lon = _finite_float(item.get("lon"))
            zoom = _finite_float(item.get("zoom", 11.0))
            if (
                lat is not None
                and lon is not None
                and zoom is not None
                and -90.0 <= lat <= 90.0
                and -180.0 <= lon <= 180.0
                and 1.0 <= zoom <= 22.0
            ):
                quick_jumps.append({"label": label[:40], "lat": lat, "lon": lon, "zoom": zoom})

    archive_views: dict[str, dict[str, Any]] = {}
    raw_av = raw.get("archive_views")
    if isinstance(raw_av, dict):
        for stem_key, vinfo in raw_av.items():
            if not isinstance(stem_key, str) or not isinstance(vinfo, dict):
                continue
            entry: dict[str, Any] = {}
            if "priority" in vinfo:
                prio = _bounded_int(vinfo.get("priority"))
                if prio is not None:
                    entry["priority"] = prio
            if "lat" in vinfo and "lon" in vinfo:
                lat = _finite_float(vinfo.get("lat"))
                lon = _finite_float(vinfo.get("lon"))
                zoom = _finite_float(vinfo.get("zoom", 11.0))
                if (
                    lat is not None
                    and lon is not None
                    and zoom is not None
                    and -90.0 <= lat <= 90.0
                    and -180.0 <= lon <= 180.0
                ):
                    entry["lat"] = lat
                    entry["lon"] = lon
                    entry["zoom"] = zoom
            if entry:
                archive_views[stem_key.strip().lower()] = entry

    categories: dict[str, dict[str, str]] = {k: dict(v) for k, v in DEFAULT_MAP_CATEGORIES.items()}
    raw_cats = raw.get("categories")
    if isinstance(raw_cats, dict):
        for cat_id, cmeta in raw_cats.items():
            cid = str(cat_id).strip().lower()
            if not cid or not isinstance(cmeta, dict):
                continue
            label = str(cmeta.get("label") or cid.replace("_", " ").title()).strip()[:32]
            color = str(cmeta.get("color") or "#ef4444").strip()[:16]
            if not color.startswith("#"):
                color = "#ef4444"
            categories[cid] = {"label": label, "color": color}

    parsed_landmarks: list[EmergencyLandmark] = []
    raw_lms = raw.get("landmarks")
    if isinstance(raw_lms, list):
        for idx, lm_item in enumerate(raw_lms[:500]):
            if not isinstance(lm_item, dict):
                continue
            name = str(lm_item.get("name") or "").strip()
            if not name:
                continue
            lat = _finite_float(lm_item.get("lat"))
            lon = _finite_float(lm_item.get("lon"))
            dz = _finite_float(lm_item.get("default_zoom", 14.5))
            if (
                lat is None
                or lon is None
                or dz is None
                or not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0 and 1.0 <= dz <= 22.0)
            ):
                continue
            lm_id = str(lm_item.get("id") or f"landmark-{idx + 1}").strip()
            cat = str(lm_item.get("category") or "regional_hub").strip().lower()
            reg = str(lm_item.get("region") or "local").strip().lower()
            summary = str(lm_item.get("summary") or "").strip()
            if cat not in categories:
                categories[cat] = {"label": cat.replace("_", " ").title()[:32], "color": "#ef4444"}
            parsed_landmarks.append(
                EmergencyLandmark(
                    id=lm_id,
                    name=name,
                    category=cat,
                    region=reg,
                    lat=lat,
                    lon=lon,
                    default_zoom=dz,
                    summary=summary,
                )
            )

    return MapGazetteerConfig(
        default_view=default_view,
        quick_jumps=quick_jumps,
        archive_views=archive_views,
        categories=categories,
        landmarks=tuple(parsed_landmarks),
        source_path=source_path,
        last_error=None,
    )


def _fallback_with_error(cache_key: Path, err_msg: str) -> MapGazetteerConfig:
    with _GAZETTEER_LOCK:
        cached = _GAZETTEER_CACHE.get(cache_key)
        if cached is not None:
            return replace(cached[2], last_error=err_msg)
    return MapGazetteerConfig(last_error=err_msg)


def load_map_gazetteer(maps_dir: Path | None) -> MapGazetteerConfig:
    """Load `$CORPUS_ROOT/maps/landmarks.json` with mtime caching and last-known-good fallback."""
    if maps_dir is None:
        return MapGazetteerConfig()

    try:
        resolved_base = maps_dir.resolve()
    except OSError as exc:
        return MapGazetteerConfig(last_error=f"Cannot resolve maps directory: {exc}")

    raw_candidate = resolved_base / LANDMARKS_FILENAME
    if not raw_candidate.exists() and not raw_candidate.is_symlink():
        return MapGazetteerConfig()

    try:
        lm_file = raw_candidate.resolve()
        if not lm_file.is_relative_to(resolved_base):
            return _fallback_with_error(
                raw_candidate,
                f"{LANDMARKS_FILENAME} symlink resolves outside maps directory",
            )
        if not lm_file.is_file():
            return _fallback_with_error(
                raw_candidate,
                f"{LANDMARKS_FILENAME} is not a regular file",
            )
        st = lm_file.stat()
    except OSError as exc:
        return _fallback_with_error(raw_candidate, f"Cannot stat {LANDMARKS_FILENAME}: {exc}")

    with _GAZETTEER_LOCK:
        cached = _GAZETTEER_CACHE.get(raw_candidate)
        if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]

    try:
        raw_obj = json.loads(lm_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return _fallback_with_error(raw_candidate, f"Malformed {LANDMARKS_FILENAME}: {exc}")

    if not isinstance(raw_obj, dict):
        return _fallback_with_error(
            raw_candidate,
            f"Malformed {LANDMARKS_FILENAME}: top-level JSON value must be an object",
        )

    cfg = _parse_gazetteer_dict(raw_obj, source_path=str(lm_file))
    with _GAZETTEER_LOCK:
        if len(_GAZETTEER_CACHE) > 32:
            _GAZETTEER_CACHE.clear()
        _GAZETTEER_CACHE[raw_candidate] = (st.st_mtime_ns, st.st_size, cfg)
    return cfg


def read_pmtiles_bounds(path: Path) -> dict[str, float] | None:
    """Return the west/south/east/north bounds stored in a PMTiles v3 header, if valid."""
    try:
        with path.open("rb") as fh:
            header = fh.read(127)
    except OSError:
        return None
    if len(header) < 127 or not header.startswith(b"PMTiles") or header[7] != 3:
        return None
    west, south, east, north = (v / 1e7 for v in struct.unpack("<4i", header[102:118]))
    if not (-180.0 <= west < east <= 180.0 and -90.0 <= south < north <= 90.0):
        return None
    return {"west": west, "south": south, "east": east, "north": north}


def discover_pmtiles_archives(
    maps_dir: Path,
    *,
    public_base_url: str = "",
    archive_views: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Find valid `.pmtiles` vector basemap archives in `/corpus/maps` and `/corpus/maps/*/`."""
    resolved_base = maps_dir.resolve()
    if not resolved_base.is_dir():
        return []

    candidates: list[Path] = []
    for pattern in ("*.pmtiles", "*/*.pmtiles"):
        for path in sorted(resolved_base.glob(pattern)):
            if not path.is_file() or path.name.startswith("."):
                continue
            try:
                rp = path.resolve()
                if not rp.is_relative_to(resolved_base):
                    continue
                with rp.open("rb") as fh:
                    if not fh.read(7).startswith(b"PMTiles"):
                        continue
            except OSError:
                continue
            candidates.append(rp)

    views = archive_views or {}

    def _match_view(stem_low: str) -> dict[str, Any] | None:
        if stem_low in views:
            return views[stem_low]
        for key, val in views.items():
            if key and key in stem_low:
                return val
        return None

    def _priority(p: Path) -> tuple[int, str]:
        stem = p.stem.lower()
        matched = _match_view(stem)
        if matched is not None and isinstance(matched.get("priority"), int):
            return (int(matched["priority"]), p.name)
        if "planet" in stem or "world" in stem or "north-america" in stem or "europe" in stem:
            return (0, p.name)
        return (10, p.name)

    seen: set[Path] = set()
    ordered: list[Path] = []
    for p in sorted(candidates, key=_priority):
        if p not in seen:
            seen.add(p)
            ordered.append(p)

    prefix = public_base_url.rstrip("/")
    out: list[dict[str, Any]] = []
    for p in ordered:
        rel = p.relative_to(resolved_base).as_posix()
        sz = p.stat().st_size
        entry: dict[str, Any] = {
            "id": p.stem,
            "filename": p.name,
            "rel_path": rel,
            "size_bytes": sz,
            "size_mb": round(sz / (1024 * 1024), 1),
            "tile_url": f"{prefix}/emergency/maps/tiles/{rel}",
        }
        matched_view = _match_view(p.stem.lower())
        if matched_view is not None and "lat" in matched_view and "lon" in matched_view:
            entry["view"] = {
                "lat": matched_view["lat"],
                "lon": matched_view["lon"],
                "zoom": matched_view.get("zoom", 11.0),
            }
        bounds = read_pmtiles_bounds(p)
        if bounds is not None:
            entry["bounds"] = bounds
        out.append(entry)
    return out


def haversine_km_and_bearing(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> tuple[float, float, str]:
    """Compute `(distance_km, initial_bearing_deg, cardinal_16)` between two WGS84 points."""
    r_earth_km = 6371.0088
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    dist_km = r_earth_km * c

    y = math.sin(dlambda) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlambda)
    brng = (math.degrees(math.atan2(y, x)) + 360.0) % 360.0
    card = _CARDINAL_16[int((brng + 11.25) // 22.5) % 16]
    return (dist_km, brng, card)


def _resolve_matching_categories(
    cat_filter: str,
    known_cats: set[str],
    categories_meta: dict[str, dict[str, str]],
) -> set[str]:
    norm_slug = re.sub(r"[^a-z0-9]+", "_", cat_filter.lower()).strip("_")
    if norm_slug in known_cats:
        return {norm_slug}

    cat_words = _word_set(cat_filter)
    matched: set[str] = set()
    for cid in known_cats:
        aliases = set(CATEGORY_SYNONYM_MAP.get(cid, ()))
        alias_words: set[str] = set()
        for al in aliases:
            if "_" not in al:
                alias_words.add(al)
        label_words = _word_set(categories_meta.get(cid, {}).get("label", ""))
        slug_words = _word_set(cid)
        if (
            norm_slug in aliases
            or (cat_words and (cat_words & alias_words))
            or (cat_words and cat_words <= (slug_words | label_words | alias_words))
        ):
            matched.add(cid)
    return matched


def _filter_by_region(
    landmarks: list[EmergencyLandmark],
    reg_filter: str,
) -> list[EmergencyLandmark]:
    norm_slug = re.sub(r"[^a-z0-9]+", "_", reg_filter.lower()).strip("_")
    exact = [lm for lm in landmarks if lm.region == norm_slug]
    if exact:
        return exact

    raw_words = [w for w in _WORD_RE.findall(reg_filter.lower()) if w not in _REGION_FILLER_WORDS]
    if not raw_words:
        raw_words = _WORD_RE.findall(reg_filter.lower())
    if not raw_words:
        return landmarks

    req_set = set(raw_words)
    by_region_words = [lm for lm in landmarks if req_set <= _word_set(lm.region)]
    if by_region_words:
        return by_region_words

    return [
        lm
        for lm in landmarks
        if req_set <= _word_set(f"{lm.region} {lm.name} {lm.summary}")
    ]


def _count_whole_word_query_hits(q_tokens: list[str], haystack_words: set[str]) -> int:
    hits = 0
    for tok in q_tokens:
        if tok in haystack_words or (
            len(tok) >= 4 and any(w.startswith(tok) for w in haystack_words)
        ):
            hits += 1
    return hits


def lookup_offline_map_landmarks(
    *,
    query: str = "",
    category: str | None = None,
    region: str | None = None,
    origin_lat: float | None = None,
    origin_lon: float | None = None,
    maps_dir: Path | None = None,
    public_base_url: str = "",
    limit: int = 12,
    landmarks_override: tuple[EmergencyLandmark, ...] | None = None,
) -> dict[str, Any]:
    """Search offline emergency landmarks from `landmarks.json` and compute optional distance/bearing."""
    gaz = load_map_gazetteer(maps_dir)
    source_landmarks = list(landmarks_override if landmarks_override is not None else gaz.landmarks)

    q_tokens = _WORD_RE.findall(query.lower())
    cat_filter = (category or "").strip()
    reg_filter = (region or "").strip()
    prefix = public_base_url.rstrip("/")

    known_cats = {lm.category for lm in source_landmarks}
    known_regs = {lm.region for lm in source_landmarks}

    candidates = source_landmarks
    if cat_filter and candidates:
        matched_cats = _resolve_matching_categories(cat_filter, known_cats, gaz.categories)
        if matched_cats:
            candidates = [lm for lm in candidates if lm.category in matched_cats]
        else:
            cat_words = _word_set(cat_filter)
            candidates = [
                lm
                for lm in candidates
                if cat_words and cat_words <= _word_set(f"{lm.category} {lm.name} {lm.summary}")
            ]

    if reg_filter and candidates:
        candidates = _filter_by_region(candidates, reg_filter)

    scored: list[tuple[tuple[float, float, str], dict[str, Any]]] = []
    for lm in candidates:
        haystack_words = _word_set(f"{lm.id} {lm.name} {lm.category} {lm.region} {lm.summary}")
        if q_tokens:
            hits = _count_whole_word_query_hits(q_tokens, haystack_words)
            if hits == 0:
                continue
        else:
            hits = 1

        entry = asdict(lm)
        entry["map_url"] = f"{prefix}/emergency/maps#{lm.default_zoom:.1f}/{lm.lat:.4f}/{lm.lon:.4f}"

        if (
            origin_lat is not None
            and origin_lon is not None
            and math.isfinite(origin_lat)
            and math.isfinite(origin_lon)
        ):
            dist_km, brng, card = haversine_km_and_bearing(origin_lat, origin_lon, lm.lat, lm.lon)
            dist_mi = dist_km * 0.621371
            entry["distance_km"] = round(dist_km, 2)
            entry["distance_miles"] = round(dist_mi, 2)
            entry["bearing_deg"] = round(brng, 1)
            entry["bearing_cardinal"] = card
            entry["est_walk_minutes"] = max(1, round((dist_mi * 1.3) / 3.0 * 60.0))
            entry["est_bike_wagon_minutes"] = max(1, round((dist_mi * 1.3) / 6.5 * 60.0))
            sort_key = (dist_km, -float(hits), lm.name.lower())
        else:
            sort_key = (-float(hits), 0.0, lm.name.lower())

        scored.append((sort_key, entry))

    scored.sort(key=lambda item: item[0])
    archives = (
        discover_pmtiles_archives(
            maps_dir,
            public_base_url=public_base_url,
            archive_views=gaz.archive_views,
        )
        if maps_dir is not None
        else []
    )
    out: dict[str, Any] = {
        "viewer_url": f"{prefix}/emergency/maps",
        "landmarks_configured": bool(source_landmarks),
        "landmarks_error": gaz.last_error,
        "available_regions": sorted(known_regs),
        "available_categories": sorted(known_cats),
        "default_view": gaz.default_view,
        "quick_jumps": gaz.quick_jumps,
        "categories": gaz.categories,
        "available_pmtiles": archives,
        "landmarks": [row for _, row in scored[: max(1, min(limit, 200))]],
    }
    return out
