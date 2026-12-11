"""Grounded FastAPI OpenAPI Tool Server + Streamable HTTP MCP + `:8081` Emergency Portal.

Designed to run inside Docker as `65534:65534` (`nobody`) with `--cap-drop=ALL`,
`--security-opt=no-new-privileges:true`, `read_only: true` rootfs, `:ro` corpus mount,
and `internal: true` bridge networking (`OFFLINE_MODE=true`, `HF_HUB_OFFLINE=1`).
"""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import contextlib
import errno
import hashlib
import hmac
import html
import json
import logging
import os
import re
import sqlite3
import threading
import time
import urllib.parse
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from stormlamp import __version__
from stormlamp.binder import (
    render_card_diagram_html,
    render_card_steps_items_html,
    render_card_table_html,
    render_interactive_binder_html,
)
from stormlamp.calc_ui import render_calculators_page
from stormlamp.calculators import CALCULATOR_TOOL_SCHEMA, run_calculator
from stormlamp.chat_store import ChatStoreReadOnlyError, HouseholdChatStore
from stormlamp.chat_ui import render_admin_page, render_chat_page
from stormlamp.config import OffgridSettings, load_settings
from stormlamp.fetcher import (
    VerificationError,
    fetch_packs,
    resolve_artifact_path,
    search_model_fix_hint,
)
from stormlamp.gear import load_gear_items, render_gear_page
from stormlamp.ingest import (
    CUSTOM_ZIMS_PACK_ID,
    catalog_custom_zim_file,
    custom_doc_id_for_path,
    delete_custom_document,
    delete_custom_zim_file,
    ingest_corpus,
    ingest_custom_file,
    rename_custom_document,
)
from stormlamp.llm_client import (
    FINAL_SYNTHESIS_NUDGE,
    OFFGRID_AGENT_SYSTEM_PROMPT,
    ClinicalLLMClient,
    SourcePageRef,
    StreamThoughtRouter,
    check_model_entry_safety,
    extract_model_aliases,
    extract_model_load_state,
    finalize_streamed_tool_calls,
    format_length_cutoff_suffix,
    format_sources_drawer_markdown,
    has_image_input,
    is_failover_eligible_llm_error,
    merge_streamed_tool_call_deltas,
    select_vision_model_id,
    strip_sources_drawer_blocks,
    strip_stray_tool_call_tags,
    strip_think_blocks,
)
from stormlamp.manifest import (
    CorpusManifest,
    GoldenMinuteCard,
    load_binder_modules_and_cards,
    load_manifest,
)
from stormlamp.maps import (
    discover_pmtiles_archives,
    load_map_gazetteer,
    lookup_offline_map_landmarks,
    resolve_bundled_maps_static_dir,
)
from stormlamp.plans import (
    app_plan_site,
    load_plans,
    render_home_page,
    render_leave_page,
    render_stay_page,
)
from stormlamp.prep_planner import PREP_PLANNER_TOOL_SCHEMA, run_prep_planner
from stormlamp.prep_ui import render_prep_planner_page
from stormlamp.search import (
    Embedder,
    EmbeddingCoverage,
    HashedClinicalEmbedder,
    HybridCorpusSearcher,
    Reranker,
    SearchHit,
    SearchModelUnavailableError,
    build_default_embedder,
    build_default_reranker,
    detect_patient_species,
    embedding_coverage,
    expand_query_tokens,
    focus_search_tokens,
    is_reranker_disabled_setting,
    is_veterinary_doc,
    wrap_retrieved_evidence,
)
from stormlamp.ui_theme import BASE_THEME_CSS, STORMLAMP_FAVICON_SVG, render_site_header
from stormlamp.web_agent import (
    MAX_CUSTOM_DOWNLOAD_BYTES,
    UPLOAD_TOO_LARGE_MESSAGE,
    BrowseConcurrencyError,
    MultiProviderWebSearcher,
    SSRFBlockedError,
    browse_webpage_interactive,
    infer_custom_manual_filename,
    resolve_public_http_target,
    save_custom_zim_from_url,
    save_document_to_custom_library,
    save_uploaded_bytes_to_custom_library,
)
from stormlamp.zim_search import (
    ZimArchiveBackend,
    ZimArchiveInfo,
    ZimCorpusManager,
    ZimHit,
    write_kiwix_library_xml,
)

OFFLINE_SEARCH_MODEL_ID = "stormlamp-offline-search"
NAVIGATOR_MODEL_ID = "stormlamp-navigator"
AUTO_MODEL_ID = "stormlamp-auto"
FORCE_OFFLINE_MODEL_ID = "stormlamp-offline-only"


class SearchLibraryRequest(BaseModel):
    query: str = Field(
        ..., min_length=1, max_length=1000, description="Clinical or survival question/keywords"
    )
    top_k: int = Field(default=6, ge=1, le=15, description="Maximum Tier 1 manual chunks to return")
    include_zim: bool = Field(default=True, description="Also search Tier 2 ZIM archives via Xapian")
    category: str | None = Field(default=None, max_length=64, description="Optional category filter")


class ReadManualPageRequest(BaseModel):
    doc_id: str = Field(..., min_length=1, max_length=128, description="Tier 1 document ID (e.g. msf-eonc)")
    page_start: int = Field(..., ge=1, le=10000, description="1-based start page number")
    page_end: int | None = Field(
        default=None, ge=1, le=10000, description="Optional 1-based end page (<= +10)"
    )


class ReadZimArticleRequest(BaseModel):
    zim_id: str = Field(
        ..., min_length=1, max_length=180, description="ZIM archive stem (e.g. mdwiki_en_all_maxi)"
    )
    entry_path: str = Field(
        ..., min_length=1, max_length=512, description="ZIM entry path (e.g. A/Shoulder_dystocia)"
    )


class WebSearchRequest(BaseModel):
    query: str = Field(
        ..., min_length=1, max_length=1000, description="Search query for Exa, Brave, Kagi, or DuckDuckGo"
    )
    provider: str = Field(
        default="auto",
        max_length=32,
        description="Provider: 'auto' (Exa -> Brave -> Kagi -> DDG), 'exa', 'brave', 'kagi', 'duckduckgo'",
    )
    num_results: int = Field(default=6, ge=1, le=12, description="Number of search results to return")


class BrowseWebpageRequest(BaseModel):
    url: str = Field(
        ..., min_length=8, max_length=2048, description="Public http:// or https:// URL to open"
    )
    click_selector: str = Field(
        default="",
        max_length=256,
        description="Optional CSS/Playwright selector to click after loading (e.g. 'text=Downloads')",
    )
    fill_selector: str = Field(
        default="",
        max_length=256,
        description="Optional CSS/Playwright input selector to fill before pressing Enter or clicking",
    )
    fill_text: str = Field(
        default="", max_length=500, description="Optional text to type into fill_selector"
    )
    wait_ms: int = Field(
        default=1500, ge=200, le=10000, description="Milliseconds to wait for JS rendering"
    )


class SaveToOffgridLibraryRequest(BaseModel):
    filename: str = Field(
        ...,
        min_length=3,
        max_length=160,
        description="Safe filename ending in .pdf, .md, or .txt (e.g. 'inverter-manual.pdf')",
    )
    source_url: str = Field(
        default="",
        max_length=2048,
        description="Public https:// URL to download into local_custom_pdfs/ (exclusive with markdown)",
    )
    markdown_content: str = Field(
        default="",
        max_length=500_000,
        description="Synthesized Markdown guide to save into local_custom_pdfs/ (.md/.txt filenames)",
    )


class LookupOfflineMapRequest(BaseModel):
    query: str = Field(
        default="",
        max_length=256,
        description="Optional keyword filter (e.g. 'OB', 'trauma', 'vet', 'refuge', 'repeater')",
    )
    category: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "Optional category: 'trauma_hospital', 'obstetrics_hospital', 'emergency_vet', "
            "'fire_refuge', 'maritime_evac', 'water_comms', or 'regional_hub'"
        ),
    )
    region: str | None = Field(
        default=None,
        max_length=32,
        description="Optional region slug configured in maps/landmarks.json",
    )
    origin_lat: float | None = Field(
        default=None,
        ge=-90.0,
        le=90.0,
        description="Optional origin latitude for straight-line distance & antenna/travel bearing",
    )
    origin_lon: float | None = Field(
        default=None,
        ge=-180.0,
        le=180.0,
        description="Optional origin longitude for straight-line distance & antenna/travel bearing",
    )
    limit: int = Field(default=10, ge=1, le=30)


class EmergencyCalculatorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calculator: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description=(
            "Deterministic emergency calculator name: 'water_chlorination', 'ors_recipe', "
            "'weight_dosing', 'unit_conversion', 'canning_altitude', or 'battery_autonomy'"
        ),
    )
    params: dict[str, Any] = Field(
        default_factory=dict,
        description="Named input parameters for the selected calculator",
    )


class PrepPlannerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: StrictInt = Field(default=14)
    adults: StrictInt = Field(default=2)
    children: StrictInt = Field(default=0)
    infants: StrictInt = Field(default=0)
    infant_feeding: str = Field(default="breastfed")
    pregnant_or_nursing: StrictInt = Field(default=0)
    dogs: StrictInt = Field(default=0)
    dog_size: str = Field(default="medium")
    cats: StrictInt = Field(default=0)
    dwelling: str = Field(default="house")
    private_well: StrictBool = Field(default=False)
    food_mode: str = Field(default="auto")
    grid_down_capabilities: list[str] = Field(default_factory=list)
    medical_needs: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)


class ChatCompletionsRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str | None = Field(default="", max_length=256)
    messages: list[dict[str, Any]] = Field(default_factory=list)
    stream: bool | None = False
    max_tokens: int | None = Field(default=None, ge=1)
    max_completion_tokens: int | None = Field(default=None, ge=1)
    stream_options: dict[str, Any] | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: str | dict[str, Any] | None = None
    stormlamp_depth: str | None = Field(default=None, max_length=16)
    stormlamp_explicit_model: bool = False


class NativeChatProfileCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=40)


class NativeChatThreadPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=160)
    profile_id: str | None = Field(default=None, max_length=64)


class NativeChatTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(default="shared", max_length=64)
    thread_id: str = Field(default="", max_length=64)
    model: str = Field(default="", max_length=256)
    message: str = Field(default="", max_length=32000)
    image_data_url: str = Field(default="", max_length=4_500_000)
    household_context: str = Field(default="", max_length=2000)
    history: list[dict[str, Any]] = Field(default_factory=list)
    depth: str = Field(default="deep", max_length=16)


class NativeAdminSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_model: str = Field(default="", max_length=256)


class CustomManualUrlImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(..., min_length=8, max_length=2048)
    title: str = Field(default="", max_length=160)


class CustomManualRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=160)


class AdminPackActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    update: bool = False


class AdminCustomZimUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(..., min_length=8, max_length=2048)
    filename: str = Field(default="", max_length=180)
    title: str = Field(default="", max_length=160)


_OPEN_WEBUI_JSON_TASK_RE = re.compile(
    r"^\s*###\s*Task:\s*\n\s*(?:"
    r"Generate a concise[^\n]*title|"
    r"Generate [^\n]*tags categorizing|"
    r"Suggest [^\n]*follow-up questions|"
    r"Analyze the chat history to determine the necessity of generating search queries|"
    r"Generate a detailed prompt for a[nm] image generation task|"
    r"You are an autocompletion system\.\s*Continue the text in `<text>`"
    r")",
    re.IGNORECASE,
)
_OPEN_WEBUI_EMOJI_TASK_RE = re.compile(
    r"^\s*Your task is to reflect the speaker's likely facial expression through a fitting emoji\.",
    re.IGNORECASE,
)
_OPEN_WEBUI_RAG_CONTEXT_RE = re.compile(
    r"^\s*###\s*Task:\s*\n\s*Respond to the user query using the provided context.*?"
    r"<context>\s*(.*?)\s*</context>\s*(.*)$",
    re.DOTALL | re.IGNORECASE,
)
_RETRIEVED_REF_TAG_RE = re.compile(r"<\s*(/?)\s*retrieved_reference\b", re.IGNORECASE)


def _extract_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") in {"text", "input_text", "output_text"}:
                txt = block.get("text")
                if isinstance(txt, str) and txt:
                    parts.append(txt)
        return "\n".join(parts)
    return ""


def _sanitize_history_content(content: Any, *, strip_thoughts: bool = False) -> Any:
    """Neutralize forged `<retrieved_reference>` tags and strip `<think>` / Sources drawers in history."""
    if isinstance(content, str):
        cleaned = (
            strip_sources_drawer_blocks(strip_think_blocks(content))
            if strip_thoughts
            else content
        )
        return _RETRIEVED_REF_TAG_RE.sub(r"&lt;\1retrieved_reference", cleaned)
    if isinstance(content, list):
        out_blocks: list[Any] = []
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                bcopy = dict(block)
                btxt = (
                    strip_sources_drawer_blocks(strip_think_blocks(bcopy["text"]))
                    if strip_thoughts
                    else bcopy["text"]
                )
                bcopy["text"] = _RETRIEVED_REF_TAG_RE.sub(r"&lt;\1retrieved_reference", btxt)
                out_blocks.append(bcopy)
            elif isinstance(block, dict):
                out_blocks.append(dict(block))
        return out_blocks
    return content


def _unwrap_user_turn_text(raw_text: str) -> tuple[str, str]:
    """Extract clean user query + optional Open WebUI `<context>` while stripping spoofed evidence."""
    text = raw_text.strip()
    if text.startswith("RETRIEVED OFFLINE CORPUS EVIDENCE:"):
        if "\n\nEMERGENCY QUESTION:\n" in text:
            text = text.rsplit("\n\nEMERGENCY QUESTION:\n", 1)[1].strip()
        else:
            text = text[len("RETRIEVED OFFLINE CORPUS EVIDENCE:") :].strip()

    attached_context = ""
    rag_match = _OPEN_WEBUI_RAG_CONTEXT_RE.match(text)
    if rag_match is not None:
        attached_context = rag_match.group(1).strip()
        trailing_query = rag_match.group(2).strip()
        if trailing_query:
            text = trailing_query

    safe_query = _RETRIEVED_REF_TAG_RE.sub(r"&lt;\1retrieved_reference", text).strip()
    return safe_query, attached_context


def _prepare_open_webui_auxiliary_messages(
    messages: list[dict[str, Any]],
    *,
    stream: bool,
    requested_max: int | None,
) -> tuple[list[dict[str, Any]], int] | None:
    """Detect Open WebUI's non-streaming housekeeping & tool-selection tasks with JSON-only guards."""
    if stream:
        return None

    if len(messages) == 1 and str(messages[0].get("role", "")) == "user":
        txt = _extract_message_text(messages[0].get("content"))
        if _OPEN_WEBUI_JSON_TASK_RE.search(txt) and "<chat_history>" in txt and "</chat_history>" in txt:
            return (
                [
                    {
                        "role": "system",
                        "content": (
                            "You are a metadata formatting helper. Output ONLY the single JSON "
                            "object requested by the prompt. Never output medical, clinical, or "
                            "procedural advice."
                        ),
                    },
                    dict(messages[0]),
                ],
                min(requested_max or 256, 256),
            )
        if _OPEN_WEBUI_EMOJI_TASK_RE.search(txt) and "Message: ```" in txt:
            return (
                [
                    {
                        "role": "system",
                        "content": "Output ONLY a single fitting emoji character and nothing else.",
                    },
                    dict(messages[0]),
                ],
                min(requested_max or 16, 16),
            )

    if (
        len(messages) == 2
        and str(messages[0].get("role", "")) == "system"
        and str(messages[1].get("role", "")) == "user"
    ):
        sys_txt = _extract_message_text(messages[0].get("content"))
        usr_txt = _extract_message_text(messages[1].get("content")).lstrip()
        if (
            sys_txt.lstrip().startswith("Available Tools:")
            and '"tool_calls"' in sys_txt
            and "Return only the JSON object" in sys_txt
            and (usr_txt.startswith("Query:") or usr_txt.startswith("History:\n"))
        ):
            sys_copy = dict(messages[0])
            sys_copy["content"] = (
                f"{sys_txt}\n\nSTRICT GUARD: Output ONLY the JSON tool_calls object. "
                "Never output prose or medical advice."
            )
            return ([sys_copy, dict(messages[1])], min(requested_max or 384, 384))

    return None


def _openai_error(status_code: int, message: str, error_type: str, code: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"message": message, "type": error_type, "code": code}},
    )


MCP_TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "search_library",
        "description": (
            "Search Tier 0 Golden Minute checklists, Tier 1 illustrated clinical/survival PDFs "
            "(preserving verbatim mg/kg drug and USDA canning tables + 200-DPI diagram links), "
            "and Tier 2 Kiwix ZIM archives."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Emergency clinical, obstetric, trauma, or survival query",
                },
                "top_k": {"type": "integer", "minimum": 1, "maximum": 15, "default": 6},
                "include_zim": {"type": "boolean", "default": True},
                "category": {"type": "string"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "read_manual_page",
        "description": (
            "Read verbatim Markdown, full multi-column tables, and 200-DPI diagram URLs for "
            "exact page(s) of a Tier 1 manual (`doc_id`, `page_start`, optional `page_end`)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_id": {"type": "string"},
                "page_start": {"type": "integer", "minimum": 1},
                "page_end": {"type": "integer", "minimum": 1},
            },
            "required": ["doc_id", "page_start"],
        },
    },
    {
        "name": "read_zim_article",
        "description": (
            "Read a Tier 2 ZIM encyclopedia/repair article directly via libzim without vectorization."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "zim_id": {"type": "string"},
                "entry_path": {"type": "string"},
            },
            "required": ["zim_id", "entry_path"],
        },
    },
    {
        "name": "list_golden_minute_cards",
        "description": "List all Tier 0 Golden Minute immediate life-safety action checklists.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "web_search",
        "description": (
            "Search the live web using Exa, Brave, Kagi, or DuckDuckGo when internet is available "
            "(gracefully fast-fails in <=2.2s during blackouts)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "provider": {
                    "type": "string",
                    "enum": ["auto", "exa", "brave", "kagi", "duckduckgo"],
                    "default": "auto",
                },
                "num_results": {"type": "integer", "minimum": 1, "maximum": 12, "default": 6},
            },
            "required": ["query"],
        },
    },
    {
        "name": "browse_webpage",
        "description": (
            "Open a public URL in headless Playwright Chromium, execute JavaScript, optionally fill "
            "an input or click a selector, and return page text + outbound links + direct .pdf links."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "click_selector": {"type": "string", "default": ""},
                "fill_selector": {"type": "string", "default": ""},
                "fill_text": {"type": "string", "default": ""},
                "wait_ms": {"type": "integer", "minimum": 200, "maximum": 10000, "default": 1500},
            },
            "required": ["url"],
        },
    },
    {
        "name": "save_to_offgrid_library",
        "description": (
            "Save a public .pdf/.md URL or synthesized Markdown guide permanently into "
            "pdfs/local_custom_pdfs/ so stormlamp-watch auto-indexes it for offline blackouts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string"},
                "source_url": {"type": "string", "default": ""},
                "markdown_content": {"type": "string", "default": ""},
            },
            "required": ["filename"],
        },
    },
    {
        "name": "lookup_offline_map",
        "description": (
            "Query offline emergency maps (/emergency/maps) and configured landmarks.json for "
            "verified trauma & OB/NICU hospitals, 24/7 emergency vets, fire/flood refuges, "
            "evacuation staging, and radio repeaters, with optional distance, compass bearing, "
            "walking/bike-wagon ETAs, and deep map links."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "category": {"type": "string"},
                "region": {"type": "string"},
                "origin_lat": {"type": "number", "minimum": -90, "maximum": 90},
                "origin_lon": {"type": "number", "minimum": -180, "maximum": 180},
                "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 10},
            },
        },
    },
    CALCULATOR_TOOL_SCHEMA,
    PREP_PLANNER_TOOL_SCHEMA,
]

AGENT_OPENAI_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": spec["name"],
            "description": spec["description"],
            "parameters": spec["inputSchema"],
        },
    }
    for spec in MCP_TOOLS_SPEC
]

_EXPLICIT_WEB_INTENT_RE = re.compile(
    r"\b(?:search\s+online|web\s+search|search\s+the\s+web|look\s+up\s+online|on\s+the\s+internet|"
    r"search\s+exa|search\s+kagi|search\s+brave|latest\s+news|current\s+weather|https?://)\b",
    re.IGNORECASE,
)
_CLINICAL_QUERY_RE = re.compile(
    r"\b(?:bleed\w*|hemorrhag\w*|tourniquet|pregnant|pregnancy|baby|newborn|infant|childbirth|"
    r"labor|delivery|dystocia|placenta|eclampsia|seizure|fracture|burn|wound|shock|airway|"
    r"choking|cpr|resuscitat\w*|mg/kg|amoxicillin|oxytocin|misoprostol|magnesium|epinephrine|"
    r"antibiotic|dehydrat\w*|diarrhea|cholera|hypothermia|frostbite|botulism)\b",
    re.IGNORECASE,
)
_GENERIC_QUERY_WORDS = frozenset(
    {
        "help",
        "need",
        "want",
        "know",
        "show",
        "tell",
        "find",
        "make",
        "give",
        "step",
        "steps",
        "guide",
        "manual",
        "using",
        "work",
        "does",
        "what",
        "when",
        "where",
        "which",
        "with",
        "from",
        "into",
        "around",
        "here",
        "local",
    }
)


def _should_opportunistically_search_web(
    query: str,
    matched_cards: list[GoldenMinuteCard],
    tier1_hits: list[SearchHit],
) -> bool:
    if _EXPLICIT_WEB_INTENT_RE.search(query):
        return True
    if matched_cards or _CLINICAL_QUERY_RE.search(query):
        return False
    if not tier1_hits:
        return True
    core_tokens, _ = expand_query_tokens(query)
    specific_tokens = [
        t for t in core_tokens if len(t) >= 4 and t not in _GENERIC_QUERY_WORDS
    ]
    if not specific_tokens:
        return False
    top_corpus_text = " ".join(
        f"{h.title} {h.section_heading} {h.content_markdown[:1500]}" for h in tier1_hits[:3]
    ).lower()
    matched_count = sum(1 for tok in specific_tokens if tok in top_corpus_text)
    return (matched_count / len(specific_tokens)) < 0.60


_GENERIC_TITLE_WORDS = frozenset(
    {
        "adult",
        "age",
        "air",
        "big",
        "car",
        "care",
        "check",
        "clean",
        "close",
        "come",
        "coming",
        "day",
        "direct",
        "door",
        "emergency",
        "first",
        "floor",
        "give",
        "guide",
        "handle",
        "high",
        "home",
        "hour",
        "inside",
        "keep",
        "kit",
        "last",
        "leave",
        "line",
        "lines",
        "local",
        "low",
        "major",
        "make",
        "minute",
        "open",
        "outside",
        "over",
        "place",
        "plan",
        "quick",
        "rise",
        "room",
        "run",
        "safe",
        "safety",
        "severe",
        "sheet",
        "stay",
        "time",
        "turn",
        "under",
        "use",
        "wide",
        "year",
    }
)

_NON_SPECIFIC_CARD_TOKENS = frozenset(
    {
        "air",
        "apartment",
        "away",
        "back",
        "bag",
        "body",
        "box",
        "building",
        "call",
        "car",
        "care",
        "clean",
        "clear",
        "close",
        "closed",
        "cover",
        "day",
        "days",
        "decon",
        "decontaminate",
        "decontamination",
        "door",
        "doors",
        "dry",
        "fan",
        "fans",
        "fast",
        "feet",
        "filter",
        "filters",
        "flat",
        "floor",
        "fresh",
        "front",
        "full",
        "hand",
        "hands",
        "head",
        "heavy",
        "help",
        "high",
        "hold",
        "home",
        "hour",
        "hours",
        "house",
        "illness",
        "indoor",
        "indoors",
        "inside",
        "isolation",
        "keep",
        "line",
        "lines",
        "long",
        "low",
        "mask",
        "mouth",
        "move",
        "nose",
        "open",
        "outdoor",
        "outdoors",
        "outside",
        "people",
        "person",
        "place",
        "plastic",
        "pull",
        "push",
        "put",
        "remove",
        "reuse",
        "rise",
        "roll",
        "room",
        "rotate",
        "rule",
        "rules",
        "safe",
        "safely",
        "seal",
        "second",
        "seconds",
        "set",
        "severe",
        "shut",
        "side",
        "skin",
        "slow",
        "small",
        "stay",
        "stop",
        "strip",
        "tape",
        "time",
        "top",
        "total",
        "touch",
        "turn",
        "turning",
        "unit",
        "vent",
        "vents",
        "wait",
        "walk",
        "wall",
        "warm",
        "wash",
        "wet",
        "window",
        "windows",
        "wrap",
    }
)

_CARD_SUPPLEMENTAL_TERMS: dict[str, str] = {
    "air-radiation-shelter": (
        "airborne pandemic respirator n95 p100 elastomeric hepa merv corsi "
        "airlock biohazard pathogen aerosol plume"
    ),
}

_ACUTE_CHAT_CARD_TRIGGERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "severe-bleeding",
        re.compile(
            r"\b(spurt\w*|arterial\s+bleed\w*|gushing\s+blood|bleeding\s+(?:heavily|out|profusely)|"
            r"(?:heavy|massive|severe|uncontrolled)\s+bleed\w*|severed\s+(?:artery|limb|arm|leg|finger)|"
            r"amputat\w*|tourniquet|deep\s+(?:laceration|gash|cut)\s+.*bleed\w*)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "cpr-aed",
        re.compile(
            r"\b(not\s+breathing|stopped\s+breathing|no\s+pulse|cardiac\s+arrest|"
            r"unresponsive\s+and\s+not\s+breathing|\bcpr\b|chest\s+compressions?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "choking",
        re.compile(
            r"\b(choking|cannot\s+(?:breathe|speak\s+or\s+cough)|can'?t\s+breathe.*throat|"
            r"airway\s+blocked|heimlich)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "burns-scalds",
        re.compile(
            r"\b((?:major|severe|deep|third[- ]degree|2nd[- ]degree|second[- ]degree|chemical|boiling)\s+"
            r"(?:burn\w*|scald\w*)|scald\w*\s+burn\w*|boiling\s+water\s+(?:spill\w*|splash\w*|burn\w*)|"
            r"chemical\s+splash\w*\s+(?:in\s+eye|on\s+skin))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "opioid-naloxone",
        re.compile(
            r"\b(opioid\s+overdose|fentanyl\s+overdose|heroin\s+overdose|\bnaloxone\b|\bnarcan\b|"
            r"pinpoint\s+pupils.*breathing)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "poisoning",
        re.compile(
            r"\b(swallowed\s+(?:poison|bleach|cleaner|chemical|pills?|button\s+battery|battery)|"
            r"pill\s+overdose|drank\s+(?:bleach|cleaner|chemical|antifreeze))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "anaphylaxis-epipen",
        re.compile(
            r"\b(anaphylax\w*|epipen|throat\s+(?:swelling|closing)|tongue\s+swelling)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "fire-gas-co",
        re.compile(
            r"\b(smell\s+(?:natural\s+)?gas|rotten[- ]egg\s+(?:gas|smell|odor)|"
            r"co\s+alarm\s+(?:beeping|going\s+off|sounding)|carbon\s+monoxide\s+poison\w*|"
            r"lithium\s+battery\s+fire|grease\s+fire)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "downed-lines-electrical",
        re.compile(
            r"\b(downed\s+(?:power\s+)?(?:line|lines|wire|wires)|wire\s+on\s+(?:car|vehicle)|"
            r"electrocut\w*)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "air-radiation-shelter",
        re.compile(
            r"\b(nuclear\s+(?:blast|flash|fallout|detonation)|fallout\s+(?:cloud|dust|shelter\s+now)|"
            r"blinding\s+flash|chemical\s+(?:plume|cloud|leak)\s+(?:outside|order|alert))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "newborn-breathing",
        re.compile(
            r"\b(newborn\s+(?:not\s+breathing|limp|blue)|baby\s+just\s+born.*not\s+(?:breathing|crying))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "birth-emergencies",
        re.compile(
            r"\b(shoulder\s+dystocia|shoulders?\s+stuck|turtle\s+sign|"
            r"umbilical\s+cord\s+(?:prolapse|coming\s+out)|"
            r"postpartum\s+(?:hemorrhage|haemorrhage)|heavy\s+bleeding\s+after\s+(?:birth|delivery))\b",
            re.IGNORECASE,
        ),
    ),
)

_ORS_RECONCILE_QUERY_RE = re.compile(
    r"\b("
    r"ors|oral\s+rehydration|rehydration\s+(?:drink|solution|salts?|mix|recipe)|"
    r"(?:sugar\s+(?:and\s+|&\s+|\+\s+)?salt|salt\s+(?:and\s+|&\s+|\+\s+)?sugar)"
    r"(?:\s+(?:water|drink|solution|rehydration|dehydration|diarrhea|vomiting|mix|recipe))?|"
    r"(?:dehydration|diarrhea|diarrhoea|cholera)\s+.*\b(?:sugar|salt|rehydrat\w*|electrolyte\w*)"
    r")\b",
    re.IGNORECASE,
)


def _is_ors_reconciliation_query(query: str) -> bool:
    return bool(query and _ORS_RECONCILE_QUERY_RE.search(query))


def _ors_reconciliation_markdown() -> str:
    return (
        "> **Standard WHO / UNICEF Homemade ORS (1 liter safe water):** Mix "
        "**6 level teaspoons white sugar (30 g) + 1/2 level teaspoon table salt (2.5 g)** "
        "in **1 liter (about 4.2 US cups)** of boiled or disinfected water. "
        "Taste before giving: it should be no saltier than tears.\n"
        "> *Why manuals differ:* Older editions (such as Hesperian's 8-teaspoon mix) "
        "predated the 2002 WHO low-osmolarity standard, and military burn guides add "
        "baking soda or higher salt for shock resuscitation. Use the 6 tsp / 1/2 tsp "
        "formula for diarrhea or vomiting, or open the [ORS Calculator](/emergency/calc#ors)."
    )


def _ors_reconciliation_html() -> str:
    return (
        '<aside class="ors-reconcile" id="ors-reconciliation-note" role="note">\n'
        '  <div class="ors-reconcile-main">\n'
        "    <strong>Standard WHO / UNICEF Homemade ORS (1 liter safe water):</strong>\n"
        "    Mix <strong>6 level teaspoons white sugar (30 g) + 1/2 level teaspoon"
        " table salt (2.5 g)</strong>\n"
        "    in <strong>1 liter (about 4.2 US cups)</strong> of boiled or disinfected water.\n"
        "    Taste before giving: it should be no saltier than tears.\n"
        "  </div>\n"
        '  <div class="ors-reconcile-sub">\n'
        "    <em>Why manuals differ:</em> Older editions (such as Hesperian&rsquo;s 8-teaspoon mix)\n"
        "    predated the 2002 WHO low-osmolarity standard, and military burn guides add baking soda\n"
        "    or higher salt for shock resuscitation. Use the 6 tsp / 1/2 tsp formula for diarrhea\n"
        '    or vomiting, or open the <a href="/emergency/calc#ors">ORS Calculator</a>.\n'
        "  </div>\n"
        "</aside>"
    )


def _stem_lite(tok: str) -> str:
    """Lightweight English stemmer for quick-card matching (e.g. evacuate/evacuation -> evacu)."""
    t = tok.lower()
    for suf in ("ation", "ition", "ings", "ing", "ions", "ion", "ies", "ate", "ed", "es", "er", "ly", "s"):
        if t.endswith(suf) and len(t) - len(suf) >= 4:
            return t[: -len(suf)]
    return t


def _token_forms(text: str) -> tuple[set[str], set[str]]:
    raw = {t.lower() for t in re.findall(r"[A-Za-z0-9]+", text) if len(t) >= 2}
    stems = {_stem_lite(t) for t in raw}
    return raw, stems


def _edits_between(a: str, b: str, limit: int) -> int | None:
    """Number of single-character edits turning `a` into `b`, or None if more than `limit`.

    An edit is an insert, a delete, a substitution, or a swap of two neighbouring letters
    (optimal string alignment), which covers ordinary typing slips.
    """
    if abs(len(a) - len(b)) > limit:
        return None
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return None
        prev2, prev = prev, cur
    return prev[len(b)] if prev[len(b)] <= limit else None


def _suggest_spelling(
    query: str,
    cards: list[GoldenMinuteCard],
    hits: list[SearchHit],
    *,
    term_is_known: Callable[[str], bool],
) -> tuple[str, list[str]] | None:
    """Return `(corrected_query, misspelled_words)` when a query word looks like a typo.

    A word is corrected only if it appears nowhere in the library or on the quick cards,
    and a word that does appear is one typing slip away (two for words of 8+ letters) and
    starts with the same letter. Candidates come from the quick cards and from the text of
    the nearest pages already found for the query, so "bleading" becomes "bleeding" and
    "amoxicilin" becomes "amoxicillin", while a made-up word is left alone.
    """
    core, _ = expand_query_tokens(query)
    vocab: dict[str, int] = {}

    def _learn(text: str, weight: int) -> None:
        for raw in re.findall(r"[A-Za-z]+", text):
            word = raw.lower()
            if len(word) >= 5:
                vocab[word] = vocab.get(word, 0) + weight

    for card in cards:
        _learn(f"{card.title} {card.summary} {card.use_when} {card.first_action}", 3)
    for hit in hits:
        _learn(f"{hit.title} {hit.section_heading} {hit.content_markdown}", 1)
    vocab_stems = {_stem_lite(w) for w in vocab}

    replacements: dict[str, str] = {}
    for tok in core:
        if len(tok) < 5 or not tok.isalpha() or tok in replacements:
            continue
        if tok in vocab or _stem_lite(tok) in vocab_stems or term_is_known(tok):
            continue
        limit = 1 if len(tok) < 8 else 2
        best: tuple[int, int, str] | None = None
        for word, weight in vocab.items():
            if word[0] != tok[0]:
                continue
            edits = _edits_between(tok, word, limit)
            if edits is None:
                continue
            key = (edits, -weight, word)
            if best is None or key < best:
                best = key
        if best is not None:
            replacements[tok] = best[2]
    if not replacements:
        return None
    corrected = re.sub(
        r"[A-Za-z0-9]+",
        lambda m: replacements.get(m.group(0).lower(), m.group(0)),
        query,
    )
    return corrected, list(replacements)


_NON_SPECIFIC_CARD_STEMS = frozenset(_stem_lite(w) for w in _NON_SPECIFIC_CARD_TOKENS)


def _match_acute_chat_quick_cards(
    cards: list[GoldenMinuteCard],
    query: str,
) -> list[GoldenMinuteCard]:
    """Return unmistakable 60-second life-safety cards for `<50 ms` preview above AI chat."""
    cleaned = query.strip()
    if not cleaned:
        return []
    by_id = {c.id: c for c in cards}
    out: list[GoldenMinuteCard] = []
    seen: set[str] = set()
    for card_id, pattern in _ACUTE_CHAT_CARD_TRIGGERS:
        if card_id in by_id and card_id not in seen and pattern.search(cleaned):
            seen.add(card_id)
            out.append(by_id[card_id])
            if len(out) >= 2:
                break
    return out


def _match_golden_cards(
    cards: list[GoldenMinuteCard],
    query: str,
    *,
    categories: tuple[str, ...] | None = None,
) -> list[GoldenMinuteCard]:
    raw_core, extra = expand_query_tokens(query)
    core = focus_search_tokens(raw_core)
    if not core and not extra:
        return []
    specific_core = [t for t in core if _stem_lite(t) not in _NON_SPECIFIC_CARD_STEMS]
    if not specific_core:
        specific_core = list(core)
    core_stems = {_stem_lite(t) for t in core}
    extra_only = [
        t
        for t in extra
        if _stem_lite(t) not in core_stems and _stem_lite(t) not in _NON_SPECIFIC_CARD_STEMS
    ]
    extra_stems = {_stem_lite(t) for t in extra_only}
    species = detect_patient_species(query)
    scored: list[tuple[tuple[int, int, int, int, int], GoldenMinuteCard]] = []
    for card in cards:
        card_is_pet = (
            card.module == "pets"
            or card.category == "pets"
            or is_veterinary_doc(card.id, card.title)
        )
        if species == "human" and card_is_pet:
            continue
        if (
            categories is not None
            and card.category not in categories
            and not (species == "pet" and card_is_pet and categories == _MEDICAL_CATEGORIES)
        ):
            continue
        supp = _CARD_SUPPLEMENTAL_TERMS.get(card.id, "")
        title_raw, title_stems = _token_forms(card.title)
        use_raw, use_stems = _token_forms(f"{card.summary} {card.use_when} {supp}")
        table_text = " ".join(
            [
                " ".join(card.table_headers),
                *(" ".join(row) for row in card.table_rows),
            ]
        )
        body_text = " ".join(
            [
                card.title,
                card.summary,
                card.use_when,
                card.first_action,
                " ".join(card.never_do),
                " ".join(card.steps),
                table_text,
                supp,
            ]
        )
        all_raw, all_stems = _token_forms(body_text)

        def _matches(tok: str, raw_set: set[str], stem_set: set[str]) -> bool:
            if tok in raw_set:
                return True
            return len(tok) >= 4 and _stem_lite(tok) in stem_set

        title_hit = any(
            tok not in _GENERIC_TITLE_WORDS and _matches(tok, title_raw, title_stems)
            for tok in specific_core
        )
        use_hit = any(
            _matches(tok, use_raw, use_stems) for tok in specific_core if len(tok) >= 3
        )
        specific_core_hits = len(
            {
                _stem_lite(tok)
                for tok in specific_core
                if _matches(tok, all_raw, all_stems)
            }
        )
        extra_hits = len(
            {
                st
                for st in extra_stems
                if st in all_stems or st in all_raw
            }
        )
        pet_card_match = species == "pet" and card_is_pet and (
            specific_core_hits >= 1 or use_hit or extra_hits >= 1
        )
        matched_card = (
            title_hit
            or specific_core_hits >= 2
            or (specific_core_hits >= 1 and (use_hit or extra_hits >= 2))
            or extra_hits >= 3
            or pet_card_match
        )
        if matched_card:
            if species == "pet":
                if card_is_pet:
                    species_rank = 2
                elif card.module in ("birth", "infant"):
                    continue
                else:
                    species_rank = 1
            else:
                species_rank = 0 if card_is_pet else 1
            scored.append(
                (
                    (species_rank, int(title_hit), specific_core_hits, int(use_hit), extra_hits),
                    card,
                )
            )
    if len(specific_core) >= 2 and any(item[0][2] >= 2 for item in scored):
        scored = [item for item in scored if item[0][1] or item[0][2] >= 2]
    scored.sort(key=lambda item: item[0], reverse=True)
    return [c for _, c in scored[:3]]


@dataclass(frozen=True)
class GuideSectionHit:
    guide_id: str
    badge: str
    title: str
    summary: str
    href: str


def _match_plan_and_gear_guides(
    query: str,
    *,
    plans_path: Path,
    gear_path: Path,
    limit: int = 4,
) -> list[GuideSectionHit]:
    """Match household Stay/Leave plan items and Gear buying specs against a search query."""
    raw_core, expanded = expand_query_tokens(query)
    core = [t for t in raw_core if len(t) >= 3]
    if not core:
        return []
    core_stems = {_stem_lite(t) for t in core}
    extra_stems = {
        _stem_lite(t)
        for t in expanded
        if len(t) >= 3 and _stem_lite(t) not in core_stems
    }

    candidates: list[GuideSectionHit] = []
    if plans_path.is_file():
        with contextlib.suppress(Exception):
            pdata = load_plans(plans_path)
            stay = pdata.get("stay", {})
            for part in stay.get("parts", []):
                for item in part.get("items", []):
                    iid = str(item.get("id", "")).strip()
                    ititle = str(item.get("title", "")).strip()
                    target_txt = str(item.get("target", "")).strip()
                    why_txt = str(item.get("why", "")).strip()
                    summary = " ".join(s for s in (target_txt, why_txt) if s)
                    if iid and ititle:
                        candidates.append(
                            GuideSectionHit(
                                guide_id=f"stay:{iid}",
                                badge="Stay Plan",
                                title=ititle,
                                summary=summary,
                                href=f"/emergency/stay#t-{iid}",
                            )
                        )
            for sec in stay.get("household", []):
                for item in sec.get("items", []):
                    iid = str(item.get("id", "")).strip()
                    ititle = str(item.get("title", "")).strip()
                    summary = str(item.get("why", "")).strip()
                    if iid and ititle:
                        candidates.append(
                            GuideSectionHit(
                                guide_id=f"stay:{iid}",
                                badge="Stay Plan",
                                title=ititle,
                                summary=summary,
                                href=f"/emergency/stay#t-{iid}",
                            )
                        )
            never = stay.get("never", {})
            if never.get("title"):
                candidates.append(
                    GuideSectionHit(
                        guide_id="stay:never-co",
                        badge="Stay Plan",
                        title=str(never["title"]).strip(),
                        summary=str(never.get("why", "")).strip(),
                        href="/emergency/stay",
                    )
                )
            leave = pdata.get("leave", {})
            for trig in leave.get("when", {}).get("triggers", []):
                tid = str(trig.get("id", "")).strip()
                ttitle = str(trig.get("title", "")).strip()
                if tid and ttitle:
                    candidates.append(
                        GuideSectionHit(
                            guide_id=f"leave:trigger-{tid}",
                            badge="Leave Plan",
                            title=ttitle,
                            summary=str(trig.get("why", "")).strip(),
                            href="/emergency/leave#when",
                        )
                    )
            where_blk = leave.get("where", {})
            if where_blk.get("heading"):
                candidates.append(
                    GuideSectionHit(
                        guide_id="leave:where",
                        badge="Leave Plan",
                        title=str(where_blk["heading"]).strip(),
                        summary=" ".join(
                            s
                            for s in (
                                str(where_blk.get("intro", "")).strip(),
                                str(where_blk.get("evidence", "")).strip(),
                            )
                            if s
                        ),
                        href="/emergency/leave#where",
                    )
                )
            for item in leave.get("how", {}).get("items", []):
                iid = str(item.get("id", "")).strip()
                ititle = str(item.get("title", "")).strip()
                if iid and ititle:
                    candidates.append(
                        GuideSectionHit(
                            guide_id=f"leave:{iid}",
                            badge="Leave Plan",
                            title=ititle,
                            summary=str(item.get("why", "")).strip(),
                            href=f"/emergency/leave#t-{iid}",
                        )
                    )
            for sec in leave.get("household", []):
                for item in sec.get("items", []):
                    iid = str(item.get("id", "")).strip()
                    ititle = str(item.get("title", "")).strip()
                    if iid and ititle:
                        candidates.append(
                            GuideSectionHit(
                                guide_id=f"leave:{iid}",
                                badge="Leave Plan",
                                title=ititle,
                                summary=str(item.get("why", "")).strip(),
                                href=f"/emergency/leave#t-{iid}",
                            )
                        )

    if gear_path.is_file():
        with contextlib.suppress(Exception):
            for g in load_gear_items(gear_path):
                comp_names = ", ".join(c.name for c in g.components[:3])
                spec_preview = " ".join(g.specs[:2])
                summary = " ".join(s for s in (g.summary, comp_names, spec_preview) if s)
                candidates.append(
                    GuideSectionHit(
                        guide_id=f"gear:{g.id}",
                        badge="Gear Guide",
                        title=g.title,
                        summary=summary,
                        href=f"/emergency/gear#item-{g.id}",
                    )
                )

    def _matches(tok: str, raw_set: set[str], stem_set: set[str]) -> bool:
        if tok in raw_set:
            return True
        return len(tok) >= 4 and _stem_lite(tok) in stem_set

    scored_guides: list[tuple[tuple[int, int, int], GuideSectionHit]] = []
    for cand in candidates:
        t_raw, t_stems = _token_forms(cand.title)
        b_raw, b_stems = _token_forms(f"{cand.title} {cand.summary}")
        title_hits = sum(
            1 for tok in core if tok not in _GENERIC_TITLE_WORDS and _matches(tok, t_raw, t_stems)
        )
        core_hits = len({_stem_lite(tok) for tok in core if _matches(tok, b_raw, b_stems)})
        extra_hits = len({st for st in extra_stems if st in b_stems or st in b_raw})
        if len(core) == 1:
            ok = title_hits >= 1 or (core_hits >= 1 and extra_hits >= 1)
        else:
            ok = core_hits >= 2 or (title_hits >= 1 and (core_hits >= 2 or extra_hits >= 1))
        if ok:
            scored_guides.append(((title_hits, core_hits, extra_hits), cand))

    scored_guides.sort(key=lambda item: item[0], reverse=True)
    return [g for _, g in scored_guides[:limit]]


def _to_root_relative_emergency_url(raw_url: str) -> str:
    """Keep `/emergency/...` URLs same-origin so reader CSP `img-src 'self'` never blocks scans."""
    if not raw_url:
        return ""
    parsed = urllib.parse.urlsplit(raw_url)
    if parsed.path.startswith("/emergency/"):
        out = parsed.path
        if parsed.query:
            out += f"?{parsed.query}"
        if parsed.fragment:
            out += f"#{parsed.fragment}"
        return out
    return raw_url


_MD_TABLE_SEP_LINE_RE = re.compile(r"^\|\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
_UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")


def _split_markdown_table_cells(line: str) -> list[str]:
    """Split a Markdown pipe-table row preserving empty leading/trailing cells and `\\|` escapes."""
    trimmed = line.strip()
    if trimmed.startswith("|"):
        trimmed = trimmed[1:]
    if trimmed.endswith("|") and not trimmed.endswith(r"\|"):
        trimmed = trimmed[:-1]
    raw_cells = _UNESCAPED_PIPE_RE.split(trimmed)
    return [html.escape(c.strip().replace(r"\|", "|")) for c in raw_cells]


def _markdown_snippet_to_safe_html(md: str) -> str:
    """Render retrieved Markdown (including pipe tables, headings, and lists) into safe, zero-JS HTML."""
    lines = md.splitlines()
    out: list[str] = []
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if (
            line.lstrip().startswith("|")
            and idx + 1 < len(lines)
            and _MD_TABLE_SEP_LINE_RE.match(lines[idx + 1].strip())
        ):
            header_cells = _split_markdown_table_cells(line)
            out.append(
                "<table><thead><tr>"
                + "".join(f"<th>{c}</th>" for c in header_cells)
                + "</tr></thead><tbody>"
            )
            idx += 2
            while idx < len(lines) and lines[idx].lstrip().startswith("|"):
                row_cells = _split_markdown_table_cells(lines[idx])
                if len(row_cells) < len(header_cells):
                    row_cells.extend([""] * (len(header_cells) - len(row_cells)))
                out.append("<tr>" + "".join(f"<td>{c}</td>" for c in row_cells) + "</tr>")
                idx += 1
            out.append("</tbody></table>")
            continue
        stripped = line.strip()
        heading_match = re.match(r"^#{1,4}\s+(.+)$", stripped)
        if heading_match:
            out.append(f"<h4>{html.escape(heading_match.group(1).strip())}</h4>")
        elif stripped.startswith(("- ", "* ")):
            items: list[str] = []
            while idx < len(lines) and lines[idx].strip().startswith(("- ", "* ")):
                items.append(f"<li>{html.escape(lines[idx].strip()[2:].strip())}</li>")
                idx += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        elif stripped:
            out.append(f"<p>{html.escape(stripped)}</p>")
        idx += 1
    return "\n".join(out)


# A search result shows the part of a passage around the first search word, not the whole
# passage: the full text is one tap away in the reader, and a wall of raw page text is not
# something a person can act on.
_EXCERPT_CHAR_BUDGET = 700


def _term_pattern(terms: list[str]) -> re.Pattern[str] | None:
    """Regex matching the search words (and their plain endings) in already-escaped text."""
    alts: set[str] = set()
    for term in terms:
        for tok in re.findall(r"[A-Za-z0-9]+", term.lower()):
            if len(tok) < 3:
                continue
            stem = _stem_lite(tok)
            # Short stems match whole words only ("gas", not "gastric").
            alts.add(
                re.escape(stem) + (r"\w*" if len(stem) >= 5 else r"(?:s|es|ed|ing)?(?!\w)")
            )
            alts.add(re.escape(tok) + r"(?!\w)")
    if not alts:
        return None
    ordered = "|".join(sorted(alts, key=len, reverse=True))
    return re.compile(rf"(?<![&\w])(?:{ordered})", re.IGNORECASE)


def _search_excerpt_markdown(md: str, terms: list[str]) -> str:
    """Return the part of `md` around the first search word, within the excerpt budget.

    Lines are kept whole and a Markdown table is never split. A cut is marked with "…".
    """
    lines = [ln for ln in md.splitlines() if ln.strip()]
    units: list[str] = []
    idx = 0
    while idx < len(lines):
        if lines[idx].lstrip().startswith("|"):
            end = idx
            while end < len(lines) and lines[end].lstrip().startswith("|"):
                end += 1
            units.append("\n".join(lines[idx:end]))
            idx = end
        else:
            units.append(lines[idx])
            idx += 1
    if not units:
        return md
    pattern = _term_pattern(terms)
    first = next(
        (i for i, u in enumerate(units) if pattern is not None and pattern.search(u)), 0
    )
    # Keep a heading that sits directly above the first matching line.
    start = first - 1 if first > 0 and units[first - 1].lstrip().startswith("#") else first
    if start <= 1:
        start = 0
    picked: list[str] = []
    used = 0
    end_idx = start
    for unit in units[start:]:
        if picked and used + len(unit) > _EXCERPT_CHAR_BUDGET:
            break
        picked.append(unit)
        used += len(unit)
        end_idx += 1
    # One very long line (a whole page extracted as a paragraph): window it on the match.
    if len(picked) == 1 and not picked[0].lstrip().startswith("|") and used > _EXCERPT_CHAR_BUDGET:
        text = picked[0]
        match = pattern.search(text) if pattern is not None else None
        lo = max(0, (match.start() if match else 0) - 150)
        hi = min(len(text), lo + _EXCERPT_CHAR_BUDGET)
        if lo > 0:
            lo = text.find(" ", lo) + 1
        if hi < len(text):
            hi = text.rfind(" ", lo, hi)
        picked = [("… " if lo > 0 else "") + text[lo:hi] + (" …" if hi < len(text) else "")]
    out: list[str] = []
    if start > 0:
        out.append("…")
    out.extend(picked)
    if end_idx < len(units):
        out.append("…")
    # Blank lines keep each kept line its own paragraph and each table intact.
    return "\n\n".join(out)


def _highlight_terms(safe_html: str, terms: list[str]) -> str:
    """Wrap the search words in <mark>, touching text between tags only."""
    pattern = _term_pattern(terms)
    if pattern is None:
        return safe_html
    parts = re.split(r"(<[^>]+>)", safe_html)
    return "".join(
        part if part.startswith("<") else pattern.sub(lambda m: f"<mark>{m.group(0)}</mark>", part)
        for part in parts
    )


_CATEGORY_LABELS: dict[str, str] = {
    "obstetrics": "Obstetrics & Midwifery",
    "pharmacology_peds": "Medical & Pediatrics",
    "trauma_pcc": "Trauma & Field Care",
    "water_food_safety": "Water & Food Safety",
    "comms_power": "Comms & Operations",
    "local_custom": "Household & Equipment",
}

_QUICK_SEARCH_TOPICS: tuple[tuple[str, str], ...] = (
    ("Severe bleeding", "bleeding tourniquet"),
    ("Choking", "choking"),
    ("Burns", "burns"),
    ("Water bleach", "bleach water disinfection"),
    ("Oral rehydration", "WHO oral rehydration"),
    ("Pediatric dosing", "amoxicillin mg/kg"),
    ("Pressure canning", "USDA pressure canning altitude PSI"),
    ("Childbirth", "deliver a baby shoulder dystocia"),
)


def _format_category_label(raw: str) -> str:
    return _CATEGORY_LABELS.get(raw, raw.replace("_", " ").title())


def _format_trust_label(raw: str) -> str:
    if raw == "user_local":
        return "Household manual"
    if raw == "curated_clinical":
        return "Reference manual"
    return raw.replace("_", " ").capitalize()


_SEARCH_SCOPES: tuple[tuple[str, str], ...] = (
    ("all", "All"),
    ("medical", "Medical"),
    # Also covers the comms and power manuals, and uploads are filed there too.
    ("water_food", "Water, Food & Power"),
    ("household", "Household"),
    ("kiwix", "Encyclopedia"),
)

_MEDICAL_CATEGORIES: tuple[str, ...] = ("obstetrics", "pharmacology_peds", "trauma_pcc")
_WATER_FOOD_CATEGORIES: tuple[str, ...] = ("water_food_safety", "comms_power")


def _html_response_with_csp(
    html_doc: str,
    *,
    allow_same_origin_connect: bool = False,
    allow_same_origin_frame: bool = False,
) -> HTMLResponse:
    script_hashes = [
        f"'sha256-{base64.b64encode(hashlib.sha256(m.group(1).encode('utf-8')).digest()).decode('ascii')}'"
        for m in re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html_doc, re.DOTALL)
    ]
    script_src = " ".join(script_hashes) if script_hashes else "'none'"
    connect_part = "connect-src 'self'; " if allow_same_origin_connect else ""
    frame_part = "frame-src 'self'; " if allow_same_origin_frame else ""
    csp = (
        f"default-src 'none'; style-src 'unsafe-inline'; script-src {script_src}; "
        f"{connect_part}{frame_part}"
        "img-src 'self' data: blob:; base-uri 'none'; form-action 'self'; frame-ancestors 'self'"
    )
    return HTMLResponse(content=html_doc, headers={"Content-Security-Policy": csp})


def _maps_html_response_with_csp(html_doc: str) -> HTMLResponse:
    script_hashes = [
        f"'sha256-{base64.b64encode(hashlib.sha256(m.group(1).encode('utf-8')).digest()).decode('ascii')}'"
        for m in re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html_doc, re.DOTALL)
    ]
    hash_part = (" " + " ".join(script_hashes)) if script_hashes else ""
    csp = (
        "default-src 'none'; "
        "style-src 'self' 'unsafe-inline'; "
        f"script-src 'self'{hash_part}; "
        "worker-src 'self' blob:; "
        "child-src 'self' blob:; "
        "connect-src 'self' blob: data:; "
        "img-src 'self' data: blob:; "
        "font-src 'self' data:; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'self'"
    )
    return HTMLResponse(content=html_doc, headers={"Content-Security-Policy": csp})


_HOST_HEADER_NAME_RE = re.compile(
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|\[[0-9A-Fa-f:.]{2,45}\])$"
)


def _hostname_from_host_header(host_header: str) -> str:
    """Return the host part of a `Host` header if it is a plain name or IP, else ""."""
    value = host_header.strip()
    if value.startswith("["):
        name = value.split("]", 1)[0] + "]"
    else:
        name = value.rsplit(":", 1)[0] if ":" in value else value
    return name if _HOST_HEADER_NAME_RE.fullmatch(name) else ""


def _sanitize_kiwix_open_path(raw_open: str) -> str:
    """Allow only same-origin `/kiwix/content/...` paths inside the Encyclopedia iframe."""
    candidate = raw_open.strip()
    if not candidate or "\\" in candidate or any(ord(c) < 32 for c in candidate):
        return ""
    parsed = urllib.parse.urlsplit(candidate)
    if parsed.scheme or parsed.netloc:
        return ""
    if not parsed.path.startswith("/kiwix/content/") or len(parsed.path) <= len("/kiwix/content/"):
        return ""
    segments = parsed.path.split("/")
    if ".." in segments or "." in segments:
        return ""
    out = parsed.path
    if parsed.query:
        out += "?" + parsed.query
    if parsed.fragment:
        out += "#" + parsed.fragment
    return out


_READER_TRIM_JS = r"""
  if (window.innerWidth <= 480) {
    const ext = document.querySelector('details.extracted');
    if (ext) ext.open = true;
  }
  const trimBtn = document.getElementById('scan-trim-btn');
  const viewport = document.getElementById('scan-viewport');
  const img = document.getElementById('scan-img');
  if (trimBtn && viewport && img) {
    const TRIM_KEY = 'stormlamp.readerTrimMargins';
    let bounds = null;
    const measureInkBounds = function() {
      if (bounds) return bounds;
      if (!img.complete || !img.naturalWidth || !img.naturalHeight) return null;
      try {
        const cw = 200;
        const ch = Math.max(120, Math.round(cw * (img.naturalHeight / img.naturalWidth)));
        const cv = document.createElement('canvas');
        cv.width = cw;
        cv.height = ch;
        const ctx = cv.getContext('2d', { willReadFrequently: true });
        if (!ctx) return null;
        ctx.drawImage(img, 0, 0, cw, ch);
        const data = ctx.getImageData(0, 0, cw, ch).data;
        const xPad = Math.max(3, Math.round(cw * 0.018));
        const yPad = Math.max(4, Math.round(ch * 0.03));
        const colInk = new Int32Array(cw);
        const rowInk = new Int32Array(ch);
        for (let y = yPad; y < ch - yPad; y++) {
          for (let x = xPad; x < cw - xPad; x++) {
            const idx = (y * cw + x) * 4;
            if (data[idx + 3] > 32) {
              const lum = 0.299 * data[idx] + 0.587 * data[idx + 1] + 0.114 * data[idx + 2];
              if (lum < 215) {
                colInk[x]++;
                rowInk[y]++;
              }
            }
          }
        }
        let minX = cw, maxX = -1, minY = ch, maxY = -1;
        for (let x = xPad; x < cw - xPad; x++) {
          if (colInk[x] >= 2) {
            if (x < minX) minX = x;
            if (x > maxX) maxX = x;
          }
        }
        for (let y = yPad; y < ch - yPad; y++) {
          if (rowInk[y] >= 2) {
            if (y < minY) minY = y;
            if (y > maxY) maxY = y;
          }
        }
        if (maxX <= minX) {
          bounds = { left: 0.0, right: 1.0, top: 0.0, bottom: 1.0 };
          return bounds;
        }
        bounds = {
          left: Math.max(0, (minX / cw) - 0.024),
          right: Math.min(1, ((maxX + 1) / cw) + 0.024),
          top: minY < maxY ? Math.max(0, (minY / ch) - 0.022) : 0,
          bottom: minY < maxY ? Math.min(1, ((maxY + 1) / ch) + 0.022) : 1
        };
        return bounds;
      } catch (err) {
        bounds = { left: 0.05, right: 0.95, top: 0.03, bottom: 0.97 };
        return bounds;
      }
    };
    const applyTrim = function(enabled) {
      trimBtn.setAttribute('aria-pressed', enabled ? 'true' : 'false');
      trimBtn.classList.toggle('btn-primary', enabled);
      trimBtn.textContent = enabled ? 'Full Page' : 'Trim Margins';
      viewport.classList.toggle('trimmed', enabled);
      const frameEl = viewport.closest('.scan-frame');
      if (frameEl) frameEl.classList.toggle('trimmed', enabled);
      if (!enabled) {
        img.style.width = '';
        img.style.maxWidth = '';
        img.style.marginTop = '';
        img.style.marginBottom = '';
        viewport.scrollLeft = 0;
        return;
      }
      const b = measureInkBounds();
      if (!b) return;
      const spanW = Math.max(0.1, b.right - b.left);
      const zoom = Math.min(1.65, Math.max(1.0, 1.0 / spanW));
      const winFrac = 1.0 / zoom;
      const center = (b.left + b.right) * 0.5;
      const cropLeft = Math.max(0, Math.min(1 - winFrac, center - winFrac * 0.5));
      const vw = viewport.clientWidth || 320;
      const scaledW = vw * zoom;
      const scaledH = img.naturalWidth ? scaledW * (img.naturalHeight / img.naturalWidth) : 0;
      img.style.maxWidth = 'none';
      img.style.width = (zoom * 100).toFixed(2) + '%';
      if (scaledH > 0) {
        img.style.marginTop = (-Math.round(b.top * scaledH)) + 'px';
        img.style.marginBottom = (-Math.round((1 - b.bottom) * scaledH)) + 'px';
      }
      viewport.scrollLeft = Math.round(cropLeft * scaledW);
    };
    let trimOn = false;
    try { trimOn = window.localStorage.getItem(TRIM_KEY) === '1'; } catch (e) {}
    const refreshIfReady = function() { if (trimOn) applyTrim(true); };
    if (img.complete && img.naturalWidth > 0) {
      refreshIfReady();
    } else {
      img.addEventListener('load', refreshIfReady);
    }
    window.addEventListener('resize', function() { if (trimOn) applyTrim(true); });
    trimBtn.addEventListener('click', function() {
      trimOn = !trimOn;
      try { window.localStorage.setItem(TRIM_KEY, trimOn ? '1' : '0'); } catch (e) {}
      applyTrim(trimOn);
    });
  }
"""


def _render_encyclopedia_directory_html(
    *,
    archives: list[ZimArchiveInfo],
    query: str,
    selected_zim: str,
    hits: list[ZimHit],
    show_ai_chat: bool,
) -> str:
    archive_count = len(archives)
    title_by_id = {a.zim_id: a.title for a in archives}
    subtitle = (
        f"Search across all {archive_count} offline reference archives at once, "
        "or open an encyclopedia below."
        if archive_count
        else "Offline reference archives for medical care, water, repair, and general reference."
    )
    site_hdr = render_site_header(
        title="Offline Encyclopedia",
        subtitle=subtitle,
        active="kiwix",
        show_ai_chat=show_ai_chat,
    )

    if not archives:
        empty_body = (
            '<div class="panel">'
            "<h2>No Offline Encyclopedia Installed Yet</h2>"
            "<p>This Stormlamp does not have offline encyclopedia (Kiwix <code>.zim</code>) "
            "files installed yet. Your emergency manuals, household plans, printable cards, "
            "and offline search are ready in the library.</p>"
            '<p><a class="btn btn-primary" href="/emergency">&larr; Back to Library</a></p>'
            "<p>To download WikiMed and offline reference encyclopedias on the host, run:</p>"
            "<pre>./stormlamp fetch --preset standard --trust-first-use "
            "&amp;&amp; ./stormlamp ingest</pre>"
            "</div>"
        )
        return (
            "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<link rel='icon' type='image/svg+xml' href='/emergency/favicon.svg'>"
            "<title>Offline Encyclopedia — Stormlamp</title>"
            f"<style>{BASE_THEME_CSS}"
            "pre{background:var(--subtle);border:1px solid var(--line);padding:0.7rem;"
            "border-radius:7px;overflow-x:auto;font-size:0.84rem}"
            "</style></head><body>"
            f'<div class="wrap">{site_hdr}{empty_body}</div></body></html>'
        )

    opts = [
        f'<option value="">All encyclopedias ({archive_count})</option>',
    ]
    for arch in archives:
        sel_attr = " selected" if arch.zim_id == selected_zim else ""
        opts.append(
            f'<option value="{html.escape(arch.zim_id, quote=True)}"{sel_attr}>'
            f"{html.escape(arch.title)}</option>"
        )
    options_html = "".join(opts)
    placeholder = (
        f"Search across all {archive_count} encyclopedias (medical, water, repair, radio...)"
    )

    results_html = ""
    clean_q = query.strip()
    if clean_q:
        scope_label = (
            html.escape(title_by_id.get(selected_zim, selected_zim))
            if selected_zim
            else f"all {archive_count} encyclopedias"
        )
        if hits:
            cards_out: list[str] = []
            for zh in hits:
                arch_label = html.escape(title_by_id.get(zh.zim_id, zh.zim_id))
                open_params: dict[str, str] = {"open": zh.kiwix_url, "q": clean_q}
                if selected_zim:
                    open_params["zim"] = selected_zim
                framed_href = "/kiwix/?" + urllib.parse.urlencode(open_params)
                cards_out.append(
                    '<article class="enc-hit">'
                    '<div class="enc-hit-head">'
                    f"<h3>{html.escape(zh.title)}</h3>"
                    f'<span class="pill-tag">{arch_label}</span>'
                    "</div>"
                    f'<p class="enc-snippet">{html.escape(zh.snippet)}</p>'
                    '<div class="enc-actions">'
                    f'<a class="btn btn-primary" href="{html.escape(framed_href, quote=True)}">'
                    "Read Article</a>"
                    f'<a class="btn" href="{html.escape(zh.kiwix_url, quote=True)}">Full Page</a>'
                    "</div>"
                    "</article>"
                )
            results_html = (
                '<section class="panel enc-results" aria-label="Encyclopedia search results">'
                '<div class="enc-res-bar">'
                f"<strong>{len(hits)} article{'s' if len(hits) != 1 else ''}</strong> "
                f"for &ldquo;{html.escape(clean_q)}&rdquo; in {scope_label}"
                ' · <a href="/kiwix/">Clear search</a>'
                "</div>"
                + "".join(cards_out)
                + "</section>"
            )
        else:
            widen = (
                f' Try <a href="/kiwix/?{urllib.parse.urlencode({"q": clean_q})}">'
                f"searching all {archive_count} encyclopedias</a>, or "
                if selected_zim
                else " Try different words, or "
            )
            lib_q = urllib.parse.urlencode({"q": clean_q})
            results_html = (
                '<section class="panel enc-results" role="status">'
                f"<strong>No articles matched &ldquo;{html.escape(clean_q)}&rdquo; "
                f"in {scope_label}.</strong>"
                f"{widen}"
                f'<a href="/emergency/search?{lib_q}">search your emergency manuals</a>.'
                "</section>"
            )

    groups: tuple[tuple[str, set[str]], ...] = (
        ("Medical, Disaster & Veterinary", {"medical", "disaster", "vet"}),
        ("Repair, Radio, Food & Bikes", {"repair_radio", "food_garden", "bicycles"}),
        ("General Reference, Science & Computing", {"general", "science", "tech", "other"}),
    )
    group_sections: list[str] = []
    for heading, domain_set in groups:
        members = [a for a in archives if a.domain in domain_set]
        if not members:
            continue
        tiles: list[str] = []
        for a in members:
            framed_browse = "/kiwix/?" + urllib.parse.urlencode({"open": a.browse_url})
            count_txt = (
                f"{a.article_count:,} articles" if a.article_count > 0 else "Offline archive"
            )
            desc_html = (
                f'<p class="enc-desc">{html.escape(a.description)}</p>' if a.description else ""
            )
            tiles.append(
                '<div class="enc-card">'
                '<div class="enc-card-body">'
                f'<h3><a href="{html.escape(framed_browse, quote=True)}">'
                f"{html.escape(a.title)}</a></h3>"
                f"{desc_html}"
                f'<span class="enc-count">{html.escape(count_txt)}</span>'
                "</div>"
                '<div class="enc-card-act">'
                f'<a class="btn" href="{html.escape(framed_browse, quote=True)}">Open</a>'
                "</div>"
                "</div>"
            )
        group_sections.append(
            f'<section class="enc-group"><h2>{html.escape(heading)}</h2>'
            f'<div class="enc-grid">{"".join(tiles)}</div></section>'
        )

    directory_html = "".join(group_sections)
    if clean_q:
        directory_block = (
            '<details class="panel enc-dir-fold">'
            f"<summary>Browse all {archive_count} installed encyclopedias</summary>"
            f'<div class="enc-dir-inner">{directory_html}</div>'
            "</details>"
        )
    else:
        directory_block = f'<div class="panel">{directory_html}</div>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Offline Encyclopedia — Stormlamp</title>
  <style>
{BASE_THEME_CSS}
  .enc-search {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    align-items: center;
  }}
  .enc-search input[type=search] {{
    flex: 2 1 240px;
    min-height: 40px;
    padding: 0.45rem 0.75rem;
    font-size: 0.94rem;
    border: 1px solid var(--line-strong);
    border-radius: 8px;
    background: var(--card);
    color: var(--ink);
  }}
  .enc-search select {{
    flex: 1 1 180px;
    min-height: 40px;
    padding: 0.42rem 0.65rem;
    font-size: 0.88rem;
    border: 1px solid var(--line-strong);
    border-radius: 8px;
    background: var(--card);
    color: var(--ink);
    max-width: 100%;
  }}
  .enc-search input[type=search]:focus, .enc-search select:focus {{
    outline: none;
    border-color: var(--accent);
  }}
  .enc-res-bar {{
    font-size: 0.88rem;
    color: var(--muted);
    margin-bottom: 0.7rem;
  }}
  .enc-res-bar strong {{ color: var(--ink); }}
  .enc-hit {{
    border-top: 1px solid var(--line);
    padding: 0.75rem 0 0.25rem;
    margin-top: 0.65rem;
  }}
  .enc-hit-head {{
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    justify-content: space-between;
    gap: 0.4rem;
  }}
  .enc-hit h3 {{ margin: 0; font-size: 1rem; }}
  .pill-tag {{
    font-size: 0.74rem;
    font-weight: 600;
    padding: 0.14rem 0.48rem;
    border-radius: 999px;
    background: var(--accent-soft);
    color: var(--accent);
  }}
  .enc-snippet {{
    margin: 0.38rem 0 0.55rem;
    font-size: 0.88rem;
    color: var(--muted);
  }}
  .enc-actions {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
  }}
  .enc-group + .enc-group {{
    margin-top: 1.15rem;
    padding-top: 1rem;
    border-top: 1px solid var(--line);
  }}
  .enc-group h2 {{
    margin: 0 0 0.65rem;
    font-size: 1.02rem;
  }}
  .enc-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
    gap: 0.65rem;
  }}
  .enc-card {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.6rem;
    padding: 0.7rem 0.8rem;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--bg);
  }}
  .enc-card h3 {{
    margin: 0;
    font-size: 0.93rem;
    line-height: 1.3;
  }}
  .enc-card h3 a {{
    color: var(--ink);
    text-decoration: none;
  }}
  .enc-card h3 a:hover {{ text-decoration: underline; color: var(--accent); }}
  .enc-desc {{
    margin: 0.25rem 0 0.3rem;
    font-size: 0.8rem;
    color: var(--muted);
    line-height: 1.35;
  }}
  .enc-count {{
    font-size: 0.74rem;
    color: var(--muted);
    font-weight: 600;
  }}
  .enc-dir-fold summary {{
    cursor: pointer;
    font-weight: 600;
    color: var(--accent);
  }}
  .enc-dir-inner {{ margin-top: 0.85rem; }}
  </style>
</head>
<body>
<div class="wrap">
  {site_hdr}
  <section class="panel" aria-label="Search offline encyclopedias">
    <form class="enc-search" action="/kiwix/" method="get">
      <input type="search" name="q" value="{html.escape(clean_q, quote=True)}"
        placeholder="{html.escape(placeholder, quote=True)}"
        aria-label="Search across offline encyclopedias">
      <select name="zim" aria-label="Filter by encyclopedia">{options_html}</select>
      <button type="submit" class="btn btn-primary">Search</button>
    </form>
  </section>
  {results_html}
  {directory_block}
</div>
</body>
</html>"""


def _render_encyclopedia_frame_html(
    *,
    open_url: str,
    back_query: str,
    back_zim: str,
    show_ai_chat: bool,
    from_viewer_hash: bool = False,
) -> str:
    back_params: dict[str, str] = {}
    if back_query.strip():
        back_params["q"] = back_query.strip()
    if back_zim.strip():
        back_params["zim"] = back_zim.strip()
    back_href = "/kiwix/?" + urllib.parse.urlencode(back_params) if back_params else "/kiwix/"
    back_label = "Results" if back_query.strip() else "Encyclopedias"
    iframe_src = "about:blank" if from_viewer_hash else open_url
    raw_href = "/kiwix/" if from_viewer_hash else open_url
    chat_link = (
        '<a class="kbar-link" href="/emergency/chat">AI Chat</a>' if show_ai_chat else ""
    )
    frame_js = f"""
(function() {{
  const frame = document.getElementById('kiwix-frame');
  const rawLink = document.getElementById('kiwix-raw-link');
  const backLink = document.getElementById('kiwix-back-link');
  const fromHash = {'true' if from_viewer_hash else 'false'};
  if (fromHash) {{
    const rawHash = window.location.hash ? window.location.hash.slice(1) : '';
    if (!rawHash || rawHash.indexOf('..') !== -1 || rawHash.charAt(0) === '/'
        || !/^[A-Za-z0-9._~:@!$&'()*+,;=%/-]+$/.test(rawHash)) {{
      window.location.replace('/kiwix/');
      return;
    }}
    const target = '/kiwix/content/' + rawHash;
    frame.src = target;
    if (rawLink) rawLink.href = target;
  }}
  try {{
    const ref = document.referrer ? new URL(document.referrer) : null;
    if (ref && ref.origin === window.location.origin && ref.pathname === '/emergency/search'
        && ref.searchParams.get('q') && backLink && !{json.dumps(bool(back_query.strip()))}) {{
      backLink.href = ref.pathname + ref.search;
      backLink.textContent = '\u2190 Search';
    }}
  }} catch (err) {{}}
  frame.addEventListener('load', function() {{
    try {{
      const loc = frame.contentWindow && frame.contentWindow.location;
      if (loc && loc.pathname && loc.pathname.indexOf('/kiwix/content/') === 0) {{
        const cur = loc.pathname + (loc.search || '') + (loc.hash || '');
        if (rawLink) rawLink.href = cur;
        const docTitle = frame.contentDocument && frame.contentDocument.title;
        if (docTitle) document.title = docTitle + ' — Stormlamp Encyclopedia';
      }}
    }} catch (err) {{}}
  }});
}})();
"""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Encyclopedia Reader — Stormlamp</title>
  <style>
  :root {{
    --bg: #f6f5f2;
    --card: #ffffff;
    --subtle: #f1efe9;
    --ink: #18181b;
    --muted: #57534e;
    --line: #e4e1d9;
    --line-strong: #c9c4b8;
    --accent: #1d3557;
    --brand: #991b1b;
  }}
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    overflow: hidden;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--ink);
  }}
  .kframe-shell {{
    display: flex;
    flex-direction: column;
    width: 100%;
    height: 100dvh;
  }}
  header.kbar {{
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.32rem 0.6rem;
    min-height: 44px;
    background: var(--card);
    border-top: 3px solid var(--brand);
    border-bottom: 1px solid var(--line);
  }}
  .kbar-back {{
    display: inline-flex;
    align-items: center;
    min-height: 34px;
    padding: 0 0.58rem;
    border-radius: 7px;
    border: 1px solid var(--line-strong);
    background: var(--subtle);
    color: var(--ink);
    font-size: 0.8rem;
    font-weight: 700;
    text-decoration: none;
    white-space: nowrap;
  }}
  .kbar-back:hover {{ border-color: var(--accent); color: var(--accent); }}
  .kbar-search {{
    display: flex;
    flex: 1 1 180px;
    gap: 0.32rem;
    min-width: 0;
    max-width: 380px;
  }}
  .kbar-search input {{
    flex: 1 1 auto;
    min-width: 0;
    height: 34px;
    padding: 0 0.55rem;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    font-size: 0.82rem;
    background: var(--bg);
    color: var(--ink);
  }}
  .kbar-search button {{
    height: 34px;
    padding: 0 0.55rem;
    border: 1px solid var(--accent);
    border-radius: 7px;
    background: var(--accent);
    color: #fff;
    font-size: 0.78rem;
    font-weight: 600;
    cursor: pointer;
  }}
  .kbar-nav {{
    display: flex;
    align-items: center;
    gap: 0.25rem;
    margin-left: auto;
  }}
  .kbar-link {{
    display: inline-flex;
    align-items: center;
    min-height: 34px;
    padding: 0 0.48rem;
    border-radius: 6px;
    color: var(--muted);
    font-size: 0.79rem;
    font-weight: 600;
    text-decoration: none;
    white-space: nowrap;
  }}
  .kbar-link:hover {{ background: var(--subtle); color: var(--ink); }}
  #kiwix-frame {{
    flex: 1 1 auto;
    width: 100%;
    height: 100%;
    border: 0;
    background: #ffffff;
  }}
  @media (max-width: 680px) {{
    header.kbar {{ padding: 0.28rem 0.4rem; gap: 0.22rem; }}
    .kbar-search {{ display: none; }}
    .kbar-back {{ padding: 0 0.46rem; font-size: 0.76rem; }}
    .kbar-nav {{ gap: 0.12rem; }}
    .kbar-link {{ padding: 0 0.36rem; font-size: 0.75rem; }}
  }}
  </style>
</head>
<body>
<div class="kframe-shell">
  <header class="kbar">
    <a class="kbar-back" id="kiwix-back-link"
      href="{html.escape(back_href, quote=True)}">&larr; {html.escape(back_label)}</a>
    <form class="kbar-search" action="/kiwix/" method="get">
      <input type="search" name="q" value="{html.escape(back_query.strip(), quote=True)}"
        placeholder="Search all encyclopedias..." aria-label="Search all encyclopedias">
      <button type="submit">Search</button>
    </form>
    <nav class="kbar-nav" aria-label="Stormlamp shortcuts">
      <a class="kbar-link" href="/emergency">Library</a>
      <a class="kbar-link" href="/emergency/maps">Maps</a>
      {chat_link}
      <a class="kbar-link" id="kiwix-raw-link"
        href="{html.escape(raw_href, quote=True)}">Full &#8599;</a>
    </nav>
  </header>
  <iframe id="kiwix-frame" src="{html.escape(iframe_src, quote=True)}"
    title="Offline Encyclopedia Article"></iframe>
</div>
<script>{frame_js}</script>
</body>
</html>"""


def _render_emergency_portal_html(
    *,
    query: str,
    cards: list[GoldenMinuteCard],
    matched_cards: list[GoldenMinuteCard],
    tier1_hits: list[SearchHit],
    zim_hits: list[ZimHit],
    stats: dict[str, int],
    show_ai_chat: bool = True,
    scope: str = "all",
    doc_filter: str = "",
    doc_filter_title: str = "",
    closest_hits: list[SearchHit] | None = None,
    corrected_query: str = "",
    misspelled_words: list[str] | None = None,
    cards_outside_filter: list[GoldenMinuteCard] | None = None,
    kiwix_installed: bool = True,
    doc_return_page: int | None = None,
    guide_hits: list[GuideSectionHit] | None = None,
) -> str:
    """Render the library home / search results page.

    `tier1_hits` are manual pages that contain the query's words. `closest_hits` are pages a
    semantic embedder ranked nearest when no page contains them; they are listed apart,
    under a heading that says so, and never counted as matches. `corrected_query` is set
    when the results are for a spelling correction of `query`; the search box keeps what
    the person typed.
    """
    escaped_q = html.escape(corrected_query or query)
    has_query = bool(query.strip())
    clean_scope = scope if any(k == scope for k, _ in _SEARCH_SCOPES) else "all"
    default_cards = [c for c in cards if c.default_selected] or cards
    active_cards = matched_cards if has_query and matched_cards else default_cards

    def _render_card_article(c: GoldenMinuteCard) -> str:
        first_txt = html.escape(c.first_action.replace(" -> ", " → "))
        first_html = (
            f'<div class="first-act"><strong>First:</strong> {first_txt}</div>'
            if c.first_action
            else ""
        )
        diagram_html = render_card_diagram_html(c)
        raw_table = render_card_table_html(c, table_class="card-ref-table")
        table_html = f'<div class="card-table-wrap">{raw_table}</div>' if raw_table else ""
        step_items = render_card_steps_items_html(c)
        never_items = "".join(
            f"<li>{html.escape(n.replace(' -> ', ' → '))}</li>" for n in c.never_do
        )
        never_html = (
            f'  <div class="never"><strong>Do not:</strong><ul>{never_items}</ul></div>\n'
            if c.never_do
            else ""
        )
        steps_html = f'  <ol class="card-steps">{step_items}</ol>\n' if step_items else ""
        code_txt = html.escape(c.code or c.urgency.upper())
        return (
            f'<article class="emerg-card" id="{html.escape(c.id)}">\n'
            f'  <div class="card-head">\n'
            f'    <span class="code-pill">{code_txt}</span>\n'
            f"    <h3>{html.escape(c.title)}</h3>\n"
            f"  </div>\n"
            f'  <p class="card-summary">{html.escape(c.summary)}</p>\n'
            f"  {first_html}\n"
            f"  {diagram_html}\n"
            f"{steps_html}"
            f"  {table_html}\n"
            f"{never_html}"
            f"</article>"
        )

    cards_html = [_render_card_article(c) for c in active_cards]

    card_jump_pills = "".join(
        f'<a class="jump-pill" href="#{html.escape(c.id)}">'
        f'<span class="jp-code">{html.escape(c.code or "")}</span>'
        f"{html.escape(c.title.split(':')[0].split('(')[0].strip())}</a>"
        for c in active_cards
    )

    topic_chips = "".join(
        f'<a class="topic-chip" href="/emergency/search?q={urllib.parse.quote_plus(q_val)}">'
        f"{html.escape(lbl)}</a>"
        for lbl, q_val in _QUICK_SEARCH_TOPICS
    )

    scope_bar_html = ""
    if has_query and not doc_filter:
        q_enc = urllib.parse.quote_plus(query)
        scope_links: list[str] = []
        for s_key, s_lbl in _SEARCH_SCOPES:
            href = (
                f"/emergency/search?q={q_enc}"
                if s_key == "all"
                else f"/emergency/search?q={q_enc}&amp;scope={s_key}"
            )
            cls = "scope-pill active" if s_key == clean_scope else "scope-pill"
            scope_links.append(f'<a class="{cls}" href="{href}">{html.escape(s_lbl)}</a>')
        scope_bar_html = (
            '<div class="scope-row" role="navigation" aria-label="Filter search scope">'
            '<span class="topic-lbl">Filter:</span>'
            f"{''.join(scope_links)}</div>"
        )

    doc_banner_html = ""
    doc_hidden_input = ""
    if doc_filter:
        doc_lbl = html.escape(doc_filter_title or doc_filter)
        all_href = (
            f"/emergency/search?q={urllib.parse.quote_plus(query)}"
            if has_query
            else "/emergency"
        )
        # Go back to the page the person was reading, not always to page 1.
        return_page = doc_return_page or 1
        reader_href = f"/emergency/reader/{urllib.parse.quote(doc_filter)}/{return_page}"
        reader_lbl = f"Back to page {return_page}" if doc_return_page else "Open Page 1"
        doc_banner_html = (
            '<div class="doc-scope-bar">'
            f'<span>Searching inside: <strong>{doc_lbl}</strong></span>'
            '<span class="doc-scope-links">'
            f'<a href="{html.escape(reader_href)}">{reader_lbl}</a> &middot; '
            f'<a href="{html.escape(all_href)}">Search all manuals</a>'
            "</span></div>"
        )
        doc_hidden_input = f'<input type="hidden" name="doc" value="{html.escape(doc_filter, quote=True)}">'
        if doc_return_page:
            doc_hidden_input += f'<input type="hidden" name="p" value="{doc_return_page}">'

    scope_hidden_input = (
        f'<input type="hidden" name="scope" value="{html.escape(clean_scope, quote=True)}">'
        if clean_scope != "all" and not doc_filter
        else ""
    )

    spelling_note_html = ""
    if has_query and corrected_query:
        typed = ", ".join(f"&ldquo;{html.escape(w)}&rdquo;" for w in (misspelled_words or []))
        exact_href = f"/emergency/search?q={urllib.parse.quote_plus(query)}&amp;exact=1"
        if clean_scope != "all" and not doc_filter:
            exact_href += f"&amp;scope={clean_scope}"
        if doc_filter:
            exact_href += f"&amp;doc={urllib.parse.quote(doc_filter)}"
        spelling_note_html = (
            '<p class="spelling-note" id="spelling-note" role="status">'
            f"Showing results for <strong>{html.escape(corrected_query)}</strong>. "
            f"Nothing in your library contains {typed}. "
            f'<a href="{exact_href}">Search for it anyway</a></p>'
        )

    # A filter narrows the manuals. It must not make a matching quick card vanish without a
    # trace: name the cards it left out and link to them in the unfiltered results.
    outside_cards_html = ""
    if has_query and cards_outside_filter and not doc_filter:
        all_href = f"/emergency/search?q={urllib.parse.quote_plus(corrected_query or query)}"
        outside_links = "".join(
            f'<a class="jump-pill" href="{all_href}#{html.escape(c.id)}">'
            f'<span class="jp-code">{html.escape(c.code or "")}</span>'
            f"{html.escape(c.title.split(':')[0].split('(')[0].strip())}</a>"
            for c in cards_outside_filter
        )
        outside_cards_html = (
            '<div class="outside-cards" id="cards-outside-filter">'
            '<span class="topic-lbl">Quick cards outside this filter:</span>'
            f"{outside_links}</div>"
        )

    results_html = ""
    matched_cards_section = ""
    # Highlight only the words the person typed. The clinical synonyms that widened the
    # search ("cool", "fluid" for "burns") still decide where an excerpt starts when the
    # typed words are not on the page.
    highlight_terms, synonym_terms = expand_query_tokens(corrected_query or query)
    if has_query:
        if matched_cards and not doc_filter and clean_scope in ("all", "medical", "water_food"):
            matched_cards_section = (
                '<section class="section-blk">\n'
                '  <div class="section-hdr">\n'
                f"    <h2>Matching Quick Cards ({len(matched_cards)})</h2>\n"
                '    <a class="section-link" href="/emergency/binder">All printable cards &rarr;</a>\n'
                "  </div>\n"
                f"  {''.join(_render_card_article(c) for c in matched_cards)}\n"
                "</section>"
            )

        def _render_manual_hit(idx: int, h: SearchHit) -> str:
            reader_href = f"/emergency/reader/{urllib.parse.quote(h.doc_id)}/{h.page_start}"
            img_tag = ""
            if h.diagram_url:
                loading_attr = ' loading="lazy"' if idx >= 2 else ""
                scan_inner = (
                    f'<div class="diagram"><a href="{html.escape(reader_href)}">'
                    f'<img src="{html.escape(h.diagram_url)}" '
                    f'alt="{html.escape(h.title)}, page {h.page_start}"{loading_attr}>'
                    f'<span class="scan-cap">Top of page {h.page_start}. '
                    "Tap to open the full page.</span>"
                    f"</a></div>"
                )
                if idx < 2:
                    img_tag = scan_inner
                else:
                    img_tag = (
                        '<details class="scan-toggle">'
                        f"<summary>Show scanned page {h.page_start}</summary>"
                        f"{scan_inner}</details>"
                    )
            reader_link = (
                f'<a class="btn primary" href="{html.escape(reader_href)}">'
                f"Open Page {h.page_start}</a>"
            )
            is_pdf = bool(h.pdf_url) and ".pdf" in h.pdf_url.split("#", 1)[0].lower()
            pdf_link = (
                f'<a class="btn" href="{html.escape(h.pdf_url)}">Full PDF</a>'
                if is_pdf
                else ""
            )
            sec_txt = html.escape(h.section_heading)
            meta_parts: list[str] = []
            if h.trust_level == "user_local":
                trust_lbl = html.escape(_format_trust_label(h.trust_level))
                meta_parts.append(f'<span class="pill-tag accent">{trust_lbl}</span>')
            if h.section_heading:
                meta_parts.append(f"<span>{sec_txt}</span>")
            meta_html = f'<div class="meta">{" ".join(meta_parts)}</div>' if meta_parts else ""
            page_badge = f"Page {h.page_start}"
            typed_pattern = _term_pattern(highlight_terms)
            on_page = typed_pattern is not None and typed_pattern.search(h.content_markdown)
            excerpt_html = _highlight_terms(
                _markdown_snippet_to_safe_html(
                    _search_excerpt_markdown(
                        h.content_markdown, highlight_terms if on_page else synonym_terms
                    )
                ),
                highlight_terms,
            )
            return (
                f"""
                <article class="hit">
                  <div class="hit-head">
                    <h3>{html.escape(h.title)}</h3>
                    <span class="cite">{page_badge}</span>
                  </div>
                  {meta_html}
                  <div class="md-body">{excerpt_html}</div>
                  <div class="actions">{reader_link} {pdf_link}</div>
                  {img_tag}
                </article>
                """
            )

        hit_blocks: list[str] = [_render_manual_hit(i, h) for i, h in enumerate(tier1_hits)]
        for zh in zim_hits:
            kurl = html.escape(zh.kiwix_url)
            framed_url = html.escape(
                "/kiwix/?" + urllib.parse.urlencode({"open": zh.kiwix_url}),
                quote=True,
            )
            hit_blocks.append(
                f"""
                <article class="hit zim">
                  <div class="hit-head">
                    <h3>{html.escape(zh.title)}</h3>
                    <span class="pill-tag">Encyclopedia</span>
                  </div>
                  <p class="zim-snippet">{html.escape(zh.snippet)}</p>
                  <div class="actions">
                    <a class="btn btn-primary" href="{framed_url}">Open Illustrated Article</a>
                    <a class="btn" href="{kurl}">Full Page</a>
                  </div>
                </article>
                """
            )
        if not hit_blocks:
            scoped = clean_scope != "all" and not doc_filter
            where = (
                "this manual"
                if doc_filter
                else {
                    "all": "your library",
                    "household": "your household guides",
                    "kiwix": "the encyclopedia",
                }.get(clean_scope, f"the {dict(_SEARCH_SCOPES)[clean_scope]} manuals")
            )
            widen_html = (
                f'<a href="/emergency/search?q={urllib.parse.quote_plus(corrected_query or query)}">'
                f"Search everything for &ldquo;{escaped_q}&rdquo;</a>. "
                if scoped
                else ""
            )
            kiwix_link = ' and <a href="/kiwix/">the encyclopedia</a>' if kiwix_installed else ""
            if clean_scope == "kiwix" and not doc_filter and not kiwix_installed:
                # Nothing was searched, so do not word it as a failed search.
                hit_blocks.append(
                    '<div class="panel empty-msg" id="no-results" role="status">'
                    "<strong>The offline encyclopedia (Kiwix) is not set up on this Stormlamp, "
                    "so this filter has nothing to search.</strong> "
                    f"{widen_html}"
                    "The quick cards are below, or browse "
                    '<a href="/emergency/manuals">all manuals</a>.</div>'
                )
            elif matched_cards_section:
                # A quick card matched and sits above this message.
                hit_blocks.append(
                    '<div class="panel empty-msg" id="no-results" role="status">'
                    f"<strong>No page in {where} mentions &ldquo;{escaped_q}&rdquo;.</strong> "
                    "Only the quick cards above matched. "
                    f"{widen_html}"
                    f'You can also browse <a href="/emergency/manuals">all manuals</a>{kiwix_link}.'
                    "</div>"
                )
            else:
                hit_blocks.append(
                    '<div class="panel empty-msg" id="no-results" role="status">'
                    f"<strong>No page in {where} mentions &ldquo;{escaped_q}&rdquo;.</strong> "
                    f"{widen_html}"
                    "Check the spelling or try different words. "
                    "The quick cards are below, or browse "
                    f'<a href="/emergency/manuals">all manuals</a>{kiwix_link}.</div>'
                )
        if closest_hits:
            # Under a quick card these stay folded: the card is the answer, and pages that
            # never say the words read as the tool being confused. With no card they are
            # the only thing to show, so they start open.
            n_closest = len(closest_hits)
            other = "other " if (tier1_hits or zim_hits) else ""
            closest_open = "" if matched_cards_section else " open"
            hit_blocks.append(
                f'<details class="closest" id="closest-pages"{closest_open}>'
                f"<summary>{n_closest} {other}{'page' if n_closest == 1 else 'pages'} "
                "without your words</summary>"
                '<p class="closest-note">These pages do not mention your words. They are the '
                "nearest by topic and may be unrelated.</p>"
                + "".join(_render_manual_hit(i + 2, h) for i, h in enumerate(closest_hits))
                + "</details>"
            )

        counts_parts: list[str] = []
        if tier1_hits:
            counts_parts.append(f"{len(tier1_hits)} manual {'page' if len(tier1_hits) == 1 else 'pages'}")
        if zim_hits:
            counts_parts.append(
                f"{len(zim_hits)} encyclopedia {'article' if len(zim_hits) == 1 else 'articles'}"
            )
        if counts_parts:
            counts_txt = " &middot; ".join(counts_parts)
        else:
            counts_txt = "No manual pages" if matched_cards_section else "No matches"
        results_title = (
            "Manual and encyclopedia pages that mention your words"
            if zim_hits or clean_scope == "kiwix"
            else "Manual pages that mention your words"
        )
        guide_hits_section = ""
        if guide_hits and not doc_filter and clean_scope in ("all", "water_food", "household"):
            guide_cards: list[str] = []
            for gh in guide_hits:
                excerpt = gh.summary
                if len(excerpt) > 260:
                    excerpt = excerpt[:257].rsplit(" ", 1)[0] + "..."
                hi_excerpt = _highlight_terms(html.escape(excerpt), highlight_terms)
                guide_cards.append(
                    f'<article class="guide-hit">\n'
                    f'  <div class="hit-head">\n'
                    f'    <h3><a href="{html.escape(gh.href)}">{html.escape(gh.title)}</a></h3>\n'
                    f'    <span class="pill-tag accent">{html.escape(gh.badge)}</span>\n'
                    f"  </div>\n"
                    f'  <p class="zim-snippet">{hi_excerpt}</p>\n'
                    f'  <div class="actions"><a class="btn" href="{html.escape(gh.href)}">'
                    f"Open {html.escape(gh.badge)} &rarr;</a></div>\n"
                    f"</article>"
                )
            guide_hits_section = (
                '<section class="section-blk" id="matching-guides">\n'
                '  <div class="section-hdr">\n'
                f"    <h2>Household Plans &amp; Gear Guides ({len(guide_hits)})</h2>\n"
                '    <a class="section-link" href="/emergency/plan">All plans &rarr;</a>\n'
                "  </div>\n"
                f"  {''.join(guide_cards)}\n"
                "</section>"
            )

        ors_note_html = (
            _ors_reconciliation_html()
            if _is_ors_reconciliation_query(corrected_query or query)
            and clean_scope in ("all", "medical", "water_food")
            else ""
        )

        results_html = (
            f"{spelling_note_html}\n"
            f"{ors_note_html}\n"
            f"{matched_cards_section}\n"
            f"{guide_hits_section}\n"
            f"{outside_cards_html}\n"
            '<section class="section-blk">\n'
            '  <div class="section-hdr">\n'
            f"    <h2>{results_title}</h2>\n"
            f'    <span class="res-meta">{counts_txt} &middot; '
            '<a class="section-link" href="/emergency">Clear search</a></span>\n'
            "  </div>\n"
            f"  {''.join(hit_blocks)}\n"
            "</section>"
        )

    doc_cnt = stats["documents"]
    page_cnt = stats["pages"]
    subtitle = (
        f"Offline medical manuals, quick-reference cards, and household guides "
        f"({doc_cnt} manuals, {page_cnt:,} pages)."
    )
    site_hdr = render_site_header(
        title="Emergency Library",
        subtitle=subtitle,
        active="emergency",
        show_ai_chat=show_ai_chat,
    )

    prep_ahead_html = ""
    if not has_query and not doc_filter:
        empty_corpus_note = (
            '<div class="prep-empty-note">'
            "No PDF manuals are indexed yet. Run "
            "<code>./stormlamp fetch --preset starter &amp;&amp; ./stormlamp ingest</code> "
            'on the host, or <a href="/emergency/upload">upload household PDFs</a>.'
            "</div>"
            if doc_cnt == 0
            else ""
        )
        prep_ahead_html = (
            '<section class="prep-ahead-bar" aria-label="Prepare ahead of time">\n'
            '  <div class="prep-ahead-main">\n'
            '    <div><strong>Preparing ahead of time?</strong> '
            "Fill out your household Stay &amp; Leave plans, size water and food stores, "
            "and print emergency cards before power or internet drops.</div>\n"
            '    <div class="prep-ahead-links">\n'
            '      <a class="btn primary" href="/emergency/plan">Make Stay &amp; Leave Plans &rarr;</a>\n'
            '      <a class="btn" href="/emergency/prep">Supply Planner</a>\n'
            '      <a class="btn" href="/emergency/binder">Print Cards</a>\n'
            '      <a class="btn" href="/emergency/gear">Gear Specs</a>\n'
            "    </div>\n"
            "  </div>\n"
            f"  {empty_corpus_note}\n"
            "</section>"
        )

    # Results pages drop the starter chips and the tagline on phones, so the matched card's
    # first action and its steps are on screen without scrolling.
    body_class = "has-query" if has_query else "no-query"

    cards_section = ""
    if not has_query or not matched_cards:
        cards_heading = (
            "Quick Emergency Cards"
            if not has_query
            else "Core Quick Emergency Cards"
        )
        cards_section = (
            '<section class="section-blk">\n'
            '  <div class="section-hdr">\n'
            f"    <h2>{cards_heading}</h2>\n"
            f'    <a class="section-link" href="/emergency/binder">'
            f"Customize &amp; print all {len(cards)} cards &rarr;</a>\n"
            "  </div>\n"
            f'  <nav class="jump-strip" aria-label="Jump to quick card">{card_jump_pills}</nav>\n'
            f"  {''.join(cards_html)}\n"
            "</section>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Emergency Library</title>
  <style>
{BASE_THEME_CSS}
  .search-panel {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.9rem 1.1rem;
    margin-bottom: 1rem;
  }}
  form.search {{
    display: flex;
    gap: 0.5rem;
    flex-wrap: wrap;
  }}
  input[type=search] {{
    flex: 1 1 260px;
    min-height: 42px;
    padding: 0.55rem 0.75rem;
    font-size: 0.98rem;
    color: var(--ink);
    background: var(--card);
    border: 1px solid var(--line-strong);
    border-radius: 7px;
  }}
  input[type=search]:focus {{
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14);
  }}
  .search-btn {{
    min-height: 42px;
    padding: 0.5rem 1.15rem;
    font-size: 0.94rem;
  }}
  .topic-row {{
    display: flex;
    align-items: center;
    gap: 0.35rem;
    flex-wrap: wrap;
    margin-top: 0.6rem;
    font-size: 0.8rem;
  }}
  .topic-lbl {{
    color: var(--muted);
    font-weight: 600;
    margin-right: 0.15rem;
  }}
  .prep-ahead-bar {{
    background: var(--card);
    border: 1px solid var(--line);
    border-left: 3px solid var(--accent);
    border-radius: var(--radius);
    padding: 0.75rem 1rem;
    margin-bottom: 0.9rem;
    font-size: 0.88rem;
  }}
  .prep-ahead-main {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.65rem 1rem;
    flex-wrap: wrap;
  }}
  .prep-ahead-links {{
    display: flex;
    align-items: center;
    gap: 0.4rem;
    flex-wrap: wrap;
  }}
  .prep-empty-note {{
    margin-top: 0.55rem;
    padding-top: 0.5rem;
    border-top: 1px solid var(--line);
    font-size: 0.83rem;
    color: var(--muted);
  }}
  .prep-empty-note a {{ color: var(--accent); font-weight: 600; text-decoration: none; }}
  .prep-empty-note a:hover {{ text-decoration: underline; }}
  .topic-chip {{
    display: inline-flex;
    align-items: center;
    min-height: 34px;
    color: var(--muted);
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 999px;
    padding: 0.16rem 0.68rem;
    text-decoration: none;
    font-weight: 500;
  }}
  .topic-chip:hover {{
    color: var(--accent);
    border-color: var(--accent);
    background: var(--accent-soft);
  }}
  .scope-row {{
    display: flex;
    align-items: center;
    gap: 0.35rem;
    flex-wrap: wrap;
    margin-top: 0.65rem;
    padding-top: 0.55rem;
    border-top: 1px solid var(--line);
    font-size: 0.82rem;
  }}
  .scope-pill {{
    color: var(--muted);
    background: var(--card);
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    padding: 0.22rem 0.65rem;
    text-decoration: none;
    font-weight: 600;
  }}
  .scope-pill:hover {{
    color: var(--accent);
    border-color: var(--accent);
    background: var(--accent-soft);
  }}
  .scope-pill.active {{
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }}
  .doc-scope-bar {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.4rem 0.8rem;
    margin-top: 0.6rem;
    padding: 0.5rem 0.75rem;
    background: var(--accent-soft);
    border: 1px solid #cbd9ec;
    border-radius: 7px;
    font-size: 0.84rem;
    color: var(--ink);
  }}
  .doc-scope-links a {{
    color: var(--accent);
    font-weight: 600;
    text-decoration: none;
  }}
  .doc-scope-links a:hover {{ text-decoration: underline; }}

  .section-blk {{ margin-bottom: 1.25rem; }}
  .section-hdr {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 0.45rem 0.8rem;
    margin: 0 0 0.65rem 0;
  }}
  .section-hdr h2 {{
    margin: 0;
    font-size: 1.05rem;
    font-weight: 700;
    color: var(--ink);
  }}
  .section-link {{
    font-size: 0.84rem;
    font-weight: 600;
    color: var(--accent);
    text-decoration: none;
  }}
  .section-link:hover {{ text-decoration: underline; }}
  .res-meta {{ font-size: 0.83rem; color: var(--muted); }}

  .jump-strip {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
    margin-bottom: 0.8rem;
  }}
  .jump-pill {{
    display: inline-flex;
    align-items: center;
    min-height: 36px;
    gap: 0.32rem;
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 0.28rem 0.65rem;
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--ink);
    text-decoration: none;
  }}
  .jump-pill:hover {{
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-soft);
  }}
  .jp-code {{
    font-size: 0.72rem;
    font-weight: 700;
    color: var(--brand);
    background: var(--danger-bg);
    padding: 0.05rem 0.32rem;
    border-radius: 4px;
  }}

  .emerg-card, .hit, .guide-hit {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.95rem 1.1rem;
    margin-bottom: 0.8rem;
    scroll-margin-top: 1rem;
  }}
  .guide-hit h3 {{
    margin: 0;
    font-size: 1rem;
    font-weight: 700;
    line-height: 1.25;
  }}
  .guide-hit h3 a {{
    color: var(--ink);
    text-decoration: none;
  }}
  .guide-hit h3 a:hover {{
    color: var(--accent);
    text-decoration: underline;
  }}
  .guide-hit mark {{
    background: #fff1a8;
    color: inherit;
    padding: 0 0.1em;
    border-radius: 2px;
  }}
  .emerg-card .card-diagram {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.65rem;
    margin: 0.45rem 0 0.65rem 0;
    padding: 0.5rem 0.65rem;
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 7px;
  }}
  .emerg-card .diag-box {{
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.2rem;
    text-align: center;
  }}
  .emerg-card .diag-cap, .emerg-card .diag-mid {{
    font-size: 0.72rem;
    font-weight: 700;
    line-height: 1.2;
    color: var(--ink);
    text-align: center;
  }}
  .emerg-card .card-diagram svg {{
    max-width: 120px;
    height: auto;
    display: block;
  }}
  .card-table-wrap {{
    overflow-x: auto;
    margin: 0.45rem 0 0.6rem 0;
  }}
  .card-ref-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 0.85rem;
  }}
  .card-ref-table th, .card-ref-table td {{
    border: 1px solid var(--line-strong);
    padding: 0.36rem 0.52rem;
    text-align: left;
    vertical-align: top;
  }}
  .card-ref-table th {{
    background: var(--subtle);
    font-weight: 700;
    color: var(--ink);
  }}
  .card-head {{
    display: flex;
    align-items: center;
    gap: 0.55rem;
    flex-wrap: wrap;
    margin-bottom: 0.3rem;
  }}
  .code-pill {{
    font-size: 0.74rem;
    font-weight: 800;
    letter-spacing: 0.03em;
    background: var(--ink);
    color: #ffffff;
    padding: 0.14rem 0.48rem;
    border-radius: 5px;
    flex-shrink: 0;
  }}
  .emerg-card h3, .hit h3 {{
    margin: 0;
    font-size: 1.02rem;
    font-weight: 700;
    color: var(--ink);
    line-height: 1.25;
  }}
  .card-summary {{
    margin: 0.15rem 0 0.6rem 0;
    font-size: 0.88rem;
    color: var(--muted);
  }}
  .first-act {{
    background: var(--accent-soft);
    border: 1px solid #cbd9ec;
    border-left: 3px solid var(--accent);
    border-radius: 7px;
    padding: 0.5rem 0.75rem;
    margin: 0.45rem 0 0.65rem 0;
    font-size: 0.9rem;
    color: var(--ink);
  }}
  .first-act strong {{ color: var(--accent); }}
  .card-steps {{
    margin: 0.35rem 0 0.65rem 0;
    padding-left: 1.35rem;
    font-size: 0.9rem;
  }}
  .card-steps li {{ margin-bottom: 0.3rem; }}
  .never {{
    background: var(--danger-bg);
    border: 1px solid #fecaca;
    border-left: 3px solid var(--danger-line);
    border-radius: 7px;
    padding: 0.5rem 0.75rem;
    margin-top: 0.5rem;
    font-size: 0.86rem;
    color: var(--danger-ink);
  }}
  .never strong {{ color: var(--brand); }}
  .never ul {{ margin: 0.25rem 0 0 0; padding-left: 1.2rem; }}
  .never li {{ margin-bottom: 0.15rem; }}

  .hit-head {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 0.5rem;
    flex-wrap: wrap;
  }}
  .cite {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.78rem;
    background: var(--accent-soft);
    color: var(--accent);
    padding: 0.14rem 0.45rem;
    border-radius: 5px;
    white-space: nowrap;
  }}
  .meta {{
    display: flex;
    align-items: center;
    gap: 0.45rem;
    flex-wrap: wrap;
    color: var(--muted);
    font-size: 0.82rem;
    margin: 0.35rem 0 0.6rem 0;
  }}
  .md-body {{
    font-size: 0.88rem;
    color: var(--ink);
    overflow-x: auto;
  }}
  .md-body p {{ margin: 0.35rem 0; }}
  .md-body h4 {{ margin: 0.6rem 0 0.25rem; font-size: 0.92rem; color: var(--ink); }}
  .md-body table {{
    width: 100%;
    border-collapse: collapse;
    margin: 0.5rem 0;
    font-size: 0.84rem;
  }}
  .md-body th, .md-body td {{
    border: 1px solid var(--line);
    padding: 0.35rem 0.5rem;
    text-align: left;
  }}
  .md-body th {{ background: var(--subtle); font-weight: 700; }}
  .zim-snippet {{ margin: 0.4rem 0 0.6rem; font-size: 0.88rem; color: var(--muted); }}
  .actions {{
    display: flex;
    gap: 0.45rem;
    margin-top: 0.7rem;
    flex-wrap: wrap;
  }}
  .diagram {{
    margin-top: 0.75rem;
    padding: 0.5rem;
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 8px;
    text-align: center;
  }}
  .diagram img {{
    max-width: 100%;
    max-height: 460px;
    width: auto;
    height: auto;
    border-radius: 4px;
    background: #ffffff;
  }}
  .scan-cap {{ display: none; }}
  .md-body mark {{
    background: #fff1a8;
    color: inherit;
    padding: 0 0.1em;
    border-radius: 2px;
  }}
  details.scan-toggle {{
    margin-top: 0.65rem;
    border-top: 1px solid var(--line);
    padding-top: 0.55rem;
  }}
  details.scan-toggle summary {{
    cursor: pointer;
    font-size: 0.84rem;
    font-weight: 600;
    color: var(--accent);
  }}
  .empty-msg {{ font-size: 0.9rem; color: var(--muted); }}
  .empty-msg strong {{ color: var(--ink); }}
  .spelling-note {{
    margin: 0 0 0.8rem;
    padding: 0.55rem 0.8rem;
    border: 1px solid var(--line);
    border-left: 4px solid var(--accent);
    border-radius: 7px;
    background: var(--card);
    font-size: 0.92rem;
    color: var(--ink);
  }}
  .spelling-note a {{ color: var(--accent); font-weight: 600; }}
  .ors-reconcile {{
    margin: 0 0 0.9rem;
    padding: 0.75rem 0.95rem;
    border: 1px solid #cbd9ec;
    border-left: 4px solid var(--accent);
    border-radius: var(--radius);
    background: var(--accent-soft);
    font-size: 0.9rem;
    line-height: 1.45;
    color: var(--ink);
  }}
  .ors-reconcile-sub {{
    margin-top: 0.38rem;
    font-size: 0.84rem;
    color: var(--muted);
  }}
  .ors-reconcile a {{ color: var(--accent); font-weight: 700; text-decoration: none; }}
  .ors-reconcile a:hover {{ text-decoration: underline; }}
  .outside-cards {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
    margin: 0 0 0.9rem;
  }}
  details.closest {{ margin-top: 0.9rem; }}
  details.closest > summary {{
    display: flex;
    align-items: center;
    min-height: 44px;
    padding: 0.55rem 0.85rem;
    border: 1px solid var(--line);
    border-radius: 7px;
    background: var(--card);
    font-size: 0.95rem;
    font-weight: 700;
    color: var(--ink);
    cursor: pointer;
    list-style: none;
  }}
  details.closest > summary::-webkit-details-marker {{ display: none; }}
  details.closest > summary::after {{ content: "Show"; margin-left: auto; color: var(--accent); }}
  details.closest[open] > summary::after {{ content: "Hide"; }}
  .closest-note {{ margin: 0.6rem 0; font-size: 0.86rem; color: var(--muted); }}
  .empty-msg a {{ color: var(--accent); font-weight: 600; }}

  @media (max-width: 640px) {{
    /* Thumb-sized on phones: the lookup chips were 26px tall. */
    .topic-chip {{
      display: inline-flex;
      align-items: center;
      min-height: 38px;
      padding: 0 0.75rem;
    }}
    .search-panel, .emerg-card, .hit {{ padding: 0.8rem 0.85rem; }}
    .search-btn {{ width: 100%; }}
    /* A full page scan per result made phone result pages 9,000-13,000px tall: show the
       top of the page as a preview and say that a tap opens the rest. */
    .diagram img {{
      width: 100%;
      max-height: 220px;
      object-fit: cover;
      object-position: top;
    }}
    .diagram a {{ display: block; text-decoration: none; }}
    body.has-query .topic-row,
    body.has-query header.site-hdr .subtitle {{ display: none; }}
    .scan-cap {{
      display: block;
      margin-top: 0.3rem;
      font-size: 0.8rem;
      font-weight: 600;
      color: var(--accent);
    }}
  }}
  </style>
</head>
<body class="{body_class}">
<div class="wrap">
  {site_hdr}
  {prep_ahead_html}
  <section class="search-panel" aria-label="Search offline library">
    <form class="search" action="/emergency/search" method="get">
      {doc_hidden_input}
      {scope_hidden_input}
      <input type="search" name="q" value="{html.escape(query)}"
        placeholder="Search manuals: bleeding, burns, dosing, water..."
        aria-label="Search manuals">
      <button type="submit" class="btn primary search-btn">Search Library</button>
    </form>
    {doc_banner_html}
    {scope_bar_html}
    <div class="topic-row">
      <span class="topic-lbl">Common lookups:</span>
      {topic_chips}
    </div>
  </section>
  {results_html}
  {cards_section}
</div>
</body>
</html>"""


def _safe_static_file(base_dir: Path, rel_path: str, allowed_suffixes: set[str]) -> Path:
    if not rel_path or "\x00" in rel_path or "\\" in rel_path:
        raise HTTPException(status_code=400, detail="Invalid asset path")
    base_resolved = base_dir.resolve()
    candidate = (base_resolved / rel_path).resolve()
    if not candidate.is_relative_to(base_resolved):
        raise HTTPException(status_code=403, detail="Path traversal blocked")
    if candidate.suffix.lower() not in allowed_suffixes:
        raise HTTPException(status_code=403, detail="Disallowed file extension")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Asset not found")
    return candidate


def create_app(
    settings: OffgridSettings | None = None,
    *,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
    injected_zim_archives: list[ZimArchiveBackend] | None = None,
    llm_client: ClinicalLLMClient | None = None,
    fallback_llm_client: ClinicalLLMClient | None = None,
    pack_http_client: httpx.Client | None = None,
    allow_unsafe_model: bool = False,
) -> FastAPI:
    cfg = settings or load_settings()
    _ = allow_unsafe_model
    # The emergency library must keep serving when a search model is missing, so the app
    # falls back (basic built-in model, no reranker) and reports the problem in its logs,
    # /healthz, and the admin page instead of refusing to start. Setup commands stop
    # instead (cli.py). Each notice pairs a plain summary and fix (admin page) with the
    # full message (logs, /healthz).
    search_model_notices: list[dict[str, str]] = []

    def _note_model_problem(exc: SearchModelUnavailableError, fallback: str, effect: str) -> None:
        try:
            manifest_for_hint: CorpusManifest | None = load_manifest(cfg.manifest_path)
        except (OSError, ValueError):
            manifest_for_hint = None
        hint = search_model_fix_hint(manifest_for_hint, exc.setting, exc.model_name)
        # `restart` would not pick up a changed .env, so recreate the containers instead.
        restart = "`./stormlamp up --force-recreate`"
        message = (
            f"{exc} Until then search {fallback}. {hint} The app loads search models when it "
            f"starts, so restart it afterward with {restart}."
        )
        logging.getLogger(__name__).error(message)
        if exc.missing_dependency:
            fix = (
                "To fix it, install PyTorch and sentence-transformers (the `embed` extra) "
                "where Stormlamp runs, then restart it."
            )
        elif manifest_for_hint is not None and manifest_for_hint.find_search_model(exc.model_name):
            fix = (
                f"To fix it, run `./stormlamp fetch`, then {restart}, "
                "on the computer that runs Stormlamp."
            )
        else:
            fix = (
                f"To fix it, set {exc.setting} in .env to a model Stormlamp downloads, then run "
                f"`./stormlamp fetch` and {restart}."
            )
        role = "search-by-meaning" if exc.setting == "EMBED_MODEL_NAME" else "re-sorting"
        search_model_notices.append(
            {
                "summary": f"The {role} model ({exc.model_name}) didn't load, so {effect}.",
                "fix": fix,
                "detail": message,
            }
        )

    embedder_failed = False
    if embedder is not None:
        emb: Embedder = embedder
    else:
        try:
            emb = build_default_embedder(
                cfg.models_embed_root, cfg.embed_model_name, precision=cfg.search_model_precision
            )
        except SearchModelUnavailableError as exc:
            embedder_failed = True
            emb = HashedClinicalEmbedder()
            try:
                fallback_status = embedding_coverage(cfg.index_db_path, emb.model_name, emb.dim).status
            except (OSError, sqlite3.Error):
                fallback_status = "empty"
            if fallback_status in ("ok", "partial"):
                _note_model_problem(
                    exc,
                    "uses the basic built-in model the index was built with",
                    "search uses the basic built-in model",
                )
            else:
                _note_model_problem(exc, "runs on keywords only", "search matches keywords only")
    rerank: Reranker | None = reranker
    if rerank is None:
        try:
            rerank = build_default_reranker(
                cfg.models_embed_root, cfg.rerank_model_name, precision=cfg.search_model_precision
            )
        except SearchModelUnavailableError as exc:
            _note_model_problem(exc, "skips re-sorting results", "results aren't re-sorted")
    searcher = HybridCorpusSearcher(
        cfg.index_db_path,
        public_base_url=cfg.public_base_url,
        embedder=emb,
        reranker=rerank,
    )
    if not embedder_failed:
        with contextlib.suppress(OSError, sqlite3.Error):
            startup_coverage_problem = searcher.embedding_coverage().problem()
            if startup_coverage_problem:
                logging.getLogger(__name__).warning(startup_coverage_problem)
    zim_mgr = ZimCorpusManager(
        cfg.zims_dir,
        public_base_url=cfg.public_base_url,
        injected_archives=injected_zim_archives,
    )
    custom_binder_dir = cfg.corpus_root / "binder"
    _, cards = load_binder_modules_and_cards(cfg.binder_dir, custom_binder_dir=custom_binder_dir)
    chat_store = HouseholdChatStore(cfg.chats_db_path)
    web_searcher = MultiProviderWebSearcher()
    owns_llm = llm_client is None
    upstream_llm = llm_client or ClinicalLLMClient(cfg)
    enable_fallback = cfg.llm_mode == "hybrid" and (
        fallback_llm_client is not None or bool(cfg.fallback_openai_base_url)
    )
    owns_fallback_llm = enable_fallback and fallback_llm_client is None
    fallback_llm: ClinicalLLMClient | None = (
        (
            fallback_llm_client
            or ClinicalLLMClient(
                cfg,
                base_url_override=cfg.fallback_openai_base_url,
                api_key_override=cfg.fallback_openai_api_key,
                model_override=cfg.fallback_openai_model,
                connect_timeout_override=5.0,
                probe_timeout_override=4.0,
            )
        )
        if enable_fallback
        else None
    )

    index_executor = concurrent.futures.ThreadPoolExecutor(
        max_workers=1,
        thread_name_prefix="stormlamp-idx",
    )
    index_jobs_lock = threading.Lock()
    index_jobs: dict[str, dict[str, Any]] = {}

    pack_executor = concurrent.futures.ThreadPoolExecutor(
        max_workers=1,
        thread_name_prefix="stormlamp-pack",
    )
    pack_jobs_lock = threading.Lock()
    pack_jobs: dict[str, dict[str, Any]] = {}

    @contextlib.asynccontextmanager
    async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            index_executor.shutdown(wait=False, cancel_futures=False)
            pack_executor.shutdown(wait=False, cancel_futures=False)
            if owns_llm:
                upstream_llm.close()
            if owns_fallback_llm and fallback_llm is not None:
                fallback_llm.close()

    app = FastAPI(
        title="Stormlamp Grounded Emergency Medical & Resilience Tool Server",
        version=__version__,
        description=(
            "Read-only citation-bound Tier 0/1/2 emergency medical and survival RAG server. "
            "Returns verbatim Markdown tables, `[doc_id, p. N]` citations, 200-DPI `.webp` "
            "page diagrams, and `#page=N` PDF deep links."
        ),
        lifespan=_lifespan,
    )

    @app.middleware("http")
    async def _block_browser_cross_site_and_enforce_bearer(
        request: Request, call_next: Any
    ) -> Response:
        req_path = request.url.path
        if (
            request.method == "POST"
            and req_path.startswith(("/tools/", "/mcp"))
            and (request.headers.get("origin") or request.headers.get("sec-fetch-mode"))
        ):
            return JSONResponse(
                status_code=403,
                content={"detail": "Browser cross-origin tool invocation is forbidden"},
            )
        if cfg.tool_server_api_key and (
            req_path in {"/tools", "/mcp", "/v1"}
            or req_path.startswith(("/tools/", "/mcp/", "/v1/"))
        ):
            auth_hdr = request.headers.get("authorization") or ""
            scheme, _, token = auth_hdr.partition(" ")
            if scheme.lower() != "bearer" or not hmac.compare_digest(
                token.strip(), cfg.tool_server_api_key
            ):
                return JSONResponse(
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                    content={"detail": "Missing or invalid Authorization Bearer token"},
                )
        resp: Response = await call_next(request)
        return resp

    def _run_search_library(
        req: SearchLibraryRequest, *, exclude_user_local: bool = False
    ) -> dict[str, Any]:
        raw_tier1 = searcher.search(req.query, top_k=req.top_k, category=req.category)
        redacted_count = 0
        if exclude_user_local:
            tier1_hits = [h for h in raw_tier1 if h.trust_level != "user_local"]
            redacted_count = len(raw_tier1) - len(tier1_hits)
        else:
            tier1_hits = raw_tier1
        matched_cards = _match_golden_cards(cards, req.query)
        zim_hits = zim_mgr.search_all(req.query, limit=4) if req.include_zim else []
        guide_hits = (
            _match_plan_and_gear_guides(
                req.query, plans_path=cfg.plans_path, gear_path=cfg.gear_path, limit=3
            )
            if not req.category
            else []
        )

        wrapped_blocks: list[str] = []
        for card in matched_cards:
            table_lines: list[str] = []
            if card.table_headers and card.table_rows:
                table_lines.append("REFERENCE TABLE:")
                table_lines.append(" | ".join(card.table_headers))
                for row in card.table_rows:
                    table_lines.append(" | ".join(row))
            card_parts = [f"SUMMARY: {card.summary}"]
            if card.first_action:
                card_parts.append(f"FIRST ACTION: {card.first_action}")
            if card.never_do:
                card_parts.append("NEVER DO:\n" + "\n".join(f"- {item}" for item in card.never_do))
            if card.steps:
                card_parts.append(
                    "STEPS:\n" + "\n".join(f"{i + 1}. {step}" for i, step in enumerate(card.steps))
                )
            if table_lines:
                card_parts.append("\n".join(table_lines))
            card_body = "\n".join(card_parts)
            wrapped_blocks.append(
                wrap_retrieved_evidence(
                    tier=0,
                    trust_level="curated_clinical",
                    title=card.title,
                    citation=f"[tier0:{card.id}]",
                    content=card_body,
                )
            )
        for gh in guide_hits:
            wrapped_blocks.append(
                wrap_retrieved_evidence(
                    tier=0,
                    trust_level="curated_clinical",
                    title=f"{gh.badge}: {gh.title}",
                    citation=f"[guide:{gh.guide_id}]",
                    content=gh.summary,
                    pdf_url=gh.href,
                )
            )
        for h in tier1_hits:
            wrapped_blocks.append(
                wrap_retrieved_evidence(
                    tier=h.tier,
                    trust_level=h.trust_level,
                    title=h.title,
                    citation=h.citation,
                    content=h.content_markdown,
                    pdf_url=h.pdf_url,
                    diagram_url=h.diagram_url,
                )
            )
        for zh in zim_hits:
            wrapped_blocks.append(
                wrap_retrieved_evidence(
                    tier=2,
                    trust_level="community_zim",
                    title=f"{zh.zim_id}: {zh.title}",
                    citation=f"[zim:{zh.zim_id}:{zh.entry_path}]",
                    content=zh.snippet,
                    pdf_url=zh.kiwix_url,
                )
            )

        if redacted_count > 0:
            wrapped_blocks.append(
                f"[Privacy guard: redacted {redacted_count} private local_custom_pdfs passage(s) "
                "from cloud LLM prompt; set ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS=true in .env to "
                "share custom household notes with cloud providers.]"
            )

        return {
            "query": req.query,
            "golden_minute_cards": [asdict(c) for c in matched_cards],
            "plan_and_gear_guides": [asdict(g) for g in guide_hits],
            "tier1_hits": [asdict(h) for h in tier1_hits],
            "tier2_zim_hits": [asdict(z) for z in zim_hits],
            "private_hits_redacted": redacted_count,
            "wrapped_context": "\n\n".join(wrapped_blocks),
        }

    def _run_read_manual_page(req: ReadManualPageRequest) -> dict[str, Any]:
        try:
            pages = searcher.read_pages(req.doc_id, req.page_start, req.page_end)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not pages:
            raise HTTPException(
                status_code=404,
                detail=f"No indexed pages found for doc_id={req.doc_id!r} page={req.page_start}",
            )
        wrapped = "\n\n".join(
            wrap_retrieved_evidence(
                tier=p.tier,
                trust_level=p.trust_level,
                title=p.title,
                citation=p.citation,
                content=p.markdown_text,
                pdf_url=p.pdf_url,
                diagram_url=p.diagram_url,
            )
            for p in pages
        )
        return {
            "doc_id": req.doc_id,
            "pages": [asdict(p) for p in pages],
            "wrapped_context": wrapped,
        }

    def _run_read_zim_article(req: ReadZimArticleRequest) -> dict[str, Any]:
        try:
            art = zim_mgr.read_article(req.zim_id, req.entry_path)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        wrapped = wrap_retrieved_evidence(
            tier=2,
            trust_level="community_zim",
            title=f"{art.zim_id}: {art.title}",
            citation=f"[zim:{art.zim_id}:{art.entry_path}]",
            content=art.markdown_text,
            pdf_url=art.kiwix_url,
        )
        return {
            "article": asdict(art),
            "wrapped_context": wrapped,
        }

    def _run_web_search(req: WebSearchRequest) -> dict[str, Any]:
        res = web_searcher.search(req.query, provider=req.provider, num_results=req.num_results)
        blocks = [
            wrap_retrieved_evidence(
                tier=3,
                trust_level="live_web_search",
                title=str(item.get("title") or item.get("url") or "Web Result"),
                citation=f"[web:{item.get('url', '')}]",
                content=str(item.get("snippet") or ""),
            )
            for item in res.get("results", [])
        ]
        return {**res, "wrapped_context": "\n\n".join(blocks)}

    def _run_browse_webpage(req: BrowseWebpageRequest) -> dict[str, Any]:
        try:
            return browse_webpage_interactive(
                req.url,
                click_selector=req.click_selector,
                fill_selector=req.fill_selector,
                fill_text=req.fill_text,
                wait_ms=req.wait_ms,
            )
        except SSRFBlockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except BrowseConcurrencyError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except (OSError, httpx.HTTPError, RuntimeError) as exc:
            raise HTTPException(status_code=502, detail=f"Webpage fetch failed: {exc}") from exc

    def _run_save_to_offgrid_library(req: SaveToOffgridLibraryRequest) -> dict[str, Any]:
        try:
            return save_document_to_custom_library(
                cfg.corpus_root,
                filename=req.filename,
                source_url=req.source_url,
                markdown_content=req.markdown_content,
            )
        except SSRFBlockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (OSError, httpx.HTTPError) as exc:
            raise HTTPException(status_code=502, detail=f"Failed saving custom document: {exc}") from exc

    def _run_lookup_offline_map(req: LookupOfflineMapRequest) -> dict[str, Any]:
        return lookup_offline_map_landmarks(
            query=req.query,
            category=req.category,
            region=req.region,
            origin_lat=req.origin_lat,
            origin_lon=req.origin_lon,
            maps_dir=cfg.maps_dir,
            public_base_url=cfg.public_base_url,
            limit=req.limit,
        )

    def _run_emergency_calculator(req: EmergencyCalculatorRequest) -> dict[str, Any]:
        try:
            return run_calculator(req.calculator, req.params)
        except (ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _run_prep_planner(req: PrepPlannerRequest) -> dict[str, Any]:
        try:
            return run_prep_planner(req.model_dump())
        except (ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _offline_search_model_entry(created_now: int) -> dict[str, Any]:
        return {
            "id": OFFLINE_SEARCH_MODEL_ID,
            "object": "model",
            "created": created_now,
            "owned_by": "stormlamp",
            "name": "Stormlamp Offline Search (No LLM — Manuals, Diagrams & Kiwix)",
            "description": (
                "Deterministic CPU hybrid search over Tier 0 Golden Minute cards, Tier 1 "
                "PDF manuals/tables/diagrams, offline maps, and Tier 2 Kiwix ZIM archives."
            ),
            "stormlamp_safety": {"passed": True, "warnings": []},
        }

    def _navigator_model_entry(created_now: int) -> dict[str, Any]:
        return {
            "id": NAVIGATOR_MODEL_ID,
            "object": "model",
            "created": created_now,
            "owned_by": "stormlamp",
            "name": "Stormlamp Navigator (LLM Query Expansion -> Verbatim Manual Pages Only)",
            "description": (
                "Uses the LLM strictly to translate lay phrasing into manual search terms, "
                "returning verbatim manual excerpts, exact page scans, and checklists with zero AI prose."
            ),
            "stormlamp_safety": {"passed": True, "warnings": []},
        }

    def _deterministic_auxiliary_output(messages: list[dict[str, Any]]) -> str:
        last_txt = _extract_message_text(messages[-1].get("content")) if messages else ""
        low = last_txt.lower()
        if _OPEN_WEBUI_EMOJI_TASK_RE.search(last_txt):
            return "🔦"
        if "tags categorizing" in low:
            return '{"tags": ["offline-library"]}'
        if "follow-up questions" in low:
            return '{"follow_ups": []}'
        if "search queries" in low:
            return '{"queries": []}'
        return '{"title": "Offline Library Search"}'

    def _build_deterministic_offline_answer(
        raw_messages: list[dict[str, Any]],
        *,
        banner_note: str,
        extra_queries: list[str] | None = None,
    ) -> tuple[str, list[str], list[str], list[str]]:
        user_query = ""
        for msg in reversed(raw_messages):
            if isinstance(msg, dict) and str(msg.get("role", "")) == "user":
                user_query, _ = _unwrap_user_turn_text(_extract_message_text(msg.get("content")))
                if user_query:
                    break

        citations: list[str] = []
        diagrams: list[str] = []
        pdfs: list[str] = []
        sections: list[str] = [f"> {banner_note}"]

        if not user_query:
            sections.append(
                "Enter keywords or a question to search indexed manuals, 200-DPI diagrams, "
                "Golden Minute checklists, and Kiwix encyclopedias, or open `/emergency`, "
                "`/maps`, and `/kiwix/` directly."
            )
            return ("\n\n".join(sections), citations, diagrams, pdfs)

        search_queries = [user_query]
        for eq in extra_queries or []:
            cleaned_eq = eq.strip()
            if cleaned_eq and cleaned_eq.lower() not in {q.lower() for q in search_queries}:
                search_queries.append(cleaned_eq)

        matched_cards: list[GoldenMinuteCard] = []
        seen_card_ids: set[str] = set()
        tier1_hits: list[SearchHit] = []
        seen_chunk_ids: set[str] = set()
        zim_hits: list[ZimHit] = []
        seen_zim_keys: set[tuple[str, str]] = set()
        map_hits: list[dict[str, Any]] = []
        seen_map_names: set[str] = set()

        for sq in search_queries[:3]:
            for c in _match_golden_cards(cards, sq):
                if c.id not in seen_card_ids:
                    seen_card_ids.add(c.id)
                    matched_cards.append(c)
            for h in searcher.search(sq, top_k=4):
                if h.chunk_id not in seen_chunk_ids and len(tier1_hits) < 6:
                    seen_chunk_ids.add(h.chunk_id)
                    tier1_hits.append(h)
            for zh in zim_mgr.search_all(sq, limit=4):
                zkey = (zh.zim_id, zh.entry_path)
                if zkey not in seen_zim_keys and len(zim_hits) < 4:
                    seen_zim_keys.add(zkey)
                    zim_hits.append(zh)
            for lm in lookup_offline_map_landmarks(
                query=sq,
                maps_dir=cfg.maps_dir,
                public_base_url=cfg.public_base_url,
                limit=3,
            ).get("landmarks", []):
                lname = str(lm.get("name", ""))
                if lname and lname not in seen_map_names and len(map_hits) < 4:
                    seen_map_names.add(lname)
                    map_hits.append(lm)

        base_prefix = cfg.public_base_url.rstrip("/")

        if any(_is_ors_reconciliation_query(sq) for sq in search_queries[:3]):
            sections.append(_ors_reconciliation_markdown())

        if matched_cards:
            card_lines = ["### Tier 0: Printed Emergency Card Checklists"]
            for c in matched_cards[:2]:
                cite = f"[tier0:{c.id}]"
                citations.append(cite)
                card_lines.append(f"#### {c.title} `{cite}`\n{c.summary}")
                if c.first_action:
                    card_lines.append(f"**FIRST:** {c.first_action}")
                card_lines.append(
                    "**Steps:**\n" + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(c.steps))
                )
                if c.never_do:
                    card_lines.append(
                        "**DO NOT:**\n" + "\n".join(f"- {item}" for item in c.never_do)
                    )
            sections.append("\n\n".join(card_lines))

        if tier1_hits:
            hit_lines = ["### Tier 1: Verified Manual Excerpts & Diagrams"]
            for h in tier1_hits:
                if h.citation not in citations:
                    citations.append(h.citation)
                reader_url = (
                    f"{base_prefix}/emergency/reader/{urllib.parse.quote(h.doc_id)}/{h.page_start}"
                )
                links: list[str] = [f"[Open Exact Page {h.page_start}]({reader_url})"]
                if h.pdf_url:
                    if h.pdf_url not in pdfs:
                        pdfs.append(h.pdf_url)
                    links.append(f"[Full PDF {h.citation}]({h.pdf_url})")
                if h.diagram_url:
                    if h.diagram_url not in diagrams:
                        diagrams.append(h.diagram_url)
                    links.append(f"[200-DPI Page Scan]({h.diagram_url})")
                link_bar = " · ".join(links)
                body_md = h.content_markdown.strip()
                img_md = f"\n\n![Diagram {h.citation}]({h.diagram_url})" if h.diagram_url else ""
                hit_lines.append(
                    f"#### {h.title} `{h.citation}`\n"
                    + (f"{link_bar}\n\n" if link_bar else "")
                    + f"{body_md}{img_md}"
                )
            sections.append("\n\n".join(hit_lines))

        if map_hits:
            m_lines = ["### Offline Emergency Map Landmarks"]
            for lm in map_hits:
                m_lines.append(
                    f"- **{lm['name']}** (`{lm['lat']:.4f}, {lm['lon']:.4f}`) — "
                    f"{lm['summary']} ([Open on /maps]({lm['map_url']}))"
                )
            sections.append("\n".join(m_lines))

        if zim_hits:
            z_lines = ["### Tier 2: Kiwix Encyclopedia Articles"]
            for zh in zim_hits:
                zcite = f"[zim:{zh.zim_id}:{zh.entry_path}]"
                if zcite not in citations:
                    citations.append(zcite)
                z_lines.append(
                    f"- **[{zh.title}]({zh.kiwix_url})** `{zcite}` — {zh.snippet}"
                )
            sections.append("\n".join(z_lines))

        if not (matched_cards or tier1_hits or map_hits or zim_hits):
            sections.append(
                f"No exact offline passages matched `{user_query}`. Try broader keywords at "
                "[`/emergency`](/emergency), browse [`/emergency/manuals`](/emergency/manuals), "
                "open [`/maps`](/maps), or search [`/kiwix/`](/kiwix/)."
            )

        return ("\n\n".join(sections), citations, diagrams, pdfs)

    def _stream_static_markdown_sse(
        markdown_text: str,
        *,
        completion_id: str,
        created_ts: int,
        model_id: str,
    ) -> Iterator[bytes]:
        def _chunk(delta: dict[str, Any], finish: str | None = None) -> bytes:
            obj = {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created_ts,
                "model": model_id,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }
            return f"data: {_json_str(obj)}\n\n".encode()

        yield _chunk({"role": "assistant", "content": ""}, None)
        yield _chunk({"content": markdown_text}, None)
        yield _chunk({}, "stop")
        yield b"data: [DONE]\n\n"

    def _resolve_client_safe_model(
        client_inst: ClinicalLLMClient,
        requested_model: str,
        *,
        has_images: bool = False,
        ignore_requested_id: bool = False,
    ) -> tuple[str | None, str | None, JSONResponse | None, bool]:
        """Resolve `(target_model, auto_vision_note, error_response, upstream_unreachable)`."""
        try:
            raw_models, report = client_inst.list_upstream_models()
        except httpx.HTTPError as exc:
            return (
                None,
                None,
                _openai_error(
                    503,
                    f"Upstream /v1 inference server unreachable ({exc}). "
                    "Static non-AI emergency checklists and manuals remain active at /emergency.",
                    "upstream_unavailable",
                    "upstream_unavailable",
                ),
                True,
            )

        alias_to_id: dict[str, str] = {}
        load_state_by_id: dict[str, str] = {}
        preferred_ids: list[str] = []
        for item in raw_models:
            mid = str(item.get("id", ""))
            if not mid:
                continue
            item_issues = check_model_entry_safety(item)
            load_state_by_id[mid] = extract_model_load_state(item)
            alias_to_id[mid.lower()] = mid
            for alias in extract_model_aliases(item):
                alias_to_id.setdefault(alias.lower(), mid)
            if not item_issues:
                preferred_ids.append(mid)

        preferred_ids.sort(
            key=lambda m: (
                0 if load_state_by_id.get(m) == "loaded" else 1,
                0 if "ablit-a05" in m.lower() else (1 if "nvfp4" in m.lower() else 2),
            )
        )

        virtual_ids = {
            "stormlamp-clinical",
            AUTO_MODEL_ID,
            NAVIGATOR_MODEL_ID,
            OFFLINE_SEARCH_MODEL_ID,
            FORCE_OFFLINE_MODEL_ID,
        }
        req_clean = "" if ignore_requested_id else requested_model.strip()
        if (
            req_clean.lower() == "qwen3.8-flash-next-ablit-bf16"
            and "qwen3.8-flash-next-ablit-a05-bf16" in alias_to_id
        ):
            req_clean = "qwen3.8-flash-next-ablit-a05-bf16"

        upstream_ids = report.available_models
        req_canonical = (
            alias_to_id.get(req_clean.lower()) if req_clean and req_clean not in virtual_ids else None
        )
        cfg_model = client_inst.default_model
        cfg_canonical = alias_to_id.get(cfg_model.lower()) if cfg_model else None

        if req_canonical is not None:
            target = req_canonical
        elif req_clean and req_clean not in virtual_ids and not upstream_ids:
            target = req_clean
        elif cfg_model and (not upstream_ids or cfg_canonical is not None):
            target = cfg_canonical or cfg_model
        elif preferred_ids:
            target = preferred_ids[0]
        elif upstream_ids:
            loaded_fallback = [m for m in upstream_ids if load_state_by_id.get(m) == "loaded"]
            target = loaded_fallback[0] if loaded_fallback else upstream_ids[0]
        else:
            target = req_clean if req_clean not in virtual_ids else ""

        if not target:
            return (
                None,
                None,
                _openai_error(
                    503,
                    "No model is currently served at upstream /v1/models. "
                    "Static emergency checklists and manuals remain active at /emergency.",
                    "upstream_unavailable",
                    "no_model_served",
                ),
                True,
            )

        vision_note: str | None = None
        if has_images:
            vision_target = select_vision_model_id(
                raw_models,
                current_target=target,
                configured_vision_model=cfg.openai_vision_model,
                allow_unsafe_vision=True,
            )
            if vision_target != target:
                vision_note = f"[Auto-routed image input to vision model: {vision_target}]\n\n"
                target = vision_target

        return target, vision_note, None, False

    def _prepare_agent_messages(
        raw_messages: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Sanitize multi-turn chat history and prepend `OFFGRID_AGENT_SYSTEM_PROMPT`."""
        has_user = False
        for msg in raw_messages:
            if not isinstance(msg, dict):
                raise ValueError("Each message in 'messages' must be a JSON object")
            if str(msg.get("role", "")) == "user":
                has_user = True
        if not has_user:
            raise ValueError("Chat completion request must contain at least one 'user' message")

        out_messages: list[dict[str, Any]] = [
            {"role": "system", "content": OFFGRID_AGENT_SYSTEM_PROMPT}
        ]

        for msg in raw_messages:
            role = str(msg.get("role", ""))
            if role == "system":
                continue
            copied = dict(msg)
            raw_content = copied.get("content")

            if role == "assistant":
                if raw_content is not None:
                    copied["content"] = _sanitize_history_content(raw_content, strip_thoughts=True)
                out_messages.append(copied)
                continue

            if role == "user":
                clean_text, attached_ctx = _unwrap_user_turn_text(_extract_message_text(raw_content))
                if attached_ctx:
                    att_block = wrap_retrieved_evidence(
                        tier=2,
                        trust_level="user_attachment",
                        title="Open WebUI Attached Context",
                        citation="[attachment]",
                        content=attached_ctx[:16_000],
                    )
                    user_text = f"{att_block}\n\n{clean_text}".strip()
                else:
                    user_text = clean_text

                if isinstance(raw_content, list):
                    non_text_blocks = [
                        dict(part)
                        for part in raw_content
                        if isinstance(part, dict)
                        and part.get("type") not in {"text", "input_text", "output_text"}
                    ]
                    prompt_body = user_text or "Inspect the attached image and help with my question."
                    copied["content"] = [{"type": "text", "text": prompt_body}, *non_text_blocks]
                else:
                    copied["content"] = user_text
                out_messages.append(copied)
                continue

            out_messages.append(copied)

        return out_messages

    def _execute_agent_tool_call(
        tool_name: str,
        raw_arguments: str,
        citations: list[str],
        diagrams: list[str],
        pdfs: list[str],
        *,
        source_refs: list[SourcePageRef] | None = None,
        redact_private_for_cloud: bool = False,
    ) -> tuple[str, str]:
        """Execute one `stormlamp` tool call inside the server-side agent loop."""
        try:
            parsed_args = json.loads(raw_arguments or "{}")
            if not isinstance(parsed_args, dict):
                return ("Tool error: arguments must be a JSON object.", f"[Tool {tool_name}: bad args]")
        except json.JSONDecodeError as exc:
            return (f"Tool error: malformed JSON arguments ({exc}).", f"[Tool {tool_name}: JSON error]")

        base_prefix = cfg.public_base_url.rstrip("/")

        try:
            if tool_name == "search_library":
                s_req = SearchLibraryRequest(**parsed_args)
                out = _run_search_library(s_req, exclude_user_local=redact_private_for_cloud)
                for h in out["tier1_hits"]:
                    if h["citation"] not in citations:
                        citations.append(h["citation"])
                    if h["diagram_url"] and h["diagram_url"] not in diagrams:
                        diagrams.append(h["diagram_url"])
                    if h["pdf_url"] and h["pdf_url"] not in pdfs:
                        pdfs.append(h["pdf_url"])
                    if source_refs is not None:
                        p_start = int(h["page_start"])
                        did = str(h["doc_id"])
                        source_refs.append(
                            SourcePageRef(
                                kind="manual_page",
                                title=str(h["title"]),
                                citation=str(h["citation"]),
                                doc_id=did,
                                page_num=p_start,
                                reader_url=(
                                    f"{base_prefix}/emergency/reader/"
                                    f"{urllib.parse.quote(did)}/{p_start}"
                                ),
                                pdf_url=str(h["pdf_url"]),
                                diagram_url=str(h["diagram_url"]),
                            )
                        )
                for z in out["tier2_zim_hits"]:
                    zc = f"[zim:{z['zim_id']}:{z['entry_path']}]"
                    if zc not in citations:
                        citations.append(zc)
                    if source_refs is not None:
                        source_refs.append(
                            SourcePageRef(
                                kind="zim_article",
                                title=f"{z['zim_id']}: {z['title']}",
                                citation=zc,
                                pdf_url=str(z["kiwix_url"]),
                            )
                        )
                for c in out["golden_minute_cards"]:
                    cid = f"[tier0:{c['id']}]"
                    if cid not in citations:
                        citations.append(cid)
                    if source_refs is not None:
                        source_refs.append(
                            SourcePageRef(
                                kind="prep_card",
                                title=str(c["title"]),
                                citation=cid,
                                reader_url=(
                                    f"{base_prefix}/emergency/binder#card-"
                                    f"{urllib.parse.quote(str(c['id']))}"
                                ),
                            )
                        )
                for gh in out.get("plan_and_gear_guides", []):
                    gcid = f"[guide:{gh['guide_id']}]"
                    if gcid not in citations:
                        citations.append(gcid)
                    if source_refs is not None:
                        source_refs.append(
                            SourcePageRef(
                                kind="plan_guide",
                                title=f"{gh['badge']}: {gh['title']}",
                                citation=gcid,
                                reader_url=f"{base_prefix}{gh['href']}",
                            )
                        )
                summary = (
                    f"[Tool: search_library({s_req.query!r}) -> "
                    f"{len(out['tier1_hits'])} manual hits, "
                    f"{len(out['tier2_zim_hits'])} ZIM hits, "
                    f"{len(out['golden_minute_cards'])} cards]"
                )
                body = out["wrapped_context"] or "No matching offline manual or ZIM passages found."
                return (body, summary)

            if tool_name == "read_manual_page":
                p_req = ReadManualPageRequest(**parsed_args)
                out = _run_read_manual_page(p_req)
                if redact_private_for_cloud and any(
                    p.get("trust_level") == "user_local" for p in out["pages"]
                ):
                    msg = (
                        f"[Privacy guard: document {p_req.doc_id!r} belongs to private "
                        "local_custom_pdfs and is withheld from cloud LLMs by default; set "
                        "ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS=true in .env to permit cloud sharing.]"
                    )
                    return (msg, f"[Tool: read_manual_page({p_req.doc_id!r}) -> privacy redacted]")
                direct_refs: list[SourcePageRef] = []
                for p in out["pages"]:
                    if p["citation"] not in citations:
                        citations.append(p["citation"])
                    if p["diagram_url"] and p["diagram_url"] not in diagrams:
                        diagrams.append(p["diagram_url"])
                    if p["pdf_url"] and p["pdf_url"] not in pdfs:
                        pdfs.append(p["pdf_url"])
                    pnum = int(p["page_num"])
                    did = str(p["doc_id"])
                    direct_refs.append(
                        SourcePageRef(
                            kind="manual_page",
                            title=str(p["title"]),
                            citation=str(p["citation"]),
                            doc_id=did,
                            page_num=pnum,
                            reader_url=(
                                f"{base_prefix}/emergency/reader/"
                                f"{urllib.parse.quote(did)}/{pnum}"
                            ),
                            pdf_url=str(p["pdf_url"]),
                            diagram_url=str(p["diagram_url"]),
                        )
                    )
                if source_refs is not None and direct_refs:
                    source_refs[0:0] = direct_refs
                summary = (
                    f"[Tool: read_manual_page({p_req.doc_id!r}, p.{p_req.page_start}) -> "
                    f"{len(out['pages'])} page(s)]"
                )
                return (out["wrapped_context"], summary)

            if tool_name == "read_zim_article":
                z_req = ReadZimArticleRequest(**parsed_args)
                out = _run_read_zim_article(z_req)
                zc = f"[zim:{z_req.zim_id}:{z_req.entry_path}]"
                if zc not in citations:
                    citations.append(zc)
                if source_refs is not None:
                    art_obj = out.get("article") or {}
                    source_refs.insert(
                        0,
                        SourcePageRef(
                            kind="zim_article",
                            title=f"{z_req.zim_id}: {art_obj.get('title', z_req.entry_path)}",
                            citation=zc,
                            pdf_url=str(art_obj.get("kiwix_url", "")),
                        ),
                    )
                summary = f"[Tool: read_zim_article({z_req.zim_id!r}, {z_req.entry_path!r})]"
                return (out["wrapped_context"], summary)

            if tool_name == "list_golden_minute_cards":
                out = {"cards": [asdict(c) for c in cards]}
                return (_json_str(out), f"[Tool: list_golden_minute_cards() -> {len(cards)} cards]")

            if tool_name == "web_search":
                w_req = WebSearchRequest(**parsed_args)
                out = _run_web_search(w_req)
                for w_item in out.get("results", []):
                    w_url = str(w_item.get("url") or "").strip()
                    if w_url:
                        wc = f"[web:{w_url}]"
                        if wc not in citations:
                            citations.append(wc)
                if not out.get("online", True):
                    summary = f"[Tool: web_search({w_req.query!r}) -> WAN offline; using local library]"
                else:
                    n_res = len(out.get("results", []))
                    prov = out.get("provider", "auto")
                    summary = f"[Tool: web_search({w_req.query!r}) -> {n_res} results ({prov})]"
                return (out["wrapped_context"] or _json_str(out), summary)

            if tool_name == "browse_webpage":
                b_req = BrowseWebpageRequest(**parsed_args)
                out = _run_browse_webpage(b_req)
                summary = f"[Tool: browse_webpage({b_req.url!r}) -> {out.get('engine', 'ok')}]"
                return (_json_str(out), summary)

            if tool_name == "save_to_offgrid_library":
                sv_req = SaveToOffgridLibraryRequest(**parsed_args)
                out = _run_save_to_offgrid_library(sv_req)
                summary = f"[Tool: save_to_offgrid_library({sv_req.filename!r}) -> saved]"
                return (_json_str(out), summary)

            if tool_name == "lookup_offline_map":
                m_req = LookupOfflineMapRequest(**parsed_args)
                out = _run_lookup_offline_map(m_req)
                if redact_private_for_cloud:
                    redacted_out = {
                        "query": out.get("query", ""),
                        "viewer_url": out.get("viewer_url", "/maps"),
                        "landmarks_configured": out.get("landmarks_configured", False),
                        "privacy_redacted": True,
                        "landmarks": [],
                        "available_pmtiles": out.get("available_pmtiles", []),
                        "note": (
                            "Custom household landmarks.json coordinates are withheld from cloud "
                            "LLMs by default; open /maps locally or set "
                            "ALLOW_PRIVATE_CORPUS_CLOUD_EGRESS=true in .env."
                        ),
                    }
                    return (
                        _json_str(redacted_out),
                        f"[Tool: lookup_offline_map({m_req.query!r}) -> landmarks redacted for cloud]",
                    )
                summary = (
                    f"[Tool: lookup_offline_map({m_req.query!r}) -> "
                    f"{len(out['landmarks'])} landmarks, {len(out['available_pmtiles'])} basemaps]"
                )
                return (_json_str(out), summary)

            if tool_name == "run_emergency_calculator":
                c_req = EmergencyCalculatorRequest(**parsed_args)
                out = _run_emergency_calculator(c_req)
                if source_refs is not None:
                    try:
                        indexed_docs = {
                            str(d["doc_id"]): d for d in searcher.list_documents() if d.get("doc_id")
                        }
                    except Exception as exc:
                        logging.getLogger(__name__).warning(
                            "Skipping calculator manual enrichment (catalog unavailable): %s", exc
                        )
                        indexed_docs = {}
                    for ref in out.get("source_refs", []):
                        if not isinstance(ref, dict):
                            continue
                        did = str(ref.get("doc_id") or "").strip()
                        raw_page = ref.get("page")
                        label = str(ref.get("label") or did)
                        if did == "golden-minute-binder":
                            source_refs.append(
                                SourcePageRef(
                                    kind="prep_card",
                                    title=label,
                                    citation="[golden-minute-binder]",
                                    doc_id=did,
                                    reader_url=f"{base_prefix}/emergency/binder",
                                )
                            )
                        elif (
                            did in indexed_docs
                            and isinstance(raw_page, int)
                            and not isinstance(raw_page, bool)
                            and raw_page >= 1
                        ):
                            doc_meta = indexed_docs[did]
                            raw_pc = doc_meta.get("page_count")
                            page_count = raw_pc if isinstance(raw_pc, int) and raw_pc >= 1 else 0
                            if raw_page <= page_count:
                                cite = f"[{did}, p. {raw_page}]"
                                if cite not in citations:
                                    citations.append(cite)
                                source_refs.append(
                                    SourcePageRef(
                                        kind="manual_page",
                                        title=str(doc_meta.get("title") or label),
                                        citation=cite,
                                        doc_id=did,
                                        page_num=raw_page,
                                        reader_url=(
                                            f"{base_prefix}/emergency/reader/"
                                            f"{urllib.parse.quote(did)}/{raw_page}"
                                        ),
                                    )
                                )
                summary = (
                    f"[Tool: run_emergency_calculator({c_req.calculator!r}) -> "
                    f"{out.get('summary', 'computed')}]"
                )
                return (_json_str(out), summary)

            if tool_name == "plan_household_supplies":
                prep_req = PrepPlannerRequest(**parsed_args)
                out = _run_prep_planner(prep_req)
                if source_refs is not None:
                    try:
                        indexed_docs = {
                            str(d["doc_id"]): d for d in searcher.list_documents() if d.get("doc_id")
                        }
                    except Exception as exc:
                        logging.getLogger(__name__).warning(
                            "Skipping prep planner manual enrichment (catalog unavailable): %s", exc
                        )
                        indexed_docs = {}
                    for ref in out.get("source_refs", []):
                        if not isinstance(ref, dict):
                            continue
                        did = str(ref.get("doc_id") or "").strip()
                        raw_page = ref.get("page")
                        label = str(ref.get("label") or did)
                        if did == "golden-minute-binder":
                            source_refs.append(
                                SourcePageRef(
                                    kind="prep_card",
                                    title=label,
                                    citation="[golden-minute-binder]",
                                    doc_id=did,
                                    reader_url=f"{base_prefix}/emergency/binder",
                                )
                            )
                        elif (
                            did in indexed_docs
                            and isinstance(raw_page, int)
                            and not isinstance(raw_page, bool)
                            and raw_page >= 1
                        ):
                            doc_meta = indexed_docs[did]
                            raw_pc = doc_meta.get("page_count")
                            page_count = raw_pc if isinstance(raw_pc, int) and raw_pc >= 1 else 0
                            if raw_page <= page_count:
                                cite = f"[{did}, p. {raw_page}]"
                                if cite not in citations:
                                    citations.append(cite)
                                source_refs.append(
                                    SourcePageRef(
                                        kind="manual_page",
                                        title=str(doc_meta.get("title") or label),
                                        citation=cite,
                                        doc_id=did,
                                        page_num=raw_page,
                                        reader_url=(
                                            f"{base_prefix}/emergency/reader/"
                                            f"{urllib.parse.quote(did)}/{raw_page}"
                                        ),
                                    )
                                )
                summary = (
                    f"[Tool: plan_household_supplies({prep_req.days}d, {prep_req.dwelling}) -> "
                    f"{out.get('summary', 'planned')}]"
                )
                return (_json_str(out), summary)

            return (f"Tool error: unknown tool {tool_name!r}", f"[Tool error: unknown {tool_name!r}]")
        except HTTPException as exc:
            return (f"Tool error ({exc.status_code}): {exc.detail}", f"[Tool {tool_name}: {exc.detail}]")
        except Exception as exc:
            return (f"Tool error: {exc}", f"[Tool {tool_name}: error]")

    def _stream_agent_or_passthrough_sse(
        initial_messages: list[dict[str, Any]],
        *,
        active_llm: ClinicalLLMClient,
        first_upstream_resp: httpx.Response,
        completion_id: str,
        created_ts: int,
        target_model: str,
        effective_max: int | None,
        prefer_max_comp: bool,
        caller_tools: list[dict[str, Any]] | None,
        caller_tool_choice: str | dict[str, Any] | None,
        include_usage: bool,
        redact_private_for_cloud: bool,
        initial_reasoning_note: str | None = None,
        initial_visible_prefix: str | None = None,
        preset_source_refs: list[SourcePageRef] | None = None,
        force_single_pass: bool = False,
    ) -> Iterator[bytes]:
        served_model = target_model
        last_usage: dict[str, Any] | None = None
        passthrough_mode = caller_tools is not None
        loop_messages = [dict(m) for m in initial_messages]
        max_steps = 0 if (passthrough_mode or force_single_pass) else cfg.max_agent_steps
        emitted_any_visible = False

        def _fmt_chunk(delta: dict[str, Any], finish_reason: str | None = None) -> bytes:
            obj: dict[str, Any] = {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created_ts,
                "model": served_model,
                "choices": [
                    {
                        "index": 0,
                        "delta": delta,
                        "finish_reason": finish_reason,
                    }
                ],
            }
            return f"data: {_json_str(obj)}\n\n".encode()

        citations: list[str] = []
        diagrams: list[str] = []
        pdfs: list[str] = []
        source_refs: list[SourcePageRef] = list(preset_source_refs or [])
        current_resp: httpx.Response | None = first_upstream_resp

        try:
            yield _fmt_chunk({"role": "assistant", "content": ""}, None)
            if initial_reasoning_note:
                yield _fmt_chunk({"reasoning_content": initial_reasoning_note}, None)
            if initial_visible_prefix:
                yield _fmt_chunk({"content": initial_visible_prefix}, None)

            for step_idx in range(max_steps + 1):
                if current_resp is None:
                    step_tools = (
                        AGENT_OPENAI_TOOLS if (not passthrough_mode and step_idx < max_steps) else None
                    )
                    step_messages = (
                        [*loop_messages, {"role": "user", "content": FINAL_SYNTHESIS_NUDGE}]
                        if (not passthrough_mode and step_idx == max_steps)
                        else loop_messages
                    )
                    step_payload = active_llm.build_safe_completion_payload(
                        step_messages,
                        model=target_model,
                        stream=True,
                        max_tokens=effective_max,
                        prefer_max_completion_tokens=prefer_max_comp,
                        tools=step_tools,
                    )
                    try:
                        current_resp = active_llm.open_raw_sse_response(step_payload)
                    except httpx.HTTPError as exc:
                        yield _fmt_chunk(
                            {
                                "content": (
                                    f"\n\n[Upstream inference error on step {step_idx + 1}: {exc} — "
                                    "static manuals remain active at /emergency]"
                                )
                            },
                            None,
                        )
                        break

                router = StreamThoughtRouter()
                tc_by_index: dict[int, dict[str, Any]] = {}
                step_visible_parts: list[str] = []
                upstream_finish_reason: str | None = None
                saw_passthrough_tcs = False

                try:
                    for raw_line in current_resp.iter_lines():
                        line = raw_line.strip()
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[len("data:") :].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            event = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(event, dict):
                            continue
                        if event.get("model"):
                            served_model = str(event["model"])
                        if isinstance(event.get("usage"), dict):
                            last_usage = event["usage"]
                        choices = event.get("choices") or []
                        if not choices or not isinstance(choices[0], dict):
                            continue
                        if choices[0].get("finish_reason"):
                            upstream_finish_reason = str(choices[0]["finish_reason"])
                        delta = choices[0].get("delta") or {}
                        if not isinstance(delta, dict):
                            continue

                        if delta.get("tool_calls") and isinstance(delta["tool_calls"], list):
                            if passthrough_mode:
                                saw_passthrough_tcs = True
                                yield _fmt_chunk({"tool_calls": delta["tool_calls"]}, None)
                            else:
                                merge_streamed_tool_call_deltas(tc_by_index, delta["tool_calls"])

                        r_piece = str(
                            delta.get("reasoning_content")
                            or delta.get("reasoning")
                            or delta.get("thinking")
                            or ""
                        )
                        if r_piece:
                            yield _fmt_chunk({"reasoning_content": r_piece}, None)

                        piece = str(delta.get("content") or "")
                        if piece:
                            th_part, vis_part = router.feed(piece)
                            if th_part:
                                yield _fmt_chunk({"reasoning_content": th_part}, None)
                            if vis_part:
                                if emitted_any_visible and not step_visible_parts:
                                    vis_part = "\n\n" + vis_part
                                step_visible_parts.append(vis_part)
                                emitted_any_visible = True
                                yield _fmt_chunk({"content": vis_part}, None)
                except httpx.HTTPError:
                    yield _fmt_chunk(
                        {
                            "content": (
                                "\n\n[Upstream inference stream interrupted — consult static "
                                "emergency checklists and manuals at /emergency]"
                            )
                        },
                        None,
                    )
                    break
                finally:
                    current_resp.close()
                    current_resp = None

                tail_th, tail_vis = router.finalize()
                if tail_th:
                    yield _fmt_chunk({"reasoning_content": tail_th}, None)
                if tail_vis:
                    if emitted_any_visible and not step_visible_parts:
                        tail_vis = "\n\n" + tail_vis
                    step_visible_parts.append(tail_vis)
                    emitted_any_visible = True
                    yield _fmt_chunk({"content": tail_vis}, None)

                if passthrough_mode:
                    final_r = upstream_finish_reason or ("tool_calls" if saw_passthrough_tcs else "stop")
                    yield _fmt_chunk({}, final_r)
                    break

                assembled_tcs = finalize_streamed_tool_calls(tc_by_index)
                if not assembled_tcs or step_idx >= max_steps:
                    if upstream_finish_reason == "length":
                        cutoff_note = format_length_cutoff_suffix("".join(step_visible_parts))
                        yield _fmt_chunk({"content": cutoff_note}, None)
                    drawer_md = format_sources_drawer_markdown(source_refs)
                    if drawer_md:
                        yield _fmt_chunk({"content": drawer_md}, None)
                    yield _fmt_chunk({}, upstream_finish_reason or "stop")
                    break

                loop_messages.append(
                    {
                        "role": "assistant",
                        "content": "".join(step_visible_parts).strip(),
                        "tool_calls": assembled_tcs,
                    }
                )
                for tc in assembled_tcs:
                    fn = tc.get("function") or {}
                    fname = str(fn.get("name") or "")
                    fargs_raw = str(fn.get("arguments") or "{}")
                    tool_out, status_line = _execute_agent_tool_call(
                        fname,
                        fargs_raw,
                        citations,
                        diagrams,
                        pdfs,
                        source_refs=source_refs,
                        redact_private_for_cloud=redact_private_for_cloud,
                    )
                    yield _fmt_chunk({"reasoning_content": f"\n\n{status_line}\n\n"}, None)
                    loop_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(tc.get("id") or "call_0"),
                            "name": fname,
                            "content": tool_out,
                        }
                    )

            if include_usage and last_usage is not None:
                usage_obj = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created_ts,
                    "model": served_model,
                    "choices": [],
                    "usage": last_usage,
                }
                yield f"data: {_json_str(usage_obj)}\n\n".encode()
            yield b"data: [DONE]\n\n"
        finally:
            if current_resp is not None:
                current_resp.close()

    def _collect_models_payload() -> dict[str, Any]:
        created_now = int(time.time())
        if cfg.llm_mode == "none":
            return {
                "object": "list",
                "data": [_offline_search_model_entry(created_now)],
                "stormlamp_mode": "none",
                "stormlamp_upstream_available": False,
            }

        active_client = upstream_llm
        failover_used = False
        try:
            raw_models, _ = active_client.list_upstream_models()
        except httpx.HTTPError as exc:
            if fallback_llm is not None:
                try:
                    raw_models, _ = fallback_llm.list_upstream_models()
                    active_client = fallback_llm
                    failover_used = True
                except httpx.HTTPError as fb_exc:
                    fallback_data = (
                        [_offline_search_model_entry(created_now)]
                        if cfg.offline_search_fallback
                        else []
                    )
                    return {
                        "object": "list",
                        "data": fallback_data,
                        "stormlamp_mode": cfg.llm_mode,
                        "stormlamp_upstream_available": False,
                        "stormlamp_detail": f"primary={exc}; fallback={fb_exc}",
                    }
            else:
                fallback_data = (
                    [_offline_search_model_entry(created_now)]
                    if cfg.offline_search_fallback
                    else []
                )
                return {
                    "object": "list",
                    "data": fallback_data,
                    "stormlamp_mode": cfg.llm_mode,
                    "stormlamp_upstream_available": False,
                    "stormlamp_detail": str(exc),
                }

        annotated: list[dict[str, Any]] = []
        alias_to_id: dict[str, str] = {}
        for item in raw_models:
            mid = str(item.get("id", ""))
            if not mid:
                continue
            alias_to_id[mid.lower()] = mid
            for alias in extract_model_aliases(item):
                alias_to_id.setdefault(alias.lower(), mid)
            issues = check_model_entry_safety(item)
            load_state = extract_model_load_state(item)
            entry: dict[str, Any] = {
                "id": mid,
                "object": "model",
                "created": int(item.get("created") or created_now),
                "owned_by": str(item.get("owned_by") or "stormlamp"),
                "stormlamp_safety": {
                    "passed": len(issues) == 0,
                    "warnings": issues,
                },
            }
            if load_state:
                entry["load_state"] = load_state
            if isinstance(item.get("name"), str) and item["name"]:
                entry["name"] = item["name"]
            if isinstance(item.get("description"), str) and item["description"]:
                entry["description"] = item["description"]
            annotated.append(entry)

        pref_model = active_client.default_model
        if pref_model:
            preferred_id = alias_to_id.get(pref_model.lower(), pref_model)
            exposed = sorted(
                annotated,
                key=lambda e: (
                    0
                    if str(e.get("id")) == preferred_id
                    else (
                        1
                        if e["stormlamp_safety"]["passed"] and e.get("load_state") == "loaded"
                        else (
                            2
                            if e["stormlamp_safety"]["passed"]
                            else (3 if e.get("load_state") == "loaded" else 4)
                        )
                    )
                ),
            )
        else:
            exposed = sorted(
                annotated,
                key=lambda e: (
                    (0 if e["stormlamp_safety"]["passed"] else 1),
                    (0 if e.get("load_state") == "loaded" else 1),
                    0
                    if "ablit-a05" in str(e.get("id", "")).lower()
                    else (1 if "nvfp4" in str(e.get("id", "")).lower() else 2),
                ),
            )

        if cfg.llm_mode == "navigator":
            exposed = [_navigator_model_entry(created_now), *exposed]

        body_out: dict[str, Any] = {
            "object": "list",
            "data": exposed,
            "stormlamp_mode": cfg.llm_mode,
            "stormlamp_upstream_available": True,
        }
        if failover_used:
            body_out["stormlamp_failover_active"] = True
        return body_out

    @app.get("/v1/models", include_in_schema=False)
    def openai_list_models() -> Response:
        return JSONResponse(status_code=200, content=_collect_models_payload())

    @app.post("/v1/chat/completions", include_in_schema=False)
    def openai_chat_completions(req: ChatCompletionsRequest) -> Response:
        if not req.messages:
            return _openai_error(
                400,
                "Request 'messages' array must not be empty",
                "invalid_request_error",
                "empty_messages",
            )

        do_stream = bool(req.stream)
        prefer_max_comp = req.max_completion_tokens is not None and req.max_tokens is None
        requested_max = req.max_tokens if req.max_tokens is not None else req.max_completion_tokens
        aux_prep = _prepare_open_webui_auxiliary_messages(
            req.messages,
            stream=do_stream,
            requested_max=requested_max,
        )
        completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
        created_ts = int(time.time())

        def _upstream_http_error_response(exc: httpx.HTTPError, *, code_tag: str) -> Response:
            if isinstance(exc, httpx.HTTPStatusError):
                sc = exc.response.status_code
                if 400 <= sc < 500 and sc not in {408, 429}:
                    return _openai_error(
                        sc,
                        f"Upstream /v1/chat/completions rejected request ({sc}): {exc}",
                        "upstream_request_error",
                        code_tag,
                    )
            return _openai_error(
                502,
                f"Upstream /v1/chat/completions error: {exc}",
                "upstream_error",
                code_tag,
            )

        def _respond_deterministic_offline(
            banner: str,
            *,
            mode_tag: str,
            extra_queries: list[str] | None = None,
            served_model_id: str = OFFLINE_SEARCH_MODEL_ID,
        ) -> Response:
            if aux_prep is not None:
                return JSONResponse(
                    status_code=200,
                    content={
                        "id": completion_id,
                        "object": "chat.completion",
                        "created": created_ts,
                        "model": served_model_id,
                        "choices": [
                            {
                                "index": 0,
                                "message": {
                                    "role": "assistant",
                                    "content": _deterministic_auxiliary_output(req.messages),
                                },
                                "finish_reason": "stop",
                            }
                        ],
                        "stormlamp": {
                            "grounded": False,
                            "auxiliary_task": True,
                            "offline_search_mode": mode_tag,
                        },
                    },
                )
            try:
                _ = _prepare_agent_messages(req.messages)
            except ValueError as exc:
                return _openai_error(400, str(exc), "invalid_request_error", "invalid_messages")

            md_text, cites, diags, pdf_links = _build_deterministic_offline_answer(
                req.messages,
                banner_note=banner,
                extra_queries=extra_queries,
            )
            if do_stream:
                return StreamingResponse(
                    _stream_static_markdown_sse(
                        md_text,
                        completion_id=completion_id,
                        created_ts=created_ts,
                        model_id=served_model_id,
                    ),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                )
            return JSONResponse(
                status_code=200,
                content={
                    "id": completion_id,
                    "object": "chat.completion",
                    "created": created_ts,
                    "model": served_model_id,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": md_text},
                            "finish_reason": "stop",
                        }
                    ],
                    "stormlamp": {
                        "grounded": True,
                        "auxiliary_task": False,
                        "offline_search_mode": mode_tag,
                        "rewritten_queries": extra_queries or [],
                        "tool_calls_executed": 0,
                        "citations_retrieved": cites,
                        "diagram_urls_retrieved": diags,
                        "pdf_urls_retrieved": pdf_links,
                        "ttft_seconds": 0.0,
                        "total_seconds": 0.0,
                    },
                },
            )

        req_model_str = (req.model or "").strip()
        if cfg.llm_mode == "none" or req_model_str == FORCE_OFFLINE_MODEL_ID:
            return _respond_deterministic_offline(
                "Offline Library Search (`LLM_MODE=none` — local CPU hybrid search, zero LLM).",
                mode_tag="none",
            )

        if cfg.llm_mode == "navigator" or req_model_str == NAVIGATOR_MODEL_ID:
            if aux_prep is not None:
                return _respond_deterministic_offline(
                    "Navigator Mode",
                    mode_tag="navigator",
                    served_model_id=NAVIGATOR_MODEL_ID,
                )
            nav_user_query = ""
            for msg in reversed(req.messages):
                if isinstance(msg, dict) and str(msg.get("role", "")) == "user":
                    nav_user_query, _ = _unwrap_user_turn_text(
                        _extract_message_text(msg.get("content"))
                    )
                    if nav_user_query:
                        break
            rewritten: list[str] = []
            if nav_user_query:
                nav_client = upstream_llm
                nav_model, _, nav_err, nav_unreach = _resolve_client_safe_model(
                    nav_client,
                    "" if req_model_str == NAVIGATOR_MODEL_ID else req_model_str,
                    has_images=False,
                )
                if nav_unreach and fallback_llm is not None:
                    nav_model, _, nav_err, nav_unreach = _resolve_client_safe_model(
                        fallback_llm, "", has_images=False, ignore_requested_id=True
                    )
                    if nav_err is None and nav_model is not None:
                        nav_client = fallback_llm
                if nav_err is None and nav_model is not None:
                    nav_msgs = [
                        {
                            "role": "system",
                            "content": (
                                "You are a search query expander for an offline emergency manual "
                                "and survival library. Output 1 or 2 concise keyword search "
                                "queries (one per line, plain text only, no numbering, no prose, "
                                "never give advice) that translate the user's question into "
                                "exact clinical, technical, or equipment index terms."
                            ),
                        },
                        {"role": "user", "content": nav_user_query[:600]},
                    ]
                    try:
                        nav_comp = nav_client.chat_completion(
                            nav_msgs,
                            model=nav_model,
                            tools=None,
                            stream=False,
                            max_tokens=96,
                            reasoning_effort_override="none",
                            temperature_override=0.1,
                        )
                        for raw_ln in nav_comp.content.splitlines():
                            cleaned_ln = re.sub(r"^[\s0-9.*>-]+", "", raw_ln).strip(" \"'`")
                            if 2 <= len(cleaned_ln) <= 120 and cleaned_ln not in rewritten:
                                rewritten.append(cleaned_ln)
                            if len(rewritten) >= 2:
                                break
                    except httpx.HTTPError:
                        rewritten = []
            expanded_note = (
                f" (expanded search terms: {', '.join(f'`{q}`' for q in rewritten)})"
                if rewritten
                else ""
            )
            return _respond_deterministic_offline(
                "Navigator Mode (`LLM_MODE=navigator` — showing verbatim manual pages, scans & "
                f"checklists only, zero AI prose){expanded_note}.",
                mode_tag="navigator",
                extra_queries=rewritten,
                served_model_id=NAVIGATOR_MODEL_ID,
            )

        has_imgs = aux_prep is None and has_image_input(req.messages)
        active_llm = upstream_llm
        failover_note = ""
        target_model, vision_note, model_err, unreachable = _resolve_client_safe_model(
            active_llm,
            req_model_str,
            has_images=has_imgs,
        )

        if unreachable and fallback_llm is not None:
            fb_target, fb_vision_note, fb_err, fb_unreachable = _resolve_client_safe_model(
                fallback_llm,
                req_model_str,
                has_images=has_imgs,
                ignore_requested_id=True,
            )
            if fb_err is None and fb_target is not None:
                active_llm = fallback_llm
                target_model = fb_target
                vision_note = fb_vision_note
                model_err = None
                unreachable = False
                failover_note = (
                    f"[Primary AI unreachable — failed over to fallback LLM: {fb_target}]\n\n"
                )
            else:
                model_err = fb_err
                unreachable = fb_unreachable

        if unreachable and cfg.offline_search_fallback:
            return _respond_deterministic_offline(
                "AI server is off — showing matching manual pages and emergency cards.",
                mode_tag="offline_fallback",
            )

        if model_err is not None or target_model is None:
            return model_err or _openai_error(
                503, "Model resolution failed", "upstream_unavailable", "model_error"
            )

        combined_note = f"{failover_note}{vision_note or ''}" or None

        effective_max: int | None
        if aux_prep is not None:
            outbound_messages, effective_max = aux_prep
        else:
            try:
                outbound_messages = _prepare_agent_messages(req.messages)
            except ValueError as exc:
                return _openai_error(400, str(exc), "invalid_request_error", "invalid_messages")
            effective_max = requested_max

        if aux_prep is not None:
            try:
                aux_comp = active_llm.chat_completion(
                    outbound_messages,
                    model=target_model,
                    tools=None,
                    stream=False,
                    max_tokens=effective_max,
                    prefer_max_completion_tokens=prefer_max_comp,
                    reasoning_effort_override="none",
                    temperature_override=0.2,
                )
            except httpx.HTTPError as exc:
                if not is_failover_eligible_llm_error(exc):
                    return _upstream_http_error_response(exc, code_tag="upstream_completion_failed")
                if active_llm is upstream_llm and fallback_llm is not None:
                    fb_t, _, fb_e, _ = _resolve_client_safe_model(
                        fallback_llm, "", has_images=False, ignore_requested_id=True
                    )
                    if fb_e is None and fb_t is not None:
                        try:
                            aux_comp = fallback_llm.chat_completion(
                                outbound_messages,
                                model=fb_t,
                                tools=None,
                                stream=False,
                                max_tokens=effective_max,
                                prefer_max_completion_tokens=prefer_max_comp,
                                reasoning_effort_override="none",
                                temperature_override=0.2,
                            )
                        except httpx.HTTPError as fb_exc:
                            if is_failover_eligible_llm_error(fb_exc) and cfg.offline_search_fallback:
                                return _respond_deterministic_offline(
                                    "AI unreachable", mode_tag="offline_fallback"
                                )
                            return _upstream_http_error_response(
                                fb_exc, code_tag="upstream_completion_failed"
                            )
                    elif cfg.offline_search_fallback:
                        return _respond_deterministic_offline(
                            "AI unreachable", mode_tag="offline_fallback"
                        )
                    else:
                        return _upstream_http_error_response(
                            exc, code_tag="upstream_completion_failed"
                        )
                elif cfg.offline_search_fallback:
                    return _respond_deterministic_offline(
                        "AI unreachable", mode_tag="offline_fallback"
                    )
                else:
                    return _upstream_http_error_response(exc, code_tag="upstream_completion_failed")
            return JSONResponse(
                status_code=200,
                content={
                    "id": completion_id,
                    "object": "chat.completion",
                    "created": created_ts,
                    "model": aux_comp.model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": aux_comp.content},
                            "finish_reason": aux_comp.finish_reason,
                        }
                    ],
                    "stormlamp": {
                        "grounded": False,
                        "auxiliary_task": True,
                        "ttft_seconds": round(aux_comp.ttft_seconds, 4),
                        "total_seconds": round(aux_comp.total_seconds, 4),
                    },
                },
            )

        caller_supplied_tools = req.tools if req.tools else None
        is_fast_mode = (
            (req.stormlamp_depth or "").strip().lower() == "fast"
            and aux_prep is None
            and caller_supplied_tools is None
        )

        def _select_same_server_fallback_models(
            client_inst: ClinicalLLMClient,
            failed_model: str,
        ) -> tuple[bool, list[str]]:
            """Check if `/v1/models` is still reachable and rank alternate checkpoints."""
            try:
                raw_items, _ = client_inst.list_upstream_models()
            except httpx.HTTPError:
                return (False, [])
            virtual_skip = {
                failed_model.lower(),
                AUTO_MODEL_ID,
                NAVIGATOR_MODEL_ID,
                OFFLINE_SEARCH_MODEL_ID,
                FORCE_OFFLINE_MODEL_ID,
            }
            ranked: list[tuple[tuple[int, int, int], str]] = []
            for item in raw_items:
                mid = str(item.get("id") or "").strip()
                if not mid or mid.lower() in virtual_skip:
                    continue
                lstate = extract_model_load_state(item)
                issues = check_model_entry_safety(item)
                ranked.append(
                    (
                        (
                            0 if lstate == "loaded" else 1,
                            0 if not issues else 1,
                            0 if "tp2" not in mid.lower() else 1,
                        ),
                        mid,
                    )
                )
            ranked.sort(key=lambda pair: pair[0])
            candidates = [mid for _, mid in ranked]
            if has_imgs and candidates:
                v_pick = select_vision_model_id(
                    raw_items,
                    current_target=candidates[0],
                    configured_vision_model=cfg.openai_vision_model,
                    allow_unsafe_vision=True,
                )
                if v_pick and v_pick.lower() != failed_model.lower():
                    candidates = [v_pick, *[m for m in candidates if m != v_pick]]
            return (True, candidates)

        def _prepare_fast_mode_turn(
            base_msgs: list[dict[str, Any]],
            *,
            redact_private: bool,
        ) -> tuple[
            list[dict[str, Any]],
            list[SourcePageRef],
            list[str],
            list[str],
            list[str],
            str,
        ]:
            fast_query = ""
            for msg in reversed(req.messages):
                if isinstance(msg, dict) and str(msg.get("role", "")) == "user":
                    fast_query, _ = _unwrap_user_turn_text(_extract_message_text(msg.get("content")))
                    if fast_query:
                        break
            if not fast_query:
                return (list(base_msgs), [], [], [], [], "")

            out = _run_search_library(
                SearchLibraryRequest(query=fast_query, top_k=5, include_zim=True),
                exclude_user_local=redact_private,
            )
            base_prefix = cfg.public_base_url.rstrip("/")
            f_cites: list[str] = []
            f_diags: list[str] = []
            f_pdfs: list[str] = []
            f_refs: list[SourcePageRef] = []

            for h in out["tier1_hits"]:
                if h["citation"] not in f_cites:
                    f_cites.append(h["citation"])
                if h["diagram_url"] and h["diagram_url"] not in f_diags:
                    f_diags.append(h["diagram_url"])
                if h["pdf_url"] and h["pdf_url"] not in f_pdfs:
                    f_pdfs.append(h["pdf_url"])
                p_start = int(h["page_start"])
                did = str(h["doc_id"])
                f_refs.append(
                    SourcePageRef(
                        kind="manual_page",
                        title=str(h["title"]),
                        citation=str(h["citation"]),
                        doc_id=did,
                        page_num=p_start,
                        reader_url=(
                            f"{base_prefix}/emergency/reader/"
                            f"{urllib.parse.quote(did)}/{p_start}"
                        ),
                        pdf_url=str(h["pdf_url"]),
                        diagram_url=str(h["diagram_url"]),
                    )
                )
            for z in out["tier2_zim_hits"]:
                zc = f"[zim:{z['zim_id']}:{z['entry_path']}]"
                if zc not in f_cites:
                    f_cites.append(zc)
                f_refs.append(
                    SourcePageRef(
                        kind="zim_article",
                        title=f"{z['zim_id']}: {z['title']}",
                        citation=zc,
                        pdf_url=str(z["kiwix_url"]),
                    )
                )
            for c in out["golden_minute_cards"]:
                cid = f"[tier0:{c['id']}]"
                if cid not in f_cites:
                    f_cites.append(cid)
                f_refs.append(
                    SourcePageRef(
                        kind="prep_card",
                        title=str(c["title"]),
                        citation=cid,
                        reader_url=(
                            f"{base_prefix}/emergency/binder#card-"
                            f"{urllib.parse.quote(str(c['id']))}"
                        ),
                    )
                )
            for gh in out.get("plan_and_gear_guides", []):
                gcid = f"[guide:{gh['guide_id']}]"
                if gcid not in f_cites:
                    f_cites.append(gcid)
                f_refs.append(
                    SourcePageRef(
                        kind="plan_guide",
                        title=f"{gh['badge']}: {gh['title']}",
                        citation=gcid,
                        reader_url=f"{base_prefix}{gh['href']}",
                    )
                )

            evidence_parts: list[str] = []
            if _is_ors_reconciliation_query(fast_query):
                evidence_parts.append(_ors_reconciliation_markdown())
            if out.get("wrapped_context"):
                evidence_parts.append(str(out["wrapped_context"]))
            evidence_blob = "\n\n".join(evidence_parts).strip()

            fast_msgs = [dict(m) for m in base_msgs]
            if evidence_blob:
                for idx in range(len(fast_msgs) - 1, -1, -1):
                    if str(fast_msgs[idx].get("role", "")) == "user":
                        cur_c = fast_msgs[idx].get("content")
                        if isinstance(cur_c, list):
                            new_blocks: list[dict[str, Any]] = []
                            replaced_txt = False
                            for part in cur_c:
                                if (
                                    not replaced_txt
                                    and isinstance(part, dict)
                                    and part.get("type") == "text"
                                ):
                                    orig_t = str(part.get("text") or "")
                                    new_blocks.append(
                                        {
                                            "type": "text",
                                            "text": (
                                                "RETRIEVED OFFLINE CORPUS EVIDENCE:\n"
                                                f"{evidence_blob}\n\n"
                                                f"EMERGENCY QUESTION:\n{orig_t}"
                                            ),
                                        }
                                    )
                                    replaced_txt = True
                                elif isinstance(part, dict):
                                    new_blocks.append(dict(part))
                            fast_msgs[idx] = {**fast_msgs[idx], "content": new_blocks}
                        else:
                            orig_t = str(cur_c or "")
                            fast_msgs[idx] = {
                                **fast_msgs[idx],
                                "content": (
                                    "RETRIEVED OFFLINE CORPUS EVIDENCE:\n"
                                    f"{evidence_blob}\n\n"
                                    f"EMERGENCY QUESTION:\n{orig_t}"
                                ),
                            }
                        break

            fast_note = (
                f"[Fast mode: pre-retrieved {len(out['tier1_hits'])} manual pages, "
                f"{len(out['tier2_zim_hits'])} encyclopedia articles, "
                f"{len(out['golden_minute_cards'])} cards]"
            )
            return (fast_msgs, f_refs, f_cites, f_diags, f_pdfs, fast_note)

        fast_source_refs: list[SourcePageRef] = []
        fast_citations: list[str] = []
        fast_diagrams: list[str] = []
        fast_pdfs: list[str] = []
        if is_fast_mode:
            redact_fast = (
                cfg.llm_mode in {"cloud", "hybrid"}
                and active_llm is upstream_llm
                and not cfg.allow_private_corpus_cloud_egress
            )
            (
                outbound_messages,
                fast_source_refs,
                fast_citations,
                fast_diagrams,
                fast_pdfs,
                fast_status_note,
            ) = _prepare_fast_mode_turn(outbound_messages, redact_private=redact_fast)
            if fast_status_note:
                combined_note = (
                    f"{combined_note.rstrip()}\n\n{fast_status_note}\n\n"
                    if combined_note
                    else f"{fast_status_note}\n\n"
                )

        visible_model_fallback_prefix: str | None = None

        if do_stream:
            initial_tools = (
                None
                if is_fast_mode
                else (
                    caller_supplied_tools
                    if caller_supplied_tools is not None
                    else AGENT_OPENAI_TOOLS
                )
            )
            stream_reasoning_override = "none" if is_fast_mode else None
            first_payload = active_llm.build_safe_completion_payload(
                outbound_messages,
                model=target_model,
                stream=True,
                max_tokens=effective_max,
                prefer_max_completion_tokens=prefer_max_comp,
                tools=initial_tools,
                tool_choice=req.tool_choice if caller_supplied_tools is not None else None,
                reasoning_effort_override=stream_reasoning_override,
            )
            try:
                upstream_resp = active_llm.open_raw_sse_response(first_payload)
            except httpx.HTTPError as exc:
                if not is_failover_eligible_llm_error(exc):
                    return _upstream_http_error_response(exc, code_tag="upstream_stream_failed")
                failed_primary_model = target_model
                same_up, alt_models = _select_same_server_fallback_models(
                    active_llm, failed_primary_model
                )
                recovered_resp: httpx.Response | None = None
                if same_up:
                    if not req.stormlamp_explicit_model:
                        for alt_m in alt_models[:2]:
                            alt_payload = active_llm.build_safe_completion_payload(
                                outbound_messages,
                                model=alt_m,
                                stream=True,
                                max_tokens=effective_max,
                                prefer_max_completion_tokens=prefer_max_comp,
                                tools=initial_tools,
                                tool_choice=(
                                    req.tool_choice if caller_supplied_tools is not None else None
                                ),
                                reasoning_effort_override=stream_reasoning_override,
                            )
                            try:
                                recovered_resp = active_llm.open_raw_sse_response(alt_payload)
                                target_model = alt_m
                                visible_model_fallback_prefix = (
                                    f"> Default model `{failed_primary_model}` could not load; "
                                    f"answered with `{alt_m}`.\n\n"
                                )
                                break
                            except httpx.HTTPError:
                                continue
                    elif cfg.offline_search_fallback:
                        return _respond_deterministic_offline(
                            f"Model '{failed_primary_model}' could not load on the AI server. "
                            "Pick another model above, or use the matching manual pages below.",
                            mode_tag="offline_fallback",
                        )
                    else:
                        return _upstream_http_error_response(exc, code_tag="upstream_stream_failed")

                if recovered_resp is not None:
                    upstream_resp = recovered_resp
                elif active_llm is upstream_llm and fallback_llm is not None:
                    fb_t, fb_vn, fb_e, _ = _resolve_client_safe_model(
                        fallback_llm, req_model_str, has_images=has_imgs, ignore_requested_id=True
                    )
                    if fb_e is None and fb_t is not None:
                        active_llm = fallback_llm
                        target_model = fb_t
                        combined_note = (
                            f"[Primary AI unreachable — failed over to fallback LLM: {fb_t}]\n\n"
                            f"{fb_vn or ''}"
                        )
                        fb_payload = active_llm.build_safe_completion_payload(
                            outbound_messages,
                            model=target_model,
                            stream=True,
                            max_tokens=effective_max,
                            prefer_max_completion_tokens=prefer_max_comp,
                            tools=initial_tools,
                            tool_choice=req.tool_choice if caller_supplied_tools is not None else None,
                            reasoning_effort_override=stream_reasoning_override,
                        )
                        try:
                            upstream_resp = active_llm.open_raw_sse_response(fb_payload)
                        except httpx.HTTPError as fb_exc:
                            if is_failover_eligible_llm_error(fb_exc) and cfg.offline_search_fallback:
                                return _respond_deterministic_offline(
                                    "Primary & fallback AI servers are off — "
                                    "showing matching manual pages and emergency cards.",
                                    mode_tag="offline_fallback",
                                )
                            return _upstream_http_error_response(
                                fb_exc, code_tag="upstream_stream_failed"
                            )
                    elif cfg.offline_search_fallback:
                        return _respond_deterministic_offline(
                            "Primary & fallback AI servers are off — "
                            "showing matching manual pages and emergency cards.",
                            mode_tag="offline_fallback",
                        )
                    else:
                        return _upstream_http_error_response(exc, code_tag="upstream_stream_failed")
                elif cfg.offline_search_fallback:
                    offline_msg = (
                        f"Default model '{failed_primary_model}' could not load on the AI server — "
                        "showing matching manual pages and emergency cards."
                        if same_up
                        else "AI server is off — showing matching manual pages and emergency cards."
                    )
                    return _respond_deterministic_offline(
                        offline_msg,
                        mode_tag="offline_fallback",
                    )
                else:
                    return _upstream_http_error_response(exc, code_tag="upstream_stream_failed")
            include_usage = bool(
                isinstance(req.stream_options, dict) and req.stream_options.get("include_usage")
            )
            redact_cloud_stream = (
                cfg.llm_mode in {"cloud", "hybrid"}
                and active_llm is upstream_llm
                and not cfg.allow_private_corpus_cloud_egress
            )
            return StreamingResponse(
                _stream_agent_or_passthrough_sse(
                    outbound_messages,
                    active_llm=active_llm,
                    first_upstream_resp=upstream_resp,
                    completion_id=completion_id,
                    created_ts=created_ts,
                    target_model=target_model,
                    effective_max=effective_max,
                    prefer_max_comp=prefer_max_comp,
                    caller_tools=caller_supplied_tools,
                    caller_tool_choice=req.tool_choice,
                    include_usage=include_usage,
                    redact_private_for_cloud=redact_cloud_stream,
                    initial_reasoning_note=combined_note,
                    initial_visible_prefix=visible_model_fallback_prefix,
                    preset_source_refs=fast_source_refs if is_fast_mode else None,
                    force_single_pass=is_fast_mode,
                ),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "X-Accel-Buffering": "no",
                },
            )

        # Non-streaming: either direct caller-supplied tools pass-through or server-side agent loop
        t0 = time.perf_counter()
        if caller_supplied_tools is not None:
            try:
                comp = active_llm.chat_completion(
                    outbound_messages,
                    model=target_model,
                    tools=caller_supplied_tools,
                    tool_choice=req.tool_choice,
                    stream=False,
                    max_tokens=effective_max,
                    prefer_max_completion_tokens=prefer_max_comp,
                )
            except httpx.HTTPError as exc:
                if not is_failover_eligible_llm_error(exc):
                    return _upstream_http_error_response(exc, code_tag="upstream_completion_failed")
                if active_llm is upstream_llm and fallback_llm is not None:
                    fb_t, fb_vn, fb_e, _ = _resolve_client_safe_model(
                        fallback_llm, req_model_str, has_images=has_imgs, ignore_requested_id=True
                    )
                    if fb_e is None and fb_t is not None:
                        active_llm = fallback_llm
                        target_model = fb_t
                        combined_note = (
                            f"[Primary AI unreachable — failed over to fallback LLM: {fb_t}]\n\n"
                            f"{fb_vn or ''}"
                        )
                        try:
                            comp = active_llm.chat_completion(
                                outbound_messages,
                                model=target_model,
                                tools=caller_supplied_tools,
                                tool_choice=req.tool_choice,
                                stream=False,
                                max_tokens=effective_max,
                                prefer_max_completion_tokens=prefer_max_comp,
                            )
                        except httpx.HTTPError as fb_exc:
                            if is_failover_eligible_llm_error(fb_exc) and cfg.offline_search_fallback:
                                return _respond_deterministic_offline(
                                    "Primary & fallback AI offline — showing offline library results.",
                                    mode_tag="offline_fallback",
                                )
                            return _upstream_http_error_response(
                                fb_exc, code_tag="upstream_completion_failed"
                            )
                    elif cfg.offline_search_fallback:
                        return _respond_deterministic_offline(
                            "Primary & fallback AI offline — showing offline library results.",
                            mode_tag="offline_fallback",
                        )
                    else:
                        return _upstream_http_error_response(
                            exc, code_tag="upstream_completion_failed"
                        )
                elif cfg.offline_search_fallback:
                    return _respond_deterministic_offline(
                        "AI server offline — showing instant offline manual & checklist results.",
                        mode_tag="offline_fallback",
                    )
                else:
                    return _upstream_http_error_response(exc, code_tag="upstream_completion_failed")
            msg_out: dict[str, Any] = {"role": "assistant", "content": comp.content}
            pt_reasoning = "\n\n".join(
                p for p in ((combined_note or "").strip(), comp.reasoning_content) if p
            )
            if pt_reasoning:
                msg_out["reasoning_content"] = pt_reasoning
            if comp.tool_calls:
                msg_out["tool_calls"] = comp.tool_calls
            return JSONResponse(
                status_code=200,
                content={
                    "id": completion_id,
                    "object": "chat.completion",
                    "created": created_ts,
                    "model": comp.model,
                    "choices": [
                        {"index": 0, "message": msg_out, "finish_reason": comp.finish_reason}
                    ],
                    "stormlamp": {
                        "grounded": True,
                        "passthrough_tools": True,
                        "failover_used": active_llm is fallback_llm,
                        "ttft_seconds": round(comp.ttft_seconds, 4),
                        "total_seconds": round(time.perf_counter() - t0, 4),
                    },
                },
            )

        loop_msgs = [dict(m) for m in outbound_messages]
        citations: list[str] = list(fast_citations)
        diagrams: list[str] = list(fast_diagrams)
        pdfs: list[str] = list(fast_pdfs)
        source_refs: list[SourcePageRef] = list(fast_source_refs)
        reasoning_parts: list[str] = [combined_note.strip()] if combined_note else []
        first_ttft: float | None = None
        tool_calls_executed = 0
        last_comp = None
        nonstream_max_steps = 0 if is_fast_mode else cfg.max_agent_steps

        for step_idx in range(nonstream_max_steps + 1):
            step_msgs = (
                [*loop_msgs, {"role": "user", "content": FINAL_SYNTHESIS_NUDGE}]
                if (not is_fast_mode and step_idx == nonstream_max_steps)
                else loop_msgs
            )
            step_tools = (
                AGENT_OPENAI_TOOLS if (not is_fast_mode and step_idx < nonstream_max_steps) else None
            )
            step_reasoning_override = "none" if is_fast_mode else None
            try:
                step_comp = active_llm.chat_completion(
                    step_msgs,
                    model=target_model,
                    tools=step_tools,
                    stream=False,
                    max_tokens=effective_max,
                    prefer_max_completion_tokens=prefer_max_comp,
                    reasoning_effort_override=step_reasoning_override,
                )
            except httpx.HTTPError as exc:
                if not is_failover_eligible_llm_error(exc):
                    return _upstream_http_error_response(exc, code_tag="upstream_completion_failed")
                if step_idx == 0:
                    failed_primary_model = target_model
                    same_up, alt_models = _select_same_server_fallback_models(
                        active_llm, failed_primary_model
                    )
                    recovered_comp = None
                    if same_up:
                        if not req.stormlamp_explicit_model:
                            for alt_m in alt_models[:2]:
                                try:
                                    recovered_comp = active_llm.chat_completion(
                                        step_msgs,
                                        model=alt_m,
                                        tools=step_tools,
                                        stream=False,
                                        max_tokens=effective_max,
                                        prefer_max_completion_tokens=prefer_max_comp,
                                        reasoning_effort_override=step_reasoning_override,
                                    )
                                    target_model = alt_m
                                    visible_model_fallback_prefix = (
                                        f"> Default model `{failed_primary_model}` could not load; "
                                        f"answered with `{alt_m}`.\n\n"
                                    )
                                    break
                                except httpx.HTTPError:
                                    continue
                        elif cfg.offline_search_fallback:
                            return _respond_deterministic_offline(
                                f"Model '{failed_primary_model}' could not load on the AI server. "
                                "Pick another model above, or use the matching manual pages below.",
                                mode_tag="offline_fallback",
                            )
                        else:
                            return _upstream_http_error_response(
                                exc, code_tag="upstream_completion_failed"
                            )
                    if recovered_comp is not None:
                        step_comp = recovered_comp
                    elif active_llm is upstream_llm and fallback_llm is not None:
                        fb_t, fb_vn, fb_e, _ = _resolve_client_safe_model(
                            fallback_llm, req_model_str, has_images=has_imgs, ignore_requested_id=True
                        )
                        if fb_e is None and fb_t is not None:
                            active_llm = fallback_llm
                            target_model = fb_t
                            reasoning_parts.insert(
                                0, f"[Primary AI unreachable — failed over to fallback LLM: {fb_t}]"
                            )
                            if fb_vn:
                                reasoning_parts.append(fb_vn.strip())
                            try:
                                step_comp = active_llm.chat_completion(
                                    loop_msgs,
                                    model=target_model,
                                    tools=step_tools,
                                    stream=False,
                                    max_tokens=effective_max,
                                    prefer_max_completion_tokens=prefer_max_comp,
                                    reasoning_effort_override=step_reasoning_override,
                                )
                            except httpx.HTTPError as fb_exc:
                                if is_failover_eligible_llm_error(fb_exc) and cfg.offline_search_fallback:
                                    return _respond_deterministic_offline(
                                        "Primary & fallback AI servers are off — "
                                        "showing matching manual pages and emergency cards.",
                                        mode_tag="offline_fallback",
                                    )
                                return _upstream_http_error_response(
                                    fb_exc, code_tag="upstream_completion_failed"
                                )
                        elif cfg.offline_search_fallback:
                            return _respond_deterministic_offline(
                                "Primary & fallback AI servers are off — "
                                "showing matching manual pages and emergency cards.",
                                mode_tag="offline_fallback",
                            )
                        else:
                            return _upstream_http_error_response(
                                exc, code_tag="upstream_completion_failed"
                            )
                    elif cfg.offline_search_fallback:
                        offline_msg = (
                            f"Default model '{failed_primary_model}' could not load on the AI server — "
                            "showing matching manual pages and emergency cards."
                            if same_up
                            else "AI server is off — showing matching manual pages and emergency cards."
                        )
                        return _respond_deterministic_offline(
                            offline_msg,
                            mode_tag="offline_fallback",
                        )
                    else:
                        return _upstream_http_error_response(exc, code_tag="upstream_completion_failed")
                else:
                    return _upstream_http_error_response(exc, code_tag="upstream_completion_failed")
            last_comp = step_comp
            if first_ttft is None:
                first_ttft = step_comp.ttft_seconds
            if step_comp.reasoning_content:
                reasoning_parts.append(step_comp.reasoning_content)

            if not step_comp.tool_calls or step_idx >= nonstream_max_steps:
                break

            loop_msgs.append(
                {
                    "role": "assistant",
                    "content": step_comp.content or "",
                    "tool_calls": step_comp.tool_calls,
                }
            )
            redact_cloud_nonstream = (
                cfg.llm_mode in {"cloud", "hybrid"}
                and active_llm is upstream_llm
                and not cfg.allow_private_corpus_cloud_egress
            )
            for tc in step_comp.tool_calls:
                tool_calls_executed += 1
                fn = tc.get("function") or {}
                fname = str(fn.get("name") or "")
                fargs_raw = str(fn.get("arguments") or "{}")
                tool_out, status_line = _execute_agent_tool_call(
                    fname,
                    fargs_raw,
                    citations,
                    diagrams,
                    pdfs,
                    source_refs=source_refs,
                    redact_private_for_cloud=redact_cloud_nonstream,
                )
                reasoning_parts.append(status_line)
                loop_msgs.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(tc.get("id") or f"call_{tool_calls_executed}"),
                        "name": fname,
                        "content": tool_out,
                    }
                )

        assert last_comp is not None
        final_content = strip_sources_drawer_blocks(strip_stray_tool_call_tags(last_comp.content))
        if visible_model_fallback_prefix:
            final_content = f"{visible_model_fallback_prefix}{final_content}"
        if last_comp.finish_reason == "length":
            final_content = f"{final_content}{format_length_cutoff_suffix(final_content)}"
        drawer_md = format_sources_drawer_markdown(source_refs)
        if drawer_md:
            final_content = f"{final_content}{drawer_md}"
        assistant_msg: dict[str, Any] = {
            "role": "assistant",
            "content": final_content,
        }
        if reasoning_parts:
            assistant_msg["reasoning_content"] = "\n\n".join(reasoning_parts)

        return JSONResponse(
            status_code=200,
            content={
                "id": completion_id,
                "object": "chat.completion",
                "created": created_ts,
                "model": last_comp.model,
                "choices": [
                    {
                        "index": 0,
                        "message": assistant_msg,
                        "finish_reason": last_comp.finish_reason,
                    }
                ],
                "stormlamp": {
                    "grounded": True,
                    "auxiliary_task": False,
                    "failover_used": active_llm is fallback_llm,
                    "tool_calls_executed": tool_calls_executed,
                    "citations_retrieved": citations,
                    "diagram_urls_retrieved": diagrams,
                    "pdf_urls_retrieved": pdfs,
                    "ttft_seconds": round(first_ttft or last_comp.ttft_seconds, 4),
                    "total_seconds": round(time.perf_counter() - t0, 4),
                },
            },
        )

    def _coverage_summary(cov: EmbeddingCoverage) -> str:
        if cov.status == "mismatch":
            built = ", ".join(sorted({name for name, _, _ in cov.other_models}))
            source = (
                f"with a different search model ({built})"
                if built
                else "without a search-by-meaning model"
            )
            return f"The library was indexed {source}, so search matches keywords only."
        missing = cov.chunks - cov.matching
        return (
            f"Part of the library ({missing:,} of {cov.chunks:,} sections) wasn't indexed with "
            f"{cov.model_name}, so search by meaning skips it."
        )

    def _search_model_health() -> dict[str, Any]:
        notices = list(search_model_notices)
        try:
            cov = searcher.embedding_coverage()
            coverage: dict[str, Any] = {
                "status": cov.status,
                "indexed_sections": cov.chunks,
                "sections_with_vectors": cov.matching,
            }
            # When the configured model failed to load, the fix is to restore it, not to
            # re-index with the fallback, so the coverage advice would mislead.
            if cov.problem() and not embedder_failed:
                # Search reads the index on every query, so a re-index needs no restart.
                notices.append(
                    {
                        "summary": _coverage_summary(cov),
                        "fix": "To fix it, run `./stormlamp ingest` on the computer that runs "
                        "Stormlamp.",
                        "detail": cov.problem(),
                    }
                )
        except (OSError, sqlite3.Error) as exc:
            coverage = {"status": "unreadable", "error": str(exc)}
        return {
            "embed_model_name": cfg.embed_model_name,
            "embedder_loaded": emb.model_name,
            "embedder_basic": isinstance(emb, HashedClinicalEmbedder),
            "embedder_fallback": embedder_failed,
            "rerank_model_name": cfg.rerank_model_name,
            "reranker_loaded": rerank is not None,
            "reranker_wanted": not is_reranker_disabled_setting(cfg.rerank_model_name),
            "precision": getattr(emb, "precision", None),
            "index_vectors": coverage,
            "ok": not notices,
            "problems": [n["detail"] for n in notices],
            "notices": notices,
        }

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        st = searcher.stats()
        gaz = load_map_gazetteer(cfg.maps_dir)
        pmtiles_list = [
            item["filename"]
            for item in discover_pmtiles_archives(
                cfg.maps_dir,
                public_base_url=cfg.public_base_url,
                archive_views=gaz.archive_views,
            )
        ]
        return {
            "status": "ok",
            "version": __version__,
            "llm_mode": cfg.llm_mode,
            "fallback_llm_configured": fallback_llm is not None,
            "offline_search_fallback": cfg.offline_search_fallback,
            "index_ready": searcher.is_ready(),
            "embedder_model": emb.model_name,
            "search_models": _search_model_health(),
            "tier0_cards": len(cards),
            "zim_loaded_archives": zim_mgr.archive_ids,
            "pmtiles_archives": pmtiles_list,
            "landmarks_count": len(gaz.landmarks),
            "landmarks_error": gaz.last_error,
            "corpus_stats": st,
            "web_agent": {
                "configured_api_provider": web_searcher.has_configured_provider,
                "playwright_ws_configured": bool(os.environ.get("PLAYWRIGHT_WS_URL", "").strip()),
            },
            "offline_flags": {
                "OFFLINE_MODE": cfg.offline_mode,
                "HF_HUB_OFFLINE": os.environ.get("HF_HUB_OFFLINE", ""),
                "TRANSFORMERS_OFFLINE": os.environ.get("TRANSFORMERS_OFFLINE", ""),
            },
        }

    @app.get("/tools/golden_minute_cards", operation_id="list_golden_minute_cards")
    def list_golden_minute_cards() -> dict[str, Any]:
        return {"cards": [asdict(c) for c in cards]}

    @app.post("/tools/search_library", operation_id="search_library")
    def search_library_endpoint(req: SearchLibraryRequest) -> dict[str, Any]:
        return _run_search_library(req)

    @app.post("/tools/read_manual_page", operation_id="read_manual_page")
    def read_manual_page_endpoint(req: ReadManualPageRequest) -> dict[str, Any]:
        return _run_read_manual_page(req)

    @app.post("/tools/read_zim_article", operation_id="read_zim_article")
    def read_zim_article_endpoint(req: ReadZimArticleRequest) -> dict[str, Any]:
        return _run_read_zim_article(req)

    @app.post("/tools/web_search", operation_id="web_search")
    def web_search_endpoint(req: WebSearchRequest) -> dict[str, Any]:
        return _run_web_search(req)

    @app.post("/tools/browse_webpage", operation_id="browse_webpage")
    def browse_webpage_endpoint(req: BrowseWebpageRequest) -> dict[str, Any]:
        return _run_browse_webpage(req)

    @app.post("/tools/save_to_offgrid_library", operation_id="save_to_offgrid_library")
    def save_to_offgrid_library_endpoint(req: SaveToOffgridLibraryRequest) -> dict[str, Any]:
        return _run_save_to_offgrid_library(req)

    @app.post("/tools/lookup_offline_map", operation_id="lookup_offline_map")
    def lookup_offline_map_endpoint(req: LookupOfflineMapRequest) -> dict[str, Any]:
        return _run_lookup_offline_map(req)

    @app.post("/tools/emergency_calculator", operation_id="run_emergency_calculator")
    def emergency_calculator_endpoint(req: EmergencyCalculatorRequest) -> dict[str, Any]:
        return _run_emergency_calculator(req)

    @app.post("/tools/plan_household_supplies", operation_id="plan_household_supplies")
    def prep_planner_endpoint(req: PrepPlannerRequest) -> dict[str, Any]:
        return _run_prep_planner(req)

    @app.post("/mcp")
    async def streamable_http_mcp(request: Request) -> Response:
        """Minimal zero-Node JSON-RPC 2.0 Streamable HTTP MCP server endpoint."""
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON-RPC body") from exc

        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON-RPC request must be an object")

        method = payload.get("method", "")
        req_id = payload.get("id")
        params = payload.get("params") or {}

        # JSON-RPC notifications (no `id`) return 202 Accepted
        if req_id is None and str(method).startswith("notifications/"):
            return Response(status_code=202)

        def _ok(result: dict[str, Any]) -> dict[str, Any]:
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        def _err(code: int, message: str) -> dict[str, Any]:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

        if method == "initialize":
            return Response(
                content=_json_bytes(
                    _ok(
                        {
                            "protocolVersion": "2025-03-26",
                            "capabilities": {"tools": {"listChanged": False}},
                            "serverInfo": {"name": "stormlamp", "version": __version__},
                        }
                    )
                ),
                media_type="application/json",
            )
        if method == "ping":
            return Response(content=_json_bytes(_ok({})), media_type="application/json")
        if method == "tools/list":
            return Response(
                content=_json_bytes(_ok({"tools": MCP_TOOLS_SPEC})),
                media_type="application/json",
            )
        if method == "tools/call":
            tool_name = params.get("name")
            if "arguments" not in params:
                tool_args: dict[str, Any] = {}
            elif isinstance(params.get("arguments"), dict):
                tool_args = params["arguments"]
            else:
                return Response(
                    content=_json_bytes(_err(-32602, "Tool arguments must be a JSON object")),
                    media_type="application/json",
                )
            try:
                if tool_name == "search_library":
                    out = _run_search_library(SearchLibraryRequest(**tool_args))
                    text_out = out["wrapped_context"] or "No matching corpus passages found."
                elif tool_name == "read_manual_page":
                    out = _run_read_manual_page(ReadManualPageRequest(**tool_args))
                    text_out = out["wrapped_context"]
                elif tool_name == "read_zim_article":
                    out = _run_read_zim_article(ReadZimArticleRequest(**tool_args))
                    text_out = out["wrapped_context"]
                elif tool_name == "list_golden_minute_cards":
                    out = {"cards": [asdict(c) for c in cards]}
                    text_out = _json_str(out)
                elif tool_name == "web_search":
                    out = _run_web_search(WebSearchRequest(**tool_args))
                    text_out = out["wrapped_context"] or _json_str(out)
                elif tool_name == "browse_webpage":
                    out = _run_browse_webpage(BrowseWebpageRequest(**tool_args))
                    text_out = _json_str(out)
                elif tool_name == "save_to_offgrid_library":
                    out = _run_save_to_offgrid_library(SaveToOffgridLibraryRequest(**tool_args))
                    text_out = _json_str(out)
                elif tool_name == "lookup_offline_map":
                    out = _run_lookup_offline_map(LookupOfflineMapRequest(**tool_args))
                    text_out = _json_str(out)
                elif tool_name == "run_emergency_calculator":
                    out = _run_emergency_calculator(EmergencyCalculatorRequest(**tool_args))
                    text_out = _json_str(out)
                elif tool_name == "plan_household_supplies":
                    out = _run_prep_planner(PrepPlannerRequest(**tool_args))
                    text_out = _json_str(out)
                else:
                    return Response(
                        content=_json_bytes(_err(-32602, f"Unknown tool: {tool_name!r}")),
                        media_type="application/json",
                    )
                return Response(
                    content=_json_bytes(
                        _ok(
                            {
                                "content": [{"type": "text", "text": text_out}],
                                "structuredContent": out,
                                "isError": False,
                            }
                        )
                    ),
                    media_type="application/json",
                )
            except HTTPException as exc:
                return Response(
                    content=_json_bytes(
                        _ok(
                            {
                                "content": [{"type": "text", "text": f"Tool error: {exc.detail}"}],
                                "isError": True,
                            }
                        )
                    ),
                    media_type="application/json",
                )
            except Exception as exc:
                return Response(
                    content=_json_bytes(_err(-32602, f"Invalid tool parameters: {exc}")),
                    media_type="application/json",
                )

        return Response(
            content=_json_bytes(_err(-32601, f"Method not found: {method!r}")),
            media_type="application/json",
        )

    def _has_ai_chat_route(request: Request) -> bool:
        """Whether pages show the AI Chat link: whenever an AI mode is set up."""
        _ = request
        return cfg.llm_mode != "none"

    def _check_chat_csrf(request: Request, *, mutating: bool = True) -> JSONResponse | None:
        if request.headers.get("sec-fetch-site", "").strip().lower() == "cross-site":
            return JSONResponse(
                status_code=403,
                content={"detail": "Cross-site chat request blocked"},
            )
        if mutating and request.headers.get("x-stormlamp-chat", "").strip() != "1":
            return JSONResponse(
                status_code=403,
                content={"detail": "Missing X-Stormlamp-Chat header"},
            )
        return None

    def _check_admin_auth(request: Request, *, mutating: bool = False) -> JSONResponse | None:
        csrf_err = _check_chat_csrf(request, mutating=mutating)
        if csrf_err is not None:
            return csrf_err
        if cfg.admin_passcode:
            auth_hdr = request.headers.get("authorization") or ""
            scheme, _, bearer_tok = auth_hdr.partition(" ")
            candidate = (
                bearer_tok.strip()
                if scheme.lower() == "bearer" and bearer_tok.strip()
                else (request.headers.get("x-stormlamp-admin-key") or "").strip()
            )
            if not candidate or not hmac.compare_digest(candidate, cfg.admin_passcode):
                return JSONResponse(
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                    content={"detail": "Admin passcode required"},
                )
        return None

    @app.get("/emergency/chat", response_class=HTMLResponse, include_in_schema=False)
    def emergency_native_chat_page(request: Request) -> HTMLResponse:
        if cfg.llm_mode == "none":
            raise HTTPException(status_code=404, detail="AI chat is not set up on this Stormlamp")
        _ = request
        return _html_response_with_csp(
            render_chat_page(show_ai_chat=True),
            allow_same_origin_connect=True,
        )

    @app.get("/emergency/admin", response_class=HTMLResponse, include_in_schema=False)
    def emergency_admin_page(request: Request) -> HTMLResponse:
        return _html_response_with_csp(
            render_admin_page(
                show_ai_chat=_has_ai_chat_route(request),
                requires_passcode=bool(cfg.admin_passcode),
            ),
            allow_same_origin_connect=True,
        )

    def _describe_default_model(models_body: dict[str, Any], admin_default: str) -> dict[str, str]:
        upstream_ok = bool(models_body.get("stormlamp_upstream_available"))
        failover_active = bool(models_body.get("stormlamp_failover_active"))
        active_client = fallback_llm if (failover_active and fallback_llm is not None) else upstream_llm
        env_default = active_client.default_model.strip()
        admin_clean = admin_default.strip()
        raw_list = [
            m
            for m in (models_body.get("data") or [])
            if isinstance(m, dict)
            and m.get("id")
            and str(m["id"]) not in {NAVIGATOR_MODEL_ID, OFFLINE_SEARCH_MODEL_ID}
        ]
        id_map = {str(m["id"]).lower(): str(m["id"]) for m in raw_list}
        if not upstream_ok or cfg.llm_mode == "none":
            return {
                "env_default_model": env_default,
                "resolved_default_model": "",
                "default_model_source": "offline",
            }
        if admin_clean:
            return {
                "env_default_model": env_default,
                "resolved_default_model": id_map.get(admin_clean.lower(), admin_clean),
                "default_model_source": "admin",
            }
        if env_default:
            return {
                "env_default_model": env_default,
                "resolved_default_model": id_map.get(env_default.lower(), env_default),
                "default_model_source": "env",
            }
        if raw_list:
            top = raw_list[0]
            return {
                "env_default_model": "",
                "resolved_default_model": str(top["id"]),
                "default_model_source": "loaded" if top.get("load_state") == "loaded" else "first",
            }
        return {
            "env_default_model": env_default,
            "resolved_default_model": "",
            "default_model_source": "offline",
        }

    @app.get("/emergency/chat/api/bootstrap", include_in_schema=False)
    def emergency_chat_bootstrap(
        request: Request,
        profile_id: str = Query(default="shared", max_length=64),
    ) -> JSONResponse:
        if cfg.llm_mode == "none":
            raise HTTPException(status_code=404, detail="AI chat is not set up on this Stormlamp")
        csrf_err = _check_chat_csrf(request, mutating=False)
        if csrf_err is not None:
            return csrf_err
        profiles = chat_store.list_profiles()
        valid_ids = {str(p["id"]) for p in profiles}
        active_prof = profile_id.strip() if profile_id.strip() in valid_ids else "shared"
        threads = chat_store.list_threads(active_prof)
        models_body = _collect_models_payload()
        upstream_ok = bool(models_body.get("stormlamp_upstream_available"))
        admin_default = chat_store.get_setting("default_model", "")
        default_meta = _describe_default_model(models_body, admin_default)
        return JSONResponse(
            status_code=200,
            content={
                "profiles": profiles,
                "active_profile_id": active_prof,
                "threads": threads,
                "models": models_body.get("data", []),
                "default_model": admin_default,
                **default_meta,
                "llm_mode": cfg.llm_mode,
                "mode_info": {
                    "mode": cfg.llm_mode,
                    "upstream_available": upstream_ok,
                    "failover_active": bool(models_body.get("stormlamp_failover_active")),
                    "offline_degraded": not upstream_ok,
                },
                "writable": chat_store.is_writable(),
            },
        )

    @app.post("/emergency/chat/api/profiles", include_in_schema=False)
    def emergency_chat_create_profile(
        req: NativeChatProfileCreateRequest, request: Request
    ) -> JSONResponse:
        csrf_err = _check_chat_csrf(request, mutating=True)
        if csrf_err is not None:
            return csrf_err
        try:
            created = chat_store.create_profile(req.name)
        except ChatStoreReadOnlyError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        return JSONResponse(status_code=201, content=created)

    @app.get("/emergency/chat/api/threads", include_in_schema=False)
    def emergency_chat_list_threads(
        request: Request,
        profile_id: str = Query(default="shared", max_length=64),
    ) -> JSONResponse:
        csrf_err = _check_chat_csrf(request, mutating=False)
        if csrf_err is not None:
            return csrf_err
        return JSONResponse(
            status_code=200,
            content={"threads": chat_store.list_threads(profile_id)},
        )

    @app.get("/emergency/chat/api/threads/{thread_id}", include_in_schema=False)
    def emergency_chat_get_thread(thread_id: str, request: Request) -> JSONResponse:
        csrf_err = _check_chat_csrf(request, mutating=False)
        if csrf_err is not None:
            return csrf_err
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", thread_id):
            return JSONResponse(status_code=400, content={"detail": "Invalid thread ID"})
        found = chat_store.get_thread(thread_id)
        if found is None:
            return JSONResponse(status_code=404, content={"detail": "Conversation not found"})
        return JSONResponse(status_code=200, content=found)

    @app.patch("/emergency/chat/api/threads/{thread_id}", include_in_schema=False)
    def emergency_chat_patch_thread(
        thread_id: str,
        req: NativeChatThreadPatchRequest,
        request: Request,
    ) -> JSONResponse:
        csrf_err = _check_chat_csrf(request, mutating=True)
        if csrf_err is not None:
            return csrf_err
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", thread_id):
            return JSONResponse(status_code=400, content={"detail": "Invalid thread ID"})
        try:
            updated = chat_store.update_thread(
                thread_id, title=req.title, profile_id=req.profile_id
            )
        except ChatStoreReadOnlyError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc.args[0])})
        return JSONResponse(status_code=200, content=updated)

    @app.delete("/emergency/chat/api/threads/{thread_id}", include_in_schema=False)
    def emergency_chat_delete_thread(thread_id: str, request: Request) -> JSONResponse:
        csrf_err = _check_chat_csrf(request, mutating=True)
        if csrf_err is not None:
            return csrf_err
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", thread_id):
            return JSONResponse(status_code=400, content={"detail": "Invalid thread ID"})
        try:
            removed = chat_store.delete_thread(thread_id)
        except ChatStoreReadOnlyError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        if not removed:
            return JSONResponse(status_code=404, content={"detail": "Conversation not found"})
        return JSONResponse(status_code=200, content={"deleted": True, "id": thread_id})

    @app.get("/emergency/chat/api/quick-cards", include_in_schema=False)
    def emergency_chat_quick_cards(
        request: Request,
        q: str = Query(default="", max_length=2000),
    ) -> JSONResponse:
        if cfg.llm_mode == "none":
            raise HTTPException(status_code=404, detail="AI chat is not set up on this Stormlamp")
        csrf_err = _check_chat_csrf(request, mutating=False)
        if csrf_err is not None:
            return csrf_err
        matched = _match_acute_chat_quick_cards(cards, q)
        return JSONResponse(
            status_code=200,
            content={
                "cards": [
                    {
                        "id": c.id,
                        "code": c.code,
                        "title": c.title,
                        "first_action": c.first_action,
                        "steps": list(c.steps[:4]),
                        "never_do": list(c.never_do[:2]),
                        "binder_url": f"/emergency/binder#card-{urllib.parse.quote(c.id)}",
                    }
                    for c in matched[:2]
                ]
            },
        )

    @app.post("/emergency/chat/api/completions", include_in_schema=False)
    def emergency_chat_completions(req: NativeChatTurnRequest, request: Request) -> Response:
        if cfg.llm_mode == "none":
            raise HTTPException(status_code=404, detail="AI chat is not set up on this Stormlamp")
        csrf_err = _check_chat_csrf(request, mutating=True)
        if csrf_err is not None:
            return csrf_err

        msg_text = req.message.strip()
        img_url = req.image_data_url.strip()
        if not msg_text and not img_url:
            return JSONResponse(
                status_code=400,
                content={"detail": "Message text or attached image is required"},
            )
        if img_url and not re.match(r"^data:image/[a-zA-Z0-9.+-]+;base64,", img_url):
            return JSONResponse(
                status_code=400,
                content={"detail": "Attached image must be a base64 data:image/* URL"},
            )

        user_picked_model = req.model.strip()
        effective_model = user_picked_model or chat_store.get_setting("default_model", "")
        can_write = chat_store.is_writable()
        thread_id = ""
        openai_msgs: list[dict[str, Any]] = []

        def _format_user_turn(text_val: str, img_val: str, *, include_ctx: bool) -> dict[str, Any]:
            body_txt = text_val
            if include_ctx and req.household_context.strip():
                ctx_prefix = f"[Household context: {req.household_context.strip()}]"
                body_txt = f"{ctx_prefix}\n\n{body_txt}".strip() if body_txt else ctx_prefix
            if img_val:
                prompt_txt = body_txt or "Inspect the attached photo and help with my question."
                return {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt_txt},
                        {"type": "image_url", "image_url": {"url": img_val}},
                    ],
                }
            return {"role": "user", "content": body_txt}

        if can_write:
            try:
                cand_tid = req.thread_id.strip()
                existing_th = chat_store.get_thread(cand_tid) if cand_tid else None
                if existing_th is None:
                    created_th = chat_store.create_thread(
                        profile_id=req.profile_id,
                        model=effective_model,
                    )
                    thread_id = str(created_th["id"])
                    prior_msgs: list[dict[str, Any]] = []
                else:
                    thread_id = str(existing_th["id"])
                    prior_msgs = list(existing_th.get("messages") or [])
                chat_store.append_message(
                    thread_id,
                    role="user",
                    content=msg_text,
                    image_data_url=img_url,
                    model=effective_model,
                )
                for pm in prior_msgs[-24:]:
                    p_role = str(pm.get("role", ""))
                    if p_role == "assistant":
                        openai_msgs.append(
                            {"role": "assistant", "content": str(pm.get("content") or "")}
                        )
                    elif p_role == "user":
                        openai_msgs.append(
                            _format_user_turn(
                                str(pm.get("content") or ""),
                                str(pm.get("image_data_url") or ""),
                                include_ctx=False,
                            )
                        )
                openai_msgs.append(_format_user_turn(msg_text, img_url, include_ctx=True))
            except ChatStoreReadOnlyError:
                can_write = False
                thread_id = ""
                openai_msgs = []

        if not openai_msgs:
            for hm in req.history[-20:]:
                if not isinstance(hm, dict):
                    continue
                h_role = str(hm.get("role", ""))
                if h_role in {"user", "assistant"}:
                    openai_msgs.append({"role": h_role, "content": str(hm.get("content") or "")})
            openai_msgs.append(_format_user_turn(msg_text, img_url, include_ctx=True))

        inner_resp = openai_chat_completions(
            ChatCompletionsRequest(
                model=effective_model or None,
                messages=openai_msgs,
                stream=True,
                stormlamp_depth=req.depth,
                stormlamp_explicit_model=bool(user_picked_model),
            )
        )
        if not isinstance(inner_resp, StreamingResponse):
            return inner_resp

        async def _tee_and_persist_sse() -> AsyncIterator[bytes]:
            acc_content: list[str] = []
            acc_reasoning: list[str] = []
            served_model = effective_model
            line_buf = ""
            try:
                async for raw_chunk in inner_resp.body_iterator:
                    chunk_bytes = (
                        raw_chunk.encode("utf-8")
                        if isinstance(raw_chunk, str)
                        else bytes(raw_chunk)
                    )
                    line_buf += chunk_bytes.decode("utf-8", errors="replace")
                    while "\n" in line_buf:
                        raw_ln, line_buf = line_buf.split("\n", 1)
                        ln = raw_ln.strip()
                        if not ln.startswith("data:"):
                            continue
                        payload_str = ln[5:].strip()
                        if not payload_str or payload_str == "[DONE]":
                            continue
                        try:
                            evt = json.loads(payload_str)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(evt, dict):
                            if isinstance(evt.get("model"), str) and evt["model"]:
                                served_model = evt["model"]
                            choices = evt.get("choices")
                            if (
                                isinstance(choices, list)
                                and choices
                                and isinstance(choices[0], dict)
                            ):
                                delta = choices[0].get("delta")
                                if isinstance(delta, dict):
                                    rc = delta.get("reasoning_content")
                                    if isinstance(rc, str) and rc:
                                        acc_reasoning.append(rc)
                                    cc = delta.get("content")
                                    if isinstance(cc, str) and cc:
                                        acc_content.append(cc)
                    yield chunk_bytes
            finally:
                if can_write and thread_id and (acc_content or acc_reasoning):
                    raw_saved = "".join(acc_content)
                    canonical_marker = "\n\n<details>\n<summary><strong>Sources &amp; Original Manual Pages"
                    marker_pos = raw_saved.rfind(canonical_marker)
                    if marker_pos >= 0:
                        saved_content = (
                            strip_sources_drawer_blocks(raw_saved[:marker_pos])
                            + raw_saved[marker_pos:]
                        )
                    else:
                        saved_content = strip_sources_drawer_blocks(raw_saved)
                    with contextlib.suppress(ChatStoreReadOnlyError):
                        chat_store.append_message(
                            thread_id,
                            role="assistant",
                            content=saved_content,
                            reasoning="".join(acc_reasoning),
                            model=served_model,
                        )

        stream_headers = {
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        }
        if thread_id:
            stream_headers["X-Stormlamp-Thread-Id"] = thread_id
        return StreamingResponse(
            _tee_and_persist_sse(),
            media_type="text/event-stream",
            headers=stream_headers,
        )

    def _compute_corpus_bytes() -> int:
        if not cfg.corpus_root.exists():
            return 0
        total = 0
        try:
            for item in cfg.corpus_root.rglob("*"):
                try:
                    if item.is_file():
                        total += item.stat().st_size
                except OSError:
                    continue
        except OSError:
            pass
        return total

    def _is_corpus_pack_writable() -> bool:
        return _is_path_writable(cfg.corpus_root) and _is_index_writable()

    def _resolve_repo_base() -> Path:
        if (cfg.manifest_path.parent / "binder").is_dir():
            return cfg.manifest_path.parent
        return cfg.binder_dir.parent

    def _update_pack_job(job_id: str, **updates: Any) -> None:
        with pack_jobs_lock:
            job = pack_jobs.get(job_id)
            if job is not None:
                job.update(updates)
                job["updated_at"] = time.time()

    def _prune_old_pack_jobs() -> None:
        with pack_jobs_lock:
            if len(pack_jobs) <= 100:
                return
            ordered = sorted(
                pack_jobs.items(),
                key=lambda kv: float(kv[1].get("created_at", 0.0)),
            )
            for jid, job in ordered:
                if len(pack_jobs) <= 60:
                    break
                if job.get("status") in {"ready", "error"}:
                    pack_jobs.pop(jid, None)

    def _list_pack_jobs_payload() -> list[dict[str, Any]]:
        with pack_jobs_lock:
            return sorted(
                (dict(v) for v in pack_jobs.values()),
                key=lambda item: float(item.get("created_at", 0.0)),
                reverse=True,
            )[:15]

    def _list_content_packs_payload() -> list[dict[str, Any]]:
        if not cfg.manifest_path.is_file():
            return []
        try:
            manifest = load_manifest(cfg.manifest_path)
        except (OSError, ValueError):
            return []
        out: list[dict[str, Any]] = []
        for pack in manifest.packs:
            if pack.kind == "custom_dir":
                continue
            artifact_total = len(pack.artifacts)
            artifact_present = 0
            installed_bytes = 0
            for art in pack.artifacts:
                dest = resolve_artifact_path(cfg.corpus_root, pack, art)
                if dest.is_file():
                    artifact_present += 1
                    with contextlib.suppress(OSError):
                        installed_bytes += dest.stat().st_size
            if artifact_total > 0 and artifact_present == artifact_total:
                state = "installed"
            elif artifact_present > 0:
                state = "partial"
            else:
                state = "available"
            if pack.kind in {"pdf", "zim"}:
                cli_install_cmd = (
                    f"./stormlamp fetch --pack {pack.id} --trust-first-use "
                    f"&& ./stormlamp ingest --pack {pack.id}"
                )
                cli_update_cmd = (
                    f"./stormlamp fetch --pack {pack.id} --update "
                    f"&& ./stormlamp ingest --pack {pack.id}"
                )
            else:
                cli_install_cmd = f"./stormlamp fetch --pack {pack.id} --trust-first-use"
                cli_update_cmd = f"./stormlamp fetch --pack {pack.id} --update"
            out.append(
                {
                    "id": pack.id,
                    "title": pack.title,
                    "kind": pack.kind,
                    "tier": pack.tier,
                    "category": pack.category,
                    "default_enabled": pack.default_enabled,
                    "estimated_size_mb": pack.estimated_size_mb,
                    "publisher": pack.publisher,
                    "license": pack.license,
                    "description": pack.description,
                    "artifact_total": artifact_total,
                    "artifact_present": artifact_present,
                    "installed_bytes": installed_bytes,
                    "state": state,
                    "cli_install_cmd": cli_install_cmd,
                    "cli_update_cmd": cli_update_cmd,
                }
            )
        return out

    def _list_custom_zims_payload() -> list[dict[str, Any]]:
        custom_zims_dir = cfg.zims_dir / CUSTOM_ZIMS_PACK_ID
        if not custom_zims_dir.is_dir():
            return []
        titles_by_id: dict[str, str] = {}
        if cfg.index_db_path.is_file():
            with contextlib.suppress(sqlite3.Error, OSError):
                conn = sqlite3.connect(
                    f"file:{cfg.index_db_path}?mode=ro",
                    uri=True,
                    timeout=2.0,
                )
                try:
                    rows = conn.execute(
                        "SELECT zim_id, title FROM zim_archives WHERE pack_id = ?",
                        (CUSTOM_ZIMS_PACK_ID,),
                    ).fetchall()
                    for zid_val, title_val in rows:
                        if zid_val and title_val:
                            titles_by_id[str(zid_val)] = str(title_val)
                finally:
                    conn.close()
        out: list[dict[str, Any]] = []
        with contextlib.suppress(OSError):
            for zp in sorted(custom_zims_dir.glob("*.zim")):
                if not zp.is_file():
                    continue
                zid = zp.stem
                zid_q = urllib.parse.quote(zid, safe="")
                raw_browse = f"/kiwix/content/{zid_q}/"
                with contextlib.suppress(OSError):
                    sz = zp.stat().st_size
                    out.append(
                        {
                            "zim_id": zid,
                            "filename": zp.name,
                            "title": titles_by_id.get(zid) or zid,
                            "size_bytes": sz,
                            "browse_url": "/kiwix/?" + urllib.parse.urlencode({"open": raw_browse}),
                        }
                    )
        return out

    def _run_background_pack_job(job_id: str, pack_id: str, do_update: bool) -> None:
        try:
            manifest = load_manifest(cfg.manifest_path)
            pack = manifest.get_pack(pack_id)
            total_arts = max(1, len(pack.artifacts))
            seen_docs: list[str] = []
            max_dl_pct = 72 if pack.kind in {"pdf", "zim"} else 94

            def _on_fetch_progress(doc_id: str, got: int, total: int) -> None:
                if doc_id not in seen_docs:
                    seen_docs.append(doc_id)
                idx = len(seen_docs)
                mb_got = got / (1024 * 1024)
                if total > 0:
                    mb_tot = total / (1024 * 1024)
                    frac = min(1.0, got / total)
                    pct = int(6 + ((idx - 1 + frac) / total_arts) * (max_dl_pct - 6))
                    stage = f"Downloading {doc_id} ({mb_got:.1f} / {mb_tot:.1f} MB)..."
                else:
                    pct = int(6 + ((idx - 0.5) / total_arts) * (max_dl_pct - 6))
                    stage = f"Downloading {doc_id} ({mb_got:.1f} MB)..."
                _update_pack_job(
                    job_id,
                    status="downloading",
                    stage=stage,
                    progress_pct=max(6, min(max_dl_pct, pct)),
                    bytes_downloaded=got,
                    bytes_total=total,
                )

            _update_pack_job(
                job_id,
                status="downloading",
                stage=(
                    f"Checking upstream releases for {pack.title}..."
                    if do_update
                    else f"Fetching {pack.title}..."
                ),
                progress_pct=6,
            )
            statuses = fetch_packs(
                manifest,
                cfg.corpus_root,
                repo_base=_resolve_repo_base(),
                pack_ids=[pack_id],
                include_optional=True,
                trust_first_use=True,
                update=do_update,
                http_client=pack_http_client,
                progress_cb=_on_fetch_progress,
            )
            fetched_cnt = sum(1 for s in statuses if s.status == "fetched")
            if pack.kind in {"pdf", "zim"}:
                _update_pack_job(
                    job_id,
                    status="indexing",
                    stage=f"Indexing {pack.title}...",
                    progress_pct=78,
                )
                ing_res = ingest_corpus(
                    manifest,
                    cfg.corpus_root,
                    embedder=emb,
                    pack_ids=[pack_id],
                    include_optional=True,
                    parser_backend="poppler-xml",
                    dpi=cfg.pdf_render_dpi,
                )
                indexed_cnt = sum(1 for r in ing_res if r.status == "indexed")
                failed_items = [r for r in ing_res if r.status.startswith("error")]
                if failed_items:
                    raise RuntimeError(
                        "; ".join(f"{r.doc_id}: {r.status}" for r in failed_items)
                    )
                if pack.kind == "zim":
                    zim_mgr.list_archives()
                if fetched_cnt > 0:
                    verb = "Updated" if do_update else "Installed"
                    done_msg = f"{verb} {fetched_cnt} item(s) and indexed {indexed_cnt}."
                elif do_update:
                    done_msg = "Already up to date."
                else:
                    done_msg = f"Verified and indexed ({len(statuses)} item(s))."
            else:
                if pack.kind == "binder":
                    _, refreshed_cards = load_binder_modules_and_cards(
                        cfg.binder_dir,
                        custom_binder_dir=custom_binder_dir,
                    )
                    cards[:] = refreshed_cards
                if fetched_cnt > 0:
                    verb = "Updated" if do_update else "Installed"
                    done_msg = f"{verb} {fetched_cnt} item(s)."
                elif do_update:
                    done_msg = "Already up to date."
                else:
                    done_msg = f"Installed and verified ({len(statuses)} item(s))."

            _update_pack_job(
                job_id,
                status="ready",
                stage=done_msg,
                progress_pct=100,
                error="",
            )
        except Exception as exc:
            logging.getLogger(__name__).exception("Pack operation failed for %s", pack_id)
            _update_pack_job(
                job_id,
                status="error",
                stage="Pack operation failed",
                progress_pct=100,
                error=str(exc),
            )
        finally:
            _prune_old_pack_jobs()

    def _run_background_custom_zim_job(
        job_id: str,
        raw_url: str,
        clean_filename: str,
        clean_title: str,
    ) -> None:
        try:
            def _on_zim_dl(got: int, total: int) -> None:
                mb_got = got / (1024 * 1024)
                if total > 0:
                    mb_tot = total / (1024 * 1024)
                    pct = int(6 + min(1.0, got / total) * 82)
                    stage = f"Downloading ZIM ({mb_got:.1f} / {mb_tot:.1f} MB)..."
                else:
                    pct = 45
                    stage = f"Downloading ZIM ({mb_got:.1f} MB)..."
                _update_pack_job(
                    job_id,
                    status="downloading",
                    stage=stage,
                    progress_pct=max(6, min(88, pct)),
                    bytes_downloaded=got,
                    bytes_total=total,
                )

            _update_pack_job(
                job_id,
                status="downloading",
                stage="Connecting to ZIM archive host...",
                progress_pct=6,
            )
            saved = save_custom_zim_from_url(
                cfg.corpus_root,
                source_url=raw_url,
                filename=clean_filename,
                http_client=pack_http_client,
                progress_cb=_on_zim_dl,
            )
            _update_pack_job(
                job_id,
                status="indexing",
                stage=f"Cataloging {saved['filename']} and refreshing Kiwix...",
                progress_pct=92,
            )
            cat = catalog_custom_zim_file(
                cfg.corpus_root,
                Path(str(saved["path"])),
                title=clean_title,
            )
            zim_mgr.list_archives()
            _update_pack_job(
                job_id,
                status="ready",
                target_id=str(cat["zim_id"]),
                title=str(cat["title"]),
                stage=f"Added {saved['filename']} — live in Encyclopedia and search.",
                progress_pct=100,
                error="",
            )
        except Exception as exc:
            logging.getLogger(__name__).exception("Custom ZIM download failed for %s", raw_url)
            _update_pack_job(
                job_id,
                status="error",
                stage="ZIM download failed",
                progress_pct=100,
                error=str(exc),
            )
        finally:
            _prune_old_pack_jobs()

    @app.get("/emergency/admin/api/status", include_in_schema=False)
    def emergency_admin_status(request: Request) -> JSONResponse:
        auth_err = _check_admin_auth(request, mutating=False)
        if auth_err is not None:
            return auth_err

        upstream_reachable = False
        upstream_model_count = 0
        if cfg.llm_mode != "none":
            try:
                up_models, _ = upstream_llm.list_upstream_models()
                upstream_reachable = True
                upstream_model_count = len(up_models)
            except httpx.HTTPError:
                upstream_reachable = False

        fallback_configured = fallback_llm is not None
        fallback_reachable = False
        if fallback_llm is not None:
            try:
                fallback_llm.list_upstream_models()
                fallback_reachable = True
            except httpx.HTTPError:
                fallback_reachable = False

        gaz = load_map_gazetteer(cfg.maps_dir)
        pmtiles_found = discover_pmtiles_archives(
            cfg.maps_dir,
            public_base_url=cfg.public_base_url,
            archive_views=gaz.archive_views,
        )
        pmtiles_archives = [str(item["filename"]) for item in pmtiles_found]
        pmtiles_details = [
            {
                "id": str(item.get("id") or ""),
                "label": str(item.get("label") or item.get("filename") or ""),
                "filename": str(item.get("filename") or ""),
                "size_bytes": int(item.get("size_bytes") or 0),
            }
            for item in pmtiles_found
        ]

        zim_sizes: dict[str, int] = {}
        if cfg.zims_dir.is_dir():
            with contextlib.suppress(OSError):
                for zp in cfg.zims_dir.rglob("*.zim"):
                    with contextlib.suppress(OSError):
                        if zp.is_file():
                            zim_sizes[zp.stem] = zp.stat().st_size
        zim_details = [
            {"id": zid, "size_bytes": zim_sizes.get(zid, 0)} for zid in zim_mgr.archive_ids
        ]

        stats = searcher.stats()
        models_body = _collect_models_payload()
        admin_default = chat_store.get_setting("default_model", "")
        default_meta = _describe_default_model(models_body, admin_default)
        return JSONResponse(
            status_code=200,
            content={
                "llm_mode": cfg.llm_mode,
                "upstream_reachable": upstream_reachable,
                "upstream_model_count": upstream_model_count,
                "fallback_configured": fallback_configured,
                "fallback_reachable": fallback_reachable,
                "offline_search_fallback": cfg.offline_search_fallback,
                "passcode_configured": bool(cfg.admin_passcode),
                "chat_store": chat_store.status(),
                "models": models_body.get("data", []),
                "default_model": admin_default,
                **default_meta,
                "profiles": chat_store.list_profiles(),
                "documents": stats.get("documents", 0),
                "pages": stats.get("pages", 0),
                "search_models": _search_model_health(),
                "zim_archives": list(zim_mgr.archive_ids),
                "zim_details": zim_details,
                "pmtiles_archives": pmtiles_archives,
                "pmtiles_details": pmtiles_details,
                "corpus_bytes": _compute_corpus_bytes(),
                "custom_manuals": _list_custom_manuals_payload(),
                "custom_writable": _is_custom_upload_writable() and _is_index_writable(),
                "corpus_writable": _is_corpus_pack_writable(),
                "content_packs": _list_content_packs_payload(),
                "custom_zims": _list_custom_zims_payload(),
                "pack_jobs": _list_pack_jobs_payload(),
            },
        )

    @app.get("/emergency/admin/api/jobs/{job_id}", include_in_schema=False)
    def emergency_admin_job_status(job_id: str, request: Request) -> JSONResponse:
        auth_err = _check_admin_auth(request, mutating=False)
        if auth_err is not None:
            return auth_err
        if not re.fullmatch(r"[a-f0-9]{6,32}", job_id):
            return JSONResponse(status_code=400, content={"detail": "Invalid job ID"})
        with pack_jobs_lock:
            found = dict(pack_jobs[job_id]) if job_id in pack_jobs else None
        if found is None:
            return JSONResponse(status_code=404, content={"detail": f"Pack job {job_id!r} not found"})
        return JSONResponse(status_code=200, content=found)

    @app.post("/emergency/admin/api/packs/{pack_id}/install", include_in_schema=False)
    def emergency_admin_install_pack(
        pack_id: str,
        req: AdminPackActionRequest,
        request: Request,
    ) -> JSONResponse:
        auth_err = _check_admin_auth(request, mutating=True)
        if auth_err is not None:
            return auth_err
        if not _is_corpus_pack_writable():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Content pack changes are disabled while /corpus is mounted read-only. "
                        f"Run './stormlamp fetch --pack {pack_id} --trust-first-use' on the host."
                    )
                },
            )
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,120}", pack_id):
            return JSONResponse(status_code=400, content={"detail": "Invalid pack ID"})
        try:
            manifest = load_manifest(cfg.manifest_path)
            pack = manifest.get_pack(pack_id)
        except KeyError:
            return JSONResponse(status_code=404, content={"detail": f"Unknown pack {pack_id!r}"})
        except (OSError, ValueError) as exc:
            return JSONResponse(status_code=500, content={"detail": f"Manifest error: {exc}"})
        if pack.kind == "custom_dir":
            return JSONResponse(
                status_code=400,
                content={"detail": "Use Add Manuals (/emergency/upload) for custom household files"},
            )

        with pack_jobs_lock:
            for existing in pack_jobs.values():
                if existing.get("target_id") == pack.id and existing.get("status") in {
                    "queued",
                    "downloading",
                    "indexing",
                }:
                    return JSONResponse(status_code=202, content=dict(existing))
            job_id = uuid.uuid4().hex[:12]
            now_ts = time.time()
            job_record: dict[str, Any] = {
                "job_id": job_id,
                "kind": "pack",
                "target_id": pack.id,
                "title": pack.title,
                "action": "update" if req.update else "install",
                "status": "queued",
                "stage": (
                    f"Queued update check for {pack.title}..."
                    if req.update
                    else f"Queued download for {pack.title}..."
                ),
                "progress_pct": 5,
                "bytes_downloaded": 0,
                "bytes_total": 0,
                "error": "",
                "created_at": now_ts,
                "updated_at": now_ts,
            }
            pack_jobs[job_id] = job_record

        pack_executor.submit(_run_background_pack_job, job_id, pack.id, req.update)
        return JSONResponse(status_code=202, content=dict(job_record))

    @app.post("/emergency/admin/api/zims/url", include_in_schema=False)
    def emergency_admin_add_custom_zim_url(
        req: AdminCustomZimUrlRequest,
        request: Request,
    ) -> JSONResponse:
        auth_err = _check_admin_auth(request, mutating=True)
        if auth_err is not None:
            return auth_err
        if not _is_corpus_pack_writable():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Adding ZIM archives from the browser is disabled in read-only mode. "
                        "Run './stormlamp add-zim <url>' on the host."
                    )
                },
            )
        raw_url = req.url.strip()
        clean_fname = req.filename.strip()
        clean_title = " ".join(req.title.strip().split())[:160]
        if clean_fname and ("/" in clean_fname or "\\" in clean_fname or ".." in clean_fname):
            return JSONResponse(status_code=400, content={"detail": "Invalid ZIM filename"})
        try:
            resolve_public_http_target(raw_url)
        except (SSRFBlockedError, ValueError) as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except OSError as exc:
            return JSONResponse(
                status_code=503,
                content={"detail": f"Cannot reach ZIM host while offline or DNS failed ({exc})"},
            )

        url_leaf = (
            clean_fname
            or Path(urllib.parse.unquote(urllib.parse.urlsplit(raw_url).path)).name
            or "custom.zim"
        )
        job_id = uuid.uuid4().hex[:12]
        now_ts = time.time()
        job_record: dict[str, Any] = {
            "job_id": job_id,
            "kind": "custom_zim",
            "target_id": url_leaf,
            "title": clean_title or url_leaf,
            "action": "install",
            "status": "queued",
            "stage": f"Queued ZIM download ({url_leaf})...",
            "progress_pct": 5,
            "bytes_downloaded": 0,
            "bytes_total": 0,
            "error": "",
            "created_at": now_ts,
            "updated_at": now_ts,
        }
        with pack_jobs_lock:
            pack_jobs[job_id] = job_record
        pack_executor.submit(
            _run_background_custom_zim_job,
            job_id,
            raw_url,
            clean_fname,
            clean_title,
        )
        return JSONResponse(status_code=202, content=dict(job_record))

    @app.delete("/emergency/admin/api/zims/custom/{zim_id}", include_in_schema=False)
    async def emergency_admin_delete_custom_zim(zim_id: str, request: Request) -> JSONResponse:
        auth_err = _check_admin_auth(request, mutating=True)
        if auth_err is not None:
            return auth_err
        if not _is_corpus_pack_writable():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Deleting custom ZIM archives from the browser is disabled in read-only mode."
                    )
                },
            )
        try:
            result = await asyncio.to_thread(delete_custom_zim_file, cfg.corpus_root, zim_id)
            zim_mgr.list_archives()
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc.args[0])})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except OSError as exc:
            is_ro = exc.errno in {errno.EROFS, errno.EACCES, errno.EPERM}
            return JSONResponse(
                status_code=403 if is_ro else 500,
                content={"detail": f"Could not delete ZIM archive ({exc})"},
            )
        return JSONResponse(status_code=200, content=result)

    @app.post("/emergency/admin/api/settings", include_in_schema=False)
    def emergency_admin_save_settings(
        req: NativeAdminSettingsRequest, request: Request
    ) -> JSONResponse:
        auth_err = _check_admin_auth(request, mutating=True)
        if auth_err is not None:
            return auth_err
        try:
            chat_store.set_setting("default_model", req.default_model.strip())
        except ChatStoreReadOnlyError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        return JSONResponse(
            status_code=200,
            content={"default_model": chat_store.get_setting("default_model", "")},
        )

    @app.delete("/emergency/admin/api/profiles/{profile_id}", include_in_schema=False)
    def emergency_admin_delete_profile(profile_id: str, request: Request) -> JSONResponse:
        auth_err = _check_admin_auth(request, mutating=True)
        if auth_err is not None:
            return auth_err
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", profile_id):
            return JSONResponse(status_code=400, content={"detail": "Invalid profile ID"})
        try:
            chat_store.delete_profile(profile_id)
        except ChatStoreReadOnlyError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc.args[0])})
        return JSONResponse(status_code=200, content={"deleted": True, "id": profile_id})

    @app.delete("/emergency/admin/api/threads", include_in_schema=False)
    def emergency_admin_clear_threads(
        request: Request,
        profile_id: str = Query(default="", max_length=64),
    ) -> JSONResponse:
        auth_err = _check_admin_auth(request, mutating=True)
        if auth_err is not None:
            return auth_err
        clean_prof = profile_id.strip() or None
        try:
            deleted_cnt = chat_store.clear_threads(profile_id=clean_prof)
        except ChatStoreReadOnlyError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        return JSONResponse(status_code=200, content={"deleted": deleted_cnt})

    @app.get("/", include_in_schema=False)
    def root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/emergency", status_code=307)

    @app.get("/favicon.ico", include_in_schema=False)
    @app.get("/emergency/favicon.svg", include_in_schema=False)
    def offline_favicon() -> Response:
        return Response(
            content=STORMLAMP_FAVICON_SVG,
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/emergency", response_class=HTMLResponse, include_in_schema=False)
    def emergency_home(request: Request) -> HTMLResponse:
        html_doc = _render_emergency_portal_html(
            query="",
            cards=cards,
            matched_cards=[],
            tier1_hits=[],
            zim_hits=[],
            stats=searcher.stats(),
            show_ai_chat=_has_ai_chat_route(request),
        )
        return _html_response_with_csp(html_doc)

    @app.get("/emergency/search", response_class=HTMLResponse, include_in_schema=False)
    def emergency_search(
        request: Request,
        q: str = Query(default="", max_length=500),
        scope: str = Query(default="all", max_length=24),
        doc: str = Query(default="", max_length=128),
        exact: bool = Query(default=False),
        p: int | None = Query(default=None, ge=1, le=10000),
    ) -> HTMLResponse:
        cleaned = q.strip()
        clean_scope = scope.strip().lower()
        if not any(k == clean_scope for k, _ in _SEARCH_SCOPES):
            clean_scope = "all"
        clean_doc = doc.strip() if re.fullmatch(r"[A-Za-z0-9._-]{1,128}", doc.strip()) else ""
        doc_title = ""
        if clean_doc:
            doc_meta = next(
                (d for d in searcher.list_documents() if str(d["doc_id"]) == clean_doc),
                None,
            )
            doc_title = str(doc_meta["title"]) if doc_meta is not None else clean_doc

        def _run_search(
            query: str,
        ) -> tuple[list[SearchHit], list[GoldenMinuteCard], list[ZimHit]]:
            if clean_doc:
                return searcher.search(query, top_k=12, doc_id=clean_doc), [], []
            if clean_scope == "medical":
                return (
                    searcher.search(query, top_k=8, categories=_MEDICAL_CATEGORIES),
                    _match_golden_cards(cards, query, categories=_MEDICAL_CATEGORIES),
                    [],
                )
            if clean_scope == "water_food":
                return (
                    searcher.search(query, top_k=8, categories=_WATER_FOOD_CATEGORIES),
                    _match_golden_cards(cards, query, categories=_WATER_FOOD_CATEGORIES),
                    [],
                )
            if clean_scope == "household":
                return searcher.search(query, top_k=10, pack_id="local_custom_pdfs"), [], []
            if clean_scope == "kiwix":
                return [], [], zim_mgr.search_all(query, limit=10)
            return (
                searcher.search(query, top_k=8),
                _match_golden_cards(cards, query),
                zim_mgr.search_all(query, limit=4),
            )

        tier1: list[SearchHit] = []
        matched: list[GoldenMinuteCard] = []
        zims: list[ZimHit] = []
        effective = cleaned
        misspelled: list[str] = []
        if cleaned:
            tier1, matched, zims = _run_search(cleaned)
            # A typo used to lose the quick card and return unrelated pages ("bleading").
            # `exact=1` is the way back when a correction is unwanted.
            suggestion = (
                None
                if exact
                else _suggest_spelling(
                    cleaned, cards, tier1, term_is_known=searcher.corpus_contains_term
                )
            )
            if suggestion is not None:
                effective, misspelled = suggestion
                tier1, matched, zims = _run_search(effective)

        outside_cards: list[GoldenMinuteCard] = []
        if cleaned and clean_scope != "all" and not clean_doc:
            shown_ids = {c.id for c in matched}
            outside_cards = [
                c for c in _match_golden_cards(cards, effective) if c.id not in shown_ids
            ]

        # Only a page that contains a word the person typed is listed as a match. "cpr"
        # once listed eight burn-care pages that never say "cpr": they came in through the
        # synonym "compressions". Those pages are kept, apart and labelled, and a nonsense
        # query lists nothing. The ranker itself is untouched; order within each group is
        # the ranker's.
        closest: list[SearchHit] = []
        if tier1:
            hit_ids = [h.chunk_id for h in tier1]
            typed_ids = searcher.keyword_matched_chunk_ids(effective, hit_ids, typed_only=True)
            related_ids = searcher.keyword_matched_chunk_ids(effective, hit_ids)
            # Hashed fallback embedder: a neighbour with neither the words nor a synonym is
            # hash noise and is dropped. A real embedding model's neighbours may be a
            # synonym or other-language match, so they are kept.
            keep_all = searcher.uses_semantic_embeddings
            closest = [
                h
                for h in tier1
                if h.chunk_id not in typed_ids and (keep_all or h.chunk_id in related_ids)
            ]
            tier1 = [h for h in tier1 if h.chunk_id in typed_ids]

        guide_hits: list[GuideSectionHit] = []
        if cleaned and not clean_doc and clean_scope in ("all", "water_food", "household"):
            guide_hits = _match_plan_and_gear_guides(
                effective or cleaned,
                plans_path=cfg.plans_path,
                gear_path=cfg.gear_path,
                limit=4,
            )

        html_doc = _render_emergency_portal_html(
            query=cleaned,
            cards=cards,
            matched_cards=matched,
            tier1_hits=tier1,
            zim_hits=zims,
            stats=searcher.stats(),
            show_ai_chat=_has_ai_chat_route(request),
            scope=clean_scope,
            doc_filter=clean_doc,
            doc_filter_title=doc_title,
            closest_hits=closest,
            corrected_query=effective if effective != cleaned else "",
            misspelled_words=misspelled,
            cards_outside_filter=outside_cards,
            kiwix_installed=bool(zim_mgr.archive_ids),
            doc_return_page=p if clean_doc else None,
            guide_hits=guide_hits,
        )
        return _html_response_with_csp(html_doc)

    manifest_cat_overrides: dict[str, str] = {}
    if cfg.manifest_path.is_file():
        with contextlib.suppress(OSError, ValueError):
            loaded_mf = load_manifest(cfg.manifest_path)
            for mf_pack in loaded_mf.packs:
                for mf_art in mf_pack.artifacts:
                    if mf_art.doc_id and mf_art.category:
                        manifest_cat_overrides[mf_art.doc_id] = mf_art.category

    @app.get("/emergency/manuals", response_class=HTMLResponse, include_in_schema=False)
    def emergency_manuals_catalog(request: Request) -> HTMLResponse:
        docs = [
            {
                **d,
                "category": manifest_cat_overrides.get(str(d["doc_id"]), str(d["category"])),
            }
            for d in searcher.list_documents()
        ]
        custom_docs = [d for d in docs if d["pack_id"] == "local_custom_pdfs"]
        ref_docs = [d for d in docs if d["pack_id"] != "local_custom_pdfs"]
        can_manage_custom = _is_custom_upload_writable() and _is_index_writable()

        cat_counts: dict[str, tuple[str, int]] = {}
        if custom_docs:
            cat_counts["household"] = ("Household", len(custom_docs))
        for d in ref_docs:
            raw_cat = str(d["category"])
            lbl = _format_category_label(raw_cat)
            prev = cat_counts.get(raw_cat)
            cat_counts[raw_cat] = (lbl, (prev[1] + 1) if prev else 1)

        def _render_doc_row(d: dict[str, Any], *, is_custom: bool) -> str:
            title_str = str(d["title"])
            title_esc = html.escape(title_str)
            did_str = str(d["doc_id"])
            cat_key = "household" if is_custom else str(d["category"])
            cat_label = "Household" if is_custom else _format_category_label(cat_key)
            cat_esc = html.escape(cat_label)
            search_blob = html.escape(f"{title_str} {did_str} {cat_label}".lower(), quote=True)
            url_esc = html.escape(str(d["url"]))
            reader1_esc = html.escape(f"/emergency/reader/{urllib.parse.quote(did_str)}/1")
            cnt = int(d["page_count"])
            if d["parser_backend"] == "markdown":
                unit_lbl = "section" if cnt == 1 else "sections"
            else:
                unit_lbl = "page" if cnt == 1 else "pages"
            pages_txt = f"{cnt} {unit_lbl}"
            is_pdf_doc = str(d.get("url", "")).split("#", 1)[0].lower().endswith(".pdf")
            pdf_link = (
                f'<a class="row-pdf" href="{url_esc}" target="_blank" rel="noopener">PDF</a>'
                if is_pdf_doc
                else ""
            )
            return (
                f'<div class="doc-row" data-cat="{html.escape(cat_key, quote=True)}" '
                f'data-doc-id="{html.escape(did_str, quote=True)}" '
                f'data-search="{search_blob}">\n'
                '  <div class="doc-main">\n'
                f'    <a class="doc-title" href="{reader1_esc}">{title_esc}</a>\n'
                "  </div>\n"
                '  <div class="doc-meta">\n'
                f'    <span class="pill-tag{" accent" if is_custom else ""}">{cat_esc}</span>\n'
                f'    <span class="doc-len">{pages_txt}</span>\n'
                '    <span class="doc-acts">'
                f'<a class="row-read" href="{reader1_esc}">Read</a>{pdf_link}'
                "</span>\n"
                "  </div>\n"
                "</div>"
            )

        sections_html: list[str] = []
        if custom_docs:
            custom_rows = "\n".join(_render_doc_row(d, is_custom=True) for d in custom_docs)
            manage_link = (
                ' &middot; <a href="/emergency/upload#custom-manuals-panel">Manage in Add Manuals</a>'
                if can_manage_custom
                else ""
            )
            sections_html.append(
                '<section class="panel list-panel" id="household" data-section="household">\n'
                '  <div class="tbl-hdr">\n'
                '    <h2>Household &amp; Equipment Manuals '
                f'(<span class="sec-cnt">{len(custom_docs)}</span>)</h2>\n'
                f'    <span class="tbl-sub">Private guides stored on this device{manage_link}</span>\n'
                "  </div>\n"
                f'  <div class="doc-list">{custom_rows}</div>\n'
                "</section>"
            )

        if ref_docs:
            ref_rows = "\n".join(_render_doc_row(d, is_custom=False) for d in ref_docs)
            sections_html.append(
                '<section class="panel list-panel" id="reference" data-section="reference">\n'
                '  <div class="tbl-hdr">\n'
                f'    <h2>Reference Library Manuals (<span class="sec-cnt">{len(ref_docs)}</span>)</h2>\n'
                '    <span class="tbl-sub">Medical, trauma, water, food &amp; field references</span>\n'
                "  </div>\n"
                f'  <div class="doc-list">{ref_rows}</div>\n'
                "</section>"
            )

        if not sections_html:
            sections_html.append(
                '<section class="panel">'
                "<p>No manuals are indexed yet. Use "
                '<a href="/emergency/upload">Add Manuals</a> or run '
                "<code>./stormlamp ingest</code>.</p></section>"
            )

        filter_bar = ""
        if docs:
            cat_pills = [
                f'<button type="button" class="cat-pill active" data-cat-filter="all">'
                f"All ({len(docs)})</button>"
            ]
            for c_key, (c_lbl, c_cnt) in cat_counts.items():
                cat_pills.append(
                    f'<button type="button" class="cat-pill" '
                    f'data-cat-filter="{html.escape(c_key, quote=True)}">'
                    f"{html.escape(c_lbl)} ({c_cnt})</button>"
                )
            filter_bar = (
                '<section class="panel filter-panel" aria-label="Filter manuals">\n'
                '  <div class="filter-top">\n'
                f'    <input id="manual-filter" type="search" '
                f'placeholder="Filter {len(docs)} manuals by title..." '
                'aria-label="Filter manuals by title">\n'
                '    <span id="filter-count" class="filter-count">'
                f"Showing {len(docs)} of {len(docs)}</span>\n"
                "  </div>\n"
                f'  <div class="cat-pills" role="group" aria-label="Category filter">'
                f"{''.join(cat_pills)}</div>\n"
                "</section>\n"
                # This box filters by title only. A topic such as "bleach" is inside the
                # manuals, so point to the library search instead of stopping at "no match".
                '<p id="filter-search-inside" class="filter-inside" hidden>'
                'Looking for a topic, not a title? <a id="filter-search-link" href="/emergency">'
                "Search inside all manuals</a></p>\n"
                '<div id="filter-empty" class="panel empty-filter" hidden>'
                'No manual title matches that. '
                '<button type="button" id="filter-reset" class="link-btn">Clear filter</button>'
                "</div>"
            )

        site_hdr = render_site_header(
            title="Offline Manuals & Guides",
            subtitle=(
                f"{len(docs)} indexed manuals and household guides. "
                "Select any title to read page by page."
            ),
            active="manuals",
            right_html='<a class="btn primary" href="/emergency/upload">Add Manual</a>',
            show_ai_chat=_has_ai_chat_route(request),
        )

        body = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Offline Manuals &amp; Guides</title>
  <style>
{BASE_THEME_CSS}
  .filter-panel {{ padding: 0.8rem 1rem; }}
  .filter-top {{
    display: flex;
    align-items: center;
    gap: 0.65rem;
    flex-wrap: wrap;
  }}
  #manual-filter {{
    flex: 1 1 240px;
    min-height: 38px;
    padding: 0.42rem 0.7rem;
    font-size: 0.92rem;
    color: var(--ink);
    background: var(--card);
    border: 1px solid var(--line-strong);
    border-radius: 7px;
  }}
  #manual-filter:focus {{
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14);
  }}
  .filter-count {{
    font-size: 0.82rem;
    color: var(--muted);
    white-space: nowrap;
  }}
  .cat-pills {{
    display: flex;
    gap: 0.35rem;
    flex-wrap: wrap;
    margin-top: 0.6rem;
  }}
  .cat-pill {{
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 0.26rem 0.62rem;
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--ink);
    cursor: pointer;
    min-height: 32px;
  }}
  .cat-pill:hover {{
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-soft);
  }}
  .cat-pill.active {{
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }}
  .empty-filter {{
    font-size: 0.88rem;
    color: var(--muted);
  }}
  .empty-filter[hidden], .filter-inside[hidden] {{ display: none; }}
  .filter-inside {{ margin: 0 0 0.7rem; font-size: 0.9rem; color: var(--muted); }}
  .filter-inside a {{
    display: inline-block;
    padding: 0.35rem 0;
    color: var(--accent);
    font-weight: 700;
  }}
  .link-btn {{
    background: none;
    border: 0;
    padding: 0;
    color: var(--accent);
    font-weight: 600;
    font-size: inherit;
    cursor: pointer;
    text-decoration: underline;
  }}
  .list-panel {{ padding: 0.9rem 1.1rem 0.35rem; }}
  .list-panel[hidden] {{ display: none; }}
  .tbl-hdr {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 0.35rem 0.75rem;
    padding-bottom: 0.6rem;
    border-bottom: 1px solid var(--line);
  }}
  .tbl-hdr h2 {{ margin: 0; font-size: 1rem; font-weight: 700; color: var(--ink); }}
  .tbl-sub {{ font-size: 0.8rem; color: var(--muted); }}
  .tbl-sub a {{ color: var(--accent); font-weight: 600; text-decoration: none; }}
  .tbl-sub a:hover {{ text-decoration: underline; }}
  .doc-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem 1rem;
    padding: 0.65rem 0;
    border-bottom: 1px solid var(--line);
  }}
  .doc-row[hidden] {{ display: none; }}
  .doc-row:last-child {{ border-bottom: 0; }}
  .doc-main {{ min-width: 0; flex: 1 1 auto; }}
  .doc-title {{
    color: var(--ink);
    font-weight: 600;
    font-size: 0.92rem;
    text-decoration: none;
    line-height: 1.3;
  }}
  .doc-title:hover {{ color: var(--accent); text-decoration: underline; }}
  .doc-id {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.73rem;
    color: var(--muted);
    margin-top: 0.12rem;
    overflow-wrap: anywhere;
  }}
  .doc-meta {{
    display: flex;
    align-items: center;
    gap: 0.5rem;
    flex-shrink: 0;
  }}
  .doc-len {{
    font-size: 0.8rem;
    color: var(--muted);
    min-width: 64px;
    text-align: right;
    white-space: nowrap;
  }}
  .doc-acts {{
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    white-space: nowrap;
  }}
  .row-read, .row-pdf {{
    display: inline-block;
    padding: 0.22rem 0.55rem;
    border-radius: 6px;
    font-size: 0.78rem;
    font-weight: 600;
    text-decoration: none;
  }}
  .row-read {{
    background: var(--accent-soft);
    color: var(--accent);
  }}
  .row-read:hover {{ background: var(--accent); color: #ffffff; }}
  .row-pdf {{
    color: var(--muted);
    border: 1px solid var(--line);
  }}
  .row-pdf:hover {{ border-color: var(--accent); color: var(--accent); }}
  details.cli-tip {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.7rem 1rem;
    font-size: 0.85rem;
    color: var(--muted);
  }}
  details.cli-tip summary {{
    cursor: pointer;
    font-weight: 600;
    color: var(--ink);
  }}
  details.cli-tip p {{ margin: 0.45rem 0 0; }}
  details.cli-tip a {{ color: var(--accent); font-weight: 600; text-decoration: none; }}
  details.cli-tip a:hover {{ text-decoration: underline; }}
  @media (max-width: 640px) {{
    .list-panel {{ padding: 0.8rem 0.85rem 0.3rem; }}
    .doc-row {{ flex-direction: column; align-items: flex-start; gap: 0.45rem; }}
    .doc-meta {{ width: 100%; flex-wrap: wrap; justify-content: space-between; }}
    .doc-len {{ min-width: 0; text-align: left; }}
    /* Thumb-sized on phones: Read / PDF were 25-28px tall. They may wrap to a second
       line instead of squeezing into one. */
    .doc-acts {{ flex-wrap: wrap; white-space: normal; gap: 0.4rem; }}
    .row-read, .row-pdf {{
      display: inline-flex;
      align-items: center;
      min-height: 40px;
      padding: 0 0.85rem;
      font-size: 0.85rem;
    }}
    .cat-pill {{ min-height: 40px; }}
  }}
  </style>
</head>
<body>
<div class="wrap">
  {site_hdr}
  {filter_bar}
  {"".join(sections_html)}
  <details class="cli-tip">
    <summary>Adding manuals from the command line</summary>
    <p>
      Upload directly in the browser on <a href="/emergency/upload">Add Manuals</a>, drop files
      into <code>$CORPUS_ROOT/pdfs/local_custom_pdfs/</code>, or run
      <code>./stormlamp add-doc &lt;url-or-file&gt;</code>.
    </p>
  </details>
</div>
<script>
(function() {{
  const inp = document.getElementById('manual-filter');
  const countEl = document.getElementById('filter-count');
  const insideEl = document.getElementById('filter-search-inside');
  const insideLink = document.getElementById('filter-search-link');
  let lastShown = -1;
  const emptyEl = document.getElementById('filter-empty');
  const resetBtn = document.getElementById('filter-reset');
  const pills = Array.from(document.querySelectorAll('[data-cat-filter]'));
  const sections = Array.from(document.querySelectorAll('section[data-section]'));

  let activeCat = 'all';

  function getRows() {{
    return Array.from(document.querySelectorAll('.doc-row'));
  }}

  function applyFilter() {{
    const allRows = getRows();
    const total = allRows.length;
    const terms = inp ? inp.value.trim().toLowerCase().split(/\\s+/).filter(Boolean) : [];
    let shown = 0;
    for (const sec of sections) {{
      const secRows = Array.from(sec.querySelectorAll('.doc-row'));
      let secShown = 0;
      for (const row of secRows) {{
        const cat = row.getAttribute('data-cat') || '';
        const blob = row.getAttribute('data-search') || '';
        const catOk = activeCat === 'all' || cat === activeCat;
        const txtOk = terms.every((t) => blob.includes(t));
        const vis = catOk && txtOk;
        row.hidden = !vis;
        if (vis) {{ secShown += 1; shown += 1; }}
      }}
      sec.hidden = secShown === 0;
      const cntNode = sec.querySelector('.sec-cnt');
      if (cntNode) cntNode.textContent = String(secShown);
    }}
    if (countEl) countEl.textContent = 'Showing ' + shown + ' of ' + total;
    if (emptyEl) emptyEl.hidden = shown > 0 || total === 0;
    // Offer the search inside the manuals for whatever is typed.
    const typed = inp ? inp.value.trim() : '';
    if (insideEl && insideLink) {{
      insideEl.hidden = !typed;
      insideLink.href = '/emergency/search?q=' + encodeURIComponent(typed);
      insideLink.textContent = 'Search inside all manuals for \u201c' + typed + '\u201d';
    }}
    lastShown = shown;
  }}

  if (inp) {{
    inp.addEventListener('input', applyFilter);
    // Enter on a title filter that matches nothing means "search for it".
    inp.addEventListener('keydown', (ev) => {{
      if (ev.key === 'Enter' && inp.value.trim() && lastShown === 0 && insideLink) {{
        window.location.href = insideLink.href;
      }}
    }});
    for (const pill of pills) {{
      pill.addEventListener('click', () => {{
        activeCat = pill.getAttribute('data-cat-filter') || 'all';
        for (const p of pills) p.classList.toggle('active', p === pill);
        applyFilter();
      }});
    }}
    if (resetBtn) {{
      resetBtn.addEventListener('click', () => {{
        inp.value = '';
        activeCat = 'all';
        for (const p of pills) {{
          p.classList.toggle('active', p.getAttribute('data-cat-filter') === 'all');
        }}
        applyFilter();
        inp.focus();
      }});
    }}
  }}
}})();
</script>
</body>
</html>"""
        return _html_response_with_csp(body)

    @app.get("/emergency/binder", response_class=HTMLResponse, include_in_schema=False)
    def emergency_printable_binder(
        request: Request,
        preset: str = Query(default="", max_length=32),
        layout: str = Query(default="full", max_length=16),
    ) -> HTMLResponse:
        live_modules, live_cards = load_binder_modules_and_cards(
            cfg.binder_dir, custom_binder_dir=custom_binder_dir
        )
        html_doc = render_interactive_binder_html(
            live_modules,
            live_cards,
            preset=preset,
            layout=layout,
            standalone=False,
            show_ai_chat=_has_ai_chat_route(request),
        )
        return _html_response_with_csp(html_doc)

    @app.get("/emergency/calc", response_class=HTMLResponse, include_in_schema=False)
    def emergency_calculators_portal(request: Request) -> HTMLResponse:
        try:
            indexed_ids = {
                str(d["doc_id"]) for d in searcher.list_documents() if d.get("doc_id")
            }
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "Rendering /emergency/calc with fallback search links (catalog unavailable): %s",
                exc,
            )
            indexed_ids = set()
        html_doc = render_calculators_page(
            indexed_doc_ids=indexed_ids,
            show_ai_chat=_has_ai_chat_route(request),
        )
        return _html_response_with_csp(html_doc)

    def _load_plan_content() -> dict[str, Any]:
        # Read on each request, like the print cards, so an edit shows without a restart.
        try:
            return load_plans(cfg.plans_path)
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    f"The plan pages need {cfg.plans_path}, and it is missing. Restore "
                    "plans/plans.toml from the repository, or set STORMLAMP_PLANS to its path."
                ),
            ) from exc

    @app.get("/emergency/plan", response_class=HTMLResponse, include_in_schema=False)
    def emergency_plan_home(request: Request) -> HTMLResponse:
        html_doc = render_home_page(
            _load_plan_content(),
            app_plan_site(show_ai_chat=_has_ai_chat_route(request)),
            page_title="Plan | Stormlamp",
            header_title="Plan",
            header_subtitle="Answer five questions, then make a plan to stay and a plan to leave.",
        )
        return _html_response_with_csp(html_doc)

    @app.get("/emergency/stay", response_class=HTMLResponse, include_in_schema=False)
    def emergency_stay_plan(request: Request) -> HTMLResponse:
        html_doc = render_stay_page(
            _load_plan_content(), app_plan_site(show_ai_chat=_has_ai_chat_route(request))
        )
        return _html_response_with_csp(html_doc)

    @app.get("/emergency/leave", response_class=HTMLResponse, include_in_schema=False)
    def emergency_leave_plan(request: Request) -> HTMLResponse:
        html_doc = render_leave_page(
            _load_plan_content(), app_plan_site(show_ai_chat=_has_ai_chat_route(request))
        )
        return _html_response_with_csp(html_doc)

    @app.get("/emergency/gear", response_class=HTMLResponse, include_in_schema=False)
    def emergency_gear_guide(request: Request) -> HTMLResponse:
        try:
            items = load_gear_items(cfg.gear_path)
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    f"The Gear page needs {cfg.gear_path}, and it is missing. Restore "
                    "gear/gear.toml from the repository, or set STORMLAMP_GEAR to its path."
                ),
            ) from exc
        html_doc = render_gear_page(items, app_plan_site(show_ai_chat=_has_ai_chat_route(request)))
        return _html_response_with_csp(html_doc)

    @app.get("/emergency/prep", response_class=HTMLResponse, include_in_schema=False)
    def emergency_prep_planner_portal(request: Request) -> HTMLResponse:
        try:
            indexed_doc_pages: dict[str, int] = {}
            for d in searcher.list_documents():
                did_raw = d.get("doc_id")
                if not did_raw:
                    continue
                pc_raw = d.get("page_count")
                indexed_doc_pages[str(did_raw)] = pc_raw if isinstance(pc_raw, int) else 0
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "Rendering /emergency/prep with fallback search links (catalog unavailable): %s",
                exc,
            )
            indexed_doc_pages = {}
        html_doc = render_prep_planner_page(
            indexed_doc_ids=set(indexed_doc_pages),
            indexed_doc_pages=indexed_doc_pages,
            show_ai_chat=_has_ai_chat_route(request),
            plans_path=cfg.plans_path,
            gear_path=cfg.gear_path,
        )
        return _html_response_with_csp(html_doc)

    @app.get("/kiwix", response_class=HTMLResponse, include_in_schema=False)
    def kiwix_root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/kiwix/", status_code=307)

    @app.get("/kiwix/", response_class=HTMLResponse, include_in_schema=False)
    def kiwix_encyclopedia_portal(
        request: Request,
        q: str = Query(default="", max_length=300),
        zim: str = Query(default="", max_length=180),
        open_target: str = Query(default="", alias="open", max_length=1024),
    ) -> HTMLResponse:
        show_chat = _has_ai_chat_route(request)
        safe_open = _sanitize_kiwix_open_path(open_target)
        if safe_open:
            frame_doc = _render_encyclopedia_frame_html(
                open_url=safe_open,
                back_query=q,
                back_zim=zim,
                show_ai_chat=show_chat,
                from_viewer_hash=False,
            )
            return _html_response_with_csp(frame_doc, allow_same_origin_frame=True)

        archives = zim_mgr.list_archives()
        known_ids = {a.zim_id for a in archives}
        clean_zim = zim.strip() if zim.strip() in known_ids else ""
        clean_q = q.strip()
        hits = (
            zim_mgr.search_all(clean_q, limit=18, zim_id=clean_zim or None)
            if clean_q and archives
            else []
        )
        dir_doc = _render_encyclopedia_directory_html(
            archives=archives,
            query=clean_q,
            selected_zim=clean_zim,
            hits=hits,
            show_ai_chat=show_chat,
        )
        return _html_response_with_csp(dir_doc)

    @app.get("/kiwix/viewer", response_class=HTMLResponse, include_in_schema=False)
    def kiwix_viewer_frame(request: Request) -> HTMLResponse:
        frame_doc = _render_encyclopedia_frame_html(
            open_url="about:blank",
            back_query="",
            back_zim="",
            show_ai_chat=_has_ai_chat_route(request),
            from_viewer_hash=True,
        )
        return _html_response_with_csp(frame_doc, allow_same_origin_frame=True)

    def _reader_not_found_page(
        request: Request,
        *,
        doc_id: str,
        page_num: int,
        doc_meta: dict[str, Any] | None,
    ) -> HTMLResponse:
        """404 for a reader link, as a page with navigation instead of a raw JSON error."""
        if doc_meta is None:
            heading = "This manual is not in your library"
            detail = (
                "The link points to a manual that has been removed or renamed. "
                "Your other manuals are unchanged."
            )
            actions = (
                '<a class="btn primary" href="/emergency/manuals">All Manuals</a>'
                '<a class="btn" href="/emergency">Search the Library</a>'
            )
        else:
            q_doc = urllib.parse.quote(doc_id)
            total = max(1, int(str(doc_meta["page_count"])))
            title = html.escape(str(doc_meta.get("title") or doc_id))
            heading = f"Page {page_num} is not in this manual"
            detail = f"{title} has {total} page{'s' if total != 1 else ''}."
            actions = (
                f'<a class="btn primary" href="/emergency/reader/{q_doc}/{total}">'
                f"Open Last Page ({total})</a>"
                f'<a class="btn" href="/emergency/reader/{q_doc}/1">Open Page 1</a>'
                '<a class="btn" href="/emergency/manuals">All Manuals</a>'
            )
        site_hdr = render_site_header(
            title="Page Not Found",
            subtitle="That link does not match anything in your offline library.",
            active="manuals",
            show_ai_chat=_has_ai_chat_route(request),
        )
        body = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Page Not Found</title>
  <style>
{BASE_THEME_CSS}
  .missing-panel {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 1rem 1.1rem;
  }}
  .missing-panel h2 {{ margin: 0 0 0.4rem; font-size: 1.1rem; }}
  .missing-panel p {{ margin: 0 0 0.85rem; color: var(--muted); }}
  .missing-actions {{ display: flex; flex-wrap: wrap; gap: 0.5rem; }}
  </style>
</head>
<body>
<div class="wrap">
  {site_hdr}
  <div class="missing-panel">
    <h2>{heading}</h2>
    <p>{detail}</p>
    <div class="missing-actions">{actions}</div>
  </div>
</div>
</body>
</html>"""
        response = _html_response_with_csp(body)
        response.status_code = 404
        return response

    @app.get(
        "/emergency/reader/{doc_id}",
        include_in_schema=False,
    )
    def emergency_page_reader_jump(
        request: Request,
        doc_id: str,
        page: int = Query(default=1, ge=1, le=10000),
    ) -> Response:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", doc_id):
            raise HTTPException(status_code=400, detail="Invalid document ID")
        doc_meta = next(
            (d for d in searcher.list_documents() if str(d["doc_id"]) == doc_id),
            None,
        )
        if doc_meta is None:
            return _reader_not_found_page(request, doc_id=doc_id, page_num=page, doc_meta=None)
        total_pages = max(1, int(str(doc_meta["page_count"])))
        target = min(max(1, page), total_pages)
        # Past the end: open the last page and say so, rather than doing nothing.
        asked_suffix = f"?asked={page}" if page > total_pages else ""
        return RedirectResponse(
            url=f"/emergency/reader/{urllib.parse.quote(doc_id)}/{target}{asked_suffix}",
            status_code=303,
        )

    @app.get(
        "/emergency/reader/{doc_id}/{page_num}",
        response_class=HTMLResponse,
        include_in_schema=False,
    )
    def emergency_page_reader(
        request: Request,
        doc_id: str,
        page_num: int,
        asked: int | None = Query(default=None, ge=1, le=10000),
    ) -> HTMLResponse:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", doc_id) or page_num < 1 or page_num > 10000:
            raise HTTPException(status_code=400, detail="Invalid document ID or page number")
        pages = searcher.read_pages(doc_id, page_num, page_num)
        doc_meta = next(
            (d for d in searcher.list_documents() if str(d["doc_id"]) == doc_id),
            None,
        )
        if not pages:
            return _reader_not_found_page(
                request, doc_id=doc_id, page_num=page_num, doc_meta=doc_meta
            )
        rec = pages[0]
        total_pages = max(
            int(str(doc_meta["page_count"])) if doc_meta is not None else page_num,
            page_num,
        )
        q_doc = urllib.parse.quote(doc_id)
        prev_href = f"/emergency/reader/{q_doc}/{page_num - 1}" if page_num > 1 else ""
        next_href = f"/emergency/reader/{q_doc}/{page_num + 1}" if page_num < total_pages else ""
        prev_btn = (
            f'<a id="reader-prev" class="btn" href="{prev_href}">&larr; Prev</a>'
            if prev_href
            else '<span class="btn disabled">&larr; Prev</span>'
        )
        next_btn = (
            f'<a id="reader-next" class="btn primary" href="{next_href}">Next &rarr;</a>'
            if next_href
            else '<span class="btn disabled">Next &rarr;</span>'
        )
        pdf_href = _to_root_relative_emergency_url(rec.pdf_url)
        diagram_href = _to_root_relative_emergency_url(rec.diagram_url)
        # A Markdown or text note has no scanned original: the text on this page is the
        # document. It gets no "Open PDF" button (that linked to a .md file) and no warning
        # to check extracted text against a scan.
        is_pdf_doc = ".pdf" in pdf_href.split("#", 1)[0].lower() if pdf_href else False
        pdf_btn = (
            f'<a class="btn pager-pdf" href="{html.escape(pdf_href)}" target="_blank" '
            f'rel="noopener">Open PDF (p. {page_num})</a>'
            if is_pdf_doc
            else ""
        )
        ask_prompt = urllib.parse.quote(f"Explain {rec.title}, page {page_num}, in plain steps.")
        ask_ai_btn = (
            f'<a class="btn" href="/emergency/chat?q={html.escape(ask_prompt, quote=True)}">'
            "Ask AI</a>"
            if _has_ai_chat_route(request)
            else ""
        )
        check_original_html = (
            '<div class="callout-warn">\n'
            "    <strong>Check the original page:</strong>\n"
            "    Confirm exact dosages, units, and warnings directly on this page.\n"
            "  </div>"
            if is_pdf_doc
            else ""
        )
        jump_form = (
            f'<form class="page-jump" action="/emergency/reader/{q_doc}" method="get">'
            '<label for="jump-page">Go to</label>'
            # No max attribute: a number past the end reaches the server, which opens the last
            # page and explains, instead of the browser refusing the form with no visible reason.
            '<input id="jump-page" name="page" type="number" min="1" '
            f'value="{page_num}" aria-label="Jump to page number">'
            '<button type="submit" class="btn jump-btn">Go</button>'
            "</form>"
            if total_pages > 1
            else ""
        )
        jump_note = (
            f'<p class="jump-note" id="jump-note" role="status">Page {asked} does not exist. '
            f"This manual has {total_pages} pages, so this is the last one.</p>"
            if asked is not None and asked > total_pages and page_num == total_pages
            else ""
        )
        scan_pdf_html = (
            f'<a class="btn scan-pdf" href="{html.escape(pdf_href)}" target="_blank" '
            f'rel="noopener">Open PDF (p. {page_num})</a>'
            if is_pdf_doc
            else ""
        )
        scan_html = (
            '<div class="scan-frame">'
            '<div class="scan-toolbar">'
            '<button type="button" class="btn scan-trim-btn" id="scan-trim-btn" '
            'aria-pressed="false">Trim Margins</button>'
            f"{scan_pdf_html}"
            "</div>"
            '<div class="scan-viewport" id="scan-viewport">'
            f'<a href="{html.escape(diagram_href)}" target="_blank" rel="noopener">'
            f'<img id="scan-img" src="{html.escape(diagram_href)}" '
            f'alt="{html.escape(rec.title)}, page {page_num}">'
            "</a>"
            "</div>"
            "</div>"
            if diagram_href
            else ""
        )
        wrap_cls = "wrap reader-wrap" if diagram_href else "wrap reader-wrap no-scan"
        text_open_attr = " open" if not diagram_href or rec.has_table else ""
        extracted_html = _markdown_snippet_to_safe_html(rec.markdown_text)
        site_hdr = render_site_header(
            title=rec.title,
            subtitle=f"Page {page_num} of {total_pages}",
            active="manuals",
            show_ai_chat=_has_ai_chat_route(request),
        )

        reader_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>{html.escape(rec.title)} — Page {page_num}</title>
  <style>
{BASE_THEME_CSS}
  .reader-panel {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.75rem 1rem;
    margin-bottom: 0.85rem;
  }}
  .reader-bar {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 0.6rem;
  }}
  .reader-meta {{
    font-size: 0.88rem;
    color: var(--muted);
  }}
  .reader-meta strong {{ color: var(--ink); }}
  .reader-meta {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.45rem;
  }}
  .reader-meta .back-btn[hidden] {{ display: none; }}
  .pager {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    align-items: center;
  }}
  .page-jump {{
    display: inline-flex;
    align-items: center;
    gap: 0.32rem;
    font-size: 0.82rem;
    color: var(--muted);
  }}
  .page-jump input {{
    width: 68px;
    min-height: 36px;
    padding: 0.25rem 0.4rem;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    font-size: 0.86rem;
    text-align: center;
    color: var(--ink);
    background: var(--card);
  }}
  .page-jump input:focus {{
    outline: none;
    border-color: var(--accent);
  }}
  .jump-btn {{ padding: 0.35rem 0.6rem; }}
  .jump-note {{
    margin: 0.6rem 0 0;
    padding: 0.45rem 0.65rem;
    border-left: 4px solid var(--accent);
    background: var(--subtle);
    font-size: 0.88rem;
    font-weight: 600;
    color: var(--ink);
  }}
  .doc-search {{
    display: flex;
    gap: 0.45rem;
    flex-wrap: wrap;
    margin-top: 0.65rem;
    padding-top: 0.65rem;
    border-top: 1px solid var(--line);
  }}
  .doc-search input[type=search] {{
    flex: 1 1 220px;
    min-height: 36px;
    padding: 0.35rem 0.65rem;
    font-size: 0.88rem;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    color: var(--ink);
    background: var(--card);
  }}
  .doc-search input[type=search]:focus {{
    outline: none;
    border-color: var(--accent);
  }}
  .scan-frame {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.65rem;
    text-align: center;
    margin-bottom: 0.85rem;
  }}
  .scan-toolbar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    gap: 0.4rem;
    margin-bottom: 0.45rem;
  }}
  .scan-viewport {{
    width: 100%;
    overflow-x: auto;
    overflow-y: hidden;
    -webkit-overflow-scrolling: touch;
    border-radius: 5px;
  }}
  .scan-viewport.trimmed {{
    text-align: left;
  }}
  .scan-frame img {{
    display: block;
    margin: 0 auto;
    max-width: 100%;
    height: auto;
    border-radius: 5px;
    border: 1px solid var(--line);
  }}
  .scan-viewport.trimmed img {{
    margin-left: 0;
    margin-right: 0;
    border-color: transparent;
  }}
  details.extracted {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.8rem 1.05rem;
  }}
  details.extracted summary {{
    cursor: pointer;
    font-weight: 600;
    font-size: 0.9rem;
    color: var(--accent);
  }}
  .md-body {{
    margin-top: 0.65rem;
    font-size: 0.9rem;
    overflow-x: auto;
  }}
  .md-body table {{
    width: 100%;
    border-collapse: collapse;
    margin: 0.6rem 0;
    font-size: 0.86rem;
  }}
  .md-body th, .md-body td {{
    border: 1px solid var(--line);
    padding: 0.38rem 0.55rem;
    text-align: left;
  }}
  .md-body th {{ background: var(--subtle); font-weight: 700; }}
  .scan-pdf {{ display: none; }}
  /* Phones: the page itself comes right after the page controls. The scan used to start
     about 540px down, under the warning, a third row of buttons and the search box. Now the
     order is controls, scan, warning, search inside, extracted text. A page with no scan
     (a note, or a PDF page without an image) shows its text straight after the controls. */
  @media (max-width: 640px) {{
    .reader-wrap {{ display: flex; flex-direction: column; }}
    .reader-panel {{ display: contents; }}
    .reader-bar, .doc-search {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: var(--radius);
      padding: 0.6rem 0.75rem;
      margin: 0 0 0.6rem;
    }}
    .reader-bar {{ order: 1; }}
    .jump-note {{ order: 1; margin: 0 0 0.6rem; }}
    .scan-frame {{ order: 2; margin-bottom: 0.6rem; padding: 0.4rem; }}
    .scan-frame.trimmed {{ padding: 0.35rem 0.15rem; }}
    .callout-warn {{ order: 3; margin-bottom: 0.6rem; }}
    .doc-search {{ order: 4; }}
    details.extracted {{ order: 5; margin-bottom: 0.6rem; }}
    .no-scan .callout-warn {{ order: 2; }}
    .no-scan details.extracted {{ order: 3; }}
    /* The header already says "Page 14 of 47". */
    .reader-pos {{ display: none; }}
    .reader-wrap:not(.no-scan) .pager-pdf {{ display: none; }}
    .scan-toolbar {{ justify-content: space-between; }}
    .scan-pdf {{ display: inline-flex; margin-top: 0; }}
  }}
  </style>
</head>
<body>
<div class="{wrap_cls}">
  {site_hdr}
  {check_original_html}
  <div class="reader-panel">
    <div class="reader-bar">
      <div class="reader-meta">
        <a class="btn back-btn" id="back-to-results" href="/emergency" hidden>&larr; Search results</a>
        <a class="btn back-btn" href="/emergency/manuals">&larr; All Manuals</a>
        <span class="reader-pos">Page <strong>{page_num}</strong> of <strong>{total_pages}</strong></span>
      </div>
      <div class="pager">
        {jump_form}
        {prev_btn}
        {next_btn}
        {pdf_btn}
        {ask_ai_btn}
      </div>
    </div>
    {jump_note}
    <form class="doc-search" action="/emergency/search" method="get">
      <input type="hidden" name="doc" value="{html.escape(doc_id, quote=True)}">
      <input type="hidden" name="p" value="{page_num}">
      <input type="search" name="q" placeholder="Search inside this manual..."
        aria-label="Search inside this manual">
      <button type="submit" class="btn">Search Manual</button>
    </form>
  </div>
  {scan_html}
  <details class="extracted"{text_open_attr}>
    <summary>Extracted text &amp; tables (Page {page_num})</summary>
    <div class="md-body">{extracted_html}</div>
  </details>
</div>
<script>
(function() {{
  // A page opened from search results gets a way back to them, and keeps it while paging
  // through this manual. Kept for this tab only; without it the button stays hidden.
  try {{
    const KEY = 'stormlamp.readerBack';
    const docId = {json.dumps(doc_id)};
    const ref = document.referrer ? new URL(document.referrer) : null;
    if (ref && ref.origin === window.location.origin && ref.pathname === '/emergency/search'
        && ref.searchParams.get('q')) {{
      window.sessionStorage.setItem(KEY, JSON.stringify({{ doc: docId, url: ref.pathname + ref.search }}));
    }}
    const saved = JSON.parse(window.sessionStorage.getItem(KEY) || 'null');
    const back = document.getElementById('back-to-results');
    if (back && saved && saved.doc === docId && typeof saved.url === 'string'
        && saved.url.indexOf('/emergency/search?') === 0) {{
      back.href = saved.url;
      back.hidden = false;
    }}
  }} catch (err) {{ /* private mode or blocked storage: no back button */ }}

  document.addEventListener('keydown', function(e) {{
    if (e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
    const tag = (e.target && e.target.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
    if (e.key === 'ArrowLeft') {{
      const prev = document.getElementById('reader-prev');
      if (prev && prev.href) window.location.href = prev.href;
    }} else if (e.key === 'ArrowRight') {{
      const next = document.getElementById('reader-next');
      if (next && next.href) window.location.href = next.href;
    }}
  }});
{_READER_TRIM_JS}
}})();
</script>
</body>
</html>"""
        return _html_response_with_csp(reader_doc)

    def _is_path_writable(target_path: Path) -> bool:
        cur = target_path
        while not cur.exists():
            if cur == cur.parent:
                return False
            cur = cur.parent
        if not os.access(cur, os.W_OK):
            return False
        if hasattr(os, "statvfs") and hasattr(os, "ST_RDONLY"):
            try:
                if os.statvfs(cur).f_flag & os.ST_RDONLY:
                    return False
            except OSError:
                return False
        return True

    def _is_custom_upload_writable() -> bool:
        return _is_path_writable(cfg.pdfs_dir / "local_custom_pdfs")

    def _is_index_writable() -> bool:
        return (
            _is_path_writable(cfg.index_db_path.parent)
            and _is_path_writable(cfg.pages_dir)
            and _is_path_writable(cfg.tables_dir)
        )

    def _check_upload_auth(request: Request) -> JSONResponse | None:
        if request.headers.get("sec-fetch-site", "").strip().lower() == "cross-site":
            return JSONResponse(
                status_code=403,
                content={"detail": "Cross-site upload request blocked"},
            )
        if request.headers.get("x-stormlamp-upload", "").strip() != "1":
            return JSONResponse(
                status_code=403,
                content={"detail": "Missing X-Stormlamp-Upload header"},
            )
        if cfg.upload_api_key:
            auth_hdr = request.headers.get("authorization") or ""
            scheme, _, bearer_tok = auth_hdr.partition(" ")
            candidate_tok = (
                bearer_tok.strip()
                if scheme.lower() == "bearer" and bearer_tok.strip()
                else (
                    (request.headers.get("x-upload-key") or "").strip()
                    or (request.headers.get("x-stormlamp-admin-key") or "").strip()
                )
            )
            matches_upload = bool(
                candidate_tok and hmac.compare_digest(candidate_tok, cfg.upload_api_key)
            )
            matches_admin = bool(
                candidate_tok
                and cfg.admin_passcode
                and hmac.compare_digest(candidate_tok, cfg.admin_passcode)
            )
            if not (matches_upload or matches_admin):
                return JSONResponse(
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                    content={"detail": "Valid UPLOAD_API_KEY passcode required"},
                )
        return None

    def _update_index_job(job_id: str, **updates: Any) -> None:
        with index_jobs_lock:
            job = index_jobs.get(job_id)
            if job is not None:
                job.update(updates)
                job["updated_at"] = time.time()

    def _prune_old_jobs() -> None:
        with index_jobs_lock:
            if len(index_jobs) <= 200:
                return
            ordered = sorted(index_jobs.items(), key=lambda kv: float(kv[1].get("created_at", 0.0)))
            for jid, job in ordered:
                if len(index_jobs) <= 150:
                    break
                if job.get("status") in {"ready", "error"}:
                    index_jobs.pop(jid, None)

    def _run_background_index_job(
        job_id: str,
        saved_path: Path,
        *,
        title_override: str = "",
    ) -> None:
        _update_index_job(
            job_id,
            status="indexing",
            stage="Starting indexing...",
            progress_pct=20,
        )

        def _on_progress(stage_text: str, pct: int) -> None:
            _update_index_job(
                job_id,
                status="indexing",
                stage=stage_text,
                progress_pct=max(10, min(95, pct)),
            )

        try:
            res, final_title = ingest_custom_file(
                cfg.corpus_root,
                saved_path,
                embedder=emb,
                parser_backend="poppler-xml",
                dpi=cfg.pdf_render_dpi,
                title_override=title_override,
                progress_cb=_on_progress,
            )
            unit = "section" if res.kind == "markdown" else "page"
            if res.pages_indexed != 1:
                unit += "s"
            if res.kind == "pdf" and res.pages_indexed > 0 and res.chunks_indexed == 0:
                stage_done = (
                    f"Ready — {res.pages_indexed} {unit} rendered "
                    "(scanned image PDF; browse in reader)"
                )
            else:
                if res.kind == "markdown":
                    stage_done = f"Ready — {res.pages_indexed} {unit} indexed"
                else:
                    chunk_word = "section" if res.chunks_indexed == 1 else "sections"
                    stage_done = (
                        f"Ready — {res.pages_indexed} {unit}, "
                        f"{res.chunks_indexed} searchable {chunk_word}"
                    )
            doc_q = urllib.parse.quote(res.doc_id)
            _update_index_job(
                job_id,
                status="ready",
                doc_id=res.doc_id,
                title=final_title,
                pages_indexed=res.pages_indexed,
                chunks_indexed=res.chunks_indexed,
                progress_pct=100,
                stage=stage_done,
                reader_url=f"/emergency/reader/{doc_q}/1",
                search_url=f"/emergency/search?doc={doc_q}",
                error="",
            )
        except Exception as exc:
            logging.getLogger(__name__).exception("Background manual indexing failed for %s", saved_path)
            _update_index_job(
                job_id,
                status="error",
                stage="Indexing failed",
                progress_pct=100,
                error=str(exc),
            )
        finally:
            _prune_old_jobs()

    def _run_background_url_import_job(
        job_id: str,
        raw_url: str,
        target_filename: str,
        title_override: str,
    ) -> None:
        def _on_dl(got: int, total: int) -> None:
            mb_got = got / (1024 * 1024)
            if total > 0:
                mb_tot = total / (1024 * 1024)
                pct = int(5 + min(1.0, got / total) * 25)
                stage = f"Downloading {target_filename} ({mb_got:.1f} / {mb_tot:.1f} MB)..."
            else:
                pct = 15
                stage = f"Downloading {target_filename} ({mb_got:.1f} MB)..."
            _update_index_job(
                job_id,
                status="downloading",
                stage=stage,
                progress_pct=max(5, min(30, pct)),
            )

        _update_index_job(
            job_id,
            status="downloading",
            stage=f"Downloading {target_filename}...",
            progress_pct=5,
        )
        try:
            saved_info = save_document_to_custom_library(
                cfg.corpus_root,
                filename=target_filename,
                source_url=raw_url,
                http_client=pack_http_client,
                progress_cb=_on_dl,
            )
        except Exception as exc:
            logging.getLogger(__name__).warning("Custom manual URL import failed for %s: %s", raw_url, exc)
            _update_index_job(
                job_id,
                status="error",
                stage="Download failed",
                progress_pct=100,
                error=str(exc),
            )
            _prune_old_jobs()
            return

        saved_path = cfg.pdfs_dir / "local_custom_pdfs" / str(saved_info["filename"])
        _update_index_job(
            job_id,
            filename=str(saved_info["filename"]),
            doc_id=custom_doc_id_for_path(saved_path),
        )
        if _is_index_writable():
            _run_background_index_job(job_id, saved_path, title_override=title_override)
        else:
            _update_index_job(
                job_id,
                status="ready",
                progress_pct=100,
                stage="Saved to local_custom_pdfs. Run './stormlamp ingest' on the host to index pages.",
                error="",
            )
            _prune_old_jobs()

    def _list_custom_manuals_payload() -> list[dict[str, Any]]:
        docs = searcher.list_documents()
        items: list[dict[str, Any]] = []
        for d in docs:
            if d.get("pack_id") != "local_custom_pdfs":
                continue
            did = str(d["doc_id"])
            did_q = urllib.parse.quote(did)
            items.append(
                {
                    "doc_id": did,
                    "title": str(d["title"]),
                    "page_count": int(str(d["page_count"])),
                    "parser_backend": str(d["parser_backend"]),
                    "url": str(d.get("url") or ""),
                    "reader_url": f"/emergency/reader/{did_q}/1",
                    "search_url": f"/emergency/search?doc={did_q}",
                    "indexed_at": str(d.get("indexed_at") or ""),
                }
            )
        return items

    @app.get("/emergency/upload", response_class=HTMLResponse, include_in_schema=False)
    def emergency_upload_page(request: Request) -> HTMLResponse:
        can_upload = _is_custom_upload_writable()
        can_index = _is_index_writable()
        show_ai = _has_ai_chat_route(request)
        if not can_upload:
            ro_hdr = render_site_header(
                title="Add Household Manuals (Read-Only Mode)",
                subtitle="Browser uploads are turned off while the library is mounted read-only.",
                active="upload",
                show_ai_chat=show_ai,
            )
            ro_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Add Manuals (Read-Only Mode)</title>
  <style>
{BASE_THEME_CSS}
  .cli-lines {{
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    margin-top: 0.5rem;
  }}
  </style>
</head>
<body>
<div class="wrap">
  {ro_hdr}
  <div class="callout-warn">
    <strong>Browser uploads are disabled in Read-Only Mode.</strong><br>
    This library is mounted read-only for extra protection.
  </div>
  <section class="panel">
    <strong>Add manuals from the host command line instead:</strong>
    <div class="cli-lines">
      <div><code>./stormlamp add-doc ./inverter-manual.pdf</code></div>
      <div><code>./stormlamp ingest</code></div>
    </div>
  </section>
</div>
</body>
</html>"""
            return _html_response_with_csp(ro_html)

        needs_key = bool(cfg.upload_api_key)
        key_input_html = (
            '<div class="key-field">'
            '<label for="api-key">Upload Passcode</label>'
            '<input id="api-key" type="password" placeholder="Enter your upload passcode">'
            "</div>"
            if needs_key
            else ""
        )
        ro_index_note = (
            ""
            if can_index
            else (
                '<div class="callout-warn">'
                "<strong>Index folder is mounted read-only:</strong> uploaded files will be saved, "
                "but you will need to run <code>./stormlamp ingest</code> on the host to index them."
                "</div>"
            )
        )
        intro_text = (
            "Drop or choose PDF, Markdown, or text files (up to 150 MB). "
            "Files stay on this device and become searchable offline automatically."
            if can_index
            else (
                "Accepted formats: PDF, Markdown, or text files (up to 150 MB). "
                "Files stay private on this device."
            )
        )
        up_hdr = render_site_header(
            title="Add Household & Equipment Manuals",
            subtitle=(
                "Add generator, inverter, water filter, radio, "
                "or local guides to your offline library."
            ),
            active="upload",
            right_html='<a class="btn" href="/emergency/manuals">Browse Manuals</a>',
            show_ai_chat=show_ai,
        )
        upload_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Add Household &amp; Equipment Manuals</title>
  <style>
{BASE_THEME_CSS}
  .intro {{
    margin: 0 0 0.9rem 0;
    font-size: 0.9rem;
    color: var(--muted);
  }}
  .key-field {{
    margin-bottom: 0.9rem;
  }}
  .key-field label {{
    display: block;
    font-size: 0.85rem;
    font-weight: 600;
    color: var(--ink);
    margin-bottom: 0.3rem;
  }}
  .key-field input {{
    width: 100%;
    max-width: 420px;
    min-height: 40px;
    padding: 0.45rem 0.65rem;
    font-size: 0.92rem;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    background: var(--card);
    color: var(--ink);
  }}
  .key-field input:focus {{
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14);
  }}
  .dropzone {{
    border: 2px dashed var(--line-strong);
    border-radius: var(--radius);
    padding: 2rem 1.2rem;
    text-align: center;
    background: var(--subtle);
    cursor: pointer;
    transition: border-color 0.12s, background 0.12s;
  }}
  .dropzone:hover, .dropzone.drag {{
    background: var(--accent-soft);
    border-color: var(--accent);
  }}
  .dz-title {{
    display: block;
    font-size: 0.98rem;
    font-weight: 700;
    color: var(--ink);
    margin-bottom: 0.25rem;
  }}
  .dz-sub {{
    font-size: 0.85rem;
    color: var(--muted);
  }}
  .dz-sub a {{
    color: var(--accent);
    font-weight: 600;
    text-decoration: none;
  }}
  .dz-sub a:hover {{ text-decoration: underline; }}
  .url-fetch-form {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    align-items: center;
    margin-top: 0.75rem;
    padding-top: 0.75rem;
    border-top: 1px solid var(--line);
  }}
  .url-fetch-form input[type="url"] {{
    flex: 2 1 260px;
    min-width: 0;
    min-height: 40px;
    padding: 0.42rem 0.65rem;
    font-size: 0.88rem;
    font-family: inherit;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    background: var(--card);
    color: var(--ink);
  }}
  .url-fetch-form input[type="text"] {{
    flex: 1 1 150px;
    min-width: 0;
    min-height: 40px;
    padding: 0.42rem 0.65rem;
    font-size: 0.88rem;
    font-family: inherit;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    background: var(--card);
    color: var(--ink);
  }}
  .url-fetch-form input:focus, .rename-inp:focus {{
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14);
  }}
  .rename-bar {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
    align-items: center;
    margin-bottom: 0.15rem;
  }}
  .rename-inp {{
    flex: 1 1 200px;
    min-width: 0;
    max-width: 380px;
    min-height: 34px;
    padding: 0.3rem 0.55rem;
    font-size: 0.88rem;
    font-family: inherit;
    border: 1px solid var(--line-strong);
    border-radius: 6px;
    background: var(--card);
    color: var(--ink);
  }}
  #status-list {{ margin-top: 0.85rem; }}
  .status-item {{
    border: 1px solid var(--line);
    border-left: 3px solid var(--accent);
    border-radius: 7px;
    padding: 0.7rem 0.85rem;
    margin-top: 0.55rem;
    background: var(--card);
    font-size: 0.88rem;
  }}
  .status-item.ok {{ border-left-color: var(--ok); }}
  .status-item.err {{ border-left-color: var(--danger-line); color: var(--danger-ink); }}
  .job-top {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 0.5rem;
    flex-wrap: wrap;
  }}
  .job-name {{ font-weight: 700; color: var(--ink); overflow-wrap: anywhere; }}
  .job-badge {{
    font-size: 0.74rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--accent);
  }}
  .status-item.ok .job-badge {{ color: var(--ok); }}
  .status-item.err .job-badge {{ color: var(--danger-ink); }}
  .job-stage {{
    margin-top: 0.22rem;
    font-size: 0.83rem;
    color: var(--muted);
  }}
  .status-item.err .job-stage {{ color: var(--danger-ink); }}
  .job-bar {{
    height: 5px;
    margin-top: 0.45rem;
    background: var(--subtle);
    border-radius: 99px;
    overflow: hidden;
  }}
  .job-bar-fill {{
    height: 100%;
    background: var(--accent);
    width: 10%;
    transition: width 0.25s ease;
  }}
  .status-item.ok .job-bar-fill {{ background: var(--ok); }}
  .status-item.err .job-bar-fill {{ background: var(--danger-line); }}
  .job-actions {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin-top: 0.6rem;
  }}
  .job-act {{
    display: inline-block;
    padding: 0.3rem 0.7rem;
    border-radius: 6px;
    font-size: 0.8rem;
    font-weight: 600;
    text-decoration: none;
    border: 1px solid var(--line-strong);
    color: var(--ink);
    background: var(--card);
  }}
  .job-act:hover {{ border-color: var(--accent); color: var(--accent); }}
  .job-act.primary {{
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }}
  .job-act.primary:hover {{ opacity: 0.92; color: #ffffff; }}
  .custom-panel-hdr {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 0.4rem;
    padding-bottom: 0.55rem;
    border-bottom: 1px solid var(--line);
    margin-bottom: 0.35rem;
  }}
  .custom-panel-hdr h2 {{ margin: 0; font-size: 1rem; font-weight: 700; color: var(--ink); }}
  .custom-empty {{
    font-size: 0.86rem;
    color: var(--muted);
    margin: 0.5rem 0 0.15rem;
  }}
  .custom-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem 0.9rem;
    padding: 0.6rem 0;
    border-bottom: 1px solid var(--line);
  }}
  .custom-row:last-child {{ border-bottom: 0; }}
  .custom-main {{ min-width: 0; flex: 1 1 auto; }}
  .custom-title {{
    color: var(--ink);
    font-weight: 600;
    font-size: 0.9rem;
    text-decoration: none;
  }}
  .custom-title:hover {{ color: var(--accent); text-decoration: underline; }}
  .custom-meta {{
    font-size: 0.78rem;
    color: var(--muted);
    margin-top: 0.1rem;
  }}
  .custom-acts {{
    display: inline-flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.35rem;
    flex-shrink: 0;
  }}
  .c-btn, .c-del, .c-confirm, .c-cancel {{
    display: inline-block;
    padding: 0.24rem 0.58rem;
    border-radius: 6px;
    font-size: 0.78rem;
    font-weight: 600;
    text-decoration: none;
    cursor: pointer;
    font-family: inherit;
    line-height: 1.3;
  }}
  .c-btn {{
    background: var(--accent-soft);
    color: var(--accent);
    border: 1px solid transparent;
  }}
  .c-btn:hover {{ background: var(--accent); color: #ffffff; }}
  .c-btn.sec {{
    background: transparent;
    color: var(--muted);
    border: 1px solid var(--line);
  }}
  .c-btn.sec:hover {{ border-color: var(--accent); color: var(--accent); }}
  .c-del {{
    background: transparent;
    color: var(--danger-ink);
    border: 1px solid var(--line);
  }}
  .c-del:hover {{ background: var(--danger-bg); border-color: var(--danger-line); }}
  .c-confirm {{
    background: var(--danger-line);
    color: #ffffff;
    border: 1px solid var(--danger-line);
  }}
  .c-cancel {{
    background: var(--subtle);
    color: var(--ink);
    border: 1px solid var(--line-strong);
  }}
  details.cli-tip {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.75rem 1rem;
    font-size: 0.85rem;
    color: var(--muted);
  }}
  details.cli-tip summary {{
    cursor: pointer;
    font-weight: 600;
    color: var(--ink);
  }}
  .cli-lines {{
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    margin-top: 0.5rem;
  }}
  @media (max-width: 640px) {{
    .custom-row {{ flex-direction: column; align-items: flex-start; }}
    /* Thumb-sized on phones: Read / Search / Remove and the remove confirmation were
       25-26px tall, up to five in one row. They may wrap to a second line. */
    .custom-acts, .job-actions {{ flex-wrap: wrap; white-space: normal; gap: 0.4rem; }}
    .c-btn, .c-del, .c-confirm, .c-cancel, .job-act {{
      display: inline-flex;
      align-items: center;
      min-height: 40px;
      padding: 0 0.85rem;
      font-size: 0.85rem;
    }}
    .c-del[hidden] {{ display: none; }}
    .c-btn[hidden] {{ display: none; }}
    .url-fetch-form input[type="url"],
    .url-fetch-form input[type="text"],
    .url-fetch-form button {{
      flex: 1 1 100%;
      width: 100%;
    }}
  }}
  </style>
</head>
<body>
<div class="wrap" data-can-index="{1 if can_index else 0}">
  {up_hdr}
  {ro_index_note}
  <section class="panel">
    <p class="intro">{intro_text}</p>
    {key_input_html}
    <div id="dropzone" class="dropzone" tabindex="0">
      <span class="dz-title">Drop PDF or Markdown manuals here</span>
      <span class="dz-sub">or click to choose files from your computer or phone</span>
      <input id="file-input" type="file" accept=".pdf,.md,.txt" multiple style="display:none">
    </div>
    <form id="url-form" class="url-fetch-form">
      <input id="url-input" type="url" required
        placeholder="Or paste a direct .pdf or .md URL (manufacturer manual, city plan...)"
        aria-label="Direct PDF or Markdown URL">
      <input id="url-title-input" type="text" maxlength="160"
        placeholder="Title (optional)"
        aria-label="Optional manual title">
      <button id="url-submit-btn" type="submit" class="btn">Fetch URL</button>
    </form>
    <div id="status-list" aria-live="polite"></div>
  </section>
  <section class="panel" id="custom-manuals-panel">
    <div class="custom-panel-hdr">
      <h2>Your Uploaded Manuals (<span id="custom-count">0</span>)</h2>
      <span class="dz-sub">
        Built-in manuals stay protected on <a href="/emergency/manuals">Manuals</a>
      </span>
    </div>
    <div id="custom-list"><p class="custom-empty">Loading uploaded manuals...</p></div>
  </section>
  <details class="cli-tip">
    <summary>Prefer adding manuals from the command line?</summary>
    <div class="cli-lines">
      <div><code>./stormlamp add-doc ./inverter-manual.pdf</code></div>
      <div><code>./stormlamp add-doc https://example.com/service-manual.pdf</code></div>
    </div>
  </details>
</div>
<script>
(function() {{
  const wrap = document.querySelector('.wrap');
  const canIndex = wrap && wrap.getAttribute('data-can-index') === '1';
  const dz = document.getElementById('dropzone');
  const fi = document.getElementById('file-input');
  const urlForm = document.getElementById('url-form');
  const urlInput = document.getElementById('url-input');
  const urlTitleInput = document.getElementById('url-title-input');
  const urlSubmitBtn = document.getElementById('url-submit-btn');
  const list = document.getElementById('status-list');
  const keyInput = document.getElementById('api-key');
  const customList = document.getElementById('custom-list');
  const customCount = document.getElementById('custom-count');
  const jobCards = new Map();

  if (keyInput) {{
    const saved = sessionStorage.getItem('stormlamp_upload_key') || '';
    if (saved) keyInput.value = saved;
    keyInput.addEventListener('input', () => {{
      sessionStorage.setItem('stormlamp_upload_key', keyInput.value.trim());
    }});
  }}

  function authHeaders(extra) {{
    const headers = Object.assign({{ 'X-Stormlamp-Upload': '1' }}, extra || {{}});
    const tok = keyInput
      ? keyInput.value.trim()
      : (sessionStorage.getItem('stormlamp_upload_key') || '').trim();
    if (tok) headers['Authorization'] = 'Bearer ' + tok;
    return headers;
  }}

  function createJobCard(name, initialStage) {{
    const card = document.createElement('div');
    card.className = 'status-item';
    const top = document.createElement('div');
    top.className = 'job-top';
    const nameEl = document.createElement('span');
    nameEl.className = 'job-name';
    nameEl.textContent = name;
    const badgeEl = document.createElement('span');
    badgeEl.className = 'job-badge';
    badgeEl.textContent = 'Uploading';
    top.appendChild(nameEl);
    top.appendChild(badgeEl);
    const stageEl = document.createElement('div');
    stageEl.className = 'job-stage';
    stageEl.textContent = initialStage;
    const bar = document.createElement('div');
    bar.className = 'job-bar';
    const fill = document.createElement('div');
    fill.className = 'job-bar-fill';
    bar.appendChild(fill);
    const acts = document.createElement('div');
    acts.className = 'job-actions';
    acts.hidden = true;
    card.appendChild(top);
    card.appendChild(stageEl);
    card.appendChild(bar);
    card.appendChild(acts);
    list.prepend(card);
    return {{ card, nameEl, badgeEl, stageEl, fill, acts }};
  }}

  function renderJobState(ui, job) {{
    const st = job.status || 'queued';
    ui.nameEl.textContent = job.title || job.filename || ui.nameEl.textContent;
    ui.fill.style.width = String(job.progress_pct || 15) + '%';
    if (st === 'ready') {{
      ui.card.classList.remove('err');
      ui.card.classList.add('ok');
      ui.card.setAttribute('data-job-status', 'ready');
      ui.badgeEl.textContent = 'Ready';
      ui.stageEl.textContent = job.stage || 'Indexed and ready.';
      ui.acts.innerHTML = '';
      if (job.reader_url) {{
        const aRead = document.createElement('a');
        aRead.className = 'job-act primary';
        aRead.href = job.reader_url;
        aRead.textContent = 'Open in Reader';
        ui.acts.appendChild(aRead);
      }}
      if (job.search_url) {{
        const aSearch = document.createElement('a');
        aSearch.className = 'job-act';
        aSearch.href = job.search_url;
        aSearch.textContent = 'Search Manual';
        ui.acts.appendChild(aSearch);
      }}
      ui.acts.hidden = false;
    }} else if (st === 'error') {{
      ui.card.classList.remove('ok');
      ui.card.classList.add('err');
      ui.card.setAttribute('data-job-status', 'error');
      ui.badgeEl.textContent = 'Error';
      ui.stageEl.textContent = (job.stage || 'Indexing failed') + (job.error ? ': ' + job.error : '');
    }} else {{
      ui.card.setAttribute('data-job-status', st);
      ui.badgeEl.textContent = st === 'downloading'
        ? 'Downloading'
        : (st === 'indexing' ? 'Indexing' : 'Queued');
      ui.stageEl.textContent = job.stage || 'Indexing in background...';
    }}
  }}

  function pollJob(jobId, ui) {{
    let active = true;
    async function tick() {{
      if (!active) return;
      try {{
        const resp = await fetch('/emergency/upload/jobs/' + encodeURIComponent(jobId));
        if (!resp.ok) {{
          active = false;
          return;
        }}
        const job = await resp.json();
        renderJobState(ui, job);
        if (job.status === 'ready') {{
          active = false;
          if (urlForm && urlInput) {{
    urlForm.addEventListener('submit', async (e) => {{
      e.preventDefault();
      const rawUrl = urlInput.value.trim();
      if (!rawUrl) return;
      const customTitle = urlTitleInput ? urlTitleInput.value.trim() : '';
      const displayLabel = customTitle || rawUrl.split('/').pop() || rawUrl;
      const ui = createJobCard(displayLabel, 'Connecting to remote URL...');
      ui.badgeEl.textContent = 'Downloading';
      ui.fill.style.width = '8%';
      if (urlSubmitBtn) urlSubmitBtn.disabled = true;
      try {{
        const resp = await fetch('/emergency/upload/url', {{
          method: 'POST',
          headers: authHeaders({{ 'Content-Type': 'application/json' }}),
          body: JSON.stringify({{ url: rawUrl, title: customTitle }})
        }});
        const data = await resp.json().catch(() => ({{}}));
        if (!resp.ok) {{
          ui.card.classList.add('err');
          ui.card.setAttribute('data-job-status', 'error');
          ui.badgeEl.textContent = 'Error';
          ui.stageEl.textContent = data.detail || resp.statusText || 'URL fetch failed';
          ui.fill.style.width = '100%';
        }} else if (data.job_id) {{
          urlInput.value = '';
          if (urlTitleInput) urlTitleInput.value = '';
          jobCards.set(data.job_id, ui);
          renderJobState(ui, {{
            filename: data.filename,
            title: data.title || displayLabel,
            status: data.status || 'downloading',
            stage: data.indexing_note || 'Downloading manual...',
            progress_pct: 10
          }});
          pollJob(data.job_id, ui);
        }}
      }} catch (err) {{
        ui.card.classList.add('err');
        ui.card.setAttribute('data-job-status', 'error');
        ui.badgeEl.textContent = 'Error';
        ui.stageEl.textContent = 'URL fetch failed: ' + err;
        ui.fill.style.width = '100%';
      }} finally {{
        if (urlSubmitBtn) urlSubmitBtn.disabled = false;
      }}
    }});
  }}

  loadCustomManuals();
          return;
        }}
        if (job.status === 'error') {{
          active = false;
          return;
        }}
      }} catch (_err) {{
        // retry on transient error
      }}
      if (active) setTimeout(tick, 400);
    }}
    setTimeout(tick, 300);
  }}

  async function loadCustomManuals() {{
    try {{
      const resp = await fetch('/emergency/manuals/custom');
      if (!resp.ok) return;
      const data = await resp.json();
      const items = Array.isArray(data.manuals) ? data.manuals : [];
      customCount.textContent = String(items.length);
      customList.innerHTML = '';
      if (!items.length) {{
        const p = document.createElement('p');
        p.className = 'custom-empty';
        p.textContent = 'No household manuals uploaded yet. Drop a PDF or Markdown file above to add one.';
        customList.appendChild(p);
        return;
      }}
      for (const m of items) {{
        const row = document.createElement('div');
        row.className = 'custom-row';
        row.setAttribute('data-doc-id', m.doc_id);
        const main = document.createElement('div');
        main.className = 'custom-main';
        const link = document.createElement('a');
        link.className = 'custom-title';
        link.href = m.reader_url;
        link.textContent = m.title;
        const meta = document.createElement('div');
        meta.className = 'custom-meta';
        const unit = m.parser_backend === 'markdown'
          ? (m.page_count === 1 ? 'section' : 'sections')
          : (m.page_count === 1 ? 'page' : 'pages');
        meta.textContent = m.page_count + ' ' + unit;
        main.appendChild(link);
        main.appendChild(meta);

        const acts = document.createElement('div');
        acts.className = 'custom-acts';
        const readA = document.createElement('a');
        readA.className = 'c-btn';
        readA.href = m.reader_url;
        readA.textContent = 'Read';
        const searchA = document.createElement('a');
        searchA.className = 'c-btn sec';
        searchA.href = m.search_url;
        searchA.textContent = 'Search';
        acts.appendChild(readA);
        acts.appendChild(searchA);

        if (canIndex) {{
          const renBtn = document.createElement('button');
          renBtn.type = 'button';
          renBtn.className = 'c-btn sec';
          renBtn.textContent = 'Rename';
          renBtn.addEventListener('click', () => {{
            renBtn.hidden = true;
            link.hidden = true;
            const bar = document.createElement('div');
            bar.className = 'rename-bar';
            const inp = document.createElement('input');
            inp.type = 'text';
            inp.className = 'rename-inp';
            inp.maxLength = 160;
            inp.value = m.title;
            inp.setAttribute('aria-label', 'Rename manual');
            const saveBtn = document.createElement('button');
            saveBtn.type = 'button';
            saveBtn.className = 'c-btn';
            saveBtn.textContent = 'Save';
            const cancelBtn = document.createElement('button');
            cancelBtn.type = 'button';
            cancelBtn.className = 'c-cancel';
            cancelBtn.textContent = 'Cancel';

            function closeRename() {{
              bar.remove();
              link.hidden = false;
              renBtn.hidden = false;
            }}

            async function submitRename() {{
              const nextTitle = inp.value.trim();
              if (!nextTitle || nextTitle === m.title) {{
                closeRename();
                return;
              }}
              saveBtn.disabled = true;
              cancelBtn.disabled = true;
              saveBtn.textContent = 'Saving...';
              try {{
                const r = await fetch('/emergency/manuals/custom/' + encodeURIComponent(m.doc_id), {{
                  method: 'PATCH',
                  headers: authHeaders({{ 'Content-Type': 'application/json' }}),
                  body: JSON.stringify({{ title: nextTitle }})
                }});
                const payload = await r.json().catch(() => ({{}}));
                if (!r.ok) {{
                  const errTxt = 'Could not rename: ' + (payload.detail || r.statusText);
                  const ui = createJobCard(m.title, errTxt);
                  ui.card.classList.add('err');
                  ui.badgeEl.textContent = 'Error';
                  ui.fill.style.width = '100%';
                  closeRename();
                  return;
                }}
                loadCustomManuals();
              }} catch (err) {{
                const ui = createJobCard(m.title, 'Rename failed: ' + err);
                ui.card.classList.add('err');
                ui.badgeEl.textContent = 'Error';
                ui.fill.style.width = '100%';
                closeRename();
              }}
            }}

            cancelBtn.addEventListener('click', closeRename);
            saveBtn.addEventListener('click', submitRename);
            inp.addEventListener('keydown', (ev) => {{
              if (ev.key === 'Enter') {{ ev.preventDefault(); submitRename(); }}
              else if (ev.key === 'Escape') {{ ev.preventDefault(); closeRename(); }}
            }});
            bar.appendChild(inp);
            bar.appendChild(saveBtn);
            bar.appendChild(cancelBtn);
            main.insertBefore(bar, meta);
            inp.focus();
            inp.select();
          }});
          acts.appendChild(renBtn);

          const delBtn = document.createElement('button');
          delBtn.type = 'button';
          delBtn.className = 'c-del';
          delBtn.textContent = 'Remove';
          delBtn.addEventListener('click', () => {{
            delBtn.hidden = true;
            const okBtn = document.createElement('button');
            okBtn.type = 'button';
            okBtn.className = 'c-confirm';
            okBtn.textContent = 'Confirm remove';
            const noBtn = document.createElement('button');
            noBtn.type = 'button';
            noBtn.className = 'c-cancel';
            noBtn.textContent = 'Cancel';
            noBtn.addEventListener('click', () => {{
              okBtn.remove();
              noBtn.remove();
              delBtn.hidden = false;
            }});
            okBtn.addEventListener('click', async () => {{
              okBtn.disabled = true;
              okBtn.textContent = 'Removing...';
              noBtn.disabled = true;
              try {{
                const r = await fetch('/emergency/manuals/custom/' + encodeURIComponent(m.doc_id), {{
                  method: 'DELETE',
                  headers: authHeaders()
                }});
                const payload = await r.json().catch(() => ({{}}));
                if (!r.ok) {{
                  const errMsg = 'Could not remove: ' + (payload.detail || r.statusText);
                  const ui = createJobCard(m.title, errMsg);
                  ui.card.classList.add('err');
                  ui.badgeEl.textContent = 'Error';
                  ui.fill.style.width = '100%';
                  okBtn.remove();
                  noBtn.remove();
                  delBtn.hidden = false;
                  return;
                }}
                if (urlForm && urlInput) {{
    urlForm.addEventListener('submit', async (e) => {{
      e.preventDefault();
      const rawUrl = urlInput.value.trim();
      if (!rawUrl) return;
      const customTitle = urlTitleInput ? urlTitleInput.value.trim() : '';
      const displayLabel = customTitle || rawUrl.split('/').pop() || rawUrl;
      const ui = createJobCard(displayLabel, 'Connecting to remote URL...');
      ui.badgeEl.textContent = 'Downloading';
      ui.fill.style.width = '8%';
      if (urlSubmitBtn) urlSubmitBtn.disabled = true;
      try {{
        const resp = await fetch('/emergency/upload/url', {{
          method: 'POST',
          headers: authHeaders({{ 'Content-Type': 'application/json' }}),
          body: JSON.stringify({{ url: rawUrl, title: customTitle }})
        }});
        const data = await resp.json().catch(() => ({{}}));
        if (!resp.ok) {{
          ui.card.classList.add('err');
          ui.card.setAttribute('data-job-status', 'error');
          ui.badgeEl.textContent = 'Error';
          ui.stageEl.textContent = data.detail || resp.statusText || 'URL fetch failed';
          ui.fill.style.width = '100%';
        }} else if (data.job_id) {{
          urlInput.value = '';
          if (urlTitleInput) urlTitleInput.value = '';
          jobCards.set(data.job_id, ui);
          renderJobState(ui, {{
            filename: data.filename,
            title: data.title || displayLabel,
            status: data.status || 'downloading',
            stage: data.indexing_note || 'Downloading manual...',
            progress_pct: 10
          }});
          pollJob(data.job_id, ui);
        }}
      }} catch (err) {{
        ui.card.classList.add('err');
        ui.card.setAttribute('data-job-status', 'error');
        ui.badgeEl.textContent = 'Error';
        ui.stageEl.textContent = 'URL fetch failed: ' + err;
        ui.fill.style.width = '100%';
      }} finally {{
        if (urlSubmitBtn) urlSubmitBtn.disabled = false;
      }}
    }});
  }}

  loadCustomManuals();
              }} catch (err) {{
                const ui = createJobCard(m.title, 'Remove failed: ' + err);
                ui.card.classList.add('err');
                ui.badgeEl.textContent = 'Error';
                ui.fill.style.width = '100%';
                okBtn.remove();
                noBtn.remove();
                delBtn.hidden = false;
              }}
            }});
            acts.appendChild(okBtn);
            acts.appendChild(noBtn);
          }});
          acts.appendChild(delBtn);
        }}

        row.appendChild(main);
        row.appendChild(acts);
        customList.appendChild(row);
      }}
    }} catch (_err) {{
      customList.innerHTML = '<p class="custom-empty">Could not load uploaded manuals.</p>';
    }}
  }}

  async function restoreActiveJobs() {{
    try {{
      const resp = await fetch('/emergency/upload/jobs');
      if (!resp.ok) return;
      const data = await resp.json();
      const jobs = Array.isArray(data.jobs) ? data.jobs : [];
      for (const job of jobs.slice(0, 5)) {{
        if (job.status === 'queued' || job.status === 'downloading' || job.status === 'indexing') {{
          if (!jobCards.has(job.job_id)) {{
            const ui = createJobCard(job.filename, job.stage || 'Indexing...');
            jobCards.set(job.job_id, ui);
            renderJobState(ui, job);
            pollJob(job.job_id, ui);
          }}
        }}
      }}
    }} catch (_err) {{
      // ignore
    }}
  }}

  dz.addEventListener('click', () => fi.click());
  dz.addEventListener('keydown', (e) => {{
    if (e.key === 'Enter' || e.key === ' ') {{ e.preventDefault(); fi.click(); }}
  }});
  dz.addEventListener('dragover', (e) => {{ e.preventDefault(); dz.classList.add('drag'); }});
  dz.addEventListener('dragleave', () => dz.classList.remove('drag'));
  dz.addEventListener('drop', (e) => {{
    e.preventDefault();
    dz.classList.remove('drag');
    if (e.dataTransfer && e.dataTransfer.files) handleFiles(e.dataTransfer.files);
  }});
  fi.addEventListener('change', () => {{
    if (fi.files && fi.files.length) {{
      const chosen = Array.from(fi.files);
      fi.value = '';
      handleFiles(chosen);
    }}
  }});

  async function handleFiles(files) {{
    for (const file of Array.from(files)) {{
      const kb = Math.max(1, Math.round(file.size / 1024));
      const ui = createJobCard(file.name, 'Uploading (' + kb + ' KB)...');
      ui.fill.style.width = '10%';
      const headers = authHeaders({{ 'X-Filename': encodeURIComponent(file.name) }});
      try {{
        const resp = await fetch('/emergency/upload', {{ method: 'POST', headers, body: file }});
        const data = await resp.json().catch(() => ({{}}));
        if (!resp.ok) {{
          ui.card.classList.add('err');
          ui.card.setAttribute('data-job-status', 'error');
          ui.badgeEl.textContent = 'Error';
          ui.stageEl.textContent = data.detail || resp.statusText || 'Upload failed';
          ui.fill.style.width = '100%';
        }} else if (data.job_id) {{
          jobCards.set(data.job_id, ui);
          renderJobState(ui, {{
            filename: data.filename,
            status: data.status || 'queued',
            stage: data.indexing_note || 'Queued for indexing...',
            progress_pct: 15
          }});
          pollJob(data.job_id, ui);
        }} else {{
          ui.card.classList.add('ok');
          ui.card.setAttribute('data-job-status', 'saved_only');
          ui.badgeEl.textContent = 'Saved';
          ui.stageEl.textContent = data.indexing_note || 'Saved to local_custom_pdfs.';
          ui.fill.style.width = '100%';
        }}
      }} catch (err) {{
        ui.card.classList.add('err');
        ui.card.setAttribute('data-job-status', 'error');
        ui.badgeEl.textContent = 'Error';
        ui.stageEl.textContent = 'Upload failed: ' + err;
        ui.fill.style.width = '100%';
      }}
    }}
  }}

  if (urlForm && urlInput) {{
    urlForm.addEventListener('submit', async (e) => {{
      e.preventDefault();
      const rawUrl = urlInput.value.trim();
      if (!rawUrl) return;
      const customTitle = urlTitleInput ? urlTitleInput.value.trim() : '';
      const displayLabel = customTitle || rawUrl.split('/').pop() || rawUrl;
      const ui = createJobCard(displayLabel, 'Connecting to remote URL...');
      ui.badgeEl.textContent = 'Downloading';
      ui.fill.style.width = '8%';
      if (urlSubmitBtn) urlSubmitBtn.disabled = true;
      try {{
        const resp = await fetch('/emergency/upload/url', {{
          method: 'POST',
          headers: authHeaders({{ 'Content-Type': 'application/json' }}),
          body: JSON.stringify({{ url: rawUrl, title: customTitle }})
        }});
        const data = await resp.json().catch(() => ({{}}));
        if (!resp.ok) {{
          ui.card.classList.add('err');
          ui.card.setAttribute('data-job-status', 'error');
          ui.badgeEl.textContent = 'Error';
          ui.stageEl.textContent = data.detail || resp.statusText || 'URL fetch failed';
          ui.fill.style.width = '100%';
        }} else if (data.job_id) {{
          urlInput.value = '';
          if (urlTitleInput) urlTitleInput.value = '';
          jobCards.set(data.job_id, ui);
          renderJobState(ui, {{
            filename: data.filename,
            title: data.title || displayLabel,
            status: data.status || 'downloading',
            stage: data.indexing_note || 'Downloading manual...',
            progress_pct: 10
          }});
          pollJob(data.job_id, ui);
        }}
      }} catch (err) {{
        ui.card.classList.add('err');
        ui.card.setAttribute('data-job-status', 'error');
        ui.badgeEl.textContent = 'Error';
        ui.stageEl.textContent = 'URL fetch failed: ' + err;
        ui.fill.style.width = '100%';
      }} finally {{
        if (urlSubmitBtn) urlSubmitBtn.disabled = false;
      }}
    }});
  }}

  loadCustomManuals();
  restoreActiveJobs();
}})();
</script>
</body>
</html>"""
        return _html_response_with_csp(upload_html, allow_same_origin_connect=True)

    @app.get("/emergency/upload/jobs", include_in_schema=False)
    def emergency_upload_jobs_list() -> JSONResponse:
        with index_jobs_lock:
            items = sorted(
                (dict(v) for v in index_jobs.values()),
                key=lambda item: float(item.get("created_at", 0.0)),
                reverse=True,
            )[:25]
        return JSONResponse(status_code=200, content={"jobs": items})

    @app.get("/emergency/upload/jobs/{job_id}", include_in_schema=False)
    def emergency_upload_job_status(job_id: str) -> JSONResponse:
        if not re.fullmatch(r"[a-f0-9]{6,32}", job_id):
            raise HTTPException(status_code=400, detail="Invalid job ID")
        with index_jobs_lock:
            job = index_jobs.get(job_id)
            payload = dict(job) if job is not None else None
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Indexing job {job_id!r} not found")
        return JSONResponse(status_code=200, content=payload)

    @app.get("/emergency/manuals/custom", include_in_schema=False)
    def emergency_custom_manuals_list() -> JSONResponse:
        return JSONResponse(
            status_code=200,
            content={
                "manuals": _list_custom_manuals_payload(),
                "writable": _is_custom_upload_writable() and _is_index_writable(),
            },
        )

    async def _handle_delete_custom_manual(doc_id: str, request: Request) -> JSONResponse:
        auth_err = _check_upload_auth(request)
        if auth_err is not None:
            return auth_err
        if not (_is_custom_upload_writable() and _is_index_writable()):
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Deleting manuals is disabled in read-only mode. Remove the file from "
                        "$CORPUS_ROOT/pdfs/local_custom_pdfs/ on the host and run './stormlamp ingest'."
                    )
                },
            )
        try:
            result = await asyncio.to_thread(delete_custom_document, cfg.corpus_root, doc_id)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc.args[0])})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except OSError as exc:
            is_ro = exc.errno in {errno.EROFS, errno.EACCES, errno.EPERM}
            return JSONResponse(
                status_code=403 if is_ro else 500,
                content={"detail": f"Could not delete manual ({exc})"},
            )
        return JSONResponse(status_code=200, content=result)

    @app.patch("/emergency/manuals/custom/{doc_id}", include_in_schema=False)
    async def emergency_rename_custom_manual(
        doc_id: str,
        req: CustomManualRenameRequest,
        request: Request,
    ) -> JSONResponse:
        auth_err = _check_upload_auth(request)
        if auth_err is not None:
            return auth_err
        if not (_is_custom_upload_writable() and _is_index_writable()):
            return JSONResponse(
                status_code=403,
                content={
                    "detail": "Renaming manuals is disabled while the library is mounted read-only."
                },
            )
        try:
            result = await asyncio.to_thread(
                rename_custom_document,
                cfg.corpus_root,
                doc_id,
                req.title,
            )
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc.args[0])})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except OSError as exc:
            is_ro = exc.errno in {errno.EROFS, errno.EACCES, errno.EPERM}
            return JSONResponse(
                status_code=403 if is_ro else 500,
                content={"detail": f"Could not rename manual ({exc})"},
            )
        return JSONResponse(status_code=200, content=result)

    @app.post("/emergency/upload/url", include_in_schema=False)
    async def emergency_upload_url_post(
        req: CustomManualUrlImportRequest,
        request: Request,
    ) -> JSONResponse:
        auth_err = _check_upload_auth(request)
        if auth_err is not None:
            return auth_err
        if not _is_custom_upload_writable():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Uploads are disabled in read-only / Lite mode. Run "
                        "'./stormlamp add-doc <url>' on the host."
                    )
                },
            )
        raw_url = req.url.strip()
        clean_title = " ".join(req.title.strip().split())[:160]
        try:
            await asyncio.to_thread(resolve_public_http_target, raw_url)
            target_filename = infer_custom_manual_filename(raw_url, title=clean_title)
        except (SSRFBlockedError, ValueError) as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except OSError as exc:
            return JSONResponse(
                status_code=503,
                content={"detail": f"Cannot reach URL while offline or DNS failed ({exc})"},
            )

        dest_check = cfg.pdfs_dir / "local_custom_pdfs" / target_filename
        if dest_check.exists():
            return JSONResponse(
                status_code=400,
                content={
                    "detail": (
                        f"\u201c{target_filename}\u201d is already in your library. "
                        "Enter a different title or remove the existing manual first."
                    )
                },
            )

        job_id = uuid.uuid4().hex[:12]
        initial_doc_id = custom_doc_id_for_path(dest_check)
        display_title = clean_title or dest_check.stem.replace("-", " ").replace("_", " ").title()
        now_ts = time.time()
        job_record: dict[str, Any] = {
            "job_id": job_id,
            "filename": target_filename,
            "doc_id": initial_doc_id,
            "title": display_title,
            "status": "downloading",
            "stage": f"Downloading {target_filename}...",
            "progress_pct": 8,
            "pages_indexed": 0,
            "chunks_indexed": 0,
            "reader_url": "",
            "search_url": "",
            "error": "",
            "created_at": now_ts,
            "updated_at": now_ts,
        }
        with index_jobs_lock:
            index_jobs[job_id] = job_record
        index_executor.submit(
            _run_background_url_import_job,
            job_id,
            raw_url,
            target_filename,
            clean_title,
        )
        return JSONResponse(
            status_code=202,
            content={
                "saved": False,
                "filename": target_filename,
                "title": display_title,
                "job_id": job_id,
                "job_url": f"/emergency/upload/jobs/{job_id}",
                "doc_id": initial_doc_id,
                "status": "downloading",
                "indexed_now": False,
                "indexing_note": f"Downloading {target_filename} and indexing in the background...",
            },
        )

    @app.delete("/emergency/manuals/custom/{doc_id}", include_in_schema=False)
    async def emergency_delete_custom_manual(doc_id: str, request: Request) -> JSONResponse:
        return await _handle_delete_custom_manual(doc_id, request)

    @app.post("/emergency/manuals/custom/{doc_id}/delete", include_in_schema=False)
    async def emergency_delete_custom_manual_post(doc_id: str, request: Request) -> JSONResponse:
        return await _handle_delete_custom_manual(doc_id, request)

    @app.post("/emergency/upload", include_in_schema=False)
    async def emergency_upload_post(request: Request) -> JSONResponse:
        auth_err = _check_upload_auth(request)
        if auth_err is not None:
            return auth_err

        if not _is_custom_upload_writable():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Uploads are disabled in read-only / Lite mode. Copy manuals into "
                        "$CORPUS_ROOT/pdfs/local_custom_pdfs/ on the host and run './stormlamp ingest'."
                    )
                },
            )

        raw_fname_hdr = (request.headers.get("x-filename") or "").strip()
        filename = urllib.parse.unquote(raw_fname_hdr).strip()
        if not filename:
            return JSONResponse(status_code=400, content={"detail": "Missing X-Filename header"})

        cl_hdr = request.headers.get("content-length")
        if cl_hdr and cl_hdr.isdigit() and int(cl_hdr) > MAX_CUSTOM_DOWNLOAD_BYTES:
            return JSONResponse(
                status_code=413,
                content={"detail": UPLOAD_TOO_LARGE_MESSAGE},
            )

        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_CUSTOM_DOWNLOAD_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"detail": UPLOAD_TOO_LARGE_MESSAGE},
                )
            chunks.append(chunk)
        raw_bytes = b"".join(chunks)

        try:
            saved_info = save_uploaded_bytes_to_custom_library(
                cfg.corpus_root,
                filename=filename,
                raw_bytes=raw_bytes,
            )
        except (ValueError, VerificationError) as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except OSError as exc:
            is_ro = exc.errno in {errno.EROFS, errno.EACCES, errno.EPERM}
            return JSONResponse(
                status_code=403 if is_ro else 500,
                content={
                    "detail": (
                        "The file was not saved because the library folder cannot be "
                        f"written to. ({exc})"
                    )
                },
            )

        saved_path = cfg.pdfs_dir / "local_custom_pdfs" / str(saved_info["filename"])
        if _is_index_writable():
            job_id = uuid.uuid4().hex[:12]
            initial_doc_id = custom_doc_id_for_path(saved_path)
            now_ts = time.time()
            job_record: dict[str, Any] = {
                "job_id": job_id,
                "filename": str(saved_info["filename"]),
                "doc_id": initial_doc_id,
                "title": saved_path.stem.replace("-", " ").replace("_", " ").title(),
                "status": "queued",
                "stage": "Saved — queued for background indexing...",
                "progress_pct": 15,
                "pages_indexed": 0,
                "chunks_indexed": 0,
                "reader_url": "",
                "search_url": "",
                "error": "",
                "created_at": now_ts,
                "updated_at": now_ts,
            }
            with index_jobs_lock:
                index_jobs[job_id] = job_record
            index_executor.submit(_run_background_index_job, job_id, saved_path)
            return JSONResponse(
                status_code=202,
                content={
                    **saved_info,
                    "job_id": job_id,
                    "job_url": f"/emergency/upload/jobs/{job_id}",
                    "doc_id": initial_doc_id,
                    "status": "queued",
                    "indexed_now": False,
                    "indexing_note": "Uploaded — indexing in the background...",
                },
            )

        return JSONResponse(
            status_code=200,
            content={
                **saved_info,
                "job_id": "",
                "job_url": "",
                "doc_id": custom_doc_id_for_path(saved_path),
                "status": "saved_only",
                "indexed_now": False,
                "indexing_note": (
                    "Saved to local_custom_pdfs. Run './stormlamp ingest' on the host to index pages."
                ),
            },
        )

    @app.get("/emergency/pdfs/{rel_path:path}", include_in_schema=False)
    def emergency_serve_pdf(rel_path: str) -> FileResponse:
        doc_file = _safe_static_file(cfg.pdfs_dir, rel_path, {".pdf", ".md", ".txt"})
        media = (
            "application/pdf"
            if doc_file.suffix.lower() == ".pdf"
            else "text/plain; charset=utf-8"
        )
        return FileResponse(doc_file, media_type=media)

    @app.get("/emergency/pages/{rel_path:path}", include_in_schema=False)
    def emergency_serve_page_webp(rel_path: str) -> FileResponse:
        webp_file = _safe_static_file(cfg.pages_dir, rel_path, {".webp", ".png"})
        media = "image/webp" if webp_file.suffix.lower() == ".webp" else "image/png"
        return FileResponse(webp_file, media_type=media)

    bundled_maps_dir = resolve_bundled_maps_static_dir()

    @app.get("/maps", include_in_schema=False)
    def maps_root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/emergency/maps", status_code=307)

    @app.get("/emergency/maps", response_class=HTMLResponse, include_in_schema=False)
    def emergency_maps_viewer() -> HTMLResponse:
        viewer_html = _safe_static_file(bundled_maps_dir, "viewer.html", {".html"})
        return _maps_html_response_with_csp(viewer_html.read_text(encoding="utf-8"))

    @app.get("/emergency/maps/catalog.json", include_in_schema=False)
    def emergency_maps_catalog(request: Request) -> dict[str, Any]:
        payload = lookup_offline_map_landmarks(
            maps_dir=cfg.maps_dir,
            public_base_url=cfg.public_base_url,
            limit=200,
        )
        payload["show_ai_chat"] = _has_ai_chat_route(request)
        return payload

    @app.get("/emergency/maps/vendor/{asset_name}", include_in_schema=False)
    def emergency_maps_vendor(asset_name: str) -> FileResponse:
        if "/" in asset_name or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", asset_name):
            raise HTTPException(status_code=400, detail="Invalid map vendor asset")
        asset_file = _safe_static_file(bundled_maps_dir, asset_name, {".js", ".css"})
        media = (
            "application/javascript; charset=utf-8"
            if asset_file.suffix.lower() == ".js"
            else "text/css; charset=utf-8"
        )
        return FileResponse(asset_file, media_type=media)

    @app.get("/emergency/maps/sprites/v4/{sprite_name}", include_in_schema=False)
    def emergency_maps_sprite(sprite_name: str) -> FileResponse:
        if not re.fullmatch(r"[a-z0-9@_-]{1,40}\.(?:json|png)", sprite_name):
            raise HTTPException(status_code=400, detail="Invalid sprite name")
        corpus_sprites = (cfg.maps_dir / "assets" / "sprites" / "v4").resolve()
        if corpus_sprites.is_dir():
            cand = (corpus_sprites / sprite_name).resolve()
            if cand.is_relative_to(corpus_sprites) and cand.is_file():
                media = "application/json" if cand.suffix == ".json" else "image/png"
                return FileResponse(cand, media_type=media)
        bundled_sprite = _safe_static_file(
            bundled_maps_dir / "sprites" / "v4", sprite_name, {".json", ".png"}
        )
        media = "application/json" if bundled_sprite.suffix == ".json" else "image/png"
        return FileResponse(bundled_sprite, media_type=media)

    @app.get("/emergency/maps/fonts/{fontstack}/{range_pbf}", include_in_schema=False)
    def emergency_maps_glyphs(fontstack: str, range_pbf: str) -> Response:
        if not re.fullmatch(r"[A-Za-z0-9 _-]{1,64}", fontstack) or not re.fullmatch(
            r"\d{1,6}-\d{1,6}\.pbf", range_pbf
        ):
            raise HTTPException(status_code=400, detail="Invalid glyph request")
        corpus_fonts = (cfg.maps_dir / "assets" / "fonts").resolve()
        if corpus_fonts.is_dir():
            c_font = (corpus_fonts / fontstack / range_pbf).resolve()
            if c_font.is_relative_to(corpus_fonts) and c_font.is_file():
                return FileResponse(c_font, media_type="application/x-protobuf")
        b_fonts = (bundled_maps_dir / "fonts").resolve()
        b_font = (b_fonts / fontstack / range_pbf).resolve()
        if b_font.is_relative_to(b_fonts) and b_font.is_file():
            return FileResponse(b_font, media_type="application/x-protobuf")
        return Response(content=b"", media_type="application/x-protobuf")

    @app.get("/emergency/maps/tiles/{rel_path:path}", include_in_schema=False)
    def emergency_maps_pmtiles(rel_path: str) -> FileResponse:
        pmtiles_file = _safe_static_file(cfg.maps_dir, rel_path, {".pmtiles"})
        return FileResponse(pmtiles_file, media_type="application/vnd.pmtiles")

    if cfg.zims_dir.is_dir() and _is_path_writable(cfg.zims_dir):
        with contextlib.suppress(OSError):
            if any(cfg.zims_dir.rglob("*.zim")):
                write_kiwix_library_xml(cfg.zims_dir)

    return app


def _json_str(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, allow_nan=False)


def _json_bytes(obj: Any) -> bytes:
    return _json_str(obj).encode("utf-8")
