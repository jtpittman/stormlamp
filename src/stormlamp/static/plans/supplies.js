// The planner and the Stay example use the same water totals and rounding.
window.StormlampSupplies = (function () {
  "use strict";
  const GAL_TO_L = 3.785411784;
  const LB_PER_GAL = 8.34;
  const LB_PER_KG = 2.20462;
  const DOG_LB = { small: 15, medium: 45, large: 80 };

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

  return {computeHouseholdPlan, roundHalfUp, fmtNum, GAL_TO_L, LB_PER_KG, DOG_LB};
})();
