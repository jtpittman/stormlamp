# Household planning tools

## Revisit how much the Stay and Leave plans ask households to fill in

Open question from the December 6, 2026 product review: would shorter plans help more households finish them? Review both forms and consider where a single prompt is enough. For example, “Decide when you’ll leave and how you’ll get there” might serve a household without asking it to write down a driver and pickup point.

Change 3 of the [general review](reviews/2026-12-06-general/README.md) is approved for fields we keep. If a household has entered an answer, show that section when it reopens or prints the plan. Whether to keep the ride fields is still open.

Avoid “performative prep.” For each field, ask what the household can reasonably know today and how writing it down will help someone act during a disruption. Drop the proposed refill-location field (change 11). A water pickup point may be announced only after service fails. Keep the guidance a household can use ahead of time, such as working out how much water it can carry and getting the supplies to treat it.

## Ride fields after the December 11 browser check

Keep the fields for now. A fresh Leave plan hides them until the household picks “No car.” After a household records a pickup location, changing to “Car and somewhere to go” keeps the answer visible on screen and on paper. [The browser test](../tests/test_household_browser.py) covers this change and reopening the page.

The walkthrough checked whether answers survive. It didn’t measure whether households finish the form. To decide whether to shorten it, compare the current fields with a single ride prompt in a usability test. Ask another household member to use the printed plan to identify the driver, pickup point, and backup. Record the number of completed plans and how often the reader can find those answers.

Use the [household print test](household-print-test.md) to record a baseline with the current forms.
