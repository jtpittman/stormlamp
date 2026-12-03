"""Zero-CDN, mobile-first Household Prep & Supply Planner web UI (/emergency/prep).

Renders a self-contained HTML5 page with 100% inline CSS and pure client-side JS
implementing deterministic authoritative baselines (FEMA/Red Cross, WHO/Sphere,
USDA/HHS, CoTCCC/Stop the Bleed, FDA, EPA) so household supply calculations,
safety conflict checks, and printable checklists keep working over plain HTTP
(:8081) even when WAN, LLM, and LAN connectivity drop after load.
"""

from __future__ import annotations

import html

_CSS = """
  :root {
    --red: #991b1b;
    --red-dark: #7f1d1d;
    --red-bg: #fef2f2;
    --amber: #92400e;
    --amber-border: #d97706;
    --amber-bg: #fffbeb;
    --green: #065f46;
    --green-border: #059669;
    --green-bg: #ecfdf5;
    --blue: #1e3a8a;
    --blue-bg: #eff6ff;
    --ink: #111827;
    --muted: #4b5563;
    --border: #d1d5db;
    --slate-bg: #f8fafc;
    --card-bg: #ffffff;
  }
  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  body {
    font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    margin: 0 auto;
    max-width: 980px;
    padding: 0.9rem;
    color: var(--ink);
    background: var(--slate-bg);
    line-height: 1.45;
  }
  header.site-hdr {
    border-bottom: 4px solid var(--red);
    margin-bottom: 1rem;
    background: var(--card-bg);
    padding: 0.95rem;
    border-radius: 8px 8px 0 0;
  }
  h1 {
    margin: 0 0 0.25rem 0;
    color: var(--red);
    font-size: 1.45rem;
    line-height: 1.2;
  }
  .subtitle {
    color: var(--muted);
    font-size: 0.92rem;
    margin-bottom: 0.7rem;
  }
  .navlinks {
    display: flex;
    gap: 0.75rem;
    flex-wrap: wrap;
    font-size: 0.92rem;
  }
  .navlinks a {
    color: var(--blue);
    text-decoration: underline;
    font-weight: 600;
  }
  .baseline-banner {
    background: var(--blue-bg);
    border: 1.5px solid #93c5fd;
    border-left: 5px solid var(--blue);
    border-radius: 8px;
    padding: 0.55rem 0.85rem;
    margin-bottom: 0.85rem;
    font-size: 0.88rem;
  }
  .baseline-banner summary {
    cursor: pointer;
    font-weight: 700;
    color: var(--blue);
    list-style-position: inside;
  }
  .baseline-banner strong { color: var(--blue); }
  .sticky-bar {
    position: sticky;
    top: 0;
    z-index: 40;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.55rem;
    flex-wrap: wrap;
    padding: 0.5rem 0.8rem;
    margin: 0 0 0.85rem 0;
    border-radius: 8px;
    border: 2px solid var(--green-border);
    background: var(--green-bg);
    box-shadow: 0 2px 8px rgba(17, 24, 39, 0.12);
    font-size: 0.9rem;
  }
  .sticky-bar.warn {
    border-color: var(--amber-border);
    background: var(--amber-bg);
  }
  .sticky-bar.danger {
    border-color: var(--red);
    background: var(--red-bg);
  }
  .sticky-left {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    flex-wrap: wrap;
  }
  .sticky-badge {
    display: inline-block;
    padding: 0.15rem 0.5rem;
    border-radius: 4px;
    font-size: 0.78rem;
    font-weight: 900;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    background: var(--green);
    color: #ffffff;
  }
  .sticky-bar.warn .sticky-badge { background: var(--amber); }
  .sticky-bar.danger .sticky-badge { background: var(--red); }
  .sticky-metrics {
    font-weight: 700;
    color: var(--ink);
  }
  .sticky-jump {
    display: inline-flex;
    align-items: center;
    min-height: 34px;
    padding: 0.2rem 0.65rem;
    border-radius: 6px;
    background: var(--blue);
    color: #ffffff;
    text-decoration: none;
    font-size: 0.84rem;
    font-weight: 700;
  }
  .plan-toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.55rem;
    flex-wrap: wrap;
    padding: 0.5rem 0.75rem;
    margin-bottom: 0.75rem;
    background: var(--card-bg);
    border: 1.5px solid var(--border);
    border-radius: 8px;
    font-size: 0.86rem;
  }
  .packed-badge {
    font-weight: 800;
    color: var(--green);
  }
  .toolbar-actions {
    display: flex;
    gap: 0.45rem;
    flex-wrap: wrap;
    align-items: center;
  }
  .toggle-chip {
    min-height: 36px;
    padding: 0.25rem 0.65rem;
    font-size: 0.84rem;
    font-weight: 700;
    background: #f3f4f6;
    color: var(--ink);
    border: 1.5px solid #9ca3af;
    border-radius: 6px;
    cursor: pointer;
  }
  .toggle-chip.active {
    background: var(--blue);
    border-color: var(--blue);
    color: #ffffff;
  }
  .hide-provenance .prov-pill,
  .hide-provenance .kit-src {
    display: none;
  }
  .stepper {
    display: flex;
    align-items: stretch;
    gap: 0.25rem;
  }
  .step-btn {
    min-width: 44px;
    min-height: 44px;
    padding: 0;
    font-size: 1.25rem;
    font-weight: 800;
    line-height: 1;
    background: #f3f4f6;
    color: var(--ink);
    border: 2px solid #6b7280;
    border-radius: 6px;
    cursor: pointer;
    flex: 0 0 auto;
  }
  .step-btn:hover, .step-btn:focus {
    border-color: var(--blue);
    background: var(--blue-bg);
    outline: none;
  }
  .stepper input[type="number"] {
    text-align: center;
    font-weight: 800;
    min-width: 0;
    padding: 0.35rem 0.25rem;
    -moz-appearance: textfield;
  }
  .stepper input[type="number"]::-webkit-outer-spin-button,
  .stepper input[type="number"]::-webkit-inner-spin-button {
    -webkit-appearance: none;
    margin: 0;
  }
  .verdict-blockers {
    margin: 0.45rem 0 0.2rem 0;
    padding-left: 1.2rem;
  }
  .verdict-blockers li {
    margin: 0.22rem 0;
    font-weight: 700;
    color: var(--red-dark);
  }
  .advisory-details {
    margin-top: 0.65rem;
    border: 1.5px solid var(--border);
    border-radius: 6px;
    padding: 0.45rem 0.7rem;
    background: var(--slate-bg);
  }
  .advisory-details summary {
    cursor: pointer;
    font-weight: 800;
    font-size: 0.9rem;
    color: var(--amber);
    padding: 0.15rem 0;
  }
  .buy-hint {
    margin-top: 0.28rem;
    font-size: 0.84rem;
    font-weight: 700;
    color: var(--blue);
  }
  .kit-check {
    width: 20px;
    height: 20px;
    margin-top: 0.12rem;
    accent-color: var(--green);
    flex: 0 0 auto;
    cursor: pointer;
  }
  .kit-item.is-checked .kit-title {
    text-decoration: line-through;
    color: var(--muted);
  }
  .kit-item.is-checked .kit-note {
    opacity: 0.62;
  }
  .prov-legend {
    display: flex;
    gap: 0.5rem;
    flex-wrap: wrap;
    align-items: center;
    margin-top: 0.5rem;
    font-size: 0.84rem;
    color: var(--muted);
  }
  .prov-pill {
    display: inline-block;
    padding: 0.12rem 0.45rem;
    border-radius: 4px;
    font-size: 0.74rem;
    font-weight: 800;
    letter-spacing: 0.03em;
    text-transform: uppercase;
    vertical-align: middle;
  }
  .prov-authority {
    background: #dbeafe;
    color: var(--blue);
    border: 1px solid #93c5fd;
  }
  .prov-arithmetic {
    background: var(--green-bg);
    color: var(--green);
    border: 1px solid #6ee7b7;
  }
  .prov-estimate {
    background: var(--amber-bg);
    color: var(--amber);
    border: 1px solid #fcd34d;
  }
  section.prep-card {
    background: var(--card-bg);
    border: 2px solid var(--border);
    border-radius: 8px;
    padding: 1rem;
    margin-bottom: 1.05rem;
  }
  .card-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 0.5rem;
    flex-wrap: wrap;
    border-bottom: 2px solid #e5e7eb;
    padding-bottom: 0.45rem;
    margin-bottom: 0.75rem;
  }
  .card-head h2 {
    margin: 0;
    font-size: 1.18rem;
    color: var(--ink);
  }
  .card-tag {
    font-size: 0.76rem;
    font-weight: 800;
    color: var(--red);
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }
  .q-row {
    padding: 0.65rem 0;
    border-bottom: 1px solid #e5e7eb;
  }
  .q-row:last-child { border-bottom: 0; padding-bottom: 0.15rem; }
  .q-label {
    font-weight: 800;
    font-size: 0.94rem;
    color: var(--ink);
    margin-bottom: 0.4rem;
    display: flex;
    align-items: baseline;
    gap: 0.45rem;
    flex-wrap: wrap;
  }
  .q-hint {
    font-weight: 500;
    font-size: 0.82rem;
    color: var(--muted);
  }
  .pill-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    align-items: center;
  }
  .pill-btn {
    min-height: 40px;
    padding: 0.35rem 0.75rem;
    font-size: 16px;
    font-weight: 700;
    background: #f3f4f6;
    color: var(--ink);
    border: 2px solid #9ca3af;
    border-radius: 6px;
    cursor: pointer;
  }
  .pill-btn:hover, .pill-btn:focus {
    border-color: var(--blue);
    outline: none;
  }
  .pill-btn.active {
    background: var(--blue);
    border-color: var(--blue);
    color: #ffffff;
  }
  .pill-btn.hazard-chip.active {
    background: var(--amber);
    border-color: var(--amber);
    color: #ffffff;
  }
  .pill-btn.med-chip.active {
    background: var(--red);
    border-color: var(--red);
    color: #ffffff;
  }
  .num-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
    gap: 0.65rem;
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
  }
  .field label {
    font-weight: 700;
    font-size: 0.88rem;
    color: var(--ink);
  }
  .field .hint {
    font-size: 0.78rem;
    color: var(--muted);
  }
  input[type="number"],
  select {
    width: 100%;
    min-height: 42px;
    padding: 0.45rem 0.6rem;
    font-size: 16px;
    color: var(--ink);
    background: #ffffff;
    border: 2px solid #6b7280;
    border-radius: 6px;
  }
  input:focus, select:focus {
    outline: none;
    border-color: var(--blue);
    box-shadow: 0 0 0 2px rgba(30, 58, 138, 0.18);
  }
  .sub-reveal {
    margin-top: 0.55rem;
    padding: 0.55rem 0.75rem;
    background: var(--slate-bg);
    border: 1px solid var(--border);
    border-left: 4px solid var(--blue);
    border-radius: 6px;
  }
  .check-label {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.94rem;
    font-weight: 700;
    cursor: pointer;
    min-height: 40px;
    padding: 0.2rem 0.45rem;
    border: 2px solid #9ca3af;
    border-radius: 6px;
    background: #f9fafb;
  }
  .check-label input[type="checkbox"] {
    width: 20px;
    height: 20px;
    accent-color: var(--red);
    flex: 0 0 auto;
  }
  .dwelling-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.65rem;
    align-items: center;
  }
  .stat-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 0.65rem;
    margin-bottom: 0.75rem;
  }
  .stat {
    background: var(--slate-bg);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 0.65rem 0.75rem;
  }
  .stat-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.35rem;
    flex-wrap: wrap;
  }
  .stat-label {
    font-size: 0.76rem;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--muted);
  }
  .stat-value {
    font-size: 1.32rem;
    font-weight: 800;
    color: var(--ink);
    margin-top: 0.15rem;
  }
  .stat-sub {
    font-size: 0.83rem;
    color: var(--muted);
    margin-top: 0.18rem;
  }
  .stat.ok {
    border-color: var(--green-border);
    background: var(--green-bg);
  }
  .stat.ok .stat-value { color: var(--green); }
  .stat.warn {
    border-color: var(--amber-border);
    background: var(--amber-bg);
  }
  .stat.warn .stat-value { color: var(--amber); }
  .stat.danger {
    border-color: var(--red);
    background: var(--red-bg);
  }
  .stat.danger .stat-value { color: var(--red); }
  .callout-danger {
    background: var(--red-bg);
    border: 2px solid var(--red);
    border-left: 6px solid var(--red);
    border-radius: 6px;
    padding: 0.7rem 0.85rem;
    margin: 0.55rem 0;
  }
  .callout-danger strong { color: var(--red); }
  .callout-warn {
    background: var(--amber-bg);
    border: 2px solid var(--amber-border);
    border-left: 6px solid var(--amber-border);
    border-radius: 6px;
    padding: 0.7rem 0.85rem;
    margin: 0.55rem 0;
  }
  .callout-warn strong { color: var(--amber); }
  .callout-ok {
    background: var(--green-bg);
    border: 2px solid var(--green-border);
    border-left: 6px solid var(--green-border);
    border-radius: 6px;
    padding: 0.7rem 0.85rem;
    margin: 0.55rem 0;
  }
  .callout-ok strong { color: var(--green); }
  .callout-info {
    background: var(--blue-bg);
    border: 1px solid #93c5fd;
    border-left: 5px solid var(--blue);
    border-radius: 6px;
    padding: 0.65rem 0.85rem;
    margin: 0.55rem 0;
    font-size: 0.92rem;
  }
  .alert-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.45rem;
    flex-wrap: wrap;
    margin-bottom: 0.25rem;
  }
  .timeline-list {
    list-style: none;
    padding: 0;
    margin: 0.45rem 0 0 0;
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
    gap: 0.5rem;
  }
  .timeline-item {
    background: #ffffff;
    border: 1px solid var(--border);
    border-left: 4px solid var(--amber-border);
    border-radius: 6px;
    padding: 0.5rem 0.65rem;
    font-size: 0.88rem;
  }
  .timeline-item.danger { border-left-color: var(--red); }
  .timeline-when {
    font-weight: 800;
    color: var(--ink);
    display: block;
    margin-bottom: 0.12rem;
  }
  .stage-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    gap: 0.7rem;
  }
  .stage-box {
    background: var(--slate-bg);
    border: 2px solid var(--border);
    border-radius: 6px;
    padding: 0.75rem;
  }
  .stage-box.active-stage {
    border-color: var(--blue);
    background: #ffffff;
  }
  .stage-box h3 {
    margin: 0 0 0.45rem 0;
    font-size: 1rem;
    color: var(--blue);
  }
  .stage-box ul,
  .check-ul {
    margin: 0.35rem 0 0 0;
    padding-left: 1.2rem;
  }
  .stage-box li,
  .check-ul li {
    margin: 0.32rem 0;
    font-size: 0.92rem;
  }
  .tier-group {
    margin-bottom: 0.85rem;
  }
  .tier-group:last-child { margin-bottom: 0; }
  .tier-group h3 {
    margin: 0 0 0.4rem 0;
    font-size: 1rem;
    color: var(--ink);
    border-bottom: 1px solid #e5e7eb;
    padding-bottom: 0.25rem;
  }
  .kit-list {
    list-style: none;
    padding: 0;
    margin: 0;
  }
  .kit-item {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 0.6rem;
    padding: 0.42rem 0;
    border-bottom: 1px dashed #e5e7eb;
    font-size: 0.92rem;
  }
  .kit-item:last-child { border-bottom: 0; }
  .kit-main { flex: 1 1 auto; }
  .kit-title { font-weight: 700; color: var(--ink); }
  .kit-note {
    font-size: 0.84rem;
    color: var(--muted);
    margin-top: 0.1rem;
  }
  .kit-meta {
    flex: 0 0 auto;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 0.2rem;
  }
  .kit-src {
    font-size: 0.75rem;
    color: var(--muted);
    font-weight: 600;
  }
  .action-bar {
    display: flex;
    gap: 0.6rem;
    flex-wrap: wrap;
    align-items: center;
    background: var(--card-bg);
    border: 2px solid var(--blue);
    border-radius: 8px;
    padding: 0.85rem 1rem;
    margin-bottom: 1rem;
  }
  .btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-height: 42px;
    padding: 0.45rem 0.9rem;
    background: var(--blue);
    color: #ffffff;
    text-decoration: none;
    border: 0;
    border-radius: 6px;
    font-size: 16px;
    font-weight: 700;
    cursor: pointer;
  }
  .btn.secondary { background: #374151; }
  .btn.danger { background: var(--red); }
  .btn.small {
    min-height: 36px;
    font-size: 0.88rem;
    padding: 0.3rem 0.7rem;
  }
  .btn:disabled,
  button:disabled {
    opacity: 0.48;
    cursor: not-allowed;
  }
  .privacy-cue {
    font-size: 0.82rem;
    color: var(--muted);
    flex: 1 1 100%;
    margin-top: 0.1rem;
  }
  .verdict-banner {
    margin-bottom: 0.9rem;
    font-size: 0.96rem;
  }
  .verdict-cliff {
    margin-top: 0.3rem;
    font-weight: 800;
  }
  .action-status {
    font-size: 0.88rem;
    font-weight: 700;
    color: var(--green);
    min-height: 1.2rem;
  }
  .ref-bar {
    display: flex;
    gap: 0.45rem;
    flex-wrap: wrap;
    align-items: center;
    margin-top: 0.75rem;
    padding-top: 0.6rem;
    border-top: 1px solid #e5e7eb;
  }
  .ref-label {
    font-size: 0.83rem;
    font-weight: 700;
    color: var(--muted);
  }
  .hidden { display: none !important; }
  .print-profile-summary {
    display: none;
    border: 2px solid #000000;
    padding: 0.55rem 0.75rem;
    margin-bottom: 0.8rem;
    font-size: 0.9rem;
  }
  footer.site-ftr {
    margin-top: 1.2rem;
    padding: 0.8rem 0;
    border-top: 2px solid var(--border);
    font-size: 0.85rem;
    color: var(--muted);
  }
  @media (max-width: 560px) {
    body { padding: 0.55rem; }
    section.prep-card { padding: 0.8rem; }
    .kit-item { flex-direction: column; }
    .kit-meta { align-items: flex-start; flex-direction: row; flex-wrap: wrap; }
  }
  @media print {
    body {
      background: #ffffff;
      max-width: 100%;
      padding: 0;
      color: #000000;
    }
    .navlinks,
    .baseline-banner,
    .sticky-bar,
    .plan-toolbar,
    #prep-questionnaire,
    .action-bar,
    .ref-bar,
    .prov-pill,
    .kit-src,
    .kit-check,
    button {
      display: none !important;
    }
    .print-profile-summary {
      display: block !important;
    }
    section.prep-card {
      break-inside: avoid;
      border: 1.5px solid #000000;
      box-shadow: none;
      margin-bottom: 0.6rem;
      padding: 0.6rem;
    }
    .callout-danger,
    .callout-warn,
    .callout-ok,
    .callout-info {
      border: 1.5px solid #000000;
      background: #ffffff;
    }
    .kit-title::before {
      content: "[ ] ";
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }
    .kit-item.is-checked .kit-title::before {
      content: "[x] ";
    }
  }
"""


_ENGINE_JS = """(function (root) {
  "use strict";

  var GAL_TO_L = 3.785411784;
  var WATER_LB_PER_GAL = 8.34;
  var KG_TO_LB = 2.20462;
  var VALID_DAYS = [3, 14, 30, 60, 90];
  var ALLOWED_FEEDING = ["breastfed", "formula", "mixed"];
  var ALLOWED_DOG_SIZES = ["small", "medium", "large"];
  var ALLOWED_DWELLINGS = ["house", "apartment"];
  var ALLOWED_HAZARDS = [
    "earthquake",
    "hurricane_flood",
    "wildfire_smoke",
    "extreme_cold",
    "extreme_heat"
  ];
  var ALLOWED_CAPABILITIES = [
    "gas_range",
    "outdoor_stove",
    "wood_stove",
    "portable_battery",
    "solar_battery",
    "generator"
  ];
  var ALLOWED_MEDICAL_NEEDS = [
    "daily_rx_meds",
    "refrigerated_meds",
    "severe_allergies_asthma",
    "powered_medical_device"
  ];
  var DOG_WEIGHT_LB = {
    small: 15,
    medium: 45,
    large: 80
  };

  var CRYPTO_FILTER_TEXT =
    "A rolling boil (1 min; 3 min > 5,000 ft) kills Cryptosporidium directly, whereas plain " +
    "unscented bleach alone does NOT reliably kill Cryptosporidium — when disinfecting with " +
    "bleach instead of boiling, pair with an absolute pore size <= 1 micron OR NSF/ANSI 53 or " +
    "58 filter certified specifically for cyst reduction/removal (a generic NSF 53/58 badge does " +
    "not guarantee cyst protection; cloth prefiltering does NOT remove cysts).";

  var CHEMICAL_WATER_LIMIT_TEXT =
    "Chemical/fuel contamination stop condition: boiling, unscented bleach, and household " +
    "filters address biological pathogens ONLY — they do NOT remove fuel, sewage chemicals, " +
    "pesticides, or heavy metals. If chemical or fuel contamination is suspected, switch to an " +
    "alternate known-safe water source or relocate.";

  var NFPA_58_PROPANE_TEXT =
    "NFPA 58 indoor limit: 5.4 lb aggregate water capacity = maximum TWO (2) 1-lb propane " +
    "cylinders (~2 lb propane total; empty cylinders count; 20-lb BBQ tanks prohibited " +
    "indoors/attached garages; NYC bans indoor propane — check lease/local code).";

  function roundHalfUp(val, decimals) {
    var factor = Math.pow(10, decimals || 0);
    return Math.floor(val * factor + 0.5 + 1e-9) / factor;
  }

  function formatProvenanceLabel(key) {
    var k = String(key || "").trim().toLowerCase();
    if (k === "authority") {
      return "Authority";
    }
    if (k === "arithmetic") {
      return "Arithmetic";
    }
    if (k === "judgment" || k === "estimate") {
      return "Estimate (Judgment)";
    }
    return "Estimate (Judgment)";
  }

  function parseIntRange(raw, fallback, minVal, maxVal, label) {
    if (raw === undefined) {
      return { ok: true, value: fallback };
    }
    if (raw === null || typeof raw === "boolean") {
      return { ok: false, error: label + " must be a whole number." };
    }
    var n;
    if (typeof raw === "number") {
      n = raw;
    } else if (typeof raw === "string") {
      var trimmed = raw.trim();
      if (trimmed === "") {
        return {
          ok: false,
          error: label + " cannot be blank — enter a whole number (" + minVal + "-" + maxVal + ")."
        };
      }
      n = Number(trimmed);
    } else {
      return { ok: false, error: label + " must be a whole number." };
    }
    if (!Number.isFinite(n) || Math.floor(n) !== n) {
      return { ok: false, error: label + " must be a whole number." };
    }
    if (n < minVal || n > maxVal) {
      return {
        ok: false,
        error: label + " must be between " + minVal + " and " + maxVal + "."
      };
    }
    return { ok: true, value: n };
  }

  function parseDuration(raw) {
    if (raw === undefined) {
      return { ok: true, value: 14 };
    }
    var r = parseIntRange(raw, 14, 1, 365, "Duration (days)");
    if (!r.ok) {
      return {
        ok: false,
        error: "Duration (days) must be one of: " + VALID_DAYS.join(", ") + "."
      };
    }
    if (VALID_DAYS.indexOf(r.value) === -1) {
      return {
        ok: false,
        error:
          "Unsupported duration (" + r.value + " days). Allowed durations: " +
          VALID_DAYS.join(", ") + "."
      };
    }
    return { ok: true, value: r.value };
  }

  function parseStrictBool(raw, fallback, label) {
    if (raw === undefined) {
      return { ok: true, value: fallback };
    }
    if (typeof raw !== "boolean") {
      return { ok: false, error: label + " must be a boolean (true or false)." };
    }
    return { ok: true, value: raw };
  }

  function parseStrictEnum(raw, fallback, allowed, label) {
    if (raw === undefined) {
      return { ok: true, value: fallback };
    }
    if (typeof raw !== "string") {
      return {
        ok: false,
        error: label + " must be a string; allowed values: " + allowed.join(", ") + "."
      };
    }
    var norm = raw.trim().toLowerCase();
    if (allowed.indexOf(norm) === -1) {
      return {
        ok: false,
        error:
          "Unsupported " + label + " '" + raw + "'. Allowed values: " + allowed.join(", ") + "."
      };
    }
    return { ok: true, value: norm };
  }

  function parseEnumList(raw, allowed, label) {
    if (raw === undefined) {
      return { ok: true, value: [] };
    }
    if (!Array.isArray(raw)) {
      return {
        ok: false,
        error: label + " must be an array of strings; allowed values: " + allowed.join(", ") + "."
      };
    }
    var seen = Object.create(null);
    for (var i = 0; i < raw.length; i++) {
      if (typeof raw[i] !== "string") {
        return {
          ok: false,
          error: label + " entries must be strings; allowed values: " + allowed.join(", ") + "."
        };
      }
      var norm = raw[i].trim().toLowerCase();
      if (allowed.indexOf(norm) === -1) {
        return {
          ok: false,
          error:
            "Unsupported " + label + " value '" + raw[i] + "'. Allowed values: " +
            allowed.join(", ") + "."
        };
      }
      seen[norm] = true;
    }
    var out = [];
    for (var j = 0; j < allowed.length; j++) {
      if (seen[allowed[j]]) {
        out.push(allowed[j]);
      }
    }
    return { ok: true, value: out };
  }

  function hasItem(list, key) {
    return list.indexOf(key) !== -1;
  }

  function pickKey(obj, keys) {
    if (!obj) {
      return undefined;
    }
    for (var i = 0; i < keys.length; i++) {
      if (obj[keys[i]] !== undefined) {
        return obj[keys[i]];
      }
    }
    return undefined;
  }

  function planHouseholdSupplies(opts) {
    var src = opts || {};

    var rDays = parseDuration(pickKey(src, ["days"]));
    if (!rDays.ok) {
      return rDays;
    }
    var days = rDays.value;

    var rAdults = parseIntRange(pickKey(src, ["adults"]), 2, 0, 20, "Adults");
    if (!rAdults.ok) {
      return rAdults;
    }
    var adults = rAdults.value;

    var rChildren = parseIntRange(pickKey(src, ["children"]), 0, 0, 20, "Children");
    if (!rChildren.ok) {
      return rChildren;
    }
    var children = rChildren.value;

    var rInfants = parseIntRange(pickKey(src, ["infants"]), 0, 0, 10, "Infants");
    if (!rInfants.ok) {
      return rInfants;
    }
    var infants = rInfants.value;

    if (adults + children + infants < 1) {
      return {
        ok: false,
        error: "Enter at least 1 household member (adult or child)."
      };
    }

    if (infants > 0 && adults === 0) {
      return {
        ok: false,
        error:
          "A household with infants requires at least 1 adult caregiver (adults >= 1)."
      };
    }

    var rawPreg = pickKey(src, ["pregnantOrNursing", "pregnant_or_nursing"]);
    var rPreg = parseIntRange(rawPreg, 0, 0, 20, "Pregnant or nursing");
    if (!rPreg.ok) {
      return rPreg;
    }
    var pregnantOrNursing = rPreg.value;
    if (pregnantOrNursing > adults) {
      return {
        ok: false,
        error: "Pregnant or nursing count cannot exceed the number of adults (" + adults + ")."
      };
    }

    var rawFeeding = pickKey(src, ["feeding", "infant_feeding", "infantFeeding"]);
    var feeding;
    if (infants === 0) {
      if (rawFeeding === undefined) {
        feeding = "none";
      } else {
        var rFeedZero = parseStrictEnum(
          rawFeeding,
          "none",
          ["none", "breastfed", "formula", "mixed"],
          "infant_feeding"
        );
        if (!rFeedZero.ok) {
          return rFeedZero;
        }
        feeding = "none";
      }
    } else {
      var rFeed = parseStrictEnum(rawFeeding, "breastfed", ALLOWED_FEEDING, "infant_feeding");
      if (!rFeed.ok) {
        return rFeed;
      }
      feeding = rFeed.value;
    }

    var rDogs = parseIntRange(pickKey(src, ["dogs"]), 0, 0, 10, "Dogs");
    if (!rDogs.ok) {
      return rDogs;
    }
    var dogs = rDogs.value;

    var rDogSize = parseStrictEnum(
      pickKey(src, ["dogSize", "dog_size"]),
      "medium",
      ALLOWED_DOG_SIZES,
      "dog_size"
    );
    if (!rDogSize.ok) {
      return rDogSize;
    }
    var dogSize = rDogSize.value;

    var rCats = parseIntRange(pickKey(src, ["cats"]), 0, 0, 10, "Cats");
    if (!rCats.ok) {
      return rCats;
    }
    var cats = rCats.value;

    var rDwelling = parseStrictEnum(
      pickKey(src, ["dwelling"]),
      "house",
      ALLOWED_DWELLINGS,
      "dwelling"
    );
    if (!rDwelling.ok) {
      return rDwelling;
    }
    var dwelling = rDwelling.value;

    var rWell = parseStrictBool(
      pickKey(src, ["privateWell", "private_well"]),
      false,
      "private_well"
    );
    if (!rWell.ok) {
      return rWell;
    }
    var privateWell = rWell.value;

    var rHazards = parseEnumList(pickKey(src, ["hazards"]), ALLOWED_HAZARDS, "hazards");
    if (!rHazards.ok) {
      return rHazards;
    }
    var hazards = rHazards.value;

    var rCaps = parseEnumList(
      pickKey(src, [
        "grid_down_capabilities",
        "capabilities",
        "offgrid_capabilities",
        "offgridCapabilities"
      ]),
      ALLOWED_CAPABILITIES,
      "grid_down_capabilities"
    );
    if (!rCaps.ok) {
      return rCaps;
    }
    var capabilities = rCaps.value;

    var rMeds = parseEnumList(
      pickKey(src, ["medicalNeeds", "medical_needs"]),
      ALLOWED_MEDICAL_NEEDS,
      "medical_needs"
    );
    if (!rMeds.ok) {
      return rMeds;
    }
    var medicalNeeds = rMeds.value;

    function hasHazard(k) {
      return hasItem(hazards, k);
    }
    function hasCap(k) {
      return hasItem(capabilities, k);
    }
    function hasMed(k) {
      return hasItem(medicalNeeds, k);
    }

    var hasSafeBackupPower =
      hasCap("portable_battery") ||
      hasCap("solar_battery") ||
      (hasCap("generator") && dwelling === "house");
    var hasSafeIndoorHeat = hasCap("wood_stove") && dwelling === "house";
    var isHeatVulnerable =
      infants > 0 ||
      pregnantOrNursing > 0 ||
      hasMed("refrigerated_meds") ||
      hasMed("powered_medical_device");

    /* ---- Water Math (Exact Locked Parity, ROUND_HALF_UP) ---- */
    var eaters = adults + children;
    var baseGal = eaters * 1.0;
    var heatGal = hasHazard("extreme_heat") ? eaters * 0.5 : 0.0;
    var pregGal = pregnantOrNursing * 0.25;
    var formulaGal =
      (infants > 0 && (feeding === "formula" || feeding === "mixed"))
        ? infants * 0.35
        : 0.0;
    var petLbs = (dogs * DOG_WEIGHT_LB[dogSize]) + (cats * 10);
    var petGal = petLbs / 128.0;

    var dailyWaterGal = roundHalfUp(baseGal + heatGal + pregGal + formulaGal + petGal, 2);
    var dailyWaterLiters = roundHalfUp(dailyWaterGal * GAL_TO_L, 1);
    var stage1_3dGal = roundHalfUp(dailyWaterGal * 3, 1);
    var stage1_3dWeightLb = roundHalfUp(stage1_3dGal * WATER_LB_PER_GAL, 1);
    var storedDays = Math.min(days, 14);
    var storedWaterGal = roundHalfUp(dailyWaterGal * storedDays, 1);
    var storedWaterLiters = roundHalfUp(storedWaterGal * GAL_TO_L, 1);
    var storedWaterWeightLb = roundHalfUp(storedWaterGal * WATER_LB_PER_GAL, 1);
    var needsWaterReplenishment = days > 14;
    var sustainedDailyLiters = roundHalfUp(
      (eaters * 15.0) +
      (pregnantOrNursing * 1.0) +
      (formulaGal * GAL_TO_L) +
      (petGal * GAL_TO_L),
      1
    );
    var sustainedDailyGal = roundHalfUp(sustainedDailyLiters / GAL_TO_L, 1);
    var sustainedDailyWeightLb = roundHalfUp(sustainedDailyLiters * KG_TO_LB, 1);

    /* ---- Food & Cooking Math (Complete 2,125-kcal UNHCR/WFP Table 2 Basket) ---- */
    var dailyKcal = (adults * 2100) + (children * 1500) + (pregnantOrNursing * 400);
    var hasSafeOffgridCooking =
      hasCap("gas_range") ||
      (dwelling === "house" && (hasCap("wood_stove") || hasCap("outdoor_stove")));
    var noCookDays = hasSafeOffgridCooking ? Math.min(days, 3) : Math.min(days, 14);
    var stapleDays = hasSafeOffgridCooking ? Math.max(0, days - noCookDays) : 0;
    var uncoveredCookingDays = hasSafeOffgridCooking ? 0 : Math.max(0, days - noCookDays);
    var kcalEquiv = dailyKcal / 2100.0;
    var noCookWeightLb = noCookDays > 0 ? roundHalfUp(noCookDays * kcalEquiv * 2.0, 1) : 0;
    var grainsKg = stapleDays > 0 ? roundHalfUp(stapleDays * kcalEquiv * 0.400, 1) : 0;
    var pulsesKg = stapleDays > 0 ? roundHalfUp(stapleDays * kcalEquiv * 0.060, 1) : 0;
    var blendedFoodKg = stapleDays > 0 ? roundHalfUp(stapleDays * kcalEquiv * 0.050, 1) : 0;
    var oilKg = stapleDays > 0 ? roundHalfUp(stapleDays * kcalEquiv * 0.025, 1) : 0;
    var sugarKg = stapleDays > 0 ? roundHalfUp(stapleDays * kcalEquiv * 0.015, 1) : 0;
    var saltG = stapleDays > 0 ? roundHalfUp(stapleDays * kcalEquiv * 0.005 * 1000, 0) : 0;
    var totalStaplesLb =
      stapleDays > 0 ? roundHalfUp(stapleDays * kcalEquiv * 0.555 * KG_TO_LB, 1) : 0;

    var tourniquetCount = eaters >= 4 ? 2 : 1;
    var n95Count = adults * 3;

    /* ---- Conflicts, Shortfalls & Hard Safety Rules ---- */
    var conflicts = [];

    if (dwelling === "apartment" && hasCap("generator")) {
      conflicts.push({
        code: "apartment_generator",
        severity: "danger",
        critical: true,
        provenance: "authority",
        source: "CPSC / CDC / FEMA",
        title: "CONFLICT: Fuel Generator in Apartment / High-Rise",
        detail:
          "NEVER run a fuel generator indoors, in a hallway, or on an apartment balcony — " +
          "carbon monoxide (CO) kills in minutes. Generators require >= 20 ft (6 m) of open " +
          "outdoor clearance from doors, windows, and vents. Use a silent LiFePO4 battery " +
          "station indoors or plan early relocation."
      });
    }

    if (dwelling === "apartment" && hasCap("wood_stove")) {
      conflicts.push({
        code: "apartment_wood_stove",
        severity: "danger",
        critical: true,
        provenance: "authority",
        source: "NFPA / CDC / Local Fire Code",
        title: "CONFLICT: Wood Stove in Apartment / High-Rise",
        detail:
          "Wood stoves are NOT counted as verified safe off-grid cooking or heating in " +
          "apartments/high-rises without a permitted, professionally inspected chimney/flue, " +
          "lease & fire-code approval, and battery-powered CO alarms." +
          (!hasSafeOffgridCooking
            ? " Food plan defaults to no-cook until a verified safe cooking method is confirmed."
            : " Rely on your verified indoor gas range with ventilation and CO alarm instead.")
      });
    }

    if (dwelling === "apartment" && hasCap("outdoor_stove")) {
      conflicts.push({
        code: "apartment_outdoor_stove",
        severity: "danger",
        critical: true,
        provenance: "authority",
        source: "CDC / NFPA / FEMA",
        title: "CONFLICT: Outdoor Camp Stove / Grill in Apartment / High-Rise",
        detail:
          "NEVER use camp stoves or grills indoors or on ANY balcony — open or enclosed — " +
          "due to lethal carbon monoxide (CO) and fire hazards (widely prohibited by fire " +
          "codes and leases). Outdoor stove is NOT counted as verified safe off-grid cooking " +
          "for apartments" +
          (!hasSafeOffgridCooking
            ? " — food plan defaults to no-cook until a safe outdoor setup is verified or you relocate."
            : " — rely on your verified indoor gas range with ventilation and CO alarm instead.")
      });
    }

    if (privateWell && hasHazard("hurricane_flood")) {
      conflicts.push({
        code: "flooded_well",
        severity: "danger",
        critical: true,
        provenance: "authority",
        source: "EPA / CDC",
        title: "CRITICAL STOP CONDITION: Flooded Private Well",
        detail:
          "DO NOT DRINK from a flooded private well — keep it out of service until inspected, " +
          "shock-chlorinated, and lab-tested safe (EPA). Boiling, bleach, and household " +
          "filters do NOT remove fuel, sewage chemicals, or heavy metals from floodwater. " +
          "Use sealed stored water only or relocate."
      });
    }

    if (privateWell) {
      conflicts.push({
        code: "private_well",
        severity: "danger",
        critical: false,
        provenance: "authority",
        source: "EPA / FEMA",
        title: "HOUR-0 WATER LOSS: Private Well (Electric Pump)",
        detail:
          "Electric private wells stop delivering water at Hour 0 of a blackout unless " +
          "powered by verified pump-rated backup: a 120V portable battery CANNOT start a " +
          "240V deep well pump, and even a fuel generator requires verified 240V split-phase " +
          "/ starting-surge capacity and a proper transfer switch/interlock. Keep your full " +
          storedDays + "-day stored water reserve (" + storedWaterGal + " gal / " +
          storedWaterWeightLb + " lb) pre-filled before storms."
      });
    }

    if (hasMed("powered_medical_device")) {
      if (!hasSafeBackupPower) {
        conflicts.push({
          code: "powered_medical_device",
          severity: "danger",
          critical: true,
          provenance: "authority",
          source: "FDA / FEMA / Ready.gov",
          title: "CRITICAL HOUR-0 SHORTFALL: Powered Medical Device With Zero Safe Backup Power",
          detail:
            "No safe off-grid backup power is selected for your powered medical device " +
            "(CPAP / O2 concentrator / mobility). Grid loss creates an Hour 0 (immediate) " +
            "failure cliff — enroll NOW in your electric utility's Medical Baseline / " +
            "Life-Support program, arrange manufacturer-compatible backup power sized via " +
            "/emergency/calc#power (measured Wh/day + starting surge W), or plan immediate " +
            "relocation before outages."
        });
      } else {
        conflicts.push({
          code: "powered_medical_device",
          severity: "danger",
          critical: false,
          provenance: "authority",
          source: "FDA / FEMA / Ready.gov",
          title: "POWERED MEDICAL DEVICE (CPAP / O2 / Mobility): Sizing & Relocation Trigger",
          detail:
            "Verify manufacturer-compatible backup power and measure exact Wh/day plus " +
            "starting surge W via /emergency/calc#power (check your device manual for " +
            "low-draw settings such as disabling CPAP heated humidifiers). Enroll NOW in " +
            "your electric utility's Medical Baseline / Life-Support program and set a firm " +
            "early relocation trigger before battery or fuel reserves run low."
        });
      }
    }

    if (hasMed("refrigerated_meds")) {
      var coldChainUrgent = days > 28 || hasHazard("extreme_heat");
      conflicts.push({
        code: "refrigerated_meds",
        severity: coldChainUrgent ? "danger" : "warn",
        critical: coldChainUrgent,
        provenance: "authority",
        source: "FDA",
        title: coldChainUrgent
          ? "COLD-CHAIN DEADLINE: Refrigerated Meds (Insulin / Biologics) > 28 Days or Extreme Heat"
          : "COLD-CHAIN RULE: Refrigerated Medications (Insulin & Other Meds)",
        detail:
          "Insulin (FDA): most opened/unrefrigerated vials and cartridges remain usable up to " +
          "28 days at 59-86\u00b0F (15-30\u00b0C), insulin pump reservoirs expire within 48 hours, " +
          "and prefilled pens vary by brand (check label; NEVER freeze). Other refrigerated " +
          "medications (biologics, eye drops, vaccines, liquid antibiotics) have stricter " +
          "limits — verify exact manufacturer/pharmacist room-temp excursion windows. " +
          "Passive coolers with ice/gel packs typically last ~24-48 hours without powered " +
          "refreezing. " +
          (coldChainUrgent
            ? "Your plan triggers a cold-chain deadline (duration > 28 days or Extreme Heat " +
              "above 86\u00b0F) — arrange active powered refrigeration or an early relocation plan."
            : "Store with an insulated medical cooler, gel packs, and an internal thermometer.")
      });
    }

    if (hasHazard("wildfire_smoke") && hasHazard("extreme_heat")) {
      conflicts.push({
        code: "smoke_and_heat",
        severity: "danger",
        critical: true,
        provenance: "authority",
        source: "EPA / CDC",
        title: "CRITICAL COMBINED HAZARD: Wildfire Smoke + Extreme Heat",
        detail:
          "Sealing windows and doors to keep wildfire smoke out traps dangerous indoor heat " +
          "when AC is offline. Without powered cooling plus HEPA filtration, plan early " +
          "relocation to a filtered, air-conditioned clean-air/cooling shelter."
      });
    }

    if (hasHazard("wildfire_smoke") && !hasSafeBackupPower) {
      conflicts.push({
        code: "smoke_no_power",
        severity: "danger",
        critical: true,
        provenance: "authority",
        source: "EPA / CDC",
        title: "CRITICAL SHORTFALL: Wildfire Smoke With Zero Safe Backup Power",
        detail:
          "HEPA purifiers and MERV-13 box-fan clean rooms CANNOT run without electricity. " +
          "With no safe backup power configured, you cannot sustain filtered indoor air " +
          "during a grid-down smoke event — add safe indoor battery backup or relocate early."
      });
    }

    if (hasHazard("extreme_cold") && !hasSafeIndoorHeat) {
      conflicts.push({
        code: "cold_no_safe_heat",
        severity: "danger",
        critical: true,
        provenance: "authority",
        source: "CDC / FEMA",
        title: "CRITICAL SHORTFALL: Extreme Cold With No Verified Safe Indoor Heat",
        detail:
          "No verified safe off-grid indoor heat source is configured (NEVER heat indoors " +
          "with gas ovens, camp stoves, or grills). Set an indoor relocation trigger at " +
          "55\u00b0F (13\u00b0C) — or 65\u00b0F (18\u00b0C) with infants, elderly, or vulnerable " +
          "household members. Pipes and stored water freeze below 32\u00b0F (0\u00b0C): know " +
          "your water shutoff/drain procedure and keep stored water insulated indoors."
      });
    }

    if (hasHazard("extreme_heat") && isHeatVulnerable) {
      conflicts.push({
        code: "heat_vulnerable_relocation",
        severity: "danger",
        critical: true,
        provenance: "authority",
        source: "CDC / FEMA",
        title: "CRITICAL HEAT RELOCATION TRIGGER: Vulnerable Household Member(s)",
        detail:
          "Households with infants, pregnant/nursing adults, refrigerated medications, or " +
          "powered medical devices face rapid heat-illness and medical failure during " +
          "grid-down extreme heat. Pre-identify an air-conditioned cooling center or backup " +
          "host and relocate early before indoor heat becomes unsafe."
      });
    }

    if (infants > 0) {
      var extraFormulaDays = Math.max(0, storedDays - 3);
      var extFormulaLow = extraFormulaDays * 24 * infants;
      var extFormulaHigh = extraFormulaDays * 32 * infants;
      var infantFormulaDetail = (feeding === "formula" || feeding === "mixed")
        ? "Days 1-3: stock sterile Ready-to-feed liquid formula (~" + (72 * infants) + "-" +
          (96 * infants) + " fl oz total; ~24-32 fl oz/day reference per infant — confirm " +
          "against actual intake; 0 mixing water needed). " +
          (days > 3
            ? "Days 4-" + storedDays + ": ~" + extFormulaLow + "-" + extFormulaHigh +
              " fl oz equivalent (~24-32 fl oz/day x " + extraFormulaDays +
              " days); Ready-to-feed remains preferred. "
            : "") +
          "CDC Cronobacter & discard rule (all durations): if mixing powdered formula for " +
          "infants < 2 months, premature, or immunocompromised, mix with boiled water " +
          ">= 70\u00b0C (158\u00b0F) then cool safely; discard prepared/opened formula after " +
          "2 hours unrefrigerated or 1 hour once feeding starts. "
        : "Support breastfeeding parent with extra hydration & calories; keep backup sterile " +
          "Ready-to-feed formula on hand. ";
      conflicts.push({
        code: "infant_safety",
        severity: "danger",
        critical: false,
        provenance: "authority",
        source: "CDC / AAP / FDA",
        title: "INFANT FEEDING, HYDRATION & SIDS-SAFE SLEEP (< 12 Months)",
        detail:
          infantFormulaDetail +
          "NEVER dilute formula to stretch supply. NEVER give honey to infants under 12 " +
          "months (botulism risk). NEVER give plain water to infants under 6 months. " +
          "SIDS-safe sleep: NEVER place an infant < 12 mo in a sleeping bag — use a wearable " +
          "infant sleep sack on a firm, flat, bare sleep surface."
      });

      if ((feeding === "formula" || feeding === "mixed") && days > 14) {
        conflicts.push({
          code: "infant_formula_day14",
          severity: "danger",
          critical: true,
          provenance: "authority",
          source: "CDC / AAP / WIC",
          title: "CRITICAL DAY-14 SHORTFALL: Infant Formula & Safe Feeding Beyond Day 14",
          detail:
            "Infant formula & safe feeding coverage ends at Day 14 (Days 15-" + days +
            " uncovered). Pre-arrange verified pediatric/WIC formula resupply or early " +
            "relocation before Day 14 — NEVER dilute formula."
        });
      }
    }

    if (uncoveredCookingDays > 0) {
      conflicts.push({
        code: "uncovered_cooking_days",
        severity: "danger",
        critical: true,
        provenance: "arithmetic",
        source: "FEMA / Sphere",
        title:
          "CRITICAL COOKING SHORTFALL: " + uncoveredCookingDays + " Days Without Safe Off-Grid Cooking",
        detail:
          "No verified safe grid-down cooking capability is selected for your dwelling, so dry " +
          "staples (rice, dried beans) are set to 0 and no-cook food is capped at " +
          noCookDays + " days. For days " + (noCookDays + 1) + "\u2013" + days +
          ", verify a dwelling-safe off-grid cooking option, expand ready-to-eat supply, or relocate."
      });
    }

    if (dwelling === "house" && hasCap("outdoor_stove") && hasHazard("wildfire_smoke")) {
      conflicts.push({
        code: "smoke_blocks_outdoor_cooking",
        severity: "warn",
        critical: false,
        provenance: "authority",
        source: "EPA / CDC",
        title: "COOKING WARNING: Wildfire Smoke May Block Outdoor Stove Use",
        detail:
          "Heavy wildfire smoke (hazardous AQI) may make stepping outside to cook on an " +
          "outdoor camp stove or grill unsafe — NEVER bring outdoor stoves inside. Keep " +
          "extra ready-to-eat no-cook food as a smoke-day buffer."
      });
    }

    if (hasCap("gas_range") && hasHazard("earthquake")) {
      conflicts.push({
        code: "earthquake_gas_range",
        severity: "warn",
        critical: false,
        provenance: "authority",
        source: "FEMA / USGS",
        title: "COOKING WARNING: Earthquake Can Rupture Gas Lines",
        detail:
          "Earthquakes can rupture natural-gas piping or trip seismic shutoff valves, " +
          "disabling a gas range. Keep a non-sparking gas shutoff wrench (shut off ONLY if " +
          "you smell gas or see/hear a leak) and stock extra ready-to-eat no-cook backup."
      });
    }

    if (needsWaterReplenishment) {
      conflicts.push({
        code: "water_replenishment",
        severity: "warn",
        critical: false,
        provenance: "authority",
        source: "FEMA / WHO / Sphere",
        title: "WATER REPLENISHMENT REQUIRED AFTER DAY 14",
        detail:
          "Stored water is capped at 14 days (" + storedWaterGal + " gal / " +
          storedWaterWeightLb + " lb) due to storage weight and space. Beyond Day 14, plan " +
          "local sourcing + boiling (1 min rolling boil; 3 min > 5,000 ft), EPA unscented " +
          "bleach, and cyst-rated filtration to meet Sphere sustained throughput (" +
          sustainedDailyLiters + " L/day / " + sustainedDailyGal + " gal/day, ~" +
          sustainedDailyWeightLb + " lb/day). " + CRYPTO_FILTER_TEXT + " " +
          CHEMICAL_WATER_LIMIT_TEXT
      });
    }

    if (hasHazard("wildfire_smoke")) {
      conflicts.push({
        code: "wildfire_smoke",
        severity: "warn",
        critical: false,
        provenance: "authority",
        source: "EPA / CDC / NIOSH",
        title: "WILDFIRE SMOKE: Adult-Only N95 (" + n95Count + "x) & EPA Clean Room",
        detail:
          (adults > 0
            ? "Stock " + n95Count + "x NIOSH-approved N95/P100 masks (" + adults +
              " adult(s) x 3) for ADULTS ONLY — "
            : "0x adult N95 masks (adults = 0) — ") +
          "NEVER rely on N95 respirators for young children (no NIOSH-certified N95 exists " +
          "for young children; they do not seal). Create an EPA clean room with a HEPA " +
          "purifier or MERV-13 filter on a UL/ETL-listed 2012+ box fan, and set a relocation " +
          "trigger if indoor air or heat becomes unsafe."
      });
    }

    if (hasMed("daily_rx_meds")) {
      conflicts.push({
        code: "daily_rx_meds",
        severity: "warn",
        critical: false,
        provenance: "authority",
        source: "Red Cross / FEMA",
        title: "DAILY PRESCRIPTIONS: Red Cross >= 7-Day Baseline",
        detail:
          "Keep at least a 7-day supply of daily prescriptions plus a printed med list. " +
          (days >= 14
            ? "For a " + days + "-day horizon, ask your prescriber or pharmacist about " +
              "emergency refill rules — NEVER guess, self-ration, or invent a 90-day stockpile."
            : "Check expiration dates and store prescriptions in a grab-ready pouch.")
      });
    }

    if (hasMed("severe_allergies_asthma")) {
      conflicts.push({
        code: "severe_allergies_asthma",
        severity: "warn",
        critical: false,
        provenance: "authority",
        source: "Red Cross / CDC",
        title: "SEVERE ALLERGIES / ASTHMA: Redundant Rescue Meds",
        detail:
          "Maintain two unexpired epinephrine auto-injectors (protect from freezing and " +
          "extreme heat) plus rescue inhalers and a spacer if needed."
      });
    }

    /* ---- Structured Water Notes & Food Warnings ---- */
    var waterNotes = [
      {
        code: "chemical_water_limit",
        severity: "danger",
        provenance: "authority",
        source: "EPA / CDC",
        title: "Chemical / Fuel Contamination Stop Condition",
        detail: CHEMICAL_WATER_LIMIT_TEXT
      },
      {
        code: "crypto_filter_spec",
        severity: "info",
        provenance: "authority",
        source: "CDC / EPA",
        title: "Cryptosporidium Filtration Standard",
        detail: CRYPTO_FILTER_TEXT
      }
    ];
    if (privateWell && hasHazard("hurricane_flood")) {
      waterNotes.unshift({
        code: "flooded_well_stop",
        severity: "danger",
        provenance: "authority",
        source: "EPA",
        title: "Flooded Private Well Stop Condition",
        detail:
          "DO NOT DRINK from a flooded private well — keep it out of service until inspected, " +
          "shock-chlorinated, and lab-tested safe (EPA)."
      });
    }
    if (dwelling === "apartment" && storedWaterWeightLb > 120.0) {
      waterNotes.push({
        code: "apartment_water_weight",
        severity: "warn",
        provenance: "arithmetic",
        source: "USFA (8.34 lb/gal) / FEMA",
        title: "Apartment Water Weight & Space Reality (" + storedWaterWeightLb + " lb)",
        detail:
          "Full " + storedDays + "-day stored water weighs " + storedWaterWeightLb + " lb (" +
          storedWaterGal + " gal / " + storedWaterLiters + " L). Space-limited apartments " +
          "may stage 3 days of ready water (" + stage1_3dGal + " gal / " + stage1_3dWeightLb +
          " lb) plus a pre-identified potable refill point or early relocation plan."
      });
    }
    if (
      needsWaterReplenishment &&
      (sustainedDailyWeightLb > 60.0 || hasMed("powered_medical_device"))
    ) {
      waterNotes.push({
        code: "heavy_water_haul",
        severity: "warn",
        provenance: "arithmetic",
        source: "WHO / Sphere & USFA",
        title: "Heavy Daily Water Haul (" + sustainedDailyWeightLb + " lb/day)",
        detail:
          "Sustained post-Day-14 Sphere water requires " + sustainedDailyGal + " gal/day (" +
          sustainedDailyLiters + " L/day = ~" + sustainedDailyWeightLb + " lb/day). " +
          (hasMed("powered_medical_device")
            ? "Hauling bulk water while managing a powered medical device is a major physical " +
              "strain — plan wheeled haul carts, local assistance, or early relocation."
            : "Hauling > 60 lb/day is physically demanding over a multi-week outage — plan " +
              "wheeled haul carts, a nearby refill source, or early relocation.")
      });
    }

    var foodWarnings = [
      {
        code: "nfpa_58_propane",
        severity: "info",
        provenance: "authority",
        source: "NFPA 58 / FEMA",
        title: "Cooking Water, Fuel & NFPA 58 Propane Limit",
        detail:
          "Dry grains and legumes require extra cooking water (inside Sphere's 3-6 " +
          "L/person/day allowance) and vented fuel; prefer fast-cooking parboiled rice, " +
          "rolled oats, split red lentils, or canned beans. Always keep a manual can opener " +
          "and NEVER use camp stoves, charcoal, or propane grills indoors or on ANY balcony. " +
          NFPA_58_PROPANE_TEXT
      }
    ];
    if (hasMed("severe_allergies_asthma")) {
      foodWarnings.push({
        code: "food_allergen_check",
        severity: "warn",
        provenance: "authority",
        source: "Red Cross / CDC",
        title: "Allergen Check on No-Cook & Blended Foods",
        detail:
          "Verify every no-cook and fortified-blended food package against household food " +
          "allergies (substitute sunflower/seed butter if nut-allergic)."
      });
    }

    /* ---- Viability Verdict Banner (Unified Tier & Chronological Earliest Cliff) ---- */
    var isHeavyApartmentWater = dwelling === "apartment" && storedWaterWeightLb > 120.0;
    var criticalConflicts = [];
    for (var cc = 0; cc < conflicts.length; cc++) {
      if (conflicts[cc].critical) {
        criticalConflicts.push(conflicts[cc]);
      }
    }
    var hasOperationalWarning =
      privateWell ||
      (hasMed("powered_medical_device") && hasSafeBackupPower) ||
      (hasMed("refrigerated_meds") && !(days > 28 || hasHazard("extreme_heat"))) ||
      (dwelling === "house" && hasCap("outdoor_stove") && hasHazard("wildfire_smoke")) ||
      (hasCap("gas_range") && hasHazard("earthquake")) ||
      (hasMed("daily_rx_meds") && days >= 14) ||
      isHeavyApartmentWater ||
      needsWaterReplenishment ||
      ((hasCap("solar_battery") || hasCap("portable_battery")) && hasHazard("extreme_cold"));

    var earliestCliff = null;
    if (criticalConflicts.length > 0) {
      if (
        dwelling === "apartment" &&
        (hasCap("generator") || hasCap("outdoor_stove") || hasCap("wood_stove"))
      ) {
        earliestCliff = "Hour 0 (Immediate — Unsafe Fuel Equipment Selected for Apartment)";
      } else if (privateWell && hasHazard("hurricane_flood")) {
        earliestCliff = "Hour 0 (Immediate — Flooded Private Well Stop Condition)";
      } else if (hasMed("powered_medical_device") && !hasSafeBackupPower) {
        earliestCliff = "Hour 0 (Immediate — Powered Medical Device, Zero Safe Backup Power)";
      } else if (hasHazard("wildfire_smoke") && !hasSafeBackupPower) {
        earliestCliff = "Hour 0 (Immediate — Wildfire Smoke With Zero Safe Backup Power)";
      } else if (hasHazard("wildfire_smoke") && hasHazard("extreme_heat")) {
        earliestCliff = "Hour 0 (Immediate — Wildfire Smoke + Extreme Heat Combined Hazard)";
      } else if (hasHazard("extreme_heat") && isHeatVulnerable) {
        earliestCliff = "Hour 0 (Immediate — Extreme Heat With Vulnerable Household Member)";
      } else if (hasHazard("extreme_cold") && !hasSafeIndoorHeat) {
        earliestCliff = "Hours 6-24 (Extreme Cold Without Verified Safe Indoor Heat)";
      } else if (hasMed("refrigerated_meds") && (days > 28 || hasHazard("extreme_heat"))) {
        earliestCliff = "24-48 h (Passive Cooler) / Day 28 (Room-Temp Insulin Vial Limit)";
      } else if (infants > 0 && (feeding === "formula" || feeding === "mixed") && days > 14) {
        earliestCliff = "Day 14 (Infant Formula & Safe Feeding Cliff)";
      } else if (uncoveredCookingDays > 0) {
        earliestCliff = "Day 14 (No Safe Off-Grid Cooking Ceiling)";
      }
    } else if (hasOperationalWarning) {
      if (privateWell) {
        earliestCliff = "Hour 0 (Power Loss — Private Well Pump)";
      } else if (hasCap("gas_range") && hasHazard("earthquake")) {
        earliestCliff = "Hour 0 (Earthquake Gas Line Shutoff Risk)";
      } else if (hasMed("powered_medical_device")) {
        earliestCliff = "Hours to Days (Powered Medical Device Backup Power Limit)";
      } else if ((hasCap("solar_battery") || hasCap("portable_battery")) && hasHazard("extreme_cold")) {
        earliestCliff = "Freezing Temps <= 0\u00b0C / 32\u00b0F (LiFePO4 Solar Charging Lockout)";
      } else if (hasMed("refrigerated_meds")) {
        earliestCliff = "24-48 h (Ice Packs) / Day 28 (Insulin 59-86\u00b0F)";
      } else if (dwelling === "house" && hasCap("outdoor_stove") && hasHazard("wildfire_smoke")) {
        earliestCliff = "During Hazardous AQI Smoke (Outdoor Stove Blocked)";
      } else if (isHeavyApartmentWater) {
        earliestCliff = "Day " + storedDays + " (or Day 3 if Space-Limited Apartment)";
      } else if (hasMed("daily_rx_meds") && days >= 14) {
        earliestCliff = "Day 7-14 (Prescription Supply Refill Cliff)";
      } else if (needsWaterReplenishment) {
        earliestCliff = "Day 14 (Stored Water Cap — Sustained Refill Required)";
      }
    }

    var verdict;
    if (criticalConflicts.length > 0) {
      var critNames = [];
      for (var cn = 0; cn < criticalConflicts.length; cn++) {
        critNames.push(criticalConflicts[cn].title);
      }
      verdict = {
        viabilityTier: "not_viable",
        level: "critical",
        relocationRecommended: true,
        earliestCliff: earliestCliff,
        criticalCount: criticalConflicts.length,
        summary:
          "EARLY RELOCATION OR MITIGATION REQUIRED (" + criticalConflicts.length +
          " critical shortfall" + (criticalConflicts.length > 1 ? "s" : "") +
          "): " + critNames.join("; ") + "."
      };
    } else if (hasOperationalWarning) {
      verdict = {
        viabilityTier: "verify_and_resupply",
        level: "caution",
        relocationRecommended: false,
        earliestCliff: earliestCliff,
        criticalCount: 0,
        summary:
          "CAUTION — VERIFY DEPENDENCIES & RESUPPLY (" + days + " DAYS): No blocking safety " +
          "conflicts, but operational dependencies or resupply limits require advance setup " +
          "and verification before an outage."
      };
    } else {
      verdict = {
        viabilityTier: "viable",
        level: "viable",
        relocationRecommended: false,
        earliestCliff: null,
        criticalCount: 0,
        summary:
          "VIABLE SHELTER-IN-PLACE BASELINE: No blocking dwelling, hazard, or medical " +
          "conflicts detected for your " + days + "-day horizon."
      };
    }

    /* ---- What Runs Out First Timeline (Scoped Strictly to Selected Horizon) ---- */
    var runsOutFirst = [];
    if (privateWell && hasHazard("hurricane_flood")) {
      runsOutFirst.push({
        when: "Hour 0 (Flood Stop)",
        severity: "danger",
        item:
          "Flooded private well — DO NOT DRINK until inspected, shock-chlorinated, and " +
          "lab-tested safe (EPA)."
      });
    } else if (privateWell) {
      runsOutFirst.push({
        when: "Hour 0 (Power Loss)",
        severity: "danger",
        item: "Private well pump stops — only pre-filled containers & water heater remain."
      });
    }
    if (hasMed("powered_medical_device")) {
      runsOutFirst.push({
        when: hasSafeBackupPower ? "Hours 0\u201324" : "Hour 0 (Immediate)",
        severity: "danger",
        item: hasSafeBackupPower
          ? "Powered medical device (CPAP/O2/mobility) relies solely on verified backup power."
          : "Powered medical device has ZERO safe backup power — relocate immediately."
      });
    }
    if (hasHazard("wildfire_smoke") && (!hasSafeBackupPower || hasHazard("extreme_heat"))) {
      runsOutFirst.push({
        when: "Hour 0 (Smoke Event)",
        severity: "danger",
        item: hasHazard("extreme_heat")
          ? "Smoke + Extreme Heat: sealing windows traps unsafe indoor heat without powered AC."
          : "Zero backup power: HEPA/MERV-13 clean-room fans cannot operate — relocate early."
      });
    }
    if (hasHazard("extreme_cold") && !hasSafeIndoorHeat) {
      runsOutFirst.push({
        when: "Hours 6\u201324 (Cold Drop)",
        severity: "danger",
        item:
          "No verified safe indoor heat — relocate at 55\u00b0F (13\u00b0C) or 65\u00b0F with " +
          "infants/elderly; protect pipes & stored water below 32\u00b0F (0\u00b0C)."
      });
    }
    if (hasMed("refrigerated_meds")) {
      runsOutFirst.push({
        when: "Hours 24\u201348",
        severity: days > 28 || hasHazard("extreme_heat") ? "danger" : "warn",
        item:
          "Passive ice/gel-pack cooler expires (~24-48h) and insulin pump reservoirs expire " +
          "(48h); check non-insulin med excursion limits with pharmacist."
      });
    }
    runsOutFirst.push({
      when: "Day 3",
      severity: "warn",
      item:
        "Stage 1 grab-and-go water (" + stage1_3dGal + " gal / " + stage1_3dWeightLb +
        " lb) and 3-day immediate ready-to-eat food bridge."
    });
    if (hasMed("daily_rx_meds") && days >= 7) {
      runsOutFirst.push({
        when: "Day 7",
        severity: "warn",
        item: "Red Cross minimum 7-day daily Rx baseline — coordinate longer refills with pharmacist."
      });
    }
    if (days >= 14) {
      var day14Parts = [
        "Stored water cap (" + storedWaterGal + " gal / " + storedWaterWeightLb + " lb)"
      ];
      if (!hasSafeOffgridCooking) {
        day14Parts.push("no-cook food ceiling (" + noCookDays + "d)");
      }
      if (infants > 0 && (feeding === "formula" || feeding === "mixed") && days > 14) {
        day14Parts.push("infant formula & sterile water cliff");
      }
      runsOutFirst.push({
        when: "Day 14",
        severity:
          needsWaterReplenishment || uncoveredCookingDays > 0 ||
          (infants > 0 && (feeding === "formula" || feeding === "mixed") && days > 14)
            ? "danger"
            : "warn",
        item:
          day14Parts.join(" + ") +
          (needsWaterReplenishment
            ? " — transition to treated local water source or relocate."
            : " — end of 14-day stored reserve.")
      });
    }
    if (hasMed("refrigerated_meds") && days > 28) {
      runsOutFirst.push({
        when: "Day 28",
        severity: "danger",
        item:
          "FDA 28-day room-temp limit (59-86\u00b0F) for opened insulin vials/cartridges " +
          "exceeded — active powered refrigeration or relocation required."
      });
    }

    /* ---- Staged Action Roadmap (Active Stages Only; Incremental Stage 2) ---- */
    var stage1FoodDays = Math.min(days, 3);
    var stage1FoodLb = roundHalfUp(stage1FoodDays * kcalEquiv * 2.0, 1);
    var stage1Bullets = [
      "Water (Days 1\u20133): " + stage1_3dGal + " gal (" + stage1_3dWeightLb +
        " lb) stored and ready immediately [Arithmetic / FEMA].",
      "Food (Days 1\u2013" + stage1FoodDays + "): no-cook ready-to-eat meals (~" + stage1FoodLb +
        " lb est.) + manual can opener [Estimate (Judgment)].",
      "Trauma & Core Kit: " + tourniquetCount + "x CoTCCC tourniquet (CAT Gen 7 / SOFTT-W), " +
        "Red Cross family first-aid kit, NOAA radio, headlamps, power banks, waterless " +
        "two-bucket sanitation basics [Authority]."
    ];
    if (privateWell && hasHazard("hurricane_flood")) {
      stage1Bullets.push(
        "Flooded Well Stop Rule: DO NOT DRINK from a flooded private well until EPA-compliant " +
        "inspection, shock-chlorination, and lab testing pass [Authority]."
      );
    } else if (privateWell) {
      stage1Bullets.push(
        "Private Well: Pre-fill Stage 1 containers before severe weather — electric well " +
        "pumps fail at Hour 0 without verified 240V pump-rated power [Authority]."
      );
    }
    if (infants > 0) {
      stage1Bullets.push(
        "Infants (< 12 mo): " +
        ((feeding === "formula" || feeding === "mixed")
          ? "Sterile ready-to-feed liquid formula (~24-32 fl oz/day reference — confirm " +
            "against actual intake), "
          : "Nursing support + backup sterile ready-to-feed formula, ") +
        "diapers (~8-10/day), wipes, wearable infant sleep sack (NO sleeping bags); " +
        "NO honey < 12 mo, NO plain water < 6 mo [Authority]."
      );
    }

    var stages = [
      {
        id: "stage1",
        title: "Stage 1: Days 1\u20133 (Immediate Survival)",
        active: true,
        bullets: stage1Bullets
      }
    ];

    if (days > 3) {
      var stage2ExtraDays = storedDays - 3;
      var stage2WaterGal = roundHalfUp(storedWaterGal - stage1_3dGal, 1);
      var stage2WaterLiters = roundHalfUp(stage2WaterGal * GAL_TO_L, 1);
      var stage2WaterWeightLb = roundHalfUp(stage2WaterGal * WATER_LB_PER_GAL, 1);
      var stage2NoCookDays = Math.max(0, noCookDays - stage1FoodDays);
      var stage2NoCookLb = roundHalfUp(Math.max(0, noCookWeightLb - stage1FoodLb), 1);

      var stage2Bullets = [
        "Additional Stored Water (Days 4\u2013" + storedDays + ", +" + stage2ExtraDays +
          " days): +" + stage2WaterGal + " gal (+" + stage2WaterLiters + " L, +" +
          stage2WaterWeightLb + " lb) — bringing cumulative stored reserve to " +
          storedWaterGal + " gal (" + storedWaterWeightLb + " lb) + plain unscented NaOCl " +
          "bleach (5.25\u20138.25%) & dropper [Authority / Arithmetic].",
        hasSafeOffgridCooking
          ? "Cooking & Food (Days 4\u2013" + storedDays + ", +" + stage2ExtraDays +
            " days): transition after Day 3 to verified off-grid cooking with dry staples " +
            "and vented fuel; keep extra cooking water on hand [Authority]."
          : "Additional No-Cook Food (Days 4\u2013" + noCookDays + ", +" + stage2NoCookDays +
            " days): ~+" + stage2NoCookLb + " lb shelf-stable ready-to-eat food (cumulative ~" +
            noCookWeightLb + " lb) [Estimate (Judgment)].",
        "Sanitation & Power: Waterless two-bucket toilet (separate urine/solids per Card B1), " +
          "contractor bags, litter/sawdust cover, TP, hand sanitizer; manage battery/medical " +
          "power safely [Authority]."
      ];
      if (infants > 0 && (feeding === "formula" || feeding === "mixed")) {
        stage2Bullets.push(
          "Infant Formula (Days 4\u2013" + storedDays + "): Ready-to-feed preferred; if using " +
          "powdered formula for < 2 mo / premature / immunocompromised, mix with boiled water " +
          ">= 70\u00b0C (158\u00b0F) per CDC Cronobacter guidance and discard after 2 h " +
          "unrefrigerated / 1 h once feeding starts [Authority]."
        );
      }
      stages.push({
        id: "stage2",
        title:
          "Stage 2: Days 4\u2013" + storedDays + " (+" + stage2ExtraDays +
          " Additional Days \u2014 Extended Shelter-in-Place)",
        active: true,
        bullets: stage2Bullets
      });
    }

    if (days > 14) {
      var stage3ExtraDays = days - 14;
      var stage3Bullets = [
        "Water Replenishment (Days 15\u2013" + days + ", +" + stage3ExtraDays +
          " days): Sustainable local source + boiling, EPA chlorination, and cyst-rated " +
          "filtration (" + CRYPTO_FILTER_TEXT + ") targeting Sphere " + sustainedDailyLiters +
          " L/day (" + sustainedDailyGal + " gal/day, ~" + sustainedDailyWeightLb +
          " lb/day) [Authority].",
        hasSafeOffgridCooking && stapleDays > 0
          ? "Dry Staples (" + stapleDays + " days, complete ~2,113-2,125 kcal UNHCR/WFP Table 2 basket): " +
            grainsKg + " kg grains, " + pulsesKg + " kg pulses, " + blendedFoodKg +
            " kg fortified blended food (or oats/nut butter + vitamins), " + oilKg +
            " kg fortified oil, " + sugarKg + " kg sugar, " + saltG + " g iodized salt (" +
            totalStaplesLb + " lb total) [Authority / Arithmetic]."
          : "Cooking Gap (" + uncoveredCookingDays + " days): Acquire a dwelling-safe off-grid " +
            "cooking method or plan relocation / extended no-cook supply [Arithmetic].",
        "Medical & Infant Continuity: Confirm pharmacist/prescriber refill plan (if Rx), " +
          "active cold-chain beyond Day 28 (if refrigerated meds), and infant formula/sterile " +
          "water resupply or relocation beyond Day 14 (if formula-fed infant) [Authority]."
      ];
      stages.push({
        id: "stage3",
        title:
          "Stage 3: Days 15\u2013" + days + " (+" + stage3ExtraDays +
          " Additional Days \u2014 Sustained Replenishment)",
        active: true,
        bullets: stage3Bullets
      });
    }

    /* ---- Tiered First-Aid & Trauma Kit ---- */
    var tier1 = [
      {
        item: tourniquetCount + "x CoTCCC Tourniquet (CAT Gen 7 or SOFTT-W)",
        provenance: eaters >= 4 ? "judgment" : "authority",
        source: "CoTCCC / Stop the Bleed",
        note:
          "Buy from an authorized dealer ONLY (avoid counterfeits). Scaled to 2x for " +
          "households with 4+ adults/children."
      },
      {
        item: "Compressed Wound-Packing Gauze / Hemostatic Dressing + Pressure Bandage",
        provenance: "authority",
        source: "Stop the Bleed / CoTCCC",
        note: "QuikClot Combat Gauze or plain compressed Z-fold gauze + Israeli/Olaes bandage."
      },
      {
        item: "Trauma Shears, Nitrile Gloves (2+ pairs), Permanent Marker",
        provenance: "authority",
        source: "Stop the Bleed",
        note: "Mark exact tourniquet application time on strap or forehead."
      },
      {
        item: "Safety Boundary: NO Sutures, NO Decompression Needles, NO Fish Antibiotics",
        provenance: "authority",
        source: "CoTCCC / Clinical Safety",
        note:
          "Lay responders should NOT stock invasive surgical kits, needle decompression " +
          "devices, or veterinary/aquarium antibiotics."
      }
    ];

    var tier2 = [
      {
        item: "Wound Care Assortment (sterile gauze pads, roller gauze, dressings, cloth tape)",
        provenance: "authority",
        source: "American Red Cross",
        note: "Plus antiseptic wipes, antibiotic ointment packets, and assorted adhesive bandages."
      },
      {
        item: "Core Assessment & Protection Tools",
        provenance: "authority",
        source: "American Red Cross",
        note: "Non-glass digital thermometer, tweezers, nitrile gloves, CPR barrier, Mylar blanket."
      },
      {
        item: "Oral Rehydration Salts (WHO ORS packets or sugar + salt + 1 L vessel)",
        provenance: "authority",
        source: "WHO Annex 12",
        note: "Verify exact 6 level tsp sugar + 0.5 level tsp salt per 1 L in /emergency/calc#ors."
      },
      {
        item: "Household OTC Basics (fever/pain reducer, hydrocortisone 1%, oral antihistamine)",
        provenance: "authority",
        source: "American Red Cross",
        note: "Match formulations to adult/child ages and verify labels before dosing."
      }
    ];

    var tier3 = [];
    if (infants > 0) {
      var infantTierNote;
      if (feeding === "formula" || feeding === "mixed") {
        var extraFormulaTierDays = Math.max(0, storedDays - 3);
        infantTierNote =
          "Days 1-3: sterile Ready-to-feed liquid formula (~" + (72 * infants) + "-" +
          (96 * infants) + " fl oz total; ~24-32 fl oz/day reference per infant — confirm " +
          "against actual intake; 0 mixing water needed). " +
          (days > 3
            ? "Days 4-" + storedDays + ": ~" + (extraFormulaTierDays * 24 * infants) + "-" +
              (extraFormulaTierDays * 32 * infants) + " fl oz equivalent; Ready-to-feed " +
              "preferred (+" + roundHalfUp(formulaGal, 2) + " gal/day water allowance included). "
            : "") +
          "CDC Cronobacter & discard rule (all durations): if using powdered formula for " +
          "< 2 mo / premature / immunocompromised infants, mix with boiled water >= 70\u00b0C / " +
          "158\u00b0F; discard prepared/opened formula after 2 h unrefrigerated or 1 h once " +
          "feeding starts. " +
          (days > 14
            ? "CRITICAL Day 14 cliff: pre-arrange verified pediatric/WIC formula resupply " +
              "or relocate before Day 14. "
            : "");
      } else {
        infantTierNote =
          "Support nursing parent with extra hydration & calories; keep backup sterile " +
          "Ready-to-feed formula on hand. ";
      }
      tier3.push({
        item: "Infant Care, Feeding & SIDS-Safe Sleep Module (" + infants + " infant" +
          (infants > 1 ? "s" : "") + ")",
        provenance: "judgment",
        source: "Stormlamp Estimate (CDC / AAP / FDA)",
        note:
          infantTierNote +
          "Wearable infant sleep sack + firm flat bare crib/pack-n-play (NEVER place < 12 mo " +
          "infants in sleeping bags — SIDS hazard). Calibrated oral mL syringe, diapers " +
          "(~8-10/day), wipes, barrier cream. NEVER dilute formula; NO honey < 12 mo; " +
          "NO plain water < 6 mo."
      });
    }
    if (children > 0) {
      tier3.push({
        item: "Pediatric Dosing & Care Module (" + children + " child" +
          (children > 1 ? "ren" : "") + ")",
        provenance: "authority",
        source: "WHO / AAP",
        note:
          "Calibrated mL oral dosing syringe (never kitchen spoons), current child weight log, " +
          "and age-appropriate liquid fever/pain medication (verify in /emergency/calc#dosing)."
      });
    }
    if (pregnantOrNursing > 0) {
      tier3.push({
        item: "Pregnancy / Nursing Support Module (" + pregnantOrNursing + " adult" +
          (pregnantOrNursing > 1 ? "s" : "") + ")",
        provenance: "authority",
        source: "HHS / WHO",
        note:
          "Prenatal vitamins, +0.25 gal/day water and +400 kcal/day already included in totals, " +
          "OB/midwife contact card, and backup birth/hospital transport plan."
      });
    }
    if (hasMed("daily_rx_meds")) {
      tier3.push({
        item: "Daily Prescription Meds (>= 7-Day Baseline + Printed Med List)",
        provenance: "authority",
        source: "Red Cross / FEMA",
        note:
          days >= 14
            ? "Ask your prescriber/pharmacist about safe emergency refill options for " +
              days + " days (never guess, self-ration, or invent an unauthorized 90-day count)."
            : "Maintain >= 7-day buffer with dosage schedule and pharmacy phone number."
      });
    }
    if (hasMed("refrigerated_meds")) {
      tier3.push({
        item: "Refrigerated Medication Cold-Chain Module (Insulin & Other Refrigerated Meds)",
        provenance: "authority",
        source: "FDA",
        note:
          "Insulin: FDA 28-day room-temp rule (59-86\u00b0F) for opened vials/cartridges; " +
          "48h limit for pump reservoirs; pens vary by brand (NEVER freeze). Other " +
          "refrigerated meds (biologics, drops, vaccines): verify exact manufacturer/pharmacist " +
          "excursion limits. Passive ice/gel packs last ~24-48h without powered refreezing."
      });
    }
    if (hasMed("severe_allergies_asthma")) {
      tier3.push({
        item: "Anaphylaxis & Asthma Rescue Module",
        provenance: "authority",
        source: "Red Cross / CDC",
        note:
          "2x unexpired epinephrine auto-injectors (protect from heat & freezing), rescue " +
          "inhaler + spacer, written action plan."
      });
    }
    if (hasMed("powered_medical_device")) {
      tier3.push({
        item: "Powered Medical Device Backup Module (CPAP / O2 / Mobility)",
        provenance: "authority",
        source: "FDA / FEMA",
        note: hasSafeBackupPower
          ? "Manufacturer-compatible backup power sized via /emergency/calc#power (measured " +
            "Wh/day + starting surge W), utility Medical Baseline registration, and firm " +
            "early relocation trigger."
          : "CRITICAL HOUR-0 SHORTFALL: Zero safe backup power selected — enroll in utility " +
            "Medical Baseline NOW, arrange manufacturer-compatible backup sized via " +
            "/emergency/calc#power (measured Wh/day + surge W), or relocate immediately."
      });
    }
    if (dogs > 0 || cats > 0) {
      var petParts = [];
      if (dogs > 0) {
        petParts.push(dogs + " " + dogSize + " dog" + (dogs > 1 ? "s" : ""));
      }
      if (cats > 0) {
        petParts.push(cats + " cat" + (cats > 1 ? "s" : ""));
      }
      tier3.push({
        item: "Pet Emergency Supply Module (" + petParts.join(", ") + ")",
        provenance: "judgment",
        source: "FEMA / AVMA",
        note:
          days + "-day pet food supply, collapsible bowls, leashes/carriers, vaccination, " +
          "microchip & vet records, pet meds (" + roundHalfUp(petGal, 2) +
          " gal/day pet water already included)."
      });
    }
    if (tier3.length === 0) {
      tier3.push({
        item: "No specialized Tier 3 medical, infant, or pet modules triggered",
        provenance: "judgment",
        source: "Profile Check",
        note:
          "Review eyeglasses/contacts, spare hearing-aid batteries, and personal hygiene items."
      });
    }

    /* ---- Sanitation & Hygiene Module ---- */
    var sanitation = [
      {
        item: "Waterless Two-Bucket Toilet System (Separate Urine & Solids per Card B1)",
        provenance: "judgment",
        source: "Stormlamp Card B1 / FEMA / Sphere",
        note:
          "Two 5-gal buckets with tight lids + snap-on seat: keep urine separate from solids " +
          "to sharply cut odor and pathogen volume; line solids bucket with heavy-duty " +
          "contractor bags (3+ mil) and cover each use with kitty litter, sawdust, or peat."
      },
      {
        item: "Hygiene & Handwashing Consumables (" + days + " days)",
        provenance: "authority",
        source: "CDC / FEMA / Red Cross",
        note:
          "Toilet paper, alcohol-based hand sanitizer (60%+), soap, moist towelettes, " +
          "menstrual/incontinence supplies, and heavy-duty waste bags + ties."
      }
    ];
    if (infants > 0) {
      var diaperLow = infants * storedDays * 8;
      var diaperHigh = infants * storedDays * 10;
      sanitation.push({
        item: "Infant Diapers & Changing Kit (" + infants + " infant" +
          (infants > 1 ? "s" : "") + " \u2014 " + storedDays + "-day stored window)",
        provenance: "judgment",
        source: "Stormlamp Estimate (CDC / AAP / FEMA)",
        note:
          "Plan ~8-10 diapers/day per infant (~" + diaperLow + "-" + diaperHigh +
          " diapers for " + storedDays + " stored days), unscented wipes, barrier ointment, " +
          "and sealed odor-blocking disposal bags." +
          (days > 14
            ? " Plan diaper resupply for remaining " + (days - storedDays) +
              " days beyond Day 14 (or cloth diapers with verified wash water)."
            : "")
      });
    }
    if (cats > 0) {
      sanitation.push({
        item: "Cat Litter & Waste Containment (" + cats + " cat" + (cats > 1 ? "s" : "") +
          " \u2014 " + storedDays + "-day stored window)",
        provenance: "judgment",
        source: "ASPCA / Red Cross",
        note:
          "Stock " + storedDays + " days of cat litter, spare litter pan/liners, scoop, and sealed " +
          "waste bags (never mix used cat litter with drinking-water storage areas)." +
          (days > 14
            ? " Plan litter resupply for remaining " + (days - storedDays) + " days beyond Day 14."
            : "")
      });
    }
    if (dogs > 0) {
      sanitation.push({
        item: "Dog Waste Pickup Bags (" + dogs + " dog" + (dogs > 1 ? "s" : "") + ")",
        provenance: "judgment",
        source: "ASPCA / Red Cross",
        note: "Stock " + days + " days of waste bags plus spare paw wipes."
      });
    }

    /* ---- Power, Air, Heat/Cool & Comms ---- */
    var baselineComms = [
      {
        item: "Battery / Hand-Crank NOAA Weather Radio + Spare Alkaline/Lithium Batteries",
        provenance: "authority",
        source: "FEMA / Ready.gov",
        note: "Receives local evacuation, boil-water, and weather alerts with zero cell network."
      },
      {
        item: "LED Headlamps / Flashlights + Phone Power Banks (kept >= 80% charged)",
        provenance: "authority",
        source: "Red Cross / FEMA",
        note: "Avoid open-flame candles during blackouts (major post-disaster house fire cause)."
      },
      {
        item: "Battery-Powered Carbon Monoxide (CO) & Smoke Alarms",
        provenance: "authority",
        source: "CPSC / CDC",
        note: "Essential whenever backup power, wood stoves, or alternative heating are present."
      },
      {
        item: "Printed Emergency Contacts, Offline Map Pins & Small-Bill Cash",
        provenance: "authority",
        source: "FEMA",
        note: "Card readers and cell towers frequently fail during regional power outages."
      }
    ];

    var powerNotes = [];
    if (hasCap("portable_battery") || hasCap("solar_battery")) {
      powerNotes.push({
        item: hasCap("solar_battery")
          ? "Solar + LiFePO4 Battery System Active"
          : "Portable Battery Station Active",
        provenance: "authority",
        source: "Stormlamp / LiFePO4 Safety",
        note:
          "Verify daily Wh runtime and starting surge W in /emergency/calc#power. NEVER " +
          "charge LiFePO4 cells at or below 0\u00b0C / 32\u00b0F (permanent cell plating damage)."
      });
    }
    if (hasCap("generator") && dwelling === "house") {
      powerNotes.push({
        item: "Fuel Generator (House Outdoor Operation Only)",
        provenance: "authority",
        source: "CPSC / CDC",
        note:
          "Run >= 20 ft (6 m) outdoors away from doors, windows, and vents (never in a garage). " +
          "Rotate stabilized fuel and verify 120V vs 240V split-phase / starting-surge load " +
          "limits before storms."
      });
    }
    if (hasCap("wood_stove") && dwelling === "house") {
      powerNotes.push({
        item: "Wood Stove Heating & Cooking Backup",
        provenance: "authority",
        source: "NFPA / CDC",
        note:
          "Maintain swept chimney/flue, seasoned dry wood, fire extinguisher, and battery CO alarm."
      });
    }
    if (powerNotes.length === 0) {
      powerNotes.push({
        item: "No Safe Off-Grid Backup Power Selected",
        provenance: "judgment",
        source: "Profile Check",
        note:
          "Keep charged USB power banks for phones/radios and verify runtime needs in " +
          "/emergency/calc#power if adding medical, air-filtration, or refrigeration loads."
      });
    }

    var hazardModules = [];
    if (hasHazard("earthquake")) {
      hazardModules.push({
        item: "Earthquake Module",
        provenance: "authority",
        source: "FEMA / USGS",
        note:
          "Sturdy closed-toe shoes + flashlight by every bed, heavy work gloves, non-sparking " +
          "gas shutoff wrench (shut off ONLY if you smell gas or see/hear a leak), strap water " +
          "heater and tall furniture."
      });
    }
    if (hasHazard("hurricane_flood")) {
      hazardModules.push({
        item: "Hurricane / Flood Module",
        provenance: "authority",
        source: "FEMA / NOAA / EPA",
        note:
          "Waterproof pouch for IDs/insurance/meds, pre-fill tubs/containers before landfall, " +
          "NEVER drive or wade through floodwater (Turn Around Don't Drown), stock post-flood " +
          "rubber gloves and bleach." +
          (privateWell
            ? " FLOODED WELL STOP RULE: DO NOT DRINK from a flooded private well until inspected, " +
              "shock-chlorinated, and lab-tested safe (EPA)."
            : "")
      });
    }
    if (hasHazard("wildfire_smoke")) {
      hazardModules.push({
        item: "Wildfire Smoke & Clean-Air Module (" + n95Count + "x Adult N95s)",
        provenance: "judgment",
        source: "Stormlamp Estimate (EPA / CDC / NIOSH)",
        note:
          (adults > 0
            ? "Stock " + n95Count + "x NIOSH-approved N95/P100 masks (" + adults +
              " adult(s) x 3) for ADULTS ONLY — "
            : "0x adult N95 masks (adults = 0) — ") +
          "NEVER use N95 masks for young children (no NIOSH-certified N95 exists for kids). " +
          "Build an EPA clean room (HEPA purifier or MERV-13 filter taped to UL/ETL 2012+ " +
          "box fan), close windows/HVAC fresh-air intake" +
          (!hasSafeBackupPower
            ? " — WARNING: zero safe backup power means clean-room fans stop when grid power " +
              "fails; relocate early."
            : ", and pre-set relocation trigger if indoor AQI or heat spikes.")
      });
    }
    if (hasHazard("extreme_cold")) {
      var sleepBagNote =
        eaters + "x cold-rated sleeping bag(s) for adults & children ages 1+ ONLY" +
        (infants > 0
          ? " + " + infants + "x wearable infant sleep sack(s) on a firm flat bare surface " +
            "(NEVER put < 12 mo infants in sleeping bags — SIDS hazard)"
          : "");
      hazardModules.push({
        item: "Extreme Cold & Freeze Module",
        provenance: "judgment",
        source: "Stormlamp Estimate (CDC / FEMA / AAP)",
        note:
          sleepBagNote + ", wool layers, consolidate household into one insulated 'warm core' " +
          "room, NEVER heat with gas ovens or outdoor stoves. Relocate if indoor temperature " +
          "drops to 55\u00b0F (13\u00b0C) — or 65\u00b0F (18\u00b0C) with infants/elderly. " +
          "Pipes and stored water freeze below 32\u00b0F (0\u00b0C): know your water shutoff " +
          "and insulate stored water indoors."
      });
    }
    if (hasHazard("extreme_heat")) {
      hazardModules.push({
        item: "Extreme Heat Module",
        provenance: "judgment",
        source: "Stormlamp Estimate (FEMA / CDC)",
        note:
          "+0.5 gal/person/day water surge already added (" + roundHalfUp(heatGal, 2) +
          " gal/day). Keep reflective window shades, battery fans, spray bottle, " +
          "electrolyte/ORS packets, and a pre-identified cooling-center relocation plan" +
          (isHeatVulnerable
            ? " (EARLY RELOCATION REQUIRED for vulnerable household members)."
            : ".")
      });
    }

    return {
      ok: true,
      input: {
        days: days,
        adults: adults,
        children: children,
        infants: infants,
        feeding: feeding,
        pregnantOrNursing: pregnantOrNursing,
        dogs: dogs,
        dogSize: dogSize,
        cats: cats,
        dwelling: dwelling,
        privateWell: privateWell,
        hazards: hazards,
        capabilities: capabilities,
        medicalNeeds: medicalNeeds
      },
      verdict: verdict,
      water: {
        eaters: eaters,
        baseGal: baseGal,
        heatGal: heatGal,
        pregGal: pregGal,
        formulaGal: formulaGal,
        petLbs: petLbs,
        petGal: petGal,
        dailyWaterGal: dailyWaterGal,
        dailyWaterLiters: dailyWaterLiters,
        stage1_3dGal: stage1_3dGal,
        stage1_3dWeightLb: stage1_3dWeightLb,
        storedDays: storedDays,
        storedWaterGal: storedWaterGal,
        storedWaterLiters: storedWaterLiters,
        storedWaterWeightLb: storedWaterWeightLb,
        needsWaterReplenishment: needsWaterReplenishment,
        sustainedDailyLiters: sustainedDailyLiters,
        sustainedDailyGal: sustainedDailyGal,
        sustainedDailyWeightLb: sustainedDailyWeightLb,
        notes: waterNotes
      },
      food: {
        dailyKcal: dailyKcal,
        kcalEquiv: kcalEquiv,
        hasSafeOffgridCooking: hasSafeOffgridCooking,
        noCookDays: noCookDays,
        stapleDays: stapleDays,
        uncoveredCookingDays: uncoveredCookingDays,
        noCookWeightLb: noCookWeightLb,
        grainsKg: grainsKg,
        pulsesKg: pulsesKg,
        blendedFoodKg: blendedFoodKg,
        oilKg: oilKg,
        sugarKg: sugarKg,
        saltG: saltG,
        totalStaplesLb: totalStaplesLb,
        warnings: foodWarnings
      },
      tourniquetCount: tourniquetCount,
      conflicts: conflicts,
      runsOutFirst: runsOutFirst,
      stages: stages,
      sanitation: sanitation,
      firstAid: {
        tier1: tier1,
        tier2: tier2,
        tier3: tier3
      },
      powerAndHazards: {
        n95Count: n95Count,
        hasSafeBackupPower: hasSafeBackupPower,
        hasSafeIndoorHeat: hasSafeIndoorHeat,
        baseline: baselineComms,
        powerNotes: powerNotes,
        hazardModules: hazardModules
      }
    };
  }

  function formatPlainTextChecklist(plan) {
    if (!plan || !plan.ok) {
      return "Invalid household prep plan.";
    }
    var inp = plan.input;
    var w = plan.water;
    var f = plan.food;
    var lines = [];

    lines.push("STORMLAMP HOUSEHOLD PREP & SUPPLY CHECKLIST");
    lines.push(
      "Profile: " + inp.days + " days | " + inp.adults + " adult(s), " + inp.children +
      " child(ren), " + inp.infants + " infant(s)" +
      (inp.pregnantOrNursing > 0 ? " (" + inp.pregnantOrNursing + " preg/nursing)" : "") +
      " | " + inp.dogs + " dog(s), " + inp.cats + " cat(s) | " +
      inp.dwelling + (inp.privateWell ? " + private well" : "")
    );
    if (plan.verdict) {
      lines.push("VERDICT [" + plan.verdict.level.toUpperCase() + "]: " + plan.verdict.summary);
      if (plan.verdict.earliestCliff) {
        lines.push("Earliest Failure Cliff: " + plan.verdict.earliestCliff);
      }
    }
    lines.push("");

    if (plan.conflicts.length > 0) {
      lines.push("CONFLICTS, SHORTFALLS & SAFETY ALERTS:");
      for (var c = 0; c < plan.conflicts.length; c++) {
        var al = plan.conflicts[c];
        lines.push(
          "- [" + al.severity.toUpperCase() + " | " + formatProvenanceLabel(al.provenance) +
          ": " + al.source + "] " + al.title + ": " + al.detail
        );
      }
      lines.push("");
    }

    lines.push("WATER PLAN:");
    lines.push(
      "[ ] Daily drinking/basic need: " + w.dailyWaterGal + " gal/day (" +
      w.dailyWaterLiters + " L/day) [Authority / Arithmetic]"
    );
    lines.push(
      "[ ] Stage 1 (3-day) water: " + w.stage1_3dGal + " gal (" +
      w.stage1_3dWeightLb + " lb) [Arithmetic]"
    );
    lines.push(
      "[ ] Stored target (Days 1-" + w.storedDays + "): " + w.storedWaterGal + " gal (" +
      w.storedWaterLiters + " L, " + w.storedWaterWeightLb + " lb) [Arithmetic]"
    );
    if (w.needsWaterReplenishment) {
      lines.push(
        "[ ] Post-Day-14 water replenishment + filtration targeting Sphere " +
        w.sustainedDailyLiters + " L/day (" + w.sustainedDailyGal + " gal/day, ~" +
        w.sustainedDailyWeightLb + " lb/day) [Authority]"
      );
    }
    lines.push(
      "[ ] Disinfection & Cyst Filtration: Plain unscented NaOCl bleach (5.25-8.25%) + " +
      "dropper (/emergency/calc#water) + " + CRYPTO_FILTER_TEXT
    );
    for (var wn = 0; wn < w.notes.length; wn++) {
      lines.push(
        "    ! [" + formatProvenanceLabel(w.notes[wn].provenance) + ": " + w.notes[wn].source +
        "] " + w.notes[wn].title + ": " + w.notes[wn].detail
      );
    }
    lines.push("");

    lines.push("FOOD & COOKING PLAN:");
    lines.push("[ ] Daily target: " + f.dailyKcal + " kcal/day [Authority]");
    lines.push(
      "[ ] Ready-to-eat no-cook food (" + f.noCookDays + "d): ~" +
      f.noCookWeightLb + " lb est. + manual can opener [Estimate (Judgment)]"
    );
    if (f.stapleDays > 0) {
      lines.push(
        "[ ] Complete Dry Staples (" + f.stapleDays + "d, UNHCR/WFP 2,125-kcal basket): " +
        f.grainsKg + " kg grains, " + f.pulsesKg + " kg pulses, " + f.blendedFoodKg +
        " kg fortified blended food/oats/nut butter, " + f.oilKg + " kg oil, " +
        f.sugarKg + " kg sugar, " + f.saltG + " g iodized salt (" + f.totalStaplesLb +
        " lb total) [Authority / Arithmetic]"
      );
    } else if (f.uncoveredCookingDays > 0) {
      lines.push(
        "[ ] Resolve " + f.uncoveredCookingDays +
        " uncovered cooking days (add dwelling-safe cooking or relocation plan) [Arithmetic]"
      );
    }
    for (var fw = 0; fw < f.warnings.length; fw++) {
      lines.push(
        "    ! [" + formatProvenanceLabel(f.warnings[fw].provenance) + ": " +
        f.warnings[fw].source + "] " + f.warnings[fw].title + ": " + f.warnings[fw].detail
      );
    }
    lines.push("");

    lines.push("SANITATION & HYGIENE:");
    for (var sn = 0; sn < plan.sanitation.length; sn++) {
      var sItem = plan.sanitation[sn];
      lines.push(
        "[ ] " + sItem.item + " [" + formatProvenanceLabel(sItem.provenance) + ": " +
        sItem.source + "]"
      );
      if (sItem.note) {
        lines.push("    Note: " + sItem.note);
      }
    }
    lines.push("");

    lines.push("FIRST-AID & TRAUMA KIT:");
    var allKit = plan.firstAid.tier1.concat(plan.firstAid.tier2, plan.firstAid.tier3);
    for (var k = 0; k < allKit.length; k++) {
      lines.push(
        "[ ] " + allKit[k].item + " [" + formatProvenanceLabel(allKit[k].provenance) + ": " +
        allKit[k].source + "]"
      );
      if (allKit[k].note) {
        lines.push("    Note: " + allKit[k].note);
      }
    }
    lines.push("");

    lines.push("POWER, AIR, HEAT/COOL & COMMS:");
    var allPower = plan.powerAndHazards.baseline.concat(
      plan.powerAndHazards.powerNotes,
      plan.powerAndHazards.hazardModules
    );
    for (var p = 0; p < allPower.length; p++) {
      lines.push(
        "[ ] " + allPower[p].item + " [" + formatProvenanceLabel(allPower[p].provenance) + ": " +
        allPower[p].source + "]"
      );
      if (allPower[p].note) {
        lines.push("    Note: " + allPower[p].note);
      }
    }
    return lines.join("\\n");
  }

  function formatAiRefinementPrompt(plan) {
    if (!plan || !plan.ok) {
      return "Invalid household prep plan.";
    }
    var inp = plan.input;
    var w = plan.water;
    var f = plan.food;
    var conflictTitles = [];
    for (var i = 0; i < plan.conflicts.length; i++) {
      conflictTitles.push(plan.conflicts[i].title);
    }
    var lines = [
      "Tailor this Stormlamp household prep plan to what we already own, eat, and our budget " +
        "(keep all safety rules and quantities fixed):",
      "Household: " + inp.adults + " adult(s), " + inp.children + " child(ren), " + inp.infants +
        " infant(s) (" + inp.pregnantOrNursing + " preg/nursing), " + inp.dogs + " " +
        inp.dogSize + " dog(s), " + inp.cats + " cat(s) | Dwelling: " + inp.dwelling +
        (inp.privateWell ? " (private well)" : "") + " | Horizon: " + inp.days + " days",
      "Water (FEMA/Sphere): " + w.dailyWaterGal + " gal/day (" + w.dailyWaterLiters +
        " L/day) | Stored (" + w.storedDays + "d): " + w.storedWaterGal + " gal (" +
        w.storedWaterWeightLb + " lb) | Post-14d Sphere: " + w.sustainedDailyLiters + " L/day",
      "Food (USDA/Sphere): " + f.dailyKcal + " kcal/day | No-cook: " + f.noCookDays +
        "d (~" + f.noCookWeightLb + " lb) | Dry staples: " + f.stapleDays + "d (" +
        f.totalStaplesLb + " lb) | Safe off-grid cooking: " +
        (f.hasSafeOffgridCooking ? "Yes" : "No"),
      "Hazards: " + (inp.hazards.length ? inp.hazards.join(", ") : "none") +
        " | Grid-down gear: " + (inp.capabilities.length ? inp.capabilities.join(", ") : "none") +
        " | Medical: " + (inp.medicalNeeds.length ? inp.medicalNeeds.join(", ") : "none"),
      "Conflicts/Shortfalls: " +
        (conflictTitles.length ? conflictTitles.join("; ") : "none") +
        ". Ask what we already own, dietary preferences, and budget, then build a buy list."
    ];
    return lines.join("\\n");
  }

  var api = {
    GAL_TO_L: GAL_TO_L,
    WATER_LB_PER_GAL: WATER_LB_PER_GAL,
    KG_TO_LB: KG_TO_LB,
    VALID_DAYS: VALID_DAYS,
    ALLOWED_FEEDING: ALLOWED_FEEDING,
    ALLOWED_DOG_SIZES: ALLOWED_DOG_SIZES,
    ALLOWED_DWELLINGS: ALLOWED_DWELLINGS,
    ALLOWED_HAZARDS: ALLOWED_HAZARDS,
    ALLOWED_CAPABILITIES: ALLOWED_CAPABILITIES,
    ALLOWED_MEDICAL_NEEDS: ALLOWED_MEDICAL_NEEDS,
    DOG_WEIGHT_LB: DOG_WEIGHT_LB,
    roundHalfUp: roundHalfUp,
    formatProvenanceLabel: formatProvenanceLabel,
    planHouseholdSupplies: planHouseholdSupplies,
    formatPlainTextChecklist: formatPlainTextChecklist,
    formatAiRefinementPrompt: formatAiRefinementPrompt
  };

  if (root) {
    root.StormlampPrep = api;
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
"""


_UI_JS = """(function () {
  "use strict";

  var P = window.StormlampPrep;
  if (!P) {
    return;
  }

  function byId(id) {
    return document.getElementById(id);
  }

  function clearEl(node) {
    if (!node) {
      return;
    }
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      var keys = Object.keys(attrs);
      for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        var v = attrs[k];
        if (v !== null && v !== undefined) {
          node.setAttribute(k, String(v));
        }
      }
    }
    if (children !== undefined && children !== null) {
      var list = Array.isArray(children) ? children : [children];
      for (var j = 0; j < list.length; j++) {
        var child = list[j];
        if (child === null || child === undefined) {
          continue;
        }
        if (typeof child === "string" || typeof child === "number") {
          node.appendChild(document.createTextNode(String(child)));
        } else {
          node.appendChild(child);
        }
      }
    }
    return node;
  }

  function provPill(kind) {
    var norm = String(kind || "").trim().toLowerCase();
    var cls = "prov-pill prov-estimate";
    if (norm === "authority") {
      cls = "prov-pill prov-authority";
    } else if (norm === "arithmetic") {
      cls = "prov-pill prov-arithmetic";
    }
    return el("span", { "class": cls }, P.formatProvenanceLabel(norm));
  }

  var STORAGE_KEY = "stormlamp.prep.v1";
  var checkedItems = Object.create(null);
  var showProvenance = false;
  var totalCheckableItems = 0;

  function safeStorageGet() {
    try {
      if (typeof window !== "undefined" && window.localStorage) {
        var raw = window.localStorage.getItem(STORAGE_KEY);
        if (raw) {
          var parsed = JSON.parse(raw);
          if (parsed && typeof parsed === "object") {
            return parsed;
          }
        }
      }
    } catch (_e) {
      /* ignore private-mode or sandbox storage restrictions */
    }
    return null;
  }

  function safeStorageSet(payload) {
    try {
      if (typeof window !== "undefined" && window.localStorage) {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
      }
    } catch (_e) {
      /* ignore */
    }
  }

  function safeStorageClear() {
    try {
      if (typeof window !== "undefined" && window.localStorage) {
        window.localStorage.removeItem(STORAGE_KEY);
      }
    } catch (_e) {
      /* ignore */
    }
  }

  function makeItemKey(sectionKey, label) {
    var slug = String(label || "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 64);
    return sectionKey + ":" + slug;
  }

  function updatePackedProgress() {
    var badge = byId("prep-packed-progress");
    if (!badge) {
      return;
    }
    var checkedCount = 0;
    var wrap = byId("plan-output-wrap");
    if (wrap && typeof document.querySelectorAll === "function") {
      var boxes = document.querySelectorAll(".kit-check");
      if (boxes && boxes.length > 0) {
        totalCheckableItems = boxes.length;
        for (var i = 0; i < boxes.length; i++) {
          if (boxes[i].checked) {
            checkedCount += 1;
          }
        }
      }
    }
    badge.textContent = "Packed: " + checkedCount + " / " + totalCheckableItems + " checked";
  }

  function waterContainersHint(gal) {
    var jugs7 = Math.max(1, Math.ceil(gal / 7));
    var jugs1 = Math.max(1, Math.ceil(gal));
    return "Buyable guide: ~" + jugs7 + "\u00d7 7-gal Aquatainers or " + jugs1 + "\u00d7 1-gal jugs";
  }

  function noCookContainersHint(lb) {
    var cans = Math.max(2, Math.round(lb * 1.1));
    return "Buyable guide: ~" + cans + " cans/pouches + nut/seed butter + crackers";
  }

  function shortBlockerAction(al) {
    var map = {
      apartment_generator:
        "DO NOT run a fuel generator at an apartment — use a battery station or relocate.",
      apartment_outdoor_stove:
        "NEVER use camp stoves or grills indoors or on ANY balcony — use no-cook food or relocate.",
      apartment_wood_stove:
        "Verify inspected flue, fire code, and CO alarms before relying on an apartment wood stove.",
      flooded_well:
        "DO NOT drink from a flooded private well — use sealed stored water only or relocate.",
      powered_medical_device:
        "Zero safe backup for powered medical device — arrange backup power, utility " +
        "Medical Baseline, or early relocation.",
      refrigerated_meds:
        "Cold-chain limit exceeded (> 28d or Extreme Heat > 86\u00b0F) — arrange powered " +
        "cooling or early relocation.",
      smoke_and_heat:
        "Wildfire smoke + Extreme Heat prevents safe window ventilation — relocate early " +
        "to a filtered, cooled shelter.",
      smoke_no_power:
        "No backup power for clean-air filtration during wildfire smoke — add indoor " +
        "battery or relocate early.",
      cold_no_safe_heat:
        "No verified safe indoor heat for Extreme Cold — relocate before indoor temp " +
        "drops to 55\u00b0F (65\u00b0F w/ infants/elderly).",
      heat_vulnerable_relocation:
        "Vulnerable household member in Extreme Heat — pre-identify an air-conditioned " +
        "shelter and relocate early.",
      infant_formula_day14:
        "Infant formula supply ends at Day 14 — pre-arrange pediatric/WIC resupply or " +
        "relocate (NEVER dilute formula).",
      uncovered_cooking_days:
        "No verified safe off-grid cooking beyond Day 14 — add safe cooking, expand " +
        "no-cook stock, or relocate."
    };
    return map[al.code] || al.title;
  }

  function statTile(label, value, sub, prov, variant, buyHint) {
    var cls = "stat" + (variant ? " " + variant : "");
    var topKids = [el("div", { "class": "stat-label" }, label)];
    if (prov) {
      topKids.push(provPill(prov));
    }
    var kids = [
      el("div", { "class": "stat-top" }, topKids),
      el("div", { "class": "stat-value" }, value)
    ];
    if (sub) {
      kids.push(el("div", { "class": "stat-sub" }, sub));
    }
    if (buyHint) {
      kids.push(el("div", { "class": "buy-hint" }, buyHint));
    }
    return el("div", { "class": cls }, kids);
  }

  function kitRow(itemObj, sectionKey) {
    var key = makeItemKey(sectionKey || "kit", itemObj.item);
    var isChecked = Boolean(checkedItems[key]);
    var cb = el("input", {
      type: "checkbox",
      "class": "kit-check",
      "data-item-key": key,
      "aria-label": "Mark ready: " + itemObj.item
    });
    cb.checked = isChecked;
    var row = el("li", { "class": "kit-item" + (isChecked ? " is-checked" : "") }, [
      cb,
      el("div", { "class": "kit-main" }, [
        el("div", { "class": "kit-title" }, itemObj.item),
        itemObj.note ? el("div", { "class": "kit-note" }, itemObj.note) : null
      ]),
      el("div", { "class": "kit-meta" }, [
        provPill(itemObj.provenance),
        el("span", { "class": "kit-src" }, itemObj.source)
      ])
    ]);
    cb.addEventListener("change", function () {
      checkedItems[key] = Boolean(cb.checked);
      if (!checkedItems[key]) {
        delete checkedItems[key];
      }
      row.classList.toggle("is-checked", Boolean(cb.checked));
      persistState();
      updatePackedProgress();
    });
    return row;
  }

  function kitGroup(title, items, sectionKey) {
    var ul = el("ul", { "class": "kit-list" });
    for (var i = 0; i < items.length; i++) {
      ul.appendChild(kitRow(items[i], sectionKey));
    }
    return el("div", { "class": "tier-group" }, [
      el("h3", null, title),
      ul
    ]);
  }

  function noteCallout(noteObj) {
    var cls = "callout-info";
    if (noteObj.severity === "danger") {
      cls = "callout-danger";
    } else if (noteObj.severity === "warn") {
      cls = "callout-warn";
    }
    return el("div", { "class": cls }, [
      el("div", { "class": "alert-head" }, [
        el("strong", null, noteObj.title),
        el("span", null, [
          provPill(noteObj.provenance),
          " ",
          el("span", { "class": "kit-src" }, noteObj.source)
        ])
      ]),
      el("div", null, noteObj.detail)
    ]);
  }

  var state = {
    days: 14,
    feeding: "breastfed",
    dogSize: "medium",
    dwelling: "house",
    hazards: [],
    capabilities: [],
    medicalNeeds: []
  };
  var lastPlan = null;

  function setActiveGroup(selector, attrName, activeVal) {
    var btns = document.querySelectorAll(selector);
    for (var i = 0; i < btns.length; i++) {
      var isMatch = btns[i].getAttribute(attrName) === String(activeVal);
      btns[i].classList.toggle("active", isMatch);
      btns[i].setAttribute("aria-pressed", isMatch ? "true" : "false");
    }
  }

  function toggleChipInList(list, val, btn) {
    var idx = list.indexOf(val);
    if (idx === -1) {
      list.push(val);
      btn.classList.add("active");
      btn.setAttribute("aria-pressed", "true");
    } else {
      list.splice(idx, 1);
      btn.classList.remove("active");
      btn.setAttribute("aria-pressed", "false");
    }
  }

  function readNumericInput(id) {
    var node = byId(id);
    if (!node) {
      return "";
    }
    if (node.validity && node.validity.badInput) {
      return NaN;
    }
    return node.value;
  }

  function syncConditionalReveals() {
    var adultsEl = byId("prep-adults");
    var pregEl = byId("prep-preg");
    var infantsEl = byId("prep-infants");
    var dogsEl = byId("prep-dogs");
    var feedingWrap = byId("prep-feeding-wrap");
    var dogSizeWrap = byId("prep-dog-size-wrap");

    if (
      adultsEl &&
      pregEl &&
      !(adultsEl.validity && adultsEl.validity.badInput) &&
      String(adultsEl.value).trim() !== ""
    ) {
      var adultsNum = Number(adultsEl.value);
      if (Number.isFinite(adultsNum) && Math.floor(adultsNum) === adultsNum && adultsNum >= 0) {
        var clampedAdults = Math.min(20, adultsNum);
        pregEl.setAttribute("max", String(clampedAdults));
        if (
          !(pregEl.validity && pregEl.validity.badInput) &&
          String(pregEl.value).trim() !== ""
        ) {
          var pregNum = Number(pregEl.value);
          if (Number.isFinite(pregNum) && pregNum > clampedAdults) {
            pregEl.value = String(clampedAdults);
          }
        }
      }
    }

    var infantsNum = infantsEl ? parseInt(infantsEl.value || "0", 10) || 0 : 0;
    if (feedingWrap) {
      feedingWrap.classList.toggle("hidden", infantsNum <= 0);
    }

    var dogsNum = dogsEl ? parseInt(dogsEl.value || "0", 10) || 0 : 0;
    if (dogSizeWrap) {
      dogSizeWrap.classList.toggle("hidden", dogsNum <= 0);
    }
  }

  function readOpts() {
    var infantsRaw = readNumericInput("prep-infants");
    var infantsVal =
      typeof infantsRaw === "string" && infantsRaw.trim() !== "" ? Number(infantsRaw) : 0;
    return {
      days: state.days,
      adults: readNumericInput("prep-adults"),
      children: readNumericInput("prep-children"),
      infants: infantsRaw,
      feeding: infantsVal > 0 ? state.feeding : "none",
      pregnantOrNursing: readNumericInput("prep-preg"),
      dogs: readNumericInput("prep-dogs"),
      dogSize: state.dogSize,
      cats: readNumericInput("prep-cats"),
      dwelling: state.dwelling,
      privateWell: Boolean(byId("prep-well") && byId("prep-well").checked),
      hazards: state.hazards.slice(),
      capabilities: state.capabilities.slice(),
      medicalNeeds: state.medicalNeeds.slice()
    };
  }

  function setStatus(msg) {
    var st = byId("prep-action-status");
    if (st) {
      st.textContent = msg;
    }
  }

  function setActionButtonsEnabled(enabled) {
    var ids = ["btn-print-plan", "btn-copy-checklist", "btn-copy-ai-prompt"];
    for (var i = 0; i < ids.length; i++) {
      var btn = byId(ids[i]);
      if (btn) {
        btn.disabled = !enabled;
        if (enabled) {
          btn.removeAttribute("aria-disabled");
        } else {
          btn.setAttribute("aria-disabled", "true");
        }
      }
    }
  }

  function copyText(text, okLabel) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(text).then(
        function () { setStatus(okLabel); },
        function () { fallbackCopy(text, okLabel); }
      );
      return;
    }
    fallbackCopy(text, okLabel);
  }

  function fallbackCopy(text, okLabel) {
    var ta = el("textarea", { "aria-hidden": "true" });
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    try {
      var ok = document.execCommand("copy");
      if (ok) {
        setStatus(okLabel);
      } else {
        setStatus("Copy failed in this browser — use Print Checklist or select text manually.");
      }
    } catch (_err) {
      setStatus("Clipboard blocked by browser — use Print Checklist instead.");
    } finally {
      document.body.removeChild(ta);
    }
  }

  function persistState() {
    safeStorageSet({
      days: state.days,
      adults: readNumericInput("prep-adults"),
      children: readNumericInput("prep-children"),
      infants: readNumericInput("prep-infants"),
      pregnantOrNursing: readNumericInput("prep-preg"),
      feeding: state.feeding,
      dogs: readNumericInput("prep-dogs"),
      dogSize: state.dogSize,
      cats: readNumericInput("prep-cats"),
      dwelling: state.dwelling,
      privateWell: Boolean(byId("prep-well") && byId("prep-well").checked),
      hazards: state.hazards.slice(),
      capabilities: state.capabilities.slice(),
      medicalNeeds: state.medicalNeeds.slice(),
      showProvenance: showProvenance,
      checkedItems: checkedItems
    });
  }

  function applyProvenanceVisibility() {
    var wrap = byId("plan-output-wrap");
    var btn = byId("btn-toggle-provenance");
    if (wrap) {
      wrap.classList.toggle("hide-provenance", !showProvenance);
    }
    if (btn) {
      btn.classList.toggle("active", showProvenance);
      btn.setAttribute("aria-pressed", showProvenance ? "true" : "false");
      btn.textContent = showProvenance ? "Hide Sources & Provenance" : "Show Sources & Provenance";
    }
  }

  function updateStickyBar(plan) {
    var bar = byId("prep-sticky-bar");
    var badge = byId("sticky-badge");
    var metrics = byId("sticky-metrics");
    if (!bar || !badge || !metrics) {
      return;
    }
    bar.classList.remove("warn");
    bar.classList.remove("danger");
    if (!plan || !plan.ok) {
      bar.classList.add("danger");
      badge.textContent = "CHECK INPUTS";
      metrics.textContent = (plan && plan.error) ? plan.error : "Fix invalid inputs";
      return;
    }
    var inp = plan.input;
    var w = plan.water;
    var f = plan.food;
    if (plan.verdict.level === "critical") {
      bar.classList.add("danger");
      badge.textContent =
        "NOT VIABLE \u00b7 " + plan.verdict.criticalCount +
        (plan.verdict.criticalCount === 1 ? " BLOCKER" : " BLOCKERS");
    } else if (plan.verdict.level === "caution") {
      bar.classList.add("warn");
      badge.textContent = "VERIFY \u00b7 CAUTION";
    } else {
      badge.textContent = "VIABLE";
    }
    metrics.textContent =
      inp.days + "d \u00b7 " + w.storedWaterGal + " gal stored (" + w.storedWaterWeightLb +
      " lb) \u00b7 " + f.dailyKcal.toLocaleString() + " kcal/d";
  }

  function updateStepperBounds() {
    var stepBtns = document.querySelectorAll("[data-step-for]");
    if (!stepBtns || !stepBtns.length) {
      return;
    }
    var adultsEl = byId("prep-adults");
    var childrenEl = byId("prep-children");
    var infantsEl = byId("prep-infants");
    var adultsVal = adultsEl ? parseInt(adultsEl.value || "0", 10) || 0 : 0;
    var childrenVal = childrenEl ? parseInt(childrenEl.value || "0", 10) || 0 : 0;
    var infantsVal = infantsEl ? parseInt(infantsEl.value || "0", 10) || 0 : 0;

    for (var i = 0; i < stepBtns.length; i++) {
      var btn = stepBtns[i];
      var targetId = btn.getAttribute("data-step-for");
      var delta = parseInt(btn.getAttribute("data-step") || "0", 10);
      var target = byId(targetId);
      if (!target) {
        continue;
      }
      var cur = parseInt(target.value || "0", 10);
      if (!Number.isFinite(cur)) {
        cur = 0;
      }
      var minAttr = parseInt(target.getAttribute("min") || "0", 10);
      var maxAttr = parseInt(target.getAttribute("max") || "20", 10);
      var effMin = minAttr;
      if (targetId === "prep-adults") {
        if (infantsVal > 0 || childrenVal === 0) {
          effMin = Math.max(effMin, 1);
        }
      } else if (targetId === "prep-children" && adultsVal === 0) {
        effMin = Math.max(effMin, 1);
      }
      var effMax = maxAttr;
      if (targetId === "prep-preg") {
        effMax = Math.max(0, Math.min(20, adultsVal));
      }
      var blocked = (delta < 0 && cur <= effMin) || (delta > 0 && cur >= effMax);
      btn.disabled = blocked;
    }
  }

  function renderPlan() {
    syncConditionalReveals();
    updateStepperBounds();
    var plan = P.planHouseholdSupplies(readOpts());
    lastPlan = plan;
    updateStickyBar(plan);
    persistState();

    var errWrap = byId("prep-error-wrap");
    var planWrap = byId("plan-output-wrap");
    var verdictBox = byId("out-verdict");
    var conflictsBox = byId("out-conflicts");
    var stagesBox = byId("out-stages");
    var waterBox = byId("out-water");
    var foodBox = byId("out-food");
    var sanitationBox = byId("out-sanitation");
    var firstAidBox = byId("out-firstaid");
    var powerBox = byId("out-power");
    var printSummary = byId("print-profile-summary");

    clearEl(errWrap);
    if (!plan.ok) {
      clearEl(verdictBox);
      clearEl(conflictsBox);
      clearEl(stagesBox);
      clearEl(waterBox);
      clearEl(foodBox);
      clearEl(sanitationBox);
      clearEl(firstAidBox);
      clearEl(powerBox);
      if (printSummary) {
        printSummary.textContent = "";
      }
      if (planWrap) {
        planWrap.classList.add("hidden");
      }
      setActionButtonsEnabled(false);
      setStatus("");
      if (errWrap) {
        errWrap.classList.remove("hidden");
        errWrap.appendChild(
          el("div", { "class": "callout-danger", role: "alert" }, [
            el("strong", null, "Check household inputs: "),
            plan.error
          ])
        );
      }
      return;
    }

    if (errWrap) {
      errWrap.classList.add("hidden");
    }
    if (planWrap) {
      planWrap.classList.remove("hidden");
    }
    setActionButtonsEnabled(true);

    var inp = plan.input;
    var w = plan.water;
    var f = plan.food;

    if (printSummary) {
      printSummary.textContent =
        "Household Profile: " + inp.days + " Days | " +
        inp.adults + " Adult(s), " + inp.children + " Child(ren), " + inp.infants + " Infant(s)" +
        (inp.pregnantOrNursing > 0 ? " (" + inp.pregnantOrNursing + " Preg/Nursing)" : "") +
        " | Pets: " + inp.dogs + " " + inp.dogSize + " dog(s), " + inp.cats + " cat(s) | " +
        "Dwelling: " + inp.dwelling + (inp.privateWell ? " + Private Well" : "") +
        " | Hazards: " + (inp.hazards.length ? inp.hazards.join(", ") : "None");
    }

    /* Split critical blockers vs calmer non-critical advisories */
    var criticalAlerts = [];
    var advisoryAlerts = [];
    for (var ac = 0; ac < plan.conflicts.length; ac++) {
      if (plan.conflicts[ac].critical) {
        criticalAlerts.push(plan.conflicts[ac]);
      } else {
        advisoryAlerts.push(plan.conflicts[ac]);
      }
    }

    /* 0. AED Single-Voice Viability Verdict Banner */
    clearEl(verdictBox);
    if (verdictBox && plan.verdict) {
      var vCls = "callout-ok verdict-banner";
      var vHeadline = "VIABLE SHELTER-IN-PLACE BASELINE (" + inp.days + " DAYS)";
      if (plan.verdict.level === "critical") {
        vCls = "callout-danger verdict-banner";
        vHeadline =
          "NOT VIABLE AS CONFIGURED (" + criticalAlerts.length +
          (criticalAlerts.length === 1 ? " CRITICAL BLOCKER" : " CRITICAL BLOCKERS") +
          ") — ACT BEFORE AN OUTAGE";
      } else if (plan.verdict.level === "caution") {
        vCls = "callout-warn verdict-banner";
        vHeadline = "CAUTION — VERIFY DEPENDENCIES & RESUPPLY (" + inp.days + " DAYS)";
      }
      var vKids = [
        el("div", { "class": "alert-head" }, [
          el("strong", null, vHeadline),
          provPill("arithmetic")
        ])
      ];
      if (plan.verdict.earliestCliff) {
        var cliffPrefix =
          plan.verdict.level === "critical" ? "Earliest Critical Cliff: " : "Earliest Operational Limit: ";
        vKids.push(
          el("div", { "class": "verdict-cliff" }, cliffPrefix + plan.verdict.earliestCliff)
        );
      }
      if (criticalAlerts.length > 0) {
        var blockerUl = el("ul", { "class": "verdict-blockers" });
        for (var bi = 0; bi < criticalAlerts.length; bi++) {
          blockerUl.appendChild(el("li", null, shortBlockerAction(criticalAlerts[bi])));
        }
        vKids.push(blockerUl);
      } else {
        vKids.push(el("div", null, plan.verdict.summary));
      }
      verdictBox.appendChild(el("div", { "class": vCls, role: "status" }, vKids));
    }

    /* 1. Critical Blockers, Operational Advisories & What Runs Out First */
    clearEl(conflictsBox);
    if (criticalAlerts.length === 0 && advisoryAlerts.length === 0) {
      conflictsBox.appendChild(
        el("div", { "class": "callout-ok" }, [
          el("strong", null, "No Critical Safety Conflicts Detected: "),
          "Your selected dwelling, capabilities, and horizon have no blocking safety conflicts."
        ])
      );
    } else {
      for (var c = 0; c < criticalAlerts.length; c++) {
        var crit = criticalAlerts[c];
        conflictsBox.appendChild(
          el("div", { "class": "callout-danger", role: "alert" }, [
            el("div", { "class": "alert-head" }, [
              el("strong", null, crit.title),
              el("span", null, [
                provPill(crit.provenance),
                " ",
                el("span", { "class": "kit-src" }, crit.source)
              ])
            ]),
            el("div", null, crit.detail)
          ])
        );
      }
      if (advisoryAlerts.length > 0) {
        var advChildren = [
          el(
            "summary",
            null,
            "Operational Limits & Safety Reminders (" + advisoryAlerts.length + ")"
          )
        ];
        for (var a = 0; a < advisoryAlerts.length; a++) {
          var adv = advisoryAlerts[a];
          var aCls = adv.severity === "danger" ? "callout-warn" : "callout-info";
          advChildren.push(
            el("div", { "class": aCls }, [
              el("div", { "class": "alert-head" }, [
                el("strong", null, adv.title),
                el("span", null, [
                  provPill(adv.provenance),
                  " ",
                  el("span", { "class": "kit-src" }, adv.source)
                ])
              ]),
              el("div", null, adv.detail)
            ])
          );
        }
        var advAttrs = { "class": "advisory-details" };
        if (criticalAlerts.length === 0) {
          advAttrs.open = "open";
        }
        conflictsBox.appendChild(el("details", advAttrs, advChildren));
      }
    }

    var tlUl = el("ul", { "class": "timeline-list" });
    for (var t = 0; t < plan.runsOutFirst.length; t++) {
      var ev = plan.runsOutFirst[t];
      tlUl.appendChild(
        el(
          "li",
          { "class": "timeline-item" + (ev.severity === "danger" ? " danger" : "") },
          [
            el("span", { "class": "timeline-when" }, ev.when),
            ev.item
          ]
        )
      );
    }
    conflictsBox.appendChild(
      el("div", { "class": "callout-info" }, [
        el("strong", null, "What Runs Out First (Failure Horizon):"),
        tlUl
      ])
    );

    /* 2. Staged Action Roadmap (Active Stages Only) */
    clearEl(stagesBox);
    var stageGrid = el("div", { "class": "stage-grid" });
    for (var s = 0; s < plan.stages.length; s++) {
      var stg = plan.stages[s];
      var ul = el("ul");
      for (var b = 0; b < stg.bullets.length; b++) {
        ul.appendChild(el("li", null, stg.bullets[b]));
      }
      stageGrid.appendChild(
        el("div", { "class": "stage-box active-stage" }, [
          el("h3", null, stg.title),
          ul
        ])
      );
    }
    stagesBox.appendChild(stageGrid);

    /* 3. Water Plan */
    clearEl(waterBox);
    var breakdown = [w.eaters + " eater(s) base " + w.baseGal.toFixed(1) + " gal"];
    if (w.heatGal > 0) {
      breakdown.push("heat +" + w.heatGal.toFixed(1) + " gal");
    }
    if (w.pregGal > 0) {
      breakdown.push("preg/nursing +" + w.pregGal.toFixed(2) + " gal");
    }
    if (w.formulaGal > 0) {
      breakdown.push("formula +" + w.formulaGal.toFixed(2) + " gal");
    }
    if (w.petGal > 0) {
      breakdown.push("pets +" + w.petGal.toFixed(2) + " gal");
    }
    var waterTiles = [
      statTile(
        "Daily Water Need",
        w.dailyWaterGal + " gal / day",
        w.dailyWaterLiters + " L/day (" + breakdown.join(" · ") + ")",
        "authority",
        "ok",
        "Stage 1 (3d starter): " + w.stage1_3dGal + " gal (" + w.stage1_3dWeightLb + " lb)"
      ),
      statTile(
        "Stored Target (Days 1\u2013" + w.storedDays + ")",
        w.storedWaterGal + " gal (" + w.storedWaterWeightLb + " lb)",
        w.storedWaterLiters + " L ready stored",
        "arithmetic",
        null,
        waterContainersHint(w.storedWaterGal)
      )
    ];
    if (w.needsWaterReplenishment) {
      waterTiles.push(
        statTile(
          "Post-Day-14 Sphere Throughput",
          w.sustainedDailyLiters + " L / day",
          w.sustainedDailyGal + " gal/day (~" + w.sustainedDailyWeightLb +
            " lb/day; 15 L/person/day) — REPLENISHMENT REQUIRED",
          "authority",
          "warn",
          "Needs named source + haul containers + filter/bleach"
        )
      );
    }
    waterBox.appendChild(el("div", { "class": "stat-grid" }, waterTiles));
    waterBox.appendChild(
      el("ul", { "class": "check-ul" }, [
        el("li", null, [
          "Store in food-grade HDPE containers out of direct sun; rotate every 6 months ",
          provPill("authority"),
          " (FEMA / Red Cross)."
        ]),
        el("li", null, [
          "Disinfection backup: plain unscented NaOCl bleach (5.25\u20138.25%) + dropper " +
          "(dose via /emergency/calc#water) or rolling boil 1 min (3 min > 5,000 ft) ",
          provPill("authority"),
          " (EPA)."
        ])
      ])
    );
    for (var wn = 0; wn < w.notes.length; wn++) {
      waterBox.appendChild(noteCallout(w.notes[wn]));
    }

    /* 4. Food & Cooking Plan */
    clearEl(foodBox);
    foodBox.appendChild(
      el("div", { "class": "stat-grid" }, [
        statTile(
          "Daily Calorie Target",
          f.dailyKcal.toLocaleString() + " kcal / day",
          inp.adults + " adult \u00d7 2,100 + " + inp.children + " child \u00d7 1,500" +
            (inp.pregnantOrNursing > 0
              ? " + " + inp.pregnantOrNursing + " preg/nursing \u00d7 400"
              : ""),
          "authority",
          "ok"
        ),
        statTile(
          "No-Cook Ready-to-Eat",
          f.noCookDays + " days (~" + f.noCookWeightLb + " lb)",
          "2.0 lb / 2,100 kcal-day estimate · " +
            (f.hasSafeOffgridCooking
              ? "3-day immediate bridge before cooking"
              : "Capped at " + f.noCookDays + "d (no verified safe off-grid cooking)"),
          "judgment",
          null,
          f.noCookWeightLb > 0 ? noCookContainersHint(f.noCookWeightLb) : null
        ),
        statTile(
          "Dry Staples (" + f.stapleDays + " days)",
          f.totalStaplesLb + " lb total",
          "Grains " + f.grainsKg + " kg · Pulses " + f.pulsesKg + " kg · Blended " +
            f.blendedFoodKg + " kg · Oil " + f.oilKg + " kg · Sugar " + f.sugarKg +
            " kg · Salt " + f.saltG + " g",
          "arithmetic",
          f.uncoveredCookingDays > 0 ? "warn" : null
        ),
        statTile(
          "Off-Grid Cooking Status",
          f.hasSafeOffgridCooking
            ? "Safe Off-Grid Ready"
            : (f.uncoveredCookingDays > 0
              ? f.uncoveredCookingDays + " Uncovered Days"
              : "No-Cook Sufficient"),
          f.hasSafeOffgridCooking
            ? "Complete ~2,113-2,125 kcal UNHCR/WFP staples enabled after Day 3"
            : "Electric-only / dwelling-restricted cooking",
          "authority",
          f.uncoveredCookingDays > 0 ? "danger" : "ok"
        )
      ])
    );
    for (var fw = 0; fw < f.warnings.length; fw++) {
      foodBox.appendChild(noteCallout(f.warnings[fw]));
    }

    /* 5. Sanitation & Hygiene */
    if (sanitationBox) {
      clearEl(sanitationBox);
      sanitationBox.appendChild(
        kitGroup("Waterless Sanitation, Hygiene, Diapers & Pet Waste", plan.sanitation, "san")
      );
    }

    /* 6. Tiered First-Aid & Trauma Kit */
    clearEl(firstAidBox);
    firstAidBox.appendChild(
      kitGroup("Tier 1: Stop-the-Bleed / Life-Threatening Hemorrhage (CoTCCC)", plan.firstAid.tier1, "fa1")
    );
    firstAidBox.appendChild(
      kitGroup("Tier 2: Red Cross Family First-Aid Baseline", plan.firstAid.tier2, "fa2")
    );
    firstAidBox.appendChild(
      kitGroup("Tier 3: Household-Specific Medical, Infant & Pet Modules", plan.firstAid.tier3, "fa3")
    );

    /* 7. Power, Air, Heat/Cool & Comms */
    clearEl(powerBox);
    powerBox.appendChild(
      kitGroup("Core Comms, Lighting & CO Safety", plan.powerAndHazards.baseline, "pwr_base")
    );
    powerBox.appendChild(
      kitGroup("Backup Power & Heating Notes", plan.powerAndHazards.powerNotes, "pwr_note")
    );
    if (plan.powerAndHazards.hazardModules.length > 0) {
      powerBox.appendChild(
        kitGroup("Selected Regional Hazard Modules", plan.powerAndHazards.hazardModules, "haz")
      );
    } else {
      powerBox.appendChild(
        el("div", { "class": "callout-info" }, [
          el("strong", null, "Regional Hazard Modules: "),
          "Select any local hazards in Row 5 above (Earthquake, Hurricane / Flood, Wildfire " +
          "Smoke, Extreme Cold, Extreme Heat) to add tailored mitigation steps."
        ])
      );
    }

    updatePackedProgress();
  }

  /* ---- Wire Questionnaire Events ---- */
  var dayBtns = document.querySelectorAll("[data-days]");
  for (var i = 0; i < dayBtns.length; i++) {
    dayBtns[i].addEventListener("click", function () {
      state.days = parseInt(this.getAttribute("data-days"), 10);
      setActiveGroup("[data-days]", "data-days", state.days);
      renderPlan();
    });
  }

  var feedBtns = document.querySelectorAll("[data-feeding]");
  for (var fi = 0; fi < feedBtns.length; fi++) {
    feedBtns[fi].addEventListener("click", function () {
      state.feeding = this.getAttribute("data-feeding");
      setActiveGroup("[data-feeding]", "data-feeding", state.feeding);
      renderPlan();
    });
  }

  var dogBtns = document.querySelectorAll("[data-dog-size]");
  for (var di = 0; di < dogBtns.length; di++) {
    dogBtns[di].addEventListener("click", function () {
      state.dogSize = this.getAttribute("data-dog-size");
      setActiveGroup("[data-dog-size]", "data-dog-size", state.dogSize);
      renderPlan();
    });
  }

  var dwellBtns = document.querySelectorAll("[data-dwelling]");
  for (var dw = 0; dw < dwellBtns.length; dw++) {
    dwellBtns[dw].addEventListener("click", function () {
      state.dwelling = this.getAttribute("data-dwelling");
      setActiveGroup("[data-dwelling]", "data-dwelling", state.dwelling);
      renderPlan();
    });
  }

  var hazBtns = document.querySelectorAll("[data-hazard]");
  for (var hi = 0; hi < hazBtns.length; hi++) {
    hazBtns[hi].addEventListener("click", function () {
      toggleChipInList(state.hazards, this.getAttribute("data-hazard"), this);
      renderPlan();
    });
  }

  var capBtns = document.querySelectorAll("[data-cap]");
  for (var ci = 0; ci < capBtns.length; ci++) {
    capBtns[ci].addEventListener("click", function () {
      toggleChipInList(state.capabilities, this.getAttribute("data-cap"), this);
      renderPlan();
    });
  }

  var medBtns = document.querySelectorAll("[data-med]");
  for (var mi = 0; mi < medBtns.length; mi++) {
    medBtns[mi].addEventListener("click", function () {
      toggleChipInList(state.medicalNeeds, this.getAttribute("data-med"), this);
      renderPlan();
    });
  }

  var numIds = [
    "prep-adults", "prep-children", "prep-infants", "prep-preg", "prep-dogs", "prep-cats"
  ];
  for (var ni = 0; ni < numIds.length; ni++) {
    var inpNode = byId(numIds[ni]);
    if (inpNode) {
      inpNode.addEventListener("input", renderPlan);
      inpNode.addEventListener("change", renderPlan);
    }
  }
  var wellCb = byId("prep-well");
  if (wellCb) {
    wellCb.addEventListener("change", renderPlan);
  }

  /* ---- Wire Action Bar ---- */
  var printBtn = byId("btn-print-plan");
  if (printBtn) {
    printBtn.addEventListener("click", function () {
      if (!lastPlan || !lastPlan.ok) {
        setStatus("Fix invalid inputs before printing checklist.");
        return;
      }
      window.print();
    });
  }
  var copyChecklistBtn = byId("btn-copy-checklist");
  if (copyChecklistBtn) {
    copyChecklistBtn.addEventListener("click", function () {
      if (!lastPlan || !lastPlan.ok) {
        setStatus("Fix invalid inputs before copying checklist.");
        return;
      }
      copyText(P.formatPlainTextChecklist(lastPlan), "Copied plain-text checklist to clipboard.");
    });
  }
  var copyPromptBtn = byId("btn-copy-ai-prompt");
  if (copyPromptBtn) {
    copyPromptBtn.addEventListener("click", function () {
      if (!lastPlan || !lastPlan.ok) {
        setStatus("Fix invalid inputs before copying AI refinement prompt.");
        return;
      }
      copyText(
        P.formatAiRefinementPrompt(lastPlan),
        "Copied 6-line AI refinement prompt — paste into Stormlamp Chat."
      );
    });
  }

  /* ---- Wire Poka-Yoke Steppers, Provenance Toggle, Restore & Reset ---- */
  function syncChipGroupFromList(selector, attrName, list) {
    var btns = document.querySelectorAll(selector);
    for (var i = 0; i < btns.length; i++) {
      var active = list.indexOf(btns[i].getAttribute(attrName)) !== -1;
      btns[i].classList.toggle("active", active);
      btns[i].setAttribute("aria-pressed", active ? "true" : "false");
    }
  }

  function restoreSavedState() {
    var saved = safeStorageGet();
    if (!saved) {
      return;
    }
    if ([3, 14, 30, 60, 90].indexOf(Number(saved.days)) !== -1) {
      state.days = Number(saved.days);
      setActiveGroup("[data-days]", "data-days", state.days);
    }
    if (["breastfed", "formula", "mixed"].indexOf(saved.feeding) !== -1) {
      state.feeding = saved.feeding;
      setActiveGroup("[data-feeding]", "data-feeding", state.feeding);
    }
    if (["small", "medium", "large"].indexOf(saved.dogSize) !== -1) {
      state.dogSize = saved.dogSize;
      setActiveGroup("[data-dog-size]", "data-dog-size", state.dogSize);
    }
    if (["house", "apartment"].indexOf(saved.dwelling) !== -1) {
      state.dwelling = saved.dwelling;
      setActiveGroup("[data-dwelling]", "data-dwelling", state.dwelling);
    }
    var numMap = [
      ["prep-adults", saved.adults],
      ["prep-children", saved.children],
      ["prep-infants", saved.infants],
      ["prep-preg", saved.pregnantOrNursing],
      ["prep-dogs", saved.dogs],
      ["prep-cats", saved.cats]
    ];
    for (var nm = 0; nm < numMap.length; nm++) {
      var nEl = byId(numMap[nm][0]);
      if (
        nEl &&
        numMap[nm][1] !== undefined &&
        numMap[nm][1] !== null &&
        String(numMap[nm][1]).trim() !== ""
      ) {
        nEl.value = String(numMap[nm][1]);
      }
    }
    if (wellCb && typeof saved.privateWell === "boolean") {
      wellCb.checked = saved.privateWell;
    }
    if (Array.isArray(saved.hazards)) {
      state.hazards = saved.hazards.slice();
      syncChipGroupFromList("[data-hazard]", "data-hazard", state.hazards);
    }
    if (Array.isArray(saved.capabilities)) {
      state.capabilities = saved.capabilities.slice();
      syncChipGroupFromList("[data-cap]", "data-cap", state.capabilities);
    }
    if (Array.isArray(saved.medicalNeeds)) {
      state.medicalNeeds = saved.medicalNeeds.slice();
      syncChipGroupFromList("[data-med]", "data-med", state.medicalNeeds);
    }
    if (typeof saved.showProvenance === "boolean") {
      showProvenance = saved.showProvenance;
    }
    if (saved.checkedItems && typeof saved.checkedItems === "object") {
      var ckKeys = Object.keys(saved.checkedItems);
      for (var ck = 0; ck < ckKeys.length; ck++) {
        if (saved.checkedItems[ckKeys[ck]]) {
          checkedItems[ckKeys[ck]] = true;
        }
      }
    }
  }

  var stepBtnsAll = document.querySelectorAll("[data-step-for]");
  for (var sb = 0; sb < stepBtnsAll.length; sb++) {
    stepBtnsAll[sb].addEventListener("click", function () {
      var targetId = this.getAttribute("data-step-for");
      var delta = parseInt(this.getAttribute("data-step") || "0", 10);
      var target = byId(targetId);
      if (!target) {
        return;
      }
      var cur = parseInt(target.value || "0", 10);
      if (!Number.isFinite(cur)) {
        cur = 0;
      }
      var minAttr = parseInt(target.getAttribute("min") || "0", 10);
      var maxAttr = parseInt(target.getAttribute("max") || "20", 10);
      if (targetId === "prep-preg") {
        var aEl = byId("prep-adults");
        var aVal = aEl ? parseInt(aEl.value || "0", 10) || 0 : 0;
        maxAttr = Math.max(0, Math.min(20, aVal));
      }
      var next = Math.max(minAttr, Math.min(maxAttr, cur + delta));
      if (targetId === "prep-adults") {
        var infEl = byId("prep-infants");
        var chEl = byId("prep-children");
        var infV = infEl ? parseInt(infEl.value || "0", 10) || 0 : 0;
        var chV = chEl ? parseInt(chEl.value || "0", 10) || 0 : 0;
        if ((infV > 0 || chV === 0) && next < 1) {
          next = 1;
        }
      }
      if (targetId === "prep-infants" && next > 0) {
        var aEl2 = byId("prep-adults");
        if (aEl2 && (parseInt(aEl2.value || "0", 10) || 0) < 1) {
          aEl2.value = "1";
        }
      }
      target.value = String(next);
      renderPlan();
    });
  }

  var provToggleBtn = byId("btn-toggle-provenance");
  if (provToggleBtn) {
    provToggleBtn.addEventListener("click", function () {
      showProvenance = !showProvenance;
      applyProvenanceVisibility();
      persistState();
    });
  }

  var resetBtn = byId("btn-reset-prep");
  if (resetBtn) {
    resetBtn.addEventListener("click", function () {
      safeStorageClear();
      checkedItems = Object.create(null);
      showProvenance = false;
      state.days = 14;
      state.feeding = "breastfed";
      state.dogSize = "medium";
      state.dwelling = "house";
      state.hazards = [];
      state.capabilities = [];
      state.medicalNeeds = [];
      setActiveGroup("[data-days]", "data-days", 14);
      setActiveGroup("[data-feeding]", "data-feeding", "breastfed");
      setActiveGroup("[data-dog-size]", "data-dog-size", "medium");
      setActiveGroup("[data-dwelling]", "data-dwelling", "house");
      syncChipGroupFromList("[data-hazard]", "data-hazard", []);
      syncChipGroupFromList("[data-cap]", "data-cap", []);
      syncChipGroupFromList("[data-med]", "data-med", []);
      var defaults = [
        ["prep-adults", "2"],
        ["prep-children", "0"],
        ["prep-infants", "0"],
        ["prep-preg", "0"],
        ["prep-dogs", "0"],
        ["prep-cats", "0"]
      ];
      for (var df = 0; df < defaults.length; df++) {
        var dEl = byId(defaults[df][0]);
        if (dEl) {
          dEl.value = defaults[df][1];
        }
      }
      if (wellCb) {
        wellCb.checked = false;
      }
      applyProvenanceVisibility();
      renderPlan();
      setStatus("Reset saved profile and checkmarks to default.");
    });
  }

  restoreSavedState();
  applyProvenanceVisibility();
  renderPlan();
})();
"""


def _ref_link(href: str, label: str, *, secondary: bool = False) -> str:
    cls = "btn small secondary" if secondary else "btn small"
    return f'<a class="{cls}" href="{html.escape(href, quote=True)}">{html.escape(label)}</a>'


def _build_reference_bars(
    indexed_doc_ids: set[str] | None,
    indexed_doc_pages: dict[str, int] | None = None,
) -> dict[str, str]:
    docs = set(indexed_doc_ids) if indexed_doc_ids is not None else set()

    def _has_doc_page(doc_id: str, page: int) -> bool:
        if indexed_doc_pages is not None:
            if indexed_doc_ids is not None and doc_id not in docs:
                return False
            return indexed_doc_pages.get(doc_id, 0) >= page
        return doc_id in docs

    water_links = [
        _ref_link("/emergency/calc#water", "Open Water Chlorination Calculator"),
    ]
    if _has_doc_page("epa-emergency-water", 2):
        water_links.append(
            _ref_link(
                "/emergency/reader/epa-emergency-water/2",
                "Open EPA Water Disinfection Table (p. 2)",
                secondary=True,
            )
        )
    else:
        water_links.append(
            _ref_link(
                "/emergency/search?q=EPA+emergency+water+disinfection",
                "Search Manuals: EPA Water Disinfection",
                secondary=True,
            )
        )
    if _has_doc_page("fema-food-water-emergency", 1):
        water_links.append(
            _ref_link(
                "/emergency/reader/fema-food-water-emergency/1",
                "Open FEMA Food & Water Guide",
                secondary=True,
            )
        )
    else:
        water_links.append(
            _ref_link(
                "/emergency/search?q=FEMA+food+water+emergency+storage",
                "Search Manuals: FEMA Food & Water",
                secondary=True,
            )
        )

    food_links: list[str] = []
    if _has_doc_page("fema-food-water-emergency", 1):
        food_links.append(
            _ref_link(
                "/emergency/reader/fema-food-water-emergency/1",
                "Open FEMA Food & Water in an Emergency",
            )
        )
    else:
        food_links.append(
            _ref_link(
                "/emergency/search?q=FEMA+emergency+food+supply",
                "Search Manuals: Emergency Food Supply",
            )
        )
    if _has_doc_page("usda-home-canning-539", 1):
        food_links.append(
            _ref_link(
                "/emergency/reader/usda-home-canning-539/1",
                "Open USDA Home Canning Guide",
                secondary=True,
            )
        )
    else:
        food_links.append(
            _ref_link(
                "/emergency/search?q=USDA+pressure+canning+food+storage",
                "Search Manuals: USDA Home Canning",
                secondary=True,
            )
        )

    first_aid_links: list[str] = []
    if _has_doc_page("jts-pcc-cpg-91", 1):
        first_aid_links.append(
            _ref_link(
                "/emergency/reader/jts-pcc-cpg-91/1",
                "Open JTS Prolonged Casualty Care",
            )
        )
    else:
        first_aid_links.append(
            _ref_link(
                "/emergency/search?q=tourniquet+bleeding+control+hemorrhage",
                "Search Manuals: Bleeding Control",
            )
        )
    if _has_doc_page("msf-essential-drugs", 1):
        first_aid_links.append(
            _ref_link(
                "/emergency/reader/msf-essential-drugs/1",
                "Open MSF Essential Drugs",
                secondary=True,
            )
        )
    else:
        first_aid_links.append(
            _ref_link(
                "/emergency/search?q=essential+drugs+emergency+kit",
                "Search Manuals: Essential Drugs",
                secondary=True,
            )
        )
    first_aid_links.append(
        _ref_link("/emergency/calc#ors", "Open WHO ORS Calculator", secondary=True)
    )
    first_aid_links.append(
        _ref_link("/emergency/calc#dosing", "Open mg/kg Dosing Calculator", secondary=True)
    )

    power_links = [
        _ref_link("/emergency/calc#power", "Open Battery & Solar Autonomy Calculator"),
        _ref_link("/emergency/binder", "Open Printable Prep Cards", secondary=True),
    ]
    if _has_doc_page("dhs-nifog", 1):
        power_links.append(
            _ref_link(
                "/emergency/reader/dhs-nifog/1",
                "Open DHS NIFOG Radio Guide",
                secondary=True,
            )
        )
    else:
        power_links.append(
            _ref_link(
                "/emergency/search?q=emergency+radio+NOAA+frequencies",
                "Search Manuals: Emergency Comms",
                secondary=True,
            )
        )

    return {
        "water": "".join(water_links),
        "food": "".join(food_links),
        "first_aid": "".join(first_aid_links),
        "power": "".join(power_links),
    }


def render_prep_planner_page(
    indexed_doc_ids: set[str] | None = None,
    indexed_doc_pages: dict[str, int] | None = None,
) -> str:
    """Render the standalone, zero-CDN Household Prep & Supply Planner page."""
    refs = _build_reference_bars(indexed_doc_ids, indexed_doc_pages=indexed_doc_pages)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Stormlamp Household Prep &amp; Supply Planner (:8081 Zero-CDN)</title>
  <style>{_CSS}</style>
</head>
<body>
  <header class="site-hdr">
    <h1>HOUSEHOLD PREP &amp; SUPPLY PLANNER</h1>
    <div class="subtitle">
      Deterministic, 100% client-side, zero-CDN emergency supply planner. Keeps working
      offline over plain HTTP (:8081) even when WAN and AI servers are unavailable.
    </div>
    <nav class="navlinks" aria-label="Emergency portal navigation">
      <a href="/emergency">Emergency Search</a>
      <a href="/emergency/calc">Emergency Calculators</a>
      <a href="/emergency/binder">Printable Prep Cards</a>
      <a href="/emergency/maps">Offline Maps</a>
      <a href="/emergency/manuals">All Manuals</a>
      <a href="/kiwix/">Kiwix</a>
    </nav>
  </header>

  <main>
  <noscript>
    <div class="callout-danger" role="alert">
      <strong>JAVASCRIPT REQUIRED FOR INTERACTIVE PLANNER:</strong>
      This interactive Household Prep &amp; Supply Planner runs 100% client-side in your
      browser. Static zero-JS preparedness checklists and manuals remain available in
      <a href="/emergency/binder">Printable Prep Cards</a> and
      <a href="/emergency/manuals">All Emergency Manuals</a>.
    </div>
  </noscript>

  <!-- Sticky 1-Line Live Status Bar (Always Visible Above the Fold) -->
  <div id="prep-sticky-bar" class="sticky-bar" role="status" aria-live="polite">
    <div class="sticky-left">
      <span id="sticky-badge" class="sticky-badge">VIABLE</span>
      <span id="sticky-metrics" class="sticky-metrics">14d &middot; 28 gal &middot; 4,200 kcal/d</span>
    </div>
    <a class="sticky-jump" href="#out-verdict">Jump to plan &darr;</a>
  </div>

  <!-- Compact Collapsible Baselines & Provenance Legend -->
  <details class="baseline-banner" role="region" aria-label="Deterministic baselines notice">
    <summary>
      Authoritative Baselines &amp; Provenance Legend (FEMA/Red Cross, WHO/Sphere, USDA/HHS,
      CoTCCC/Stop the Bleed, FDA, EPA)
    </summary>
    <div style="margin-top: 0.45rem;">
      <strong>DETERMINISTIC AUTHORITATIVE BASELINES &middot; 100% CLIENT-SIDE OFFLINE:</strong>
      Calculations follow published agency standards with zero cloud calls and zero AI guesswork.
      Use <strong>Show Sources &amp; Provenance</strong> on the checklist below anytime to inspect
      line-by-line citations.
    </div>
    <div class="prov-legend">
      <span>Every number &amp; item is tagged:</span>
      <span class="prov-pill prov-authority">Authority</span>
      <span>Published agency standard</span>
      <span class="prov-pill prov-arithmetic">Arithmetic</span>
      <span>Exact math from your inputs</span>
      <span class="prov-pill prov-estimate">Estimate (Judgment)</span>
      <span>Practical weight / sizing heuristic</span>
    </div>
  </details>

  <div id="print-profile-summary" class="print-profile-summary"></div>

  <!-- Compact 7-Row Questionnaire -->
  <section class="prep-card" id="prep-questionnaire" aria-label="Household profile questionnaire">
    <div class="card-head">
      <h2>Household Profile (7 Quick Steps)</h2>
      <span class="card-tag">Updates Live Offline</span>
    </div>

    <!-- Row 1: Duration -->
    <div class="q-row">
      <div class="q-label">
        1. Target Duration <span class="q-hint">(1-click planning horizon)</span>
      </div>
      <div class="pill-row" role="group" aria-label="Planning duration">
        <button type="button" class="pill-btn" data-days="3" aria-pressed="false">3 days</button>
        <button type="button" class="pill-btn active" data-days="14"
          aria-pressed="true">14 days</button>
        <button type="button" class="pill-btn" data-days="30"
          aria-pressed="false">30 days</button>
        <button type="button" class="pill-btn" data-days="60"
          aria-pressed="false">60 days</button>
        <button type="button" class="pill-btn" data-days="90"
          aria-pressed="false">90 days</button>
      </div>
    </div>

    <!-- Row 2: People -->
    <div class="q-row">
      <div class="q-label">2. People</div>
      <div class="num-grid">
        <div class="field">
          <label for="prep-adults">Adults (13+)</label>
          <div class="stepper">
            <button type="button" class="step-btn" data-step-for="prep-adults" data-step="-1"
              aria-label="Decrease adults">&minus;</button>
            <input id="prep-adults" type="number" min="0" max="20" step="1" value="2"
              inputmode="numeric">
            <button type="button" class="step-btn" data-step-for="prep-adults" data-step="1"
              aria-label="Increase adults">+</button>
          </div>
        </div>
        <div class="field">
          <label for="prep-children">Children (1&ndash;12)</label>
          <div class="stepper">
            <button type="button" class="step-btn" data-step-for="prep-children" data-step="-1"
              aria-label="Decrease children">&minus;</button>
            <input id="prep-children" type="number" min="0" max="20" step="1" value="0"
              inputmode="numeric">
            <button type="button" class="step-btn" data-step-for="prep-children" data-step="1"
              aria-label="Increase children">+</button>
          </div>
        </div>
        <div class="field">
          <label for="prep-infants">Infants (&lt; 12 mo)</label>
          <div class="stepper">
            <button type="button" class="step-btn" data-step-for="prep-infants" data-step="-1"
              aria-label="Decrease infants">&minus;</button>
            <input id="prep-infants" type="number" min="0" max="10" step="1" value="0"
              inputmode="numeric">
            <button type="button" class="step-btn" data-step-for="prep-infants" data-step="1"
              aria-label="Increase infants">+</button>
          </div>
        </div>
        <div class="field">
          <label for="prep-preg">Pregnant or Nursing</label>
          <div class="stepper">
            <button type="button" class="step-btn" data-step-for="prep-preg" data-step="-1"
              aria-label="Decrease pregnant or nursing">&minus;</button>
            <input id="prep-preg" type="number" min="0" max="20" step="1" value="0"
              inputmode="numeric">
            <button type="button" class="step-btn" data-step-for="prep-preg" data-step="1"
              aria-label="Increase pregnant or nursing">+</button>
          </div>
          <span class="hint">Counted inside Adults above</span>
        </div>
      </div>
      <div id="prep-feeding-wrap" class="sub-reveal hidden">
        <div class="q-label">
          Infant Feeding Method <span class="q-hint">(shown when Infants &gt; 0)</span>
        </div>
        <div class="pill-row" role="group" aria-label="Infant feeding method">
          <button type="button" class="pill-btn active" data-feeding="breastfed"
            aria-pressed="true">Breastfed</button>
          <button type="button" class="pill-btn" data-feeding="formula"
            aria-pressed="false">Formula</button>
          <button type="button" class="pill-btn" data-feeding="mixed"
            aria-pressed="false">Mixed</button>
        </div>
      </div>
    </div>

    <!-- Row 3: Pets -->
    <div class="q-row">
      <div class="q-label">3. Pets</div>
      <div class="num-grid">
        <div class="field">
          <label for="prep-dogs">Dogs (0&ndash;10)</label>
          <div class="stepper">
            <button type="button" class="step-btn" data-step-for="prep-dogs" data-step="-1"
              aria-label="Decrease dogs">&minus;</button>
            <input id="prep-dogs" type="number" min="0" max="10" step="1" value="0"
              inputmode="numeric">
            <button type="button" class="step-btn" data-step-for="prep-dogs" data-step="1"
              aria-label="Increase dogs">+</button>
          </div>
        </div>
        <div class="field">
          <label for="prep-cats">Cats (0&ndash;10)</label>
          <div class="stepper">
            <button type="button" class="step-btn" data-step-for="prep-cats" data-step="-1"
              aria-label="Decrease cats">&minus;</button>
            <input id="prep-cats" type="number" min="0" max="10" step="1" value="0"
              inputmode="numeric">
            <button type="button" class="step-btn" data-step-for="prep-cats" data-step="1"
              aria-label="Increase cats">+</button>
          </div>
        </div>
      </div>
      <div id="prep-dog-size-wrap" class="sub-reveal hidden">
        <div class="q-label">
          Average Dog Size <span class="q-hint">(shown when Dogs &gt; 0)</span>
        </div>
        <div class="pill-row" role="group" aria-label="Average dog size">
          <button type="button" class="pill-btn" data-dog-size="small"
            aria-pressed="false">Small ~15 lb</button>
          <button type="button" class="pill-btn active" data-dog-size="medium"
            aria-pressed="true">Medium ~45 lb</button>
          <button type="button" class="pill-btn" data-dog-size="large"
            aria-pressed="false">Large ~80 lb</button>
        </div>
      </div>
    </div>

    <!-- Row 4: Dwelling & Water -->
    <div class="q-row">
      <div class="q-label">4. Dwelling &amp; Water Source</div>
      <div class="dwelling-row">
        <div class="pill-row" role="group" aria-label="Dwelling type">
          <button type="button" class="pill-btn active" data-dwelling="house"
            aria-pressed="true">House</button>
          <button type="button" class="pill-btn" data-dwelling="apartment"
            aria-pressed="false">Apartment / High-Rise</button>
        </div>
        <label class="check-label">
          <input id="prep-well" type="checkbox">
          <span>Private well (electric pump)</span>
        </label>
      </div>
    </div>

    <!-- Row 5: Regional Hazards -->
    <div class="q-row">
      <div class="q-label">
        5. Regional Hazards <span class="q-hint">(multi-select)</span>
      </div>
      <div class="pill-row" role="group" aria-label="Regional hazards">
        <button type="button" class="pill-btn hazard-chip" data-hazard="earthquake"
          aria-pressed="false">Earthquake</button>
        <button type="button" class="pill-btn hazard-chip" data-hazard="hurricane_flood"
          aria-pressed="false">Hurricane / Flood</button>
        <button type="button" class="pill-btn hazard-chip" data-hazard="wildfire_smoke"
          aria-pressed="false">Wildfire Smoke</button>
        <button type="button" class="pill-btn hazard-chip" data-hazard="extreme_cold"
          aria-pressed="false">Extreme Cold</button>
        <button type="button" class="pill-btn hazard-chip" data-hazard="extreme_heat"
          aria-pressed="false">Extreme Heat</button>
      </div>
    </div>

    <!-- Row 6: Grid-Down Capabilities -->
    <div class="q-row">
      <div class="q-label">
        6. What Works With the Grid Down?
        <span class="q-hint">(all OFF by default &mdash; select only what you have)</span>
      </div>
      <div class="pill-row" role="group" aria-label="Grid-down capabilities">
        <button type="button" class="pill-btn" data-cap="gas_range"
          aria-pressed="false">Gas Range (match-lit burners)</button>
        <button type="button" class="pill-btn" data-cap="outdoor_stove"
          aria-pressed="false">Outdoor Camp Stove / Grill</button>
        <button type="button" class="pill-btn" data-cap="wood_stove"
          aria-pressed="false">Wood Stove</button>
        <button type="button" class="pill-btn" data-cap="portable_battery"
          aria-pressed="false">Portable Battery</button>
        <button type="button" class="pill-btn" data-cap="solar_battery"
          aria-pressed="false">Solar + Battery</button>
        <button type="button" class="pill-btn" data-cap="generator"
          aria-pressed="false">Fuel Generator</button>
      </div>
    </div>

    <!-- Row 7: Medical & Access Needs -->
    <div class="q-row">
      <div class="q-label">
        7. Medical &amp; Access Needs <span class="q-hint">(multi-select)</span>
      </div>
      <div class="pill-row" role="group" aria-label="Medical and access needs">
        <button type="button" class="pill-btn med-chip" data-med="daily_rx_meds"
          aria-pressed="false">Daily Rx Meds</button>
        <button type="button" class="pill-btn med-chip" data-med="refrigerated_meds"
          aria-pressed="false">Refrigerated Meds (e.g. Insulin)</button>
        <button type="button" class="pill-btn med-chip" data-med="severe_allergies_asthma"
          aria-pressed="false">Severe Allergies / Asthma</button>
        <button type="button" class="pill-btn med-chip" data-med="powered_medical_device"
          aria-pressed="false">Powered Medical Device (CPAP / O2 / Mobility)</button>
      </div>
    </div>
  </section>

  <div id="prep-error-wrap" class="hidden" aria-live="assertive"></div>

  <div id="plan-output-wrap" class="hide-provenance">
  <!-- Compact Action-First Plan Toolbar -->
  <div class="plan-toolbar" aria-label="Checklist display and saved progress">
    <span id="prep-packed-progress" class="packed-badge">Packed: 0 / 0 checked</span>
    <div class="toolbar-actions">
      <button id="btn-toggle-provenance" type="button" class="toggle-chip" aria-pressed="false">
        Show Sources &amp; Provenance
      </button>
      <button id="btn-reset-prep" type="button" class="toggle-chip">
        Reset Saved Profile &amp; Checkmarks
      </button>
    </div>
  </div>

  <div id="out-verdict" aria-live="polite"></div>

  <!-- 1. Conflicts & Shortfalls / What Runs Out First -->
  <section class="prep-card" id="sec-conflicts" aria-live="polite">
    <div class="card-head">
      <h2>1. Critical Blockers, Safety Rules &amp; Failure Timeline</h2>
      <span class="card-tag">Act First</span>
    </div>
    <div id="out-conflicts"></div>
  </section>

  <!-- 2. Staged Action Roadmap -->
  <section class="prep-card" id="sec-stages" aria-live="polite">
    <div class="card-head">
      <h2>2. Staged Action Roadmap</h2>
      <span class="card-tag">Start With Stage 1</span>
    </div>
    <div id="out-stages"></div>
  </section>

  <!-- 3. Water Plan -->
  <section class="prep-card" id="sec-water" aria-live="polite">
    <div class="card-head">
      <h2>3. Water Storage &amp; Replenishment Plan</h2>
      <span class="card-tag">FEMA / WHO / Sphere</span>
    </div>
    <div id="out-water"></div>
    <div class="ref-bar">
      <span class="ref-label">Water Tools &amp; Manuals:</span>
      {refs["water"]}
    </div>
  </section>

  <!-- 4. Food & Cooking Plan -->
  <section class="prep-card" id="sec-food" aria-live="polite">
    <div class="card-head">
      <h2>4. Food &amp; Off-Grid Cooking Plan</h2>
      <span class="card-tag">USDA / UNHCR / WFP</span>
    </div>
    <div id="out-food"></div>
    <div class="ref-bar">
      <span class="ref-label">Food &amp; Preservation Manuals:</span>
      {refs["food"]}
    </div>
  </section>

  <!-- 5. Sanitation & Hygiene -->
  <section class="prep-card" id="sec-sanitation" aria-live="polite">
    <div class="card-head">
      <h2>5. Sanitation &amp; Hygiene Plan</h2>
      <span class="card-tag">Card B1 / CDC / Sphere</span>
    </div>
    <div id="out-sanitation"></div>
  </section>

  <!-- 6. Tiered First-Aid & Trauma Kit -->
  <section class="prep-card" id="sec-firstaid" aria-live="polite">
    <div class="card-head">
      <h2>6. Tiered First-Aid &amp; Trauma Kit</h2>
      <span class="card-tag">CoTCCC / Red Cross / Household</span>
    </div>
    <div id="out-firstaid"></div>
    <div class="ref-bar">
      <span class="ref-label">Clinical Tools &amp; Manuals:</span>
      {refs["first_aid"]}
    </div>
  </section>

  <!-- 7. Power, Air, Heat/Cool & Comms -->
  <section class="prep-card" id="sec-power" aria-live="polite">
    <div class="card-head">
      <h2>7. Power, Air, Heat/Cool &amp; Comms</h2>
      <span class="card-tag">Baseline + Hazard Modules</span>
    </div>
    <div id="out-power"></div>
    <div class="ref-bar">
      <span class="ref-label">Power &amp; Comms Tools:</span>
      {refs["power"]}
    </div>
  </section>
  </div>

  <!-- 7. Action Bar -->
  <section class="action-bar" id="sec-actions" aria-label="Checklist export and print actions">
    <button id="btn-print-plan" type="button" class="btn danger">
      Print Shopping &amp; Prep Checklist
    </button>
    <button id="btn-copy-checklist" type="button" class="btn">
      Copy Plain-Text Checklist
    </button>
    <button id="btn-copy-ai-prompt" type="button" class="btn secondary">
      Copy AI Refinement Prompt
    </button>
    <span class="privacy-cue">
      Local only until pasted &mdash; contains household counts &amp; medical flags;
      review before sharing with a cloud LLM.
    </span>
    <span id="prep-action-status" class="action-status" role="status" aria-live="polite"></span>
  </section>
  </main>

  <footer class="site-ftr">
    Stormlamp Offline Emergency Portal (:8081) &middot; Zero-CDN, Deterministic Household Prep
    Planner.
  </footer>

  <script id="stormlamp-prep-engine">
{_ENGINE_JS}
  </script>
  <script id="stormlamp-prep-ui">
{_UI_JS}
  </script>
</body>
</html>
"""
