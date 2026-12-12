"""Tests for Stormlamp's three operating modes (none/local/hybrid), landmarks.json, and clean-room scrub."""

from __future__ import annotations

import http.server
import json
import re
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from stormlamp.cli import main as cli_main
from stormlamp.config import load_settings, repo_root, split_llm_base_url
from stormlamp.ingest import ingest_corpus
from stormlamp.llm_client import ClinicalLLMClient
from stormlamp.manifest import load_golden_minute_cards, load_manifest
from stormlamp.maps import (
    discover_pmtiles_archives,
    load_map_gazetteer,
    lookup_offline_map_landmarks,
)
from stormlamp.search import HashedClinicalEmbedder, HybridCorpusSearcher
from stormlamp.server import (
    FORCE_OFFLINE_MODEL_ID,
    NAVIGATOR_MODEL_ID,
    OFFLINE_SEARCH_MODEL_ID,
    create_app,
)
from stormlamp.web_agent import (
    SSRFBlockedError,
    resolve_public_http_target,
    save_document_to_custom_library,
)


def test_cleanroom_scrub_has_zero_personal_host_or_legacy_identifiers() -> None:
    """Enforce zero hardcoded host home paths, private LAN domains, or live secrets in repo."""
    root = repo_root()
    forbidden_patterns: tuple[tuple[str, re.Pattern[str]], ...] = (
        ("home_arpa", re.compile(r"home\.arpa", re.IGNORECASE)),
        ("hardcoded_linux_home", re.compile(r"/home/[a-z][a-z0-9_-]{1,24}/")),
        ("hardcoded_macos_home", re.compile(r"/Users/[A-Za-z][A-Za-z0-9_-]{1,24}/")),
        ("openrouter_live_key", re.compile(r"\bsk-or-v1-[A-Za-z0-9]{20,}")),
        ("openai_live_key", re.compile(r"\bsk-proj-[A-Za-z0-9_-]{20,}")),
        ("hf_live_token", re.compile(r"\bhf_[A-Za-z0-9]{20,}")),
    )

    skip_dirs = {".git", ".venv", ".pytest_cache", ".mypy_cache", ".ruff_cache", "__pycache__"}
    skip_vendor_js = {"maplibre-gl.js", "maplibre-gl.css", "pmtiles.js", "basemaps.js"}
    binary_exts = {".png", ".webp", ".pbf", ".pdf", ".zim", ".pmtiles", ".sqlite"}

    candidate_paths: list[Path] = []
    if (root / ".git").exists():
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            check=True,
            capture_output=True,
        )
        for raw_rel in proc.stdout.decode("utf-8", errors="surrogateescape").split("\0"):
            if raw_rel:
                candidate_paths.append(root / raw_rel)
    else:
        candidate_paths = sorted(root.rglob("*"))

    violations: list[str] = []
    for path in sorted(candidate_paths):
        if (
            any(part in skip_dirs or part.endswith(".egg-info") for part in path.parts)
            or not path.is_file()
        ):
            continue
        if path.name == ".env" or (
            path.name.startswith(".env.") and path.name != ".env.example"
        ):
            continue
        if path.name in skip_vendor_js or path.suffix.lower() in binary_exts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

        rel = path.relative_to(root).as_posix()
        for label, pat in forbidden_patterns:
            m = pat.search(text)
            if m is not None:
                line_no = text[: m.start()].count("\n") + 1
                # Never print matched substring so accidental local secrets are not echoed in logs
                violations.append(f"{rel}:{line_no} matched {label}")

    assert violations == [], "Clean-room leak guard failed:\n" + "\n".join(violations)

    # Verify third-party redistribution notices exist in both repo root and wheel package data
    for notice_path in (
        root / "THIRD_PARTY_NOTICES.md",
        root / "src" / "stormlamp" / "static" / "maps" / "THIRD_PARTY_NOTICES.md",
    ):
        assert notice_path.is_file(), f"Missing {notice_path}"
        notice_txt = notice_path.read_text(encoding="utf-8")
        assert "MapLibre contributors" in notice_txt
        assert "Protomaps LLC" in notice_txt
        assert "SIL OPEN FONT LICENSE Version 1.1" in notice_txt


def test_externalized_landmarks_json_empty_default_example_and_hot_reload(tmp_path: Path) -> None:
    root = repo_root()
    example_file = root / "examples" / "landmarks.example.json"
    assert example_file.is_file()

    # 1. Empty maps_dir returns 0 landmarks cleanly (no personal defaults baked into Python)
    empty_maps = tmp_path / "maps-empty"
    empty_maps.mkdir()
    empty_out = lookup_offline_map_landmarks(maps_dir=empty_maps)
    assert empty_out["landmarks"] == []
    assert empty_out["landmarks_configured"] is False

    # 2. Copying `examples/landmarks.example.json` populates landmarks, jumps, and categories
    lm_dest = empty_maps / "landmarks.json"
    lm_dest.write_text(example_file.read_text(encoding="utf-8"), encoding="utf-8")
    loaded = load_map_gazetteer(empty_maps)
    assert len(loaded.landmarks) == 4
    assert len(loaded.quick_jumps) == 2

    # 3. Editing `landmarks.json` reloads automatically without process restart
    custom_data = json.loads(lm_dest.read_text(encoding="utf-8"))
    custom_data["landmarks"].append(
        {
            "id": "custom-vet-24h",
            "name": "Mountain Valley 24/7 Vet ER",
            "category": "emergency_vet",
            "region": "metro",
            "lat": 39.7500,
            "lon": -105.0000,
            "default_zoom": 15.0,
            "summary": "24/7 emergency animal trauma care.",
        }
    )
    lm_dest.write_text(json.dumps(custom_data, indent=2), encoding="utf-8")
    reloaded = lookup_offline_map_landmarks(query="Mountain Valley", maps_dir=empty_maps)
    assert reloaded["landmarks_configured"] is True
    assert len(reloaded["landmarks"]) == 1
    assert reloaded["landmarks"][0]["id"] == "custom-vet-24h"

    # 4. Natural-language `region` / `category` values passed by an LLM degrade gracefully to fuzzy search
    #    instead of returning 0 landmarks when they don't match internal slugs verbatim
    fuzzy = lookup_offline_map_landmarks(
        query="Level 1",
        region="Metro Area",
        category="trauma",
        maps_dir=empty_maps,
    )
    assert fuzzy["landmarks"]
    assert fuzzy["landmarks"][0]["id"] == "example-level1-trauma"


def test_regional_pmtiles_archive_reports_header_bounds_for_the_opening_view(tmp_path: Path) -> None:
    def pmtiles_header(west: float, south: float, east: float, north: float) -> bytes:
        header = bytearray(127)
        header[:7] = b"PMTiles"
        header[7] = 3
        header[102:118] = struct.pack("<4i", *(round(v * 1e7) for v in (west, south, east, north)))
        return bytes(header)

    maps_dir = tmp_path / "maps"
    maps_dir.mkdir()
    (maps_dir / "denver.pmtiles").write_bytes(pmtiles_header(-105.35, 39.5, -104.6, 40.05))
    (maps_dir / "bad-bounds.pmtiles").write_bytes(pmtiles_header(10.0, 5.0, -10.0, 4.0))
    (maps_dir / "truncated.pmtiles").write_bytes(b"PMTiles\x03")

    by_id = {a["id"]: a for a in discover_pmtiles_archives(maps_dir)}
    assert by_id["denver"]["bounds"] == {"west": -105.35, "south": 39.5, "east": -104.6, "north": 40.05}
    assert "bounds" not in by_id["bad-bounds"]
    assert "bounds" not in by_id["truncated"]

    # The viewer opens on a regional archive's own area and "Overview" returns to it.
    viewer = (repo_root() / "src/stormlamp/static/maps/viewer.html").read_text(encoding="utf-8")
    assert "mapOptions.bounds = initBounds" in viewer
    assert "j.overview && showArchiveArea(activeArchive)" in viewer


def test_three_llm_modes_none_hybrid_failover_and_offline_search_fallback(
    sample_clinical_corpus: Path,
) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(
        manifest,
        sample_clinical_corpus,
        embedder=embedder,
        parser_backend="poppler-xml",
        dpi=150,
    )

    # --- Mode 1: `LLM_MODE=none` (Pure offline library, zero upstream HTTP calls) ---
    def _must_never_be_called(_: httpx.Request) -> httpx.Response:
        raise AssertionError("Upstream LLM should never be called when LLM_MODE=none")

    cfg_none = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "LLM_MODE": "none",
        }
    )
    tc_none = TestClient(
        create_app(
            cfg_none,
            embedder=embedder,
            llm_client=ClinicalLLMClient(
                cfg_none, http_client=httpx.Client(transport=httpx.MockTransport(_must_never_be_called))
            ),
        )
    )
    models_none = tc_none.get("/v1/models").json()
    assert models_none["stormlamp_mode"] == "none"
    assert [m["id"] for m in models_none["data"]] == [OFFLINE_SEARCH_MODEL_ID]

    # Non-streaming chat returns deterministic checklists + manual excerpts + diagram URLs
    ans_none = tc_none.post(
        "/v1/chat/completions",
        json={
            "stream": False,
            "messages": [{"role": "user", "content": "shoulder dystocia turtle sign"}],
        },
    ).json()
    msg_none = ans_none["choices"][0]["message"]["content"]
    assert "McRoberts" in msg_none
    assert "/emergency/pages/msf-eonc/page-0001.webp" in msg_none
    assert ans_none["stormlamp"]["offline_search_mode"] == "none"

    # Streaming SSE chat + Open WebUI auxiliary JSON title task also succeed in 0ms without LLM
    sse_none = tc_none.post(
        "/v1/chat/completions",
        json={
            "stream": True,
            "messages": [{"role": "user", "content": "amoxicillin 12 kg pediatric dose"}],
        },
    )
    assert sse_none.status_code == 200
    assert "msf-essential-drugs" in sse_none.text
    assert "data: [DONE]" in sse_none.text

    aux_none = tc_none.post(
        "/v1/chat/completions",
        json={
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "### Task:\nGenerate a concise title\n"
                        "<chat_history>\nUSER: hi\n</chat_history>"
                    ),
                }
            ],
        },
    ).json()
    assert json.loads(aux_none["choices"][0]["message"]["content"])["title"]

    # --- Mode 2/3: `LLM_MODE=hybrid` (Cloud primary fails -> Local LLM failover -> Offline search) ---
    def _dead_cloud_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Network is unreachable (WAN blackout)", request=req)

    local_fallback_calls: list[dict[str, Any]] = []

    def _local_ollama_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen3:14b"}]})
        if req.url.path.endswith("/chat/completions"):
            body = json.loads(req.content.decode("utf-8"))
            local_fallback_calls.append(body)
            if body.get("stream"):
                sse_chunk = {
                    "model": "qwen3:14b",
                    "choices": [
                        {
                            "delta": {"content": "Local failover: McRoberts [msf-eonc, p. 1]"},
                            "finish_reason": "stop",
                        }
                    ],
                }
                sse = f"data: {json.dumps(sse_chunk)}\n\ndata: [DONE]\n\n"
                return httpx.Response(
                    200, content=sse.encode(), headers={"content-type": "text/event-stream"}
                )
            return httpx.Response(
                200,
                json={
                    "model": "qwen3:14b",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Local failover answer [msf-eonc, p. 1]",
                            },
                            "finish_reason": "stop",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    cfg_hybrid = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "LLM_MODE": "hybrid",
            "OPENAI_BASE_URL": "https://openrouter.ai/api/v1",
            "OPENAI_MODEL": "anthropic/claude-sonnet-4",
            "FALLBACK_OPENAI_BASE_URL": "http://127.0.0.1:11434/v1",
        }
    )
    tc_hybrid = TestClient(
        create_app(
            cfg_hybrid,
            embedder=embedder,
            llm_client=ClinicalLLMClient(
                cfg_hybrid, http_client=httpx.Client(transport=httpx.MockTransport(_dead_cloud_handler))
            ),
            fallback_llm_client=ClinicalLLMClient(
                cfg_hybrid,
                base_url_override="http://127.0.0.1:11434/v1",
                http_client=httpx.Client(transport=httpx.MockTransport(_local_ollama_handler)),
            ),
        )
    )

    m_hybrid = tc_hybrid.get("/v1/models").json()
    assert m_hybrid["stormlamp_failover_active"] is True
    assert [m["id"] for m in m_hybrid["data"]] == ["qwen3:14b"]

    r_hybrid = tc_hybrid.post(
        "/v1/chat/completions",
        json={
            "model": "anthropic/claude-sonnet-4",
            "stream": False,
            "messages": [{"role": "user", "content": "shoulder dystocia"}],
        },
    ).json()
    assert r_hybrid["model"] == "qwen3:14b"
    assert r_hybrid["stormlamp"]["failover_used"] is True
    assert (
        "failed over to fallback LLM: qwen3:14b"
        in r_hybrid["choices"][0]["message"]["reasoning_content"]
    )
    assert len(local_fallback_calls) == 1

    # --- Mode 3b: Cloud-only (`LLM_MODE=cloud`, no local LLM) during blackout -> deterministic search ---
    # Also verify `LLM_MODE=cloud` ignores `FALLBACK_OPENAI_BASE_URL` (only `hybrid` enables fallback_llm)
    cfg_cloud = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "LLM_MODE": "cloud",
            "OPENAI_BASE_URL": "https://openrouter.ai/api/v1",
            "FALLBACK_OPENAI_BASE_URL": "http://127.0.0.1:11434/v1",
            "OFFLINE_SEARCH_FALLBACK": "true",
        }
    )
    tc_cloud_dark = TestClient(
        create_app(
            cfg_cloud,
            embedder=embedder,
            llm_client=ClinicalLLMClient(
                cfg_cloud, http_client=httpx.Client(transport=httpx.MockTransport(_dead_cloud_handler))
            ),
            fallback_llm_client=ClinicalLLMClient(
                cfg_cloud,
                base_url_override="http://127.0.0.1:11434/v1",
                http_client=httpx.Client(transport=httpx.MockTransport(_local_ollama_handler)),
            ),
        )
    )
    assert tc_cloud_dark.get("/healthz").json()["fallback_llm_configured"] is False
    r_cloud_dark = tc_cloud_dark.post(
        "/v1/chat/completions",
        json={
            "stream": False,
            "messages": [{"role": "user", "content": "green beans pressure canning PSI"}],
        },
    ).json()
    assert r_cloud_dark["model"] == OFFLINE_SEARCH_MODEL_ID
    assert r_cloud_dark["stormlamp"]["offline_search_mode"] == "offline_fallback"
    assert "12 PSI" in r_cloud_dark["choices"][0]["message"]["content"]
    assert len(local_fallback_calls) == 1


def test_vlm_routing_unblocked_3b_laptop_models_single_llm_base_url_and_navigator_mode(
    sample_clinical_corpus: Path,
    tmp_path: Path,
) -> None:
    """Verify 3B/custom VLMs run without 403 blocks, LLM_BASE_URL splits, and navigator works."""
    assert split_llm_base_url("https://openrouter.ai/api/v1") == (
        "https://openrouter.ai/api/v1",
        "https://openrouter.ai",
        "/api",
    )
    assert split_llm_base_url("http://host.docker.internal:11434/v1") == (
        "http://host.docker.internal:11434/v1",
        "http://host.docker.internal:11434",
        "",
    )
    assert split_llm_base_url("https://generativelanguage.googleapis.com/v1beta/openai") == (
        "https://generativelanguage.googleapis.com/v1beta/openai/v1",
        "https://generativelanguage.googleapis.com",
        "/v1beta/openai",
    )
    cfg_single_url = load_settings(
        overrides={
            "LLM_MODE": "hybrid",
            "LLM_BASE_URL": "https://openrouter.ai/api/v1",
            "FALLBACK_LLM_BASE_URL": "http://127.0.0.1:11434/v1",
        }
    )
    assert cfg_single_url.upstream_llm_origin == "https://openrouter.ai"
    assert cfg_single_url.upstream_llm_base_path == "/api"
    assert cfg_single_url.openai_base_url == "https://openrouter.ai/api/v1"
    assert cfg_single_url.fallback_openai_base_url == "http://127.0.0.1:11434/v1"

    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    tiny_png_url = (
        "data:image/png;base64,"
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    tiny_png_file = tmp_path / "bottle.png"
    tiny_png_file.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf"
        b"\xc0P\x0f\x00\x04\x85\x01\x80\x84\xa9\x8c!\x00\x00\x00\x00IEND\xaeB`\x82"
    )

    for vlm_entry in (
        {
            "id": "qwen/qwen2.5-vl-3b-instruct",
            "architecture": {"input_modalities": ["text", "image"]},
        },
        {
            "id": "vendor/gemma-3-27b-abliterated",
            "architecture": {"input_modalities": ["text", "image"]},
        },
    ):

        def _vlm_handler(
            req: httpx.Request, entry: dict[str, Any] = vlm_entry
        ) -> httpx.Response:
            if req.url.path.endswith("/models"):
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "Qwen3.5-27B-TextOnly",
                                "architecture": {"input_modalities": ["text"]},
                            },
                            entry,
                        ]
                    },
                )
            body = json.loads(req.content.decode("utf-8"))
            if body.get("stream"):
                sse = (
                    f'data: {{"model":"{body["model"]}","choices":[{{"delta":'
                    '{"content":"Read bottle label."},"finish_reason":"stop"}]}}\n\n'
                    "data: [DONE]\n\n"
                )
                return httpx.Response(
                    200, content=sse.encode(), headers={"content-type": "text/event-stream"}
                )
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": "Read bottle label."},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )

        cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
        llm = ClinicalLLMClient(
            cfg, http_client=httpx.Client(transport=httpx.MockTransport(_vlm_handler))
        )
        tc = TestClient(create_app(cfg, embedder=embedder, llm_client=llm))
        resp = tc.post(
            "/v1/chat/completions",
            json={
                "stream": False,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "What dose from this bottle?"},
                            {"type": "image_url", "image_url": {"url": tiny_png_url}},
                        ],
                    }
                ],
            },
        )
        assert resp.status_code == 200
        assert resp.json()["model"] == vlm_entry["id"]

        searcher = HybridCorpusSearcher(cfg.index_db_path, public_base_url="", embedder=embedder)
        cards = load_golden_minute_cards(cfg.binder_dir)
        cli_ans = llm.answer_grounded_query(
            "What dose?",
            searcher=searcher,
            cards=cards,
            image_path=tiny_png_file,
            enable_tool_loop=False,
        )
        assert cli_ans.model == vlm_entry["id"]

    # Navigator mode (`LLM_MODE=navigator`): LLM expands slang query into manual index terms,
    # returning ONLY verbatim manual excerpts + exact `/emergency/reader/...` page links!
    def _navigator_llm_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen3:4b"}]})
        return httpx.Response(
            200,
            json={
                "model": "qwen3:4b",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "green beans pressure canning 12 PSI\nbotulism low acid",
                        },
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    cfg_nav = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "LLM_MODE": "navigator",
        }
    )
    tc_nav = TestClient(
        create_app(
            cfg_nav,
            embedder=embedder,
            llm_client=ClinicalLLMClient(
                cfg_nav,
                http_client=httpx.Client(transport=httpx.MockTransport(_navigator_llm_handler)),
            ),
        )
    )
    nav_models = tc_nav.get("/v1/models").json()
    assert nav_models["data"][0]["id"] == NAVIGATOR_MODEL_ID
    nav_resp = tc_nav.post(
        "/v1/chat/completions",
        json={
            "stream": False,
            "messages": [{"role": "user", "content": "preserving garden beans safely"}],
        },
    ).json()
    assert nav_resp["model"] == NAVIGATOR_MODEL_ID
    assert nav_resp["stormlamp"]["offline_search_mode"] == "navigator"
    assert "green beans pressure canning 12 PSI" in nav_resp["stormlamp"]["rewritten_queries"]
    nav_text = nav_resp["choices"][0]["message"]["content"]
    assert "Navigator Mode" in nav_text
    assert "12 PSI" in nav_text
    assert "/emergency/reader/usda-canning-539/1" in nav_text or "/emergency/reader/" in nav_text


def test_bearer_auth_stalled_gateway_deadline_passthrough_failover_recovery_and_o_series(
    sample_clinical_corpus: Path,
) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    # 1. Real stalled HTTP server (accepts TCP immediately, stalls before sending headers)
    #    must fail over within `LLM_PROBE_TIMEOUT_SECONDS` and trip circuit breaker!
    probe_hits = 0

    class _StalledGateway(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            _ = (fmt, args)

        def do_GET(self) -> None:
            nonlocal probe_hits
            probe_hits += 1
            time.sleep(3.0)
            try:
                self.send_response(200)
                self.end_headers()
            except OSError:
                pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _StalledGateway)
    stalled_port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        cfg_stall = load_settings(
            overrides={
                "CORPUS_ROOT": str(sample_clinical_corpus),
                "LLM_MODE": "cloud",
                "OPENAI_BASE_URL": f"http://127.0.0.1:{stalled_port}/v1",
                "LLM_PROBE_TIMEOUT_SECONDS": "0.45",
                "TOOL_SERVER_API_KEY": "secret-appliance-bearer-token",
            }
        )
        tc_stall = TestClient(create_app(cfg_stall, embedder=embedder))

        # Public `/healthz` and `/emergency` work WITHOUT bearer token; `/tools`, `/mcp`, `/v1` require it!
        assert tc_stall.get("/healthz").status_code == 200
        assert tc_stall.get("/emergency").status_code == 200
        assert (
            tc_stall.post(
                "/tools/save_to_offgrid_library",
                json={"filename": "unauth.md", "markdown_content": "# nope"},
            ).status_code
            == 401
        )
        assert tc_stall.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
        assert tc_stall.get("/v1/models").status_code == 401

        auth_hdr = {"Authorization": "Bearer secret-appliance-bearer-token"}
        t_first = time.perf_counter()
        r_first = tc_stall.post(
            "/v1/chat/completions",
            headers=auth_hdr,
            json={"stream": False, "messages": [{"role": "user", "content": "shoulder dystocia"}]},
        )
        dt_first = time.perf_counter() - t_first
        assert r_first.status_code == 200
        assert dt_first < 1.5, f"Stalled gateway took {dt_first:.2f}s instead of <=0.45s probe deadline!"
        assert r_first.json()["model"] == OFFLINE_SEARCH_MODEL_ID
        assert probe_hits == 1

        # Second request during 3s outage circuit-breaker window fails over in <150ms without re-probing!
        t_second = time.perf_counter()
        r_second = tc_stall.get("/v1/models", headers=auth_hdr)
        dt_second = time.perf_counter() - t_second
        assert r_second.status_code == 200
        assert dt_second < 0.25
        assert probe_hits == 1
    finally:
        srv.shutdown()

    # 2. Caller-supplied tools failover + non-sticky recovery from `stormlamp-offline-search`
    #    + OpenAI `o3` `max_completion_tokens` translation + 401 non-failover preservation!
    primary_state = {"models_ok": False, "completions_503": False, "auth_401": False}
    seen_primary_payloads: list[dict[str, Any]] = []

    def _primary_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            if not primary_state["models_ok"]:
                raise httpx.ConnectError("primary down", request=req)
            return httpx.Response(200, json={"data": [{"id": "o3-mini"}]})
        if req.url.path.endswith("/chat/completions"):
            if primary_state["auth_401"]:
                return httpx.Response(401, json={"error": {"message": "Invalid API key"}})
            if primary_state["completions_503"]:
                return httpx.Response(503, json={"error": {"message": "overloaded"}})
            body = json.loads(req.content.decode("utf-8"))
            seen_primary_payloads.append(body)
            if "max_tokens" in body:
                return httpx.Response(
                    400,
                    json={
                        "error": {
                            "message": (
                                "Unsupported parameter: 'max_tokens' is not supported with this model. "
                                "Use 'max_completion_tokens' instead."
                            )
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "model": "o3-mini",
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": "Primary o3 answer"},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    def _fb_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen3:14b"}]})
        return httpx.Response(
            200,
            json={
                "model": "qwen3:14b",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "Fallback passthrough ok"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    cfg_rec = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "LLM_MODE": "hybrid",
            "OPENAI_BASE_URL": "https://api.openai.com/v1",
            "FALLBACK_OPENAI_BASE_URL": "http://127.0.0.1:11434/v1",
        }
    )
    tc_rec = TestClient(
        create_app(
            cfg_rec,
            embedder=embedder,
            llm_client=ClinicalLLMClient(
                cfg_rec, http_client=httpx.Client(transport=httpx.MockTransport(_primary_handler))
            ),
            fallback_llm_client=ClinicalLLMClient(
                cfg_rec,
                base_url_override="http://127.0.0.1:11434/v1",
                http_client=httpx.Client(transport=httpx.MockTransport(_fb_handler)),
            ),
        )
    )

    # Primary `/models` up, `/chat/completions` returns 503 with caller-supplied `tools` -> fails over!
    primary_state["models_ok"] = True
    primary_state["completions_503"] = True
    r_pt = tc_rec.post(
        "/v1/chat/completions",
        json={
            "stream": False,
            "tools": [{"type": "function", "function": {"name": "ext_tool", "parameters": {}}}],
            "messages": [{"role": "user", "content": "test passthrough"}],
        },
    )
    assert r_pt.status_code == 200
    assert r_pt.json()["model"] == "qwen3:14b"
    assert r_pt.json()["stormlamp"]["failover_used"] is True

    # Primary recovers; client that retained `model="stormlamp-offline-search"` recovers to `o3-mini`!
    primary_state["completions_503"] = False
    r_recovered = tc_rec.post(
        "/v1/chat/completions",
        json={
            "model": OFFLINE_SEARCH_MODEL_ID,
            "stream": False,
            "max_completion_tokens": 512,
            "messages": [{"role": "user", "content": "test recovery"}],
        },
    )
    assert r_recovered.status_code == 200
    assert r_recovered.json()["model"] == "o3-mini"
    assert seen_primary_payloads[-1]["max_completion_tokens"] == 512
    assert "max_tokens" not in seen_primary_payloads[-1]

    # Explicit `stormlamp-offline-only` forces deterministic offline search even when primary is up
    r_forced_off = tc_rec.post(
        "/v1/chat/completions",
        json={
            "model": FORCE_OFFLINE_MODEL_ID,
            "stream": False,
            "messages": [{"role": "user", "content": "shoulder dystocia"}],
        },
    )
    assert r_forced_off.status_code == 200
    assert r_forced_off.json()["model"] == OFFLINE_SEARCH_MODEL_ID

    # Upstream 401 Invalid API key MUST return 401 (never masked as offline fallback!)
    primary_state["auth_401"] = True
    r_401 = tc_rec.post(
        "/v1/chat/completions",
        json={"stream": False, "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r_401.status_code == 401

    # 3. CLI `stormlamp --llm-mode none ask` never dials upstream even when OPENAI_BASE_URL is set
    rc = cli_main(
        [
            "--corpus-root",
            str(sample_clinical_corpus),
            "--llm-mode",
            "none",
            "--base-url",
            "http://127.0.0.1:9/v1",
            "ask",
            "shoulder dystocia turtle sign",
        ]
    )
    assert rc == 0


def test_cloud_privacy_redaction_map_ranking_infinite_priority_and_ssrf_pinning(
    sample_clinical_corpus: Path,
    tmp_path: Path,
) -> None:
    # Add a private household note into local_custom_pdfs + private landmark in maps/landmarks.json
    custom_note = (
        sample_clinical_corpus / "pdfs" / "local_custom_pdfs" / "household-insulin-secret.md"
    )
    custom_note.parent.mkdir(parents=True, exist_ok=True)
    custom_note.write_text(
        "# Household Insulin Cold Chain\nKeep backup pen in basement fridge serial ZX-998877.\n",
        encoding="utf-8",
    )
    maps_dir = sample_clinical_corpus / "maps"
    maps_dir.mkdir(parents=True, exist_ok=True)
    lm_path = maps_dir / "landmarks.json"
    lm_path.write_text(
        json.dumps(
            {
                "archive_views": {"metro": {"priority": 1}},
                "landmarks": [
                    {
                        "id": "shelter-near",
                        "name": "Winter Shelter",
                        "category": "fire_refuge",
                        "region": "north_county",
                        "lat": 38.001,
                        "lon": -122.001,
                        "summary": "Warming shelter.",
                    },
                    {
                        "id": "south-trauma",
                        "name": "South County Trauma Center",
                        "category": "trauma_hospital",
                        "region": "south_county",
                        "lat": 38.015,
                        "lon": -122.001,
                        "summary": "Adult Level 2 trauma.",
                    },
                    {
                        "id": "north-trauma",
                        "name": "North County Level 1 Trauma",
                        "category": "trauma_hospital",
                        "region": "north_county",
                        "lat": 38.045,
                        "lon": -122.001,
                        "summary": "24/7 Level 1 trauma center.",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    # 1. Category + region constraints apply strictly BEFORE distance ranking!
    ranked = lookup_offline_map_landmarks(
        category="trauma",
        region="North County",
        origin_lat=38.000,
        origin_lon=-122.001,
        maps_dir=maps_dir,
    )
    assert [row["id"] for row in ranked["landmarks"]] == ["north-trauma"]

    # Query `"er"` must NOT substring-match `"shelter"`!
    er_only = lookup_offline_map_landmarks(category="ER", maps_dir=maps_dir)
    assert {row["id"] for row in er_only["landmarks"]} == {"north-trauma", "south-trauma"}

    # 2. Cloud LLM tool calls redact `local_custom_pdfs` and `landmarks.json` by default!
    cloud_tool_inputs: list[str] = []

    def _cloud_tool_agent(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "anthropic/claude-sonnet-4"}]})
        body = json.loads(req.content.decode("utf-8"))
        msgs = body["messages"]
        tool_msgs = [m for m in msgs if m.get("role") == "tool"]
        if not tool_msgs:
            return httpx.Response(
                200,
                json={
                    "model": "anthropic/claude-sonnet-4",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "c1",
                                        "type": "function",
                                        "function": {
                                            "name": "search_library",
                                            "arguments": '{"query":"ZX-998877 insulin"}',
                                        },
                                    },
                                    {
                                        "id": "c2",
                                        "type": "function",
                                        "function": {
                                            "name": "lookup_offline_map",
                                            "arguments": '{"category":"trauma"}',
                                        },
                                    },
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                },
            )
        cloud_tool_inputs.extend(str(m.get("content", "")) for m in tool_msgs)
        return httpx.Response(
            200,
            json={
                "model": "anthropic/claude-sonnet-4",
                "choices": [{"message": {"role": "assistant", "content": "Done"}, "finish_reason": "stop"}],
            },
        )

    cfg_cloud_priv = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "LLM_MODE": "cloud",
            "OPENAI_BASE_URL": "https://openrouter.ai/api/v1",
        }
    )
    tc_priv = TestClient(
        create_app(
            cfg_cloud_priv,
            embedder=embedder,
            llm_client=ClinicalLLMClient(
                cfg_cloud_priv, http_client=httpx.Client(transport=httpx.MockTransport(_cloud_tool_agent))
            ),
        )
    )
    r_priv = tc_priv.post(
        "/v1/chat/completions",
        json={"stream": False, "messages": [{"role": "user", "content": "Where is insulin?"}]},
    )
    assert r_priv.status_code == 200
    joined_cloud_ctx = "\n".join(cloud_tool_inputs)
    assert "ZX-998877" not in joined_cloud_ctx
    assert "North County Level 1 Trauma" not in joined_cloud_ctx
    assert "Privacy guard" in joined_cloud_ctx or "privacy_redacted" in joined_cloud_ctx

    # 3. `1e999` priority in `landmarks.json` never crashes `/healthz`, and malformed JSON hot-reload
    #    retains last valid landmarks while reporting `landmarks_error`!
    raw_inf_json = lm_path.read_text(encoding="utf-8").replace('"priority": 1', '"priority": 1e999')
    lm_path.write_text(raw_inf_json, encoding="utf-8")
    hz_inf = tc_priv.get("/healthz")
    assert hz_inf.status_code == 200
    assert hz_inf.json()["landmarks_count"] == 3
    assert hz_inf.json()["landmarks_error"] is None

    lm_path.write_text("{broken json syntax!!!", encoding="utf-8")
    hz_bad = tc_priv.get("/healthz")
    assert hz_bad.status_code == 200
    assert hz_bad.json()["landmarks_count"] == 3
    assert "Malformed landmarks.json" in (hz_bad.json()["landmarks_error"] or "")

    # 4. SSRF pinned-IP resolver dials exact validated IP literal and blocks private redirect hops!
    fake_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]
    with patch("stormlamp.web_agent.socket.getaddrinfo", return_value=fake_addrinfo):
        pinned = resolve_public_http_target("https://example.org/manual.pdf?v=1")
    assert pinned.pinned_ip == "93.184.215.14"
    assert pinned.pinned_url == "https://93.184.215.14/manual.pdf?v=1"
    assert pinned.host_header == "example.org"

    class _RedirectToLoopbackHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            _ = (fmt, args)

        def do_GET(self) -> None:
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:8080/secret.md")
            self.end_headers()

    redir_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _RedirectToLoopbackHandler)
    redir_port = redir_srv.server_address[1]
    threading.Thread(target=redir_srv.serve_forever, daemon=True).start()
    try:
        # Simulate public DNS resolving to our test listener on hop 1, then hop 2 redirects to 127.0.0.1
        first_hop = resolve_public_http_target

        def _fake_resolve(u: str) -> Any:
            if u.startswith("http://public.example/"):
                from stormlamp.web_agent import PinnedPublicTarget

                return PinnedPublicTarget(
                    original_url=u,
                    pinned_url=f"http://127.0.0.1:{redir_port}/start.md",
                    scheme="http",
                    host="public.example",
                    host_header="public.example",
                    port=redir_port,
                    pinned_ip="93.184.215.14",
                )
            return first_hop(u)

        with (
            patch("stormlamp.web_agent.resolve_public_http_target", side_effect=_fake_resolve),
            pytest.raises(SSRFBlockedError),
        ):
            save_document_to_custom_library(
                tmp_path / "ssrf-corpus",
                filename="test-redir.md",
                source_url="http://public.example/start.md",
            )
    finally:
        redir_srv.shutdown()
