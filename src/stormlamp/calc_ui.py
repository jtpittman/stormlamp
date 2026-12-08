"""Zero-CDN, mobile-first offline emergency calculators web UI (/emergency/calc).

Renders a self-contained HTML5 page with 100% inline CSS and pure client-side JS
so all five life-safety calculators plus a quick unit converter continue working
over plain HTTP (:8081) even when WAN, LLM, and LAN connectivity drop after load.
"""

from __future__ import annotations

import html

from stormlamp.ui_theme import BASE_THEME_CSS, render_site_header

_CSS = (
    BASE_THEME_CSS
    + """
  :root {
    --red: #991b1b;
    --red-dark: #7f1d1d;
    --red-bg: #fef2f2;
    --amber: #713f12;
    --amber-border: #eab308;
    --amber-bg: #fffbeb;
    --green: #166534;
    --green-border: #86efac;
    --green-bg: #f0fdf4;
    --blue: #1d3557;
    --border: #e4e1d9;
    --slate-bg: #f6f5f2;
    --card-bg: #ffffff;
  }
  .jump-bar {
    position: sticky;
    top: 0.5rem;
    z-index: 20;
    display: flex;
    gap: 0.35rem;
    flex-wrap: wrap;
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.45rem 0.55rem;
    margin-bottom: 0.9rem;
    box-shadow: 0 2px 8px rgba(24, 24, 27, 0.05);
  }
  .jump-link {
    display: inline-flex;
    align-items: center;
    min-height: 34px;
    padding: 0.25rem 0.65rem;
    border-radius: 7px;
    border: 1px solid var(--line);
    background: var(--subtle);
    color: var(--ink);
    text-decoration: none;
    font-weight: 600;
    font-size: 0.82rem;
    transition: background 0.1s, border-color 0.1s, color 0.1s;
  }
  .jump-link:hover, .jump-link:focus {
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-soft);
  }
  .jump-link.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }
  section.calc-card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 1rem 1.15rem;
    margin-bottom: 0.9rem;
    scroll-margin-top: 4.5rem;
  }
  section.calc-card:target,
  section.calc-card.calc-active {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.12);
  }
  .calc-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 0.5rem;
    flex-wrap: wrap;
    border-bottom: 1px solid var(--line);
    padding-bottom: 0.55rem;
    margin-bottom: 0.85rem;
  }
  .calc-head h2 {
    margin: 0;
    font-size: 1.05rem;
    font-weight: 700;
    color: var(--ink);
  }
  .calc-tag {
    font-size: 0.74rem;
    font-weight: 600;
    color: var(--muted);
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 5px;
    padding: 0.12rem 0.48rem;
  }
  .form-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 0.75rem;
    margin-bottom: 0.8rem;
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
  }
  .field label {
    font-weight: 600;
    font-size: 0.84rem;
    color: var(--ink);
  }
  .field .hint {
    font-size: 0.78rem;
    color: var(--muted);
  }
  input[type="number"],
  input[type="text"],
  select {
    width: 100%;
    min-height: 40px;
    padding: 0.45rem 0.65rem;
    font-size: 16px;
    color: var(--ink);
    background: var(--card);
    border: 1px solid var(--line-strong);
    border-radius: 7px;
  }
  input:focus, select:focus {
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14);
  }
  .input-row {
    display: flex;
    gap: 0.45rem;
    align-items: stretch;
  }
  .input-row > input {
    flex: 1 1 0%;
    width: auto;
    min-width: 0;
  }
  .input-row > select {
    flex: 0 0 auto;
    width: auto;
    min-width: 82px;
  }
  .input-row > .unit-word {
    align-self: center;
    flex: 0 0 auto;
    font-size: 0.86rem;
    font-weight: 600;
    color: var(--ink);
    white-space: nowrap;
  }
  .group-label {
    font-size: 0.84rem;
    font-weight: 700;
    color: var(--muted);
    margin: 0.2rem 0 0.45rem;
  }
  details.adv-fields {
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 0.35rem 0.7rem;
    margin-bottom: 0.6rem;
  }
  details.adv-fields > summary {
    cursor: pointer;
    font-weight: 600;
    font-size: 0.86rem;
    color: var(--accent);
    padding: 0.35rem 0;
  }
  details.adv-fields[open] > summary { margin-bottom: 0.5rem; }
  details.adv-fields .form-grid { margin-bottom: 0.45rem; }
  .check-group {
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    margin-bottom: 0.8rem;
  }
  .check-label {
    display: flex;
    align-items: flex-start;
    gap: 0.5rem;
    font-size: 0.88rem;
    font-weight: 500;
    color: var(--ink);
    cursor: pointer;
    min-height: 32px;
    padding: 0.15rem 0;
  }
  .check-label input[type="checkbox"] {
    width: 18px;
    height: 18px;
    margin-top: 0.12rem;
    flex: 0 0 auto;
    accent-color: var(--accent);
  }
  .chip-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
    margin: 0.35rem 0 0.7rem 0;
  }
  .chip-btn {
    min-height: 34px;
    padding: 0.25rem 0.65rem;
    font-size: 0.82rem;
    font-weight: 600;
    background: var(--card);
    color: var(--ink);
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    cursor: pointer;
  }
  .chip-btn:hover { border-color: var(--accent); color: var(--accent); }
  .chip-btn.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }
  .mode-tabs {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
    margin-bottom: 0.65rem;
  }
  .btn.secondary {
    background: var(--card);
    color: var(--ink);
    border: 1px solid var(--line-strong);
  }
  .btn.secondary:hover {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent);
  }
  .btn.small {
    min-height: 32px;
    font-size: 0.8rem;
    padding: 0.22rem 0.6rem;
  }
  .dev-toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    margin-bottom: 0.35rem;
  }
  .dev-toolbar > label {
    font-weight: 600;
    font-size: 0.84rem;
    color: var(--ink);
  }
  .dev-table {
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
    margin-bottom: 0.55rem;
  }
  .dev-head,
  .dev-row {
    display: grid;
    grid-template-columns: minmax(140px, 1.8fr) 88px 88px 116px 76px 36px;
    gap: 0.45rem;
    align-items: center;
  }
  .dev-head {
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
    padding: 0 0.1rem;
  }
  .dev-head > span:nth-child(5) { text-align: right; }
  .dev-lbl { display: none; }
  .dev-c-wh { text-align: right; }
  .dev-wh {
    font-size: 0.86rem;
    font-weight: 700;
    color: var(--ink);
    white-space: nowrap;
  }
  .dev-rm {
    min-height: 36px;
    width: 36px;
    padding: 0;
    font-size: 1.15rem;
    line-height: 1;
    color: var(--muted);
    background: var(--card);
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    cursor: pointer;
  }
  .dev-rm:hover {
    color: var(--brand);
    border-color: var(--brand);
    background: var(--danger-bg);
  }
  @media (max-width: 620px) {
    .dev-head { display: none; }
    .dev-row {
      grid-template-columns: 1fr 1fr 1fr 36px;
      gap: 0.38rem;
      background: var(--subtle);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 0.5rem;
    }
    .dev-lbl {
      display: block;
      font-size: 0.69rem;
      font-weight: 600;
      color: var(--muted);
      margin-bottom: 0.12rem;
    }
    .dev-c-name { grid-column: 1 / 3; grid-row: 1; }
    .dev-c-wh {
      grid-column: 3 / 4;
      grid-row: 1;
      align-self: end;
      padding-bottom: 0.45rem;
    }
    .dev-c-rm {
      grid-column: 4 / 5;
      grid-row: 1;
      align-self: end;
    }
    .dev-c-w { grid-column: 1 / 2; grid-row: 2; }
    .dev-c-h { grid-column: 2 / 3; grid-row: 2; }
    .dev-c-port { grid-column: 3 / 5; grid-row: 2; }
  }
  .result-box {
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 0.85rem;
    margin-top: 0.7rem;
  }
  .stat-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 0.55rem;
    margin-bottom: 0.6rem;
  }
  .stat {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 0.6rem 0.75rem;
  }
  .stat-label {
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
  }
  .stat-value {
    font-size: 1.25rem;
    font-weight: 700;
    color: var(--ink);
    margin-top: 0.15rem;
  }
  .stat-sub {
    font-size: 0.8rem;
    color: var(--muted);
    margin-top: 0.12rem;
  }
  .stat-note {
    font-size: 0.8rem;
    color: var(--muted);
    margin: 0 0 0.6rem;
  }
  .stat.ok {
    border-color: var(--ok-line);
    background: var(--ok-bg);
  }
  .stat.ok .stat-value { color: var(--ok); }
  .stat.danger {
    border-color: #fecaca;
    background: var(--danger-bg);
  }
  .stat.danger .stat-value { color: var(--brand); }
  .badge-row {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
    margin-bottom: 0.55rem;
  }
  .flag-badge {
    display: inline-block;
    padding: 0.18rem 0.55rem;
    border-radius: 5px;
    font-size: 0.74rem;
    font-weight: 700;
    letter-spacing: 0.03em;
    text-transform: uppercase;
  }
  .flag-badge.danger { background: var(--brand); color: #ffffff; }
  .flag-badge.warn { background: #d97706; color: #ffffff; }
  .flag-badge.ok { background: var(--ok); color: #ffffff; }
  .callout-danger {
    background: var(--danger-bg);
    border: 1px solid #fecaca;
    border-left: 3px solid var(--danger-line);
    border-radius: 7px;
    padding: 0.6rem 0.8rem;
    margin: 0.55rem 0;
    font-size: 0.85rem;
    color: var(--danger-ink);
  }
  .callout-danger strong { color: var(--brand); }
  .callout-warn {
    background: var(--warn-bg);
    border: 1px solid #f5d87d;
    border-left: 3px solid var(--warn-line);
    border-radius: 7px;
    padding: 0.6rem 0.8rem;
    margin: 0.55rem 0;
    font-size: 0.85rem;
    color: var(--warn-ink);
  }
  .callout-warn strong { color: var(--warn-ink); }
  .callout-info {
    background: var(--accent-soft);
    border: 1px solid #cbd9ec;
    border-left: 3px solid var(--accent);
    border-radius: 7px;
    padding: 0.55rem 0.8rem;
    margin: 0.55rem 0;
    font-size: 0.85rem;
    color: var(--ink);
  }
  .callout-list {
    margin: 0.3rem 0 0 0;
    padding-left: 1.15rem;
  }
  .callout-list li { margin: 0.2rem 0; }
  .timer-box {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    flex-wrap: wrap;
    background: var(--card);
    border: 1px solid var(--line-strong);
    border-radius: 8px;
    padding: 0.7rem 0.9rem;
    margin-top: 0.7rem;
  }
  .timer-display {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 1.75rem;
    font-weight: 700;
    color: var(--ink);
    letter-spacing: 0.03em;
  }
  .timer-status {
    font-size: 0.82rem;
    font-weight: 600;
    color: var(--muted);
  }
  .timer-status.done { color: var(--ok); }
  .timer-status.warn { color: var(--warn-ink); }
  .btn:disabled { opacity: 0.45; cursor: not-allowed; }
  .unit-msg-err {
    color: var(--brand);
    font-weight: 600;
    font-size: 0.84rem;
    margin-bottom: 0.5rem;
  }
  .unit-msg-info {
    color: var(--accent);
    font-weight: 600;
    font-size: 0.84rem;
    margin-bottom: 0.5rem;
  }
  .timer-controls {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
  }
  .ref-bar {
    display: flex;
    gap: 0.35rem 0.75rem;
    flex-wrap: wrap;
    align-items: center;
    margin-top: 0.8rem;
    padding-top: 0.65rem;
    border-top: 1px solid var(--line);
    font-size: 0.82rem;
  }
  .ref-label {
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--muted);
  }
  .ref-link {
    color: var(--accent);
    font-weight: 600;
    text-decoration: none;
  }
  .ref-link:hover { text-decoration: underline; }
  .ref-note { color: var(--muted); font-size: 0.79rem; }
  .hidden { display: none !important; }
  .unit-pair {
    display: grid;
    grid-template-columns: 1fr auto 1fr;
    gap: 0.5rem;
    align-items: end;
    margin-bottom: 0.75rem;
  }
  .unit-arrow {
    font-size: 1.15rem;
    font-weight: 700;
    color: var(--muted);
    padding-bottom: 0.5rem;
    text-align: center;
  }
  .ref-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.85rem;
    margin-top: 0.6rem;
  }
  .ref-table th, .ref-table td {
    border-bottom: 1px solid var(--line);
    padding: 0.4rem 0.55rem;
    text-align: left;
  }
  .ref-table th {
    background: var(--subtle);
    font-size: 0.74rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--muted);
  }
  footer.site-ftr {
    margin-top: 0.8rem;
    padding: 0.65rem 0.2rem;
    font-size: 0.8rem;
    color: var(--muted);
    text-align: center;
  }
  /* Phones: keep all six plain-English jump links visible in two compact rows so
     nothing clips off-screen to the right. */
  @media (max-width: 640px) {
    .jump-bar {
      top: 0;
      flex-wrap: wrap;
      gap: 0.24rem;
      padding: 0.35rem 0.4rem;
      border-radius: 0 0 var(--radius) var(--radius);
    }
    .jump-link {
      min-height: 30px;
      padding: 0.18rem 0.42rem;
      font-size: 0.74rem;
    }
    section.calc-card { scroll-margin-top: 5.2rem; }
  }
  @media (max-width: 560px) {
    section.calc-card { padding: 0.8rem 0.85rem; }
    .unit-pair { grid-template-columns: 1fr; }
    .unit-arrow { display: none; }
  }
  @media print {
    body { background: #ffffff; padding: 0; color: #000000; }
    .wrap { max-width: 100%; padding: 0; }
    .navlinks, .jump-bar, .timer-controls, .chip-row, .ref-bar { display: none !important; }
    section.calc-card {
      break-inside: avoid;
      border: 1.5px solid #000000;
      box-shadow: none;
    }
    .callout-danger {
      border: 1.5px solid #000000;
      background: #ffffff;
    }
  }
"""
)


_ENGINE_JS = """(function (root) {
  "use strict";

  var VOLUME_TO_L = {
    L: 1.0,
    mL: 0.001,
    qt: 0.946352946,
    gal: 3.785411784,
    cup: 0.2365882365
  };

  var LB_TO_KG = 0.45359237;
  var M_TO_FT = 1.0 / 0.3048;
  var TSP_TO_ML = 4.92892159375;
  var EPS = 1e-9;

  var KITCHEN_TSP_STEPS = [
    { val: 0, label: "" },
    { val: 1 / 8, label: "1/8" },
    { val: 1 / 4, label: "1/4" },
    { val: 1 / 3, label: "1/3" },
    { val: 1 / 2, label: "1/2" },
    { val: 2 / 3, label: "2/3" },
    { val: 3 / 4, label: "3/4" },
    { val: 1, label: "1" }
  ];

  function isValidNumber(v) {
    return typeof v === "number" && Number.isFinite(v);
  }

  function parseRequiredNum(raw) {
    if (raw === null || raw === undefined) {
      return NaN;
    }
    if (typeof raw === "string") {
      var trimmed = raw.trim();
      if (trimmed === "") {
        return NaN;
      }
      var parsed = Number(trimmed);
      return isValidNumber(parsed) ? parsed : NaN;
    }
    if (typeof raw === "number") {
      return isValidNumber(raw) ? raw : NaN;
    }
    return NaN;
  }

  function parseOptionalNum(raw) {
    if (raw === null || raw === undefined) {
      return null;
    }
    if (typeof raw === "string") {
      var trimmed = raw.trim();
      if (trimmed === "") {
        return null;
      }
      var parsed = Number(trimmed);
      return isValidNumber(parsed) ? parsed : NaN;
    }
    if (typeof raw === "number") {
      return isValidNumber(raw) ? raw : NaN;
    }
    return NaN;
  }

  function gcd(a, b) {
    var x = Math.abs(a);
    var y = Math.abs(b);
    while (y !== 0) {
      var t = y;
      y = x % y;
      x = t;
    }
    return x || 1;
  }

  function formatTspFraction(tsp) {
    if (!isValidNumber(tsp) || tsp < 0.10) {
      return null;
    }
    var whole = Math.floor(tsp + EPS);
    var frac = tsp - whole;
    if (frac < EPS) {
      frac = 0;
    }
    var chosen = KITCHEN_TSP_STEPS[KITCHEN_TSP_STEPS.length - 1];
    for (var i = 0; i < KITCHEN_TSP_STEPS.length; i++) {
      if (KITCHEN_TSP_STEPS[i].val + EPS >= frac) {
        chosen = KITCHEN_TSP_STEPS[i];
        break;
      }
    }
    if (chosen.val === 1) {
      whole += 1;
      return "~" + whole + " tsp";
    }
    if (chosen.val === 0) {
      return "~" + whole + " tsp";
    }
    return whole > 0
      ? "~" + whole + " " + chosen.label + " tsp"
      : "~" + chosen.label + " tsp";
  }

  function formatSaltTspDown(tsp) {
    if (!isValidNumber(tsp) || tsp < 0.125 - EPS) {
      return null;
    }
    var eighths = Math.floor(tsp * 8 + EPS);
    if (eighths <= 0) {
      return null;
    }
    var whole = Math.floor(eighths / 8);
    var rem = eighths % 8;
    if (rem === 0) {
      return whole + " level tsp";
    }
    var d = gcd(rem, 8);
    var frac = (rem / d) + "/" + (8 / d);
    return whole > 0
      ? whole + " " + frac + " level tsp"
      : frac + " level tsp";
  }

  function formatDoseSigFigs(val, roundDown) {
    if (!isValidNumber(val)) {
      return "--";
    }
    if (val === 0) {
      return "0";
    }
    var sign = val < 0 ? "-" : "";
    var abs = Math.abs(val);
    var exp = Math.floor(Math.log10(abs));
    var decimals;
    if (abs >= 10) {
      decimals = 1;
    } else if (abs >= 1) {
      decimals = 2;
    } else {
      decimals = Math.min(8, Math.max(3, 2 - exp));
    }
    var scale = Math.pow(10, decimals);
    var scaled = roundDown
      ? Math.floor(abs * scale + EPS) / scale
      : Math.round(abs * scale) / scale;
    var text = scaled.toFixed(decimals)
      .replace(/(\\.\\d*?[1-9])0+$/, "$1")
      .replace(/\\.0+$/, "");
    if (text === "0" || text === "-0") {
      return "0";
    }
    return sign + text;
  }

  function calcTimerRemainingSeconds(deadlineMs, nowMs) {
    if (!isValidNumber(deadlineMs) || !isValidNumber(nowMs)) {
      return 0;
    }
    var remainingMs = deadlineMs - nowMs;
    if (remainingMs <= 0) {
      return 0;
    }
    return Math.ceil(remainingMs / 1000);
  }

  function calcWaterChlorination(opts) {
    var volume = parseRequiredNum(opts && opts.volume);
    var unit = String((opts && opts.unit) || "gal");
    var bleachPct = parseRequiredNum(opts && opts.bleachPct);
    var cloudy = Boolean(opts && opts.cloudy);
    var coldWater = Boolean(opts && opts.coldWater);

    if (!isValidNumber(volume) || volume <= 0) {
      return { ok: false, error: "Enter a positive water volume." };
    }
    var factor = VOLUME_TO_L[unit];
    if (!isValidNumber(factor) || unit === "cup") {
      return { ok: false, error: "Unsupported volume unit: " + unit };
    }
    if (!isValidNumber(bleachPct) || bleachPct < 1.0 || bleachPct > 12.5) {
      return {
        ok: false,
        error: "Bleach concentration must be between 1.0% and 12.5% NaOCl."
      };
    }

    var liters = volume * factor;
    if (liters < 0.25 - EPS) {
      return {
        ok: false,
        error: "Batch volume is too small (< 0.25 L / ~1 cup) for safe whole-drop " +
          "bleach dosing. Disinfect at least 1 quart / 1 liter at a time to avoid " +
          "dangerous over-chlorination."
      };
    }
    if (liters > 1000.0 + EPS) {
      return {
        ok: false,
        error: "Batch volume exceeds 1,000 L (~264 gal). Split into batches of " +
          "1,000 L or less or use bulk disinfection tables."
      };
    }

    var multiplier = (cloudy || coldWater) ? 2 : 1;
    var baseDropsPerL = 2.0 * (6.0 / bleachPct);
    var clearExact = liters * baseDropsPerL;
    var clearDrops = Math.max(1, Math.ceil(clearExact - EPS));
    var drops = clearDrops * multiplier;
    var rawDrops = clearExact * multiplier;
    var ml = drops * 0.05;
    var tsp = ml / TSP_TO_ML;
    var tspFraction = formatTspFraction(tsp);
    var estPpm = (ml * bleachPct * 10.0) / liters;
    var waitMinutes = coldWater ? 60 : 30;

    var warnings = [
      "Cloth / coffee-filter prefiltration removes sediment ONLY and does NOT remove " +
        "Cryptosporidium cysts — boil water or use a certified <= 1 micron absolute " +
        "(NSF 53 / NSF 58) filter. Chlorine does NOT remove chemical, fuel, or " +
        "heavy-metal contamination.",
      "Use PLAIN UNSCENTED household sodium hypochlorite (NaOCl) bleach ONLY " +
        "(no scents, splashless, gel, color-safe, or added cleaners). NEVER mix bleach " +
        "with ammonia, vinegar, or any acid (releases lethal toxic gas).",
      "Smell check after waiting: water must have a slight chlorine odor. If absent, " +
        "repeat the dose ONCE and wait another 15 minutes — if STILL no chlorine odor, " +
        "DO NOT DRINK (discard or treat by boiling).",
      "Bleach degrades over time (heat/light; ~1 year shelf life) — check bottle date " +
        "and verify % NaOCl on the label.",
      "Rolling boil alternative (EPA): bring clear water to a rolling boil for 1 minute " +
        "(3 minutes above 5,000 ft / 1,524 m; note CDC uses 6,500 ft)."
    ];
    if (coldWater) {
      warnings.unshift(
        "Very cold water (< 50\u00b0F / 10\u00b0C): EPA doubles the bleach dose for " +
          "very cold water. Wait 60 minutes (conservative cold-water margin; EPA " +
          "baseline is 30 min)."
      );
    }
    if (cloudy) {
      warnings.unshift(
        "Cloudy / colored / turbid water: pre-filter through a clean cloth, paper towel, " +
          "or coffee filter (or let settle and draw off clear water) first, then add " +
          "this DOUBLED bleach dose."
      );
    }
    if (bleachPct < 5.0 || bleachPct > 8.5) {
      warnings.push(
        "Non-standard strength entered: standard household bleach is typically 5.25% " +
          "to 8.25% NaOCl. Double-check the bottle label before dosing."
      );
    }

    return {
      ok: true,
      liters: liters,
      bleachPct: bleachPct,
      cloudy: cloudy,
      coldWater: coldWater,
      multiplier: multiplier,
      baseDropsPerL: baseDropsPerL,
      clearExact: clearExact,
      clearDrops: clearDrops,
      rawDrops: rawDrops,
      drops: drops,
      ml: ml,
      tsp: tsp,
      tspFraction: tspFraction,
      estPpm: estPpm,
      waitMinutes: waitMinutes,
      warnings: warnings
    };
  }

  function calcOrs(opts) {
    var volume = parseRequiredNum(opts && opts.volume);
    var unit = String((opts && opts.unit) || "L");
    if (!isValidNumber(volume) || volume <= 0) {
      return { ok: false, error: "Enter a positive safe-water volume." };
    }
    var factor = VOLUME_TO_L[unit];
    if (!isValidNumber(factor)) {
      return { ok: false, error: "Unsupported volume unit: " + unit };
    }

    var liters = volume * factor;
    if (liters < 0.25 - EPS) {
      return {
        ok: false,
        error: "Batch too small (< 0.25 L) to measure salt safely without risking " +
          "dangerous hypernatremia. Mix a full 1 Liter batch and discard unused " +
          "solution after 24 hours."
      };
    }
    if (liters > 100.0 + EPS) {
      return {
        ok: false,
        error: "Batch volume exceeds 100 L. Mix smaller batches and discard unused " +
          "solution after 24 hours."
      };
    }

    var sugarTsp = 6.0 * liters;
    var sugarGrams = 30.0 * liters;
    var saltTsp = 0.5 * liters;
    var saltGrams = 2.5 * liters;
    var saltTspPractical = formatSaltTspDown(saltTsp);

    var smallBatchWarning = liters < 0.5 - EPS;
    var largeBatchWarning = liters > 10.0 + EPS;
    var alerts = [];
    if (smallBatchWarning) {
      alerts.push(
        "SMALL BATCH RISK (< 0.5 L): Measuring less than 1/4 tsp salt by eye risks " +
          "dangerous hypernatremia (salt toxicity). Mix a full 1 L batch instead and " +
          "discard unused solution after 24 hours."
      );
    }
    if (largeBatchWarning) {
      alerts.push(
        "LARGE BATCH WARNING (> 10 L): Homemade ORS spoils quickly and MUST be " +
          "discarded after 24 hours."
      );
    }

    var mandatoryWarnings = [
      "Use exact LEVEL teaspoons only (scrape flat with a knife; never heaped spoons). " +
        "WHO Annex 12 equivalents: 6 level tsp sugar (30 g) + 0.5 level tsp salt (2.5 g) " +
        "per 1 Liter safe water.",
      "Secondary taste check (AFTER exact level-spoon measurement): solution must taste " +
        "NO saltier than tears. If it tastes saltier than tears, discard and remake.",
      "DO NOT use honey for infants under 12 months (infant botulism risk).",
      "Mix with safe (boiled & cooled or disinfected) water only. Discard after 24 hours."
    ];

    return {
      ok: true,
      liters: liters,
      sugarTsp: sugarTsp,
      sugarGrams: sugarGrams,
      saltTsp: saltTsp,
      saltGrams: saltGrams,
      saltTspPractical: saltTspPractical,
      smallBatchWarning: smallBatchWarning,
      largeBatchWarning: largeBatchWarning,
      alerts: alerts,
      mandatoryWarnings: mandatoryWarnings
    };
  }

  function calcWeightBasedDose(opts) {
    var weight = parseRequiredNum(opts && opts.weight);
    var weightUnit = String((opts && opts.weightUnit) || "kg");
    var mgPerKg = parseRequiredNum(opts && opts.mgPerKg);

    if (!isValidNumber(weight) || weight <= 0) {
      return { ok: false, error: "Enter a positive patient weight." };
    }
    if (weightUnit !== "kg" && weightUnit !== "lb") {
      return { ok: false, error: "Weight unit must be kg or lb." };
    }
    var weightKg = weightUnit === "lb" ? weight * LB_TO_KG : weight;
    if (weightKg < 0.5 - EPS || weightKg > 500.0 + EPS) {
      return {
        ok: false,
        error: "Patient weight must be between 0.5 kg and 500 kg (double-check kg vs lb)."
      };
    }
    if (!isValidNumber(mgPerKg) || mgPerKg <= 0 || mgPerKg > 10000.0) {
      return {
        ok: false,
        error: "Dose (mg/kg) must be greater than 0 and at most 10,000 mg/kg."
      };
    }

    var maxSingleMg = parseOptionalNum(opts && opts.maxSingleMg);
    if (maxSingleMg !== null &&
        (!isValidNumber(maxSingleMg) || maxSingleMg <= 0 || maxSingleMg > 1e7)) {
      return {
        ok: false,
        error: "Max single dose (mg) must be greater than 0 and at most 10,000,000 mg."
      };
    }

    var suspMg = parseOptionalNum(opts && opts.suspMg);
    var suspMl = parseOptionalNum(opts && opts.suspMl);
    if ((suspMg !== null) !== (suspMl !== null)) {
      return {
        ok: false,
        error: "Enter both suspension mg and mL (or leave both blank)."
      };
    }
    if (suspMg !== null && (
      !isValidNumber(suspMg) || suspMg <= 0 || suspMg > 1e6 ||
      !isValidNumber(suspMl) || suspMl <= 0 || suspMl > 1e4
    )) {
      return {
        ok: false,
        error: "Suspension strength must satisfy 0 < mg <= 1,000,000 and 0 < mL <= 10,000."
      };
    }

    var dosesPerDay = parseOptionalNum(opts && opts.dosesPerDay);
    if (dosesPerDay !== null && (
      !isValidNumber(dosesPerDay) || !Number.isInteger(dosesPerDay) ||
      dosesPerDay < 1 || dosesPerDay > 24
    )) {
      return {
        ok: false,
        error: "Doses per day must be a whole integer between 1 and 24."
      };
    }

    var maxDailyMg = parseOptionalNum(opts && opts.maxDailyMg);
    if (maxDailyMg !== null &&
        (!isValidNumber(maxDailyMg) || maxDailyMg <= 0 || maxDailyMg > 1e7)) {
      return {
        ok: false,
        error: "Max daily dose (mg) must be greater than 0 and at most 10,000,000 mg."
      };
    }

    var rawSingleMg = weightKg * mgPerKg;
    var singleDoseCapApplied = maxSingleMg !== null && rawSingleMg > maxSingleMg + EPS;
    var singleMg = singleDoseCapApplied ? maxSingleMg : rawSingleMg;

    var concentrationMgPerMl = null;
    var singleMl = null;
    if (suspMg !== null && suspMl !== null) {
      concentrationMgPerMl = suspMg / suspMl;
      singleMl = singleMg / concentrationMgPerMl;
    }

    var dailyMg = dosesPerDay !== null ? singleMg * dosesPerDay : null;
    var dailyMl = (dosesPerDay !== null && singleMl !== null)
      ? singleMl * dosesPerDay
      : null;
    var maxPerDoseForDailyCap = (maxDailyMg !== null && dosesPerDay !== null)
      ? (maxDailyMg / dosesPerDay)
      : null;

    var exceedsMaxDaily = false;
    if (maxDailyMg !== null) {
      if (dailyMg !== null) {
        exceedsMaxDaily = dailyMg > maxDailyMg + EPS;
      } else {
        exceedsMaxDaily = singleMg > maxDailyMg + EPS;
      }
    }
    var scheduleValid = !exceedsMaxDaily;

    var weightOutOfRange = weightKg < 1.5 || weightKg > 200.0;
    var volumeHighWarning = singleMl !== null && singleMl > 30.0;
    var unmeasurableVolumeWarning = singleMl !== null && singleMl < 0.1;
    var volumeLowWarning = singleMl !== null && singleMl < 0.2;

    var warnings = [];
    if (weightOutOfRange) {
      warnings.push(
        "WEIGHT SANITY CHECK: " + weightKg.toFixed(2) +
          " kg is outside 1.5-200 kg. Double-check kg vs lb selection!"
      );
    }
    if (singleDoseCapApplied) {
      warnings.push(
        "SINGLE-DOSE CAP APPLIED: Calculated " + formatDoseSigFigs(rawSingleMg, false) +
          " mg exceeded max single dose and was capped to " +
          formatDoseSigFigs(maxSingleMg, true) + " mg."
      );
    }
    if (exceedsMaxDaily) {
      if (dailyMg !== null && maxPerDoseForDailyCap !== null) {
        warnings.push(
          "EXCEEDS MAX DAILY DOSE: Total " + formatDoseSigFigs(dailyMg, false) +
            " mg/day exceeds max daily limit of " + formatDoseSigFigs(maxDailyMg, true) +
            " mg/day (max <= " + formatDoseSigFigs(maxPerDoseForDailyCap, true) +
            " mg/dose at " + dosesPerDay + "x/day). Reduce dose or frequency per manual."
        );
      } else {
        warnings.push(
          "EXCEEDS MAX DAILY DOSE: Even a SINGLE dose of " +
            formatDoseSigFigs(singleMg, false) + " mg exceeds the max daily limit of " +
            formatDoseSigFigs(maxDailyMg, true) + " mg/day. Do NOT give without " +
            "re-verifying the manual dose."
        );
      }
    }
    if (volumeHighWarning) {
      warnings.push(
        "HIGH LIQUID VOLUME (> 30 mL): Calculated single dose is " +
          formatDoseSigFigs(singleMl, false) + " mL. Re-check bottle mg/mL and patient weight."
      );
    }
    if (unmeasurableVolumeWarning) {
      warnings.push(
        "UNMEASURABLE LIQUID VOLUME (< 0.1 mL): Calculated single dose is " +
          formatDoseSigFigs(singleMl, true) + " mL, which CANNOT be measured reliably " +
          "with a standard oral syringe. Re-check concentration, weight, and consider " +
          "a lower-concentration formulation."
      );
    } else if (volumeLowWarning) {
      warnings.push(
        "VERY SMALL LIQUID VOLUME (< 0.2 mL): Calculated single dose is " +
          formatDoseSigFigs(singleMl, true) + " mL. Requires a precision 1 mL oral " +
          "syringe; re-check concentration and weight."
      );
    }

    return {
      ok: true,
      weightKg: weightKg,
      mgPerKg: mgPerKg,
      rawSingleMg: rawSingleMg,
      singleMg: singleMg,
      singleDoseCapApplied: singleDoseCapApplied,
      concentrationMgPerMl: concentrationMgPerMl,
      singleMl: singleMl,
      dosesPerDay: dosesPerDay,
      dailyMg: dailyMg,
      dailyMl: dailyMl,
      maxSingleMg: maxSingleMg,
      maxDailyMg: maxDailyMg,
      maxPerDoseForDailyCap: maxPerDoseForDailyCap,
      exceedsMaxDaily: exceedsMaxDaily,
      scheduleValid: scheduleValid,
      weightOutOfRange: weightOutOfRange,
      volumeHighWarning: volumeHighWarning,
      volumeLowWarning: volumeLowWarning,
      unmeasurableVolumeWarning: unmeasurableVolumeWarning,
      warnings: warnings
    };
  }

  function calcCanningAltitude(opts) {
    var rawElev = opts ? opts.elevation : undefined;
    if (rawElev === null || rawElev === undefined ||
        (typeof rawElev === "string" && rawElev.trim() === "")) {
      return { ok: false, error: "Enter your elevation (0 for sea level)." };
    }
    var elevation = parseRequiredNum(rawElev);
    if (!isValidNumber(elevation)) {
      return { ok: false, error: "Enter a numeric elevation (0 for sea level)." };
    }
    var elevationUnit = String((opts && opts.elevationUnit) || "ft");
    var method = String((opts && opts.method) || "dial");

    if (elevationUnit !== "ft" && elevationUnit !== "m") {
      return { ok: false, error: "Elevation unit must be ft or m." };
    }
    if (method !== "dial" && method !== "weighted" && method !== "water_bath") {
      return { ok: false, error: "Unsupported canning method: " + method };
    }

    var altFt = elevationUnit === "m" ? elevation * M_TO_FT : elevation;
    var altM = elevationUnit === "m" ? elevation : elevation / M_TO_FT;
    if (altFt < -300 - EPS || altFt > 20000 + EPS) {
      return {
        ok: false,
        error: "Elevation must be between -300 ft and 20,000 ft (-91 m to 6,096 m)."
      };
    }

    var baseMinutes = null;
    if (method === "water_bath") {
      baseMinutes = parseRequiredNum(opts && opts.baseMinutes);
      if (!isValidNumber(baseMinutes) || !Number.isInteger(baseMinutes) ||
          baseMinutes < 1 || baseMinutes > 600) {
        return {
          ok: false,
          error: "Enter your recipe sea-level water-bath processing time " +
            "(whole integer 1 to 600 minutes)."
        };
      }
    }

    var exceedsUsdaTable = altFt > 10000 + EPS;
    var psi = null;
    var addMinutes = null;
    var totalWaterBathMinutes = null;
    var warnings = [];

    if (altFt < 0) {
      warnings.push("Below sea level elevation treated using sea-level table row.");
    }

    if (method === "dial") {
      if (altFt <= 2000 + EPS) {
        psi = 11;
      } else if (altFt <= 4000 + EPS) {
        psi = 12;
      } else if (altFt <= 6000 + EPS) {
        psi = 13;
      } else if (altFt <= 8000 + EPS) {
        psi = 14;
      } else if (altFt <= 10000 + EPS) {
        psi = 15;
      } else {
        warnings.push(
          "EXCEEDS CALCULATOR SUPPORT LIMIT (> 10,000 ft): 10,000 ft is this " +
            "calculator's support limit; standard USDA AIB 539 dial-gauge pressure " +
            "tables stop at 10,000 ft."
        );
      }
      warnings.push(
        "PRESSURE DROP RULE: If pressure drops below target PSI at ANY time during " +
          "processing, bring the canner back up to pressure and RESTART the full " +
          "processing time from zero."
      );
    } else if (method === "weighted") {
      if (altFt <= 1000 + EPS) {
        psi = 10;
      } else if (altFt <= 10000 + EPS) {
        psi = 15;
      } else {
        warnings.push(
          "EXCEEDS CALCULATOR SUPPORT LIMIT (> 10,000 ft): 10,000 ft is this " +
            "calculator's support limit; standard USDA AIB 539 weighted-gauge " +
            "pressure tables stop at 10,000 ft."
        );
      }
      warnings.push(
        "PRESSURE DROP RULE: If pressure drops below target PSI at ANY time during " +
          "processing, bring the canner back up to pressure and RESTART the full " +
          "processing time from zero."
      );
    } else {
      if (altFt <= 1000 + EPS) {
        addMinutes = 0;
      } else if (altFt <= 3000 + EPS) {
        addMinutes = 5;
      } else if (altFt <= 6000 + EPS) {
        addMinutes = 10;
      } else if (altFt <= 8000 + EPS) {
        addMinutes = 15;
      } else if (altFt <= 10000 + EPS) {
        addMinutes = 20;
      } else {
        warnings.push(
          "EXCEEDS CALCULATOR SUPPORT LIMIT (> 10,000 ft): 10,000 ft is this " +
            "calculator's support limit; standard USDA AIB 539 boiling-water bath " +
            "tables stop at 10,000 ft."
        );
      }
      if (addMinutes !== null && baseMinutes !== null) {
        totalWaterBathMinutes = baseMinutes + addMinutes;
      }
      warnings.push(
        "HIGH-ACID FOODS ONLY (pH <= 4.6): NEVER boiling-water can meats, poultry, " +
          "seafood, vegetables, or low-acid soups (lethal botulism hazard)."
      );
    }

    warnings.push(
      "Verify exact food, jar size, pack style, and headspace tables directly in " +
        "USDA Complete Guide to Home Canning (usda-home-canning-539). 10,000 ft is " +
        "this calculator's support limit."
    );

    var drinkingWaterBoilMinutes = altFt > 5000 + EPS ? 3 : 1;
    var suspectFoodBoilMinutes = altFt < 1000 - EPS
      ? 10
      : 10 + Math.floor((altFt + EPS) / 1000);

    return {
      ok: true,
      altFt: altFt,
      altM: altM,
      method: method,
      psi: psi,
      addMinutes: addMinutes,
      baseMinutes: baseMinutes,
      totalWaterBathMinutes: totalWaterBathMinutes,
      exceedsUsdaTable: exceedsUsdaTable,
      drinkingWaterBoilMinutes: drinkingWaterBoilMinutes,
      suspectFoodBoilMinutes: suspectFoodBoilMinutes,
      warnings: warnings
    };
  }

  function calcBatteryAutonomy(opts) {
    var capacityMode = String((opts && opts.capacityMode) || "wh");
    var totalWh;
    if (capacityMode === "volts_ah") {
      var volts = parseRequiredNum(opts && opts.volts);
      var ah = parseRequiredNum(opts && opts.ah);
      if (!isValidNumber(volts) || volts <= 0 || !isValidNumber(ah) || ah <= 0) {
        return { ok: false, error: "Enter positive battery Volts and Amp-hours (Ah)." };
      }
      totalWh = volts * ah;
    } else {
      totalWh = parseRequiredNum(opts && opts.totalWh);
      if (!isValidNumber(totalWh)) {
        return { ok: false, error: "Enter a battery capacity between 1 and 10,000,000 Wh." };
      }
    }
    if (!isValidNumber(totalWh) || totalWh < 1 || totalWh > 1e7) {
      return {
        ok: false,
        error: "Total battery capacity must be between 1 and 10,000,000 Wh."
      };
    }

    var usableDodPct = parseRequiredNum(opts && opts.usableDodPct);
    var startSocPct = parseRequiredNum(opts && opts.startSocPct);
    var inverterEffPct = parseRequiredNum(opts && opts.inverterEffPct);
    if (!isValidNumber(usableDodPct) || usableDodPct < 10 || usableDodPct > 100) {
      return { ok: false, error: "Usable DoD % must be between 10 and 100." };
    }
    if (!isValidNumber(startSocPct) || startSocPct < 0 || startSocPct > 100) {
      return { ok: false, error: "Starting SoC % must be between 0 and 100." };
    }
    if (!isValidNumber(inverterEffPct) || inverterEffPct < 50 || inverterEffPct > 100) {
      return { ok: false, error: "Inverter efficiency % must be between 50 and 100." };
    }

    var loadMode = String((opts && opts.loadMode) || "wh_day");
    var rawLoadWh = 0;
    var dcLoadWh = 0;
    var acLoadWh = 0;
    var customEffectiveDrawWh = null;
    if (loadMode === "devices") {
      var devices = opts && opts.devices;
      if (!Array.isArray(devices) || devices.length === 0) {
        return { ok: false, error: "Add at least one device with positive Watts and Hours/day." };
      }
      var effDrawSum = 0;
      for (var di = 0; di < devices.length; di++) {
        var dev = devices[di] || {};
        var dw = parseRequiredNum(dev.watts);
        var dh = parseRequiredNum(dev.hours);
        var dport = String(dev.port || "ac").toLowerCase();
        if (!isValidNumber(dw) || dw <= 0 || dw > 1e6) {
          return {
            ok: false,
            error: "Each device needs positive Watts (between 1 and 1,000,000 W)."
          };
        }
        if (!isValidNumber(dh) || dh <= 0 || dh > 24) {
          return {
            ok: false,
            error: "Each device needs Hours/day greater than 0 and at most 24."
          };
        }
        if (dport !== "dc" && dport !== "ac") {
          return { ok: false, error: "Device port must be DC or AC." };
        }
        var rowWh = dw * dh;
        rawLoadWh += rowWh;
        if (dport === "dc") {
          dcLoadWh += rowWh;
          effDrawSum += rowWh;
        } else {
          acLoadWh += rowWh;
          effDrawSum += rowWh / (inverterEffPct / 100.0);
        }
      }
      if (!isValidNumber(rawLoadWh) || rawLoadWh < 0.5 || rawLoadWh > 1e7) {
        return {
          ok: false,
          error: "Total daily load must be between 0.5 and 10,000,000 Wh/day."
        };
      }
      customEffectiveDrawWh = effDrawSum;
    } else if (loadMode === "watts_hours") {
      var loadWatts = parseRequiredNum(opts && opts.loadWatts);
      var loadHours = parseRequiredNum(opts && opts.loadHoursPerDay);
      if (!isValidNumber(loadWatts) || loadWatts <= 0 ||
          !isValidNumber(loadHours) || loadHours <= 0 || loadHours > 24) {
        return {
          ok: false,
          error: "Enter positive load Watts and Hours/day (0 < hours <= 24)."
        };
      }
      rawLoadWh = loadWatts * loadHours;
    } else {
      rawLoadWh = parseRequiredNum(opts && opts.dailyLoadWh);
      if (!isValidNumber(rawLoadWh)) {
        return { ok: false, error: "Enter a daily load between 1 and 10,000,000 Wh/day." };
      }
    }
    if (loadMode !== "devices" && (!isValidNumber(rawLoadWh) || rawLoadWh < 1 || rawLoadWh > 1e7)) {
      return {
        ok: false,
        error: "Daily load must be between 1 and 10,000,000 Wh/day."
      };
    }

    var optSolarW = parseOptionalNum(opts && opts.solarPanelWatts);
    var optSunH = parseOptionalNum(opts && opts.peakSunHours);
    var optDerate = parseOptionalNum(opts && opts.solarDeratePct);
    var solarPanelWatts = optSolarW === null ? 0 : optSolarW;
    var peakSunHours = optSunH === null ? 0 : optSunH;
    var solarDeratePct = optDerate === null ? 75 : optDerate;

    if (!isValidNumber(solarPanelWatts) || solarPanelWatts < 0 || solarPanelWatts > 1e6) {
      return {
        ok: false,
        error: "Solar panel watts must be between 0 and 1,000,000 W."
      };
    }
    if (!isValidNumber(peakSunHours) || peakSunHours < 0 || peakSunHours > 16) {
      return { ok: false, error: "Peak sun hours must be between 0 and 16." };
    }
    if (!isValidNumber(solarDeratePct) || solarDeratePct < 10 || solarDeratePct > 100) {
      return { ok: false, error: "Solar derate % must be between 10 and 100." };
    }

    var tempC = null;
    var optTemp = parseOptionalNum(opts && opts.tempValue);
    if (optTemp !== null) {
      if (!isValidNumber(optTemp)) {
        return { ok: false, error: "Ambient temperature must be numeric or blank." };
      }
      var tu = String((opts && opts.tempUnit) || "C");
      if (tu !== "C" && tu !== "F") {
        return { ok: false, error: "Temperature unit must be C or F." };
      }
      tempC = tu === "F" ? (optTemp - 32.0) * (5.0 / 9.0) : optTemp;
      if (tempC < -50.0 - EPS || tempC > 80.0 + EPS) {
        return {
          ok: false,
          error: "Ambient battery temperature must be between -58\u00b0F and 176\u00b0F " +
            "(-50\u00b0C to 80\u00b0C)."
        };
      }
    }

    var availableSocPct = Math.max(0, startSocPct - (100 - usableDodPct));
    var usableWh = (totalWh * availableSocPct) / 100.0;
    var effectiveDrawWh = customEffectiveDrawWh !== null
      ? customEffectiveDrawWh
      : rawLoadWh / (inverterEffPct / 100.0);
    var rawSolarWh = solarPanelWatts * peakSunHours * (solarDeratePct / 100.0);
    var freezeLockout = tempC !== null && tempC <= 0 + EPS;
    var solarTemperatureUnconfirmed = tempC === null && solarPanelWatts > 0;
    var effectiveSolarWh = freezeLockout ? 0.0 : rawSolarWh;

    var runtimeNoSolarDays = usableWh / effectiveDrawWh;
    var runtimeNoSolarHours = runtimeNoSolarDays * 24.0;
    var netDailyBalanceWh = effectiveSolarWh - effectiveDrawWh;

    var selfSustaining;
    var energyBalanceStatus;
    var runtimeWithSolarDays;
    var runtimeWithSolarHours;

    if (usableWh <= 0) {
      selfSustaining = false;
      energyBalanceStatus = "depleted_reserve";
      runtimeWithSolarDays = 0;
      runtimeWithSolarHours = 0;
    } else if (netDailyBalanceWh > 1e-6) {
      selfSustaining = true;
      energyBalanceStatus = "surplus";
      runtimeWithSolarDays = null;
      runtimeWithSolarHours = null;
    } else if (Math.abs(netDailyBalanceWh) <= 1e-6) {
      selfSustaining = true;
      energyBalanceStatus = "break_even";
      runtimeWithSolarDays = null;
      runtimeWithSolarHours = null;
    } else {
      selfSustaining = false;
      energyBalanceStatus = "deficit";
      runtimeWithSolarDays = usableWh / (-netDailyBalanceWh);
      runtimeWithSolarHours = runtimeWithSolarDays * 24.0;
    }

    var warnings = [];
    if (freezeLockout) {
      warnings.push(
        "DO NOT CHARGE LiFePO4 AT OR BELOW 32\u00b0F (0\u00b0C): Charging cold " +
          "LiFePO4 cells (from wall AC, generator, or solar) causes permanent lithium " +
          "plating and fire risk. Effective solar input has been forced to 0 Wh/day until " +
          "cells warm above 41\u00b0F (5\u00b0C)."
      );
    } else if (tempC !== null && tempC <= 5.0 + EPS) {
      warnings.push(
        "NEAR-FREEZING CAUTION (<= 41\u00b0F / 5\u00b0C): Confirm internal cell core " +
          "temperature is above your BMS/manufacturer charge cutoff before wall or solar charging."
      );
    } else if (solarTemperatureUnconfirmed) {
      warnings.push(
        "BATTERY TEMPERATURE UNCONFIRMED: Charging estimate assumes cells are " +
          "safely above 32\u00b0F (0\u00b0C). Never charge LiFePO4 (wall AC or solar) at or below freezing."
      );
    }
    if (usableWh <= 0) {
      warnings.push(
        "DEPLETED USABLE RESERVE: Starting SoC (" + startSocPct + "%) is at or below " +
          "the DoD reserve floor (" + (100 - usableDodPct) + "%). Recharge before " +
          "relying on this battery bank."
      );
    }
    if (usableDodPct < 100) {
      warnings.push(
        "DoD reserve floor: " + usableDodPct + "% usable DoD reserves the bottom " +
          (100 - usableDodPct) + "% of capacity to protect cycle life and BMS cutoff."
      );
    }
    var hasAcLoad = loadMode !== "devices" || acLoadWh > 0;
    if (inverterEffPct < 100 && hasAcLoad) {
      warnings.push(
        "Inverter idle/tare draw: AC inverters also consume continuous standby power " +
          "(typically 10-40 W) in addition to the " + inverterEffPct + "% conversion efficiency " +
          "— use Direct DC/USB-C ports for small loads like routers."
      );
    }
    warnings.push(
      "Rolling blackouts: During short 1-2 hour grid windows, check your station's AC wall " +
        "recharge wattage (charging slows above ~80% SoC, and simultaneous loads reduce net recharge)."
    );
    warnings.push(
      "GENERATOR CO SAFETY: If recharging with a fuel generator, run outdoors at least " +
        "20 ft (6 m) from doors, windows, and vents — NEVER indoors or in a garage."
    );

    return {
      ok: true,
      totalWh: totalWh,
      availableSocPct: availableSocPct,
      usableWh: usableWh,
      rawLoadWh: rawLoadWh,
      dcLoadWh: dcLoadWh,
      acLoadWh: acLoadWh,
      effectiveDrawWh: effectiveDrawWh,
      rawSolarWh: rawSolarWh,
      effectiveSolarWh: effectiveSolarWh,
      tempC: tempC,
      freezeLockout: freezeLockout,
      solarTemperatureUnconfirmed: solarTemperatureUnconfirmed,
      energyBalanceStatus: energyBalanceStatus,
      runtimeNoSolarDays: runtimeNoSolarDays,
      runtimeNoSolarHours: runtimeNoSolarHours,
      netDailyBalanceWh: netDailyBalanceWh,
      selfSustaining: selfSustaining,
      runtimeWithSolarDays: runtimeWithSolarDays,
      runtimeWithSolarHours: runtimeWithSolarHours,
      warnings: warnings
    };
  }

  function lbToKg(lb) {
    return Number(lb) * LB_TO_KG;
  }

  function kgToLb(kg) {
    return Number(kg) / LB_TO_KG;
  }

  function fToC(f) {
    return (Number(f) - 32.0) * (5.0 / 9.0);
  }

  function cToF(c) {
    return Number(c) * (9.0 / 5.0) + 32.0;
  }

  function convertUnitWeight(raw, fromUnit) {
    var val = parseRequiredNum(raw);
    if (!isValidNumber(val)) {
      return { ok: false, error: "Enter a numeric weight." };
    }
    if (val < 0 || val > 1e6) {
      return { ok: false, error: "Weight must be between 0 and 1,000,000." };
    }
    if (fromUnit === "lb") {
      return { ok: true, converted: lbToKg(val), toUnit: "kg" };
    }
    if (fromUnit === "kg") {
      return { ok: true, converted: kgToLb(val), toUnit: "lb" };
    }
    return { ok: false, error: "Weight unit must be lb or kg." };
  }

  function convertUnitTemp(raw, fromUnit) {
    var val = parseRequiredNum(raw);
    if (!isValidNumber(val)) {
      return { ok: false, error: "Enter a numeric temperature." };
    }
    var tempC;
    var converted;
    var toUnit;
    if (fromUnit === "C") {
      if (val < -273.15 - EPS || val > 1000.0 + EPS) {
        return {
          ok: false,
          error: "Celsius temperature must be between -273.15\u00b0C and 1,000\u00b0C."
        };
      }
      tempC = val;
      converted = cToF(val);
      toUnit = "F";
    } else if (fromUnit === "F") {
      if (val < -459.67 - EPS || val > 1832.0 + EPS) {
        return {
          ok: false,
          error: "Fahrenheit temperature must be between -459.67\u00b0F and 1,832\u00b0F."
        };
      }
      tempC = fToC(val);
      converted = tempC;
      toUnit = "C";
    } else {
      return { ok: false, error: "Temperature unit must be C or F." };
    }

    var clinicalNote = null;
    if (tempC <= 0.0 + EPS) {
      clinicalNote = "<= 32.0\u00b0F (0.0\u00b0C): Freezing / LiFePO4 DO NOT CHARGE cutoff.";
    } else if (tempC < 10.0 - EPS) {
      clinicalNote = "< 50.0\u00b0F (10.0\u00b0C): Very cold water (EPA double bleach dose, 60 min wait).";
    } else if (tempC >= 25.0 && tempC < 35.0 - EPS) {
      clinicalNote = "< 95.0\u00b0F (35.0\u00b0C): Hypothermia threshold if measuring body temperature.";
    } else if (tempC >= 35.0 - EPS && tempC < 38.0 - EPS) {
      clinicalNote = "95.0\u2013100.3\u00b0F (35.0\u201337.9\u00b0C): Normal human body temperature range.";
    } else if (tempC >= 38.0 - EPS && tempC <= 45.0 + EPS) {
      clinicalNote = ">= 100.4\u00b0F (38.0\u00b0C): Fever threshold if measuring body temperature.";
    } else if (tempC >= 100.0 - EPS) {
      clinicalNote = ">= 212.0\u00b0F (100.0\u00b0C): Water boiling point at sea level.";
    }

    return {
      ok: true,
      tempC: tempC,
      converted: converted,
      toUnit: toUnit,
      clinicalNote: clinicalNote
    };
  }

  var api = {
    VOLUME_TO_L: VOLUME_TO_L,
    LB_TO_KG: LB_TO_KG,
    M_TO_FT: M_TO_FT,
    TSP_TO_ML: TSP_TO_ML,
    parseRequiredNum: parseRequiredNum,
    parseOptionalNum: parseOptionalNum,
    formatTspFraction: formatTspFraction,
    formatSaltTspDown: formatSaltTspDown,
    formatDoseSigFigs: formatDoseSigFigs,
    calcTimerRemainingSeconds: calcTimerRemainingSeconds,
    calcWaterChlorination: calcWaterChlorination,
    calcOrs: calcOrs,
    calcWeightBasedDose: calcWeightBasedDose,
    calcCanningAltitude: calcCanningAltitude,
    calcBatteryAutonomy: calcBatteryAutonomy,
    lbToKg: lbToKg,
    kgToLb: kgToLb,
    fToC: fToC,
    cToF: cToF,
    convertUnitWeight: convertUnitWeight,
    convertUnitTemp: convertUnitTemp
  };

  if (root) {
    root.StormlampCalc = api;
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
"""


_UI_JS = """(function () {
  "use strict";

  var C = window.StormlampCalc;
  if (!C) {
    return;
  }

  function byId(id) {
    return document.getElementById(id);
  }

  function clearEl(node) {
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

  function statTile(label, value, sub, variant) {
    var cls = "stat" + (variant ? " " + variant : "");
    var kids = [
      el("div", { "class": "stat-label" }, label),
      el("div", { "class": "stat-value" }, value)
    ];
    if (sub) {
      kids.push(el("div", { "class": "stat-sub" }, sub));
    }
    return el("div", { "class": cls }, kids);
  }

  function renderError(container, msg) {
    clearEl(container);
    container.appendChild(
      el("div", { "class": "callout-warn", role: "alert" }, [
        el("strong", null, "Check input: "),
        msg
      ])
    );
  }

  function renderCalloutList(cls, title, items) {
    var ul = el("ul", { "class": "callout-list" });
    for (var i = 0; i < items.length; i++) {
      ul.appendChild(el("li", null, items[i]));
    }
    return el("div", { "class": cls }, [
      el("strong", null, title),
      ul
    ]);
  }

  function fmt(num, digits) {
    if (!Number.isFinite(num)) {
      return "--";
    }
    return num.toFixed(digits);
  }

  function formatDoseMg(mg, roundDown) {
    var primary = C.formatDoseSigFigs(mg, roundDown) + " mg";
    if (Number.isFinite(mg) && Math.abs(mg) > 0 && Math.abs(mg) < 1.0) {
      return primary + " (" + C.formatDoseSigFigs(mg * 1000, roundDown) + " mcg)";
    }
    return primary;
  }

  /* ---- 1. Water Chlorination + Wall-Clock Contact Timer ---- */
  var timerInterval = null;
  var timerTargetSec = 30 * 60;
  var timerRemainingSec = 30 * 60;
  var timerDeadlineMs = null;
  var timerState = "idle";
  var timerBatchKey = null;
  var timerBatchValid = true;

  function formatMMSS(sec) {
    var s = Math.max(0, Math.floor(sec));
    var mm = Math.floor(s / 60);
    var ss = s % 60;
    return (mm < 10 ? "0" : "") + mm + ":" + (ss < 10 ? "0" : "") + ss;
  }

  function updateTimerDisplay(statusText, statusClass) {
    var disp = byId("water-timer-display");
    var stat = byId("water-timer-status");
    if (disp) {
      disp.textContent = formatMMSS(timerRemainingSec);
    }
    if (stat && statusText !== undefined) {
      stat.textContent = statusText;
      stat.className = statusClass ? "timer-status " + statusClass : "timer-status";
    }
  }

  function stopTimerInterval() {
    if (timerInterval !== null) {
      clearInterval(timerInterval);
      timerInterval = null;
    }
  }

  function resetWaterTimer(minutes, noticeText, noticeClass) {
    stopTimerInterval();
    timerDeadlineMs = null;
    timerState = "idle";
    timerTargetSec = minutes * 60;
    timerRemainingSec = timerTargetSec;
    updateTimerDisplay(
      noticeText || ("Ready (" + minutes + " min contact wait)"),
      noticeClass || ""
    );
  }

  function tickWaterTimer() {
    if (timerState !== "running" || timerDeadlineMs === null) {
      return;
    }
    var rem = C.calcTimerRemainingSeconds(timerDeadlineMs, Date.now());
    timerRemainingSec = rem;
    if (rem <= 0) {
      stopTimerInterval();
      timerDeadlineMs = null;
      timerState = "done";
      updateTimerDisplay("CONTACT TIME COMPLETE - CHECK FOR FAINT CHLORINE ODOR", "done");
    } else {
      updateTimerDisplay("Counting down...", "");
    }
  }

  function syncChipActive(selector, attr, currentVal) {
    var chips = document.querySelectorAll(selector);
    var cur = C.parseRequiredNum(currentVal);
    for (var i = 0; i < chips.length; i++) {
      var target = Number(chips[i].getAttribute(attr));
      if (Number.isFinite(cur) && Math.abs(cur - target) < 1e-6) {
        chips[i].classList.add("active");
      } else {
        chips[i].classList.remove("active");
      }
    }
  }

  function updateWater() {
    var volRaw = byId("water-vol").value;
    var unitRaw = byId("water-unit").value;
    var bleachRaw = byId("water-bleach").value;
    var cloudyRaw = byId("water-cloudy").checked;
    var coldRaw = byId("water-cold").checked;
    var currentKey = JSON.stringify([volRaw, unitRaw, bleachRaw, cloudyRaw, coldRaw]);

    syncChipActive("[data-bleach-pct]", "data-bleach-pct", bleachRaw);
    var res = C.calcWaterChlorination({
      volume: volRaw,
      unit: unitRaw,
      bleachPct: bleachRaw,
      cloudy: cloudyRaw,
      coldWater: coldRaw
    });
    var out = byId("water-result");
    var startBtn = byId("water-timer-start");
    if (!res.ok) {
      timerBatchValid = false;
      if (startBtn) {
        startBtn.disabled = true;
      }
      var fallbackMins = coldRaw ? 60 : 30;
      resetWaterTimer(
        fallbackMins,
        "Enter a valid water batch before starting the timer",
        "warn"
      );
      timerBatchKey = currentKey;
      renderError(out, res.error);
      return;
    }

    var wasValid = timerBatchValid;
    timerBatchValid = true;
    if (startBtn) {
      startBtn.disabled = false;
    }

    var inputsChanged = timerBatchKey !== null && currentKey !== timerBatchKey;
    var waitChanged = timerTargetSec !== res.waitMinutes * 60;
    if ((timerState === "running" || timerState === "paused") &&
        (inputsChanged || waitChanged)) {
      resetWaterTimer(
        res.waitMinutes,
        "Batch inputs changed \u2014 timer reset; press Start after adding bleach",
        "warn"
      );
    } else if (!wasValid || waitChanged || (inputsChanged && timerState === "done")) {
      resetWaterTimer(res.waitMinutes);
    }
    timerBatchKey = currentKey;

    clearEl(out);
    var tspText = fmt(res.tsp, 2) + " tsp";
    var tspSub = res.tspFraction
      ? res.tspFraction + " (rounded UP \u2014 practical measure)"
      : "< 1/8 tsp (use dropper)";
    var waitSub = res.coldWater
      ? "Conservative cold-water margin; EPA baseline is 30 min"
      : "EPA standard minimum contact wait";

    // Lead with the measure a person can actually use: nobody counts 62 drops at 2am.
    // Up to LEAD_WITH_DROPS_MAX drops the dropper leads; past it the kitchen spoon does.
    var LEAD_WITH_DROPS_MAX = 20;
    var dropsText = res.drops + (res.drops === 1 ? " drop" : " drops");
    var doubledFor = cloudyRaw && coldRaw
      ? "cloudy, very cold"
      : (cloudyRaw ? "cloudy" : "very cold");
    var dropsSub = res.multiplier > 1
      ? res.clearDrops + " for clear water, doubled because the water is " + doubledFor
      : "1 drop = 0.05 mL (standard dropper)";
    var forWater = "For " + volRaw + " " + unitRaw +
      (unitRaw === "L" ? "" : " (" + fmt(res.liters, 2) + " L)") + " of water";
    var spoonLeads = res.drops > LEAD_WITH_DROPS_MAX && !!res.tspFraction;

    var leadTile = spoonLeads
      ? statTile("Add This Much Bleach", res.tspFraction.replace("~", "About "),
          forWater + ". Rounded up to a kitchen measuring spoon.", "ok")
      : statTile("Add This Much Bleach", dropsText,
          forWater + (res.multiplier > 1 ? ". " + dropsSub + "." : "."), "ok");
    var otherMeasure = spoonLeads
      ? statTile("Same Dose in Drops", dropsText, dropsSub)
      : statTile("Same Dose in Teaspoons", tspText, tspSub);

    // How long to wait is the next thing the person needs, so it follows the dose.
    var grid = el("div", { "class": "stat-grid" }, [
      leadTile,
      statTile("Then Wait Before Drinking", res.waitMinutes + " min", waitSub),
      statTile("Same Dose in mL", fmt(res.ml, 2) + " mL",
        spoonLeads
          ? "Exact amount, if you have a syringe or mL measure"
          : "1 drop = 0.05 mL (standard dropper)"),
      otherMeasure
    ]);
    out.appendChild(grid);
    // The chlorine concentration is a cross-check for people who know the number, not a
    // step, so it is a footnote rather than a tile between the dose and the wait.
    out.appendChild(el("p", { "class": "stat-note" },
      "Technical note: nominal applied chlorine dose " + fmt(res.estPpm, 1) +
        " ppm, before the water's chlorine demand. Not a measured residual."));
    out.appendChild(renderCalloutList("callout-danger", "DO NOT / SAFETY WARNINGS:", res.warnings));
  }

  /* ---- 2. Oral Rehydration Solution (ORS) ---- */
  function updateOrs() {
    var res = C.calcOrs({
      volume: byId("ors-vol").value,
      unit: byId("ors-unit").value
    });
    var out = byId("ors-result");
    if (!res.ok) {
      renderError(out, res.error);
      return;
    }
    clearEl(out);

    var saltSub = fmt(res.saltGrams, 1) + " g (0.5 level tsp = 2.5 g / L)";
    if (res.saltTspPractical) {
      saltSub = res.saltTspPractical + " (rounded down) \u00b7 " + saltSub;
    }

    var grid = el("div", { "class": "stat-grid" }, [
      statTile("Safe Water", fmt(res.liters, 2) + " L", "Boiled & cooled or disinfected"),
      statTile("Sugar (Level tsp)", fmt(res.sugarTsp, 2) + " tsp",
        fmt(res.sugarGrams, 1) + " g (6 level tsp = 30 g / L)", "ok"),
      statTile("Table Salt (Level tsp)", fmt(res.saltTsp, 2) + " tsp",
        saltSub,
        res.smallBatchWarning ? "danger" : "ok")
    ]);
    out.appendChild(grid);

    if (res.alerts.length > 0) {
      out.appendChild(renderCalloutList("callout-danger", "BATCH SAFETY ALERT:", res.alerts));
    }
    out.appendChild(renderCalloutList("callout-warn", "MANDATORY WHO ORS SAFETY:", res.mandatoryWarnings));
  }

  /* ---- 3. Weight-Based Dosing ---- */
  function hasBadNumInput(ids) {
    for (var i = 0; i < ids.length; i++) {
      var node = byId(ids[i]);
      if (node && node.validity && node.validity.badInput) {
        return ids[i];
      }
    }
    return null;
  }

  function updateDosing() {
    var out = byId("dose-result");
    var badId = hasBadNumInput([
      "dose-weight", "dose-mgkg", "dose-max-single",
      "dose-susp-mg", "dose-susp-ml", "dose-per-day", "dose-max-daily"
    ]);
    if (badId !== null) {
      renderError(
        out,
        "Invalid number entered (remove commas or unit text such as 'mg' — enter digits only)."
      );
      return;
    }
    var wVal = byId("dose-weight").value.trim();
    var mVal = byId("dose-mgkg").value.trim();
    if (wVal === "" || mVal === "") {
      clearEl(out);
      out.appendChild(
        el("div", { "class": "callout-info" },
          "Enter the patient's weight and the mg/kg dose to calculate. The mg/kg number " +
            "is not something this tool can supply: read it from the medicine's package " +
            "insert or a manual page, or ask a pharmacist, clinician or poison control.")
      );
      return;
    }

    var res = C.calcWeightBasedDose({
      weight: wVal,
      weightUnit: byId("dose-weight-unit").value,
      mgPerKg: mVal,
      maxSingleMg: byId("dose-max-single").value.trim(),
      suspMg: byId("dose-susp-mg").value.trim(),
      suspMl: byId("dose-susp-ml").value.trim(),
      dosesPerDay: byId("dose-per-day").value.trim(),
      maxDailyMg: byId("dose-max-daily").value.trim()
    });
    if (!res.ok) {
      renderError(out, res.error);
      return;
    }

    clearEl(out);
    var badges = [];
    if (res.singleDoseCapApplied) {
      badges.push(el("span", { "class": "flag-badge warn" }, "SINGLE-DOSE CAP APPLIED"));
    }
    if (res.exceedsMaxDaily) {
      badges.push(el("span", { "class": "flag-badge danger" }, "EXCEEDS MAX DAILY DOSE"));
    }
    if (res.weightOutOfRange) {
      badges.push(el("span", { "class": "flag-badge danger" }, "CHECK WEIGHT UNIT (kg vs lb)"));
    }
    if (res.unmeasurableVolumeWarning) {
      badges.push(el("span", { "class": "flag-badge danger" }, "UNMEASURABLE VOLUME (< 0.1 mL)"));
    } else if (res.volumeHighWarning || res.volumeLowWarning) {
      badges.push(el("span", { "class": "flag-badge danger" }, "CHECK LIQUID VOLUME"));
    }
    if (badges.length > 0) {
      out.appendChild(el("div", { "class": "badge-row" }, badges));
    }

    var floorSingle = res.singleDoseCapApplied;
    var singleVariant = res.exceedsMaxDaily ? "danger" : "ok";
    // Echo the weight in the unit it was typed in first, so a wrong unit is easy to spot.
    var typedInLb = byId("dose-weight-unit").value === "lb";
    var weightKgText = fmt(res.weightKg, 2) + " kg";
    var weightLbText = fmt(C.kgToLb(res.weightKg), 1) + " lb";
    var tiles = [
      statTile("Patient Weight", typedInLb ? weightLbText : weightKgText,
        "= " + (typedInLb ? weightKgText : weightLbText),
        res.weightOutOfRange ? "danger" : ""),
      statTile("Single Dose (mg)", formatDoseMg(res.singleMg, floorSingle),
        res.singleDoseCapApplied
          ? "Capped from " + formatDoseMg(res.rawSingleMg, false)
          : fmt(res.weightKg, 2) + " kg x " + C.formatDoseSigFigs(res.mgPerKg, false) + " mg/kg",
        singleVariant)
    ];

    if (res.singleMl !== null) {
      var floorMl = floorSingle || res.unmeasurableVolumeWarning || res.volumeLowWarning;
      tiles.push(
        statTile("Liquid Suspension (mL ONLY)",
          C.formatDoseSigFigs(res.singleMl, floorMl) + " mL",
          "At " + C.formatDoseSigFigs(res.concentrationMgPerMl, false) +
            " mg/mL (oral mL syringe ONLY)",
          (res.exceedsMaxDaily || res.volumeHighWarning || res.volumeLowWarning ||
            res.unmeasurableVolumeWarning)
            ? "danger"
            : "ok")
      );
    }

    if (res.dailyMg !== null) {
      var dailySub = res.dailyMl !== null
        ? C.formatDoseSigFigs(res.dailyMl, false) + " mL/day (" + res.dosesPerDay + " doses/day)"
        : res.dosesPerDay + " doses/day";
      if (res.exceedsMaxDaily && res.maxPerDoseForDailyCap !== null) {
        dailySub += " \u00b7 Cap <= " + formatDoseMg(res.maxPerDoseForDailyCap, true) + "/dose";
      }
      tiles.push(
        statTile("Total Daily Dose", formatDoseMg(res.dailyMg, false) + "/day",
          dailySub, res.exceedsMaxDaily ? "danger" : "")
      );
    }

    out.appendChild(el("div", { "class": "stat-grid" }, tiles));

    if (res.warnings.length > 0) {
      out.appendChild(renderCalloutList("callout-danger", "DOSE SAFETY ALERTS:", res.warnings));
    }
    out.appendChild(
      el("div", { "class": "callout-warn" }, [
        el("strong", null, "VERIFY BEFORE GIVING: "),
        "Measure oral liquid medicines strictly in mL with an oral dosing syringe " +
          "(NEVER kitchen spoons or teaspoons). Confirm drug name, age/weight " +
          "contraindications, and bottle label concentration."
      ])
    );
  }

  /* ---- 4. USDA Pressure Canning & High-Altitude Boil ---- */
  function updateCanning() {
    var method = byId("can-method").value;
    var baseWrap = byId("can-base-wrap");
    if (baseWrap) {
      baseWrap.className = method === "water_bath" ? "field" : "field hidden";
    }

    var res = C.calcCanningAltitude({
      elevation: byId("can-elev").value,
      elevationUnit: byId("can-elev-unit").value,
      method: method,
      baseMinutes: method === "water_bath" ? byId("can-base-min").value.trim() : null
    });
    var out = byId("can-result");
    if (!res.ok) {
      renderError(out, res.error);
      return;
    }

    clearEl(out);
    var primaryLabel;
    var primaryVal;
    var primarySub;
    var primaryVariant = res.exceedsUsdaTable ? "danger" : "ok";

    if (res.method === "dial") {
      primaryLabel = "Dial-Gauge Pressure";
      primaryVal = res.psi !== null ? res.psi + " PSI" : "Exceeds Table";
      primarySub = "USDA AIB 539 low-acid dial-gauge (<= 10,000 ft)";
    } else if (res.method === "weighted") {
      primaryLabel = "Weighted-Gauge Pressure";
      primaryVal = res.psi !== null ? res.psi + " PSI" : "Exceeds Table";
      primarySub = "USDA AIB 539 low-acid weighted-gauge (<= 10,000 ft)";
    } else {
      primaryLabel = "Water-Bath Adjustment";
      primaryVal = res.addMinutes !== null ? "+" + res.addMinutes + " min" : "Exceeds Table";
      primarySub = res.totalWaterBathMinutes !== null
        ? "Total time: " + fmt(res.totalWaterBathMinutes, 0) + " min (High-acid ONLY)"
        : "High-acid foods ONLY (pH <= 4.6)";
    }

    var epaRange = res.altFt > 5000 + 1e-9
      ? "> 5,000 ft / 1,524 m"
      : "<= 5,000 ft / 1,524 m";

    var grid = el("div", { "class": "stat-grid" }, [
      statTile("Elevation", Math.round(res.altFt) + " ft",
        Math.round(res.altM) + " m above sea level"),
      statTile(primaryLabel, primaryVal, primarySub, primaryVariant),
      statTile("EPA Drinking Water Boil", res.drinkingWaterBoilMinutes + " min",
        "Rolling boil (" + epaRange + "; note CDC uses 6,500 ft)"),
      statTile("USDA Precautionary Boil", res.suspectFoodBoilMinutes + " min",
        "USDA Precautionary Boil (NO spoilage signs ONLY \u2014 discard any " +
          "bulging/foaming/off-odor jar)")
    ]);
    out.appendChild(grid);

    if (res.warnings.length > 0) {
      out.appendChild(renderCalloutList("callout-danger", "CANNING ALERTS:", res.warnings));
    }
    out.appendChild(
      el("div", { "class": "callout-danger" }, [
        el("strong", null, "DISCARD ANY SPOILED JARS \u2014 DO NOT TASTE: "),
        "Never taste or try to boil-salvage jars with bulging/unsealed lids, foaming, " +
          "spurting liquid, mold, or off-odors. Discard and detoxify safely per USDA AIB 539 p. 5."
      ])
    );
  }

  /* ---- 5. LiFePO4 Battery & Solar Autonomy ---- */
  function readPowerDevices() {
    var list = byId("pwr-device-list");
    var rows = list ? list.querySelectorAll(".dev-row") : [];
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var nameIn = r.querySelector(".dev-name");
      var wIn = r.querySelector(".dev-watts");
      var hIn = r.querySelector(".dev-hours");
      var pIn = r.querySelector(".dev-port");
      var whSpan = r.querySelector(".dev-wh");
      var wNum = Number(wIn ? wIn.value : "");
      var hNum = Number(hIn ? hIn.value : "");
      if (whSpan) {
        whSpan.textContent = (isFinite(wNum) && wNum > 0 && isFinite(hNum) && hNum > 0)
          ? Math.round(wNum * hNum) + " Wh"
          : "--";
      }
      out.push({
        name: nameIn ? nameIn.value.trim() : "",
        watts: wIn ? wIn.value : "",
        hours: hIn ? hIn.value : "",
        port: pIn ? pIn.value : "ac"
      });
    }
    return out;
  }

  function syncSolarPresetChips() {
    var sunVal = byId("pwr-sun-h").value.trim();
    var derateVal = byId("pwr-derate").value.trim();
    var chips = document.querySelectorAll("[data-solar-preset]");
    for (var i = 0; i < chips.length; i++) {
      var match = chips[i].getAttribute("data-sun") === sunVal &&
        chips[i].getAttribute("data-derate") === derateVal;
      chips[i].classList.toggle("active", match);
      chips[i].setAttribute("aria-pressed", match ? "true" : "false");
    }
  }

  function updatePower() {
    syncChipActive("[data-inv-eff]", "data-inv-eff", byId("pwr-eff").value);
    syncSolarPresetChips();
    var capMode = byId("pwr-cap-mode").value;

    byId("pwr-cap-wh-wrap").className = capMode === "wh" ? "field" : "field hidden";
    byId("pwr-cap-v-wrap").className = capMode === "volts_ah" ? "field" : "field hidden";
    byId("pwr-cap-ah-wrap").className = capMode === "volts_ah" ? "field" : "field hidden";

    var devices = readPowerDevices();
    var res = C.calcBatteryAutonomy({
      capacityMode: capMode,
      totalWh: byId("pwr-total-wh").value,
      volts: byId("pwr-volts").value,
      ah: byId("pwr-ah").value,
      usableDodPct: byId("pwr-dod").value,
      startSocPct: byId("pwr-soc").value,
      inverterEffPct: byId("pwr-eff").value,
      loadMode: "devices",
      devices: devices,
      solarPanelWatts: byId("pwr-solar-w").value.trim(),
      peakSunHours: byId("pwr-sun-h").value.trim(),
      solarDeratePct: byId("pwr-derate").value.trim(),
      tempValue: byId("pwr-temp").value.trim(),
      tempUnit: byId("pwr-temp-unit").value
    });
    var solarWatts = Number(byId("pwr-solar-w").value);
    var hasSolar = isFinite(solarWatts) && solarWatts > 0;
    var tempText = byId("pwr-temp").value.trim();
    byId("pwr-adv-battery-sum").textContent = "Battery settings: " +
      byId("pwr-dod").value + "% usable, starts " + byId("pwr-soc").value + "% charged, " +
      byId("pwr-eff").value + "% AC inverter efficiency";
    byId("pwr-adv-solar-sum").textContent = hasSolar
      ? "Solar: " + byId("pwr-solar-w").value + " W of panels, " +
        byId("pwr-sun-h").value + " sun hours/day (" + byId("pwr-derate").value + "% eff)"
      : (tempText !== ""
        ? "Solar & temperature: no panels, battery at " + tempText + "\u00b0" +
          byId("pwr-temp-unit").value
        : "Add solar panels or battery temperature");

    var sumEl = byId("pwr-load-sum");
    if (sumEl) {
      if (res.ok) {
        var splitParts = [];
        if (res.dcLoadWh > 0) {
          splitParts.push(fmt(res.dcLoadWh, 0) + " Wh Direct DC");
        }
        if (res.acLoadWh > 0) {
          splitParts.push(fmt(res.acLoadWh, 0) + " Wh AC");
        }
        sumEl.textContent = "Total load: " + fmt(res.rawLoadWh, 0) + " Wh/day across " +
          devices.length + (devices.length === 1 ? " device" : " devices") +
          (splitParts.length > 0 ? " (" + splitParts.join(" + ") + ")" : "") +
          " \u2192 " + fmt(res.effectiveDrawWh, 0) + " Wh/day drawn from battery.";
      } else {
        sumEl.textContent = "";
      }
    }

    var out = byId("pwr-result");
    if (!res.ok) {
      // The rejected number may be in a folded group: unfold both so it can be seen.
      byId("pwr-adv-battery").open = true;
      byId("pwr-adv-solar").open = true;
      renderError(out, res.error);
      return;
    }

    clearEl(out);
    if (res.freezeLockout) {
      out.appendChild(
        el("div", { "class": "callout-danger", role: "alert" }, [
          el("strong", null, "DO NOT CHARGE LiFePO4 AT OR BELOW 32\u00b0F (0\u00b0C)! "),
          "Solar charging has been set to 0 Wh/day in this autonomy estimate. " +
            "Disconnect ALL chargers (wall AC, generator, and solar) until battery " +
            "cells warm above 41\u00b0F (5\u00b0C)."
        ])
      );
    } else if (res.solarTemperatureUnconfirmed) {
      out.appendChild(
        el("div", { "class": "callout-warn", role: "alert" }, [
          el("strong", null, "SOLAR TEMPERATURE UNCONFIRMED: "),
          "Enter battery temperature to verify freeze lockout. Solar harvest " +
            "assumes LiFePO4 cells are safely above 32\u00b0F (0\u00b0C)."
        ])
      );
    }

    var netSign = res.netDailyBalanceWh >= 0 ? "+" : "";
    var solarRuntimeVal;
    var solarRuntimeSub;
    var solarRuntimeVariant = "";
    if (res.energyBalanceStatus === "depleted_reserve") {
      solarRuntimeVal = "0 days (Depleted)";
      solarRuntimeSub = "Starting SoC is at or below DoD reserve floor";
      solarRuntimeVariant = "danger";
    } else if (res.energyBalanceStatus === "surplus") {
      solarRuntimeVal = "Self-sustaining (Surplus)";
      solarRuntimeSub = "Average-day energy balance; requires usable reserve for " +
        "overnight / no-sun windows";
      solarRuntimeVariant = "ok";
    } else if (res.energyBalanceStatus === "break_even") {
      solarRuntimeVal = "Break-even (Average Day)";
      solarRuntimeSub = "Average-day energy balance; requires usable reserve for " +
        "overnight / no-sun windows";
      solarRuntimeVariant = "ok";
    } else {
      solarRuntimeVal = fmt(res.runtimeWithSolarDays, 2) + " days";
      solarRuntimeSub = fmt(res.runtimeWithSolarHours, 1) +
        " hours (average-day deficit; bridge overnight windows)";
    }

    // Runtime is the answer, so it leads; under two days it reads in hours ("will it
    // last the night?"). Without solar panels the two solar tiles would only repeat it.
    var shortRun = res.runtimeNoSolarHours < 48;
    var drawText = "drawing " + fmt(res.effectiveDrawWh, 0) + " Wh/day from the battery";
    var tiles = [
      statTile(hasSolar ? "Runtime Without Solar" : "Runtime",
        shortRun
          ? fmt(res.runtimeNoSolarHours, 1) + " hours"
          : fmt(res.runtimeNoSolarDays, 2) + " days",
        (shortRun
          ? fmt(res.runtimeNoSolarDays, 2) + " days, "
          : fmt(res.runtimeNoSolarHours, 1) + " hours, ") + drawText,
        res.usableWh <= 0 ? "danger" : "ok"),
      statTile("Usable Reserve", fmt(res.usableWh, 0) + " Wh",
        fmt(res.availableSocPct, 0) + "% usable of " + fmt(res.totalWh, 0) + " Wh",
        res.usableWh <= 0 ? "danger" : "")
    ];
    if (hasSolar) {
      tiles.push(
        statTile("Avg-Day Net Balance", netSign + fmt(res.netDailyBalanceWh, 0) + " Wh/day",
          "Effective solar: " + fmt(res.effectiveSolarWh, 0) + " Wh/day" +
            (res.freezeLockout ? " (LOCKED OUT)" : ""),
          res.selfSustaining ? "ok" : (res.freezeLockout ? "danger" : "")),
        statTile("Avg-Day Autonomy With Solar", solarRuntimeVal, solarRuntimeSub,
          solarRuntimeVariant)
      );
    }
    out.appendChild(el("div", { "class": "stat-grid" }, tiles));

    if (res.warnings.length > 0) {
      out.appendChild(renderCalloutList("callout-warn", "POWER & SAFETY NOTES:", res.warnings));
    }
  }

  /* ---- 6. Bidirectional Quick Unit Converter ---- */
  function setUnitMsg(node, text, isErr) {
    if (!node) { return; }
    node.textContent = text || "";
    node.className = text ? (isErr ? "unit-msg-err" : "unit-msg-info") : "hint";
  }

  function bindUnitConverters() {
    var lbIn = byId("unit-lb");
    var kgIn = byId("unit-kg");
    var fIn = byId("unit-f");
    var cIn = byId("unit-c");
    var wMsg = byId("unit-weight-msg");
    var tMsg = byId("unit-temp-msg");

    lbIn.addEventListener("input", function () {
      var v = lbIn.value.trim();
      if (v === "") { kgIn.value = ""; setUnitMsg(wMsg, "", false); return; }
      var res = C.convertUnitWeight(v, "lb");
      if (!res.ok) {
        kgIn.value = "";
        setUnitMsg(wMsg, res.error, true);
        return;
      }
      kgIn.value = res.converted.toFixed(2);
      setUnitMsg(wMsg, "", false);
    });
    kgIn.addEventListener("input", function () {
      var v = kgIn.value.trim();
      if (v === "") { lbIn.value = ""; setUnitMsg(wMsg, "", false); return; }
      var res = C.convertUnitWeight(v, "kg");
      if (!res.ok) {
        lbIn.value = "";
        setUnitMsg(wMsg, res.error, true);
        return;
      }
      lbIn.value = res.converted.toFixed(2);
      setUnitMsg(wMsg, "", false);
    });
    fIn.addEventListener("input", function () {
      var v = fIn.value.trim();
      if (v === "") { cIn.value = ""; setUnitMsg(tMsg, "", false); return; }
      var res = C.convertUnitTemp(v, "F");
      if (!res.ok) {
        cIn.value = "";
        setUnitMsg(tMsg, res.error, true);
        return;
      }
      cIn.value = res.converted.toFixed(1);
      setUnitMsg(tMsg, res.clinicalNote || "", false);
    });
    cIn.addEventListener("input", function () {
      var v = cIn.value.trim();
      if (v === "") { fIn.value = ""; setUnitMsg(tMsg, "", false); return; }
      var res = C.convertUnitTemp(v, "C");
      if (!res.ok) {
        fIn.value = "";
        setUnitMsg(tMsg, res.error, true);
        return;
      }
      fIn.value = res.converted.toFixed(1);
      setUnitMsg(tMsg, res.clinicalNote || "", false);
    });
  }

  /* ---- Hash / Jump Bar Highlighting ---- */
  function highlightHash() {
    var hash = (window.location.hash || "").replace(/^#/, "");
    var links = document.querySelectorAll(".jump-link");
    var cards = document.querySelectorAll("section.calc-card");
    for (var i = 0; i < links.length; i++) {
      var target = (links[i].getAttribute("href") || "").replace(/^#/, "");
      if (hash && target === hash) {
        links[i].classList.add("active");
        // Keep the current section's link visible when the bar is one scrolling row.
        var bar = links[i].parentNode;
        if (bar && bar.scrollWidth > bar.clientWidth) {
          bar.scrollLeft = Math.max(0, links[i].offsetLeft - 12);
        }
      } else {
        links[i].classList.remove("active");
      }
    }
    for (var j = 0; j < cards.length; j++) {
      if (hash && cards[j].id === hash) {
        cards[j].classList.add("calc-active");
      } else {
        cards[j].classList.remove("calc-active");
      }
    }
  }

  /* ---- Bind All Events ---- */
  function bindEvents() {
    var waterIds = ["water-vol", "water-unit", "water-bleach", "water-cloudy", "water-cold"];
    for (var i = 0; i < waterIds.length; i++) {
      byId(waterIds[i]).addEventListener("input", updateWater);
      byId(waterIds[i]).addEventListener("change", updateWater);
    }

    var bleachChips = document.querySelectorAll("[data-bleach-pct]");
    for (var b = 0; b < bleachChips.length; b++) {
      bleachChips[b].addEventListener("click", function (ev) {
        var btn = ev.currentTarget;
        byId("water-bleach").value = btn.getAttribute("data-bleach-pct");
        for (var k = 0; k < bleachChips.length; k++) {
          bleachChips[k].classList.remove("active");
        }
        btn.classList.add("active");
        updateWater();
      });
    }

    byId("water-timer-start").addEventListener("click", function () {
      if (!timerBatchValid || timerState === "running") { return; }
      if (timerRemainingSec <= 0 || timerState === "done") {
        var mins = byId("water-cold").checked ? 60 : 30;
        timerTargetSec = mins * 60;
        timerRemainingSec = timerTargetSec;
      }
      timerDeadlineMs = Date.now() + timerRemainingSec * 1000;
      timerState = "running";
      updateTimerDisplay("Counting down...", "");
      stopTimerInterval();
      timerInterval = setInterval(tickWaterTimer, 500);
    });

    byId("water-timer-pause").addEventListener("click", function () {
      if (timerState !== "running") { return; }
      if (timerDeadlineMs !== null) {
        timerRemainingSec = C.calcTimerRemainingSeconds(timerDeadlineMs, Date.now());
      }
      stopTimerInterval();
      timerDeadlineMs = null;
      timerState = "paused";
      updateTimerDisplay("Paused", "");
    });

    byId("water-timer-reset").addEventListener("click", function () {
      resetWaterTimer(byId("water-cold").checked ? 60 : 30);
    });

    document.addEventListener("visibilitychange", function () {
      if (!document.hidden && timerState === "running") {
        tickWaterTimer();
      }
    });

    byId("ors-vol").addEventListener("input", updateOrs);
    byId("ors-unit").addEventListener("change", updateOrs);

    var doseIds = [
      "dose-weight", "dose-weight-unit", "dose-mgkg", "dose-max-single",
      "dose-susp-mg", "dose-susp-ml", "dose-per-day", "dose-max-daily"
    ];
    for (var d = 0; d < doseIds.length; d++) {
      byId(doseIds[d]).addEventListener("input", updateDosing);
      byId(doseIds[d]).addEventListener("change", updateDosing);
    }

    var suspChips = document.querySelectorAll("[data-susp-mg]");
    for (var s = 0; s < suspChips.length; s++) {
      suspChips[s].addEventListener("click", function (ev) {
        var btn = ev.currentTarget;
        byId("dose-susp-mg").value = btn.getAttribute("data-susp-mg");
        byId("dose-susp-ml").value = btn.getAttribute("data-susp-ml");
        updateDosing();
      });
    }
    byId("dose-susp-clear").addEventListener("click", function () {
      byId("dose-susp-mg").value = "";
      byId("dose-susp-ml").value = "";
      updateDosing();
    });

    var canIds = ["can-elev", "can-elev-unit", "can-method", "can-base-min"];
    for (var c = 0; c < canIds.length; c++) {
      byId(canIds[c]).addEventListener("input", updateCanning);
      byId(canIds[c]).addEventListener("change", updateCanning);
    }

    var pwrIds = [
      "pwr-cap-mode", "pwr-total-wh", "pwr-volts", "pwr-ah",
      "pwr-dod", "pwr-soc", "pwr-eff",
      "pwr-solar-w", "pwr-sun-h", "pwr-derate",
      "pwr-temp", "pwr-temp-unit"
    ];
    for (var p = 0; p < pwrIds.length; p++) {
      byId(pwrIds[p]).addEventListener("input", updatePower);
      byId(pwrIds[p]).addEventListener("change", updatePower);
    }

    var effChips = document.querySelectorAll("[data-inv-eff]");
    for (var e = 0; e < effChips.length; e++) {
      effChips[e].addEventListener("click", function (ev) {
        var btn = ev.currentTarget;
        byId("pwr-eff").value = btn.getAttribute("data-inv-eff");
        for (var k = 0; k < effChips.length; k++) {
          effChips[k].classList.remove("active");
        }
        btn.classList.add("active");
        updatePower();
      });
    }

    var solarPresets = document.querySelectorAll("[data-solar-preset]");
    for (var sp = 0; sp < solarPresets.length; sp++) {
      solarPresets[sp].addEventListener("click", function (ev) {
        var btn = ev.currentTarget;
        byId("pwr-sun-h").value = btn.getAttribute("data-sun");
        byId("pwr-derate").value = btn.getAttribute("data-derate");
        updatePower();
      });
    }

    var devList = byId("pwr-device-list");
    var loadPresets = document.querySelectorAll("[data-pwr-preset]");

    function syncLoadPresetButtons() {
      var activeKeys = {};
      var rows = devList ? devList.querySelectorAll(".dev-row[data-preset-key]") : [];
      for (var i = 0; i < rows.length; i++) {
        var key = rows[i].getAttribute("data-preset-key");
        if (key) {
          activeKeys[key] = true;
        }
      }
      for (var m = 0; m < loadPresets.length; m++) {
        var k = loadPresets[m].getAttribute("data-pwr-preset");
        var on = Boolean(activeKeys[k]);
        loadPresets[m].classList.toggle("active", on);
        loadPresets[m].setAttribute("aria-pressed", on ? "true" : "false");
      }
    }

    function createDeviceRow(spec) {
      var portSel = el("select", { "class": "dev-port", "aria-label": "Power port" }, [
        el("option", { value: "dc" }, "DC (100%)"),
        el("option", { value: "ac" }, "AC Inv")
      ]);
      portSel.value = spec.port === "dc" ? "dc" : "ac";

      var nameIn = el("input", {
        type: "text",
        "class": "dev-name",
        "aria-label": "Device name",
        value: spec.name || "Custom load"
      });
      var wattsIn = el("input", {
        type: "number",
        "class": "dev-watts",
        "aria-label": "Device watts",
        min: "1",
        step: "any",
        inputmode: "decimal",
        value: String(spec.watts)
      });
      var hoursIn = el("input", {
        type: "number",
        "class": "dev-hours",
        "aria-label": "Hours per day",
        min: "0.01",
        max: "24",
        step: "any",
        inputmode: "decimal",
        value: String(spec.hours)
      });
      var rmBtn = el("button", {
        type: "button",
        "class": "dev-rm",
        "aria-label": "Remove device",
        title: "Remove device"
      }, "\u00d7");

      var rowAttrs = { "class": "dev-row" };
      if (spec.presetKey) {
        rowAttrs["data-preset-key"] = spec.presetKey;
      }
      if (spec.starter) {
        rowAttrs["data-starter"] = "1";
      }

      var row = el("div", rowAttrs, [
        el("div", { "class": "dev-cell dev-c-name" }, [
          el("span", { "class": "dev-lbl" }, "Device"),
          nameIn
        ]),
        el("div", { "class": "dev-cell dev-c-w" }, [
          el("span", { "class": "dev-lbl" }, "Watts"),
          wattsIn
        ]),
        el("div", { "class": "dev-cell dev-c-h" }, [
          el("span", { "class": "dev-lbl" }, "Hours/day"),
          hoursIn
        ]),
        el("div", { "class": "dev-cell dev-c-port" }, [
          el("span", { "class": "dev-lbl" }, "Port"),
          portSel
        ]),
        el("div", { "class": "dev-cell dev-c-wh" }, [
          el("span", { "class": "dev-lbl" }, "Daily"),
          el("span", { "class": "dev-wh" }, "--")
        ]),
        el("div", { "class": "dev-cell dev-c-rm" }, [rmBtn])
      ]);

      function onEdit() {
        row.removeAttribute("data-starter");
        updatePower();
      }
      nameIn.addEventListener("input", onEdit);
      wattsIn.addEventListener("input", onEdit);
      wattsIn.addEventListener("change", onEdit);
      hoursIn.addEventListener("input", onEdit);
      hoursIn.addEventListener("change", onEdit);
      portSel.addEventListener("change", onEdit);

      rmBtn.addEventListener("click", function () {
        var allRows = devList.querySelectorAll(".dev-row");
        if (allRows.length <= 1) {
          row.removeAttribute("data-preset-key");
          row.setAttribute("data-starter", "1");
          nameIn.value = "Household load";
          wattsIn.value = "50";
          hoursIn.value = "8";
          portSel.value = "ac";
        } else {
          devList.removeChild(row);
        }
        syncLoadPresetButtons();
        updatePower();
      });
      return row;
    }

    function ensureStarterRow() {
      if (devList && devList.querySelectorAll(".dev-row").length === 0) {
        devList.appendChild(createDeviceRow({
          name: "Household load",
          watts: 50,
          hours: 8,
          port: "ac",
          starter: true
        }));
      }
    }

    ensureStarterRow();

    var addDevBtn = byId("pwr-add-device");
    if (addDevBtn) {
      addDevBtn.addEventListener("click", function () {
        var starter = devList.querySelector('.dev-row[data-starter="1"]');
        if (starter) {
          starter.removeAttribute("data-starter");
        }
        devList.appendChild(createDeviceRow({
          name: "Custom device",
          watts: 50,
          hours: 2,
          port: "ac"
        }));
        updatePower();
      });
    }

    // Example loads add up as editable rows, each with its own DC (100%) vs. AC port,
    // without touching the global AC inverter efficiency setting.
    for (var lp = 0; lp < loadPresets.length; lp++) {
      loadPresets[lp].addEventListener("click", function (ev) {
        var btn = ev.currentTarget;
        var key = btn.getAttribute("data-pwr-preset");
        var existing = devList.querySelector('.dev-row[data-preset-key="' + key + '"]');
        if (existing) {
          devList.removeChild(existing);
          ensureStarterRow();
        } else {
          var starter = devList.querySelector('.dev-row[data-starter="1"]');
          if (starter && devList.querySelectorAll(".dev-row").length === 1) {
            devList.removeChild(starter);
          }
          devList.appendChild(createDeviceRow({
            presetKey: key,
            name: btn.getAttribute("data-name"),
            watts: btn.getAttribute("data-watts"),
            hours: btn.getAttribute("data-hours"),
            port: btn.getAttribute("data-port")
          }));
        }
        syncLoadPresetButtons();
        updatePower();
      });
    }

    bindUnitConverters();
    window.addEventListener("hashchange", highlightHash);
  }

  bindEvents();
  resetWaterTimer(30);
  updateWater();
  updateOrs();
  updateDosing();
  updateCanning();
  updatePower();
  highlightHash();
})();
"""


def _ref_link(href: str, label: str, *, secondary: bool = False) -> str:
    _ = secondary
    return f'<a class="ref-link" href="{html.escape(href, quote=True)}">{html.escape(label)}</a>'


def _build_reference_bars(
    indexed_doc_ids: set[str],
    *,
    static_site: bool = False,
) -> dict[str, str]:
    if static_site:
        return {
            "water": " &middot; ".join(
                [
                    _ref_link("../", "Printable Safe Water Card (B1)"),
                    _ref_link("../prep/", "Household Supply Planner"),
                ]
            ),
            "ors": _ref_link("../", "Printable Safe Water & ORS Card (B1)"),
            "dosing": _ref_link("../", "Printable Emergency Cards"),
            "canning": _ref_link("../prep/", "Household Supply Planner"),
            "power": _ref_link("../", "Printable Power & LiFePO4 Card (O1)"),
        }

    water_links: list[str] = []
    if "epa-emergency-water" in indexed_doc_ids:
        water_links.append(
            _ref_link(
                "/emergency/reader/epa-emergency-water/2",
                "Open EPA Water Disinfection Table (p. 2)",
            )
        )
    else:
        water_links.append(
            _ref_link(
                "/emergency/search?q=bleach+water+disinfection",
                "Search Manuals: Bleach Water Disinfection",
            )
        )

    ors_links: list[str] = []
    if "who-pocket-pediatrics" in indexed_doc_ids:
        ors_links.append(
            _ref_link(
                "/emergency/reader/who-pocket-pediatrics/1",
                "Open WHO Pocket Book of Pediatrics",
            )
        )
        ors_links.append(
            _ref_link(
                "/emergency/search?q=WHO+homemade+ORS+sugar+salt",
                "Search ORS Pages",
                secondary=True,
            )
        )
    else:
        ors_links.append(
            _ref_link(
                "/emergency/search?q=WHO+homemade+ORS+sugar+salt",
                "Search Manuals: WHO Homemade ORS",
            )
        )

    dosing_links: list[str] = []
    if "msf-essential-drugs" in indexed_doc_ids:
        dosing_links.append(
            _ref_link(
                "/emergency/reader/msf-essential-drugs/1",
                "Open MSF Essential Drugs",
            )
        )
    if "who-pocket-pediatrics" in indexed_doc_ids:
        dosing_links.append(
            _ref_link(
                "/emergency/reader/who-pocket-pediatrics/1",
                "Open WHO Pocket Pediatrics",
            )
        )
    dosing_links.append(
        _ref_link(
            "/emergency/search?q=pediatric+dosing+mg%2Fkg",
            "Search Manuals: Pediatric mg/kg Dosing",
            secondary=bool(dosing_links),
        )
    )

    canning_links: list[str] = []
    if "usda-home-canning-539" in indexed_doc_ids:
        canning_links.append(
            _ref_link(
                "/emergency/reader/usda-home-canning-539/35",
                "Open USDA Canning Altitude Table (p. 35)",
            )
        )
        canning_links.append(
            _ref_link(
                "/emergency/reader/usda-home-canning-539/5",
                "Open USDA Botulism Safety Boil (p. 5)",
                secondary=True,
            )
        )
    else:
        canning_links.append(
            _ref_link(
                "/emergency/search?q=USDA+pressure+canning+altitude+PSI",
                "Search Manuals: USDA Pressure Canning PSI",
            )
        )

    power_links = [
        _ref_link(
            "/emergency/binder",
            "Open Printable Prep Cards (Card O1: Power & LiFePO4)",
        )
    ]

    return {
        "water": " &middot; ".join(water_links),
        "ors": " &middot; ".join(ors_links),
        "dosing": " &middot; ".join(dosing_links),
        "canning": " &middot; ".join(canning_links),
        "power": " &middot; ".join(power_links),
    }


def render_calculators_page(
    indexed_doc_ids: set[str] | None = None,
    *,
    static_site: bool = False,
    show_ai_chat: bool = True,
    header_html: str | None = None,
    reference_bars: dict[str, str] | None = None,
    noscript_html: str | None = None,
    extra_head_html: str = "",
    footer_html: str | None = None,
) -> str:
    """Render the standalone, zero-CDN offline emergency calculators page."""
    docs = set(indexed_doc_ids) if indexed_doc_ids is not None else set()
    refs = (
        reference_bars
        if reference_bars is not None
        else _build_reference_bars(docs, static_site=static_site)
    )
    site_hdr = (
        header_html
        if header_html is not None
        else render_site_header(
            title="Emergency Calculators",
            subtitle=(
                "Offline water disinfection, oral rehydration, weight-based dosing, "
                "pressure canning, battery runtime, and unit conversion."
            ),
            active="calc",
            show_ai_chat=show_ai_chat,
            nav_label="Emergency portal navigation",
            static_site=static_site,
            static_prefix="../",
        )
    )
    default_noscript_links = (
        '<a href="../">Printable Prep Cards</a>'
        if static_site
        else '<a href="/emergency/binder">Printable Prep Cards</a> and '
        '<a href="/emergency/manuals">All Emergency Manuals</a>'
    )
    resolved_noscript = (
        noscript_html
        if noscript_html is not None
        else f"Static reference tables remain available in {default_noscript_links}."
    )
    resolved_footer = (
        footer_html
        if footer_html is not None
        else "Runs locally in your browser &middot; Works offline after load."
    )
    head_extra = f"\n  {extra_head_html}" if extra_head_html else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">{head_extra}
  <title>Emergency Calculators</title>
  <style>{_CSS}</style>
</head>
<body>
<div class="wrap">
  {site_hdr}

  <main>
  <noscript>
    <div class="callout-danger" role="alert">
      <strong>JavaScript is required for interactive calculators.</strong>
      {resolved_noscript}
    </div>
  </noscript>

  <nav class="jump-bar" aria-label="Calculator jump links">
    <a class="jump-link" href="#water">1. Bleach for Water</a>
    <a class="jump-link" href="#ors">2. Dehydration Drink</a>
    <a class="jump-link" href="#dosing">3. Child Dose</a>
    <a class="jump-link" href="#canning">4. Canning</a>
    <a class="jump-link" href="#power">5. Battery Runtime</a>
    <a class="jump-link" href="#units">6. Units</a>
  </nav>

  <!-- 1. Water Chlorination -->
  <section class="calc-card" id="water">
    <div class="calc-head">
      <h2>1. Emergency Water Chlorination (EPA Table)</h2>
      <span class="calc-tag">Water Safety</span>
    </div>
    <div class="form-grid">
      <div class="field">
        <label for="water-vol">Water Volume</label>
        <div class="input-row">
          <input id="water-vol" type="number" min="0.01" step="any" value="1"
            inputmode="decimal">
          <select id="water-unit" aria-label="Water volume unit">
            <option value="gal" selected>gal</option>
            <option value="L">L</option>
            <option value="qt">qt</option>
            <option value="mL">mL</option>
          </select>
        </div>
      </div>
      <div class="field">
        <label for="water-bleach">Unscented Bleach % NaOCl (1.0&ndash;12.5%)</label>
        <input id="water-bleach" type="number" min="1.0" max="12.5" step="0.05"
          value="6.0" inputmode="decimal">
        <div class="chip-row" aria-label="Common bleach strength presets">
          <button type="button" class="chip-btn active" data-bleach-pct="6.0">6.0%</button>
          <button type="button" class="chip-btn" data-bleach-pct="8.25">8.25%</button>
          <button type="button" class="chip-btn" data-bleach-pct="7.5">7.5%</button>
          <button type="button" class="chip-btn" data-bleach-pct="5.25">5.25%</button>
        </div>
      </div>
    </div>
    <div class="check-group">
      <label class="check-label">
        <input id="water-cloudy" type="checkbox">
        <span>Cloudy / colored / turbid water (pre-filter first; double dose)</span>
      </label>
      <label class="check-label">
        <input id="water-cold" type="checkbox">
        <span>Very cold water &lt;50&deg;F / 10&deg;C (EPA doubles dose; 60 min conservative wait)</span>
      </label>
    </div>

    <div id="water-result" class="result-box" aria-live="polite"></div>

    <div class="timer-box">
      <div>
        <div class="stat-label">Disinfection Contact Timer</div>
        <div id="water-timer-display" class="timer-display">30:00</div>
        <div id="water-timer-status" class="timer-status">Ready (30 min contact wait)</div>
      </div>
      <div class="timer-controls">
        <button id="water-timer-start" type="button" class="btn danger">Start</button>
        <button id="water-timer-pause" type="button" class="btn secondary">Pause</button>
        <button id="water-timer-reset" type="button" class="btn secondary">Reset</button>
      </div>
    </div>

    <div class="ref-bar">
      <span class="ref-label">Original Manual Reference:</span>
      {refs["water"]}
    </div>
  </section>

  <!-- 2. Oral Rehydration Solution -->
  <section class="calc-card" id="ors">
    <div class="calc-head">
      <h2>2. Homemade Oral Rehydration Solution (WHO ORS)</h2>
      <span class="calc-tag">Hydration</span>
    </div>
    <div class="form-grid">
      <div class="field">
        <label for="ors-vol">Safe Drinking Water Volume</label>
        <div class="input-row">
          <input id="ors-vol" type="number" min="0.05" step="any" value="1"
            inputmode="decimal">
          <select id="ors-unit" aria-label="ORS water unit">
            <option value="L" selected>L</option>
            <option value="mL">mL</option>
            <option value="qt">qt</option>
            <option value="gal">gal</option>
            <option value="cup">cup</option>
          </select>
        </div>
        <span class="hint">
          Exact WHO Annex 12 ratio: 6 level tsp sugar (30 g) + 0.5 level tsp salt (2.5 g) per 1 L.
        </span>
      </div>
    </div>

    <div id="ors-result" class="result-box" aria-live="polite"></div>

    <div class="ref-bar">
      <span class="ref-label">Original Manual Reference:</span>
      {refs["ors"]}
    </div>
  </section>

  <!-- 3. Weight-Based Dose & Liquid Suspension -->
  <section class="calc-card" id="dosing">
    <div class="calc-head">
      <h2>3. Weight-Based Dose &amp; Liquid Suspension Math</h2>
      <span class="calc-tag">Pediatric / Adult Arithmetic</span>
    </div>
    <div class="callout-danger">
      <strong>Check the prescribed dose and the concentration on the bottle.</strong>
      This tool does not know any medicine's dose. You supply the <code>mg/kg</code>
      (milligrams per kilogram of body weight) dose and its maximum limits, from the
      medicine's package insert, a pharmacist, clinician or poison control, or a manual
      page (references below). It never selects drugs or diagnoses conditions.
    </div>
    <div class="form-grid">
      <div class="field">
        <label for="dose-weight">Patient Weight</label>
        <div class="input-row">
          <input id="dose-weight" type="number" min="0.1" step="any"
            placeholder="e.g. 31" inputmode="decimal">
          <!-- Pounds first, like the gallons and feet defaults elsewhere on this page: a
               bathroom-scale number typed into a kg box more than doubles the dose. -->
          <select id="dose-weight-unit" aria-label="Patient weight unit">
            <option value="lb" selected>lb</option>
            <option value="kg">kg</option>
          </select>
        </div>
      </div>
      <div class="field">
        <label for="dose-mgkg">Dose (mg/kg per single dose)</label>
        <input id="dose-mgkg" type="number" min="0.001" step="any"
          placeholder="from package insert or manual" inputmode="decimal">
      </div>
    </div>

    <div class="form-grid">
      <div class="field">
        <label for="dose-susp-mg">Liquid Strength on the Bottle</label>
        <div class="input-row strength-row">
          <input id="dose-susp-mg" type="number" min="0.1" step="any"
            placeholder="e.g. 160" inputmode="decimal" aria-label="Strength: milligrams">
          <span class="unit-word">mg per</span>
          <input id="dose-susp-ml" type="number" min="0.1" step="any"
            placeholder="e.g. 5" inputmode="decimal" aria-label="Per this many milliliters">
          <span class="unit-word">mL</span>
        </div>
        <span class="hint">Printed on the label, for example &ldquo;160 mg per 5 mL&rdquo;.</span>
      </div>
    </div>
    <div class="chip-row" aria-label="Common liquid bottle concentrations">
      <button type="button" class="chip-btn" data-susp-mg="160" data-susp-ml="5">
        Bottle: 160 mg / 5 mL (verify label)
      </button>
      <button type="button" class="chip-btn" data-susp-mg="100" data-susp-ml="5">
        Bottle: 100 mg / 5 mL
      </button>
      <button type="button" class="chip-btn" data-susp-mg="250" data-susp-ml="5">
        Bottle: 250 mg / 5 mL
      </button>
      <button type="button" class="chip-btn" data-susp-mg="125" data-susp-ml="5">
        Bottle: 125 mg / 5 mL
      </button>
      <button type="button" class="chip-btn" id="dose-susp-clear">Clear Liquid</button>
    </div>

    <div class="group-label">Safety limits from the label or manual</div>
    <div class="form-grid">
      <div class="field">
        <label for="dose-max-single">Max Single Dose (mg)</label>
        <input id="dose-max-single" type="number" min="0.1" step="any"
          placeholder="e.g. 500" inputmode="decimal">
      </div>
      <div class="field">
        <label for="dose-per-day">Doses Per Day (1&ndash;24)</label>
        <input id="dose-per-day" type="number" min="1" max="24" step="1"
          placeholder="e.g. 3" inputmode="numeric">
      </div>
      <div class="field">
        <label for="dose-max-daily">Max Daily Dose (mg/day)</label>
        <input id="dose-max-daily" type="number" min="0.1" step="any"
          placeholder="e.g. 1500" inputmode="decimal">
      </div>
    </div>

    <div id="dose-result" class="result-box" aria-live="polite"></div>

    <div class="ref-bar">
      <span class="ref-label">Original Manual References:</span>
      {refs["dosing"]}
    </div>
  </section>

  <!-- 4. USDA Pressure Canning & High-Altitude Boil -->
  <section class="calc-card" id="canning">
    <div class="calc-head">
      <h2>4. USDA Pressure Canning &amp; High-Altitude Boil</h2>
      <span class="calc-tag">Food &amp; Water Safety</span>
    </div>
    <p>Use a tested recipe for your food and jar size.</p>
    <div class="form-grid">
      <div class="field">
        <label for="can-elev">Elevation (required; enter 0 for sea level)</label>
        <div class="input-row">
          <input id="can-elev" type="number" step="any"
            placeholder="Enter your elevation (e.g. 0, 2500)">
          <select id="can-elev-unit" aria-label="Elevation unit">
            <option value="ft" selected>ft</option>
            <option value="m">m</option>
          </select>
        </div>
      </div>
      <div class="field">
        <label for="can-method">Canning Method (USDA AIB 539)</label>
        <select id="can-method">
          <option value="dial" selected>Dial-Gauge Pressure Canner (Low-Acid)</option>
          <option value="weighted">Weighted-Gauge Pressure Canner (Low-Acid)</option>
          <option value="water_bath">
            Boiling-Water Bath (High-Acid ONLY, pH &le; 4.6)
          </option>
        </select>
      </div>
      <div id="can-base-wrap" class="field hidden">
        <label for="can-base-min">Recipe Sea-Level Water-Bath Minutes (1&ndash;600)</label>
        <input id="can-base-min" type="number" min="1" max="600" step="1"
          placeholder="Recipe sea-level minutes (1-600)" inputmode="numeric">
      </div>
    </div>

    <div id="can-result" class="result-box" aria-live="polite"></div>

    <div class="ref-bar">
      <span class="ref-label">Original Manual Reference:</span>
      {refs["canning"]}
    </div>
  </section>

  <!-- 5. LiFePO4 Battery & Solar Autonomy -->
  <section class="calc-card" id="power">
    <div class="calc-head">
      <h2>5. LiFePO4 Battery &amp; Solar Autonomy</h2>
      <span class="calc-tag">Off-Grid Power</span>
    </div>
    <div class="form-grid">
      <div class="field">
        <label for="pwr-cap-mode">Battery Capacity Input</label>
        <select id="pwr-cap-mode">
          <option value="wh" selected>Watt-hours (Wh) directly</option>
          <option value="volts_ah">Volts &times; Amp-hours (Ah)</option>
        </select>
      </div>
      <div id="pwr-cap-wh-wrap" class="field">
        <label for="pwr-total-wh">Battery Capacity (Wh)</label>
        <input id="pwr-total-wh" type="number" min="1" step="any" value="1280"
          inputmode="decimal">
      </div>
      <div id="pwr-cap-v-wrap" class="field hidden">
        <label for="pwr-volts">Battery Voltage (V)</label>
        <input id="pwr-volts" type="number" min="1" step="any" value="12.8"
          inputmode="decimal">
      </div>
      <div id="pwr-cap-ah-wrap" class="field hidden">
        <label for="pwr-ah">Battery Capacity (Ah)</label>
        <input id="pwr-ah" type="number" min="1" step="any" value="100"
          inputmode="decimal">
      </div>
    </div>

    <div class="field" style="margin-bottom:0.85rem;">
      <div class="dev-toolbar">
        <label>Devices &amp; Daily Duty Cycle</label>
        <button type="button" class="btn secondary small" id="pwr-add-device">+ Add Device</button>
      </div>
      <div class="dev-head" aria-hidden="true">
        <span>Device</span>
        <span>Watts</span>
        <span>Hours/day</span>
        <span>Port</span>
        <span>Daily</span>
        <span></span>
      </div>
      <div class="dev-table" id="pwr-device-list" role="region" aria-label="Device duty-cycle rows"></div>
      <label style="margin-top:0.2rem;">Quick-Add Presets (tap to add row; tap again to remove)</label>
      <div class="chip-row" aria-label="Example battery loads; each one adds a row to the device list">
        <button type="button" class="chip-btn" data-pwr-preset="router"
          data-name="Router / Fiber" data-watts="10" data-hours="24" data-port="dc"
          aria-pressed="false">
          Router (~10W DC, 24h)
        </button>
        <button type="button" class="chip-btn" data-pwr-preset="cpap"
          data-name="CPAP (DC adapter)" data-watts="35" data-hours="8" data-port="dc"
          aria-pressed="false">
          CPAP (~35W DC, 8h)
        </button>
        <button type="button" class="chip-btn" data-pwr-preset="hepa"
          data-name="HEPA Purifier" data-watts="15" data-hours="24" data-port="ac"
          aria-pressed="false">
          HEPA Purifier (~15W AC, 24h)
        </button>
        <button type="button" class="chip-btn" data-pwr-preset="blanket"
          data-name="Electric Blanket" data-watts="50" data-hours="8" data-port="ac"
          aria-pressed="false">
          Electric Blanket (~50W AC, 8h)
        </button>
        <button type="button" class="chip-btn" data-pwr-preset="fridge"
          data-name="Refrigerator (avg)" data-watts="50" data-hours="24" data-port="ac"
          aria-pressed="false">
          Fridge (~50W avg AC, 24h)
        </button>
        <button type="button" class="chip-btn" data-pwr-preset="ai_burst"
          data-name="Local AI Server (4x 15m)" data-watts="180" data-hours="1" data-port="ac"
          aria-pressed="false">
          Local AI Server &mdash; 15m Bursts (~180W AC, 1h)
        </button>
        <button type="button" class="chip-btn" data-pwr-preset="inv_idle"
          data-name="AC Inverter Idle" data-watts="15" data-hours="1" data-port="ac"
          aria-pressed="false">
          AC Inverter Idle (~15W AC, 1h)
        </button>
        <button type="button" class="chip-btn" data-pwr-preset="instant_pot"
          data-name="Instant Pot Meal" data-watts="1000" data-hours="0.2" data-port="ac"
          aria-pressed="false">
          Instant Pot Meal (~1,000W AC, 0.2h)
        </button>
        <button type="button" class="chip-btn" data-pwr-preset="kettle"
          data-name="Electric Kettle (0.5 L)" data-watts="1500" data-hours="0.08" data-port="ac"
          aria-pressed="false">
          Kettle Boil (~1,500W AC, 0.08h)
        </button>
      </div>
      <span id="pwr-load-sum" class="hint" aria-live="polite"></span>
    </div>

    <!-- Settings with safe defaults stay folded, so the answer sits close to the two numbers
         most people enter (capacity and load). Each summary shows the values in use. -->
    <details class="adv-fields" id="pwr-adv-battery">
      <summary id="pwr-adv-battery-sum">Battery settings</summary>
      <div class="form-grid">
        <div class="field">
          <label for="pwr-dod">Usable Depth of Discharge (10&ndash;100%)</label>
          <input id="pwr-dod" type="number" min="10" max="100" step="1" value="80"
            inputmode="decimal">
        </div>
        <div class="field">
          <label for="pwr-soc">Starting State of Charge (0&ndash;100%)</label>
          <input id="pwr-soc" type="number" min="0" max="100" step="1" value="100"
            inputmode="decimal">
        </div>
        <div class="field">
          <label for="pwr-eff">Inverter Efficiency (50&ndash;100%)</label>
          <input id="pwr-eff" type="number" min="50" max="100" step="1" value="85"
            inputmode="decimal">
          <div class="chip-row">
            <button type="button" class="chip-btn" data-inv-eff="100">100% Direct DC</button>
            <button type="button" class="chip-btn active" data-inv-eff="85">
              85% AC Inverter
            </button>
          </div>
        </div>
      </div>
    </details>
    <details class="adv-fields" id="pwr-adv-solar">
      <summary id="pwr-adv-solar-sum">Solar &amp; temperature: no panels, battery at 65&deg;F</summary>
      <div class="field" style="margin-bottom:0.55rem;">
        <label>Solar Conditions (sets sun hours &amp; real-world efficiency)</label>
        <div class="chip-row" aria-label="Solar condition presets">
          <button type="button" class="chip-btn" data-solar-preset="clear"
            data-sun="5" data-derate="75" aria-pressed="false">
            Clear Sun (5h, 75%)
          </button>
          <button type="button" class="chip-btn" data-solar-preset="fog"
            data-sun="1.5" data-derate="65" aria-pressed="false">
            Coastal Fog / Overcast (1.5h, 65%)
          </button>
          <button type="button" class="chip-btn" data-solar-preset="balcony"
            data-sun="1.5" data-derate="50" aria-pressed="false">
            Apartment Balcony (1.5h, 50%)
          </button>
        </div>
      </div>
      <div class="form-grid">
        <div class="field">
          <label for="pwr-solar-w">Solar Panel Array (Watts)</label>
          <input id="pwr-solar-w" type="number" min="0" step="any" value="0"
            inputmode="decimal">
        </div>
        <div class="field">
          <label for="pwr-sun-h">Peak Sun Hours / Day (0&ndash;16)</label>
          <input id="pwr-sun-h" type="number" min="0" max="16" step="any" value="4"
            inputmode="decimal">
        </div>
        <div class="field">
          <label for="pwr-derate">Real-world solar efficiency % (75% is typical)</label>
          <input id="pwr-derate" type="number" min="10" max="100" step="1" value="75"
            inputmode="decimal">
        </div>
        <div class="field">
          <label for="pwr-temp">Battery Temperature</label>
          <div class="input-row">
            <input id="pwr-temp" type="number" step="any" value="65" placeholder="e.g. 65 or 18">
            <select id="pwr-temp-unit" aria-label="Battery temperature unit">
              <option value="F" selected>&deg;F</option>
              <option value="C">&deg;C</option>
            </select>
          </div>
        </div>
      </div>
    </details>

    <div id="pwr-result" class="result-box" aria-live="polite"></div>

    <div class="ref-bar">
      <span class="ref-label">Original Prep Card Reference:</span>
      {refs["power"]}
    </div>
  </section>

  <!-- 6. Quick Unit Converter -->
  <section class="calc-card" id="units">
    <div class="calc-head">
      <h2>6. Quick Unit Converter (Instant Bidirectional)</h2>
      <span class="calc-tag">Weight &amp; Temperature</span>
    </div>
    <div class="unit-pair">
      <div class="field">
        <label for="unit-lb">Pounds (lb)</label>
        <input id="unit-lb" type="number" min="0" step="any" placeholder="e.g. 33.1"
          inputmode="decimal">
      </div>
      <div class="unit-arrow" aria-hidden="true">&harr;</div>
      <div class="field">
        <label for="unit-kg">Kilograms (kg)</label>
        <input id="unit-kg" type="number" min="0" step="any" placeholder="e.g. 15.0"
          inputmode="decimal">
      </div>
    </div>
    <div id="unit-weight-msg" class="hint" role="alert" aria-live="polite"></div>
    <div class="unit-pair">
      <div class="field">
        <label for="unit-f">Fahrenheit (&deg;F)</label>
        <input id="unit-f" type="number" step="any" placeholder="e.g. 100.4 or -4">
      </div>
      <div class="unit-arrow" aria-hidden="true">&harr;</div>
      <div class="field">
        <label for="unit-c">Celsius (&deg;C)</label>
        <input id="unit-c" type="number" step="any" placeholder="e.g. 38.0 or -20">
      </div>
    </div>
    <div id="unit-temp-msg" class="hint" role="alert" aria-live="polite"></div>
    <table class="ref-table">
      <thead>
        <tr>
          <th>Clinical / Field Threshold</th>
          <th>Fahrenheit</th>
          <th>Celsius</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td>LiFePO4 Charge Cutoff (DO NOT CHARGE)</td>
          <td>&le; 32.0 &deg;F</td>
          <td>&le; 0.0 &deg;C</td>
        </tr>
        <tr>
          <td>Cold Water Disinfection (EPA double dose, 60 min wait)</td>
          <td>&lt; 50.0 &deg;F</td>
          <td>&lt; 10.0 &deg;C</td>
        </tr>
        <tr>
          <td>Hypothermia Threshold</td>
          <td>&lt; 95.0 &deg;F</td>
          <td>&lt; 35.0 &deg;C</td>
        </tr>
        <tr>
          <td>Fever Threshold</td>
          <td>&ge; 100.4 &deg;F</td>
          <td>&ge; 38.0 &deg;C</td>
        </tr>
      </tbody>
    </table>
  </section>
  </main>

  <footer class="site-ftr">
    {resolved_footer}
  </footer>
</div>

  <script id="stormlamp-calc-engine">
{_ENGINE_JS}
  </script>
  <script id="stormlamp-calc-ui">
{_UI_JS}
  </script>
</body>
</html>
"""
