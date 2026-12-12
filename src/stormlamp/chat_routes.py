"""Native chat, profiles, conversation history, and instant card previews."""

from __future__ import annotations

import contextlib
import json
import re
import urllib.parse
from collections.abc import AsyncIterator, Callable
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)
from pydantic import BaseModel, ConfigDict, Field

from stormlamp.cards import _match_acute_chat_quick_cards
from stormlamp.chat_store import ChatStoreReadOnlyError, HouseholdChatStore
from stormlamp.chat_ui import render_chat_page
from stormlamp.config import OffgridSettings
from stormlamp.http_helpers import check_admin_auth, check_chat_csrf, html_response_with_csp
from stormlamp.llm_client import strip_sources_drawer_blocks
from stormlamp.manifest import GoldenMinuteCard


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
    history: list[dict[str, Any]] = Field(default_factory=list)
    depth: str = Field(default="deep", max_length=16)


class NativeAdminSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_model: str = Field(default="", max_length=256)


def register_chat_routes(
    app: FastAPI,
    *,
    cfg: OffgridSettings,
    chat_store: HouseholdChatStore,
    cards: list[GoldenMinuteCard],
    collect_models: Callable[[], dict[str, Any]],
    describe_default: Callable[[dict[str, Any], str], dict[str, str]],
    openai_chat_completions: Callable[[ChatCompletionsRequest], Response],
) -> None:
    @app.get("/emergency/chat", response_class=HTMLResponse, include_in_schema=False)
    def emergency_native_chat_page(request: Request) -> HTMLResponse:
        if cfg.llm_mode == "none":
            raise HTTPException(status_code=404, detail="AI chat is not set up on this Stormlamp")
        _ = request
        return html_response_with_csp(
            render_chat_page(show_ai_chat=True),
            allow_same_origin_connect=True,
        )

    @app.get("/emergency/chat/api/bootstrap", include_in_schema=False)
    def emergency_chat_bootstrap(
        request: Request,
        profile_id: str = Query(default="shared", max_length=64),
    ) -> JSONResponse:
        if cfg.llm_mode == "none":
            raise HTTPException(status_code=404, detail="AI chat is not set up on this Stormlamp")
        csrf_err = check_chat_csrf(request, mutating=False)
        if csrf_err is not None:
            return csrf_err
        profiles = chat_store.list_profiles()
        valid_ids = {str(p["id"]) for p in profiles}
        active_prof = profile_id.strip() if profile_id.strip() in valid_ids else "shared"
        threads = chat_store.list_threads(active_prof)
        models_body = collect_models()
        upstream_ok = bool(models_body.get("stormlamp_upstream_available"))
        admin_default = chat_store.get_setting("default_model", "")
        default_meta = describe_default(models_body, admin_default)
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
        csrf_err = check_chat_csrf(request, mutating=True)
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
        csrf_err = check_chat_csrf(request, mutating=False)
        if csrf_err is not None:
            return csrf_err
        return JSONResponse(
            status_code=200,
            content={"threads": chat_store.list_threads(profile_id)},
        )

    @app.get("/emergency/chat/api/threads/{thread_id}", include_in_schema=False)
    def emergency_chat_get_thread(thread_id: str, request: Request) -> JSONResponse:
        csrf_err = check_chat_csrf(request, mutating=False)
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
        csrf_err = check_chat_csrf(request, mutating=True)
        if csrf_err is not None:
            return csrf_err
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", thread_id):
            return JSONResponse(status_code=400, content={"detail": "Invalid thread ID"})
        try:
            updated = chat_store.update_thread(thread_id, title=req.title, profile_id=req.profile_id)
        except ChatStoreReadOnlyError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc.args[0])})
        return JSONResponse(status_code=200, content=updated)

    @app.delete("/emergency/chat/api/threads/{thread_id}", include_in_schema=False)
    def emergency_chat_delete_thread(thread_id: str, request: Request) -> JSONResponse:
        csrf_err = check_chat_csrf(request, mutating=True)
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
        csrf_err = check_chat_csrf(request, mutating=False)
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
                        "use_when": c.use_when,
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
        csrf_err = check_chat_csrf(request, mutating=True)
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

        def _format_user_turn(text_val: str, img_val: str) -> dict[str, Any]:
            if img_val:
                prompt_txt = text_val or "Inspect the attached photo and help with my question."
                return {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt_txt},
                        {"type": "image_url", "image_url": {"url": img_val}},
                    ],
                }
            return {"role": "user", "content": text_val}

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
                        openai_msgs.append({"role": "assistant", "content": str(pm.get("content") or "")})
                    elif p_role == "user":
                        openai_msgs.append(
                            _format_user_turn(
                                str(pm.get("content") or ""),
                                str(pm.get("image_data_url") or ""),
                            )
                        )
                openai_msgs.append(_format_user_turn(msg_text, img_url))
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
            openai_msgs.append(_format_user_turn(msg_text, img_url))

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
                        raw_chunk.encode("utf-8") if isinstance(raw_chunk, str) else bytes(raw_chunk)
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
                            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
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
                            strip_sources_drawer_blocks(raw_saved[:marker_pos]) + raw_saved[marker_pos:]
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

    @app.post("/emergency/admin/api/settings", include_in_schema=False)
    def emergency_admin_save_settings(req: NativeAdminSettingsRequest, request: Request) -> JSONResponse:
        auth_err = check_admin_auth(request, cfg, mutating=True)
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
        auth_err = check_admin_auth(request, cfg, mutating=True)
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
        auth_err = check_admin_auth(request, cfg, mutating=True)
        if auth_err is not None:
            return auth_err
        clean_prof = profile_id.strip() or None
        try:
            deleted_cnt = chat_store.clear_threads(profile_id=clean_prof)
        except ChatStoreReadOnlyError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        return JSONResponse(status_code=200, content={"deleted": deleted_cnt})
