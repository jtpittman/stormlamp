// Home, Stay, Leave, and the planner share these two existing browser records.
// Plan answers and checklist entries never move between them.
window.StormlampHousehold = (function () {
  "use strict";
  const SITUATION = "stormlamp-situation";
  const PLANNER = "stormlamp_prep_v2";
  const WEATHER = {hot: "extreme_heat", cold: "extreme_cold"};

  function load(key) {
    try {
      const value = JSON.parse(localStorage.getItem(key));
      if (value && typeof value === "object" && !Array.isArray(value)) return value;
    } catch (_) {}
    return {};
  }

  function list(value) {
    return Array.isArray(value) ? value : [];
  }

  function setChoice(choices, name, selected) {
    if (selected) choices.add(name);
    else choices.delete(name);
  }

  function syncMembers(sit, cats) {
    const members = new Set(list(sit.household));
    setChoice(members, "children", sit.counts.children > 0);
    setChoice(members, "pets", sit.counts.dogs > 0 || cats > 0);
    sit.household = Array.from(members);
  }

  function weatherFor(conditions) {
    return Object.keys(WEATHER).filter(key => conditions.includes(WEATHER[key]));
  }

  function plannerSettings(sit, saved) {
    const prep = Object.assign({}, saved, sit.counts);
    prep.gear = list(saved.gear);
    prep.meds = list(saved.meds);
    const conditions = new Set(list(saved.conds));
    if (Array.isArray(sit.weather)) {
      Object.keys(WEATHER).forEach(key => {
        setChoice(conditions, WEATHER[key], sit.weather.includes(key));
      });
    }
    prep.conds = Array.from(conditions);
    if (sit.home) prep.dwelling = sit.home === "house" ? "house" : "apartment";
    // These questions overlap only partly. Keep the planner's more specific answers.
    if (typeof saved.pregnantOrNursing !== "boolean") {
      prep.pregnantOrNursing = sit.household.includes("baby");
    }
    if (!Array.isArray(saved.meds) && sit.household.includes("medical")) {
      prep.meds = ["daily_rx_meds"];
    }
    return prep;
  }

  function read() {
    const sit = load(SITUATION);
    const saved = load(PLANNER);
    const hasCounts = Number.isInteger(sit.counts?.adults) || Number.isInteger(saved.adults);
    const members = list(sit.household);
    // Earlier versions updated counts without updating the corresponding choices.
    function count(key, max, fallback) {
      const n = Number.isInteger(sit.counts?.[key]) ? sit.counts[key] : saved[key];
      return Number.isInteger(n) ? Math.max(0, Math.min(max, n)) : fallback;
    }
    sit.counts = {
      adults: count("adults", 20, 2),
      children: count("children", 20, members.includes("children") ? 1 : 0),
      dogs: count("dogs", 10, members.includes("pets") && !saved.cats ? 1 : 0)
    };
    if (!sit.counts.adults && (!sit.counts.children || saved.infants)) sit.counts.adults = 1;
    syncMembers(sit, saved.cats);
    if (!Array.isArray(sit.weather)) sit.weather = weatherFor(list(saved.conds));
    if (sit.home === undefined && saved.dwelling === "apartment") sit.home = "apartment";
    return {sit, prep: plannerSettings(sit, saved), hasCounts};
  }

  function save(sit, prep) {
    try {
      localStorage.setItem(SITUATION, JSON.stringify(sit));
      if (prep) localStorage.setItem(PLANNER, JSON.stringify(prep));
      return true;
    } catch (_) { return false; }
  }

  function saveHome(sit) {
    const saved = load(PLANNER);
    syncMembers(sit, saved.cats);
    const prep = plannerSettings(sit, saved);
    const ok = save(sit, Object.keys(saved).length ? prep : null);
    document.dispatchEvent(new CustomEvent("stormlamp-situation", {detail: {sit, prep, hasCounts: true}}));
    return ok;
  }

  function savePlanner(prep, changedDwelling) {
    const sit = load(SITUATION);
    sit.counts = {adults: prep.adults, children: prep.children, dogs: prep.dogs};
    syncMembers(sit, prep.cats);
    const weather = weatherFor(prep.conds);
    if (weather.length || !list(sit.weather).includes("mild")) sit.weather = weather;
    if (changedDwelling || sit.home) {
      if (prep.dwelling === "house" || sit.home !== "highrise") sit.home = prep.dwelling;
    }
    return save(sit, prep);
  }

  function watch(refresh) {
    window.addEventListener("storage", function (event) {
      if (!event.key || event.key === SITUATION || event.key === PLANNER) refresh();
    });
    window.addEventListener("pageshow", function (event) {
      if (event.persisted) refresh();
    });
  }

  return {read, saveHome, savePlanner, watch};
})();
