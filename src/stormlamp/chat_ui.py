"""Zero-CDN native AI Chat (/emergency/chat) and Settings & Admin (/emergency/admin) UI.

Integrates directly with Stormlamp's warm-stone theme, shared site header, server-synced
SQLite household profiles and chat threads, streaming SSE `/emergency/chat/api/completions`,
collapsible `<think>` reasoning, `.webp` manual diagram scans, phone camera photo attachments,
and `Sources & Original Manual Pages` drawers.
"""

from __future__ import annotations

import html

from stormlamp.ui_theme import BASE_THEME_CSS, render_site_header

_CHAT_CSS = """
  .chat-layout {
    display: grid;
    grid-template-columns: 265px minmax(0, 1fr);
    gap: 0.85rem;
    align-items: start;
  }
  .chat-side {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.85rem;
    position: static;
    align-self: start;
    min-width: 0;
  }
  .side-toggle-btn {
    display: none;
  }
  .side-lbl {
    font-size: 0.74rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
    margin: 0 0 0.45rem;
  }
  .profile-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
    margin-bottom: 0.5rem;
  }
  .prof-pill {
    display: inline-flex;
    align-items: center;
    min-height: 36px;
    padding: 0.25rem 0.65rem;
    border-radius: 999px;
    border: 1px solid var(--line-strong);
    background: var(--subtle);
    color: var(--ink);
    font-size: 0.82rem;
    font-weight: 600;
    cursor: pointer;
    font-family: inherit;
  }
  .prof-pill:hover {
    border-color: var(--accent);
    color: var(--accent);
  }
  .prof-pill.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }
  .prof-add-btn {
    background: var(--card);
    border-style: dashed;
    color: var(--accent);
  }
  .prof-add-box {
    display: flex;
    gap: 0.35rem;
    margin-bottom: 0.65rem;
  }
  .prof-add-box[hidden] { display: none; }
  .prof-add-box input {
    flex: 1 1 auto;
    min-width: 0;
    min-height: 36px;
    padding: 0.3rem 0.55rem;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    font-size: 0.84rem;
    font-family: inherit;
    background: var(--card);
    color: var(--ink);
  }
  .side-sep {
    border: 0;
    border-top: 1px solid var(--line);
    margin: 0.7rem 0;
  }
  .new-chat-btn {
    width: 100%;
    min-height: 38px;
    margin-bottom: 0.6rem;
  }
  .thread-list {
    list-style: none;
    margin: 0;
    padding: 0;
    max-height: 52vh;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
  }
  .thread-item {
    border: 1px solid transparent;
    border-radius: 8px;
    background: transparent;
    transition: background 0.1s, border-color 0.1s;
  }
  .thread-item:hover {
    background: var(--subtle);
  }
  .thread-item.active {
    background: var(--accent-soft);
    border-color: #cbd9ec;
  }
  .thread-select {
    width: 100%;
    text-align: left;
    border: 0;
    background: transparent;
    padding: 0.48rem 0.6rem;
    cursor: pointer;
    font-family: inherit;
    color: var(--ink);
    display: block;
  }
  .thread-title {
    display: block;
    font-size: 0.85rem;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .thread-meta {
    display: block;
    font-size: 0.74rem;
    color: var(--muted);
    margin-top: 0.1rem;
  }
  .thread-actions {
    display: flex;
    gap: 0.3rem;
    padding: 0 0.55rem 0.45rem;
    flex-wrap: wrap;
  }
  .mini-act {
    border: 1px solid var(--line-strong);
    background: var(--card);
    color: var(--muted);
    border-radius: 6px;
    font-size: 0.74rem;
    font-weight: 600;
    min-height: 32px;
    padding: 0.15rem 0.5rem;
    cursor: pointer;
    font-family: inherit;
  }
  .mini-act:hover {
    color: var(--accent);
    border-color: var(--accent);
  }
  .mini-act.danger {
    color: var(--danger-ink);
    border-color: #fca5a5;
    background: var(--danger-bg);
  }
  .ro-note {
    margin-top: 0.55rem;
    padding: 0.45rem 0.6rem;
    border-radius: 7px;
    background: var(--warn-bg);
    border-left: 3px solid var(--warn-line);
    color: var(--warn-ink);
    font-size: 0.78rem;
  }
  .ro-note[hidden] { display: none; }

  .chat-main {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    display: flex;
    flex-direction: column;
    min-height: 68vh;
    min-width: 0;
  }
  .chat-toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.55rem 0.85rem;
    flex-wrap: wrap;
    padding: 0.7rem 0.95rem;
    border-bottom: 1px solid var(--line);
    background: var(--subtle);
    border-radius: var(--radius) var(--radius) 0 0;
  }
  .model-bar {
    display: flex;
    align-items: center;
    gap: 0.45rem;
    flex-wrap: wrap;
    flex: 1 1 220px;
    min-width: 0;
  }
  .model-bar label {
    font-size: 0.8rem;
    font-weight: 700;
    color: var(--muted);
  }
  .model-select {
    flex: 1 1 140px;
    min-width: 0;
    min-height: 36px;
    max-width: min(440px, 100%);
    padding: 0.3rem 0.55rem;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    background: var(--card);
    color: var(--ink);
    font-size: 0.84rem;
    font-weight: 600;
    font-family: inherit;
  }
  .mode-badge {
    font-size: 0.74rem;
    font-weight: 700;
    padding: 0.18rem 0.5rem;
    border-radius: 999px;
    background: var(--accent-soft);
    color: var(--accent);
    border: 1px solid #cbd9ec;
  }
  .mode-badge.warn {
    background: var(--warn-bg);
    color: var(--warn-ink);
    border-color: #f5d87d;
  }
  .toolbar-right {
    display: flex;
    align-items: center;
    gap: 0.65rem;
    flex-wrap: wrap;
  }
  .depth-switch {
    display: inline-flex;
    align-items: center;
    background: var(--card);
    border: 1px solid var(--line-strong);
    border-radius: 8px;
    padding: 2px;
    gap: 2px;
  }
  .depth-btn {
    border: 0;
    background: transparent;
    color: var(--muted);
    font-family: inherit;
    font-size: 0.79rem;
    font-weight: 700;
    min-height: 32px;
    padding: 0.18rem 0.65rem;
    border-radius: 6px;
    cursor: pointer;
  }
  .depth-btn:hover {
    color: var(--accent);
  }
  .depth-btn.active {
    background: var(--accent);
    color: #ffffff;
  }
  .ctx-toggle {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    font-size: 0.81rem;
    font-weight: 600;
    color: var(--ink);
    cursor: pointer;
    min-height: 36px;
  }
  .ctx-toggle input {
    width: 16px;
    height: 16px;
    accent-color: var(--accent);
  }
  .safety-banner {
    padding: 0.5rem 0.95rem;
    background: var(--warn-bg);
    border-bottom: 1px solid #f5d87d;
    color: var(--warn-ink);
    font-size: 0.81rem;
  }
  .safety-banner[hidden] { display: none; }

  .chat-stream {
    flex: 1 1 auto;
    padding: 1rem;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
  }
  .empty-state {
    margin: auto 0;
    padding: 0.6rem 0.2rem;
  }
  .empty-state h2 {
    margin: 0 0 0.3rem;
    font-size: 1.08rem;
  }
  .empty-state p {
    margin: 0 0 0.85rem;
    font-size: 0.88rem;
    color: var(--muted);
  }
  .starter-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.55rem;
  }
  .starter-btn {
    text-align: left;
    padding: 0.65rem 0.8rem;
    border-radius: 8px;
    border: 1px solid var(--line);
    background: var(--subtle);
    color: var(--ink);
    font-size: 0.85rem;
    font-weight: 600;
    line-height: 1.35;
    cursor: pointer;
    font-family: inherit;
    min-height: 44px;
  }
  .starter-btn:hover {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent);
  }

  .msg-row {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
  }
  .msg-row.user {
    align-items: flex-end;
  }
  .msg-row.assistant {
    align-items: flex-start;
  }
  .msg-role {
    font-size: 0.74rem;
    font-weight: 700;
    color: var(--muted);
    padding: 0 0.2rem;
  }
  .msg-bubble {
    max-width: 92%;
    border-radius: 10px;
    padding: 0.72rem 0.9rem;
    font-size: 0.92rem;
    line-height: 1.5;
    overflow-wrap: anywhere;
  }
  .msg-row.user .msg-bubble {
    background: var(--accent);
    color: #ffffff;
    white-space: pre-wrap;
  }
  .msg-row.assistant .msg-bubble {
    background: var(--subtle);
    border: 1px solid var(--line);
    color: var(--ink);
    width: 100%;
    max-width: 100%;
  }
  .msg-photo {
    display: block;
    max-width: 240px;
    max-height: 200px;
    border-radius: 7px;
    margin-bottom: 0.45rem;
    border: 1px solid rgba(255,255,255,0.25);
  }
  details.think-box {
    margin: 0 0 0.6rem;
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 0.4rem 0.65rem;
    font-size: 0.81rem;
  }
  details.think-box summary {
    cursor: pointer;
    font-weight: 700;
    color: var(--muted);
  }
  details.think-box pre {
    margin: 0.45rem 0 0.1rem;
    white-space: pre-wrap;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.79rem;
    color: var(--muted);
    max-height: 240px;
    overflow-y: auto;
  }
  details.quick-card-preview {
    margin: 0 0 0.65rem;
    background: var(--card);
    border: 1px solid #fecaca;
    border-left: 4px solid var(--brand);
    border-radius: 8px;
    padding: 0.5rem 0.75rem;
    font-size: 0.85rem;
  }
  details.quick-card-preview summary {
    cursor: pointer;
    font-weight: 700;
    color: var(--brand);
    display: flex;
    align-items: center;
    gap: 0.45rem;
    flex-wrap: wrap;
  }
  .qc-badge {
    display: inline-block;
    background: var(--brand);
    color: #ffffff;
    font-size: 0.72rem;
    font-weight: 800;
    padding: 0.08rem 0.4rem;
    border-radius: 4px;
    letter-spacing: 0.03em;
  }
  .qc-tag {
    font-size: 0.75rem;
    font-weight: 600;
    color: var(--muted);
    margin-left: auto;
  }
  .qc-first {
    margin: 0.48rem 0 0.4rem;
    padding: 0.42rem 0.62rem;
    background: var(--accent-soft);
    border-left: 3px solid var(--accent);
    border-radius: 6px;
    color: var(--ink);
    font-weight: 600;
  }
  .qc-steps {
    margin: 0.3rem 0 0.4rem;
    padding-left: 1.25rem;
    color: var(--ink);
  }
  .qc-steps li {
    margin-bottom: 0.2rem;
  }
  .qc-never {
    margin: 0.35rem 0;
    padding: 0.35rem 0.6rem;
    background: var(--danger-bg);
    border-left: 3px solid var(--danger-line);
    border-radius: 5px;
    color: var(--danger-ink);
    font-size: 0.81rem;
  }
  .qc-link {
    display: inline-block;
    margin-top: 0.2rem;
    font-size: 0.8rem;
    font-weight: 700;
    color: var(--accent);
    text-decoration: none;
  }
  .qc-link:hover { text-decoration: underline; }
  .loading-status {
    color: var(--muted);
    font-style: italic;
  }

  .md-out p { margin: 0.4rem 0; }
  .md-out p:first-child { margin-top: 0; }
  .md-out p:last-child { margin-bottom: 0; }
  .md-out h3, .md-out h4 {
    margin: 0.75rem 0 0.3rem;
    font-size: 0.98rem;
    line-height: 1.3;
  }
  .md-out h3:first-child, .md-out h4:first-child { margin-top: 0; }
  .md-out ul, .md-out ol {
    margin: 0.35rem 0 0.5rem;
    padding-left: 1.3rem;
  }
  .md-out li { margin-bottom: 0.22rem; }
  .md-out code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.84em;
    background: var(--card);
    border: 1px solid var(--line);
    padding: 0.08rem 0.3rem;
    border-radius: 4px;
  }
  .md-out pre {
    background: #18181b;
    color: #f4f4f5;
    padding: 0.65rem 0.8rem;
    border-radius: 7px;
    overflow-x: auto;
    font-size: 0.82rem;
    margin: 0.5rem 0;
  }
  .md-out pre code {
    background: transparent;
    border: 0;
    color: inherit;
    padding: 0;
  }
  .md-out blockquote {
    margin: 0.45rem 0;
    padding: 0.45rem 0.75rem;
    background: var(--warn-bg);
    border-left: 3px solid var(--warn-line);
    border-radius: 6px;
    color: var(--warn-ink);
    font-size: 0.86rem;
  }
  .md-out table {
    width: 100%;
    border-collapse: collapse;
    margin: 0.55rem 0;
    font-size: 0.84rem;
    background: var(--card);
  }
  .md-out th, .md-out td {
    border: 1px solid var(--line-strong);
    padding: 0.36rem 0.52rem;
    text-align: left;
    vertical-align: top;
  }
  .md-out th {
    background: var(--subtle);
    font-weight: 700;
  }
  .md-out a {
    color: var(--accent);
    font-weight: 600;
    text-decoration: none;
  }
  .md-out a:hover { text-decoration: underline; }
  .md-scan {
    margin: 0.55rem 0;
    padding: 0.45rem;
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 8px;
    text-align: center;
  }
  .md-scan img {
    max-width: 100%;
    max-height: 420px;
    border-radius: 4px;
  }
  details.sources-drawer {
    margin-top: 0.7rem;
    padding: 0.5rem 0.75rem;
    background: var(--card);
    border: 1px solid var(--line-strong);
    border-left: 3px solid var(--accent);
    border-radius: 7px;
    font-size: 0.84rem;
  }
  details.sources-drawer summary {
    cursor: pointer;
    font-weight: 700;
    color: var(--accent);
  }
  details.sources-drawer ul {
    margin: 0.45rem 0 0.15rem;
    padding-left: 1.15rem;
  }

  .chat-composer {
    border-top: 1px solid var(--line);
    padding: 0.75rem 0.95rem;
    background: var(--card);
    border-radius: 0 0 var(--radius) var(--radius);
  }
  .photo-chip {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.3rem 0.6rem;
    margin-bottom: 0.5rem;
    background: var(--accent-soft);
    border: 1px solid #cbd9ec;
    border-radius: 8px;
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--accent);
  }
  .photo-chip[hidden] { display: none; }
  .photo-chip img {
    width: 34px;
    height: 34px;
    object-fit: cover;
    border-radius: 4px;
  }
  .photo-remove {
    border: 0;
    background: transparent;
    color: var(--danger-ink);
    font-weight: 700;
    font-size: 0.85rem;
    cursor: pointer;
    min-height: 30px;
    padding: 0 0.3rem;
  }
  .composer-row {
    display: flex;
    gap: 0.5rem;
    align-items: flex-end;
  }
  .composer-row textarea {
    flex: 1 1 auto;
    min-height: 46px;
    max-height: 180px;
    resize: vertical;
    padding: 0.55rem 0.75rem;
    border: 1px solid var(--line-strong);
    border-radius: 8px;
    font-family: inherit;
    font-size: 0.94rem;
    color: var(--ink);
    background: var(--card);
    line-height: 1.4;
  }
  .composer-row textarea:focus {
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14);
  }
  .composer-btns {
    display: flex;
    gap: 0.4rem;
    align-items: center;
  }
  .photo-btn, .send-btn {
    min-height: 44px;
  }
  .chat-err {
    margin: 0 0 0.5rem;
    padding: 0.48rem 0.7rem;
    border-radius: 7px;
    background: var(--danger-bg);
    border-left: 3px solid var(--danger-line);
    color: var(--danger-ink);
    font-size: 0.83rem;
  }
  .chat-err[hidden] { display: none; }

  @media (max-width: 760px) {
    .chat-layout {
      grid-template-columns: minmax(0, 1fr);
    }
    .chat-side {
      position: static;
      padding: 0.65rem 0.8rem;
    }
    .side-toggle-btn {
      display: flex;
      width: 100%;
      align-items: center;
      justify-content: space-between;
      min-height: 40px;
      padding: 0.35rem 0.65rem;
      border: 1px solid var(--line-strong);
      border-radius: 7px;
      background: var(--subtle);
      color: var(--ink);
      font-size: 0.85rem;
      font-weight: 700;
      cursor: pointer;
      font-family: inherit;
    }
    .side-collapsible[data-collapsed="1"] {
      display: none;
    }
    .side-collapsible {
      margin-top: 0.65rem;
    }
    .starter-grid {
      grid-template-columns: 1fr;
    }
    .composer-row {
      flex-wrap: wrap;
    }
    .composer-row textarea {
      width: 100%;
      flex-basis: 100%;
    }
    .composer-btns {
      width: 100%;
      justify-content: space-between;
    }
    .send-btn {
      flex: 1 1 auto;
    }
  }
"""

_CHAT_JS = r"""
(function () {
  "use strict";

  const PROFILE_KEY = "stormlamp_chat_profile";
  const PREFILL_KEY = "stormlamp_chat_prefill";
  const DEPTH_KEY = "stormlamp_chat_depth";

  const state = {
    profiles: [],
    activeProfileId: "shared",
    threads: [],
    activeThreadId: "",
    messages: [],
    models: [],
    selectedModel: "",
    defaultModel: "",
    resolvedDefaultModel: "",
    defaultModelSource: "",
    llmMode: "local",
    chatDepth: "fast",
    writable: true,
    streaming: false,
    abortCtrl: null,
    pendingImage: ""
  };

  const els = {
    sideToggle: document.getElementById("side-toggle-btn"),
    sideToggleLbl: document.getElementById("side-toggle-lbl"),
    sideBody: document.getElementById("side-collapsible"),
    profPills: document.getElementById("profile-pills"),
    profAddBox: document.getElementById("prof-add-box"),
    profNameInp: document.getElementById("prof-name-inp"),
    profSaveBtn: document.getElementById("prof-save-btn"),
    profCancelBtn: document.getElementById("prof-cancel-btn"),
    newChatBtn: document.getElementById("btn-new-chat"),
    threadList: document.getElementById("thread-list"),
    roNote: document.getElementById("ro-note"),
    modelSelect: document.getElementById("chat-model"),
    modeBadge: document.getElementById("mode-badge"),
    depthFastBtn: document.getElementById("depth-fast"),
    depthDeepBtn: document.getElementById("depth-deep"),
    ctxCheck: document.getElementById("include-household-ctx"),
    safetyBanner: document.getElementById("safety-banner"),
    stream: document.getElementById("chat-messages"),
    errBox: document.getElementById("chat-err"),
    photoInp: document.getElementById("chat-photo"),
    photoBtn: document.getElementById("btn-photo"),
    photoChip: document.getElementById("photo-chip"),
    photoThumb: document.getElementById("photo-thumb"),
    photoRemove: document.getElementById("photo-remove"),
    form: document.getElementById("chat-form"),
    input: document.getElementById("chat-input"),
    sendBtn: document.getElementById("btn-send")
  };

  function showError(msg) {
    if (!els.errBox) return;
    if (!msg) {
      els.errBox.hidden = true;
      els.errBox.textContent = "";
      return;
    }
    els.errBox.hidden = false;
    els.errBox.textContent = msg;
  }

  function apiHeaders(extra) {
    return Object.assign({ "X-Stormlamp-Chat": "1" }, extra || {});
  }

  function readHouseholdContextSummary() {
    const parts = [];
    try {
      const sit = JSON.parse(localStorage.getItem("stormlamp-situation") || "null");
      if (sit && typeof sit === "object") {
        if (sit.home) parts.push("home=" + sit.home);
        if (Array.isArray(sit.weather) && sit.weather.length) {
          parts.push("weather=" + sit.weather.join("/"));
        }
        if (sit.travel) parts.push("travel=" + sit.travel);
        if (Array.isArray(sit.household) && sit.household.length) {
          parts.push("household=" + sit.household.join(","));
        }
        if (sit.counts && typeof sit.counts === "object") {
          const c = sit.counts;
          const cnts = [];
          if (c.adults) cnts.push(c.adults + " adults");
          if (c.children) cnts.push(c.children + " children");
          if (c.dogs) cnts.push(c.dogs + " dogs");
          if (cnts.length) parts.push("counts=" + cnts.join(", "));
        }
      }
    } catch (_) {}
    try {
      const prep = JSON.parse(localStorage.getItem("stormlamp_prep_v2") || "null");
      if (prep && typeof prep === "object") {
        if (prep.days) parts.push("supply_plan_days=" + prep.days);
        if (Array.isArray(prep.gear) && prep.gear.length) {
          parts.push("offgrid_gear=" + prep.gear.join(","));
        }
      }
    } catch (_) {}
    return parts.join("; ");
  }

  function safeHref(raw) {
    const u = String(raw || "").trim();
    if (
      u.startsWith("/emergency") ||
      u.startsWith("/maps") ||
      u.startsWith("/kiwix") ||
      u.startsWith("#")
    ) {
      return u;
    }
    return "";
  }

  function appendInlineMarkdown(parent, text) {
    const tokenRe = new RegExp(
      "(!\\[([^\\]]*)\\]\\(([^)]+)\\)|\\[([^\\]]+)\\]\\(([^)]+)\\)|" +
      "`([^`]+)`|\\*\\*([^*]+)\\*\\*|\\*([^*]+)\\*)",
      "g"
    );
    let last = 0;
    let m;
    while ((m = tokenRe.exec(text)) !== null) {
      if (m.index > last) {
        parent.appendChild(document.createTextNode(text.slice(last, m.index)));
      }
      if (m[2] !== undefined && m[3] !== undefined) {
        const imgUrl = safeHref(m[3]);
        if (imgUrl) {
          const wrap = document.createElement("div");
          wrap.className = "md-scan";
          const a = document.createElement("a");
          a.href = imgUrl;
          a.target = "_blank";
          a.rel = "noopener";
          const img = document.createElement("img");
          img.src = imgUrl;
          img.alt = m[2] || "Manual page scan";
          img.loading = "lazy";
          a.appendChild(img);
          wrap.appendChild(a);
          parent.appendChild(wrap);
        } else {
          parent.appendChild(document.createTextNode(m[0]));
        }
      } else if (m[4] !== undefined && m[5] !== undefined) {
        const rawHref = safeHref(m[5]);
        const href = rawHref.startsWith("/kiwix/content/")
          ? "/kiwix/?open=" + encodeURIComponent(rawHref)
          : rawHref;
        if (href) {
          const a = document.createElement("a");
          a.href = href;
          a.textContent = m[4];
          parent.appendChild(a);
        } else {
          parent.appendChild(document.createTextNode(m[4] + " (" + m[5] + ")"));
        }
      } else if (m[6] !== undefined) {
        const c = document.createElement("code");
        c.textContent = m[6];
        parent.appendChild(c);
      } else if (m[7] !== undefined) {
        const b = document.createElement("strong");
        b.textContent = m[7];
        parent.appendChild(b);
      } else if (m[8] !== undefined) {
        const em = document.createElement("em");
        em.textContent = m[8];
        parent.appendChild(em);
      }
      last = tokenRe.lastIndex;
    }
    if (last < text.length) {
      parent.appendChild(document.createTextNode(text.slice(last)));
    }
  }

  const SOURCES_DRAWER_RE = new RegExp(
    "<details[^>]*>\\s*<summary>(" +
      "\\s*(?:<strong>)?\\s*Sources\\s*(?:&amp;|&)\\s*Original Manual Pages" +
      "[^<]*(?:<\\/strong>)?[^<]*" +
      ")<\\/summary>([\\s\\S]*?)<\\/details>",
    "gi"
  );

  function sanitizeMainMarkdownHtmlTags(md) {
    let out = String(md || "");
    if (out.indexOf("<") === -1) return out.trimEnd();
    if (out.toLowerCase().indexOf("</details>") !== -1) {
      SOURCES_DRAWER_RE.lastIndex = 0;
      out = out.replace(SOURCES_DRAWER_RE, "");
    }
    return out
      .replace(/<\/?(?:details|summary|strong)\b[^>]*>/gi, "")
      .trimEnd();
  }

  function splitSourcesDrawer(rawMd) {
    const text = String(rawMd || "");
    if (text.toLowerCase().indexOf("</details>") === -1) {
      return { mainMd: sanitizeMainMarkdownHtmlTags(text), drawerBody: "", drawerTitle: "" };
    }
    SOURCES_DRAWER_RE.lastIndex = 0;
    let lastMatch = null;
    let cur;
    while ((cur = SOURCES_DRAWER_RE.exec(text)) !== null) {
      lastMatch = cur;
    }
    if (!lastMatch || lastMatch.index === undefined) {
      return { mainMd: sanitizeMainMarkdownHtmlTags(text), drawerBody: "", drawerTitle: "" };
    }
    const before = text.slice(0, lastMatch.index);
    const after = text.slice(lastMatch.index + lastMatch[0].length);
    const mainMd = sanitizeMainMarkdownHtmlTags(before + (after.trim() ? "\n\n" + after : ""));
    const drawerTitle =
      String(lastMatch[1] || "")
        .replace(/<[^>]+>/g, "")
        .replace(/&amp;/g, "&")
        .trim() || "Sources & Original Manual Pages";
    return {
      mainMd: mainMd,
      drawerBody: String(lastMatch[2] || "").trim(),
      drawerTitle: drawerTitle
    };
  }

  function splitTableRow(line) {
    let t = line.trim();
    if (t.startsWith("|")) t = t.slice(1);
    if (t.endsWith("|")) t = t.slice(0, -1);
    return t.split("|").map(function (c) { return c.trim(); });
  }

  function renderMarkdownBlocks(container, mdText) {
    const lines = String(mdText || "").replace(/\r\n/g, "\n").split("\n");
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();
      if (!trimmed || trimmed === "---") {
        i += 1;
        continue;
      }
      if (trimmed.startsWith("```")) {
        const codeLines = [];
        i += 1;
        while (i < lines.length && !lines[i].trim().startsWith("```")) {
          codeLines.push(lines[i]);
          i += 1;
        }
        if (i < lines.length) i += 1;
        const pre = document.createElement("pre");
        const code = document.createElement("code");
        code.textContent = codeLines.join("\n");
        pre.appendChild(code);
        container.appendChild(pre);
        continue;
      }
      if (
        trimmed.startsWith("|") &&
        i + 1 < lines.length &&
        /^\|\s*:?-{3,}/.test(lines[i + 1].trim())
      ) {
        const headers = splitTableRow(line);
        const tbl = document.createElement("table");
        const thead = document.createElement("thead");
        const trh = document.createElement("tr");
        headers.forEach(function (h) {
          const th = document.createElement("th");
          appendInlineMarkdown(th, h);
          trh.appendChild(th);
        });
        thead.appendChild(trh);
        tbl.appendChild(thead);
        const tbody = document.createElement("tbody");
        i += 2;
        while (i < lines.length && lines[i].trim().startsWith("|")) {
          const cells = splitTableRow(lines[i]);
          const tr = document.createElement("tr");
          headers.forEach(function (_, colIdx) {
            const td = document.createElement("td");
            appendInlineMarkdown(td, cells[colIdx] || "");
            tr.appendChild(td);
          });
          tbody.appendChild(tr);
          i += 1;
        }
        tbl.appendChild(tbody);
        container.appendChild(tbl);
        continue;
      }
      const hMatch = trimmed.match(/^(#{1,6})(?:\s+(.*))?$/);
      if (hMatch) {
        if (hMatch[2] && hMatch[2].trim()) {
          const tag = hMatch[1].length <= 2 ? "h3" : "h4";
          const hEl = document.createElement(tag);
          appendInlineMarkdown(hEl, hMatch[2].trim());
          container.appendChild(hEl);
        }
        i += 1;
        continue;
      }
      if (trimmed.startsWith(">")) {
        const qLines = [];
        while (i < lines.length && lines[i].trim().startsWith(">")) {
          qLines.push(lines[i].trim().replace(/^>\s?/, ""));
          i += 1;
        }
        const bq = document.createElement("blockquote");
        appendInlineMarkdown(bq, qLines.join(" "));
        container.appendChild(bq);
        continue;
      }
      if (/^[-*]\s+/.test(trimmed)) {
        const ul = document.createElement("ul");
        while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
          const li = document.createElement("li");
          appendInlineMarkdown(li, lines[i].trim().replace(/^[-*]\s+/, ""));
          ul.appendChild(li);
          i += 1;
        }
        container.appendChild(ul);
        continue;
      }
      if (/^\d+\.\s+/.test(trimmed)) {
        const ol = document.createElement("ol");
        while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
          const li = document.createElement("li");
          appendInlineMarkdown(li, lines[i].trim().replace(/^\d+\.\s+/, ""));
          ol.appendChild(li);
          i += 1;
        }
        container.appendChild(ol);
        continue;
      }
      const pLines = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !lines[i].trim().startsWith("```") &&
        !lines[i].trim().startsWith("#") &&
        !lines[i].trim().startsWith(">") &&
        !/^[-*]\s+/.test(lines[i].trim()) &&
        !/^\d+\.\s+/.test(lines[i].trim()) &&
        !(
          lines[i].trim().startsWith("|") &&
          i + 1 < lines.length &&
          /^\|\s*:?-{3,}/.test(lines[i + 1].trim())
        )
      ) {
        pLines.push(lines[i].trim());
        i += 1;
      }
      if (!pLines.length) {
        pLines.push(trimmed);
        i += 1;
      }
      const p = document.createElement("p");
      appendInlineMarkdown(p, pLines.join(" "));
      container.appendChild(p);
    }
  }

  function renderQuickCardPreviews(container, cards) {
    if (!Array.isArray(cards) || !cards.length) return;
    cards.forEach(function (card) {
      const det = document.createElement("details");
      det.className = "quick-card-preview";
      det.open = true;
      const sum = document.createElement("summary");
      if (card.code) {
        const badge = document.createElement("span");
        badge.className = "qc-badge";
        badge.textContent = "Card " + card.code;
        sum.appendChild(badge);
      }
      const titleSpan = document.createElement("span");
      titleSpan.textContent = card.title || "Emergency Card";
      sum.appendChild(titleSpan);
      const tag = document.createElement("span");
      tag.className = "qc-tag";
      tag.textContent = "Instant 0-watt checklist";
      sum.appendChild(tag);
      det.appendChild(sum);

      if (card.first_action) {
        const firstDiv = document.createElement("div");
        firstDiv.className = "qc-first";
        firstDiv.textContent = "FIRST: " + card.first_action;
        det.appendChild(firstDiv);
      }
      if (Array.isArray(card.steps) && card.steps.length) {
        const ol = document.createElement("ol");
        ol.className = "qc-steps";
        card.steps.forEach(function (st) {
          const li = document.createElement("li");
          li.textContent = st;
          ol.appendChild(li);
        });
        det.appendChild(ol);
      }
      if (Array.isArray(card.never_do) && card.never_do.length) {
        const nev = document.createElement("div");
        nev.className = "qc-never";
        nev.textContent = card.never_do.join(" ");
        det.appendChild(nev);
      }
      const href = safeHref(card.binder_url || "/emergency/binder");
      if (href) {
        const a = document.createElement("a");
        a.className = "qc-link";
        a.href = href;
        a.textContent = "Open printable card \u2192";
        det.appendChild(a);
      }
      container.appendChild(det);
    });
  }

  function renderAssistantBody(bubble, content, reasoning, isStreaming, quickCards, loadingNotice) {
    bubble.textContent = "";
    renderQuickCardPreviews(bubble, quickCards);
    if (reasoning && reasoning.trim()) {
      const det = document.createElement("details");
      det.className = "think-box";
      if (isStreaming && !content.trim()) det.open = true;
      const sum = document.createElement("summary");
      sum.textContent = isStreaming && !content.trim() ? "Thinking..." : "Model reasoning";
      const pre = document.createElement("pre");
      pre.textContent = reasoning.trim();
      det.appendChild(sum);
      det.appendChild(pre);
      bubble.appendChild(det);
    }
    const split = splitSourcesDrawer(content || "");
    const mdWrap = document.createElement("div");
    mdWrap.className = "md-out";
    if (split.mainMd) {
      renderMarkdownBlocks(mdWrap, split.mainMd);
    } else if (isStreaming && !reasoning) {
      const waitP = document.createElement("p");
      waitP.className = "loading-status";
      waitP.textContent = loadingNotice || "Searching offline library...";
      mdWrap.appendChild(waitP);
    }
    bubble.appendChild(mdWrap);

    if (split.drawerBody) {
      const sDet = document.createElement("details");
      sDet.className = "sources-drawer";
      const sSum = document.createElement("summary");
      sSum.textContent = split.drawerTitle;
      const sBody = document.createElement("div");
      sBody.className = "md-out";
      renderMarkdownBlocks(sBody, split.drawerBody);
      sDet.appendChild(sSum);
      sDet.appendChild(sBody);
      bubble.appendChild(sDet);
    }
  }

  function activeProfileName() {
    const p = state.profiles.find(function (x) { return x.id === state.activeProfileId; });
    return p ? p.name : "Shared";
  }

  function updateSideToggleLabel() {
    if (!els.sideToggleLbl) return;
    const profName = activeProfileName();
    const tCnt = state.threads.length;
    els.sideToggleLbl.textContent =
      "Profile: " + profName + " (" + tCnt + (tCnt === 1 ? " chat)" : " chats)");
  }

  function renderProfiles() {
    els.profPills.textContent = "";
    state.profiles.forEach(function (prof) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "prof-pill" + (prof.id === state.activeProfileId ? " active" : "");
      btn.dataset.profileId = prof.id;
      btn.textContent = prof.name;
      btn.addEventListener("click", function () {
        if (state.streaming) return;
        switchProfile(prof.id);
      });
      els.profPills.appendChild(btn);
    });
    if (state.writable) {
      const addBtn = document.createElement("button");
      addBtn.type = "button";
      addBtn.className = "prof-pill prof-add-btn";
      addBtn.id = "btn-add-profile";
      addBtn.textContent = "+ Person";
      addBtn.addEventListener("click", function () {
        els.profAddBox.hidden = false;
        els.profNameInp.value = "";
        els.profNameInp.focus();
      });
      els.profPills.appendChild(addBtn);
    }
    updateSideToggleLabel();
  }

  function renderThreads() {
    els.threadList.textContent = "";
    if (!state.threads.length) {
      const emptyLi = document.createElement("li");
      emptyLi.style.fontSize = "0.81rem";
      emptyLi.style.color = "var(--muted)";
      emptyLi.style.padding = "0.3rem 0.2rem";
      emptyLi.textContent = "No saved chats for " + activeProfileName() + " yet.";
      els.threadList.appendChild(emptyLi);
      updateSideToggleLabel();
      return;
    }
    state.threads.forEach(function (th) {
      const li = document.createElement("li");
      const isAct = th.id === state.activeThreadId;
      li.className = "thread-item" + (isAct ? " active" : "");

      const sel = document.createElement("button");
      sel.type = "button";
      sel.className = "thread-select";
      sel.dataset.threadId = th.id;
      const tSpan = document.createElement("span");
      tSpan.className = "thread-title";
      tSpan.textContent = th.title || "New chat";
      const mSpan = document.createElement("span");
      mSpan.className = "thread-meta";
      const cnt = th.message_count || 0;
      mSpan.textContent = cnt + (cnt === 1 ? " message" : " messages");
      sel.appendChild(tSpan);
      sel.appendChild(mSpan);
      sel.addEventListener("click", function () {
        if (state.streaming) return;
        loadThread(th.id);
      });
      li.appendChild(sel);

      if (isAct && state.writable) {
        const acts = document.createElement("div");
        acts.className = "thread-actions";
        if (state.activeProfileId !== "shared") {
          const shareBtn = document.createElement("button");
          shareBtn.type = "button";
          shareBtn.className = "mini-act";
          shareBtn.textContent = "Move to Shared";
          shareBtn.addEventListener("click", function () {
            moveThreadToShared(th.id);
          });
          acts.appendChild(shareBtn);
        }
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "mini-act";
        delBtn.textContent = "Delete";
        let armed = false;
        delBtn.addEventListener("click", function () {
          if (!armed) {
            armed = true;
            delBtn.textContent = "Confirm delete?";
            delBtn.classList.add("danger");
            setTimeout(function () {
              armed = false;
              if (delBtn.isConnected) {
                delBtn.textContent = "Delete";
                delBtn.classList.remove("danger");
              }
            }, 5000);
            return;
          }
          deleteThread(th.id);
        });
        acts.appendChild(delBtn);
        li.appendChild(acts);
      }
      els.threadList.appendChild(li);
    });
    updateSideToggleLabel();
  }

  function formatModelOptionLabel(m) {
    let label = m.name ? (m.name + " [" + m.id + "]") : m.id;
    if (m.load_state === "loaded") label += " \u00b7 Loaded";
    else if (m.load_state === "loading") label += " \u00b7 Loading";
    return label;
  }

  function formatDefaultOptionLabel(degraded) {
    const mode = state.llmMode || "local";
    if (degraded || mode === "none") {
      return "Offline manual search (no LLM reachable)";
    }
    const resolvedId =
      state.resolvedDefaultModel ||
      state.defaultModel ||
      (state.models[0] && state.models[0].id) ||
      "";
    if (!resolvedId) {
      return "Offline manual search (no models listed at /v1/models)";
    }
    const matched = state.models.find(function (m) { return m.id === resolvedId; });
    const loadedTag = matched && matched.load_state === "loaded" ? " \u00b7 Loaded" : "";
    const src = state.defaultModelSource || (state.defaultModel ? "admin" : "first");
    if (src === "admin") {
      return "Default: " + resolvedId + loadedTag + " (set in Admin)";
    }
    if (src === "env") {
      return "Default: " + resolvedId + loadedTag + " (set in .env)";
    }
    if (src === "loaded") {
      return "Default: " + resolvedId + " (currently loaded)";
    }
    return "Default: " + resolvedId + loadedTag + " (from /v1/models)";
  }

  function renderModels(modeInfo) {
    const mode = (modeInfo && modeInfo.mode) || state.llmMode || "local";
    const degraded = !!(modeInfo && modeInfo.offline_degraded);

    els.modelSelect.textContent = "";
    const autoOpt = document.createElement("option");
    autoOpt.value = "";
    autoOpt.textContent = formatDefaultOptionLabel(degraded);
    els.modelSelect.appendChild(autoOpt);

    state.models.forEach(function (m) {
      const opt = document.createElement("option");
      opt.value = m.id;
      opt.textContent = formatModelOptionLabel(m);
      els.modelSelect.appendChild(opt);
    });
    els.modelSelect.value = state.selectedModel || "";

    if (degraded || mode === "none") {
      els.modeBadge.textContent = "Offline Search Fallback";
      els.modeBadge.className = "mode-badge warn";
    } else if (mode === "navigator") {
      els.modeBadge.textContent = "Navigator (verbatim manuals)";
      els.modeBadge.className = "mode-badge";
    } else if (mode === "hybrid" || mode === "cloud") {
      els.modeBadge.textContent = modeInfo && modeInfo.failover_active ? "Local Failover AI" : "Hybrid AI";
      els.modeBadge.className = "mode-badge";
    } else {
      els.modeBadge.textContent = "Local AI";
      els.modeBadge.className = "mode-badge";
    }
    updateModelSafetyNote();
  }

  function resolveActiveTargetModelEntry() {
    const chosenId =
      els.modelSelect.value ||
      state.resolvedDefaultModel ||
      state.defaultModel ||
      (state.models[0] && state.models[0].id) ||
      "";
    return state.models.find(function (m) { return m.id === chosenId; }) || state.models[0] || null;
  }

  function formatPlainSafetyWarnings(warnings) {
    const msgs = [];
    let sawUnsafe = false;
    let sawSmall = false;
    warnings.forEach(function (w) {
      const s = String(w || "");
      if (s.indexOf("UNSAFE_CLINICAL_MODEL") >= 0) {
        if (!sawUnsafe) {
          sawUnsafe = true;
          msgs.push(
            "Modified model selected: Edited uncensored weights can make more mistakes on " +
            "medical math and tables. Check every dose and number on the linked manual page " +
            "scan, or pick a standard model above."
          );
        }
      } else if (s.indexOf("UNDERSIZED_CLINICAL_MODEL") >= 0) {
        if (!sawSmall) {
          sawSmall = true;
          msgs.push(
            "Small model selected (under 7B): Small models often misstate tourniquet, " +
            "drug-dosing, and electrical rules. Read the linked manual page scan directly " +
            "before acting."
          );
        }
      } else if (s.trim()) {
        msgs.push(s.trim());
      }
    });
    return msgs.join(" ");
  }

  function updateModelSafetyNote() {
    const found = resolveActiveTargetModelEntry();
    const warnings = (found && found.stormlamp_safety && found.stormlamp_safety.warnings) || [];
    if (warnings.length) {
      els.safetyBanner.hidden = false;
      els.safetyBanner.title = warnings.join(" ");
      els.safetyBanner.textContent = formatPlainSafetyWarnings(warnings);
    } else {
      els.safetyBanner.hidden = true;
      els.safetyBanner.title = "";
      els.safetyBanner.textContent = "";
    }
  }

  function setChatDepth(nextDepth) {
    const clean = nextDepth === "deep" ? "deep" : "fast";
    state.chatDepth = clean;
    if (els.depthFastBtn) {
      els.depthFastBtn.classList.toggle("active", clean === "fast");
      els.depthFastBtn.setAttribute("aria-pressed", clean === "fast" ? "true" : "false");
    }
    if (els.depthDeepBtn) {
      els.depthDeepBtn.classList.toggle("active", clean === "deep");
      els.depthDeepBtn.setAttribute("aria-pressed", clean === "deep" ? "true" : "false");
    }
    try {
      if (clean === "deep") {
        localStorage.setItem(DEPTH_KEY, "deep");
      } else {
        localStorage.removeItem(DEPTH_KEY);
      }
    } catch (_) {}
  }

  function renderMessages() {
    els.stream.textContent = "";
    if (!state.messages.length) {
      const box = document.createElement("div");
      box.className = "empty-state";
      const h2 = document.createElement("h2");
      h2.textContent = "Ask your offline manuals, plans, and calculators";
      const p = document.createElement("p");
      p.textContent =
        "Answers cite your indexed medical and preparedness manuals with links to the original " +
        "200-DPI page scans. If every AI server is turned off to save battery, Stormlamp " +
        "automatically returns matching emergency cards and manual excerpts.";
      box.appendChild(h2);
      box.appendChild(p);

      const starters = [
        "How much unscented bleach disinfects 5 gallons of cloudy water?",
        "Check our Stay & Leave plans for a two-week winter power outage.",
        "Oral rehydration salt recipe using plain table salt and sugar, with danger signs.",
        "How long will a 1,000 Wh LiFePO4 battery run a 15 W router and laptop?"
      ];
      const grid = document.createElement("div");
      grid.className = "starter-grid";
      starters.forEach(function (promptTxt) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "starter-btn";
        b.textContent = promptTxt;
        b.addEventListener("click", function () {
          els.input.value = promptTxt;
          els.input.focus();
        });
        grid.appendChild(b);
      });
      box.appendChild(grid);
      els.stream.appendChild(box);
      return;
    }

    state.messages.forEach(function (msg) {
      const row = document.createElement("div");
      row.className = "msg-row " + (msg.role === "user" ? "user" : "assistant");
      const roleLbl = document.createElement("div");
      roleLbl.className = "msg-role";
      roleLbl.textContent =
        msg.role === "user"
          ? activeProfileName()
          : (msg.model ? "Stormlamp (" + msg.model + ")" : "Stormlamp");
      const bubble = document.createElement("div");
      bubble.className = "msg-bubble";
      if (msg.role === "user") {
        if (msg.image_data_url) {
          const img = document.createElement("img");
          img.className = "msg-photo";
          img.src = msg.image_data_url;
          img.alt = "Attached photo";
          bubble.appendChild(img);
        }
        if (msg.content) {
          bubble.appendChild(document.createTextNode(msg.content));
        }
      } else {
        renderAssistantBody(
          bubble,
          msg.content || "",
          msg.reasoning || "",
          !!msg._streaming,
          msg._quickCards || null,
          msg._loadingNotice || ""
        );
      }
      row.appendChild(roleLbl);
      row.appendChild(bubble);
      els.stream.appendChild(row);
    });
    els.stream.scrollTop = els.stream.scrollHeight;
  }

  async function bootstrap(profileOverride) {
    showError("");
    let savedProf = profileOverride || "";
    if (!savedProf) {
      try { savedProf = localStorage.getItem(PROFILE_KEY) || "shared"; } catch (_) { savedProf = "shared"; }
    }
    try {
      const resp = await fetch(
        "/emergency/chat/api/bootstrap?profile_id=" + encodeURIComponent(savedProf),
        { headers: apiHeaders() }
      );
      const data = await resp.json();
      if (!resp.ok) {
        showError(data.detail || "Could not load chat state.");
        return;
      }
      state.profiles = Array.isArray(data.profiles) ? data.profiles : [];
      state.activeProfileId = data.active_profile_id || "shared";
      try { localStorage.setItem(PROFILE_KEY, state.activeProfileId); } catch (_) {}
      state.threads = Array.isArray(data.threads) ? data.threads : [];
      state.models = Array.isArray(data.models) ? data.models : [];
      state.defaultModel = data.default_model || "";
      state.resolvedDefaultModel = data.resolved_default_model || "";
      state.defaultModelSource = data.default_model_source || "";
      state.llmMode = data.llm_mode || "local";
      state.writable = data.writable !== false;
      els.roNote.hidden = state.writable;

      renderProfiles();
      renderModels(data.mode_info || {});
      if (state.threads.length && !state.activeThreadId) {
        renderThreads();
      } else {
        renderThreads();
      }
      renderMessages();
    } catch (err) {
      showError("Could not connect to Stormlamp chat API: " + err);
    }
  }

  async function switchProfile(profileId) {
    state.activeProfileId = profileId;
    state.activeThreadId = "";
    state.messages = [];
    try { localStorage.setItem(PROFILE_KEY, profileId); } catch (_) {}
    await bootstrap(profileId);
  }

  async function loadThread(threadId) {
    showError("");
    try {
      const resp = await fetch(
        "/emergency/chat/api/threads/" + encodeURIComponent(threadId),
        { headers: apiHeaders() }
      );
      const data = await resp.json();
      if (!resp.ok) {
        showError(data.detail || "Could not load conversation.");
        return;
      }
      state.activeThreadId = data.id;
      state.messages = Array.isArray(data.messages) ? data.messages : [];
      renderThreads();
      renderMessages();
      if (window.innerWidth <= 760 && els.sideBody) {
        els.sideBody.setAttribute("data-collapsed", "1");
      }
    } catch (err) {
      showError("Failed loading conversation: " + err);
    }
  }

  async function createProfile() {
    const name = (els.profNameInp.value || "").trim();
    if (!name) return;
    showError("");
    try {
      const resp = await fetch("/emergency/chat/api/profiles", {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ name: name })
      });
      const data = await resp.json();
      if (!resp.ok) {
        showError(data.detail || "Could not add profile.");
        return;
      }
      els.profAddBox.hidden = true;
      els.profNameInp.value = "";
      await switchProfile(data.id);
    } catch (err) {
      showError("Could not add profile: " + err);
    }
  }

  async function moveThreadToShared(threadId) {
    showError("");
    try {
      const resp = await fetch("/emergency/chat/api/threads/" + encodeURIComponent(threadId), {
        method: "PATCH",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ profile_id: "shared" })
      });
      const data = await resp.json();
      if (!resp.ok) {
        showError(data.detail || "Could not move chat to Shared.");
        return;
      }
      await switchProfile("shared");
      await loadThread(threadId);
    } catch (err) {
      showError("Could not move chat: " + err);
    }
  }

  async function deleteThread(threadId) {
    showError("");
    try {
      const resp = await fetch("/emergency/chat/api/threads/" + encodeURIComponent(threadId), {
        method: "DELETE",
        headers: apiHeaders()
      });
      if (!resp.ok) {
        const data = await resp.json().catch(function () { return {}; });
        showError(data.detail || "Could not delete chat.");
        return;
      }
      if (state.activeThreadId === threadId) {
        state.activeThreadId = "";
        state.messages = [];
      }
      await bootstrap(state.activeProfileId);
    } catch (err) {
      showError("Could not delete chat: " + err);
    }
  }

  function downscaleImageFile(file) {
    return new Promise(function (resolve, reject) {
      const reader = new FileReader();
      reader.onerror = function () { reject(new Error("Could not read image file.")); };
      reader.onload = function () {
        const rawUrl = String(reader.result || "");
        const img = new Image();
        img.onerror = function () { reject(new Error("Unsupported image format.")); };
        img.onload = function () {
          const maxDim = 1280;
          let w = img.naturalWidth || img.width;
          let h = img.naturalHeight || img.height;
          if (w <= maxDim && h <= maxDim && rawUrl.length <= 900000) {
            resolve(rawUrl);
            return;
          }
          if (w > h && w > maxDim) {
            h = Math.round((h * maxDim) / w);
            w = maxDim;
          } else if (h >= w && h > maxDim) {
            w = Math.round((w * maxDim) / h);
            h = maxDim;
          }
          const canvas = document.createElement("canvas");
          canvas.width = Math.max(1, w);
          canvas.height = Math.max(1, h);
          const ctx = canvas.getContext("2d");
          if (!ctx) {
            resolve(rawUrl);
            return;
          }
          ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
          resolve(canvas.toDataURL("image/jpeg", 0.82));
        };
        img.src = rawUrl;
      };
      reader.readAsDataURL(file);
    });
  }

  function clearPendingPhoto() {
    state.pendingImage = "";
    els.photoInp.value = "";
    els.photoChip.hidden = true;
    els.photoThumb.removeAttribute("src");
  }

  async function sendTurn() {
    if (state.streaming) {
      if (state.abortCtrl) state.abortCtrl.abort();
      return;
    }
    const text = (els.input.value || "").trim();
    const imgUrl = state.pendingImage;
    if (!text && !imgUrl) return;

    showError("");
    const userMsg = {
      role: "user",
      content: text,
      image_data_url: imgUrl
    };
    const targetEntry = resolveActiveTargetModelEntry();
    const initialLoadNotice =
      targetEntry && (targetEntry.load_state === "unloaded" || targetEntry.load_state === "loading")
        ? "Loading " + targetEntry.id + " into memory \u2014 first reply after startup can take a minute..."
        : "";
    const assistantMsg = {
      role: "assistant",
      content: "",
      reasoning: "",
      model: "",
      _streaming: true,
      _quickCards: null,
      _loadingNotice: initialLoadNotice
    };
    state.messages.push(userMsg);
    state.messages.push(assistantMsg);
    els.input.value = "";
    clearPendingPhoto();
    renderMessages();

    state.streaming = true;
    state.abortCtrl = new AbortController();
    els.sendBtn.textContent = "Stop";

    function refreshStreamingAssistantBubble() {
      const lastBubble = els.stream.querySelector(".msg-row.assistant:last-child .msg-bubble");
      if (lastBubble) {
        renderAssistantBody(
          lastBubble,
          assistantMsg.content,
          assistantMsg.reasoning,
          true,
          assistantMsg._quickCards,
          assistantMsg._loadingNotice
        );
        els.stream.scrollTop = els.stream.scrollHeight;
      }
    }

    if (text) {
      fetch("/emergency/chat/api/quick-cards?q=" + encodeURIComponent(text), {
        headers: apiHeaders()
      })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (qData) {
          if (qData && Array.isArray(qData.cards) && qData.cards.length) {
            assistantMsg._quickCards = qData.cards;
            if (state.streaming) refreshStreamingAssistantBubble();
            else renderMessages();
          }
        })
        .catch(function () {});
    }

    const ttftTimer = setTimeout(function () {
      if (state.streaming && !assistantMsg.content && !assistantMsg.reasoning) {
        const modelLabel = (targetEntry && targetEntry.id) || "AI model";
        assistantMsg._loadingNotice =
          "Loading " + modelLabel + " into memory \u2014 first reply after startup can take a minute...";
        refreshStreamingAssistantBubble();
      }
    }, 3000);

    const ctxSummary = els.ctxCheck && els.ctxCheck.checked ? readHouseholdContextSummary() : "";
    const payload = {
      profile_id: state.activeProfileId,
      thread_id: state.activeThreadId || "",
      model: els.modelSelect.value || "",
      depth: state.chatDepth || "fast",
      message: text,
      image_data_url: imgUrl || "",
      household_context: ctxSummary,
      history: state.writable
        ? []
        : state.messages.slice(0, -2).map(function (m) {
            return { role: m.role, content: m.content || "" };
          })
    };

    try {
      const resp = await fetch("/emergency/chat/api/completions", {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
        signal: state.abortCtrl.signal
      });
      if (!resp.ok) {
        const errData = await resp.json().catch(function () { return {}; });
        const msg = (errData.error && errData.error.message) || errData.detail || resp.statusText;
        throw new Error(msg);
      }
      const assignedThread = resp.headers.get("X-Stormlamp-Thread-Id") || "";
      if (assignedThread) {
        state.activeThreadId = assignedThread;
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buf = "";
      let streamModel = "";

      while (true) {
        const step = await reader.read();
        if (step.done) break;
        buf += decoder.decode(step.value, { stream: true });
        let nlIdx;
        while ((nlIdx = buf.indexOf("\n")) >= 0) {
          const rawLine = buf.slice(0, nlIdx).trim();
          buf = buf.slice(nlIdx + 1);
          if (!rawLine.startsWith("data:")) continue;
          const dataStr = rawLine.slice(5).trim();
          if (!dataStr || dataStr === "[DONE]") continue;
          try {
            const evt = JSON.parse(dataStr);
            if (evt.thread_id && !state.activeThreadId) {
              state.activeThreadId = evt.thread_id;
            }
            if (evt.model) {
              streamModel = evt.model;
              assistantMsg.model = streamModel;
            }
            const choice = evt.choices && evt.choices[0];
            const delta = (choice && choice.delta) || {};
            if (delta.reasoning_content) {
              assistantMsg.reasoning += delta.reasoning_content;
            }
            if (delta.content) {
              assistantMsg.content += delta.content;
            }
            if (evt.error && evt.error.message) {
              showError(evt.error.message);
            }
          } catch (_) {}
        }
        const lastRole = els.stream.querySelector(".msg-row.assistant:last-child .msg-role");
        if (lastRole && streamModel) {
          lastRole.textContent = "Stormlamp (" + streamModel + ")";
        }
        refreshStreamingAssistantBubble();
      }
    } catch (err) {
      if (err && err.name === "AbortError") {
        if (!assistantMsg.content) assistantMsg.content = "_Stopped._";
      } else {
        showError("Chat request failed: " + (err && err.message ? err.message : err));
        if (!assistantMsg.content) {
          state.messages.pop();
        }
      }
    } finally {
      clearTimeout(ttftTimer);
      assistantMsg._streaming = false;
      state.streaming = false;
      state.abortCtrl = null;
      els.sendBtn.textContent = "Send";
      renderMessages();
      if (state.writable) {
        try {
          const resp = await fetch(
            "/emergency/chat/api/threads?profile_id=" + encodeURIComponent(state.activeProfileId),
            { headers: apiHeaders() }
          );
          if (resp.ok) {
            const tData = await resp.json();
            state.threads = Array.isArray(tData.threads) ? tData.threads : [];
            renderThreads();
          }
        } catch (_) {}
      }
    }
  }

  // Wire UI events
  if (els.sideToggle && els.sideBody) {
    if (window.innerWidth <= 760) {
      els.sideBody.setAttribute("data-collapsed", "1");
    }
    els.sideToggle.addEventListener("click", function () {
      const cur = els.sideBody.getAttribute("data-collapsed") === "1";
      els.sideBody.setAttribute("data-collapsed", cur ? "0" : "1");
    });
  }

  els.profSaveBtn.addEventListener("click", createProfile);
  els.profCancelBtn.addEventListener("click", function () {
    els.profAddBox.hidden = true;
  });
  els.profNameInp.addEventListener("keydown", function (e) {
    if (e.key === "Enter") {
      e.preventDefault();
      createProfile();
    } else if (e.key === "Escape") {
      els.profAddBox.hidden = true;
    }
  });

  els.newChatBtn.addEventListener("click", function () {
    if (state.streaming) return;
    state.activeThreadId = "";
    state.messages = [];
    renderThreads();
    renderMessages();
    els.input.focus();
  });

  els.modelSelect.addEventListener("change", function () {
    state.selectedModel = els.modelSelect.value;
    updateModelSafetyNote();
  });

  if (els.depthFastBtn) {
    els.depthFastBtn.addEventListener("click", function () { setChatDepth("fast"); });
  }
  if (els.depthDeepBtn) {
    els.depthDeepBtn.addEventListener("click", function () { setChatDepth("deep"); });
  }
  try {
    setChatDepth(localStorage.getItem(DEPTH_KEY) === "deep" ? "deep" : "fast");
  } catch (_) {
    setChatDepth("fast");
  }

  els.photoBtn.addEventListener("click", function () {
    els.photoInp.click();
  });
  els.photoInp.addEventListener("change", function () {
    const file = els.photoInp.files && els.photoInp.files[0];
    if (!file) return;
    downscaleImageFile(file)
      .then(function (dataUrl) {
        state.pendingImage = dataUrl;
        els.photoThumb.src = dataUrl;
        els.photoChip.hidden = false;
      })
      .catch(function (err) {
        showError(err && err.message ? err.message : "Could not attach photo.");
      });
  });
  els.photoRemove.addEventListener("click", clearPendingPhoto);

  els.form.addEventListener("submit", function (e) {
    e.preventDefault();
    sendTurn();
  });
  els.input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendTurn();
    }
  });

  // Check household context availability & handoff prefill (?q=... or sessionStorage)
  if (els.ctxCheck && readHouseholdContextSummary()) {
    els.ctxCheck.checked = true;
  }
  const params = new URLSearchParams(window.location.search);
  const qParam = (params.get("q") || "").trim();
  if (qParam) {
    els.input.value = qParam;
  } else if (params.get("prefill") === "1") {
    try {
      const pre = sessionStorage.getItem(PREFILL_KEY) || "";
      if (pre) {
        els.input.value = pre;
        sessionStorage.removeItem(PREFILL_KEY);
      }
    } catch (_) {}
  }

  bootstrap();
})();
"""


def render_chat_page(*, show_ai_chat: bool = True, subtitle: str = "") -> str:
    """Render the zero-CDN native household AI Chat page (`/emergency/chat`)."""
    resolved_sub = (
        subtitle
        or "Grounded answers from your offline medical manuals, Stay & Leave plans, and calculators."
    )
    site_hdr = render_site_header(
        title="AI Chat",
        subtitle=resolved_sub,
        active="chat",
        show_ai_chat=show_ai_chat,
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>AI Chat | Stormlamp</title>
  <style>
{BASE_THEME_CSS}
{_CHAT_CSS}
  </style>
</head>
<body>
<div class="wrap">
  {site_hdr}
  <div class="chat-layout">
    <aside class="chat-side" aria-label="Household profiles and saved chats">
      <button type="button" class="side-toggle-btn" id="side-toggle-btn">
        <span id="side-toggle-lbl">Profile: Shared</span>
        <span>Chats &#9662;</span>
      </button>
      <div class="side-collapsible" id="side-collapsible">
        <p class="side-lbl">Who's chatting</p>
        <div class="profile-pills" id="profile-pills"></div>
        <div class="prof-add-box" id="prof-add-box" hidden>
          <input type="text" id="prof-name-inp" maxlength="40"
            placeholder="Name (e.g. Mom)" aria-label="New profile name">
          <button type="button" class="btn primary" id="prof-save-btn">Add</button>
          <button type="button" class="btn" id="prof-cancel-btn">Cancel</button>
        </div>
        <hr class="side-sep">
        <button type="button" class="btn primary new-chat-btn" id="btn-new-chat">+ New Chat</button>
        <p class="side-lbl">Saved chats</p>
        <ul class="thread-list" id="thread-list"></ul>
        <div class="ro-note" id="ro-note" hidden>
          Read-only mode: chats work in this tab and are not written to disk.
        </div>
      </div>
    </aside>

    <main class="chat-main">
      <div class="chat-toolbar">
        <div class="model-bar">
          <label for="chat-model">Model</label>
          <select id="chat-model" class="model-select"></select>
          <span id="mode-badge" class="mode-badge">Local AI</span>
        </div>
        <div class="toolbar-right">
          <div class="depth-switch" role="group" aria-label="Answer depth">
            <button type="button" class="depth-btn active" id="depth-fast" data-depth="fast"
              aria-pressed="true"
              title="Fast (~5-15s): single-pass answer from pre-retrieved manual pages">Fast</button>
            <button type="button" class="depth-btn" id="depth-deep" data-depth="deep"
              aria-pressed="false"
              title="Deep: multi-step reasoning across manuals, calculators, maps, and encyclopedias"
              >Deep</button>
          </div>
          <label class="ctx-toggle">
            <input type="checkbox" id="include-household-ctx">
            <span>Include our household situation</span>
          </label>
        </div>
      </div>
      <div id="safety-banner" class="safety-banner" hidden role="status"></div>
      <div id="chat-messages" class="chat-stream" aria-live="polite"></div>
      <div class="chat-composer">
        <div id="chat-err" class="chat-err" hidden role="alert"></div>
        <div id="photo-chip" class="photo-chip" hidden>
          <img id="photo-thumb" alt="Selected photo preview">
          <span>Photo attached</span>
          <button type="button" id="photo-remove" class="photo-remove"
            aria-label="Remove photo">&times;</button>
        </div>
        <form id="chat-form" class="composer-row">
          <input type="file" id="chat-photo" accept="image/*" hidden>
          <textarea id="chat-input" rows="2"
            placeholder="Ask a medical, water, power, or planning question..."
            aria-label="Chat message"></textarea>
          <div class="composer-btns">
            <button type="button" class="btn photo-btn" id="btn-photo"
              title="Attach a photo from your phone or computer">Photo</button>
            <button type="submit" class="btn primary send-btn" id="btn-send">Send</button>
          </div>
        </form>
      </div>
    </main>
  </div>
</div>
<script>{_CHAT_JS}</script>
</body>
</html>"""


_ADMIN_CSS = """
  .admin-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.85rem;
    margin-bottom: 0.85rem;
  }
  .admin-card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.95rem 1.1rem;
    margin-bottom: 0.85rem;
  }
  .admin-grid .admin-card {
    margin-bottom: 0;
  }
  .admin-card h2 {
    margin: 0 0 0.35rem;
    font-size: 1.05rem;
  }
  .admin-sub {
    margin: 0 0 0.75rem;
    font-size: 0.85rem;
    color: var(--muted);
  }
  .kv-list {
    display: grid;
    grid-template-columns: minmax(120px, auto) 1fr;
    gap: 0.38rem 0.75rem;
    font-size: 0.86rem;
    margin: 0;
  }
  .kv-list dt {
    color: var(--muted);
    font-weight: 600;
  }
  .kv-list dd {
    margin: 0;
    font-weight: 600;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  details.admin-fold {
    font-weight: 600;
  }
  details.admin-fold summary {
    cursor: pointer;
    color: var(--accent);
    font-weight: 700;
  }
  .admin-asset-list {
    list-style: none;
    margin: 0.35rem 0 0;
    padding: 0;
    max-height: 190px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 0.22rem;
    font-size: 0.81rem;
    font-weight: 500;
  }
  .admin-asset-list li {
    display: flex;
    justify-content: space-between;
    gap: 0.5rem;
    padding: 0.16rem 0.4rem;
    background: var(--subtle);
    border-radius: 5px;
  }
  .admin-asset-meta {
    color: var(--muted);
    white-space: nowrap;
  }
  .pass-gate {
    display: flex;
    gap: 0.5rem;
    flex-wrap: wrap;
    align-items: center;
  }
  .pass-gate input, .inline-form input, .inline-form select {
    min-height: 38px;
    padding: 0.35rem 0.65rem;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    font-size: 0.88rem;
    font-family: inherit;
    background: var(--card);
    color: var(--ink);
  }
  .inline-form {
    display: flex;
    gap: 0.5rem;
    flex-wrap: wrap;
    align-items: center;
    margin-bottom: 0.65rem;
  }
  .row-list {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .row-item {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem 0.8rem;
    flex-wrap: wrap;
    padding: 0.55rem 0;
    border-top: 1px solid var(--line);
    font-size: 0.88rem;
  }
  .row-item:first-child { border-top: 0; }
  .row-acts {
    display: flex;
    gap: 0.35rem;
    flex-wrap: wrap;
  }
  .admin-banner {
    margin-bottom: 0.85rem;
    padding: 0.6rem 0.85rem;
    border-radius: 8px;
    border: 1px solid var(--line);
    background: var(--card);
    font-size: 0.86rem;
  }
  .admin-banner.ok { border-left: 3px solid var(--ok); }
  .admin-banner.err {
    border-left: 3px solid var(--danger-line);
    background: var(--danger-bg);
    color: var(--danger-ink);
  }
  .admin-banner[hidden] { display: none; }
  .search-problems {
    margin: 0.4rem 0 0;
    padding-left: 1.1rem;
    overflow-wrap: anywhere;
  }
  .search-problems li + li { margin-top: 0.35rem; }
  .search-fixes p { margin: 0.5rem 0 0; }
  .search-fixes code { white-space: nowrap; }
  .search-details { margin-top: 0.5rem; }
  .search-details summary { cursor: pointer; font-weight: 600; }
  .search-details .search-problems { font-size: 0.82rem; }
  .btn.danger-armed {
    background: var(--danger-line);
    border-color: var(--danger-line);
    color: #ffffff;
  }
  .pack-jobs {
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
    margin-bottom: 0.75rem;
  }
  .pack-jobs[hidden] { display: none; }
  .pack-job-card {
    border: 1px solid var(--line);
    border-left: 3px solid var(--accent);
    border-radius: 7px;
    padding: 0.6rem 0.75rem;
    background: var(--subtle);
    font-size: 0.84rem;
  }
  .pack-job-card.ok { border-left-color: var(--ok); }
  .pack-job-card.err {
    border-left-color: var(--danger-line);
    background: var(--danger-bg);
    color: var(--danger-ink);
  }
  .pack-job-top {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 0.5rem;
    flex-wrap: wrap;
    font-weight: 700;
  }
  .pack-job-badge {
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--accent);
  }
  .pack-job-card.ok .pack-job-badge { color: var(--ok); }
  .pack-job-card.err .pack-job-badge { color: var(--danger-ink); }
  .pack-job-stage {
    margin-top: 0.18rem;
    font-size: 0.81rem;
    color: var(--muted);
    overflow-wrap: anywhere;
  }
  .pack-job-card.err .pack-job-stage { color: var(--danger-ink); }
  .pack-job-bar {
    height: 5px;
    margin-top: 0.4rem;
    background: var(--card);
    border-radius: 99px;
    overflow: hidden;
  }
  .pack-job-fill {
    height: 100%;
    background: var(--accent);
    width: 8%;
    transition: width 0.25s ease;
  }
  .pack-job-card.ok .pack-job-fill { background: var(--ok); }
  .pack-job-card.err .pack-job-fill { background: var(--danger-line); }
  .pack-row {
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    padding: 0.65rem 0;
    border-top: 1px solid var(--line);
  }
  .pack-row:first-child { border-top: 0; }
  .pack-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.5rem 0.8rem;
    flex-wrap: wrap;
  }
  .pack-title-wrap {
    min-width: 0;
    flex: 1 1 240px;
  }
  .pack-title-line {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    flex-wrap: wrap;
  }
  .pack-badge {
    display: inline-block;
    padding: 0.08rem 0.42rem;
    border-radius: 5px;
    font-size: 0.73rem;
    font-weight: 700;
    background: var(--subtle);
    border: 1px solid var(--line-strong);
    color: var(--muted);
  }
  .pack-badge.installed {
    background: #ecfdf5;
    border-color: #a7f3d0;
    color: var(--ok);
  }
  .pack-badge.partial {
    background: var(--warn-bg);
    border-color: var(--warn-line);
    color: var(--warn-ink);
  }
  .pack-desc {
    margin: 0.2rem 0 0;
    font-size: 0.82rem;
    color: var(--muted);
  }
  details.pack-cli {
    font-size: 0.79rem;
    color: var(--muted);
  }
  details.pack-cli summary {
    cursor: pointer;
    font-weight: 600;
    color: var(--accent);
    display: inline-block;
  }
  .pack-cli-box {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    flex-wrap: wrap;
    margin-top: 0.3rem;
    padding: 0.35rem 0.55rem;
    border-radius: 6px;
    background: var(--subtle);
    border: 1px solid var(--line);
  }
  .pack-cli-box code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.78rem;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .sub-divider {
    margin: 0.9rem 0 0.65rem;
    padding-top: 0.8rem;
    border-top: 1px solid var(--line);
  }
  .sub-divider h3 {
    margin: 0 0 0.25rem;
    font-size: 0.95rem;
  }
  .zim-url-form {
    display: flex;
    gap: 0.5rem;
    flex-wrap: wrap;
    align-items: center;
    margin-bottom: 0.55rem;
  }
  .zim-url-form input.zim-url-inp {
    flex: 2 1 240px;
    min-width: 0;
  }
  .zim-url-form input.zim-title-inp {
    flex: 1 1 150px;
    min-width: 0;
  }
  .admin-rename-bar {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
    align-items: center;
  }
  .admin-rename-inp {
    min-height: 34px;
    min-width: 0;
    width: 240px;
    max-width: 100%;
    padding: 0.28rem 0.55rem;
    border: 1px solid var(--line-strong);
    border-radius: 6px;
    font-size: 0.86rem;
    font-family: inherit;
    background: var(--card);
    color: var(--ink);
  }
  @media (max-width: 720px) {
    .admin-grid {
      grid-template-columns: minmax(0, 1fr);
    }
    .zim-url-form input,
    .zim-url-form button,
    .inline-form select,
    .inline-form input {
      flex: 1 1 100%;
      width: 100%;
      min-width: 0;
    }
  }
"""

_ADMIN_JS = r"""
(function () {
  "use strict";

  const ADMIN_KEY_STORAGE = "stormlamp_admin_key";
  const UPLOAD_KEY_STORAGE = "stormlamp_upload_key";

  const wrap = document.querySelector(".wrap");
  const needsPasscode = wrap && wrap.getAttribute("data-needs-passcode") === "1";

  const els = {
    banner: document.getElementById("admin-banner"),
    gateCard: document.getElementById("passcode-card"),
    passInp: document.getElementById("admin-passcode-inp"),
    unlockBtn: document.getElementById("btn-unlock-admin"),
    lockNote: document.getElementById("admin-lock-note"),
    contentWrap: document.getElementById("admin-content"),
    statusList: document.getElementById("appliance-kv"),
    corpusList: document.getElementById("corpus-kv"),
    searchWarn: document.getElementById("admin-search-warn"),
    searchProblems: document.getElementById("admin-search-problems"),
    searchFixes: document.getElementById("admin-search-fixes"),
    searchDetails: document.getElementById("admin-search-details"),
    defaultModelSel: document.getElementById("admin-default-model"),
    saveModelBtn: document.getElementById("btn-save-model"),
    profNewInp: document.getElementById("admin-prof-name"),
    profAddBtn: document.getElementById("btn-admin-add-prof"),
    profList: document.getElementById("admin-prof-list"),
    clearAllBtn: document.getElementById("btn-clear-all-chats"),
    packsRoNote: document.getElementById("admin-packs-ro-note"),
    packJobsBox: document.getElementById("admin-pack-jobs"),
    packsList: document.getElementById("admin-packs-list"),
    zimUrlForm: document.getElementById("admin-zim-form"),
    zimUrlInp: document.getElementById("admin-zim-url-inp"),
    zimTitleInp: document.getElementById("admin-zim-title-inp"),
    zimAddBtn: document.getElementById("btn-admin-add-zim"),
    customZimsList: document.getElementById("admin-custom-zims-list"),
    manualsList: document.getElementById("admin-manuals-list")
  };

  const activeJobPollers = new Map();

  function getSavedPasscode() {
    try {
      return (
        sessionStorage.getItem(ADMIN_KEY_STORAGE) ||
        sessionStorage.getItem(UPLOAD_KEY_STORAGE) ||
        ""
      ).trim();
    } catch (_) {
      return "";
    }
  }

  function savePasscode(val) {
    try {
      sessionStorage.setItem(ADMIN_KEY_STORAGE, val);
      sessionStorage.setItem(UPLOAD_KEY_STORAGE, val);
    } catch (_) {}
  }

  function adminHeaders(extra) {
    const h = Object.assign({ "X-Stormlamp-Chat": "1", "X-Stormlamp-Upload": "1" }, extra || {});
    const k = getSavedPasscode();
    if (k) {
      h["X-Stormlamp-Admin-Key"] = k;
      h["Authorization"] = "Bearer " + k;
    }
    return h;
  }

  function showBanner(msg, isErr) {
    if (!els.banner) return;
    if (!msg) {
      els.banner.hidden = true;
      return;
    }
    els.banner.hidden = false;
    els.banner.className = "admin-banner " + (isErr ? "err" : "ok");
    els.banner.textContent = msg;
  }

  function fmtBytes(n) {
    const val = Number(n || 0);
    if (val >= 1073741824) return (val / 1073741824).toFixed(2) + " GB";
    if (val >= 1048576) return (val / 1048576).toFixed(1) + " MB";
    if (val >= 1024) return (val / 1024).toFixed(1) + " KB";
    return val + " B";
  }

  function addKv(dl, key, val) {
    const dt = document.createElement("dt");
    dt.textContent = key;
    const dd = document.createElement("dd");
    dd.textContent = val;
    dl.appendChild(dt);
    dl.appendChild(dd);
  }

  function addKvNode(dl, key, node) {
    const dt = document.createElement("dt");
    dt.textContent = key;
    const dd = document.createElement("dd");
    dd.appendChild(node);
    dl.appendChild(dt);
    dl.appendChild(dd);
  }

  // Show `text` with its `backtick` spans as <code>, building nodes instead of using innerHTML.
  function appendWithCode(parent, text) {
    String(text).split("`").forEach(function (part, i) {
      if (!part) return;
      if (i % 2 === 1) {
        const code = document.createElement("code");
        code.textContent = part;
        parent.appendChild(code);
      } else {
        parent.appendChild(document.createTextNode(part));
      }
    });
  }

  function renderSearchModels(sm) {
    if (!sm) return;
    const vectors = sm.index_vectors || {};
    let meaning = sm.embedder_loaded;
    if (sm.embedder_fallback) {
      meaning = (vectors.status === "ok" || vectors.status === "partial")
        ? "Basic built-in model (" + sm.embed_model_name + " didn't load)"
        : "Off: keyword search only (" + sm.embed_model_name + " didn't load)";
    } else if (sm.embedder_basic) {
      meaning = "Basic built-in model";
    }
    addKv(els.corpusList, "Search by meaning", meaning);
    let resort = "Off";
    if (sm.reranker_loaded) {
      resort = sm.rerank_model_name;
    } else if (sm.reranker_wanted) {
      resort = "Off (" + sm.rerank_model_name + " didn't load)";
    }
    addKv(els.corpusList, "Re-sorting", resort);

    if (!els.searchWarn || !els.searchProblems || !els.searchFixes || !els.searchDetails) return;
    const notices = Array.isArray(sm.notices) ? sm.notices : [];
    els.searchProblems.textContent = "";
    els.searchFixes.textContent = "";
    els.searchDetails.textContent = "";
    // Two missing models usually share one fix, so show each fix once.
    const fixesShown = new Set();
    notices.forEach(function (n) {
      const li = document.createElement("li");
      appendWithCode(li, n.summary);
      els.searchProblems.appendChild(li);
      if (n.fix && !fixesShown.has(n.fix)) {
        fixesShown.add(n.fix);
        const p = document.createElement("p");
        appendWithCode(p, n.fix);
        els.searchFixes.appendChild(p);
      }
      const detail = document.createElement("li");
      appendWithCode(detail, n.detail);
      els.searchDetails.appendChild(detail);
    });
    els.searchWarn.hidden = notices.length === 0;
  }

  function armTwoTap(btn, confirmLabel, actionFn) {
    let armed = false;
    const orig = btn.textContent;
    btn.addEventListener("click", function () {
      if (!armed) {
        armed = true;
        btn.textContent = confirmLabel;
        btn.classList.add("danger-armed");
        setTimeout(function () {
          armed = false;
          if (btn.isConnected) {
            btn.textContent = orig;
            btn.classList.remove("danger-armed");
          }
        }, 5000);
        return;
      }
      armed = false;
      btn.textContent = orig;
      btn.classList.remove("danger-armed");
      actionFn();
    });
  }

  function renderAdminState(data) {
    els.contentWrap.hidden = false;
    if (els.gateCard) {
      els.gateCard.hidden = true;
    }

    els.statusList.textContent = "";
    addKv(els.statusList, "AI mode", data.llm_mode || "none");
    addKv(
      els.statusList,
      "Primary /v1 server",
      data.upstream_reachable
        ? "Reachable (" + (data.upstream_model_count || 0) + " models)"
        : (data.llm_mode === "none" ? "Disabled (LLM_MODE=none)" : "Offline / unreachable")
    );
    if (data.fallback_configured) {
      addKv(
        els.statusList,
        "Fallback /v1 server",
        data.fallback_reachable ? "Reachable" : "Offline / unreachable"
      );
    }
    addKv(
      els.statusList,
      "Blackout fallback",
      data.offline_search_fallback ? "Offline manual & card search enabled" : "Disabled"
    );
    addKv(
      els.statusList,
      "Chat history DB",
      data.chat_store && data.chat_store.writable
        ? "Writable (" + fmtBytes(data.chat_store.db_bytes) + ")"
        : "Read-only"
    );
    addKv(
      els.statusList,
      "Admin passcode",
      data.passcode_configured ? "Enabled" : "Not set (open on local network)"
    );

    els.corpusList.textContent = "";
    addKv(
      els.corpusList,
      "Indexed manuals",
      (data.documents || 0) + " manuals (" + (data.pages || 0).toLocaleString() + " pages)"
    );
    renderSearchModels(data.search_models);
    const zims = Array.isArray(data.zim_archives) ? data.zim_archives : [];
    const zimDetails = Array.isArray(data.zim_details) ? data.zim_details : [];
    if (!zims.length) {
      addKv(els.corpusList, "Kiwix encyclopedias", "None installed");
    } else if (zims.length <= 4) {
      addKv(els.corpusList, "Kiwix encyclopedias", zims.length + " installed (" + zims.join(", ") + ")");
    } else {
      const totalZimBytes = zimDetails.reduce(function (acc, z) {
        return acc + Number((z && z.size_bytes) || 0);
      }, 0);
      const det = document.createElement("details");
      det.className = "admin-fold";
      const sum = document.createElement("summary");
      sum.textContent =
        zims.length + " archives installed" +
        (totalZimBytes > 0 ? " (" + fmtBytes(totalZimBytes) + ")" : "");
      det.appendChild(sum);
      const ul = document.createElement("ul");
      ul.className = "admin-asset-list";
      (zimDetails.length ? zimDetails : zims.map(function (id) { return { id: id, size_bytes: 0 }; }))
        .forEach(function (item) {
          const li = document.createElement("li");
          const code = document.createElement("span");
          code.textContent = item.id;
          li.appendChild(code);
          if (item.size_bytes > 0) {
            const sz = document.createElement("span");
            sz.className = "admin-asset-meta";
            sz.textContent = fmtBytes(item.size_bytes);
            li.appendChild(sz);
          }
          ul.appendChild(li);
        });
      det.appendChild(ul);
      addKvNode(els.corpusList, "Kiwix encyclopedias", det);
    }

    const pmtiles = Array.isArray(data.pmtiles_archives) ? data.pmtiles_archives : [];
    const pmtilesDetails = Array.isArray(data.pmtiles_details) ? data.pmtiles_details : [];
    if (!pmtiles.length) {
      addKv(els.corpusList, "Offline basemaps", "None installed");
    } else if (pmtilesDetails.length) {
      const wrapNode = document.createElement("div");
      const ul = document.createElement("ul");
      ul.className = "admin-asset-list";
      ul.style.marginTop = "0";
      pmtilesDetails.forEach(function (pm) {
        const li = document.createElement("li");
        const titleSpan = document.createElement("span");
        const lbl = pm.label && pm.label !== pm.filename
          ? pm.label + " (" + pm.filename + ")"
          : pm.filename;
        titleSpan.textContent = lbl;
        li.appendChild(titleSpan);
        if (pm.size_bytes > 0) {
          const sz = document.createElement("span");
          sz.className = "admin-asset-meta";
          sz.textContent = fmtBytes(pm.size_bytes);
          li.appendChild(sz);
        }
        ul.appendChild(li);
      });
      wrapNode.appendChild(ul);
      addKvNode(els.corpusList, "Offline basemaps", wrapNode);
    } else {
      addKv(els.corpusList, "Offline basemaps", pmtiles.join(", "));
    }
    addKv(els.corpusList, "Corpus disk usage", fmtBytes(data.corpus_bytes || 0));

    els.defaultModelSel.textContent = "";
    const autoOpt = document.createElement("option");
    autoOpt.value = "";
    autoOpt.textContent = data.env_default_model
      ? "Use .env OPENAI_MODEL (" + data.env_default_model + ")"
      : "No override (use loaded model, or first from /v1/models)";
    els.defaultModelSel.appendChild(autoOpt);
    (data.models || []).forEach(function (m) {
      const opt = document.createElement("option");
      opt.value = m.id;
      let lbl = m.name ? m.name + " [" + m.id + "]" : m.id;
      if (m.load_state === "loaded") lbl += " \u00b7 Loaded";
      else if (m.load_state === "loading") lbl += " \u00b7 Loading";
      opt.textContent = lbl;
      els.defaultModelSel.appendChild(opt);
    });
    els.defaultModelSel.value = data.default_model || "";

    els.profList.textContent = "";
    (data.profiles || []).forEach(function (prof) {
      const li = document.createElement("li");
      li.className = "row-item";
      const left = document.createElement("div");
      const strong = document.createElement("strong");
      strong.textContent = prof.name;
      const meta = document.createElement("span");
      meta.style.color = "var(--muted)";
      meta.style.marginLeft = "0.45rem";
      const cnt = prof.thread_count || 0;
      meta.textContent = "(" + cnt + (cnt === 1 ? " saved chat)" : " saved chats)");
      left.appendChild(strong);
      left.appendChild(meta);

      const acts = document.createElement("div");
      acts.className = "row-acts";
      if (cnt > 0 && data.chat_store && data.chat_store.writable) {
        const clrBtn = document.createElement("button");
        clrBtn.type = "button";
        clrBtn.className = "btn";
        clrBtn.textContent = "Clear chats";
        armTwoTap(clrBtn, "Confirm clear?", function () {
          clearProfileChats(prof.id, prof.name);
        });
        acts.appendChild(clrBtn);
      }
      if (!prof.is_shared && data.chat_store && data.chat_store.writable) {
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn";
        delBtn.textContent = "Remove profile";
        armTwoTap(delBtn, "Confirm remove?", function () {
          removeProfile(prof.id, prof.name);
        });
        acts.appendChild(delBtn);
      }
      li.appendChild(left);
      li.appendChild(acts);
      els.profList.appendChild(li);
    });

    renderPacksAndZims(data);

    els.manualsList.textContent = "";
    const manuals = data.custom_manuals || [];
    if (!manuals.length) {
      const emptyLi = document.createElement("li");
      emptyLi.className = "row-item";
      emptyLi.style.color = "var(--muted)";
      emptyLi.textContent = "No custom household manuals uploaded yet.";
      els.manualsList.appendChild(emptyLi);
    } else {
      manuals.forEach(function (doc) {
        const li = document.createElement("li");
        li.className = "row-item";
        const left = document.createElement("div");
        left.style.minWidth = "0";
        left.style.flex = "1 1 200px";
        const a = document.createElement("a");
        a.href = "/emergency/reader/" + encodeURIComponent(doc.doc_id) + "/1";
        a.style.color = "var(--accent)";
        a.style.fontWeight = "700";
        a.style.textDecoration = "none";
        a.textContent = doc.title || doc.doc_id;
        const meta = document.createElement("span");
        meta.style.color = "var(--muted)";
        meta.style.marginLeft = "0.45rem";
        meta.textContent = "(" + (doc.page_count || 1) + " pages)";
        left.appendChild(a);
        left.appendChild(meta);

        const acts = document.createElement("div");
        acts.className = "row-acts";
        if (data.custom_writable) {
          const renBtn = document.createElement("button");
          renBtn.type = "button";
          renBtn.className = "btn";
          renBtn.textContent = "Rename";
          renBtn.addEventListener("click", function () {
            a.hidden = true;
            meta.hidden = true;
            renBtn.hidden = true;
            const bar = document.createElement("div");
            bar.className = "admin-rename-bar";
            const inp = document.createElement("input");
            inp.type = "text";
            inp.className = "admin-rename-inp";
            inp.maxLength = 160;
            inp.value = doc.title || doc.doc_id;
            inp.setAttribute("aria-label", "Rename custom manual");
            const saveBtn = document.createElement("button");
            saveBtn.type = "button";
            saveBtn.className = "btn primary";
            saveBtn.textContent = "Save";
            const cancelBtn = document.createElement("button");
            cancelBtn.type = "button";
            cancelBtn.className = "btn";
            cancelBtn.textContent = "Cancel";

            function closeEdit() {
              bar.remove();
              a.hidden = false;
              meta.hidden = false;
              renBtn.hidden = false;
            }

            async function submitEdit() {
              const nextTitle = (inp.value || "").trim();
              if (!nextTitle || nextTitle === (doc.title || doc.doc_id)) {
                closeEdit();
                return;
              }
              saveBtn.disabled = true;
              cancelBtn.disabled = true;
              await renameCustomManual(doc.doc_id, nextTitle);
            }

            cancelBtn.addEventListener("click", closeEdit);
            saveBtn.addEventListener("click", submitEdit);
            inp.addEventListener("keydown", function (ev) {
              if (ev.key === "Enter") {
                ev.preventDefault();
                submitEdit();
              } else if (ev.key === "Escape") {
                ev.preventDefault();
                closeEdit();
              }
            });
            bar.appendChild(inp);
            bar.appendChild(saveBtn);
            bar.appendChild(cancelBtn);
            left.appendChild(bar);
            inp.focus();
            inp.select();
          });
          acts.appendChild(renBtn);

          const rmBtn = document.createElement("button");
          rmBtn.type = "button";
          rmBtn.className = "btn";
          rmBtn.textContent = "Remove";
          armTwoTap(rmBtn, "Confirm remove?", function () {
            removeCustomManual(doc.doc_id, doc.title || doc.doc_id);
          });
          acts.appendChild(rmBtn);
        }
        li.appendChild(left);
        li.appendChild(acts);
        els.manualsList.appendChild(li);
      });
    }
  }

  function packKindLabel(kind) {
    if (kind === "pdf") return "Manuals";
    if (kind === "zim") return "Kiwix ZIM";
    if (kind === "pmtiles") return "Basemap";
    if (kind === "binder") return "Print Cards";
    return kind || "Pack";
  }

  function renderJobCardDom(job) {
    let ui = activeJobPollers.get(job.job_id);
    if (!ui) {
      const card = document.createElement("div");
      card.className = "pack-job-card";
      const top = document.createElement("div");
      top.className = "pack-job-top";
      const titleEl = document.createElement("span");
      const badgeEl = document.createElement("span");
      badgeEl.className = "pack-job-badge";
      top.appendChild(titleEl);
      top.appendChild(badgeEl);
      const stageEl = document.createElement("div");
      stageEl.className = "pack-job-stage";
      const bar = document.createElement("div");
      bar.className = "pack-job-bar";
      const fill = document.createElement("div");
      fill.className = "pack-job-fill";
      bar.appendChild(fill);
      card.appendChild(top);
      card.appendChild(stageEl);
      card.appendChild(bar);
      els.packJobsBox.hidden = false;
      els.packJobsBox.prepend(card);
      ui = { card: card, titleEl: titleEl, badgeEl: badgeEl, stageEl: stageEl, fill: fill, polling: false };
      activeJobPollers.set(job.job_id, ui);
    }
    const st = job.status || "queued";
    ui.titleEl.textContent = job.title || job.target_id || "Content pack";
    ui.fill.style.width = Math.max(6, Math.min(100, Number(job.progress_pct || 8))) + "%";
    ui.card.classList.remove("ok", "err");
    if (st === "ready") {
      ui.card.classList.add("ok");
      ui.badgeEl.textContent = "Ready";
      ui.stageEl.textContent = job.stage || "Completed.";
    } else if (st === "error") {
      ui.card.classList.add("err");
      ui.badgeEl.textContent = "Error";
      ui.stageEl.textContent = (job.stage || "Failed") + (job.error ? ": " + job.error : "");
    } else {
      ui.badgeEl.textContent =
        st === "indexing" ? "Indexing" : (st === "downloading" ? "Downloading" : "Queued");
      ui.stageEl.textContent = job.stage || "Working...";
    }
    return ui;
  }

  function ensureJobPoller(job) {
    const ui = renderJobCardDom(job);
    const st = job.status || "queued";
    if (st === "ready" || st === "error" || ui.polling) {
      return;
    }
    ui.polling = true;
    async function tick() {
      try {
        const resp = await fetch(
          "/emergency/admin/api/jobs/" + encodeURIComponent(job.job_id),
          { headers: adminHeaders() }
        );
        if (!resp.ok) {
          ui.polling = false;
          return;
        }
        const cur = await resp.json();
        renderJobCardDom(cur);
        if (cur.status === "ready") {
          ui.polling = false;
          await loadStatus(true);
          return;
        }
        if (cur.status === "error") {
          ui.polling = false;
          return;
        }
      } catch (_) {}
      setTimeout(tick, 500);
    }
    setTimeout(tick, 400);
  }

  function renderPacksAndZims(data) {
    if (!els.packsList || !els.customZimsList) return;
    const writable = data.corpus_writable !== false;
    if (els.packsRoNote) {
      els.packsRoNote.hidden = writable;
    }
    if (els.zimAddBtn) els.zimAddBtn.disabled = !writable;
    if (els.zimUrlInp) els.zimUrlInp.disabled = !writable;
    if (els.zimTitleInp) els.zimTitleInp.disabled = !writable;

    const jobs = Array.isArray(data.pack_jobs) ? data.pack_jobs : [];
    jobs.slice(0, 4).reverse().forEach(function (jb) {
      if (jb && jb.job_id && (activeJobPollers.has(jb.job_id) || jb.status !== "ready")) {
        ensureJobPoller(jb);
      }
    });

    els.packsList.textContent = "";
    const packs = Array.isArray(data.content_packs) ? data.content_packs : [];
    packs.forEach(function (pk) {
      const li = document.createElement("li");
      li.className = "pack-row";
      li.dataset.packId = pk.id;

      const head = document.createElement("div");
      head.className = "pack-head";

      const titleWrap = document.createElement("div");
      titleWrap.className = "pack-title-wrap";
      const titleLine = document.createElement("div");
      titleLine.className = "pack-title-line";
      const strong = document.createElement("strong");
      strong.textContent = pk.title || pk.id;
      titleLine.appendChild(strong);

      const kindBadge = document.createElement("span");
      kindBadge.className = "pack-badge";
      kindBadge.textContent = packKindLabel(pk.kind);
      titleLine.appendChild(kindBadge);

      const stateBadge = document.createElement("span");
      if (pk.state === "installed") {
        stateBadge.className = "pack-badge installed";
        const szTxt = pk.installed_bytes > 0 ? " \u00b7 " + fmtBytes(pk.installed_bytes) : "";
        stateBadge.textContent = "Installed" + szTxt;
      } else if (pk.state === "partial") {
        stateBadge.className = "pack-badge partial";
        stateBadge.textContent =
          "Partial (" + (pk.artifact_present || 0) + "/" + (pk.artifact_total || 0) + ")";
      } else {
        stateBadge.className = "pack-badge";
        stateBadge.textContent =
          "Available" + (pk.estimated_size_mb ? " \u00b7 ~" + pk.estimated_size_mb + " MB" : "");
      }
      titleLine.appendChild(stateBadge);
      titleWrap.appendChild(titleLine);

      if (pk.description) {
        const desc = document.createElement("p");
        desc.className = "pack-desc";
        desc.textContent = pk.description;
        titleWrap.appendChild(desc);
      }

      const acts = document.createElement("div");
      acts.className = "row-acts";
      if (writable) {
        const actBtn = document.createElement("button");
        actBtn.type = "button";
        const isInstalled = pk.state === "installed";
        actBtn.className = isInstalled ? "btn" : "btn primary";
        actBtn.textContent = isInstalled ? "Check / Update" : "Install";
        actBtn.addEventListener("click", function () {
          actBtn.disabled = true;
          triggerPackAction(pk.id, pk.title || pk.id, isInstalled).finally(function () {
            if (actBtn.isConnected) actBtn.disabled = false;
          });
        });
        acts.appendChild(actBtn);
      }

      head.appendChild(titleWrap);
      head.appendChild(acts);
      li.appendChild(head);

      const cliCmd = pk.state === "installed" ? pk.cli_update_cmd : pk.cli_install_cmd;
      if (cliCmd) {
        const det = document.createElement("details");
        det.className = "pack-cli";
        const sum = document.createElement("summary");
        sum.textContent = "CLI command";
        det.appendChild(sum);
        const box = document.createElement("div");
        box.className = "pack-cli-box";
        const code = document.createElement("code");
        code.textContent = cliCmd;
        const copyBtn = document.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "btn";
        copyBtn.textContent = "Copy";
        copyBtn.addEventListener("click", function () {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(cliCmd).then(function () {
              copyBtn.textContent = "Copied";
              setTimeout(function () {
                if (copyBtn.isConnected) copyBtn.textContent = "Copy";
              }, 1800);
            });
          }
        });
        box.appendChild(code);
        box.appendChild(copyBtn);
        det.appendChild(box);
        li.appendChild(det);
      }

      els.packsList.appendChild(li);
    });

    els.customZimsList.textContent = "";
    const czims = Array.isArray(data.custom_zims) ? data.custom_zims : [];
    if (!czims.length) {
      const emptyZ = document.createElement("li");
      emptyZ.className = "row-item";
      emptyZ.style.color = "var(--muted)";
      emptyZ.textContent = "No custom Kiwix ZIM archives added yet.";
      els.customZimsList.appendChild(emptyZ);
    } else {
      czims.forEach(function (zm) {
        const li = document.createElement("li");
        li.className = "row-item";
        li.dataset.zimId = zm.zim_id;
        const left = document.createElement("div");
        const a = document.createElement("a");
        a.href = zm.browse_url || "/kiwix/";
        a.style.color = "var(--accent)";
        a.style.fontWeight = "700";
        a.style.textDecoration = "none";
        a.textContent = zm.title || zm.filename || zm.zim_id;
        const meta = document.createElement("span");
        meta.style.color = "var(--muted)";
        meta.style.marginLeft = "0.45rem";
        meta.textContent = "(" + zm.filename + " \u00b7 " + fmtBytes(zm.size_bytes || 0) + ")";
        left.appendChild(a);
        left.appendChild(meta);

        const acts = document.createElement("div");
        acts.className = "row-acts";
        const openA = document.createElement("a");
        openA.className = "btn";
        openA.href = zm.browse_url || "/kiwix/";
        openA.textContent = "Open";
        acts.appendChild(openA);
        if (writable) {
          const rmBtn = document.createElement("button");
          rmBtn.type = "button";
          rmBtn.className = "btn";
          rmBtn.textContent = "Remove";
          armTwoTap(rmBtn, "Confirm remove?", function () {
            removeCustomZim(zm.zim_id, zm.title || zm.filename || zm.zim_id);
          });
          acts.appendChild(rmBtn);
        }
        li.appendChild(left);
        li.appendChild(acts);
        els.customZimsList.appendChild(li);
      });
    }
  }

  async function loadStatus(preserveBanner) {
    try {
      const resp = await fetch("/emergency/admin/api/status", { headers: adminHeaders() });
      const data = await resp.json().catch(function () { return {}; });
      if (resp.status === 401) {
        els.contentWrap.hidden = true;
        els.gateCard.hidden = false;
        if (getSavedPasscode()) {
          showBanner(data.detail || "Invalid admin passcode.", true);
        }
        return;
      }
      if (!resp.ok) {
        showBanner(data.detail || "Could not load appliance status.", true);
        return;
      }
      if (!preserveBanner) {
        showBanner("", false);
      }
      renderAdminState(data);
    } catch (err) {
      showBanner("Could not reach appliance admin API: " + err, true);
    }
  }

  async function saveDefaultModel() {
    try {
      const resp = await fetch("/emergency/admin/api/settings", {
        method: "POST",
        headers: adminHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ default_model: els.defaultModelSel.value || "" })
      });
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok) {
        showBanner(data.detail || "Could not save default model.", true);
        return;
      }
      await loadStatus(true);
      showBanner("Saved household default AI model.", false);
    } catch (err) {
      showBanner("Failed saving default model: " + err, true);
    }
  }

  async function addProfile() {
    const name = (els.profNewInp.value || "").trim();
    if (!name) return;
    try {
      const resp = await fetch("/emergency/chat/api/profiles", {
        method: "POST",
        headers: adminHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ name: name })
      });
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok) {
        showBanner(data.detail || "Could not create profile.", true);
        return;
      }
      els.profNewInp.value = "";
      await loadStatus(true);
      showBanner("Added profile \"" + data.name + "\".", false);
    } catch (err) {
      showBanner("Failed adding profile: " + err, true);
    }
  }

  async function removeProfile(profileId, name) {
    try {
      const resp = await fetch(
        "/emergency/admin/api/profiles/" + encodeURIComponent(profileId),
        { method: "DELETE", headers: adminHeaders() }
      );
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok) {
        showBanner(data.detail || "Could not remove profile.", true);
        return;
      }
      await loadStatus(true);
      showBanner("Removed profile \"" + name + "\" and its saved chats.", false);
    } catch (err) {
      showBanner("Failed removing profile: " + err, true);
    }
  }

  async function clearProfileChats(profileId, label) {
    const q = profileId ? "?profile_id=" + encodeURIComponent(profileId) : "";
    try {
      const resp = await fetch("/emergency/admin/api/threads" + q, {
        method: "DELETE",
        headers: adminHeaders()
      });
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok) {
        showBanner(data.detail || "Could not clear saved chats.", true);
        return;
      }
      await loadStatus(true);
      showBanner(
        "Cleared " + (data.deleted || 0) + " saved chat(s)" + (label ? " for " + label : "") + ".",
        false
      );
    } catch (err) {
      showBanner("Failed clearing chats: " + err, true);
    }
  }

  async function renameCustomManual(docId, nextTitle) {
    try {
      const resp = await fetch(
        "/emergency/manuals/custom/" + encodeURIComponent(docId),
        {
          method: "PATCH",
          headers: adminHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ title: nextTitle })
        }
      );
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok) {
        showBanner(data.detail || "Could not rename custom manual.", true);
        await loadStatus(true);
        return;
      }
      await loadStatus(true);
      showBanner("Renamed manual to \"" + (data.title || nextTitle) + "\".", false);
    } catch (err) {
      showBanner("Failed renaming manual: " + err, true);
    }
  }

  async function triggerPackAction(packId, title, doUpdate) {
    try {
      const resp = await fetch(
        "/emergency/admin/api/packs/" + encodeURIComponent(packId) + "/install",
        {
          method: "POST",
          headers: adminHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ update: !!doUpdate })
        }
      );
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok) {
        showBanner(data.detail || "Could not start pack download.", true);
        return;
      }
      showBanner(
        (doUpdate ? "Checking updates for \"" : "Started installing \"") + title + "\"...",
        false
      );
      if (data.job_id) {
        ensureJobPoller(data);
      }
    } catch (err) {
      showBanner("Failed starting pack job: " + err, true);
    }
  }

  async function addCustomZimFromUrl() {
    const rawUrl = (els.zimUrlInp && els.zimUrlInp.value || "").trim();
    if (!rawUrl) return;
    const customTitle = (els.zimTitleInp && els.zimTitleInp.value || "").trim();
    if (els.zimAddBtn) els.zimAddBtn.disabled = true;
    try {
      const resp = await fetch("/emergency/admin/api/zims/url", {
        method: "POST",
        headers: adminHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ url: rawUrl, title: customTitle })
      });
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok) {
        showBanner(data.detail || "Could not fetch ZIM URL.", true);
        return;
      }
      if (els.zimUrlInp) els.zimUrlInp.value = "";
      if (els.zimTitleInp) els.zimTitleInp.value = "";
      showBanner("Started downloading custom ZIM archive...", false);
      if (data.job_id) {
        ensureJobPoller(data);
      }
    } catch (err) {
      showBanner("Failed starting ZIM download: " + err, true);
    } finally {
      if (els.zimAddBtn) els.zimAddBtn.disabled = false;
    }
  }

  async function removeCustomZim(zimId, label) {
    try {
      const resp = await fetch(
        "/emergency/admin/api/zims/custom/" + encodeURIComponent(zimId),
        { method: "DELETE", headers: adminHeaders() }
      );
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok) {
        showBanner(data.detail || "Could not remove custom ZIM archive.", true);
        return;
      }
      await loadStatus(true);
      showBanner("Removed \"" + label + "\" from custom ZIM archives.", false);
    } catch (err) {
      showBanner("Failed removing ZIM archive: " + err, true);
    }
  }

  async function removeCustomManual(docId, title) {
    try {
      const resp = await fetch(
        "/emergency/manuals/custom/" + encodeURIComponent(docId),
        { method: "DELETE", headers: adminHeaders() }
      );
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok) {
        showBanner(data.detail || "Could not remove custom manual.", true);
        return;
      }
      await loadStatus(true);
      showBanner("Removed \"" + title + "\" from custom household manuals.", false);
    } catch (err) {
      showBanner("Failed removing manual: " + err, true);
    }
  }

  if (els.unlockBtn && els.passInp) {
    els.passInp.value = getSavedPasscode();
    els.unlockBtn.addEventListener("click", function () {
      savePasscode(els.passInp.value.trim());
      loadStatus();
    });
    els.passInp.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        savePasscode(els.passInp.value.trim());
        loadStatus();
      }
    });
  }

  els.saveModelBtn.addEventListener("click", saveDefaultModel);
  els.profAddBtn.addEventListener("click", addProfile);
  els.profNewInp.addEventListener("keydown", function (e) {
    if (e.key === "Enter") {
      e.preventDefault();
      addProfile();
    }
  });
  armTwoTap(els.clearAllBtn, "Confirm clear every chat?", function () {
    clearProfileChats("", "all profiles");
  });
  if (els.zimUrlForm) {
    els.zimUrlForm.addEventListener("submit", function (e) {
      e.preventDefault();
      addCustomZimFromUrl();
    });
  }

  if (!needsPasscode || getSavedPasscode()) {
    loadStatus();
  }
})();
"""


def render_admin_page(*, show_ai_chat: bool = True, requires_passcode: bool = False) -> str:
    """Render the zero-CDN Settings & Admin page (`/emergency/admin`)."""
    site_hdr = render_site_header(
        title="Settings & Admin",
        subtitle=(
            "Manage household chat profiles, default AI model, offline corpus storage, "
            "and uploaded manuals."
        ),
        active="admin",
        show_ai_chat=show_ai_chat,
    )
    pass_note = (
        "Enter the admin passcode configured in ADMIN_PASSCODE (or UPLOAD_API_KEY) to unlock "
        "appliance settings."
        if requires_passcode
        else "No admin passcode is set in .env, so settings are open on your local network. "
        "Set ADMIN_PASSCODE in .env to require a passcode."
    )
    gate_hidden = "" if requires_passcode else " hidden"
    content_hidden = " hidden" if requires_passcode else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Settings &amp; Admin | Stormlamp</title>
  <style>
{BASE_THEME_CSS}
{_ADMIN_CSS}
  </style>
</head>
<body>
<div class="wrap" data-needs-passcode="{1 if requires_passcode else 0}">
  {site_hdr}
  <div id="admin-banner" class="admin-banner" hidden role="status"></div>

  <section class="admin-card" id="passcode-card"{gate_hidden}>
    <h2>Admin Passcode</h2>
    <p class="admin-sub" id="admin-lock-note">{html.escape(pass_note)}</p>
    <div class="pass-gate">
      <input type="password" id="admin-passcode-inp" placeholder="Enter admin passcode"
        aria-label="Admin passcode">
      <button type="button" class="btn primary" id="btn-unlock-admin">Unlock</button>
    </div>
  </section>

  <div id="admin-content"{content_hidden}>
    <div id="admin-search-warn" class="callout-warn" hidden role="status">
      <strong>Library search is weaker than it should be.</strong>
      <ul class="search-problems" id="admin-search-problems"></ul>
      <div class="search-fixes" id="admin-search-fixes"></div>
      <details class="search-details">
        <summary>Details</summary>
        <ul class="search-problems" id="admin-search-details"></ul>
      </details>
    </div>

    <div class="admin-grid">
      <section class="admin-card">
        <h2>AI &amp; Failover Status</h2>
        <p class="admin-sub">Live AI mode, model server reachability, and blackout fallback.</p>
        <dl class="kv-list" id="appliance-kv"></dl>
      </section>

      <section class="admin-card">
        <h2>Offline Library Storage</h2>
        <p class="admin-sub">Manuals, page scans, encyclopedias, and vector basemaps on disk.</p>
        <dl class="kv-list" id="corpus-kv"></dl>
      </section>
    </div>

    <section class="admin-card">
      <h2>Default AI Model</h2>
      <p class="admin-sub">
        Used when a household member leaves the chat model picker on Default. If unset here,
        Stormlamp uses <code>OPENAI_MODEL</code> from <code>.env</code> (or an already-loaded /
        first model from <code>/v1/models</code>).
      </p>
      <div class="inline-form">
        <select id="admin-default-model" aria-label="Default AI model"></select>
        <button type="button" class="btn primary" id="btn-save-model">Save Default Model</button>
      </div>
    </section>

    <section class="admin-card">
      <h2>Household Profiles &amp; Saved Chats</h2>
      <p class="admin-sub">
        Profiles separate saved chat lists on shared Wi-Fi without requiring accounts or passwords.
      </p>
      <div class="inline-form">
        <input type="text" id="admin-prof-name" maxlength="40"
          placeholder="Add person (e.g. Mom, Dad, Kids)" aria-label="New profile name">
        <button type="button" class="btn primary" id="btn-admin-add-prof">Add Profile</button>
        <button type="button" class="btn" id="btn-clear-all-chats">Clear All Chat History</button>
      </div>
      <ul class="row-list" id="admin-prof-list"></ul>
    </section>

    <section class="admin-card" id="admin-packs-card">
      <h2>Content Packs &amp; Kiwix Archives</h2>
      <p class="admin-sub">
        Install optional manuals, Kiwix encyclopedias, or regional basemaps while online, or check
        installed packs for upstream updates. New ZIM archives appear in Encyclopedia and search
        immediately without restarting containers.
      </p>
      <div id="admin-packs-ro-note" class="callout-warn" hidden>
        <strong>Library is mounted read-only (Lite mode):</strong> use the folded
        <code>CLI command</code> on the host to install or update packs.
      </div>
      <div id="admin-pack-jobs" class="pack-jobs" hidden aria-live="polite"></div>
      <ul class="row-list" id="admin-packs-list"></ul>

      <div class="sub-divider">
        <h3>Custom Kiwix ZIM Archives</h3>
        <p class="admin-sub">
          Paste a direct <code>.zim</code> download URL (for example from
          <code>download.kiwix.org/zim/</code>) to add any regional Wikipedia, medical, veterinary,
          or repair archive into <code>zims/local_custom_zims/</code>.
        </p>
        <form id="admin-zim-form" class="zim-url-form">
          <input type="text" id="admin-zim-url-inp" class="zim-url-inp" required
            placeholder="Paste direct .zim URL (download.kiwix.org/zim/...)"
            aria-label="Direct Kiwix ZIM URL">
          <input type="text" id="admin-zim-title-inp" class="zim-title-inp" maxlength="160"
            placeholder="Title (optional)" aria-label="Optional ZIM title">
          <button type="submit" class="btn primary" id="btn-admin-add-zim">Fetch ZIM</button>
        </form>
        <ul class="row-list" id="admin-custom-zims-list"></ul>
      </div>
    </section>

    <section class="admin-card">
      <div style="display:flex;justify-content:space-between;align-items:baseline;
                  flex-wrap:wrap;gap:0.5rem;">
        <h2>Custom Household Manuals</h2>
        <a class="btn" href="/emergency/upload">+ Upload Manual</a>
      </div>
      <p class="admin-sub">
        PDF, Markdown, and text guides stored in <code>pdfs/local_custom_pdfs/</code>.
      </p>
      <ul class="row-list" id="admin-manuals-list"></ul>
    </section>
  </div>
</div>
<script>{_ADMIN_JS}</script>
</body>
</html>"""
