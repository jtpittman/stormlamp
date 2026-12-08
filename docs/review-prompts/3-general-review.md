# Review: fresh eyes on Stormlamp

You are a senior product engineer seeing Stormlamp for the first time. Review it end to end: what's broken, what's confusing, and what's missing.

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

## What to cover

- **Function:**
  - every link and button on every page;
  - forms and saving:
    - reload the page;
    - clear storage;
    - use a private window;
    - open two tabs at once;
  - the situation picker carrying over from the home page to both plans;
  - printing;
  - the offline zip from `file://`;
  - script errors in the console.
- **Layout:** check at 320, 390, 768, 1280, and 1920 px. Look for sideways scrolling, overlapping or clipped text, and jumps in layout.
- **Consistency:** does the same advice agree across pages? Compare the go bag on `/prep/`, the leave plan, and the "Leaving Fast" print card. Compare the water and medicine amounts on the stay plan with those in the Supply Planner.
- **Copy:** read the pages against the "Writing Copy" rules in `AGENTS.md`. Flag:
  - anything that reads as machine-written;
  - hedging or reassurance;
  - British spelling;
  - claims without a source.
- **Priorities:** `AGENTS.md` "Product Focus" puts staying alive first, staying informed second, and comfort last. Does each page's order follow that? What would a household preparing for months still be missing?
- **Basics:**
  - page weight and load time on a slow connection;
  - accessibility (keyboard use, labels, contrast);
  - anything that leaks to third parties.

## Report

Rank findings most severe first:
- **Broken**
- **Wrong or misleading**
- **Confusing**
- **Polish**

For each finding, give:
- the page;
- the steps to reproduce;
- what happened, and what you expected;
- a suggested fix;
- the screenshot file.

End with the five changes you would make first, and what already works well, in a few lines.
