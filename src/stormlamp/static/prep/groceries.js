// The catalog is embedded at build time. Only the planner ever reads edited rows.
window.StormlampFood = (function () {
  "use strict";

  const catalog = __STORMLAMP_PACKAGES__;
  const templates = new Map(catalog.map(p => [p.key, p]));
  const units = {
    package: "packages", can: "cans", bag: "bags", box: "boxes", jar: "jars",
    bottle: "bottles", tub: "tubs", pouch: "pouches", carton: "cartons", packet: "packets",
    bar: "bars", tin: "tins"
  };
  const maxCount = 999999;
  const count = n => Number.isInteger(n) && n >= 0 && n <= maxCount;
  const stock = food => Math.max(food.plan, food.have);
  const buy = food => Math.max(0, food.plan - food.have);
  const days = n => n + (n === 1 ? " day" : " days");

  function fresh() {
    return catalog.filter(p => p.share).map(p => ({
      key: p.key, name: p.name, size: p.size, unit: p.unit, ready: p.ready,
      kcal: p.kcal, estimated: true, plan: 0, have: 0, fixed: false
    }));
  }

  // A missing record means a fresh plan. An empty list is a valid saved choice.
  function restore(saved) {
    if (!saved || !Array.isArray(saved.rows) || typeof saved.goal !== "string") return null;
    const keys = new Set();
    const rows = [];
    for (const f of saved.rows) {
      if (!f || typeof f.name !== "string" || !f.name.trim() || typeof f.size !== "string" ||
          !Object.hasOwn(units, f.unit) || typeof f.ready !== "boolean" ||
          !count(f.plan) || !count(f.have) ||
          !(f.kcal === null || (Number.isFinite(f.kcal) && f.kcal >= 0 && f.kcal <= 10000000))) {
        return null;
      }
      const template = templates.get(f.key);
      const fixed = f.fixed || !template?.share || keys.has(f.key) || template.kcal !== f.kcal ||
        template.ready !== f.ready;
      if (!fixed) keys.add(f.key);
      rows.push({
        key: template?.key || "", name: f.name, size: f.size, unit: f.unit, ready: f.ready,
        kcal: f.kcal, estimated: !!f.estimated, plan: f.plan, have: f.have, fixed: !!fixed
      });
    }
    return {rows, goal: saved.goal};
  }

  // Mirror food_plan.starter_packages. With edits, take existing packages and
  // user-set targets out of the budget before scaling the remaining rows.
  function suggest(rows, p) {
    const next = rows.map(f => ({...f}));
    function allocate(ready, budget) {
      const group = next.filter(f => f.ready === ready);
      let available = group.filter(f => !f.fixed);
      const fixed = group.filter(f => f.fixed);
      let used = fixed.reduce((sum, f) => sum + stock(f) * (f.kcal || 0), 0);
      const share = f => templates.get(f.key).share;
      // An item already stocked beyond its share reduces the remaining budget.
      while (available.length) {
        const scale = Math.max(0, budget - used) / available.reduce((n,f) => n + share(f) * f.kcal, 0);
        const spare = available.filter(f => f.have > share(f) * scale);
        if (!spare.length) {
          for (const f of available) {
            f.plan = Math.floor(share(f) * scale);
            used += f.plan * f.kcal;
          }
          while (used < budget) {
            function priority(f) {
              const excess = Math.max(0, f.kcal - (budget - used));
              return share(f) * scale - f.plan - (excess / (p.dailyKcal / 3)) ** 2;
            }
            const pick = available.reduce((a,b) => priority(b) > priority(a) ? b : a);
            pick.plan++;
            used += pick.kcal;
          }
          break;
        }
        for (const f of spare) {
          f.plan = Math.floor(share(f) * scale);
          used += f.have * f.kcal;
        }
        available = available.filter(f => !spare.includes(f));
      }
      return used;
    }
    const ready = allocate(true, p.noCookDays * p.dailyKcal);
    allocate(false, p.d * p.dailyKcal - ready);
    return next;
  }

  function pounds(f) {
    const match = f.size.trim().match(/^(\d+(?:\.\d+)?)\s*(oz|lb|lbs|g|kg|qt)$/i);
    if (!match || Number(match[1]) === 0) return null;
    const unit = match[2].toLowerCase();
    if (unit === "qt" && f.key !== "oil") return null;
    return Number(match[1]) * {oz: 1/16, lb: 1, lbs: 1, g: 1/453.59237, kg: 1000/453.59237, qt: 872/453.59237}[unit];
  }

  function metricWeight(lb) {
    const kg = lb * 0.45359237;
    return kg < 1 ? Math.round(kg * 1000) + " g" : Number(kg.toFixed(2)) + " kg";
  }

  function pack(f, metric, quantity = 1) {
    const lb = pounds(f);
    let size = f.size;
    if (metric && lb !== null && /(?:lb|lbs|oz|qt)$/i.test(size)) {
      size = /qt$/i.test(size) ? (parseFloat(size) * 0.946).toFixed(2) + " L" : metricWeight(lb);
    }
    return [size, quantity === 1 ? f.unit : units[f.unit]].filter(Boolean).join(" ");
  }

  const starters = "Other starter foods";
  function groupName(item) {
    if (!item.fixed && !stock(item)) return starters;
    return templates.get(item.key)?.group || "Other foods";
  }

  function groups(items) {
    const result = new Map(catalog.map(f => [f.group, []]));
    result.set("Other foods", []);
    result.set(starters, []);
    for (const item of items) result.get(groupName(item)).push(item);
    return result;
  }

  function shoppingQuantity(f, metric) {
    const n = buy(f);
    const packages = n + (f.size ? " × " : " ") + pack(f, metric, n);
    const lb = pounds(f);
    if (n === 1 || lb === null || /qt$/i.test(f.size)) return packages;
    const total = n * lb;
    const weight = metric || /g$/i.test(f.size) ? metricWeight(total) :
      total < 1 ? Number((total * 16).toFixed(2)) + " oz" : Number(total.toFixed(2)) + " lb";
    return weight + " (" + packages + ")";
  }

  function shoppingList(p, metric) {
    const lines = [];
    for (const [group, members] of groups(p.groceries.filter(buy))) {
      if (!members.length) continue;
      if (lines.length) lines.push("");
      lines.push(group);
      for (const f of members) {
        lines.push("☐ " + f.name + " — " + shoppingQuantity(f, metric));
      }
    }
    return lines.join("\n");
  }

  function progress(items) {
    const planned = items.filter(f => f.plan);
    return {count: planned.length, stocked: planned.filter(f => !buy(f)).length};
  }

  function plan(opts) {
    const p = window.StormlampSupplies.computeHouseholdPlan(opts);
    const goal = [p.d, p.noCookDays, p.dailyKcal].join("/");
    const pantry = opts.pantry;
    const groceries = pantry ? pantry.rows : suggest(fresh(), p);
    const proposal = pantry && pantry.goal !== goal ? suggest(groceries, p) : null;
    const totals = {hand: 0, full: 0, coldHand: 0, coldFull: 0, missing: 0, ...progress(groceries)};
    let weight = 0;
    for (const f of groceries) {
      if (!stock(f)) continue;
      const lb = pounds(f);
      weight = lb === null || weight === null ? null : weight + stock(f) * lb;
      if (f.kcal === null) {
        totals.missing++;
        continue;
      }
      totals.hand += f.have * f.kcal;
      totals.full += stock(f) * f.kcal;
      if (f.ready) {
        totals.coldHand += f.have * f.kcal;
        totals.coldFull += stock(f) * f.kcal;
      }
    }
    const round = window.StormlampSupplies.roundHalfUp;
    return {...p, groceries, totals, goal, proposal,
      totalFoodLb: weight === null ? null : round(weight, 1),
      totalFoodKg: weight === null ? null : round(weight / window.StormlampSupplies.LB_PER_KG, 1)};
  }

  function coverage(kcal, daily) {
    const n = Math.floor(kcal / daily);
    return kcal > 0 && !n ? "<1 day" : days(n);
  }

  function shortfall(p) {
    const gap = p.d - Math.floor(p.totals.full / p.dailyKcal);
    const coldGap = p.noCookDays - Math.floor(p.totals.coldFull / p.dailyKcal);
    const short = [];
    if (gap > 0) short.push(days(gap) + " short overall");
    if (coldGap > 0) short.push(days(coldGap) + " short without cooking");
    return short.join(" · ");
  }

  function missing(p) {
    const n = p.totals.missing;
    return n ? "Day counts exclude " + n + (n === 1 ? " food" : " foods") + " with missing calories." : "";
  }

  function text(p, metric) {
    const t = p.totals;
    const show = kcal => coverage(kcal, p.dailyKcal);
    const lines = [
      "Goal: " + days(p.d) + ", including " + days(p.noCookDays) + " without cooking.",
      "On hand: " + show(t.hand) + " (" + show(t.coldHand) + " without cooking).",
      "Fully stocked: " + show(t.full) + " (" + show(t.coldFull) + " without cooking).",
      shortfall(p), missing(p)
    ].filter(Boolean);
    for (const f of p.groceries) {
      if (!stock(f)) continue;
      const label = f.name + " (" + pack(f, metric) + (f.ready ? ", ready to eat" : "") + ")";
      lines.push("  " + (buy(f) ? "[ ] " : "[x] ") + label + " — Plan " + f.plan +
        " · Have " + f.have + " · Buy " + buy(f) + (f.kcal === null ? " · Calories missing" : ""));
    }
    return lines;
  }

  return {catalog, templates, units, maxCount, count, stock, buy, days, restore, pack, groupName, groups,
    progress, plan, coverage, shortfall, missing, text, shoppingList};
})();
