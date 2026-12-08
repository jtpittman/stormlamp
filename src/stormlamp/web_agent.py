"""Opportunistic WAN web search (Exa/Brave/Kagi/DDG), remote Playwright JS browser, and self-archiving.

Security & Blackout-Safety Design:
1. SSRF & Lateral-Movement Block: Every URL, redirect hop, and subresource is validated against
   non-global IP space (`not addr.is_global`, RFC1918, loopback, link-local, NAT64/6to4, and
   CGNAT/NetBird `100.64.0.0/10`), with WebSockets and Service Workers disabled in Playwright.
2. Fast-Fail Offline Circuit Breaker: Trips on connect/read/DNS timeouts with exponential backoff
   (20s -> 180s) so grid-down blackout queries degrade to offline PDFs/ZIMs in milliseconds.
3. Corpus Integrity Preservation: `save_to_offgrid_library` writes strictly into
   `${CORPUS_ROOT}/pdfs/local_custom_pdfs/` using atomic exclusive link (`os.link`) so existing
   operator or clinical manuals can never be overwritten via prompt injection.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import ipaddress
import os
import re
import socket
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from stormlamp.fetcher import (
    DEFAULT_FETCH_USER_AGENT,
    VerificationError,
    verify_magic_header,
)

CGNAT_MESH_NET = ipaddress.ip_network("100.64.0.0/10")
NAT64_WELL_KNOWN_NET = ipaddress.ip_network("64:ff9b::/96")
MAX_CUSTOM_DOWNLOAD_BYTES = 150 * 1024 * 1024  # 150 MiB cap for user manuals
MAX_CUSTOM_ZIM_DOWNLOAD_BYTES = 120 * 1024 * 1024 * 1024  # 120 GiB cap for custom ZIM archives
MAX_FALLBACK_HTML_BYTES = 5 * 1024 * 1024  # 5 MiB cap for HTTP webpage fallback
_HTML_SNIFF_RE = re.compile(rb"^\s*<(?:!doctype\s+html|html\b)", re.IGNORECASE)

_BROWSE_SEMAPHORE = threading.BoundedSemaphore(2)

_CIRCUIT_LOCK = threading.Lock()
_OFFLINE_UNTIL_MONOTONIC: float = 0.0
_OFFLINE_STRIKES: int = 0


class SSRFBlockedError(ValueError):
    """Raised when a URL targets loopback, RFC1918 LAN, link-local, or CGNAT/mesh space."""


class BrowseConcurrencyError(RuntimeError):
    """Raised when maximum concurrent headless Playwright tabs are already in use."""


@dataclass(frozen=True, slots=True)
class WebSearchHit:
    title: str
    url: str
    snippet: str
    provider: str


@dataclass(frozen=True, slots=True)
class PinnedPublicTarget:
    """Validated public HTTP(S) target pinned to a specific global IP literal."""

    original_url: str
    pinned_url: str
    scheme: str
    host: str
    host_header: str
    port: int
    pinned_ip: str


def _is_forbidden_ip(raw_ip: str) -> bool:
    addr = ipaddress.ip_address(raw_ip)
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        elif addr.sixtofour is not None:
            addr = addr.sixtofour
        elif addr in NAT64_WELL_KNOWN_NET:
            addr = ipaddress.IPv4Address(addr.packed[-4:])
    if not addr.is_global or addr.is_multicast or addr.is_unspecified:
        return True
    return isinstance(addr, ipaddress.IPv4Address) and addr in CGNAT_MESH_NET


def _build_pinned_target(
    *,
    original_url: str,
    scheme: str,
    host: str,
    port: int,
    pinned_ip: str,
    path: str,
    query: str,
) -> PinnedPublicTarget:
    default_port = 443 if scheme == "https" else 80
    ip_obj = ipaddress.ip_address(pinned_ip)
    ip_host = f"[{pinned_ip}]" if isinstance(ip_obj, ipaddress.IPv6Address) else pinned_ip
    pinned_netloc = ip_host if port == default_port else f"{ip_host}:{port}"
    host_brackets = f"[{host}]" if ":" in host and not host.startswith("[") else host
    host_header = host_brackets if port == default_port else f"{host_brackets}:{port}"
    pinned_url = urllib.parse.urlunsplit((scheme, pinned_netloc, path or "/", query, ""))
    return PinnedPublicTarget(
        original_url=original_url,
        pinned_url=pinned_url,
        scheme=scheme,
        host=host,
        host_header=host_header,
        port=port,
        pinned_ip=pinned_ip,
    )


def resolve_public_http_target(url: str) -> PinnedPublicTarget:
    """Validate `http(s)://` URL, verify all A/AAAA records are global IPs, and pin the dial IP."""
    cleaned = url.strip()
    parsed = urllib.parse.urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise SSRFBlockedError(f"Only http:// and https:// URLs are permitted (got {parsed.scheme!r})")
    if parsed.username or parsed.password:
        raise SSRFBlockedError("Credentials in URL userinfo are forbidden")
    host = (parsed.hostname or "").strip().rstrip(".")
    if not host:
        raise SSRFBlockedError("URL is missing a hostname")
    low_host = host.lower()
    if low_host == "localhost" or low_host.endswith(
        (".local", ".arpa", ".lan", ".internal", ".corp", ".localhost")
    ):
        raise SSRFBlockedError(f"Blocked internal/LAN hostname: {host!r}")

    port = parsed.port or (443 if scheme == "https" else 80)

    # Literal IP check first
    try:
        if _is_forbidden_ip(host):
            raise SSRFBlockedError(f"Blocked non-public IP address: {host}")
        return _build_pinned_target(
            original_url=cleaned,
            scheme=scheme,
            host=host,
            port=port,
            pinned_ip=host,
            path=parsed.path,
            query=parsed.query,
        )
    except ValueError as exc:
        if isinstance(exc, SSRFBlockedError):
            raise

    if "." not in low_host:
        raise SSRFBlockedError(f"Blocked internal single-label hostname: {host!r}")

    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        _mark_wan_offline()
        raise OSError(f"DNS lookup failed for {host!r} (internet may be offline): {exc}") from exc

    if not infos:
        raise OSError(f"No DNS records returned for {host!r}")

    validated_ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        ip_str = str(sockaddr[0])
        if _is_forbidden_ip(ip_str):
            raise SSRFBlockedError(f"Hostname {host!r} resolved to blocked private/LAN IP {ip_str}")
        if ip_str not in validated_ips:
            validated_ips.append(ip_str)

    return _build_pinned_target(
        original_url=cleaned,
        scheme=scheme,
        host=host,
        port=port,
        pinned_ip=validated_ips[0],
        path=parsed.path,
        query=parsed.query,
    )


def validate_public_http_url(url: str) -> str:
    """Validate `http(s)://` URL and verify all resolved A/AAAA records are public global WAN IPs."""
    return resolve_public_http_target(url).original_url


def _build_pinned_get_request(client: httpx.Client, target: PinnedPublicTarget) -> httpx.Request:
    extensions: dict[str, Any] = {}
    if target.scheme == "https":
        extensions["sni_hostname"] = target.host
    return client.build_request(
        "GET",
        target.pinned_url,
        headers={"Host": target.host_header},
        extensions=extensions,
    )


def _mark_wan_offline() -> None:
    global _OFFLINE_UNTIL_MONOTONIC, _OFFLINE_STRIKES
    with _CIRCUIT_LOCK:
        _OFFLINE_STRIKES = min(_OFFLINE_STRIKES + 1, 4)
        backoff = min(20.0 * (2 ** (_OFFLINE_STRIKES - 1)), 180.0)
        _OFFLINE_UNTIL_MONOTONIC = time.monotonic() + backoff


def _mark_wan_online() -> None:
    global _OFFLINE_UNTIL_MONOTONIC, _OFFLINE_STRIKES
    with _CIRCUIT_LOCK:
        _OFFLINE_UNTIL_MONOTONIC = 0.0
        _OFFLINE_STRIKES = 0


def wan_circuit_open() -> bool:
    with _CIRCUIT_LOCK:
        return time.monotonic() < _OFFLINE_UNTIL_MONOTONIC


class MultiProviderWebSearcher:
    """Opportunistic search client supporting Exa, Brave, Kagi, and DuckDuckGo HTML fallback."""

    def __init__(self) -> None:
        self._exa_key = os.environ.get("EXA_API_KEY", "").strip()
        self._brave_key = (
            os.environ.get("BRAVE_API_KEY", "").strip()
            or os.environ.get("BRAVE_SEARCH_API_KEY", "").strip()
            or os.environ.get("BRAVE_SEARCH_TOKEN", "").strip()
        )
        self._kagi_key = (
            os.environ.get("KAGI_API_KEY", "").strip()
            or os.environ.get("KAGI_SEARCH_API_KEY", "").strip()
        )

    @property
    def has_configured_provider(self) -> bool:
        return bool(self._exa_key or self._brave_key or self._kagi_key)

    def search(
        self,
        query: str,
        *,
        provider: str = "auto",
        num_results: int = 6,
        bypass_circuit: bool = False,
    ) -> dict[str, Any]:
        q = query.strip()
        if not q:
            return {"query": query, "online": True, "provider": "none", "results": []}
        if not bypass_circuit and wan_circuit_open():
            return {
                "query": q,
                "online": False,
                "provider": "offline-circuit-breaker",
                "results": [],
                "note": "WAN recently unreachable; relying on offline /corpus manuals and ZIMs.",
            }

        limit = max(1, min(int(num_results), 12))
        req_prov = provider.strip().lower() or "auto"
        order: list[str]
        if req_prov in {"exa", "brave", "kagi", "duckduckgo"}:
            order = [req_prov]
        else:
            order = []
            if self._exa_key:
                order.append("exa")
            if self._brave_key:
                order.append("brave")
            if self._kagi_key:
                order.append("kagi")
            order.append("duckduckgo")

        errors: list[str] = []
        timeout = httpx.Timeout(6.0, connect=2.0)
        try:
            with httpx.Client(
                follow_redirects=False,
                timeout=timeout,
                headers={"User-Agent": DEFAULT_FETCH_USER_AGENT},
            ) as client:
                for prov in order:
                    try:
                        hits = self._run_provider(client, prov, q, limit)
                        _mark_wan_online()
                        if hits:
                            return {
                                "query": q,
                                "online": True,
                                "provider": prov,
                                "results": [
                                    {
                                        "title": h.title,
                                        "url": h.url,
                                        "snippet": h.snippet,
                                        "provider": h.provider,
                                    }
                                    for h in hits
                                ],
                            }
                    except (httpx.TimeoutException, httpx.ConnectError, OSError) as exc:
                        _mark_wan_offline()
                        return {
                            "query": q,
                            "online": False,
                            "provider": "offline",
                            "results": [],
                            "note": f"WAN unreachable or timed out ({exc}); use offline /corpus manuals.",
                        }
                    except Exception as exc:
                        errors.append(f"{prov}: {exc}")
        except Exception as exc:
            errors.append(str(exc))

        return {
            "query": q,
            "online": True,
            "provider": req_prov,
            "results": [],
            "errors": errors,
        }

    def _run_provider(
        self,
        client: httpx.Client,
        prov: str,
        query: str,
        limit: int,
    ) -> list[WebSearchHit]:
        if prov == "exa":
            if not self._exa_key:
                raise RuntimeError("EXA_API_KEY not set")
            resp = client.post(
                "https://api.exa.ai/search",
                headers={"x-api-key": self._exa_key, "Content-Type": "application/json"},
                json={
                    "query": query,
                    "type": "auto",
                    "numResults": limit,
                    "contents": {"text": {"maxCharacters": 2200}},
                },
            )
            resp.raise_for_status()
            data = resp.json()
            out: list[WebSearchHit] = []
            for item in data.get("results", []):
                url = str(item.get("url") or "").strip()
                if not url:
                    continue
                title = str(item.get("title") or url).strip()
                txt = str(item.get("text") or item.get("snippet") or "").strip()
                snippet = re.sub(r"\s+", " ", txt)[:1600]
                out.append(WebSearchHit(title=title, url=url, snippet=snippet, provider="exa"))
            return out

        if prov == "brave":
            if not self._brave_key:
                raise RuntimeError("BRAVE_API_KEY not set")
            resp = client.get(
                "https://api.search.brave.com/res/v1/web/search",
                headers={
                    "Accept": "application/json",
                    "X-Subscription-Token": self._brave_key,
                },
                params={"q": query, "count": limit},
            )
            resp.raise_for_status()
            data = resp.json()
            out = []
            for item in (data.get("web") or {}).get("results", []):
                url = str(item.get("url") or "").strip()
                if not url:
                    continue
                title = str(item.get("title") or url).strip()
                desc = html.unescape(re.sub(r"<[^>]+>", "", str(item.get("description") or "")))
                extra = " ".join(
                    html.unescape(re.sub(r"<[^>]+>", "", str(s)))
                    for s in (item.get("extra_snippets") or [])[:2]
                )
                snippet = re.sub(r"\s+", " ", f"{desc} {extra}").strip()[:1400]
                out.append(WebSearchHit(title=title, url=url, snippet=snippet, provider="brave"))
            return out

        if prov == "kagi":
            if not self._kagi_key:
                raise RuntimeError("KAGI_API_KEY not set")
            for endpoint in (
                "https://kagi.com/api/v0/search",
                "https://kagi.com/api/v0/enrich/web",
            ):
                resp = client.get(
                    endpoint,
                    headers={"Authorization": f"Bot {self._kagi_key}"},
                    params={"q": query, "limit": limit},
                )
                if resp.status_code in {401, 403} and endpoint.endswith("/search"):
                    continue
                resp.raise_for_status()
                data = resp.json()
                out = []
                for item in data.get("data", []):
                    if int(item.get("t", 0)) != 0:
                        continue
                    url = str(item.get("url") or "").strip()
                    if not url:
                        continue
                    title = str(item.get("title") or url).strip()
                    snippet = re.sub(r"\s+", " ", str(item.get("snippet") or "")).strip()[:1200]
                    out.append(WebSearchHit(title=title, url=url, snippet=snippet, provider="kagi"))
                if out:
                    return out
            return []

        if prov == "duckduckgo":
            resp = client.post("https://html.duckduckgo.com/html/", data={"q": query})
            resp.raise_for_status()
            out = []
            for m in re.finditer(
                r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?'
                r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>',
                resp.text,
                flags=re.DOTALL | re.IGNORECASE,
            ):
                href, raw_t, raw_s = m.groups()
                url = html.unescape(href)
                title = html.unescape(re.sub(r"<[^>]+>", "", raw_t)).strip()
                snippet = html.unescape(re.sub(r"<[^>]+>", "", raw_s)).strip()
                if url.startswith(("http://", "https://")):
                    out.append(
                        WebSearchHit(
                            title=title or url,
                            url=url,
                            snippet=re.sub(r"\s+", " ", snippet)[:1000],
                            provider="duckduckgo",
                        )
                    )
                if len(out) >= limit:
                    break
            return out

        raise ValueError(f"Unsupported provider {prov!r}")


def _strip_html_to_text_and_links(raw_html: str, base_url: str) -> tuple[str, str, list[dict[str, str]]]:
    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.I | re.S)
    title = html.unescape(re.sub(r"\s+", " ", title_m.group(1))).strip() if title_m else base_url

    links: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for href_m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', raw_html, re.I | re.S):
        raw_href, raw_label = href_m.groups()
        resolved = urllib.parse.urljoin(base_url, html.unescape(raw_href.strip()))
        if not resolved.startswith(("http://", "https://")) or resolved in seen_urls:
            continue
        seen_urls.add(resolved)
        label = html.unescape(re.sub(r"<[^>]+>", " ", raw_label))
        label = re.sub(r"\s+", " ", label).strip()[:120] or resolved
        links.append({"text": label, "url": resolved})

    cleaned = re.sub(r"<(script|style|svg|noscript)\b[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    cleaned = re.sub(r"<(br|p|div|li|tr|h[1-6])\b[^>]*>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    text = html.unescape(cleaned)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    body = "\n".join(ln for ln in lines if ln)[:18_000]
    links.sort(key=lambda x: 0 if x["url"].lower().split("?")[0].endswith(".pdf") else 1)
    return title, body, links[:45]


def browse_webpage_interactive(
    url: str,
    *,
    playwright_ws_url: str = "",
    click_selector: str = "",
    fill_selector: str = "",
    fill_text: str = "",
    wait_ms: int = 1500,
) -> dict[str, Any]:
    """Render a JS webpage via remote Playwright Chromium (with optional fill/click) and extract links."""
    safe_url = validate_public_http_url(url)
    ws_url = (playwright_ws_url or os.environ.get("PLAYWRIGHT_WS_URL", "")).strip()
    clamped_wait = max(200, min(int(wait_ms), 10_000))

    if safe_url.lower().split("?")[0].endswith(".pdf"):
        return {
            "url": safe_url,
            "final_url": safe_url,
            "engine": "direct-pdf-detected",
            "title": Path(urllib.parse.urlparse(safe_url).path).name or "PDF Document",
            "content": (
                "This URL points directly to a PDF file. Call `save_to_offgrid_library` with "
                f"`source_url={safe_url!r}` and a `.pdf` filename to download and index it locally."
            ),
            "pdf_links": [{"text": "Direct PDF", "url": safe_url}],
            "links": [{"text": "Direct PDF", "url": safe_url}],
        }

    if not _BROWSE_SEMAPHORE.acquire(blocking=False):
        raise BrowseConcurrencyError(
            "Maximum concurrent headless browser sessions (2) active; retry in a few seconds."
        )

    try:
        if ws_url:
            try:
                from playwright.sync_api import sync_playwright

                with sync_playwright() as pw:
                    browser = pw.chromium.connect(ws_url, timeout=6000)
                    context = browser.new_context(
                        user_agent=DEFAULT_FETCH_USER_AGENT,
                        viewport={"width": 1366, "height": 900},
                        accept_downloads=False,
                        service_workers="block",
                    )

                    def _guard_route(route: Any) -> None:
                        r_url = str(route.request.url)
                        if r_url.startswith(("data:", "blob:", "about:")):
                            route.continue_()
                            return
                        try:
                            validate_public_http_url(r_url)
                            route.continue_()
                        except Exception:
                            route.abort()

                    context.route("**/*", _guard_route)
                    if hasattr(context, "route_web_socket"):
                        context.route_web_socket("**/*", lambda ws: ws.close())

                    page = context.new_page()
                    redirect_ssrf_errors: list[SSRFBlockedError] = []

                    def _check_response_url(resp: Any) -> None:
                        try:
                            r_u = str(resp.url)
                            if r_u.startswith(("http://", "https://")):
                                validate_public_http_url(r_u)
                        except SSRFBlockedError as exc:
                            redirect_ssrf_errors.append(exc)

                    page.on("response", _check_response_url)
                    try:
                        page.goto(safe_url, wait_until="domcontentloaded", timeout=20_000)
                        if redirect_ssrf_errors:
                            raise redirect_ssrf_errors[0]
                        validate_public_http_url(page.url)
                        page.wait_for_timeout(clamped_wait)

                        if fill_selector.strip():
                            loc = page.locator(fill_selector.strip()).first
                            loc.fill(fill_text, timeout=6000)
                            if not click_selector.strip():
                                loc.press("Enter", timeout=6000)
                                page.wait_for_timeout(clamped_wait)

                        if click_selector.strip():
                            page.locator(click_selector.strip()).first.click(timeout=6000)
                            page.wait_for_timeout(clamped_wait)

                        if redirect_ssrf_errors:
                            raise redirect_ssrf_errors[0]
                        final_url = validate_public_http_url(page.url)
                        title = page.title() or final_url
                        body_text = str(
                            page.evaluate(
                                """() => {
                                    const el = document.body;
                                    return el ? el.innerText : '';
                                }"""
                            )
                            or ""
                        ).strip()[:18_000]
                        raw_links: list[dict[str, str]] = page.evaluate(
                            """() => {
                                const out = [];
                                const seen = new Set();
                                for (const a of Array.from(document.querySelectorAll('a[href]'))) {
                                    const href = a.href || '';
                                    if (!/^https?:\\/\\//.test(href) || seen.has(href)) continue;
                                    seen.add(href);
                                    const aria = a.getAttribute('aria-label');
                                    const raw = a.innerText || aria || a.title || href;
                                    const txt = raw.replace(/\\s+/g, ' ').trim().slice(0, 120);
                                    out.push({text: txt || href, url: href});
                                }
                                return out;
                            }"""
                        )
                    finally:
                        context.close()
                        browser.close()

                _mark_wan_online()
                pdf_links = [
                    lnk for lnk in raw_links if lnk["url"].lower().split("?")[0].endswith(".pdf")
                ][:20]
                other_links = [
                    lnk for lnk in raw_links if not lnk["url"].lower().split("?")[0].endswith(".pdf")
                ][:35]
                return {
                    "url": safe_url,
                    "final_url": final_url,
                    "engine": "playwright-chromium",
                    "title": title,
                    "content": body_text,
                    "pdf_links": pdf_links,
                    "links": [*pdf_links, *other_links],
                }
            except SSRFBlockedError:
                raise
            except Exception as pw_exc:
                fallback_note = f"Playwright fallback to HTTP client ({pw_exc})"
        else:
            fallback_note = "PLAYWRIGHT_WS_URL unset; used HTTP client"

        # Bounded-size streaming HTTP fallback (checking every redirect hop against SSRF guard)
        with httpx.Client(
            follow_redirects=False,
            timeout=httpx.Timeout(10.0, connect=2.5),
            headers={"User-Agent": DEFAULT_FETCH_USER_AGENT},
        ) as client:
            cur = safe_url
            raw_bytes = b""
            ctype = ""
            fetched = False
            for _ in range(6):
                target = resolve_public_http_target(cur)
                req = _build_pinned_get_request(client, target)
                resp = client.send(req, stream=True)
                try:
                    if resp.status_code in {301, 302, 303, 307, 308} and "location" in resp.headers:
                        cur = urllib.parse.urljoin(target.original_url, resp.headers["location"])
                        continue
                    resp.raise_for_status()
                    ctype = resp.headers.get("content-type", "").lower()
                    chunks: list[bytes] = []
                    seen_bytes = 0
                    for chunk in resp.iter_bytes(65536):
                        chunks.append(chunk)
                        seen_bytes += len(chunk)
                        if seen_bytes >= MAX_FALLBACK_HTML_BYTES:
                            break
                    raw_bytes = b"".join(chunks)
                    fetched = True
                    break
                finally:
                    resp.close()
            if not fetched:
                raise RuntimeError("Exceeded maximum HTTP redirects (6)")

            _mark_wan_online()
            if "application/pdf" in ctype or raw_bytes[:5] == b"%PDF-":
                return {
                    "url": safe_url,
                    "final_url": cur,
                    "engine": "http-pdf-detected",
                    "title": Path(urllib.parse.urlparse(cur).path).name or "PDF Document",
                    "content": (
                        "This URL returned a PDF binary. Call `save_to_offgrid_library` with "
                        f"`source_url={cur!r}` and a `.pdf` filename to save and index it locally."
                    ),
                    "pdf_links": [{"text": "Direct PDF", "url": cur}],
                    "links": [{"text": "Direct PDF", "url": cur}],
                }
            decoded = raw_bytes.decode("utf-8", errors="replace")
            title, body, links = _strip_html_to_text_and_links(decoded, cur)
            pdfs = [lnk for lnk in links if lnk["url"].lower().split("?")[0].endswith(".pdf")]
            return {
                "url": safe_url,
                "final_url": cur,
                "engine": "httpx-fallback",
                "note": fallback_note,
                "title": title,
                "content": body,
                "pdf_links": pdfs,
                "links": links,
            }
    finally:
        _BROWSE_SEMAPHORE.release()


def infer_custom_manual_filename(
    source_url: str,
    *,
    title: str = "",
    custom_dir: Path | None = None,
) -> str:
    """Derive a clean, non-colliding `.pdf`/`.md`/`.txt` filename for a browser URL import."""
    parsed = urllib.parse.urlsplit(source_url.strip())
    raw_leaf = Path(urllib.parse.unquote(parsed.path)).name
    raw_ext = Path(raw_leaf).suffix.lower()
    ext = raw_ext if raw_ext in {".pdf", ".md", ".txt"} else ".pdf"

    generic_stems = {"", "content", "download", "file", "index", "document", "pdf", "view"}
    if title.strip():
        base_stem = re.sub(r"[^A-Za-z0-9._-]+", "-", title.strip().lower()).strip("-._")[:80]
    else:
        leaf_stem = Path(raw_leaf).stem if raw_ext in {".pdf", ".md", ".txt"} else raw_leaf
        clean_leaf = re.sub(r"[^A-Za-z0-9._-]+", "-", leaf_stem).strip("-._")[:80]
        base_stem = "" if clean_leaf.lower() in generic_stems else clean_leaf

    if not base_stem:
        short_h = hashlib.sha256(source_url.strip().encode("utf-8")).hexdigest()[:8]
        base_stem = f"manual-{short_h}"

    candidate = f"{base_stem}{ext}"
    if custom_dir is not None and custom_dir.is_dir():
        idx = 2
        while (custom_dir / candidate).exists():
            candidate = f"{base_stem}-{idx}{ext}"
            idx += 1
    return candidate


def save_document_to_custom_library(
    corpus_root: Path,
    *,
    filename: str,
    source_url: str = "",
    markdown_content: str = "",
    http_client: httpx.Client | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Download a public `.pdf`/`.md` URL or write `.md` content into `local_custom_pdfs/` exclusively."""
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", filename.strip()).strip("-._")
    ext = Path(safe_name).suffix.lower()
    if not safe_name or ext not in {".pdf", ".md", ".txt"}:
        raise ValueError("`filename` must be a safe name ending in `.pdf`, `.md`, or `.txt`")

    custom_dir = (corpus_root.resolve() / "pdfs" / "local_custom_pdfs").resolve()
    custom_dir.mkdir(parents=True, exist_ok=True)
    dest = (custom_dir / safe_name).resolve()
    if not dest.is_relative_to(custom_dir):
        raise ValueError(f"Invalid target filename: {filename!r}")
    if dest.exists():
        raise ValueError(
            f"{dest.name!r} already exists in local_custom_pdfs; choose a unique filename"
        )

    has_url = bool(source_url.strip())
    has_md = bool(markdown_content.strip())
    if has_url == has_md:
        raise ValueError("Provide exactly one of `source_url` or `markdown_content`")

    part = dest.with_name(f".{dest.name}.part.{os.getpid()}.{int(time.time() * 1000)}")
    total_bytes = 0
    owns_client = http_client is None
    try:
        if has_url:
            cur = source_url.strip()
            downloaded = False
            client = http_client or httpx.Client(
                follow_redirects=False,
                timeout=httpx.Timeout(90.0, connect=5.0),
                headers={"User-Agent": DEFAULT_FETCH_USER_AGENT},
            )
            try:
                for _ in range(6):
                    target = resolve_public_http_target(cur)
                    req = _build_pinned_get_request(client, target)
                    resp = client.send(req, stream=True)
                    try:
                        if resp.status_code in {301, 302, 303, 307, 308} and "location" in resp.headers:
                            cur = urllib.parse.urljoin(target.original_url, resp.headers["location"])
                            continue
                        resp.raise_for_status()
                        cl_hdr = (resp.headers.get("content-length") or "").strip()
                        expected_bytes = int(cl_hdr) if cl_hdr.isdigit() else 0
                        if expected_bytes > MAX_CUSTOM_DOWNLOAD_BYTES:
                            raise ValueError("File exceeds 150 MiB safety limit")
                        last_emit = 0.0
                        if progress_cb is not None:
                            progress_cb(0, expected_bytes)
                        with part.open("wb") as fh:
                            for chunk in resp.iter_bytes(1024 * 1024):
                                if not chunk:
                                    continue
                                total_bytes += len(chunk)
                                if total_bytes > MAX_CUSTOM_DOWNLOAD_BYTES:
                                    raise ValueError("File exceeds 150 MiB safety limit")
                                fh.write(chunk)
                                if progress_cb is not None:
                                    now_t = time.monotonic()
                                    if now_t - last_emit >= 0.2:
                                        progress_cb(total_bytes, expected_bytes)
                                        last_emit = now_t
                        if progress_cb is not None:
                            progress_cb(total_bytes, expected_bytes or total_bytes)
                        downloaded = True
                        break
                    finally:
                        resp.close()
            finally:
                if owns_client:
                    client.close()
            if not downloaded:
                raise ValueError("Exceeded maximum HTTP redirects (6) while downloading document")
            if ext == ".pdf":
                verify_magic_header(part, dest.name)
            else:
                with part.open("rb") as rfh:
                    head = rfh.read(512)
                if _HTML_SNIFF_RE.match(head):
                    raise ValueError(
                        "Source URL returned an HTML web page rather than Markdown/plain text; "
                        "use `browse_webpage` to inspect it or save a `.pdf` URL"
                    )
        else:
            if ext == ".pdf":
                raise ValueError("Use `.md` or `.txt` filename when saving `markdown_content`")
            encoded = (markdown_content.strip() + "\n").encode("utf-8")
            if len(encoded) > 10 * 1024 * 1024:
                raise ValueError("Markdown content exceeds 10 MiB limit")
            part.write_bytes(encoded)
            total_bytes = len(encoded)

        part.chmod(0o644)
        try:
            os.link(part, dest)
        except FileExistsError as exc:
            raise ValueError(
                f"{dest.name!r} already exists in local_custom_pdfs; choose a new filename"
            ) from exc
    finally:
        part.unlink(missing_ok=True)

    return {
        "saved": True,
        "filename": dest.name,
        "size_bytes": total_bytes,
        "url_in_emergency_portal": f"/emergency/pdfs/local_custom_pdfs/{dest.name}",
        "indexing_note": (
            "Saved into local_custom_pdfs; stormlamp-watch.path automatically indexes new "
            "files in the background (~5-60s depending on PDF page count)."
        ),
    }


def save_custom_zim_from_url(
    corpus_root: Path,
    *,
    source_url: str,
    filename: str = "",
    http_client: httpx.Client | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Stream a public `.zim` URL into `zims/local_custom_zims/` with SSRF & magic-header checks."""
    cleaned_url = source_url.strip()
    if not cleaned_url:
        raise ValueError("ZIM download URL cannot be empty")

    if filename.strip():
        raw_name = filename.strip()
    else:
        url_leaf = Path(urllib.parse.unquote(urllib.parse.urlsplit(cleaned_url).path)).name
        raw_name = url_leaf or f"custom-{hashlib.sha256(cleaned_url.encode('utf-8')).hexdigest()[:8]}.zim"
        # Strip trailing `_YYYY-MM[a]` snapshot suffix so future updates replace in place cleanly
        raw_name = re.sub(r"_\d{4}-\d{2}[a-z]?\.zim$", ".zim", raw_name, flags=re.IGNORECASE)

    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_name).strip("-._")
    if not safe_name.lower().endswith(".zim"):
        safe_name = f"{safe_name}.zim"
    if len(safe_name) < 5:
        raise ValueError("Target filename must be a valid `.zim` name")

    zims_dir = (corpus_root.resolve() / "zims").resolve()
    zims_custom_dir = (zims_dir / "local_custom_zims").resolve()
    zims_custom_dir.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        zims_dir.chmod(0o755)
        zims_custom_dir.chmod(0o755)
    dest = (zims_custom_dir / safe_name).resolve()
    if not dest.is_relative_to(zims_custom_dir):
        raise ValueError(f"Invalid target ZIM filename: {filename!r}")

    part = dest.with_name(f".{dest.name}.part.{os.getpid()}.{int(time.time() * 1000)}")
    total_bytes = 0
    owns_client = http_client is None
    client = http_client or httpx.Client(
        follow_redirects=False,
        timeout=httpx.Timeout(180.0, connect=10.0),
        headers={"User-Agent": DEFAULT_FETCH_USER_AGENT},
    )
    try:
        cur = cleaned_url
        downloaded = False
        for _ in range(6):
            target = resolve_public_http_target(cur)
            req = _build_pinned_get_request(client, target)
            resp = client.send(req, stream=True)
            try:
                if resp.status_code in {301, 302, 303, 307, 308} and "location" in resp.headers:
                    cur = urllib.parse.urljoin(target.original_url, resp.headers["location"])
                    continue
                resp.raise_for_status()
                cl_hdr = (resp.headers.get("content-length") or "").strip()
                expected_bytes = int(cl_hdr) if cl_hdr.isdigit() else 0
                if expected_bytes > MAX_CUSTOM_ZIM_DOWNLOAD_BYTES:
                    raise ValueError("ZIM archive exceeds 120 GiB safety limit")
                last_emit = 0.0
                if progress_cb is not None:
                    progress_cb(0, expected_bytes)
                with part.open("wb") as fh:
                    for chunk in resp.iter_bytes(1024 * 1024):
                        if not chunk:
                            continue
                        total_bytes += len(chunk)
                        if total_bytes > MAX_CUSTOM_ZIM_DOWNLOAD_BYTES:
                            raise ValueError("ZIM archive exceeds 120 GiB safety limit")
                        fh.write(chunk)
                        if progress_cb is not None:
                            now_t = time.monotonic()
                            if now_t - last_emit >= 0.25:
                                progress_cb(total_bytes, expected_bytes)
                                last_emit = now_t
                if progress_cb is not None:
                    progress_cb(total_bytes, expected_bytes or total_bytes)
                downloaded = True
                break
            finally:
                resp.close()
        if not downloaded:
            raise ValueError("Exceeded maximum HTTP redirects (6) while downloading ZIM archive")

        verify_magic_header(part, dest.name)
        part.chmod(0o644)
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)
        if owns_client:
            client.close()

    return {
        "saved": True,
        "filename": dest.name,
        "zim_id": dest.stem,
        "path": str(dest),
        "size_bytes": total_bytes,
    }


# Shown to the person uploading in the browser, so these avoid folder names, backticks and
# byte units they would not recognise.
UPLOAD_TOO_LARGE_MESSAGE = "That file is larger than the 150 MB limit."


def _upload_duplicate_message(name: str) -> str:
    return (
        f"\u201c{name}\u201d is already in your library. Rename the file and upload it again, "
        "or remove the existing one first."
    )


def save_uploaded_bytes_to_custom_library(
    corpus_root: Path,
    *,
    filename: str,
    raw_bytes: bytes,
) -> dict[str, Any]:
    """Validate and atomically store uploaded `.pdf`/`.md`/`.txt` bytes into `local_custom_pdfs/`."""
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", filename.strip()).strip("-._")
    ext = Path(safe_name).suffix.lower()
    if not safe_name or ext not in {".pdf", ".md", ".txt"}:
        raise ValueError(
            "That file type can't be added. Choose a PDF (.pdf), Markdown (.md) or "
            "plain-text (.txt) file."
        )
    if not raw_bytes:
        raise ValueError("That file is empty.")
    if len(raw_bytes) > MAX_CUSTOM_DOWNLOAD_BYTES:
        raise ValueError(UPLOAD_TOO_LARGE_MESSAGE)

    custom_dir = (corpus_root.resolve() / "pdfs" / "local_custom_pdfs").resolve()
    custom_dir.mkdir(parents=True, exist_ok=True)
    dest = (custom_dir / safe_name).resolve()
    if not dest.is_relative_to(custom_dir):
        raise ValueError(f"Invalid target filename: {filename!r}")
    if dest.exists():
        raise ValueError(_upload_duplicate_message(dest.name))

    part = dest.with_name(f".{dest.name}.part.{os.getpid()}.{int(time.time() * 1000)}")
    try:
        if ext == ".pdf":
            part.write_bytes(raw_bytes)
            try:
                verify_magic_header(part, dest.name)
            except VerificationError as exc:
                raise ValueError(
                    "That file is named .pdf but is not a PDF. Export or save it as a PDF and "
                    "try again."
                ) from exc
        else:
            if len(raw_bytes) > 10 * 1024 * 1024:
                raise ValueError("Text and Markdown files can be at most 10 MB.")
            try:
                decoded = raw_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError(
                    "That text file could not be read. Save it as plain text (UTF-8) and try again."
                ) from exc
            if not decoded.strip():
                raise ValueError("That file has no text in it.")
            normalized = (decoded.rstrip() + "\n").encode("utf-8")
            part.write_bytes(normalized)

        total_bytes = part.stat().st_size
        part.chmod(0o644)
        try:
            os.link(part, dest)
        except FileExistsError as exc:
            raise ValueError(_upload_duplicate_message(dest.name)) from exc
    finally:
        part.unlink(missing_ok=True)

    return {
        "saved": True,
        "filename": dest.name,
        "size_bytes": total_bytes,
        "url_in_emergency_portal": f"/emergency/pdfs/local_custom_pdfs/{dest.name}",
    }

