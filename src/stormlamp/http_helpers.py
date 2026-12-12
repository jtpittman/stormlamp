"""Shared response headers and request checks for the household app."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re

from fastapi import Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
)

from stormlamp.config import OffgridSettings


def html_response_with_csp(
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


def check_chat_csrf(request: Request, *, mutating: bool = True) -> JSONResponse | None:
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


def check_admin_auth(
    request: Request, cfg: OffgridSettings, *, mutating: bool = False
) -> JSONResponse | None:
    csrf_err = check_chat_csrf(request, mutating=mutating)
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
