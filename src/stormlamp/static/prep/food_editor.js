// This editor only changes the browser's planner record. Keep food names out
// of the situation record and the separate "Copy for AI Assistant" prompt.
window.StormlampFoodEditor = function (setGoal, saveRows) {
  "use strict";
  const food = window.StormlampFood;
  const $ = id => document.getElementById("food-" + id);
  const rows = new Map();
  const starters = "Other starter foods";
  const closed = new Set();
  const sections = [];
  const range = $("mix");
  const field = $("no-cook");
  let current, metric;
  const dialog = $("editor");

  function goal(value) {
    if (food.count(value) && value <= current.d) setGoal(null, value);
  }
  field.onfocus = () => field.select();
  field.oninput = () => goal(field.valueAsNumber);
  field.onblur = () => { field.value = current.noCookDays; };
  field.onkeydown = e => { if (e.key === "Enter") field.blur(); };
  range.oninput = () => goal(range.valueAsNumber);
  $("mode-mix").onclick = () => setGoal(null, null);
  $("mode-nocook").onclick = () => setGoal("no_cook", null);
  $("apply").onclick = () => saveRows(current.proposal, current.goal);
  $("keep").onclick = () => saveRows(current.groceries, current.goal);

  function quantity(row, item, key) {
    const [minus, input, plus] = row.querySelector("." + key).children;
    const label = item.name + ", " + (key === "plan" ? "Plan" : "Have");
    input.setAttribute("aria-label", label);
    input.max = food.maxCount;
    minus.setAttribute("aria-label", "Decrease " + label);
    plus.setAttribute("aria-label", "Increase " + label);
    function change(value) {
      if (!food.count(value) || item[key] === value) return;
      item[key] = value;
      if (key === "plan") item.fixed = true;
      saveRows(current.groceries);
    }
    input.onfocus = () => input.select();
    input.oninput = () => change(input.valueAsNumber);
    input.onblur = () => { input.value = item[key]; };
    input.onkeydown = e => { if (e.key === "Enter") input.blur(); };
    minus.onclick = () => change(item[key] - 1);
    plus.onclick = () => change(item[key] + 1);
  }

  function groupName(item) {
    if (!item.fixed && !food.stock(item)) return starters;
    return food.templates.get(item.key)?.group || "Other foods";
  }

  function addSection(name, members) {
    const heading = document.createElement("h3");
    const toggle = document.createElement("button");
    const summary = document.createElement("span");
    const panel = document.createElement("div");
    panel.className = "food-members";
    panel.id = "food-members-" + sections.length;
    summary.id = panel.id + "-status";
    toggle.type = "button";
    toggle.append(name, summary);
    toggle.setAttribute("aria-label", name);
    toggle.setAttribute("aria-describedby", summary.id);
    toggle.setAttribute("aria-controls", panel.id);
    function sync() {
      panel.hidden = closed.has(name);
      toggle.setAttribute("aria-expanded", String(!panel.hidden));
    }
    toggle.onclick = () => {
      if (panel.hidden) closed.delete(name);
      else closed.add(name);
      sync();
    };
    sync();
    heading.append(toggle);
    $("list").append(heading, panel);
    sections.push({heading, summary, members});
    return panel;
  }

  function drawList(items) {
    $("list").replaceChildren();
    rows.clear();
    sections.length = 0;
    const groups = new Map(food.catalog.map(f => [f.group, []]));
    groups.set("Other foods", []);
    groups.set(starters, []);
    for (const item of items) groups.get(groupName(item)).push(item);
    for (const [group, members] of groups) {
      if (!members.length) continue;
      const panel = addSection(group, members);
      for (const item of members) {
        const row = $("row").content.firstElementChild.cloneNode(true);
        row.setAttribute("aria-label", item.name);
        row.querySelector(".name").textContent = item.name;
        row.querySelector(".pack").textContent = food.pack(item, metric);
        row.querySelector(".unknown").hidden = item.kcal !== null;
        row.querySelector(".prep-print").textContent = item.ready ? " · Ready to eat" : "";
        row.querySelector(".product").onclick = () => openEditor(item);
        quantity(row, item, "plan");
        quantity(row, item, "have");
        panel.append(row);
        rows.set(item, row);
      }
    }
    if (!items.length) $("list").textContent = "Choose Add food to start your list.";
  }

  function updateRow(row, f) {
    row.classList.toggle("unused", !food.stock(f));
    for (const key of ["plan", "have"]) {
      const [minus, input, plus, print] = row.querySelector("." + key).children;
      if (input.valueAsNumber !== f[key]) input.value = f[key];
      minus.disabled = f[key] === 0;
      plus.disabled = f[key] === food.maxCount;
      print.textContent = f[key];
      input.classList.toggle("large", f[key] > 999);
    }
    const cell = row.querySelector(".buy");
    const n = food.buy(f);
    const label = n ? n + " " + (n === 1 ? f.unit : food.units[f.unit]) : f.plan ? "Stocked" : "None planned";
    if (cell.getAttribute("aria-label") === label) return;
    cell.setAttribute("aria-label", label);
    cell.classList.toggle("stocked", !!f.plan && !n);
    cell.textContent = n ? String(n) : f.plan ? "✓" : "–";
    if (f.plan) {
      const unit = document.createElement("span");
      unit.textContent = " " + (n ? n === 1 ? f.unit : food.units[f.unit] : "Stocked");
      cell.append(unit);
    }
  }

  function render(p, useMetric, allNoCook) {
    if (dialog.open && (editing || copyOf) && !p.groceries.includes(editing || copyOf)) {
      dialog.close();
    }
    const rebuild = current?.groceries !== p.groceries || metric !== useMetric;
    current = p;
    metric = useMetric;
    field.max = range.max = p.d;
    if (document.activeElement !== field) field.value = p.noCookDays;
    range.value = p.noCookDays;
    range.setAttribute("aria-valuetext", p.noCookDays + " of " + food.days(p.d));
    const suggested = !allNoCook && p.noCookDays === p.suggested;
    $("mode-mix").textContent = (suggested ? "Suggested " : "Use ") + food.days(p.suggested);
    for (const [id, active] of [["mode-mix", suggested], ["mode-nocook", allNoCook]]) {
      $(id).classList.toggle("active", active);
      $(id).setAttribute("aria-pressed", String(active));
    }
    const changed = p.proposal?.filter((f, i) => f.plan !== p.groceries[i].plan).length;
    $("proposal").hidden = !changed;
    if (changed) {
      $("message").textContent = "Keep your list or update " + changed +
        (changed === 1 ? " suggested quantity." : " suggested quantities.") +
        " Your edits and Have counts stay the same.";
    }
    for (const key of ["hand", "full", "coldHand", "coldFull"]) {
      const [value, track] = $(key).children;
      const label = food.coverage(p.totals[key], p.dailyKcal);
      if (value.textContent !== label) value.textContent = label;
      track.style.setProperty("--filled", Math.min(100, p.totals[key] * 100 / (p.d * p.dailyKcal)) + "%");
    }
    const short = food.shortfall(p);
    $("short").hidden = !short;
    $("short").textContent = short ? "Fully stocked · " + short : "";
    $("missing").hidden = !p.totals.missing;
    $("missing").textContent = food.missing(p);
    $("stock").textContent = p.totals.count ? p.totals.stocked + " of " + p.totals.count + " items stocked" : "No items planned";
    $("goal").textContent = short ? "Below goal" : "Plan meets goal";
    if (rebuild) drawList(p.groceries);
    for (const {heading, summary, members} of sections) {
      const {stocked, count} = food.progress(members);
      heading.classList.toggle("unused", !members.some(food.stock));
      summary.textContent = count ? stocked + " of " + count + " stocked" :
        members.length + (members.length === 1 ? " food" : " foods");
    }
    for (const [item, row] of rows) updateRow(row, item);
  }

  // Changes in the dialog remain drafts until Save. A duplicate inherits
  // package details but never adds a second copy of the original inventory.
  let editing, copyOf, originalSize, originalKcal, estimated;
  const normalized = value => value.toLowerCase().replace(/\s/g, "");
  const blank = {name: "", size: "", unit: "package", key: "", kcal: null, ready: false};
  for (const unit of Object.keys(food.units)) $("unit").add(new Option(unit, unit));
  const choices = [...food.catalog].sort((a, b) => a.name.localeCompare(b.name));
  for (const item of choices) $("similar").add(new Option(item.name, item.key));

  function explainCalories() {
    const empty = $("energy").value === "";
    $("source").hidden = !estimated || empty;
    $("hint").textContent = empty ? "Leave blank to skip this food in the day counts." :
      "Use the whole package. Multiply calories per serving by servings per package.";
  }
  function details(f) {
    $("similar").value = f.key;
    $("size").value = originalSize = f.size;
    $("unit").value = f.unit;
    $("energy").value = f.kcal ?? "";
    originalKcal = f.kcal;
    estimated = f.estimated ?? f.kcal !== null;
    $("ready").checked = f.ready;
    explainCalories();
  }
  $("similar").onchange = () => {
    const item = food.templates.get($("similar").value) || blank;
    if (!$("name").value.trim() || $("name").value === $("name").defaultValue) {
      $("name").value = item.name;
    }
    $("name").defaultValue = item.name;
    $("name").setCustomValidity("");
    details(item);
  };
  $("energy").oninput = () => {
    estimated = false;
    originalSize = $("size").value;
    originalKcal = $("energy").value === "" ? null : $("energy").valueAsNumber;
    explainCalories();
  };
  $("size").oninput = () => {
    const same = normalized($("size").value) === normalized(originalSize);
    $("energy").value = same ? originalKcal ?? "" : "";
    explainCalories();
    if (!same && originalKcal !== null) {
      $("hint").textContent = "Size changed. Enter the new package calories or leave blank to skip it in day counts.";
    }
  };

  function mode(removing = false) {
    $("fields").hidden = removing;
    $("remove-text").hidden = $("confirm-remove").hidden = !removing;
    $("duplicate").hidden = $("remove").hidden = !editing || removing;
    $("save").hidden = removing;
    $("title").textContent = removing ? "Remove food?" : editing ? "Edit food" : copyOf ? "Duplicate food" : "Add food";
    $("draft-note").hidden = !!editing;
    $("draft-note").textContent = copyOf ? "Give the copy a name. Plan and Have start at 0." :
      "Choose a similar food to fill in the details.";
  }
  function openEditor(item) {
    editing = item;
    copyOf = null;
    $("name").value = item?.name || "";
    $("name").defaultValue = food.templates.get(item?.key)?.name || "";
    $("name").setCustomValidity("");
    details(item || blank);
    mode();
    dialog.showModal();
    dialog.scrollTop = 0;
    $("name").select();
  }
  $("add").onclick = () => openEditor(null);
  $("name").oninput = () => $("name").setCustomValidity("");
  $("duplicate").onclick = () => {
    copyOf = editing;
    editing = null;
    mode();
    $("name").focus();
    $("name").select();
    dialog.scrollTop = 0;
  };
  $("remove").onclick = () => {
    $("remove-text").textContent = "Remove “" + editing.name + "” and its package counts from your list?";
    mode(true);
    $("cancel").focus();
  };
  $("confirm-remove").onclick = () => {
    const ordered = [...rows.keys()].filter(item => !rows.get(item).parentElement.hidden);
    const i = ordered.indexOf(editing);
    const next = ordered[i + 1] || ordered[i - 1];
    dialog.close();
    saveRows(current.groceries.filter(f => f !== editing));
    (next ? rows.get(next).querySelector(".product") : $("add")).focus({preventScroll: true});
  };
  $("cancel").onclick = () => {
    if (!$("fields").hidden) return dialog.close();
    mode();
    $("remove").focus();
  };
  dialog.querySelector(".close").onclick = () => dialog.close();
  $("edit").onsubmit = e => {
    e.preventDefault();
    if ($("fields").hidden) return;
    const name = $("name").value.trim();
    if (!name) {
      $("name").setCustomValidity("Enter a food name.");
      $("name").reportValidity();
      return;
    }
    const item = {
      name, key: $("similar").value, size: $("size").value.trim(), unit: $("unit").value,
      ready: $("ready").checked, kcal: $("energy").value === "" ? null : $("energy").valueAsNumber,
      estimated: estimated && $("energy").value !== "", plan: editing?.plan || 0, have: editing?.have || 0,
      fixed: true
    };
    const items = current.groceries.slice();
    if (editing) items[items.indexOf(editing)] = item;
    else items.splice(copyOf ? items.indexOf(copyOf) + 1 : items.length, 0, item);
    dialog.close();
    closed.delete(groupName(item));
    saveRows(items);
    const row = rows.get(item);
    row.querySelector(editing ? ".product" : ".plan input").focus({preventScroll: true});
    row.scrollIntoView({block: "nearest"});
    row.classList.add("flash");
    setTimeout(() => row.classList.remove("flash"), 1800);
  };
  return {render};
};
