"""Tests for Phase 1 UX unification and Phase 2 native chat, profiles, and admin panel."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from stormlamp.chat_store import ChatStoreReadOnlyError, HouseholdChatStore
from stormlamp.config import load_settings
from stormlamp.ingest import ingest_corpus
from stormlamp.llm_client import ClinicalLLMClient, extract_model_load_state
from stormlamp.manifest import load_manifest
from stormlamp.search import HashedClinicalEmbedder
from stormlamp.server import create_app


def _make_mock_llm_transport(
    seen_payloads: list[dict[str, Any]],
) -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [
                        {
                            "id": "qwen3-local-8b",
                            "name": "Qwen3 Local 8B",
                            "status": {"value": "unloaded"},
                        },
                        {
                            "id": "gemma-vision-12b",
                            "name": "Gemma Vision 12B (Multimodal)",
                            "status": {"value": "loaded"},
                        },
                    ],
                },
            )
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            seen_payloads.append(body)
            model_id = str(body.get("model") or "qwen3-local-8b")
            # First agent turn without tool outputs: call search_library once, then answer.
            msgs = body.get("messages") or []
            has_tool_result = any(isinstance(m, dict) and m.get("role") == "tool" for m in msgs)
            if not has_tool_result and body.get("tools"):
                sse_tool = (
                    "data: "
                    + json.dumps(
                        {
                            "id": "chatcmpl-tool1",
                            "object": "chat.completion.chunk",
                            "model": model_id,
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {
                                        "reasoning_content": "Checking EPA water table first.",
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "id": "call_w1",
                                                "type": "function",
                                                "function": {
                                                    "name": "search_library",
                                                    "arguments": json.dumps(
                                                        {"query": "bleach water"}
                                                    ),
                                                },
                                            }
                                        ],
                                    },
                                    "finish_reason": "tool_calls",
                                }
                            ],
                        }
                    )
                    + "\n\ndata: [DONE]\n\n"
                )
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/event-stream"},
                    content=sse_tool.encode("utf-8"),
                )

            sse_final = (
                "data: "
                + json.dumps(
                    {
                        "id": "chatcmpl-ans1",
                        "object": "chat.completion.chunk",
                        "model": model_id,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "content": (
                                        "<think>Confirming drops per gallon.</think>"
                                        "Add **8 drops (0.4 mL)** of 6% unscented bleach per gallon "
                                        "of clear water [tier0:B1]."
                                    )
                                },
                                "finish_reason": "stop",
                            }
                        ],
                    }
                )
                + "\n\ndata: [DONE]\n\n"
            )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=sse_final.encode("utf-8"),
            )
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(_handler)


def test_phase1_unified_nav_quick_cards_prep_parity_and_guide_search(
    sample_clinical_corpus: Path,
) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))

    # 1. /emergency has strict CSP, "Preparing ahead of time?" bar, Card B1 table, and Card H1 SVG
    home_resp = tc.get("/emergency")
    assert home_resp.status_code == 200
    assert "Content-Security-Policy" in home_resp.headers
    home = home_resp.text
    assert "Preparing ahead of time?" in home
    assert 'href="/emergency/plan">Make Stay &amp; Leave Plans &rarr;</a>' in home
    assert '<table class="card-ref-table">' in home
    assert '<div class="card-diagram"' in home
    assert 'id="nav-menu-toggle"' in home

    # 2. Searching "bleach water" returns Card B1 (with table) and Stay/Gear guides, NOT Burn Care (C4)
    search_resp = tc.get("/emergency/search", params={"q": "bleach water"})
    assert search_resp.status_code == 200
    assert "Content-Security-Policy" in search_resp.headers
    s_html = search_resp.text
    assert 'id="water-ors"' in s_html
    assert '<table class="card-ref-table">' in s_html
    assert '>C4</span>' not in s_html
    assert 'id="matching-guides"' in s_html

    # 3. The AI's library search leaves out the plan and Gear pages: the chat answers from
    #    the library only.
    tool_resp = tc.post("/tools/search_library", json={"query": "go bag evacuation cash"})
    assert tool_resp.status_code == 200
    tool_json = tool_resp.json()
    assert "plan_and_gear_guides" not in tool_json
    assert "[guide:" not in tool_json["wrapped_context"]

    # 4. /emergency/prep includes gear.toml component specs, link-free Go Bag Sources (10),
    #    and a single <h1>. It has no button that carries the household's list into the chat.
    prep_resp = tc.get("/emergency/prep")
    assert prep_resp.status_code == 200
    prep_html = prep_resp.text
    assert prep_html.count("<h1") == 1
    assert "btn-open-chat" not in prep_html and "/emergency/chat?prefill" not in prep_html
    assert 'href="/emergency/leave">Make your Leave Plan &rarr;</a>' in prep_html
    assert "Sources (10)</summary>" in prep_html
    assert "Human Rights Watch: Mariupol report" in prep_html
    assert '"components":[' in prep_html
    assert "http://" not in prep_html and "https://" not in prep_html

    # 5. /emergency/binder and /emergency/maps carry strict CSP headers and unified nav
    binder_resp = tc.get("/emergency/binder")
    assert binder_resp.status_code == 200
    assert "Content-Security-Policy" in binder_resp.headers
    assert "applySituationDefaults" in binder_resp.text

    maps_resp = tc.get("/emergency/maps")
    assert maps_resp.status_code == 200
    assert "Content-Security-Policy" in maps_resp.headers
    assert 'href="/emergency/chat">AI Chat</a>' in maps_resp.text

    # 6. /emergency/reader carries "Ask AI" handoff link without exposing raw [doc_id, p. N]
    reader_resp = tc.get("/emergency/reader/msf-eonc/1")
    assert reader_resp.status_code == 200
    assert 'href="/emergency/chat?q=' in reader_resp.text
    assert "[msf-eonc, p. 1]" not in reader_resp.text


def test_household_chat_store_profiles_threads_and_readonly_fallback(tmp_path: Path) -> None:
    db_path = tmp_path / "index" / "chats.sqlite"
    store = HouseholdChatStore(db_path)
    assert store.is_writable() is True

    # Shared profile is seeded automatically and cannot be deleted
    profs = store.list_profiles()
    assert len(profs) == 1
    assert profs[0]["id"] == "shared" and profs[0]["is_shared"] is True
    with pytest.raises(ValueError, match="Shared"):
        store.delete_profile("shared")

    mom = store.create_profile("Mom")
    assert mom["name"] == "Mom" and mom["is_shared"] is False
    with pytest.raises(ValueError, match="already exists"):
        store.create_profile("mom")

    th = store.create_thread(profile_id=mom["id"], model="qwen3-local-8b")
    assert th["title"] == "New chat"
    store.append_message(
        th["id"],
        role="user",
        content="How much bleach for 5 gallons of cloudy water?",
    )
    store.append_message(
        th["id"],
        role="assistant",
        content="Use 16 drops per gallon for cloudy water.",
        reasoning="Doubling clear-water dose for turbidity.",
        model="qwen3-local-8b",
    )

    loaded = store.get_thread(th["id"])
    assert loaded is not None
    assert "How much bleach for 5 gallons" in loaded["title"]
    assert len(loaded["messages"]) == 2
    assert loaded["messages"][1]["reasoning"] == "Doubling clear-water dose for turbidity."

    # Move thread from Mom to Shared
    moved = store.update_thread(th["id"], profile_id="shared")
    assert moved["profile_id"] == "shared"
    assert len(store.list_threads(mom["id"])) == 0
    assert len(store.list_threads("shared")) == 1

    # Read-only directory degrades cleanly without crashing reads
    ro_dir = tmp_path / "ro-index"
    ro_dir.mkdir()
    os.chmod(ro_dir, 0o555)
    try:
        ro_store = HouseholdChatStore(ro_dir / "chats.sqlite")
        if os.geteuid() != 0:
            assert ro_store.is_writable() is False
            assert ro_store.list_profiles()[0]["id"] == "shared"
            with pytest.raises(ChatStoreReadOnlyError):
                ro_store.create_profile("Dad")
    finally:
        os.chmod(ro_dir, 0o755)


def test_native_chat_sse_persistence_profiles_and_passcode_gated_admin(
    sample_clinical_corpus: Path,
) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    seen_payloads: list[dict[str, Any]] = []
    cfg = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "LLM_MODE": "local",
            "TOOL_SERVER_API_KEY": "internal-secret-token-not-in-browser",
            "ADMIN_PASSCODE": "household-admin-42",
        }
    )
    mock_http = httpx.Client(transport=_make_mock_llm_transport(seen_payloads))
    llm_client = ClinicalLLMClient(cfg, http_client=mock_http)
    app = create_app(cfg, embedder=embedder, llm_client=llm_client)

    with TestClient(app) as tc:
        # 1. /emergency/chat & /emergency/admin are zero-CDN, zero-onclick, strict-CSP, and never leak keys
        for path in ("/emergency/chat", "/emergency/admin"):
            r = tc.get(path)
            assert r.status_code == 200
            assert "Content-Security-Policy" in r.headers
            assert "http://" not in r.text and "https://" not in r.text
            assert "onclick=" not in r.text.lower()
            assert "internal-secret-token-not-in-browser" not in r.text
            assert "household-admin-42" not in r.text

        # 2. Mutating chat endpoints enforce X-Stormlamp-Chat: 1 and block cross-site Sec-Fetch-Site
        assert tc.post("/emergency/chat/api/profiles", json={"name": "Mom"}).status_code == 403
        assert (
            tc.post(
                "/emergency/chat/api/profiles",
                json={"name": "Mom"},
                headers={"X-Stormlamp-Chat": "1", "Sec-Fetch-Site": "cross-site"},
            ).status_code
            == 403
        )

        # 3. Create "Mom" profile and stream a grounded completion (with a photo)
        chat_hdrs = {"X-Stormlamp-Chat": "1"}
        prof_r = tc.post("/emergency/chat/api/profiles", json={"name": "Mom"}, headers=chat_hdrs)
        assert prof_r.status_code == 201
        mom_id = prof_r.json()["id"]

        tiny_png = (
            "data:image/png;base64,"
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        comp_r = tc.post(
            "/emergency/chat/api/completions",
            headers=chat_hdrs,
            json={
                "profile_id": mom_id,
                "message": "How much bleach disinfects 1 gallon of clear water?",
                "image_data_url": tiny_png,
            },
        )
        assert comp_r.status_code == 200
        thread_id = comp_r.headers["X-Stormlamp-Thread-Id"]
        assert thread_id
        assert "8 drops (0.4 mL)" in comp_r.text
        assert "Sources &amp; Original Manual Pages" in comp_r.text

        # Verify the multimodal image_url reached the upstream /v1 call
        assert len(seen_payloads) >= 1
        first_user_msgs = [
            m for m in seen_payloads[0]["messages"] if isinstance(m, dict) and m.get("role") == "user"
        ]
        assert "image_url" in json.dumps(first_user_msgs)
        # The chat no longer takes the household's situation from the plan pages, and a chat
        # page left open from before the update is told to reload.
        stale_r = tc.post(
            "/emergency/chat/api/completions",
            headers=chat_hdrs,
            json={"profile_id": mom_id, "message": "hi", "household_context": "2 adults"},
        )
        assert stale_r.status_code == 422
        assert "Reload the page" in stale_r.json()["detail"]

        # 4. Simulate a second device opening Mom's profile via bootstrap + thread fetch
        boot_r = tc.get(
            "/emergency/chat/api/bootstrap",
            params={"profile_id": mom_id},
            headers=chat_hdrs,
        )
        assert boot_r.status_code == 200
        boot = boot_r.json()
        assert boot["active_profile_id"] == mom_id
        assert len(boot["threads"]) == 1
        assert boot["threads"][0]["id"] == thread_id

        th_r = tc.get(f"/emergency/chat/api/threads/{thread_id}", headers=chat_hdrs)
        assert th_r.status_code == 200
        th_data = th_r.json()
        assert len(th_data["messages"]) == 2
        assert th_data["messages"][0]["image_data_url"] == tiny_png
        assert "8 drops (0.4 mL)" in th_data["messages"][1]["content"]
        assert "Confirming drops per gallon." in th_data["messages"][1]["reasoning"]

        # 5. /emergency/admin/api/* requires ADMIN_PASSCODE, saves default_model, and cleans up
        assert tc.get("/emergency/admin/api/status", headers=chat_hdrs).status_code == 401
        bad_admin = {**chat_hdrs, "X-Stormlamp-Admin-Key": "wrong-passcode"}
        assert tc.get("/emergency/admin/api/status", headers=bad_admin).status_code == 401

        admin_hdrs = {**chat_hdrs, "X-Stormlamp-Admin-Key": "household-admin-42"}
        st_r = tc.get("/emergency/admin/api/status", headers=admin_hdrs)
        assert st_r.status_code == 200
        st = st_r.json()
        assert st["upstream_reachable"] is True
        assert st["passcode_configured"] is True
        assert st["documents"] >= 4

        set_r = tc.post(
            "/emergency/admin/api/settings",
            headers=admin_hdrs,
            json={"default_model": "gemma-vision-12b"},
        )
        assert set_r.status_code == 200
        assert set_r.json()["default_model"] == "gemma-vision-12b"

        # Subsequent chat turn with model="" automatically uses saved default_model
        seen_payloads.clear()
        comp2 = tc.post(
            "/emergency/chat/api/completions",
            headers=chat_hdrs,
            json={
                "profile_id": "shared",
                "model": "",
                "message": "Check water disinfection steps.",
            },
        )
        assert comp2.status_code == 200
        assert seen_payloads[0]["model"] == "gemma-vision-12b"

        # Clear Mom's threads and delete Mom's profile via admin API
        clr_r = tc.delete(
            "/emergency/admin/api/threads",
            params={"profile_id": mom_id},
            headers=admin_hdrs,
        )
        assert clr_r.status_code == 200 and clr_r.json()["deleted"] == 1
        del_prof_r = tc.delete(f"/emergency/admin/api/profiles/{mom_id}", headers=admin_hdrs)
        assert del_prof_r.status_code == 200

        # UI copy never uses the ambiguous "Auto (top available model)" label
        assert "Auto (top available model)" not in tc.get("/emergency/chat").text
        assert "Auto (top available model)" not in tc.get("/emergency/admin").text
        assert boot["resolved_default_model"] == "gemma-vision-12b"
        assert boot["default_model_source"] == "loaded"
        by_id = {m["id"]: m for m in boot["models"]}
        assert by_id["gemma-vision-12b"]["load_state"] == "loaded"
        assert by_id["qwen3-local-8b"]["load_state"] == "unloaded"


def test_extract_model_load_state_handles_standard_and_router_fields() -> None:
    assert extract_model_load_state({"id": "gpt-4.1"}) == ""
    assert extract_model_load_state({"id": "qwen2.5:14b", "object": "model"}) == ""
    assert extract_model_load_state({"id": "m1", "status": {"value": "loaded"}}) == "loaded"
    assert extract_model_load_state({"id": "m2", "status": {"value": "loading"}}) == "loading"
    assert extract_model_load_state({"id": "m3", "status": {"value": "unloaded"}}) == "unloaded"
    assert extract_model_load_state({"id": "m4", "state": "loaded"}) == "loaded"
    assert extract_model_load_state({"id": "m5", "state": "not-loaded"}) == "unloaded"
    assert extract_model_load_state({"id": "m6", "loaded": True}) == "loaded"
    assert extract_model_load_state({"id": "m7", "loaded": False}) == "unloaded"


def test_slice1_quick_cards_fast_mode_cold_model_fallback_drawer_strip_and_nested_pmtiles(
    sample_clinical_corpus: Path,
) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    # Place a nested .pmtiles file inside maps/<pack>/ to verify recursive admin status discovery
    nested_pm = sample_clinical_corpus / "maps" / "tier2_regional" / "metro-basemap.pmtiles"
    nested_pm.parent.mkdir(parents=True, exist_ok=True)
    nested_pm.write_bytes(b"PMTiles\x03" + b"\x00" * 128)

    seen_payloads: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [
                        {
                            "id": "broken-tp2-122b",
                            "name": "Broken TP2 122B",
                            "status": {"value": "unloaded"},
                        },
                        {
                            "id": "ready-local-27b",
                            "name": "Ready Local 27B",
                            "status": {"value": "loaded"},
                        },
                    ],
                },
            )
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            seen_payloads.append(body)
            model_id = str(body.get("model") or "")
            if model_id == "broken-tp2-122b":
                return httpx.Response(
                    502,
                    json={"error": {"message": "child llama-server exited during tensor-parallel init"}},
                )
            # Simulate a model that echoes a fake <details> Sources drawer + stray </details> tag
            echoed_content = (
                "Mix **6 level teaspoons sugar** and **1/2 level teaspoon salt** per liter [tier0:B1].\n\n"
                "<details><summary>Sources &amp; Original Manual Pages</summary>\n"
                "- Fake echoed link\n</details>\n</details>"
            )
            sse = (
                "data: "
                + json.dumps(
                    {
                        "id": "chatcmpl-fast1",
                        "object": "chat.completion.chunk",
                        "model": model_id,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"content": echoed_content},
                                "finish_reason": "stop",
                            }
                        ],
                    }
                )
                + "\n\ndata: [DONE]\n\n"
            )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=sse.encode("utf-8"),
            )
        return httpx.Response(404, json={"error": "not found"})

    cfg = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "LLM_MODE": "local",
            "CLINICAL_MODEL": "broken-tp2-122b",
            "ADMIN_PASSCODE": "admin-slice1-pass",
        }
    )
    llm_client = ClinicalLLMClient(cfg, http_client=httpx.Client(transport=httpx.MockTransport(_handler)))
    app = create_app(cfg, embedder=embedder, llm_client=llm_client)

    with TestClient(app) as tc:
        chat_hdrs = {"X-Stormlamp-Chat": "1"}
        admin_hdrs = {**chat_hdrs, "X-Stormlamp-Admin-Key": "admin-slice1-pass"}

        # 1. Instant <50 ms quick-card endpoint returns C3 on acute bleeding and [] on routine prep
        qc_bleed = tc.get(
            "/emergency/chat/api/quick-cards",
            params={"q": "Deep spurting bleeding from leg wound"},
            headers=chat_hdrs,
        )
        assert qc_bleed.status_code == 200
        assert [c["code"] for c in qc_bleed.json()["cards"]] == ["C3"]

        qc_routine = tc.get(
            "/emergency/chat/api/quick-cards",
            params={"q": "How many watts does an inverter draw at idle?"},
            headers=chat_hdrs,
        )
        assert qc_routine.status_code == 200
        assert qc_routine.json()["cards"] == []

        # 2. Admin status discovers nested maps/<pack>/*.pmtiles basemaps
        st = tc.get("/emergency/admin/api/status", headers=admin_hdrs).json()
        assert "metro-basemap.pmtiles" in st["pmtiles_archives"]
        assert any(item["filename"] == "metro-basemap.pmtiles" for item in st["pmtiles_details"])

        # 3. Set admin default_model to broken-tp2-122b; verify Default (model="") in Fast mode:
        #    - sends single-pass payload with tools omitted and reasoning_effort == "none"
        #    - automatically retries loaded sibling ready-local-27b after broken-tp2-122b 502s
        #    - strips model-echoed <details> Sources drawer before persisting to SQLite
        assert (
            tc.post(
                "/emergency/admin/api/settings",
                headers=admin_hdrs,
                json={"default_model": "broken-tp2-122b"},
            ).status_code
            == 200
        )

        seen_payloads.clear()
        fast_r = tc.post(
            "/emergency/chat/api/completions",
            headers=chat_hdrs,
            json={
                "profile_id": "shared",
                "model": "",
                "depth": "fast",
                "message": "Homemade oral rehydration sugar salt mix for dehydration",
            },
        )
        assert fast_r.status_code == 200
        assert [p["model"] for p in seen_payloads] == ["broken-tp2-122b", "ready-local-27b"]
        assert "tools" not in seen_payloads[0]
        assert seen_payloads[0].get("reasoning_effort") == "none"
        assert seen_payloads[0].get("chat_template_kwargs") == {"enable_thinking": False}
        assert "RETRIEVED OFFLINE CORPUS EVIDENCE" in json.dumps(seen_payloads[0]["messages"])
        assert (
            "Default model `broken-tp2-122b` could not load; answered with `ready-local-27b`."
            in fast_r.text
        )

        thread_id = fast_r.headers["X-Stormlamp-Thread-Id"]
        saved_th = tc.get(f"/emergency/chat/api/threads/{thread_id}", headers=chat_hdrs).json()
        saved_reply = saved_th["messages"][-1]["content"]
        assert "Fake echoed link" not in saved_reply
        assert saved_reply.count("<details") == 1
        assert saved_reply.count("</details>") == 1

        # Turn 2 strips the deterministic <details> drawer from replayed assistant history
        seen_payloads.clear()
        turn2_r = tc.post(
            "/emergency/chat/api/completions",
            headers=chat_hdrs,
            json={
                "profile_id": "shared",
                "thread_id": thread_id,
                "model": "ready-local-27b",
                "depth": "fast",
                "message": "How much should an adult sip after each loose stool?",
            },
        )
        assert turn2_r.status_code == 200
        prior_assistant_msgs = [
            m["content"]
            for m in seen_payloads[0]["messages"]
            if isinstance(m, dict) and m.get("role") == "assistant"
        ]
        assert len(prior_assistant_msgs) == 1
        assert "<details" not in prior_assistant_msgs[0]
        assert "Sources & Original Manual Pages" not in prior_assistant_msgs[0]

        # 4. Explicit hand-picked broken model does NOT swap behind user's back; shows failure notice
        seen_payloads.clear()
        explicit_fail_r = tc.post(
            "/emergency/chat/api/completions",
            headers=chat_hdrs,
            json={
                "profile_id": "shared",
                "model": "broken-tp2-122b",
                "depth": "fast",
                "message": "Homemade oral rehydration sugar salt mix",
            },
        )
        assert explicit_fail_r.status_code == 200
        assert [p["model"] for p in seen_payloads] == ["broken-tp2-122b"]
        assert "Model 'broken-tp2-122b' could not load on the AI server" in explicit_fail_r.text
        assert "AI server is off" not in explicit_fail_r.text


def test_admin_pack_installer_updater_and_custom_zim_hot_reload(
    sample_clinical_corpus: Path,
    tmp_path: Path,
) -> None:
    libzim_writer = pytest.importorskip("libzim.writer")
    Creator = libzim_writer.Creator
    Hint = libzim_writer.Hint
    Item = libzim_writer.Item
    StringProvider = libzim_writer.StringProvider

    class _MiniZimItem(Item):  # type: ignore[misc]
        def __init__(self, path: str, title: str, body: str) -> None:
            super().__init__()
            self._p = path
            self._t = title
            self._b = body

        def get_path(self) -> str:
            return self._p

        def get_title(self) -> str:
            return self._t

        def get_mimetype(self) -> str:
            return "text/html"

        def get_contentprovider(self) -> Any:
            return StringProvider(self._b)

        def get_hints(self) -> dict[Any, bool]:
            return {Hint.FRONT_ARTICLE: True}

    built_zim = tmp_path / "built_vet.zim"
    with Creator(built_zim).config_indexing(True, "eng") as creator:
        creator.add_metadata("Name", "vet_first_aid")
        creator.add_metadata("Title", "Veterinary First Aid")
        creator.add_item(
            _MiniZimItem(
                "Canine_Heatstroke",
                "Canine Heatstroke",
                "<h1>Canine Heatstroke</h1>"
                "<p>Cool dog paws and groin with tepid water; avoid ice baths.</p>",
            )
        )
    zim_bytes = built_zim.read_bytes()

    def pack_transport_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/zim/vet_first_aid_2026-10.zim":
            return httpx.Response(
                200,
                content=zim_bytes,
                headers={"Content-Length": str(len(zim_bytes))},
            )
        return httpx.Response(404, text="not found")

    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    seen_payloads: list[dict[str, Any]] = []
    cfg = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "LLM_MODE": "local",
            "ADMIN_PASSCODE": "admin-pack-secret",
        }
    )
    llm_client = ClinicalLLMClient(
        cfg,
        http_client=httpx.Client(transport=_make_mock_llm_transport(seen_payloads)),
    )
    app = create_app(
        cfg,
        embedder=embedder,
        llm_client=llm_client,
        pack_http_client=httpx.Client(transport=httpx.MockTransport(pack_transport_handler)),
    )

    admin_hdrs = {
        "X-Stormlamp-Chat": "1",
        "X-Stormlamp-Upload": "1",
        "X-Stormlamp-Admin-Key": "admin-pack-secret",
    }

    with TestClient(app) as tc:
        # 1. Admin status lists content_packs with CLI commands and corpus_writable=True
        st0 = tc.get("/emergency/admin/api/status", headers=admin_hdrs)
        assert st0.status_code == 200
        st0_body = st0.json()
        assert st0_body["corpus_writable"] is True
        packs_by_id = {p["id"]: p for p in st0_body["content_packs"]}
        assert "tier0_golden_minute_binder" in packs_by_id
        assert "./stormlamp fetch --pack" in packs_by_id["tier0_golden_minute_binder"]["cli_install_cmd"]

        # 2. Install / update local:// binder pack from /emergency/admin API
        inst_r = tc.post(
            "/emergency/admin/api/packs/tier0_golden_minute_binder/install",
            headers=admin_hdrs,
            json={"update": True},
        )
        assert inst_r.status_code == 202
        pack_job_id = inst_r.json()["job_id"]
        pack_job: dict[str, Any] = {}
        for _ in range(60):
            pack_job = tc.get(
                f"/emergency/admin/api/jobs/{pack_job_id}",
                headers=admin_hdrs,
            ).json()
            if pack_job["status"] in {"ready", "error"}:
                break
            time.sleep(0.05)
        assert pack_job.get("status") == "ready", pack_job

        # 3. SSRF block on custom ZIM URL, followed by live download + zero-restart Xapian hot-reload
        assert (
            tc.post(
                "/emergency/admin/api/zims/url",
                headers=admin_hdrs,
                json={"url": "http://127.0.0.1/evil.zim"},
            ).status_code
            == 400
        )

        zim_r = tc.post(
            "/emergency/admin/api/zims/url",
            headers=admin_hdrs,
            json={
                "url": "https://93.184.216.34/zim/vet_first_aid_2026-10.zim",
                "title": "Veterinary First Aid ZIM",
            },
        )
        assert zim_r.status_code == 202
        z_job_id = zim_r.json()["job_id"]
        z_job: dict[str, Any] = {}
        for _ in range(60):
            z_job = tc.get(
                f"/emergency/admin/api/jobs/{z_job_id}",
                headers=admin_hdrs,
            ).json()
            if z_job["status"] in {"ready", "error"}:
                break
            time.sleep(0.05)
        assert z_job.get("status") == "ready", z_job

        # Verify custom ZIM is listed in admin status, written to library.xml, and searchable immediately!
        st1 = tc.get("/emergency/admin/api/status", headers=admin_hdrs).json()
        assert any(z["zim_id"] == "vet_first_aid" for z in st1["custom_zims"])
        assert "vet_first_aid" in st1["zim_archives"]
        lib_xml = (sample_clinical_corpus / "zims" / "library.xml").read_text(encoding="utf-8")
        assert "local_custom_zims/vet_first_aid.zim" in lib_xml

        enc_search = tc.get("/emergency/search", params={"q": "Canine Heatstroke tepid"})
        assert enc_search.status_code == 200
        assert "Canine Heatstroke" in enc_search.text

        # 4. Delete custom ZIM via admin API removes it cleanly and refreshes library.xml
        del_z = tc.delete("/emergency/admin/api/zims/custom/vet_first_aid", headers=admin_hdrs)
        assert del_z.status_code == 200
        st2 = tc.get("/emergency/admin/api/status", headers=admin_hdrs).json()
        assert st2["custom_zims"] == []
        assert "vet_first_aid" not in st2["zim_archives"]

