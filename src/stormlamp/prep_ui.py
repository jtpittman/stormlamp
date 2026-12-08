"""Zero-CDN, mobile-first Household Supply Planner web UI (/emergency/prep).

Renders a self-contained HTML5 page with inline CSS and pure client-side JS
so household supply math, US/Metric conversion, interactive checklists,
plain-text/chat-prompt exports, and printable binder sheets keep working
over plain HTTP (:8081) even when WAN, LLM, and LAN drop after load.
"""

from __future__ import annotations

import html
import json
import re
import tomllib
from pathlib import Path
from typing import Any

from stormlamp.prep_specs import get_prep_buying_specs_payload
from stormlamp.ui_theme import render_nav_links

_CSS = """
  :root {
    --bg: #f6f5f2;
    --card: #ffffff;
    --subtle: #f1efe9;
    --ink: #18181b;
    --muted: #57534e;
    --line: #e4e1d9;
    --line-strong: #c9c4b8;
    --accent: #1d3557;
    --accent-soft: #eef3f9;
    --brand: #991b1b;
    --ok: #166534;
    --warn-bg: #fffbeb;
    --warn-line: #eab308;
    --warn-ink: #713f12;
    --danger-bg: #fef2f2;
    --danger-line: #dc2626;
    --danger-ink: #7f1d1d;
    --radius: 10px;
  }

  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  body {
    margin: 0;
    padding: 0 0 2.5rem 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    background: var(--bg);
    color: var(--ink);
    line-height: 1.45;
    -webkit-font-smoothing: antialiased;
    font-variant-numeric: tabular-nums;
  }

  .wrap {
    max-width: 1040px;
    margin: 0 auto;
    padding: 1rem;
  }

  header.site-hdr {
    background: var(--card);
    border: 1px solid var(--line);
    border-top: 3px solid var(--brand);
    border-radius: var(--radius);
    padding: 0.9rem 1.1rem 0.75rem;
    margin-bottom: 0.85rem;
  }
  .hdr-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
  }
  h1 {
    margin: 0;
    font-size: 1.35rem;
    font-weight: 700;
    letter-spacing: -0.015em;
    color: var(--ink);
  }
  .subtitle {
    margin: 0.25rem 0 0;
    font-size: 0.88rem;
    color: var(--muted);
  }
  .unit-switch {
    display: inline-flex;
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 2px;
    flex-shrink: 0;
  }
  .unit-switch button {
    border: 0;
    background: transparent;
    color: var(--muted);
    font-size: 0.8rem;
    font-weight: 600;
    padding: 0.3rem 0.65rem;
    border-radius: 5px;
    cursor: pointer;
    min-height: 36px;
  }
  .unit-switch button.active {
    background: var(--card);
    color: var(--ink);
    box-shadow: 0 1px 2px rgba(0,0,0,0.08);
  }
  .navlinks {
    display: flex;
    gap: 0.25rem 0.35rem;
    flex-wrap: wrap;
    align-items: center;
    margin-top: 0.65rem;
    padding-top: 0.55rem;
    border-top: 1px solid var(--line);
    font-size: 0.82rem;
  }
  .navlinks a {
    color: var(--muted);
    text-decoration: none;
    font-weight: 500;
    padding: 0.22rem 0.5rem;
    border-radius: 6px;
    transition: background 0.1s, color 0.1s;
    white-space: nowrap;
  }
  .navlinks a:hover { color: var(--accent); background: var(--subtle); }
  .navlinks a.active {
    color: var(--accent);
    background: var(--accent-soft);
    font-weight: 700;
  }
  .nav-toggle-chk,
  .nav-toggle-lbl {
    display: none;
  }

  .setup-card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.9rem 1.1rem;
    margin-bottom: 0.85rem;
  }
  .setup-row {
    display: flex;
    align-items: center;
    gap: 0.65rem 1rem;
    flex-wrap: wrap;
    padding-bottom: 0.7rem;
    margin-bottom: 0.7rem;
    border-bottom: 1px solid var(--line);
  }
  .setup-label {
    font-size: 0.82rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
    min-width: 78px;
  }
  .duration-controls {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.4rem;
    flex: 1;
  }
  .pill {
    border: 1px solid var(--line-strong);
    background: var(--card);
    color: var(--ink);
    font-size: 0.88rem;
    font-weight: 600;
    padding: 0.38rem 0.7rem;
    min-height: 36px;
    border-radius: 7px;
    cursor: pointer;
    transition: background 0.1s, border-color 0.1s;
  }
  .pill:hover { border-color: var(--accent); }
  .pill.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }
  .invalid-days .summary-strip, .invalid-days .plan-sec,
  .invalid-days .export-card, .invalid-days .print-header { display: none !important; }
  .custom-days {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    margin-left: 0.15rem;
    font-size: 0.84rem;
    color: var(--muted);
  }
  .custom-days input {
    width: 58px;
    min-height: 36px;
    padding: 0.25rem 0.35rem;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    text-align: center;
    font-size: 0.9rem;
    font-weight: 700;
    color: var(--ink);
    background: var(--card);
    -moz-appearance: textfield;
  }
  .custom-days input::-webkit-outer-spin-button,
  .custom-days input::-webkit-inner-spin-button {
    -webkit-appearance: none;
    margin: 0;
  }
  .custom-days input:focus {
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.15);
  }

  .people-grid {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 0.55rem;
    margin-bottom: 0.7rem;
  }
  .counter-box {
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 0.45rem 0.5rem;
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
  }
  .counter-box label {
    font-size: 0.78rem;
    font-weight: 600;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .stepper {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.25rem;
  }
  .step-btn {
    width: 36px;
    height: 36px;
    border: 1px solid var(--line-strong);
    background: var(--card);
    color: var(--ink);
    border-radius: 6px;
    font-size: 1rem;
    font-weight: 700;
    line-height: 1;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }
  .step-btn:hover { border-color: var(--accent); background: var(--accent-soft); }
  .step-val {
    font-size: 0.98rem;
    font-weight: 700;
    min-width: 1.5rem;
    text-align: center;
  }

  .sub-inline {
    display: flex;
    flex-wrap: wrap;
    gap: 0.65rem 1.2rem;
    align-items: center;
    background: var(--accent-soft);
    border: 1px solid #cbd9ec;
    border-radius: 8px;
    padding: 0.5rem 0.75rem;
    margin-bottom: 0.7rem;
    font-size: 0.85rem;
  }
  .sub-inline[hidden] { display: none; }
  .sub-group {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    flex-wrap: wrap;
  }
  .sub-group[hidden] { display: none; }
  .sub-group span { font-weight: 600; color: var(--accent); font-size: 0.82rem; }
  .mini-pill {
    border: 1px solid #b5c7df;
    background: var(--card);
    color: var(--ink);
    font-size: 0.8rem;
    font-weight: 600;
    padding: 0.22rem 0.55rem;
    border-radius: 6px;
    cursor: pointer;
    min-height: 36px;
  }
  .mini-pill.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }

  details.more-setup {
    border-top: 1px solid var(--line);
    padding-top: 0.55rem;
  }
  details.more-setup summary {
    cursor: pointer;
    list-style: none;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    font-size: 0.86rem;
    font-weight: 600;
    color: var(--accent);
    user-select: none;
    padding: 0.15rem 0;
  }
  details.more-setup summary::-webkit-details-marker { display: none; }
  .summary-left {
    display: flex;
    align-items: center;
    gap: 0.45rem;
    flex-wrap: wrap;
  }
  .summary-tags {
    font-weight: 400;
    color: var(--muted);
    font-size: 0.83rem;
  }
  .chev {
    font-size: 0.78rem;
    color: var(--muted);
    transition: transform 0.15s;
  }
  details.more-setup[open] .chev { transform: rotate(180deg); }

  .drawer-body {
    margin-top: 0.7rem;
    display: grid;
    gap: 0.75rem;
  }
  .drawer-group {
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
  }
  .drawer-group-title {
    font-size: 0.78rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
  }
  .chip-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
    align-items: center;
  }
  .chip {
    border: 1px solid var(--line-strong);
    background: var(--card);
    color: var(--ink);
    font-size: 0.84rem;
    font-weight: 500;
    padding: 0.34rem 0.68rem;
    border-radius: 7px;
    cursor: pointer;
    min-height: 34px;
  }
  .chip:hover { border-color: var(--accent); }
  .chip.active {
    background: var(--accent-soft);
    border-color: var(--accent);
    color: var(--accent);
    font-weight: 600;
  }

  .summary-strip {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.85rem 1.1rem;
    margin-bottom: 1rem;
    display: grid;
    grid-template-columns: 1fr 1fr 1.15fr;
    gap: 0.85rem;
    align-items: center;
  }
  .stat {
    display: flex;
    flex-direction: column;
    gap: 0.12rem;
    padding-right: 0.75rem;
    border-right: 1px solid var(--line);
  }
  .stat:last-child { border-right: 0; padding-right: 0; }
  .stat-k {
    font-size: 0.75rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
  }
  .stat-v {
    font-size: 1.32rem;
    font-weight: 750;
    letter-spacing: -0.02em;
    color: var(--ink);
    line-height: 1.2;
  }
  .stat-sub {
    font-size: 0.81rem;
    color: var(--muted);
  }
  .progress-wrap {
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }
  .progress-top {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 0.5rem;
  }
  .progress-count {
    font-size: 0.88rem;
    font-weight: 700;
    color: var(--ok);
  }
  .progress-bar {
    height: 6px;
    background: var(--subtle);
    border-radius: 99px;
    overflow: hidden;
  }
  .progress-fill {
    height: 100%;
    background: var(--ok);
    width: 0%;
    transition: width 0.2s ease;
  }
  .mini-actions {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
  }
  .btn {
    border: 1px solid var(--line-strong);
    background: var(--card);
    color: var(--ink);
    font-size: 0.82rem;
    font-weight: 600;
    padding: 0.34rem 0.68rem;
    border-radius: 7px;
    cursor: pointer;
    min-height: 32px;
  }
  .btn:hover { border-color: var(--accent); color: var(--accent); }
  .btn.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }
  .btn.primary:hover { opacity: 0.92; color: #ffffff; }
  .btn.subtle {
    background: transparent;
    border-color: transparent;
    color: var(--muted);
    padding: 0.3rem 0.45rem;
  }
  .btn.subtle:hover { color: var(--ink); border-color: var(--line); }
  .btn.subtle.armed {
    color: var(--danger-line);
    border-color: currentColor;
    font-weight: 700;
  }
  .btn[hidden] { display: none; }

  section.plan-sec {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 1rem 1.1rem;
    margin-bottom: 0.85rem;
  }
  .sec-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 0.65rem;
    flex-wrap: wrap;
    margin-bottom: 0.65rem;
  }
  .sec-head h2 {
    margin: 0;
    font-size: 1.08rem;
    font-weight: 700;
    letter-spacing: -0.01em;
  }
  .sec-meta {
    font-size: 0.84rem;
    color: var(--muted);
    font-weight: 500;
  }
  .mode-toggle {
    display: inline-flex;
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 2px;
  }
  .mode-toggle button {
    border: 0;
    background: transparent;
    color: var(--muted);
    font-size: 0.78rem;
    font-weight: 600;
    padding: 0.24rem 0.58rem;
    border-radius: 5px;
    cursor: pointer;
  }
  .mode-toggle button.active {
    background: var(--card);
    color: var(--ink);
    box-shadow: 0 1px 2px rgba(0,0,0,0.08);
  }

  .note-box {
    border-radius: 8px;
    padding: 0.58rem 0.78rem;
    font-size: 0.85rem;
    margin-bottom: 0.65rem;
    line-height: 1.45;
  }
  .note-box.info {
    background: var(--subtle);
    border-left: 3px solid var(--accent);
    color: var(--ink);
  }
  .note-box.warn {
    background: var(--warn-bg);
    border-left: 3px solid var(--warn-line);
    color: var(--warn-ink);
  }
  .note-box.safety {
    background: var(--danger-bg);
    border-left: 3px solid var(--danger-line);
    color: var(--danger-ink);
  }
  .note-box strong { font-weight: 700; }

  ul.checklist {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  li.check-item {
    display: flex;
    align-items: flex-start;
    gap: 0.68rem;
    padding: 0.58rem 0.35rem;
    border-top: 1px solid var(--line);
    cursor: pointer;
    border-radius: 6px;
  }
  li.check-item:first-child { border-top: 0; }
  li.check-item:hover { background: #faf9f6; }
  li.check-item input[type="checkbox"] {
    width: 18px;
    height: 18px;
    margin: 0.14rem 0 0;
    accent-color: var(--ok);
    cursor: pointer;
    flex-shrink: 0;
  }
  .item-body { flex: 1; min-width: 0; }
  .item-top {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 0.6rem;
    flex-wrap: wrap;
  }
  .item-title {
    font-size: 0.93rem;
    font-weight: 600;
    color: var(--ink);
  }
  .item-qty {
    font-size: 0.88rem;
    font-weight: 700;
    color: var(--accent);
    white-space: nowrap;
  }
  .item-note {
    margin-top: 0.14rem;
    font-size: 0.83rem;
    color: var(--muted);
  }
  li.check-item.checked .item-title,
  li.check-item.checked .item-qty {
    text-decoration: line-through;
    color: var(--muted);
  }
  li.check-item.checked .item-note { opacity: 0.6; }

  li.gear-drawer-row {
    list-style: none;
    padding: 0 0.35rem 0.55rem 2.15rem;
    margin-top: -0.22rem;
  }
  .drawer-toggle-btn {
    display: inline-flex;
    align-items: center;
    gap: 0.32rem;
    padding: 0.2rem 0.52rem;
    border-radius: 6px;
    border: 1px solid var(--line);
    background: var(--subtle);
    color: var(--accent);
    font-size: 0.78rem;
    font-weight: 600;
    cursor: pointer;
    line-height: 1.3;
    transition: background 0.1s, border-color 0.1s;
  }
  .drawer-toggle-btn:hover,
  .drawer-toggle-btn:focus-visible {
    border-color: var(--accent);
    background: var(--accent-soft);
    outline: none;
  }
  .drawer-toggle-btn[aria-expanded="true"] {
    background: var(--accent-soft);
    border-color: var(--accent);
  }
  .spec-drawer-panel {
    margin-top: 0.45rem;
    background: var(--subtle);
    border: 1px solid var(--line);
    border-left: 3px solid var(--accent);
    border-radius: 8px;
    padding: 0.68rem 0.85rem;
    font-size: 0.82rem;
    color: var(--ink);
  }
  .spec-drawer-panel[hidden] { display: none; }
  .spec-drawer-summary {
    margin: 0 0 0.45rem;
    color: var(--muted);
    font-size: 0.82rem;
  }
  .spec-drawer-heading {
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
    margin: 0.45rem 0 0.25rem;
  }
  .spec-drawer-heading:first-child { margin-top: 0; }
  .spec-list {
    margin: 0 0 0.45rem;
    padding-left: 1.15rem;
  }
  .spec-list li {
    margin-bottom: 0.22rem;
    line-height: 1.4;
  }
  .spec-safety-note {
    background: var(--warn-bg);
    border: 1px solid #f5d87d;
    border-left: 3px solid var(--warn-line);
    border-radius: 6px;
    padding: 0.45rem 0.65rem;
    margin: 0.45rem 0;
    font-size: 0.8rem;
    color: var(--warn-ink);
  }
  .spec-comp-card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 6px;
    padding: 0.45rem 0.6rem;
    margin-bottom: 0.35rem;
  }
  .spec-comp-name {
    font-weight: 700;
    color: var(--ink);
    font-size: 0.82rem;
  }
  .spec-comp-detail {
    color: var(--muted);
    font-size: 0.79rem;
    margin-top: 0.14rem;
  }
  .spec-comp-local {
    color: var(--ink);
    font-size: 0.79rem;
    margin-top: 0.2rem;
  }
  .spec-gear-link {
    margin: 0.45rem 0 0;
    font-size: 0.81rem;
  }
  .spec-gear-link a {
    color: var(--accent);
    font-weight: 600;
    text-decoration: none;
  }
  .spec-gear-link a:hover { text-decoration: underline; }

  .ref-links {
    margin-top: 0.65rem;
    padding-top: 0.55rem;
    border-top: 1px solid var(--line);
    font-size: 0.81rem;
    color: var(--muted);
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem 0.65rem;
    align-items: center;
  }
  .ref-links a {
    color: var(--accent);
    text-decoration: none;
    font-weight: 500;
  }
  .ref-links a:hover { text-decoration: underline; }

  .export-card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.9rem 1.1rem;
    margin-bottom: 0.85rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    flex-wrap: wrap;
  }
  .export-btns {
    display: flex;
    gap: 0.5rem;
    flex-wrap: wrap;
  }
  .export-hint {
    font-size: 0.81rem;
    color: var(--muted);
    margin: 0.4rem 0 0;
  }
  .toast {
    font-size: 0.82rem;
    font-weight: 600;
    color: var(--ok);
    min-height: 1.2em;
  }


  details.sources {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.7rem 1.1rem;
    font-size: 0.84rem;
    color: var(--muted);
  }
  details.sources summary {
    cursor: pointer;
    font-weight: 600;
    color: var(--ink);
  }
  details.sources ul {
    margin: 0.55rem 0 0.2rem;
    padding-left: 1.2rem;
  }
  details.sources li { margin-bottom: 0.3rem; overflow-wrap: anywhere; }

  .print-header { display: none; }

  @media (max-width: 680px) {
    .wrap { padding: 0.65rem; }
    header.site-hdr, .setup-card, .summary-strip, section.plan-sec, .export-card {
      padding: 0.8rem 0.85rem;
    }
    h1 { font-size: 1.22rem; }
    /* Thumb-sized on phones, same as the other Stormlamp pages: these links were 26px tall. */
    .navlinks { position: relative; gap: 0.25rem 0.3rem; font-size: 0.8rem; }
    .navlinks a {
      display: inline-flex;
      align-items: center;
      min-height: 40px;
      padding: 0 0.55rem;
    }
    .nav-toggle-chk {
      display: block;
      position: absolute;
      opacity: 0;
      width: 1px;
      height: 1px;
      pointer-events: none;
    }
    .nav-toggle-lbl {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 40px;
      padding: 0 0.65rem;
      margin-left: auto;
      border: 1px solid var(--line-strong);
      border-radius: 6px;
      background: var(--subtle);
      color: var(--ink);
      font-weight: 600;
      cursor: pointer;
      user-select: none;
    }
    .nav-toggle-lbl .nav-lbl-close { display: none; }
    .nav-toggle-chk:not(:checked) ~ a:not(.active):not([data-nav-pin]) {
      display: none;
    }
    .nav-toggle-chk:checked ~ .nav-toggle-lbl {
      background: var(--accent-soft);
      border-color: var(--accent);
      color: var(--accent);
    }
    .nav-toggle-chk:checked ~ .nav-toggle-lbl .nav-lbl-open { display: none; }
    .nav-toggle-chk:checked ~ .nav-toggle-lbl .nav-lbl-close { display: inline; }
    .setup-label { min-width: 100%; margin-bottom: -0.25rem; }
    .people-grid {
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }
    .summary-strip {
      grid-template-columns: 1fr 1fr;
      gap: 0.65rem;
    }
    .summary-strip .stat:nth-child(2) { border-right: 0; padding-right: 0; }
    .summary-strip .stat:nth-child(3) {
      grid-column: 1 / -1;
      border-top: 1px solid var(--line);
      padding-top: 0.65rem;
    }
    .stat-v { font-size: 1.18rem; }
    .item-qty { white-space: normal; }
    li.gear-drawer-row { padding: 0 0.25rem 0.55rem 0.25rem; }
  }

  @media print {
    @page { margin: 0.4in; }
    body { background: #ffffff; padding: 0; font-size: 10pt; color: #000000; }
    .wrap { max-width: none; padding: 0; }
    header.site-hdr, .setup-card, .mini-actions, .mode-toggle, .ref-links,
    .export-card, details.sources, li.gear-drawer-row, .public-print-hide {
      display: none !important;
    }
    .print-header {
      display: block;
      border-bottom: 2px solid #000000;
      padding-bottom: 0.4rem;
      margin-bottom: 0.6rem;
    }
    .print-header .print-title { font-size: 15pt; font-weight: 700; margin: 0 0 0.15rem; }
    .print-header p { margin: 0; font-size: 9.5pt; color: #333333; }
    .summary-strip {
      border: 1px solid #999999;
      padding: 0.45rem 0.65rem;
      margin-bottom: 0.6rem;
      grid-template-columns: 1fr 1fr;
    }
    .summary-strip .stat:nth-child(3) { display: none; }
    .summary-strip .stat:nth-child(2) { border-right: 0; }
    .stat-v { font-size: 12pt; }
    section.plan-sec {
      border: 1px solid #bbbbbb;
      padding: 0.55rem 0.7rem;
      margin-bottom: 0.5rem;
      break-inside: avoid;
    }
    .sec-head h2 { font-size: 11.5pt; }
    li.check-item { padding: 0.28rem 0; }
    .note-box { padding: 0.35rem 0.55rem; margin-bottom: 0.4rem; font-size: 9pt; }
  }
"""

_SCRIPT = r"""
(function () {
  "use strict";

  const GAL_TO_L = 3.785411784;
  const LB_PER_GAL = 8.34;
  const LB_PER_KG = 2.20462;
  const DOG_LB = { small: 15, medium: 45, large: 80 };
  const STORAGE_KEY = "stormlamp_prep_v2";

  function roundHalfUp(val, decimals) {
    const d = decimals || 0;
    const factor = Math.pow(10, d);
    return Math.floor(val * factor + 0.5 + 1e-9) / factor;
  }

  function fmtNum(n, dec) {
    const d = dec || 0;
    return Number(n).toLocaleString(undefined, {
      minimumFractionDigits: d,
      maximumFractionDigits: d
    });
  }

  function hasCookingGear(gearSet) {
    return gearSet.has("gas_range") || gearSet.has("outdoor_stove") || gearSet.has("wood_stove");
  }

  function computeHouseholdPlan(opts) {
    const d = Math.max(1, Math.min(730, parseInt(opts.days, 10) || 14));
    const adults = Math.max(0, Math.min(20, parseInt(opts.adults, 10) || 0));
    const children = Math.max(0, Math.min(20, parseInt(opts.children, 10) || 0));
    const infants = Math.max(0, Math.min(10, parseInt(opts.infants, 10) || 0));
    const needAdult = adults + children + infants < 1 || (infants > 0 && adults === 0);
    const effAdults = needAdult ? Math.max(1, adults) : adults;
    const preg = opts.pregnantOrNursing && effAdults > 0 ? 1 : 0;
    const infantFeeding = infants > 0 ? (opts.infantFeeding || "breastfed") : "none";
    const dogs = Math.max(0, Math.min(10, parseInt(opts.dogs, 10) || 0));
    const dogSize = DOG_LB[opts.dogSize] ? opts.dogSize : "medium";
    const cats = Math.max(0, Math.min(10, parseInt(opts.cats, 10) || 0));
    const dwelling = opts.dwelling === "apartment" ? "apartment" : "house";
    const privateWell = !!opts.privateWell;
    const gear = opts.gear instanceof Set ? opts.gear : new Set(opts.gear || []);
    const meds = opts.meds instanceof Set ? opts.meds : new Set(opts.meds || []);
    const conds = opts.conds instanceof Set ? opts.conds : new Set(opts.conds || []);

    const eaters = effAdults + children;
    const cooking = hasCookingGear(gear);
    const mode = opts.foodModeOverride || (cooking ? "mix" : "no_cook");

    // Water (uncapped full duration)
    const baseGal = eaters * 1.0;
    const heatGal = conds.has("extreme_heat") ? eaters * 0.5 : 0;
    const pregGal = preg * 0.25;
    const hasFormula = infants > 0 && (infantFeeding === "formula" || infantFeeding === "mixed");
    const formulaGal = hasFormula ? infants * 0.35 : 0;
    const petLbs = dogs * DOG_LB[dogSize] + cats * 10;
    const petGal = petLbs / 128;

    const dailyGal = roundHalfUp(baseGal + heatGal + pregGal + formulaGal + petGal, 2);
    const dailyLiters = roundHalfUp(dailyGal * GAL_TO_L, 1);
    const totalGal = roundHalfUp(dailyGal * d, 1);
    const totalLiters = roundHalfUp(totalGal * GAL_TO_L, 1);
    const totalWaterLb = roundHalfUp(totalGal * LB_PER_GAL, 1);
    const totalWaterKg = roundHalfUp(totalWaterLb / LB_PER_KG, 1);

    // Food (grounded USDA/WHO calorie math, uncapped)
    const dailyKcal = effAdults * 2100 + children * 1500 + preg * 400;
    const kcalEquiv = dailyKcal / 2100;
    const noCookDays = (mode === "mix" && d > 3) ? 3 : d;
    const stapleDays = (mode === "mix" && d > 3) ? (d - 3) : 0;

    const noCookLb = (dailyKcal > 0 && noCookDays > 0) ? roundHalfUp(noCookDays * kcalEquiv * 2.0, 1) : 0;
    let grainsLb = 0, proteinLb = 0, oilLb = 0, sugarLb = 0, saltG = 0, dryTotalLb = 0;
    if (dailyKcal > 0 && stapleDays > 0) {
      grainsLb = roundHalfUp(stapleDays * kcalEquiv * 0.400 * LB_PER_KG, 1);
      proteinLb = roundHalfUp(stapleDays * kcalEquiv * 0.110 * LB_PER_KG, 1);
      oilLb = roundHalfUp(stapleDays * kcalEquiv * 0.025 * LB_PER_KG, 1);
      sugarLb = roundHalfUp(stapleDays * kcalEquiv * 0.015 * LB_PER_KG, 1);
      saltG = roundHalfUp(stapleDays * kcalEquiv * 5.0, 0);
      dryTotalLb = roundHalfUp(grainsLb + proteinLb + oilLb + sugarLb + (saltG / 453.6), 1);
    }
    const totalFoodLb = roundHalfUp(noCookLb + dryTotalLb, 1);
    const totalFoodKg = roundHalfUp(totalFoodLb / LB_PER_KG, 1);

    return {
      d, adults: effAdults, children, infants, infantFeeding, preg,
      dogs, dogSize, cats, dwelling, privateWell, gear, meds, conds,
      eaters, cooking, mode,
      dailyGal, dailyLiters, totalGal, totalLiters, totalWaterLb, totalWaterKg,
      heatGal, pregGal, formulaGal, petGal,
      dailyKcal, kcalEquiv, noCookDays, stapleDays,
      noCookLb, grainsLb, proteinLb, oilLb, sugarLb, saltG, dryTotalLb, totalFoodLb, totalFoodKg
    };
  }

  window.StormlampPrep = {
    computeHouseholdPlan: computeHouseholdPlan,
    roundHalfUp: roundHalfUp
  };

  if (typeof document === "undefined") return;

  const state = {
    unit: "us",
    days: 14,
    adults: 2,
    children: 0,
    infants: 0,
    infantFeeding: "breastfed",
    dogs: 0,
    dogSize: "medium",
    cats: 0,
    dwelling: "house",
    privateWell: false,
    pregnantOrNursing: false,
    gear: new Set(),
    meds: new Set(),
    conds: new Set(),
    foodModeOverride: null,
    checked: {}
  };

  function fmtVol(gal, dec) {
    const l = gal * GAL_TO_L;
    if (state.unit === "metric") {
      return fmtNum(l, dec) + " L (" + fmtNum(gal, dec) + " gal)";
    }
    return fmtNum(gal, dec) + " gal (" + fmtNum(l, dec) + " L)";
  }

  function fmtVolShort(gal, dec) {
    const l = gal * GAL_TO_L;
    return state.unit === "metric" ? fmtNum(l, dec) + " L" : fmtNum(gal, dec) + " gal";
  }

  function fmtWt(lb, dec) {
    const kg = lb / LB_PER_KG;
    return state.unit === "metric" ? fmtNum(kg, dec) + " kg" : fmtNum(lb, dec) + " lb";
  }

  function containerSuggestion(gal) {
    const jugs7 = Math.ceil(gal / 7);
    const jugs1 = Math.ceil(gal);
    const drums55 = Math.ceil(gal / 55);
    const isApt = state.dwelling === "apartment";
    if (state.unit === "metric") {
      const jerry20 = Math.ceil((gal * GAL_TO_L) / 20);
      const jugs10 = Math.ceil((gal * GAL_TO_L) / 10);
      if (gal >= 45 && !isApt) {
        return (
          "~" + drums55 + "\u00d7 200 L drum" + (drums55 > 1 ? "s" : "") +
          " or ~" + jerry20 + "\u00d7 20 L jerrycans"
        );
      }
      if (isApt) {
        if (gal >= 30) {
          return (
            "~" + jugs10 + "\u00d7 10 L carryable jugs for stairs " +
            "(or store 1\u20132 weeks + bathtub bladder / filter)"
          );
        }
        return "~" + jugs10 + "\u00d7 10 L carryable jugs (easier on stairs than 20 L jerrycans)";
      }
      const jugs5 = Math.ceil((gal * GAL_TO_L) / 5);
      return "~" + jerry20 + "\u00d7 20 L jerrycans (or " + jugs5 + "\u00d7 5 L jugs)";
    }
    if (gal >= 45 && !isApt) {
      return (
        "~" + drums55 + "\u00d7 55-gal drum" + (drums55 > 1 ? "s" : "") +
        " (or ~" + jugs7 + "\u00d7 7-gal Aquatainers)"
      );
    }
    if (isApt) {
      const jugs25 = Math.ceil(gal / 2.5);
      if (gal >= 30) {
        return (
          "~" + jugs25 + "\u00d7 2.5\u20133 gal carryable jugs for stairs " +
          "(or store 1\u20132 weeks + bathtub bladder / filter)"
        );
      }
      return "~" + jugs25 + "\u00d7 2.5-gal carryable jugs (or " + jugs1 + "\u00d7 1-gal jugs)";
    }
    return "~" + jugs7 + "\u00d7 7-gal Aquatainers or " + jugs1 + "\u00d7 1-gal jugs";
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function renderNotes(containerId, notes) {
    const host = document.getElementById(containerId);
    if (!host) return;
    host.textContent = "";
    notes.forEach(function (n) {
      const box = el("div", "note-box " + n.type);
      if (n.lead) {
        box.appendChild(el("strong", "", n.lead + " "));
      }
      box.appendChild(document.createTextNode(n.text));
      host.appendChild(box);
    });
  }

  const BUILTIN_SPECS = __STORMLAMP_PREP_SPECS__;
  const openDrawers = new Set();
  let customDrawerRenderer = null;

  let currentVisibleKeys = [];

  function updateProgress() {
    const total = currentVisibleKeys.length;
    const done = currentVisibleKeys.filter(function (k) { return !!state.checked[k]; }).length;
    document.getElementById("sum-progress").textContent = done + " / " + total + " ready";
    const pct = total ? Math.round((done / total) * 100) + "%" : "0%";
    document.getElementById("progress-fill").style.width = pct;
  }

  function buildBuiltinSpecDrawer(item) {
    const spec = BUILTIN_SPECS[item.id];
    if (!spec) return null;
    const panel = el("div", "spec-drawer-inner");
    if (spec.summary) {
      panel.appendChild(el("p", "spec-drawer-summary", spec.summary));
    }
    if (spec.safety_note) {
      const sbox = el("div", "spec-safety-note");
      sbox.textContent = spec.safety_note;
      panel.appendChild(sbox);
    }
    if (Array.isArray(spec.specs) && spec.specs.length) {
      panel.appendChild(el("div", "spec-drawer-heading", "What to look for"));
      const ulSpec = el("ul", "spec-list");
      spec.specs.forEach(function (line) {
        ulSpec.appendChild(el("li", "", line));
      });
      panel.appendChild(ulSpec);
    }
    if (Array.isArray(spec.components) && spec.components.length) {
      panel.appendChild(el("div", "spec-drawer-heading", "Components & local options"));
      spec.components.forEach(function (comp) {
        const card = el("div", "spec-comp-card");
        if (comp.name) card.appendChild(el("div", "spec-comp-name", comp.name));
        if (comp.spec) card.appendChild(el("div", "spec-comp-detail", "Spec: " + comp.spec));
        if (comp.buy_locally_note) {
          card.appendChild(el("div", "spec-comp-local", comp.buy_locally_note));
        }
        panel.appendChild(card);
      });
    }
    if (spec.gear_href) {
      const linkP = el("p", "spec-gear-link");
      const a = document.createElement("a");
      a.href = spec.gear_href;
      a.textContent = "Full specs & tradeoffs in Hardware & Gear Guide \u2192";
      linkP.appendChild(a);
      panel.appendChild(linkP);
    }
    return {
      buttonLabel: "Buying specs",
      bodyNode: panel
    };
  }

  function renderChecklist(listId, sectionKey, items, includeInProgress) {
    const ul = document.getElementById(listId);
    if (!ul) return;
    const countProgress = includeInProgress !== false;
    ul.textContent = "";
    items.forEach(function (item) {
      const key = sectionKey + ":" + item.id;
      if (countProgress) currentVisibleKeys.push(key);
      const isChecked = !!state.checked[key];

      const li = el("li", "check-item" + (isChecked ? " checked" : ""));
      li.dataset.itemKey = key;
      li.dataset.itemId = item.id;
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = isChecked;
      cb.setAttribute("aria-label", item.title);

      const body = el("div", "item-body");
      const top = el("div", "item-top");
      top.appendChild(el("span", "item-title", item.title));
      if (item.qty) top.appendChild(el("span", "item-qty", item.qty));
      body.appendChild(top);
      if (item.note) body.appendChild(el("div", "item-note", item.note));

      li.appendChild(cb);
      li.appendChild(body);
      li.addEventListener("click", function (e) {
        if (e.target !== cb) cb.checked = !cb.checked;
        state.checked[key] = cb.checked;
        li.classList.toggle("checked", cb.checked);
        updateProgress();
        saveState();
      });
      ul.appendChild(li);

      const drawerSpec = customDrawerRenderer
        ? customDrawerRenderer(item, key, BUILTIN_SPECS[item.id] || null)
        : buildBuiltinSpecDrawer(item);
      if (drawerSpec && drawerSpec.bodyNode) {
        const drawerRow = el("li", "gear-drawer-row");
        drawerRow.dataset.for = key;
        drawerRow.dataset.itemId = item.id;

        const isOpen = openDrawers.has(key);
        const panelId = "drawer-" + sectionKey + "-" + item.id;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "drawer-toggle-btn";
        btn.dataset.drawerToggle = item.id;
        btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
        btn.setAttribute("aria-controls", panelId);
        const labelTxt = drawerSpec.buttonLabel || "Buying specs";
        btn.textContent = labelTxt + (isOpen ? " \u25be" : " \u25b8");

        const panel = el("div", "spec-drawer-panel");
        panel.id = panelId;
        panel.hidden = !isOpen;
        panel.appendChild(drawerSpec.bodyNode);

        btn.addEventListener("click", function () {
          const nextOpen = !openDrawers.has(key);
          if (nextOpen) openDrawers.add(key);
          else openDrawers.delete(key);
          btn.setAttribute("aria-expanded", nextOpen ? "true" : "false");
          btn.textContent = labelTxt + (nextOpen ? " \u25be" : " \u25b8");
          panel.hidden = !nextOpen;
        });

        drawerRow.appendChild(btn);
        drawerRow.appendChild(panel);
        ul.appendChild(drawerRow);
      }
    });
  }

  function updateSetupSummary() {
    const parts = [state.dwelling === "house" ? "House" : "Apartment"];
    if (state.privateWell) parts.push("Private well");
    const cookLabels = [];
    if (state.gear.has("gas_range")) cookLabels.push("Gas stove");
    if (state.gear.has("outdoor_stove")) cookLabels.push("Camp stove");
    if (state.gear.has("wood_stove")) cookLabels.push("Wood stove");
    if (cookLabels.length) parts.push(cookLabels.join(" + "));
    else parts.push("No off-grid stove");
    if (state.gear.has("battery_solar")) parts.push("Battery/Solar");
    if (state.gear.has("generator")) parts.push("Generator");
    const extras = (state.pregnantOrNursing ? 1 : 0) + state.meds.size + state.conds.size;
    if (extras > 0) parts.push("+" + extras + " special");
    document.getElementById("setup-summary-tags").textContent = parts.join(" \u00b7 ");
  }

  function syncControlVisuals(p) {
    document.getElementById("val-adults").textContent = String(state.adults);
    document.getElementById("val-children").textContent = String(state.children);
    document.getElementById("val-infants").textContent = String(state.infants);
    document.getElementById("val-dogs").textContent = String(state.dogs);
    document.getElementById("val-cats").textContent = String(state.cats);

    document.querySelectorAll("[data-days]").forEach(function (b) {
      const selected = Number(b.dataset.days) === p.d && !document.body.classList.contains("invalid-days");
      b.classList.toggle("active", selected);
      b.setAttribute("aria-pressed", String(selected));
      b.setAttribute("aria-label", b.dataset.days + " days");
    });
    const cd = document.getElementById("custom-days");
    if (!document.body.classList.contains("invalid-days") && document.activeElement !== cd) {
      cd.value = String(p.d);
    }

    const showInfant = state.infants > 0;
    const showDog = state.dogs > 0;
    document.getElementById("sub-infant").hidden = !showInfant;
    document.getElementById("sub-dog").hidden = !showDog;
    document.getElementById("sub-details").hidden = !(showInfant || showDog);

    document.querySelectorAll("[data-feeding]").forEach(function (b) {
      b.classList.toggle("active", b.dataset.feeding === state.infantFeeding);
    });
    document.querySelectorAll("[data-dogsize]").forEach(function (b) {
      b.classList.toggle("active", b.dataset.dogsize === state.dogSize);
    });
    const isMetric = state.unit === "metric";
    document.querySelector('[data-dogsize="small"]').textContent =
      isMetric ? "Small (~7 kg)" : "Small (~15 lb)";
    document.querySelector('[data-dogsize="medium"]').textContent =
      isMetric ? "Medium (~20 kg)" : "Medium (~45 lb)";
    document.querySelector('[data-dogsize="large"]').textContent =
      isMetric ? "Large (~36 kg)" : "Large (~80 lb)";

    document.querySelectorAll("[data-dwelling]").forEach(function (b) {
      b.classList.toggle("active", b.dataset.dwelling === state.dwelling);
    });
    document.querySelectorAll("[data-toggle]").forEach(function (b) {
      b.classList.toggle("active", !!state[b.dataset.toggle]);
    });
    document.querySelectorAll("[data-gear]").forEach(function (b) {
      b.classList.toggle("active", state.gear.has(b.dataset.gear));
    });
    document.querySelectorAll("[data-med]").forEach(function (b) {
      b.classList.toggle("active", state.meds.has(b.dataset.med));
    });
    document.querySelectorAll("[data-cond]").forEach(function (b) {
      b.classList.toggle("active", state.conds.has(b.dataset.cond));
    });

    document.getElementById("unit-us").classList.toggle("active", state.unit === "us");
    document.getElementById("unit-metric").classList.toggle("active", state.unit === "metric");
    document.getElementById("food-mode-mix").classList.toggle("active", p.mode === "mix");
    document.getElementById("food-mode-nocook").classList.toggle("active", p.mode === "no_cook");
  }

  function render() {
    const p = computeHouseholdPlan(state);
    currentVisibleKeys = [];
    syncControlVisuals(p);
    updateSetupSummary();

    // Summary strip
    document.getElementById("sum-days-w").textContent = String(p.d);
    document.getElementById("sum-days-f").textContent = String(p.d);
    document.getElementById("sum-water").textContent = fmtVolShort(p.totalGal, p.totalGal < 10 ? 1 : 0);
    document.getElementById("sum-water-sub").textContent =
      fmtVolShort(p.dailyGal, 1) + "/day \u00b7 weighs ~" + fmtWt(p.totalWaterLb, 0);
    document.getElementById("sum-food").textContent = "~" + fmtWt(p.totalFoodLb, 0);
    const modeSub = p.mode === "mix" && p.stapleDays > 0
      ? p.noCookDays + "d no-cook + " + p.stapleDays + "d staples"
      : "no-cook";
    document.getElementById("sum-food-sub").textContent =
      fmtNum(p.dailyKcal, 0) + " kcal/day \u00b7 " + modeSub;

    // Print header metadata
    const hhParts = [];
    if (p.adults) hhParts.push(p.adults + " adult" + (p.adults > 1 ? "s" : ""));
    if (p.children) hhParts.push(p.children + " child" + (p.children > 1 ? "ren" : ""));
    if (p.infants) hhParts.push(p.infants + " infant" + (p.infants > 1 ? "s" : ""));
    if (p.dogs) hhParts.push(p.dogs + " dog" + (p.dogs > 1 ? "s" : ""));
    if (p.cats) hhParts.push(p.cats + " cat" + (p.cats > 1 ? "s" : ""));
    const dwellLabel = p.dwelling === "house" ? "House" : "Apartment";
    document.getElementById("print-meta").textContent =
      p.d + " days \u00b7 " + hhParts.join(", ") + " \u00b7 " + dwellLabel;

    // 1. Water
    const waterExtras = [];
    if (p.heatGal > 0) waterExtras.push("+" + fmtVolShort(p.heatGal, 1) + " heat");
    if (p.pregGal > 0) waterExtras.push("+" + fmtVolShort(p.pregGal, 2) + " pregnancy/nursing");
    if (p.formulaGal > 0) waterExtras.push("+" + fmtVolShort(p.formulaGal, 2) + " formula");
    if (p.petGal > 0) waterExtras.push("+" + fmtVolShort(p.petGal, 2) + " pets");
    const extraSuffix = waterExtras.length ? " (incl. " + waterExtras.join(", ") + ")" : "";
    document.getElementById("water-meta").textContent =
      fmtVol(p.dailyGal, 1) + "/day" + extraSuffix;

    const waterNotes = [];
    if (p.dwelling === "apartment" && p.totalWaterLb > 120) {
      waterNotes.push({
        type: "warn",
        lead: "Weight reality check:",
        text: fmtVolShort(p.totalGal, 0) + " of water weighs ~" + fmtWt(p.totalWaterLb, 0) +
          " \u2014 heavy to carry up stairs or store in apartment closets. Many apartment " +
          "households store 3\u201314 days of drinking water and pair it with a bathtub " +
          "water bladder or a filter + boiling/bleach plan for longer stays."
      });
    } else if (p.totalGal >= 55) {
      waterNotes.push({
        type: "info",
        lead: "Space & weight note:",
        text: fmtVolShort(p.totalGal, 0) + " weighs ~" + fmtWt(p.totalWaterLb, 0) +
          ". For stretches this long, " + (state.unit === "metric" ? "200 L" : "55-gal") +
          " food-grade drums or a gravity/pump filter + " +
          "disinfection backup take much less space than individual jugs."
      });
    }
    if (p.privateWell) {
      waterNotes.push({
        type: "info",
        lead: "Private well:",
        text: "Electric well pumps stop during power outages. Keep stored water ready, " +
          "or verify your generator/inverter can handle the pump's starting surge wattage."
      });
    }
    renderNotes("water-notes", waterNotes);

    renderChecklist("list-water", "water", [
      {
        id: "stored_water",
        title: "Stored drinking & basic water (" + p.d + (p.d === 1 ? " day)" : " days)"),
        qty: fmtVolShort(p.totalGal, p.totalGal < 10 ? 1 : 0) + " \u00b7 ~" + fmtWt(p.totalWaterLb, 0),
        note: containerSuggestion(p.totalGal) +
          ". Use food-grade containers out of direct sun; rotate every 6 months."
      },
      {
        id: "water_treatment",
        title: "Water treatment backup (filter + plain unscented bleach + dropper)",
        qty: "1 kit",
        note: "Rolling boil (1 min; 3 min above " +
          (state.unit === "metric" ? "1,500 m" : "5,000 ft") +
          ") or plain unscented household bleach " +
          "(5.25\u20138.25%). For parasites like Cryptosporidium, boil or pair bleach with a " +
          "\u22641 micron / cyst-rated filter."
      }
    ]);

    // 2. Food
    document.getElementById("food-meta").textContent =
      fmtNum(p.dailyKcal, 0) + " kcal/day \u00b7 ~" + fmtWt(p.totalFoodLb, 0) + " total";

    const foodNotes = [];
    const aptCombustion = p.dwelling === "apartment" &&
      (p.gear.has("wood_stove") || p.gear.has("outdoor_stove"));
    if (p.gear.has("outdoor_stove") || aptCombustion) {
      foodNotes.push({
        type: "safety",
        lead: "Carbon monoxide safety:",
        text: "Use camp stoves and charcoal/propane grills outdoors only \u2014 never " +
          "inside, in a garage, or on an apartment balcony."
      });
    } else if (p.mode === "mix" && !p.cooking) {
      foodNotes.push({
        type: "info",
        lead: "Cooking note:",
        text: "Dry staples like rice and beans need heat and extra water. Without an " +
          "off-grid stove, switch to All no-cook above or lean toward canned beans " +
          "and ready-to-eat meals."
      });
    }
    renderNotes("food-notes", foodNotes);

    const foodItems = [];
    if (p.dailyKcal > 0 && p.noCookDays > 0) {
      const approxCans = Math.max(4, Math.round(p.noCookLb * 1.1));
      foodItems.push({
        id: "nocook_food",
        title: "Ready-to-eat / no-cook food (" + p.noCookDays + (p.noCookDays === 1 ? " day)" : " days)"),
        qty: "~" + fmtWt(p.noCookLb, 0),
        note: "Needs no heat or extra water: ~" + approxCans +
          " cans/pouches (tuna, chicken, chili, beans, soup), plus peanut/seed butter, " +
          "crackers, granola, and canned fruit."
      });
      foodItems.push({
        id: "can_opener",
        title: "Manual can opener",
        qty: "1\u20132",
        note: "Essential for canned goods when the power is out."
      });
    }
    if (p.dailyKcal > 0 && p.stapleDays > 0) {
      const bagUnitLb = state.unit === "metric" ? 22.0462 : 20;
      const bagCount = Math.max(1, Math.ceil(p.grainsLb / bagUnitLb));
      const bagLabel = state.unit === "metric" ? "10 kg" : "20 lb";
      const bagHint = p.grainsLb >= 14
        ? "about " + bagCount + "\u00d7 " + bagLabel + " bag" + (bagCount > 1 ? "s" : "")
        : "a few standard bags/boxes";
      const oilQt = Math.max(0.5, roundHalfUp(p.oilLb / 2.0, 1));
      const oilL = Math.max(0.5, roundHalfUp((p.oilLb / 2.0) * 0.95, 1));
      const oilHint = state.unit === "metric" ? "~" + oilL + " L" : "~" + oilQt + " qt";

      foodItems.push({
        id: "staple_grains",
        title: "Grains & carbs (" + p.stapleDays + " days)",
        qty: "~" + fmtWt(p.grainsLb, 0),
        note: "Parboiled/white rice, rolled oats, or pasta (" + bagHint +
          "). Fast-cooking rice and oats save fuel and water."
      });
      foodItems.push({
        id: "staple_protein",
        title: "Beans, lentils & pantry protein (" + p.stapleDays + " days)",
        qty: "~" + fmtWt(p.proteinLb, 0) + " dry eq.",
        note: "Split red lentils, quick-cook beans, nut/seed butter, or canned beans & " +
          "meat (canned saves cooking water/fuel; dry weighs ~3\u00d7 less)."
      });
      foodItems.push({
        id: "staple_fats_basics",
        title: "Cooking oil, salt, sugar & daily multivitamins",
        qty: oilHint + " oil",
        note: "Plus ~" + fmtWt(Math.max(1, p.sugarLb), 0) + " sugar/honey, salt (" +
          Math.round(p.saltG) + " g+), spices, coffee/tea, and multivitamins."
      });
    }
    if (p.infants > 0 && p.infantFeeding !== "breastfed") {
      const ozPerDay = p.infantFeeding === "formula" ? 32 : 16;
      const cansFormula = Math.max(1, Math.ceil((p.infants * p.d * ozPerDay) / 90));
      foodItems.push({
        id: "infant_formula",
        title: "Infant formula (" + p.d + " days)",
        qty: "~" + cansFormula + " standard can" + (cansFormula > 1 ? "s" : "") + " or RTF",
        note: "Ready-to-feed liquid needs no water for the first few days. " +
          "Mix powder only with bottled or boiled-and-cooled water."
      });
    }
    if (p.dogs > 0 || p.cats > 0) {
      const dailyPetLb = (p.dogs * DOG_LB[p.dogSize] * 0.025) + (p.cats * 0.25);
      const petFoodLb = Math.max(1, Math.round(dailyPetLb * p.d));
      foodItems.push({
        id: "pet_food",
        title: "Pet food (" + p.d + " days)",
        qty: "~" + fmtWt(petFoodLb, 0),
        note: "Dry kibble or canned food in sealed containers."
      });
    }
    renderChecklist("list-food", "food", foodItems);

    // 3. Sanitation & Water-Savers
    const peopleCount = Math.max(1, p.eaters);
    const platesNeeded = Math.max(12, Math.ceil((peopleCount * p.d * 2) / 25) * 25);
    const sanItems = [
      {
        id: "paper_plates",
        title: "Disposable plates, bowls, cups & utensils",
        qty: "~" + platesNeeded + " sets",
        note: "Cuts dishwashing water down to nearly zero."
      },
      {
        id: "sanitizer_wipes",
        title: "Alcohol hand sanitizer (60%+) & wet wipes",
        qty: p.d >= 30 ? "2\u20133 large bottles + wipes" : "1\u20132 bottles + wipes",
        note: "Saves handwashing water. Alcohol gel does not kill stomach bugs like norovirus well; " +
          "wash hands with soap when able and wipe toilet/kitchen surfaces with diluted " +
          "unscented household bleach."
      },
      {
        id: "tp_bags",
        title: "Toilet paper, soap, heavy trash bags & menstrual/hygiene supplies (" + p.d + " days)",
        qty: Math.max(2, Math.ceil((peopleCount * p.d) / 7)) + " rolls TP",
        note: "Stock bar/liquid soap, heavy trash bags, and any menstrual or incontinence supplies needed."
      }
    ];
    if (p.d >= 3) {
      sanItems.push({
        id: "backup_toilet",
        title: "Backup waterless toilet kit (if municipal water stops)",
        qty: "2 buckets + bags",
        note: "Two " + (state.unit === "metric" ? "20 L" : "5-gal") +
          " buckets with tight lids + snap-on seat, heavy contractor bags " +
          "(3+ mil), and kitty litter or sawdust. Separating liquids cuts odor sharply."
      });
    }
    if (p.infants > 0) {
      sanItems.push({
        id: "diapers",
        title: "Diapers, baby wipes & rash cream (" + p.d + " days)",
        qty: "~" + (p.infants * p.d * 8) + " diapers",
        note: "Estimated ~8 diapers/day per infant."
      });
    }
    if (p.dogs > 0 || p.cats > 0) {
      sanItems.push({
        id: "pet_waste",
        title: "Pet waste bags / cat litter",
        qty: p.d + "-day supply",
        note: "Extra litter or waste bags + sealed disposal bags."
      });
    }
    renderChecklist("list-sanitation", "sanitation", sanItems);

    // 4. Health & Household Medical
    const airBioOn = p.conds.has("air_bio");
    const maskQty = airBioOn
      ? (peopleCount * Math.max(10, Math.min(30, p.d))) + " N95s + " + p.adults + " elastomeric"
      : (peopleCount * 10) + " masks";
    const healthItems = [
      {
        id: "n95_masks",
        title: airBioOn
          ? "Head-strap N95 masks + 1 reusable elastomeric half-mask per adult"
          : "Well-fitting head-strap N95 masks",
        qty: maskQty,
        note: airBioOn
          ? "Head straps seal far better than ear-loop KN95s; one wipe-clean NIOSH P100 " +
            "elastomeric half-mask per adult outlasts months of disposable shortages."
          : "Useful for wildfire smoke, dust, or airborne illness. " +
            "Head straps seal better than ear loops; try one on now to check fit."
      },
      {
        id: "otc_meds",
        title: "Everyday OTC medicines",
        qty: "1 household kit",
        note: "Fever/pain reliever (adult & child strengths as needed), antihistamine, " +
          "anti-diarrheal, hydrocortisone cream."
      },
      {
        id: "wound_care",
        title: "Basic wound care & digital thermometer",
        qty: "1 kit",
        note: "Assorted bandages, sterile gauze, medical tape, antiseptic wipes/ointment, " +
          "tweezers, nitrile gloves."
      },
      {
        id: "ors",
        title: "Oral rehydration packets (or sugar + salt)",
        qty: "1\u20132 boxes",
        note: "Important for stomach illness or heat dehydration."
      },
      {
        id: "personal_med",
        title: "Personal care & hygiene essentials",
        qty: "As needed",
        note: "Spare eyeglasses/contacts, hearing-aid batteries, toothbrush & toothpaste, " +
          "lip balm/skin cream, and sunscreen."
      }
    ];
    if (p.meds.has("daily_rx_meds")) {
      healthItems.unshift({
        id: "daily_rx",
        title: "Check whether the medicine we have will last " + p.d + " days."
      });
    }
    if (p.meds.has("refrigerated_meds")) {
      healthItems.unshift({
        id: "refrig_meds",
        title: "Cooler & ice packs for refrigerated medications",
        qty: "1 insulated cooler",
        note: "Check each medication's room-temperature window (many insulins stay usable " +
          "~28 days at room temp \u2014 verify your label)."
      });
    }
    if (p.meds.has("powered_medical_device")) {
      healthItems.unshift({
        id: "powered_med",
        title: "Backup battery plan for powered medical device",
        qty: "Verify Wh runtime",
        note: "Check device wattage \u00d7 hours needed in the Battery Calculator, " +
          "and enroll in your utility's medical baseline alert list."
      });
    }
    renderChecklist("list-health", "health", healthItems);

    // 5. Power, Light & Comms
    const powerNotes = [];
    if (p.gear.has("generator")) {
      powerNotes.push({
        type: "safety",
        lead: "Carbon monoxide safety:",
        text: "Always run a fuel generator outdoors at least 20 ft (6 m) from doors, " +
          "windows, and vents \u2014 never inside a home, attached garage, or balcony."
      });
    }
    if (p.conds.has("extreme_cold")) {
      powerNotes.push({
        type: "warn",
        lead: "Cold weather & CO safety:",
        text: "Never heat indoors with a gas oven, camp stove, or grill. Keep warm " +
          "layers and sleeping bags ready, preserve ventilation in sealed rooms, and " +
          "know how to shut off and drain water pipes before freezing temps."
      });
    }
    renderNotes("power-notes", powerNotes);

    const powerItems = [
      {
        id: "lighting",
        title: "LED headlamps / flashlights + spare batteries",
        qty: Math.max(2, peopleCount) + " lights",
        note: "Safer than candles, which are a top cause of house fires during blackouts."
      },
      {
        id: "power_banks",
        title: "Charged phone power banks",
        qty: "1\u20132 banks (10,000+ mAh)",
        note: "Keep topped up (~80%+); a 12V car USB charger is a handy backup."
      },
      {
        id: "radio",
        title: "Battery AM/FM & weather alert radio",
        qty: "1 radio + batteries",
        note: "Receives local news and alerts (AM/FM, plus NOAA/weather band or shortwave " +
          "where used) when cell towers and internet fail."
      },
      {
        id: "co_smoke",
        title: "Battery-powered CO & smoke alarms",
        qty: "Verify batteries",
        note: "Essential if using backup power, alternative heat, or generators nearby."
      },
      {
        id: "fire_safety",
        title: "ABC fire extinguisher or fire blanket",
        qty: "1 per floor",
        note: "Keep near cooking areas and backup power gear — outages spike home fire risk."
      },
      {
        id: "router_ups",
        title: "Mini-UPS for home router/modem & backup comms",
        qty: "12V / USB-C",
        note: "Keeps fiber internet online during blackouts if your ISP stays powered " +
          "(check plug/voltage). Check if your phone supports satellite SOS; cheap " +
          "FRS/PMR446 walkie-talkies help nearby family stay in touch."
      },
      {
        id: "shelter_seal",
        title: "Heavy plastic sheeting, wide duct tape & cordage",
        qty: "1 roll each",
        note: "Seals broken windows, roof leaks, or drafts fast during storms or prolonged outages."
      },
      {
        id: "cash_docs",
        title: "Small-bill cash, printed contacts & offline maps",
        qty: "Binder / folder",
        note: "Card readers and ATMs fail when power or networks drop."
      }
    ];
    if (p.gear.has("generator")) {
      powerItems.push({
        id: "gen_fuel",
        title: "Stabilized generator fuel + heavy-duty outdoor extension cords",
        qty: p.d >= 14 ? "Plan fuel rotation" : "3+ days fuel",
        note: "Store fuel outdoors in approved cans with stabilizer; use outdoor-rated 12-gauge cords."
      });
    }
    if (p.gear.has("battery_solar")) {
      powerItems.push({
        id: "battery_station",
        title: "Battery station / solar panels (tested on real loads)",
        qty: "Keep ~80% charged",
        note: "Test fridge or medical device runtime in the Battery Calculator; fast AC " +
          "wall recharge helps during short rolling-blackout windows."
      });
    }
    if (p.conds.has("extreme_cold")) {
      powerItems.push({
        id: "cold_gear",
        title: "Warm layers, sleeping bags, thermos & hot-water bottle",
        qty: peopleCount + " sets",
        note: "Close off one small room (or pitch a tent indoors) to hold body heat \u2014 " +
          "zero stoves/flames inside. Fill hot-water bottles with hot (not boiling) water, " +
          "and never pair one with an electric blanket."
      });
    }
    if (p.conds.has("extreme_heat")) {
      powerItems.push({
        id: "heat_gear",
        title: "Battery fans, spray bottles & shade plan",
        qty: "1\u20132 fans",
        note: "Keep curtains drawn during peak sun and know your nearest cooled space."
      });
    }
    if (p.conds.has("air_bio")) {
      powerItems.push({
        id: "air_filter",
        title: "Low-watt HEPA room purifier + spare filter (or box-fan MERV-13 backup)",
        qty: "1 purifier + 1\u20132 filters",
        note: "A quiet ~15 W HEPA purifier cuts indoor smoke on battery power; a box fan taped " +
          "to MERV-13 filters is a louder, higher-watt backup when grid power is on."
      });
    }
    renderChecklist("list-power", "power", powerItems);

    // 6. Optional 5-Minute Evacuation (Grab-and-Go Bag)
    const evacItems = [
      {
        id: "evac_docs",
        title: "Original IDs, passports & property papers, worn on your body",
        qty: "1 pouch per adult",
        note: "In a flat pouch under your clothes. Bags get lost or left behind; what " +
          "you wear stays with you."
      },
      {
        id: "evac_meds",
        title: "A month of regular medicines, with prescriptions & doses written down",
        qty: "30 days",
        note: "Plus spare glasses and hearing-aid batteries. After Hurricane Katrina in 2005, " +
          "about a third of the evacuees in Houston's shelters didn't have the prescription " +
          "medicines they needed. A written list helps a doctor elsewhere refill them."
      },
      {
        id: "evac_cash",
        title: "Cash in small bills, split between adults",
        qty: "A few days' worth",
        note: "In Spain's 2025 blackout, fewer than 4% of ATMs had backup power. When fighting " +
          "began in Khartoum in 2023, a bus seat to Egypt went from $115 to $400 while " +
          "passengers waited for the bus to fill."
      },
      {
        id: "evac_usb",
        title: "USB stick: family photos & scans of documents",
        qty: "1",
        note: "Displaced people from Ukraine's Luhansk region told reporters that photos were " +
          "what they most regretted leaving behind. Keep paper copies of documents in the " +
          "bag too."
      },
      {
        id: "evac_bag",
        title: "Sturdy backpack + closed-toe walking shoes",
        qty: peopleCount + " set" + (peopleCount > 1 ? "s" : ""),
        note: "On a crowded evacuation train out of Lviv in 2022, people left large suitcases " +
          "on the platform. Ready.gov says to wear sturdy shoes when you evacuate."
      },
      {
        id: "evac_layers",
        title: "Warm layers, rain jacket & spare socks",
        qty: peopleCount + " set" + (peopleCount > 1 ? "s" : ""),
        note: "Pack for weeks away. After the 2011 earthquake in Christchurch, New Zealand, " +
          "most people who left were gone for up to two months. UNICEF's wartime guide for " +
          "families in Ukraine lists two sets of warm clothing per person, with spare socks " +
          "and underwear."
      },
      {
        id: "evac_kit",
        title: "Headlamp, charged power bank/cable, water & quick snacks",
        qty: "Per bag",
        note: "Also a whistle and a paper list of phone numbers, in case the phone dies."
      },
      {
        id: "evac_route",
        title: "Know where you would go, and tell relatives or friends",
        qty: "Plan",
        note: "Relatives, friends or a cabin outside the area. If you drive, keep the " +
          "tank at least half full; gas stations can't pump when the power is out."
      }
    ];
    if (p.children > 0 || p.infants > 0) {
      evacItems.push({
        id: "evac_kids",
        title: "Child contact cards & soft infant carrier",
        qty: (p.children + p.infants) + " child" + (p.children + p.infants > 1 ? "ren" : ""),
        note: "Put a card with each child's name and your phone numbers in their pocket, in " +
          "case you get separated. On a crowded train out of Lviv in 2022, people left " +
          "strollers on the platform."
      });
    }
    if (p.dogs > 0 || p.cats > 0) {
      evacItems.push({
        id: "evac_pets",
        title: "Pet carrier, leash, collapsible bowls & 3-day food",
        qty: (p.dogs + p.cats) + " pet" + (p.dogs + p.cats > 1 ? "s" : ""),
        note: "Keep carriers accessible near the exit along with vet/microchip records."
      });
    }
    renderChecklist("list-evac", "evac", evacItems);

    updateProgress();
  }

  function buildPlainText() {
    const p = computeHouseholdPlan(state);
    const hhLine =
      p.adults + " adult(s), " + p.children + " child(ren), " + p.infants + " infant(s), " +
      p.dogs + " dog(s), " + p.cats + " cat(s)";
    const lines = [
      "HOUSEHOLD SUPPLY CHECKLIST (" + p.d + " days)",
      "Household: " + hhLine + " | " + p.dwelling,
      "Totals: Water " + fmtVol(p.totalGal, 0) + " (~" + fmtWt(p.totalWaterLb, 0) +
        ") | Food ~" + fmtWt(p.totalFoodLb, 0) + " (" + fmtNum(p.dailyKcal, 0) + " kcal/day)",
      ""
    ];
    document.querySelectorAll("section.plan-sec").forEach(function (sec) {
      const h = sec.querySelector("h2");
      if (h) lines.push(h.textContent.toUpperCase());
      sec.querySelectorAll("li.check-item").forEach(function (li) {
        const mark = li.querySelector("input").checked ? "[x]" : "[ ]";
        const title = li.querySelector(".item-title").textContent;
        const qtyEl = li.querySelector(".item-qty");
        const qty = qtyEl ? qtyEl.textContent : "";
        lines.push("  " + mark + " " + title + (qty ? " \u2014 " + qty : ""));
      });
      lines.push("");
    });
    return lines.join("\n");
  }

  function buildChatPrompt() {
    const p = computeHouseholdPlan(state);
    const hhLine =
      p.adults + " adult(s), " + p.children + " child(ren), " + p.infants + " infant(s), " +
      p.dogs + " dog(s), " + p.cats + " cat(s)";
    const home = p.dwelling === "apartment" ? "an apartment" : "a house";
    const foodPlan = p.mode === "mix" && p.stapleDays > 0
      ? p.noCookDays + " days no-cook + " + p.stapleDays + " days cooked staples"
      : "all no-cook";
    return [
      "Help me customize this " + p.d + "-day household supply plan for my family.",
      "Household: " + hhLine + ", living in " + home + ".",
      "Baselines: " + fmtVol(p.totalGal, 0) + " water (~" + fmtWt(p.totalWaterLb, 0) + "), " +
        fmtNum(p.dailyKcal, 0) + " kcal/day (~" + fmtWt(p.totalFoodLb, 0) +
        " food, " + foodPlan + ").",
      "Setup: " + document.getElementById("setup-summary-tags").textContent + ".",
      "Please suggest a grocery shopping list matching these totals " +
        "(accounting for our preferences and allergies below) and flag what to buy first:"
    ].join("\n");
  }

  function showToast(msg) {
    const t = document.getElementById("toast");
    t.textContent = msg;
    setTimeout(function () { if (t.textContent === msg) t.textContent = ""; }, 2600);
  }

  function fallbackCopy(text, okMsg) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      showToast(ok ? okMsg : "Could not copy automatically.");
    } catch (_) {
      showToast("Could not copy automatically.");
    }
  }

  function copyStr(str, okMsg) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(str)
        .then(function () { showToast(okMsg); })
        .catch(function () { fallbackCopy(str, okMsg); });
    } else {
      fallbackCopy(str, okMsg);
    }
  }

  function saveState() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        unit: state.unit,
        days: state.days,
        adults: state.adults,
        children: state.children,
        infants: state.infants,
        infantFeeding: state.infantFeeding,
        dogs: state.dogs,
        dogSize: state.dogSize,
        cats: state.cats,
        dwelling: state.dwelling,
        privateWell: state.privateWell,
        pregnantOrNursing: state.pregnantOrNursing,
        gear: Array.from(state.gear),
        meds: Array.from(state.meds),
        conds: Array.from(state.conds),
        foodModeOverride: state.foodModeOverride,
        checked: state.checked
      }));
      const sit = JSON.parse(localStorage.getItem("stormlamp-situation") || "null") || {};
      sit.counts = { adults: state.adults, children: state.children, dogs: state.dogs };
      if (sit.home) {
        if (state.dwelling === "house") sit.home = "house";
        else if (state.dwelling === "apartment" && sit.home === "house") sit.home = "apartment";
      }
      localStorage.setItem("stormlamp-situation", JSON.stringify(sit));
    } catch (_) {}
  }

  function restoreState() {
    try {
      const sitRaw = localStorage.getItem("stormlamp-situation");
      if (sitRaw) {
        const sit = JSON.parse(sitRaw);
        if (sit && typeof sit === "object") {
          const hh = Array.isArray(sit.household) ? sit.household : [];
          const wx = Array.isArray(sit.weather) ? sit.weather : [];
          const c = (sit.counts && typeof sit.counts === "object") ? sit.counts : {};
          if (Number.isInteger(c.adults) && c.adults >= 1 && c.adults <= 20) state.adults = c.adults;
          if (Number.isInteger(c.children) && c.children >= 0 && c.children <= 20) {
            state.children = c.children;
          } else if (hh.indexOf("children") >= 0) state.children = 1;
          if (Number.isInteger(c.dogs) && c.dogs >= 0 && c.dogs <= 10) state.dogs = c.dogs;
          else if (hh.indexOf("pets") >= 0) state.dogs = 1;
          if (sit.home === "apartment" || sit.home === "highrise") state.dwelling = "apartment";
          else if (sit.home === "house") state.dwelling = "house";
          if (hh.indexOf("baby") >= 0) state.pregnantOrNursing = true;
          if (hh.indexOf("medical") >= 0) state.meds.add("daily_rx_meds");
          if (wx.indexOf("cold") >= 0) state.conds.add("extreme_cold");
          if (wx.indexOf("hot") >= 0) state.conds.add("extreme_heat");
        }
      }
    } catch (_) {}
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const saved = JSON.parse(raw);
      if (!saved || typeof saved !== "object") return;
      if (saved.unit === "us" || saved.unit === "metric") state.unit = saved.unit;
      if (Number.isInteger(saved.days) && saved.days >= 1 && saved.days <= 730) state.days = saved.days;
      ["adults", "children", "infants", "dogs", "cats"].forEach(function (k) {
        if (Number.isInteger(saved[k]) && saved[k] >= 0 && saved[k] <= 20) state[k] = saved[k];
      });
      if (["breastfed", "formula", "mixed"].indexOf(saved.infantFeeding) >= 0) {
        state.infantFeeding = saved.infantFeeding;
      }
      if (DOG_LB[saved.dogSize]) state.dogSize = saved.dogSize;
      if (saved.dwelling === "house" || saved.dwelling === "apartment") state.dwelling = saved.dwelling;
      state.privateWell = !!saved.privateWell;
      state.pregnantOrNursing = !!saved.pregnantOrNursing;
      if (Array.isArray(saved.gear)) state.gear = new Set(saved.gear);
      if (Array.isArray(saved.meds)) state.meds = new Set(saved.meds);
      if (Array.isArray(saved.conds)) state.conds = new Set(saved.conds);
      if (saved.foodModeOverride === "mix" || saved.foodModeOverride === "no_cook") {
        state.foodModeOverride = saved.foodModeOverride;
      }
      if (saved.checked && typeof saved.checked === "object") state.checked = saved.checked;
    } catch (_) {}
  }

  // Event bindings
  document.getElementById("unit-us").addEventListener("click", function () {
    state.unit = "us"; render(); saveState();
  });
  document.getElementById("unit-metric").addEventListener("click", function () {
    state.unit = "metric"; render(); saveState();
  });

  const duration = document.getElementById("custom-days");
  function setDuration() {
    const valid = duration.validity.valid && Number.isInteger(duration.valueAsNumber);
    document.body.classList.toggle("invalid-days", !valid);
    duration.setAttribute("aria-invalid", String(!valid));
    document.getElementById("days-error").hidden = valid;
    if (valid) state.days = duration.valueAsNumber;
    render();
    if (valid) saveState();
  }
  document.querySelectorAll("[data-days]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      duration.value = btn.dataset.days;
      setDuration();
    });
  });
  duration.addEventListener("input", setDuration);

  document.querySelectorAll("[data-step]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const k = btn.dataset.step;
      const delta = parseInt(btn.dataset.delta, 10);
      const maxVal = (k === "infants" || k === "dogs" || k === "cats") ? 10 : 20;
      const next = Math.max(0, Math.min(maxVal, state[k] + delta));
      if (k === "adults" && next === 0 && state.children === 0 && state.infants === 0) return;
      if (k === "adults" && next === 0 && state.infants > 0) return;
      if (k === "infants" && next > 0 && state.adults === 0) state.adults = 1;
      if (k === "adults" && next === 0) state.pregnantOrNursing = false;
      state[k] = next;
      render(); saveState();
    });
  });

  document.querySelectorAll("[data-feeding]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      state.infantFeeding = btn.dataset.feeding;
      render(); saveState();
    });
  });
  document.querySelectorAll("[data-dogsize]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      state.dogSize = btn.dataset.dogsize;
      render(); saveState();
    });
  });
  document.querySelectorAll("[data-dwelling]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      state.dwelling = btn.dataset.dwelling;
      render(); saveState();
    });
  });
  document.querySelectorAll("[data-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const k = btn.dataset.toggle;
      if (k === "pregnantOrNursing" && state.adults === 0) return;
      state[k] = !state[k];
      render(); saveState();
    });
  });
  document.querySelectorAll("[data-gear]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const g = btn.dataset.gear;
      if (state.gear.has(g)) state.gear.delete(g); else state.gear.add(g);
      state.foodModeOverride = null;
      render(); saveState();
    });
  });
  document.querySelectorAll("[data-med]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const m = btn.dataset.med;
      if (state.meds.has(m)) state.meds.delete(m); else state.meds.add(m);
      render(); saveState();
    });
  });
  document.querySelectorAll("[data-cond]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const c = btn.dataset.cond;
      if (state.conds.has(c)) state.conds.delete(c); else state.conds.add(c);
      render(); saveState();
    });
  });

  document.getElementById("food-mode-mix").addEventListener("click", function () {
    state.foodModeOverride = "mix"; render(); saveState();
  });
  document.getElementById("food-mode-nocook").addEventListener("click", function () {
    state.foodModeOverride = "no_cook"; render(); saveState();
  });

  document.getElementById("btn-print-top").addEventListener("click", function () { window.print(); });
  document.getElementById("btn-print").addEventListener("click", function () { window.print(); });
  document.getElementById("btn-copy-top").addEventListener("click", function () {
    copyStr(buildPlainText(), "Checklist copied.");
  });
  document.getElementById("btn-copy").addEventListener("click", function () {
    copyStr(buildPlainText(), "Checklist copied.");
  });
  document.getElementById("btn-prompt").addEventListener("click", function () {
    copyStr(buildChatPrompt(), "Copied. Paste it into an AI assistant.");
  });
  const openChatBtn = document.getElementById("btn-open-chat");
  if (openChatBtn && openChatBtn.dataset.chatUrl) {
    openChatBtn.addEventListener("click", function () {
      try {
        sessionStorage.setItem("stormlamp_chat_prefill", buildChatPrompt());
      } catch (_) {}
      window.location.assign(openChatBtn.dataset.chatUrl);
    });
  }
  // "Clear checks" asks once before wiping. A stray tap used to erase every tick at once,
  // with no way back. The question sits in the button itself, so there is no browser dialog,
  // and it goes back to normal by itself after a few seconds.
  const resetBtn = document.getElementById("btn-reset");
  const resetKeepBtn = document.getElementById("btn-reset-keep");
  let resetArmedTimer = null;
  function countChecks() {
    return Object.keys(state.checked).filter(function (k) { return !!state.checked[k]; }).length;
  }
  function disarmReset() {
    if (resetArmedTimer) clearTimeout(resetArmedTimer);
    resetArmedTimer = null;
    resetBtn.textContent = "Clear checks";
    resetBtn.classList.remove("armed");
    resetKeepBtn.hidden = true;
  }
  resetBtn.addEventListener("click", function () {
    const n = countChecks();
    if (!n) {
      disarmReset();
      showToast("Nothing is checked yet.");
      return;
    }
    if (!resetArmedTimer) {
      resetBtn.textContent = n === 1 ? "Clear 1 check?" : "Clear all " + n + " checks?";
      resetBtn.classList.add("armed");
      resetKeepBtn.hidden = false;
      resetArmedTimer = setTimeout(disarmReset, 8000);
      return;
    }
    disarmReset();
    state.checked = {};
    render(); saveState();
    showToast(n === 1 ? "1 check cleared." : n + " checks cleared.");
  });
  resetKeepBtn.addEventListener("click", disarmReset);

  window.StormlampPrep.setDrawerRenderer = function (fn) {
    customDrawerRenderer = typeof fn === "function" ? fn : null;
    render();
  };
  window.StormlampPrep.getOpenDrawers = function () {
    return Array.from(openDrawers);
  };
  window.StormlampPrep.rerender = render;

  restoreState();
  render();
  // The checklists are drawn by script, so a link to a section (#sec-evac) lands after they exist.
  const hashTarget = window.location.hash && document.getElementById(window.location.hash.slice(1));
  if (hashTarget) hashTarget.scrollIntoView();
})();
"""


_GO_BAG_SOURCE_LABELS: tuple[str, ...] = (
    "Human Rights Watch: Mariupol report",
    "UNICEF Ukraine: safety backpacks",
    "AJPH 2006: Katrina evacuees in Houston shelters",
    "Banco de Espa\u00f1a: 2025 blackout and payments",
    "France 24: Sudanese flee to Egypt (2023)",
    "Tribun: what displaced Ukrainians regret leaving",
    "NPR: leaving Ukraine by train (2022)",
    "Ready.gov: Evacuation",
    "Otago Daily Times: Christchurch phone data (2011)",
    "ICRC: information for people affected by the conflict in Ukraine",
)


def _collect_plan_source_urls(node: Any, found: dict[str, str]) -> dict[str, str]:
    if isinstance(node, dict):
        if isinstance(node.get("label"), str) and isinstance(node.get("url"), str):
            found.setdefault(node["label"], node["url"])
        for val in node.values():
            _collect_plan_source_urls(val, found)
    elif isinstance(node, list):
        for val in node:
            _collect_plan_source_urls(val, found)
    return found


def _build_self_hosted_evac_refs(plans_path: Path | None) -> str:
    resolved_plans = (
        plans_path
        if plans_path is not None
        else Path(__file__).resolve().parents[2] / "plans" / "plans.toml"
    )
    parts: list[str] = [
        '<div class="ref-links"><span>Plan:</span> '
        '<a href="/emergency/leave">Make your Leave Plan &rarr;</a></div>'
    ]
    if resolved_plans.is_file():
        try:
            plans_data = tomllib.loads(resolved_plans.read_text(encoding="utf-8"))
            urls = _collect_plan_source_urls(plans_data, {})
            items: list[str] = []
            for label in _GO_BAG_SOURCE_LABELS:
                url = urls.get(label)
                if not url:
                    continue
                bare = re.sub(r"^https?://(www\.)?", "", url)
                items.append(f"<li>{html.escape(label)} <span>{html.escape(bare)}</span></li>")
            if items:
                parts.append(
                    f'<details class="sources"><summary>Sources ({len(items)})</summary>'
                    f"<ul>{''.join(items)}</ul></details>"
                )
        except Exception:
            pass
    return "\n    ".join(parts)


def _ref_link(href: str, label: str) -> str:
    return f'<a href="{html.escape(href, quote=True)}">{html.escape(label)}</a>'


def _build_reference_bars(
    indexed_doc_ids: set[str] | None,
    indexed_doc_pages: dict[str, int] | None = None,
    *,
    static_site: bool = False,
    plans_path: Path | None = None,
) -> dict[str, str]:
    sep = " &middot; "
    if static_site:
        return {
            "water": sep.join(
                [
                    _ref_link("../calc/#water", "Water Chlorination Calculator"),
                    _ref_link("../", "Printable Safe Water Card (B1)"),
                ]
            ),
            "food": _ref_link("../calc/#canning", "USDA Canning & High-Altitude Boil Calculator"),
            "health": sep.join(
                [
                    _ref_link("../calc/#ors", "ORS Rehydration Calculator"),
                    _ref_link("../calc/#dosing", "mg/kg Dosing Calculator"),
                    _ref_link("../", "Printable Emergency Cards"),
                ]
            ),
            "power": sep.join(
                [
                    _ref_link("../calc/#power", "Battery & Solar Calculator"),
                    _ref_link("../", "Printable Power & Radio Cards"),
                ]
            ),
        }

    docs = set(indexed_doc_ids) if indexed_doc_ids is not None else set()

    def _has_doc_page(doc_id: str, page: int) -> bool:
        if indexed_doc_pages is not None:
            if indexed_doc_ids is not None and doc_id not in docs:
                return False
            return indexed_doc_pages.get(doc_id, 0) >= page
        return doc_id in docs

    water_links = [_ref_link("/emergency/calc#water", "Water Chlorination Calculator")]
    if _has_doc_page("epa-emergency-water", 2):
        water_links.append(
            _ref_link("/emergency/reader/epa-emergency-water/2", "EPA Water Disinfection Table")
        )
    else:
        water_links.append(
            _ref_link(
                "/emergency/search?q=EPA+emergency+water+disinfection",
                "Search EPA Water Disinfection",
            )
        )
    if _has_doc_page("fema-food-water-emergency", 1):
        water_links.append(
            _ref_link("/emergency/reader/fema-food-water-emergency/1", "FEMA Water Guide")
        )
    else:
        water_links.append(
            _ref_link("/emergency/search?q=FEMA+food+water+emergency", "Search FEMA Water Guide")
        )

    food_links: list[str] = []
    if _has_doc_page("fema-food-water-emergency", 1):
        food_links.append(
            _ref_link("/emergency/reader/fema-food-water-emergency/1", "FEMA Food Guide")
        )
    else:
        food_links.append(
            _ref_link("/emergency/search?q=FEMA+emergency+food+supply", "Search FEMA Food Guide")
        )
    if _has_doc_page("usda-home-canning-539", 1):
        food_links.append(
            _ref_link("/emergency/reader/usda-home-canning-539/1", "USDA Home Canning Guide")
        )
    else:
        food_links.append(
            _ref_link(
                "/emergency/search?q=USDA+pressure+canning+food+storage",
                "Search USDA Canning Guide",
            )
        )

    health_links = [
        _ref_link("/emergency/calc#ors", "ORS Rehydration Calculator"),
        _ref_link("/emergency/calc#dosing", "mg/kg Dosing Calculator"),
        _ref_link("/emergency/binder", "Printable Emergency Cards"),
        _ref_link("/emergency/manuals", "Medical Manuals"),
    ]
    if _has_doc_page("osha-niosh-respiratory-toolkit", 1):
        health_links.append(
            _ref_link(
                "/emergency/reader/osha-niosh-respiratory-toolkit/1",
                "OSHA/NIOSH Respirator Toolkit",
            )
        )
    if _has_doc_page("who-home-care-respiratory", 1):
        health_links.append(
            _ref_link(
                "/emergency/reader/who-home-care-respiratory/1",
                "WHO Respiratory Home Care",
            )
        )

    power_links = [
        _ref_link("/emergency/calc#power", "Battery & Solar Calculator"),
        _ref_link("/emergency/binder", "Printable Prep Cards"),
    ]
    if _has_doc_page("dhs-nifog", 1):
        power_links.append(_ref_link("/emergency/reader/dhs-nifog/1", "Emergency Radio Guide"))
    else:
        power_links.append(
            _ref_link("/emergency/search?q=emergency+radio+NOAA+frequencies", "Search Radio Guide")
        )
    if _has_doc_page("fema-nuclear-detonation-3e", 64):
        power_links.append(
            _ref_link("/emergency/reader/fema-nuclear-detonation-3e/64", "FEMA Fallout Shelter Guide")
        )

    sep = " &middot; "
    return {
        "water": sep.join(water_links),
        "food": sep.join(food_links),
        "health": sep.join(health_links),
        "evac": _build_self_hosted_evac_refs(plans_path),
        "power": sep.join(power_links),
    }


def render_prep_planner_page(
    indexed_doc_ids: set[str] | None = None,
    indexed_doc_pages: dict[str, int] | None = None,
    *,
    static_site: bool = False,
    show_ai_chat: bool = True,
    nav_html: str | None = None,
    reference_bars: dict[str, str] | None = None,
    extra_head_html: str = "",
    extra_css: str = "",
    extra_body_end_html: str = "",
    export_hint: str | None = None,
    plans_path: Path | None = None,
    gear_path: Path | None = None,
) -> str:
    """Render the standalone, zero-CDN Household Supply Planner page."""
    refs = (
        reference_bars
        if reference_bars is not None
        else _build_reference_bars(
            indexed_doc_ids,
            indexed_doc_pages=indexed_doc_pages,
            static_site=static_site,
            plans_path=plans_path,
        )
    )
    resolved_nav = (
        nav_html
        if nav_html is not None
        else render_nav_links(
            active="prep",
            show_ai_chat=show_ai_chat,
            static_site=static_site,
            static_prefix="../",
        )
    )
    if static_site:
        default_prompt_hint = (
            "“Copy for AI Assistant” copies a ready-made request you can paste into any AI "
            "chat (ChatGPT, Claude, a local model) to tailor this list for dietary preferences, "
            "allergies, budget, or specific stores. Stays on your device until pasted."
        )
    elif show_ai_chat:
        default_prompt_hint = (
            "“Copy for AI Assistant” copies a ready-made request you can paste into AI "
            "Chat (or click “Open in AI Chat” to load it directly) to tailor this list for "
            "dietary preferences, allergies, budget, or specific stores."
        )
    else:
        default_prompt_hint = (
            "“Copy for AI Assistant” copies a ready-made request you can save or paste into "
            "an AI assistant later to tailor this list for dietary preferences, allergies, "
            "or budget."
        )
    resolved_export_hint = export_hint if export_hint is not None else default_prompt_hint
    gear_href_prefix = "/emergency/gear" if (not static_site and nav_html is None) else ""
    specs_json = json.dumps(
        get_prep_buying_specs_payload(gear_path=gear_path, gear_href_prefix=gear_href_prefix),
        separators=(",", ":"),
    ).replace("</", "<\\/")
    open_chat_btn_html = (
        '\n        <button type="button" class="btn" id="btn-open-chat" '
        'data-chat-url="/emergency/chat?prefill=1">'
        "Open in AI Chat &rarr;</button>"
        if (not static_site and show_ai_chat and nav_html is None)
        else ""
    )
    script_body = _SCRIPT.replace("__STORMLAMP_PREP_SPECS__", specs_json)
    head_extra = f"\n{extra_head_html}" if extra_head_html else ""
    css_body = f"{_CSS}\n{extra_css}" if extra_css else _CSS
    body_end_extra = f"\n{extra_body_end_html}" if extra_body_end_html else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">{head_extra}
<title>Household Supply Planner</title>
<style>{css_body}</style>
</head>
<body>
<div class="wrap">
  <div class="print-header" id="print-header">
    <div class="print-title">Household Supply Checklist</div>
    <p id="print-meta"></p>
  </div>

  <header class="site-hdr">
    <div class="hdr-top">
      <h1>Household Supply Planner</h1>
      <div class="unit-switch" role="group" aria-label="Measurement units">
        <button type="button" id="unit-us" class="active">US</button>
        <button type="button" id="unit-metric">Metric</button>
      </div>
    </div>
    <p class="subtitle">
      Water, food, and home supply checklist for days to months without services. Works offline once
      this page is open.
    </p>
    <nav class="navlinks" aria-label="Stormlamp sections">
      {resolved_nav}
    </nav>
  </header>

  <section class="setup-card" aria-label="Household setup">
    <div class="setup-row">
      <div class="setup-label">Duration</div>
      <div class="duration-controls">
        <button type="button" class="pill" data-days="3">3d</button>
        <button type="button" class="pill active" data-days="14">14d</button>
        <button type="button" class="pill" data-days="30">30d</button>
        <button type="button" class="pill" data-days="60">60d</button>
        <button type="button" class="pill" data-days="90">90d</button>
        <label class="custom-days">
          <span>Custom:</span>
          <input type="number" id="custom-days" min="1" max="730" value="14"
            aria-label="Custom number of days" aria-describedby="days-error" required>
          <span>days</span>
        </label>
      </div>
    </div>

    <p id="days-error" role="alert" hidden>Enter a whole number from 1 to 730.</p>
    <div class="people-grid">
      <div class="counter-box">
        <label>Adults (13+)</label>
        <div class="stepper">
          <button type="button" class="step-btn" data-step="adults" data-delta="-1"
            aria-label="Decrease adults">&minus;</button>
          <span class="step-val" id="val-adults">2</span>
          <button type="button" class="step-btn" data-step="adults" data-delta="1"
            aria-label="Increase adults">+</button>
        </div>
      </div>
      <div class="counter-box">
        <label>Children (1&ndash;12)</label>
        <div class="stepper">
          <button type="button" class="step-btn" data-step="children" data-delta="-1"
            aria-label="Decrease children">&minus;</button>
          <span class="step-val" id="val-children">0</span>
          <button type="button" class="step-btn" data-step="children" data-delta="1"
            aria-label="Increase children">+</button>
        </div>
      </div>
      <div class="counter-box">
        <label>Infants (&lt;1 yr)</label>
        <div class="stepper">
          <button type="button" class="step-btn" data-step="infants" data-delta="-1"
            aria-label="Decrease infants">&minus;</button>
          <span class="step-val" id="val-infants">0</span>
          <button type="button" class="step-btn" data-step="infants" data-delta="1"
            aria-label="Increase infants">+</button>
        </div>
      </div>
      <div class="counter-box">
        <label>Dogs</label>
        <div class="stepper">
          <button type="button" class="step-btn" data-step="dogs" data-delta="-1"
            aria-label="Decrease dogs">&minus;</button>
          <span class="step-val" id="val-dogs">0</span>
          <button type="button" class="step-btn" data-step="dogs" data-delta="1"
            aria-label="Increase dogs">+</button>
        </div>
      </div>
      <div class="counter-box">
        <label>Cats</label>
        <div class="stepper">
          <button type="button" class="step-btn" data-step="cats" data-delta="-1"
            aria-label="Decrease cats">&minus;</button>
          <span class="step-val" id="val-cats">0</span>
          <button type="button" class="step-btn" data-step="cats" data-delta="1"
            aria-label="Increase cats">+</button>
        </div>
      </div>
    </div>

    <div class="sub-inline" id="sub-details" hidden>
      <div class="sub-group" id="sub-infant" hidden>
        <span>Infant feeding:</span>
        <button type="button" class="mini-pill active" data-feeding="breastfed">Breastfed</button>
        <button type="button" class="mini-pill" data-feeding="formula">Formula</button>
        <button type="button" class="mini-pill" data-feeding="mixed">Mixed</button>
      </div>
      <div class="sub-group" id="sub-dog" hidden>
        <span>Dog size:</span>
        <button type="button" class="mini-pill" data-dogsize="small">Small (~15 lb)</button>
        <button type="button" class="mini-pill active" data-dogsize="medium">Medium (~45 lb)</button>
        <button type="button" class="mini-pill" data-dogsize="large">Large (~80 lb)</button>
      </div>
    </div>

    <details class="more-setup" id="more-setup">
      <summary>
        <span class="summary-left">
          <span>Home, gear &amp; special needs</span>
          <span class="summary-tags" id="setup-summary-tags">House &middot; No off-grid stove</span>
        </span>
        <span class="chev">&#9660;</span>
      </summary>
      <div class="drawer-body">
        <div class="drawer-group">
          <div class="drawer-group-title">Living space &amp; water source</div>
          <div class="chip-row">
            <button type="button" class="chip active" data-dwelling="house">House</button>
            <button type="button" class="chip" data-dwelling="apartment">Apartment / Condo</button>
            <button type="button" class="chip" data-toggle="privateWell">
              Private well (electric pump)
            </button>
          </div>
        </div>
        <div class="drawer-group">
          <div class="drawer-group-title">Off-grid cooking &amp; backup power</div>
          <div class="chip-row">
            <button type="button" class="chip" data-gear="gas_range">Gas stove (match-lit)</button>
            <button type="button" class="chip" data-gear="outdoor_stove">Camp stove / grill</button>
            <button type="button" class="chip" data-gear="wood_stove">Wood stove</button>
            <button type="button" class="chip" data-gear="battery_solar">Battery / Solar</button>
            <button type="button" class="chip" data-gear="generator">Fuel generator</button>
          </div>
        </div>
        <div class="drawer-group">
          <div class="drawer-group-title">Household medical &amp; special needs</div>
          <div class="chip-row">
            <button type="button" class="chip" data-toggle="pregnantOrNursing">Pregnant or nursing</button>
            <button type="button" class="chip" data-med="daily_rx_meds">Daily prescriptions</button>
            <button type="button" class="chip" data-med="refrigerated_meds">
              Refrigerated meds (e.g. insulin)
            </button>
            <button type="button" class="chip" data-med="powered_medical_device">
              Powered medical device (CPAP / O2)
            </button>
          </div>
        </div>
        <div class="drawer-group">
          <div class="drawer-group-title">Conditions to plan for</div>
          <div class="chip-row">
            <button type="button" class="chip" data-cond="extreme_cold">Extreme cold</button>
            <button type="button" class="chip" data-cond="extreme_heat">Extreme heat</button>
            <button type="button" class="chip" data-cond="air_bio">Smoke / air quality / bio</button>
          </div>
        </div>
      </div>
    </details>
  </section>

  <section class="summary-strip" aria-label="Plan summary">
    <div class="stat">
      <span class="stat-k">Total Water (<span id="sum-days-w">14</span>d)</span>
      <span class="stat-v" id="sum-water">&mdash;</span>
      <span class="stat-sub" id="sum-water-sub">&mdash;</span>
    </div>
    <div class="stat">
      <span class="stat-k">Total Food (<span id="sum-days-f">14</span>d)</span>
      <span class="stat-v" id="sum-food">&mdash;</span>
      <span class="stat-sub" id="sum-food-sub">&mdash;</span>
    </div>
    <div class="stat progress-wrap">
      <div class="progress-top">
        <span class="stat-k">Checklist</span>
        <span class="progress-count" id="sum-progress">0 / 0 ready</span>
      </div>
      <div class="progress-bar"><div class="progress-fill" id="progress-fill"></div></div>
      <div class="mini-actions">
        <button type="button" class="btn primary" id="btn-print-top">Print</button>
        <button type="button" class="btn" id="btn-copy-top">Copy list</button>
        <button type="button" class="btn subtle" id="btn-reset">Clear checks</button>
        <button type="button" class="btn subtle" id="btn-reset-keep" hidden>Keep them</button>
      </div>
    </div>
  </section>

  <section class="plan-sec" id="sec-water">
    <div class="sec-head">
      <h2>1. Water</h2>
      <span class="sec-meta" id="water-meta"></span>
    </div>
    <div id="water-notes"></div>
    <ul class="checklist" id="list-water"></ul>
    <div class="ref-links">
      <span>Tools &amp; guides:</span>
      {refs["water"]}
    </div>
  </section>

  <section class="plan-sec" id="sec-food">
    <div class="sec-head">
      <div>
        <h2>2. Food</h2>
        <div class="sec-meta" id="food-meta"></div>
      </div>
      <div class="mode-toggle" role="group" aria-label="Food style">
        <button type="button" id="food-mode-mix">Mix (no-cook + staples)</button>
        <button type="button" id="food-mode-nocook" class="active">All no-cook</button>
      </div>
    </div>
    <div id="food-notes"></div>
    <ul class="checklist" id="list-food"></ul>
    <div class="ref-links">
      <span>Guides:</span>
      {refs["food"]}
    </div>
  </section>

  <section class="plan-sec" id="sec-sanitation">
    <div class="sec-head">
      <h2>3. Sanitation &amp; Water-Savers</h2>
      <span class="sec-meta">Save stored water for drinking</span>
    </div>
    <div class="note-box info">
      <strong>Water-saving tip:</strong> Disposable plates and alcohol hand sanitizer are
      light, cheap, and save gallons of stored water you would otherwise spend washing dishes
      and hands.
    </div>
    <ul class="checklist" id="list-sanitation"></ul>
  </section>

  <section class="plan-sec" id="sec-health">
    <div class="sec-head">
      <h2>4. Health &amp; Household Medical</h2>
      <span class="sec-meta">Everyday &amp; emergency stock</span>
    </div>
    <ul class="checklist" id="list-health"></ul>
    <div class="ref-links">
      <span>Clinical tools &amp; procedures:</span>
      {refs["health"]}
    </div>
  </section>

  <section class="plan-sec" id="sec-evac">
    <div class="sec-head">
      <h2>5. Go bag</h2>
      <span class="sec-meta">Packed now, so you can leave in minutes</span>
    </div>
    <div class="note-box info">
      <strong>Leave early.</strong> Mariupol's evacuation trains stopped three days after the
      2022 invasion of Ukraine began, and almost no one got out for the next two weeks. Never
      delay leaving to gather belongings.
    </div>
    <ul class="checklist" id="list-evac"></ul>
    {refs.get("evac", "")}
  </section>

  <section class="plan-sec" id="sec-power">
    <div class="sec-head">
      <h2>6. Power, Light &amp; Comms</h2>
      <span class="sec-meta">Outage essentials</span>
    </div>
    <div id="power-notes"></div>
    <ul class="checklist" id="list-power"></ul>
    <div class="ref-links">
      <span>Tools &amp; guides:</span>
      {refs["power"]}
    </div>
  </section>


  <section class="export-card" aria-label="Export and chat handoff">
    <div>
      <div class="export-btns">
        <button type="button" class="btn primary" id="btn-print">Print Checklist</button>
        <button type="button" class="btn" id="btn-copy">Copy Plain-Text Checklist</button>
        <button type="button" class="btn" id="btn-prompt">Copy for AI Assistant</button>{open_chat_btn_html}
      </div>
      <p class="export-hint">
        {html.escape(resolved_export_hint)}
      </p>
    </div>
    <div class="toast" id="toast" role="status" aria-live="polite"></div>
  </section>

  <details class="sources">
    <summary>How these numbers are calculated</summary>
    <ul>
      <li>
        <strong>Water:</strong> 1 gal (3.8 L) per person per day baseline for drinking and
        minimal hygiene (FEMA / American Red Cross), plus +0.5 gal/person/day in extreme heat,
        +0.25 gal/day if pregnant or nursing, +0.35 gal/day for formula-fed infants, and
        ~1 oz per lb of pet body weight per day. Water weighs 8.34 lb/gal (1 kg/L).
      </li>
      <li>
        <strong>Calories &amp; food weight:</strong> Grounded in USDA / WHO emergency
        baselines &mdash; 2,100 kcal/day per adult, 1,500 kcal/day per child (1&ndash;12),
        and +400 kcal/day if pregnant or nursing. Ready-to-eat packaged food averages ~2 lb
        (0.9 kg) per 2,100 kcal; dry pantry staples (grains, legumes, oil, salt/sugar)
        average ~1.2 lb (0.55 kg) per 2,100 kcal.
      </li>
      <li>
        <strong>No artificial caps:</strong> Every total reflects the exact number of days
        you enter. Weight and storage notes show where jugs get heavy so you can decide how much
        to store vs. filter or replenish.
      </li>
      <li>
        <strong>Grounded in real prolonged disruptions:</strong> Alongside official FEMA, WHO,
        and CDC guidance, these lists draw on multi-day urban blackouts,
        hurricanes, and sudden evacuations: carryable water jugs for stairs,
        off-season warm layers, plastic sheeting and duct tape, and 12V router backups.
      </li>
    </ul>
  </details>
</div>
<script>{script_body}</script>{body_end_extra}
</body>
</html>
"""
