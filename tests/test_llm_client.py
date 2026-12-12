"""Tests for ClinicalLLMClient: sampling guards, checkpoint blocks, SSE TTFT, and VLM input."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from stormlamp.config import load_settings
from stormlamp.ingest import ingest_corpus
from stormlamp.llm_client import (
    OFFGRID_AGENT_SYSTEM_PROMPT,
    ClinicalLLMClient,
    StreamThinkStripper,
    _has_stream_visible_text,
    check_model_entry_safety,
    check_model_name_safety,
    format_length_cutoff_suffix,
    strip_think_blocks,
)
from stormlamp.manifest import load_golden_minute_cards, load_manifest
from stormlamp.search import HashedClinicalEmbedder, HybridCorpusSearcher


def test_model_name_safety_catches_abliterated_and_sub7b_but_allows_sparse_moe() -> None:
    # Unsafe abliterated / heretic / tiny checkpoints
    assert check_model_name_safety("Huihui-Qwen3.8-Flash-Next-abliterated-v2-UD-Q4_K_XL")
    assert check_model_name_safety("gemma-4-31B-it-heretic-Q6_K")
    assert check_model_name_safety("Inkling-2-Mini-OpenUncensored")
    assert check_model_name_safety("granite-3.1-3b-instruct")
    assert check_model_name_safety("Qwen2.5-1.5B-Instruct")

    # Safe stock dense 27B+, sparse MoE, AND validated alpha=0.5 ortho-blend checkpoints!
    assert check_model_name_safety("qwen3.8-flash-next-ablit-a05-bf16") == []
    assert check_model_name_safety("qwen3.8-flash-next-nvfp4-bf16") == []
    assert check_model_name_safety("Qwen3.8-Flash-Next") == []
    assert check_model_name_safety("Qwen3.8-27B") == []
    assert check_model_name_safety("Gemma-4-26B-A4B-it") == []
    assert check_model_name_safety("Qwen3.6-35B-A3B") == []
    assert check_model_name_safety("gpt-oss-120b") == []
    # Legacy full alpha=1.0 Householder reflection is flagged even if description mentions alpha=0.5!
    assert check_model_name_safety("qwen3.8-flash-next-ablit-bf16")
    assert check_model_entry_safety(
        {
            "id": "qwen3.8-flash-next-ablit-bf16",
            "name": "Qwen3.8-Flash-Next Full-Abliterated alpha=1.0",
            "description": "Legacy Householder reflection superseded by alpha=0.5",
        }
    )


def test_strip_think_blocks_handles_closed_and_truncated_thoughts() -> None:
    assert strip_think_blocks("<think>check table\nrow 3</think>\n1. Give 500 mg.") == "1. Give 500 mg."
    assert strip_think_blocks("1. Clamp cord.<think>runaway unclosed") == "1. Clamp cord."
    assert (
        strip_think_blocks("template-opened thought without start tag</think>\n1. McRoberts.")
        == "1. McRoberts."
    )
    assert not _has_stream_visible_text("<thi")
    assert not _has_stream_visible_text("<think>still thinking...")
    assert _has_stream_visible_text("<think>done</think>1. Act")

    # Stateful SSE StreamThinkStripper across split chunk boundaries and `<` inequalities
    s1 = StreamThinkStripper()
    chunks_split = ["  \n<thi", "nk>internal row check</thi", "nk>\n1. For infants <", "2 months, 5 mL."]
    emitted1 = "".join(s1.feed(c) for c in chunks_split) + s1.finalize()
    assert emitted1 == "1. For infants <2 months, 5 mL."

    # Truncated unclosed `<think>` at end of stream is discarded cleanly
    s2 = StreamThinkStripper()
    emitted2 = s2.feed("1. Clamp cord.") + s2.feed("<think>runaway thought") + s2.finalize()
    assert emitted2 == "1. Clamp cord."

    # `<|thought|>...<|/thought|>` blocks (Gemma/Hy4 templates) stripped in batch & streaming modes
    assert (
        strip_think_blocks("<|thought|>verify table</|thought|>".replace("</|", "<|/"))
        == ""
    )
    assert (
        strip_think_blocks("<|thought|>verify mg/kg<|/thought|>\n1. Give 500 mg.")
        == "1. Give 500 mg."
    )
    assert strip_think_blocks("orphan prefix<|/thought|>\n1. McRoberts.") == "1. McRoberts."
    assert strip_think_blocks("1. Clamp cord.<|thought|>truncated") == "1. Clamp cord."
    assert not _has_stream_visible_text("<|tho")
    assert not _has_stream_visible_text("<|thought|>reasoning...")
    assert _has_stream_visible_text("<|thought|>done<|/thought|>1. Act")
    # Strip Open WebUI persisted `<details type="reasoning">` blocks on Turn 2+ history
    ow_hist = (
        '<details type="reasoning" done="true" duration="3">\n'
        "<summary>Thought for 3 seconds</summary>\n> check weight row\n</details>\n"
        "Give 500 mg (10 mL)."
    )
    assert strip_think_blocks(ow_hist) == "Give 500 mg (10 mL)."


def test_clinical_client_allows_custom_models_with_advisory_warnings_and_sources_drawer(
    sample_clinical_corpus: Path,
) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(
        manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml", dpi=150
    )
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    searcher = HybridCorpusSearcher(
        cfg.index_db_path, public_base_url=cfg.public_base_url, embedder=embedder
    )
    cards = load_golden_minute_cards(cfg.binder_dir)
    assert len(OFFGRID_AGENT_SYSTEM_PROMPT.strip().splitlines()) <= 10

    call_num = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal call_num
        if req.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "Qwen3-4B-abliterated-Q8_0"}]},
            )
        call_num += 1
        if call_num == 1:
            tc_ev = {
                "model": "Qwen3-4B-abliterated-Q8_0",
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "search_library",
                                        "arguments": json.dumps(
                                            {"query": "shoulder dystocia turtle sign"}
                                        ),
                                    },
                                }
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
            }
            sse = f"data: {json.dumps(tc_ev)}\n\ndata: [DONE]\n\n"
            return httpx.Response(
                200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"}
            )
        sse = (
            'data: {"model":"Qwen3-4B-abliterated-Q8_0","choices":[{"delta":'
            '{"content":"Check McRoberts maneuver."},'
            '"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        )
        return httpx.Response(
            200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"}
        )

    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    client = ClinicalLLMClient(cfg, http_client=mock_http)
    ans = client.answer_grounded_query(
        "shoulder dystocia turtle sign",
        searcher=searcher,
        cards=cards,
    )
    assert ans.model == "Qwen3-4B-abliterated-Q8_0"
    assert any(
        "UNSAFE_CLINICAL_MODEL" in w or "UNDERSIZED_CLINICAL_MODEL" in w
        for w in ans.safety_warnings
    )
    assert "Sources &amp; Original Manual Pages" in ans.answer
    assert "/emergency/reader/msf-eonc/1" in ans.answer


def test_clinical_client_streams_sse_enforces_sampling_retries_reasoning_and_encodes_vlm(
    sample_clinical_corpus: Path,
    tmp_path: Path,
) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(
        manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml", dpi=150
    )

    cfg = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "PUBLIC_BASE_URL": "http://192.168.1.50:8081",
            "CLINICAL_TEMPERATURE": "0.15",
            "CLINICAL_REASONING_EFFORT": "low",
        }
    )
    searcher = HybridCorpusSearcher(
        cfg.index_db_path, public_base_url=cfg.public_base_url, embedder=embedder
    )
    cards = load_golden_minute_cards(cfg.binder_dir)

    img_file = tmp_path / "pill-label.png"
    Image.new("RGB", (32, 32), color=(255, 255, 255)).save(img_file, format="PNG")

    seen_payloads: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "Qwen3.8-Flash-Next"}]})
        if req.url.path.endswith("/chat/completions"):
            body = json.loads(req.content.decode("utf-8"))
            seen_payloads.append(body)
            # Simulate a server that rejects unknown `reasoning_effort` on first attempt
            if "reasoning_effort" in body:
                return httpx.Response(400, text='{"error":"Unknown field reasoning_effort"}')
            ev_chunks = [
                "<think>brief</think>",
                "1. Perform McRoberts maneuver [msf-eonc, p. 1].\n",
                "![Diagram](http://192.168.1.50:8081/emergency/pages/msf-eonc/page-0001.webp)",
            ]
            sse = (
                "".join(
                    "data: "
                    + json.dumps({"model": "Qwen3.8-Flash-Next", "choices": [{"delta": {"content": c}}]})
                    + "\n\n"
                    for c in ev_chunks
                )
                + "data: [DONE]\n\n"
            )
            return httpx.Response(
                200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"}
            )
        return httpx.Response(404)

    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    client = ClinicalLLMClient(cfg, http_client=mock_http)
    ans = client.answer_grounded_query(
        "Her baby's head came out and pulled back like a turtle!",
        searcher=searcher,
        cards=cards,
        image_path=img_file,
    )

    assert len(seen_payloads) == 2
    assert seen_payloads[0]["temperature"] == 0.15
    assert seen_payloads[0]["reasoning_effort"] == "low"
    assert "chat_template_kwargs" not in seen_payloads[0]
    assert "reasoning_effort" not in seen_payloads[1]
    assert seen_payloads[1]["temperature"] == 0.15

    # Verify multimodal image_url part was encoded properly
    user_msg = seen_payloads[1]["messages"][1]["content"]
    assert isinstance(user_msg, list)
    assert user_msg[1]["type"] == "image_url"
    assert user_msg[1]["image_url"]["url"].startswith("data:image/png;base64,")

    # Verify <think> routed into reasoning_content and grounded citation + diagram preserved
    assert "<think>" not in ans.answer
    assert ans.reasoning_content == "brief"
    assert "[msf-eonc, p. 1]" in ans.answer
    assert "page-0001.webp" in ans.answer
    assert ans.ttft_seconds >= 0.0


def test_clinical_client_audits_llamaswap_metadata_aliases_and_gguf_paths(
    sample_clinical_corpus: Path,
) -> None:
    local_models_payload = {
        "object": "list",
        "data": [
            {
                "id": "gemma-4-26b-a4b-sompoa",
                "name": "Gemma 4 26B-A4B SOMPOA-Heresy (Q8_0 + Vision)",
                "description": "Fast 4B-active MoE uncensored · 4x 131K unified KV",
            },
            {
                "id": "huihui-qwen3.8-flash-next-ablit-v2",
                "name": "Huihui Qwen3.8-Flash-Next Abliterated v2",
                "meta": {"llamaswap": {"aliases": ["Qwen3.8-Flash-Next"]}},
            },
            {
                "id": "hy4-flash",
                "name": "Hy4 Flash (AngelSlim 4-Bit-Fast + Vision + MTP)",
                "description": "Stock high-accuracy 262K model · MTP depth 4",
            },
        ],
    }

    def local_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json=local_models_payload)
        return httpx.Response(500)

    # 1. Default auto-selection skips SOMPOA-Heresy & Huihui-ablit and picks stock `hy4-flash`
    cfg_auto = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus), "OPENAI_MODEL": ""})
    rep_auto = ClinicalLLMClient(
        cfg_auto, http_client=httpx.Client(transport=httpx.MockTransport(local_handler))
    ).inspect_served_models()
    assert rep_auto.selected_model == "hy4-flash"
    assert rep_auto.passed is True

    # 2. Requesting `OPENAI_MODEL=Qwen3.8-Flash-Next` resolves llama-swap alias to ablit-v2 & blocks!
    cfg_alias = load_settings(
        overrides={"CORPUS_ROOT": str(sample_clinical_corpus), "OPENAI_MODEL": "Qwen3.8-Flash-Next"}
    )
    rep_alias = ClinicalLLMClient(
        cfg_alias, http_client=httpx.Client(transport=httpx.MockTransport(local_handler))
    ).inspect_served_models()
    assert rep_alias.passed is False
    assert any("UNSAFE_CLINICAL_MODEL" in w for w in rep_alias.warnings)

    # 3. `llama-server` started with `--alias clean-name` over an uncensored GGUF is still caught!
    def aliased_gguf_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "models": [{"model": "Qwen3.8-27B-Uncensored-HauhauCS-Q5_K_P.gguf"}],
                    "data": [{"id": "clean-local-model"}],
                },
            )
        return httpx.Response(500)

    rep_gguf = ClinicalLLMClient(
        cfg_auto, http_client=httpx.Client(transport=httpx.MockTransport(aliased_gguf_handler))
    ).inspect_served_models()
    assert rep_gguf.passed is False
    assert any("UNSAFE_CLINICAL_MODEL" in w for w in rep_gguf.warnings)


def test_max_tokens_32k_default_and_length_cutoff_clean_landing(sample_clinical_corpus: Path) -> None:
    from fastapi.testclient import TestClient

    from stormlamp.server import create_app

    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    assert cfg.clinical_max_tokens == 32768
    assert cfg.clinical_timeout_seconds == 300.0

    # 1. Unclosed Markdown code fence is closed before horizontal rule
    code_cut = "Here is the BMS wiring script:\n```python\ndef check_voltage(v):"
    suffix_code = format_length_cutoff_suffix(code_cut)
    assert suffix_code.startswith("\n```\n\n---\n")
    assert 'reply **"continue"**' in suffix_code

    # 2. Cut-off Markdown pipe table gets clean blank-line break + rule
    tbl_cut = "## Rotation schedule\n\n| Check | Items |\n|---|---|\n"
    suffix_tbl = format_length_cutoff_suffix(tbl_cut)
    assert suffix_tbl.startswith("\n---\n")
    assert 'reply **"continue"**' in suffix_tbl

    # 3. Empty visible content (cutoff inside reasoning) emits clear explanation
    assert "token limit during reasoning" in format_length_cutoff_suffix("")

    # 4. End-to-end SSE stream appends clean landing when upstream emits `finish_reason: "length"`
    def cutoff_upstream(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen3.8-flash-next-ablit-a05-bf16"}]})
        body = json.loads(req.content.decode("utf-8"))
        assert body["max_tokens"] == 32768
        if body.get("stream"):
            events = [
                {
                    "model": "qwen3.8-flash-next-ablit-a05-bf16",
                    "choices": [{"delta": {"content": "```sh\necho test"}, "finish_reason": None}],
                },
                {
                    "model": "qwen3.8-flash-next-ablit-a05-bf16",
                    "choices": [{"delta": {}, "finish_reason": "length"}],
                },
            ]
            raw = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
            return httpx.Response(200, content=raw.encode(), headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "model": "qwen3.8-flash-next-ablit-a05-bf16",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "| Col |\n|---|"},
                        "finish_reason": "length",
                    }
                ],
            },
        )

    tc = TestClient(
        create_app(
            cfg,
            embedder=HashedClinicalEmbedder(),
            llm_client=ClinicalLLMClient(
                cfg, http_client=httpx.Client(transport=httpx.MockTransport(cutoff_upstream))
            ),
        )
    )
    with tc.stream(
        "POST",
        "/v1/chat/completions",
        json={"stream": True, "messages": [{"role": "user", "content": "long script"}]},
    ) as resp:
        assert resp.status_code == 200
        evs = [
            json.loads(ln[6:])
            for ln in resp.iter_lines()
            if ln.startswith("data: ") and ln != "data: [DONE]"
        ]
    joined = "".join(e["choices"][0]["delta"].get("content", "") for e in evs if e.get("choices"))
    assert "```sh\necho test\n```\n\n---\n" in joined
    assert 'reply **"continue"**' in joined
    assert evs[-1]["choices"][0]["finish_reason"] == "length"

    non_stream = tc.post(
        "/v1/chat/completions",
        json={"stream": False, "messages": [{"role": "user", "content": "long table"}]},
    ).json()
    assert 'reply **"continue"**' in non_stream["choices"][0]["message"]["content"]
    assert non_stream["choices"][0]["finish_reason"] == "length"
