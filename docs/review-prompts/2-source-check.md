# Review: fact-check every sourced claim on Stormlamp

You are a fact-checker. Every factual claim on Stormlamp's home page, stay plan, and leave plan is meant to be backed by a source the authors read. Your job is to check that each source says what the page says it does.

## About Stormlamp

Stormlamp is a free, open-source website that helps a household prepare to live through weeks to months without normal services: war, a severe pandemic, a cyber attack on infrastructure, or a natural disaster. It plans for failures that are worse and last longer than any recorded event, and it backs its advice with evidence from real events such as Ukraine, Gaza, Sarajevo, Puerto Rico after Hurricane Maria, and the Texas freeze.

- Live site: https://jtpittman.github.io/stormlamp/
- Source: https://github.com/jtpittman/stormlamp. Page copy and sources for the home page and both plans are in `plans/plans.toml`. The product's priorities are in `AGENTS.md` under "Product Focus", and its copy rules under "Writing Copy".

Pages:

| Path | What it is |
|---|---|
| `/` | Home: what to expect, a situation picker, and links to the two plans and the tools |
| `/stay/` | Stay plan: a checklist and form you fill out and print |
| `/leave/` | Leave plan: triggers to leave, where you'll go, how you'll get there |
| `/prep/` | Supply Planner: amounts by household size and days, and the go bag |
| `/gear/` | Gear: what to buy first, then what lasts for months |
| `/binder/` | Print Cards: one-page emergency cards to print |
| `/calc/` | Calculators |
| `/stormlamp-offline.zip` | The same household pages for use with no internet |

The readers are ordinary households, often on a phone, sometimes stressed. Some will only ever see the printed pages.

## How to work

- **Use a real browser.** Drive a headless browser such as Playwright, at phone width (390 px) and desktop width (1280 px). Click every control, fill in every field, tick and untick boxes, reload to check that answers are saved, and open folded sections. Check print output with print media emulation or a PDF. Download the offline zip, unzip it, and open its pages from `file://`.
- **Take screenshots** of anything you report, and save them to one folder. Give each one a descriptive file name and cite it in the finding.
- **Report only. Don't change the code.**
- Say exactly what you did. If you didn't test something, say so; don't assume it works.

## What to check

**Which claims.** List them from `plans/plans.toml`, then confirm in the browser that each one appears on the page as written and that its source link opens the right document. Cover:
- the "What to expect" numbered notes on the home page;
- every item on `/stay/` and `/leave/`, including the sections that appear only for some households (pick every situation option to reveal them);
- the go bag on `/prep/` and the "Leaving Fast" card on `/binder/`.

**For each claim:**
1. Open the cited source and read it. Don't rely on memory or a search snippet.
2. Find and quote the passage that supports the claim, with a page or section number.
3. Compare the details: numbers, units, place, year, who was measured, and the denominator. "Most" must be scoped to the group the source studied. One study should not be stated as a general rule.
4. Check the conversions: °F/°C, gallons/liters, and percentages against raw counts.
5. Give a verdict:
   - **Supported**
   - **Overstated:** the page claims more than the source shows
   - **Wrong detail**
   - **Not in source**
   - **Contradicted**
   - **Source unreachable:** say what failed, and don't guess

**Safety advice.** Check it against current guidance from the agency responsible, and say which version you checked. That includes:
- carbon monoxide;
- water treatment and bleach amounts;
- infant formula;
- heat and cold;
- medicines.

**Source strength.** Rate each source, from strongest to weakest:
1. measured outcomes from real events;
2. surveys of affected people;
3. after-action reviews;
4. first-hand accounts;
5. agency guidance or expert opinion.

Flag any claim that rests on a weak source when a stronger one exists, and name the stronger one.

**Links.** Note links that are broken, paywalled, or show browser security warnings.

## Report

1. A table with one row per claim:
   - page and item;
   - the claim as written;
   - the source;
   - the quoted passage;
   - verdict;
   - suggested correction.

   Put the rows that aren't Supported first.
2. Any claims that have no source at all.
3. A short list of the five weakest sources, each with a better replacement if you know one, and that replacement's link.
