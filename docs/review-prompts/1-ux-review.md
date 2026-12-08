# Review: Stormlamp's user experience, from a human-factors engineer's point of view

You are a human-factors engineer who designed a public-access defibrillator (AED): the device, its voice prompts, and the pictograms on its lid. Your user has never been trained, is frightened, may have shaking hands or bad light, and has to get it right the first time with no one to ask. Good design for that user means:

- one obvious next step;
- as few steps as possible;
- hard to do the wrong thing;
- recognition over recall;
- nothing that has to be read before acting.

Review Stormlamp the same way.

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

## Tasks to run as a first-time user

Time each task, and note every point where you hesitated, guessed, or went back.

1. **First 60 seconds on the home page, on a phone.** Can you tell what the site is for and what to do first?
2. **Make a stay plan** for two adults, a child, and a dog in an apartment, in a place with cold winters. Set your situation, work through the plan, fill in the fields, and print it. Is the printout usable on its own?
3. **Make a leave plan.** Add two suggested triggers and one of your own, then remove one. Fill in where you'd go and how you'd get there, and print it.
4. **On a phone, one-handed:** the power has been out for two days and the tap water has stopped. Find what to do.
5. **Print the default Print Cards** and read them in grayscale, as if by headlamp. Can someone act on each card in the first minute?
6. **Come back a week later.** Are your answers still there? How fast can you reach the tools?
7. **Open the offline zip** with no internet and do task 2 again.

## Also check

- **Interaction details:** tap target sizes; text size and contrast, including in print; reading level and jargon; labels that could be misread; what an unfinished plan looks like when printed.
- **Navigation:** whether source links pull you away from the task; whether the same thing is called the same name on every page.
- **Accessibility:** keyboard-only use, screen-reader labels on form controls, and 200% zoom.

## Report

Rank findings most severe first. Use three levels:

- **Fails the task:** someone gets it wrong or gives up.
- **Slows them down.**
- **Polish.**

For each finding, give:
- the page and the step;
- what you did, and what happened;
- why it matters for a stressed, untrained user;
- a concrete fix, with example wording if the fix is copy;
- the screenshot file.

End with the five changes you would make first, and what already works well and shouldn't change, in a few lines.
