"""Rebuild the printable household reference with the dev version of ReportLab.

Run from the checkout with uv run --extra dev python scripts/build_household_guide.py.
Review each page, links, and extracted text before updating the manifest digest.
"""

from hashlib import sha256
from pathlib import Path

from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

FDA_DISASTER = (
    "FDA · Safe Drug Use After a Natural Disaster",
    "https://www.fda.gov/drugs/emergency-preparedness-drugs/safe-drug-use-after-natural-disaster",
)
MEDICARE = (
    "Medicare · Getting Care & Drugs in a Disaster or Emergency, May 2026",
    "https://www.medicare.gov/publications/11377-getting-care-and-drugs-in-a-disaster-or-emergency.pdf",
)

# One decision per page. Keep exceptions and conditions in the same searchable passage.
PAGES = [
    (
        "When your pharmacy closes",
        "Call an open pharmacy before you run out. Tell the pharmacist when your next dose "
        "is due and how much medicine you have left.",
        [
            (
                "Ask for an emergency refill",
                "Give the medicine name, strength, directions, prescription number, and the phone "
                "numbers for your usual pharmacy and prescriber. Bring your labeled container "
                "or a photo of the label. Ask if the pharmacist can transfer the prescription "
                "or provide an emergency supply under local rules.",
            ),
            (
                "If you need a new prescription",
                "Contact your prescriber or the clinician covering for them. Give them the name "
                "and number of the open pharmacy. If missing a dose could put you in immediate "
                "danger and you cannot get help in time, seek emergency care.",
            ),
            (
                "Check coverage",
                "Ask your drug plan to locate an open pharmacy and check early refill coverage. "
                "Rules vary by location, medicine, and disaster declaration. For U.S. Medicare "
                "drug coverage, see the Medicare disaster guide, pages 1 and 2.",
            ),
        ],
        ["Backup pharmacy and phone", "Prescriber and after-hours phone"],
        [
            (
                "CDC · Prepare Your Health, Prescriptions",
                "https://www.cdc.gov/prepare-your-health/take-action/prescriptions.html",
            ),
            FDA_DISASTER,
            MEDICARE,
        ],
    ),
    (
        "Medicine touched by floodwater",
        "Never use medicine that is wet or looks different. Seek urgent help if you need "
        "it to stay alive and cannot get a replacement in time.",
        [
            (
                "Check the container",
                "Floodwater can contaminate pills and liquid medicines even in bottles with "
                "a screw cap, snap lid, or dropper. Set exposed medicines apart from dry supplies.",
            ),
            (
                "Replace exposed medicine",
                "Discard medicine exposed to unsafe water. The FDA describes one narrow exception. "
                "If you need it for a life-threatening condition and have no replacement available, "
                "you may use it only if the medicine is dry and appears unchanged. Replace it "
                "as soon as possible. Never use wet or altered medicine.",
            ),
            (
                "Call the pharmacist",
                "Give the name and strength on the label, how the medicine was exposed, "
                "and when the next dose is due. Ask for replacement supplies. Store the new "
                "packages in a watertight container above the flood level.",
            ),
        ],
        ["Pharmacy and phone", "Replacement pickup location"],
        [FDA_DISASTER],
    ),
    (
        "Insulin when the power goes out",
        "Check the label on your exact product. Never use frozen insulin. Keep it "
        "away from direct heat, sunlight, and direct contact with ice.",
        [
            (
                "Record the exposure",
                "Write down when refrigeration stopped, when you opened the product, and the "
                "highest and lowest temperatures you know. Ask your pharmacist or the manufacturer "
                "about storage limits for that brand, container, and strength.",
            ),
            (
                "Two examples for pens already in use",
                "Lantus SoloStar stays at room temperature below 86°F (30°C). Discard it after "
                "28 days of use. Tresiba FlexTouch can be refrigerated or kept at room temperature "
                "up to 86°F (30°C). Discard it after 56 days of use. Follow any earlier discard "
                "date on your label. These examples do not apply to other products or pumps.",
            ),
            (
                "If the insulin got too warm",
                "Heat can reduce its effect. Get urgent advice and replacement insulin. The FDA "
                "says you may need to use heat-exposed insulin in an emergency until you can "
                "replace it. Monitor blood sugar closely. Do not switch products or change doses "
                "on your own.",
            ),
        ],
        ["Product and opening date", "Label limits and discard date"],
        [
            (
                "FDA · Insulin storage during emergencies",
                "https://www.fda.gov/drugs/emergency-preparedness-drugs/"
                "information-regarding-insulin-storage-and-switching-between-products-emergency",
            ),
            (
                "Sanofi · Lantus prescribing information, section 16",
                "https://products.sanofi.us/lantus/lantus.pdf",
            ),
            (
                "Novo Nordisk · Tresiba prescribing information, section 16",
                "https://www.novo-pi.com/tresiba.pdf",
            ),
        ],
    ),
    (
        "If your dialysis center closes",
        "Call your dialysis team now. Ask where and when to get your next treatment. "
        "If you cannot reach them, call your backup center or kidney doctor.",
        [
            (
                "Arrange another center and a ride",
                "Tell the center when you last had dialysis, when you are due, where you are, "
                "and how to reach you. Confirm the location and time before leaving. "
                "If you need help with transportation, tell emergency staff or the shelter manager.",
            ),
            (
                "Take your treatment records",
                "Bring a copy of your dialysis orders, current medicine list, allergies, "
                "clinic contacts, and insurance details. If treatment is delayed, ask your "
                "kidney team for your emergency food and fluid plan. Seek emergency care "
                "for trouble breathing or other urgent symptoms.",
            ),
            (
                "If you still need a center in the U.S.",
                "Call Kidney Community Emergency Response at 1-866-901-3773. With Original "
                "Medicare, your ESRD Network can help locate treatment. With Medicare "
                "Advantage, call your plan. See the Medicare disaster guide, page 3.",
            ),
        ],
        ["Usual center and phone", "Backup center, phone, and ride"],
        [
            ("CDC · Dialysis during an emergency", "https://www.cdc.gov/kidney-disease/caring/"),
            (
                "National Kidney Foundation · Emergency planning",
                "https://www.kidney.org/kidney-topics/planning-emergencies-guide-people-kidney-disease",
            ),
            MEDICARE,
        ],
    ),
    (
        "Power for home medical devices",
        "If you cannot keep oxygen flowing, have trouble breathing, or face immediate "
        "danger from equipment failure, call emergency services now.",
        [
            (
                "Plan for a stopped oxygen concentrator",
                "Have your supplier show you how to switch to your prescribed backup oxygen. "
                "Ask how long it lasts at your prescribed flow. Use that backup if the power "
                "fails. Do not change the flow setting on your own.",
            ),
            (
                "Test backup power before an outage",
                "Ask the supplier which batteries or other power sources work with your "
                "specific CPAP, ventilator, or other device. Check how long the backup lasts "
                "at your actual settings. Use the FDA home device worksheets on pages 8, 9, and 11.",
            ),
            (
                "Choose a place with power",
                "Confirm that the location can support your equipment. Arrange a ride and "
                "leave while you still have enough oxygen or battery power for the trip "
                "and delays. Take your device, instructions, cables, and supplies.",
            ),
        ],
        ["Supplier and after-hours phone", "Backup location and ride"],
        [
            ("FDA · Home Use Devices and Power Outages", "https://www.fda.gov/media/80782/download"),
            (
                "Banner Health · Outage planning for oxygen and medical equipment",
                "https://www.bannerhealth.com/healthcareblog/advise-me/"
                "how-to-prepare-for-a-power-outage-if-you-rely-on-oxygen-or-medical-equipment",
            ),
        ],
    ),
    (
        "Respiratory illness at home",
        "If you are sick with a respiratory infection, stay home and apart from others "
        "in your household as much as you can. Get emergency help for trouble breathing or chest pain.",
        [
            (
                "Reduce shared air",
                "Use a separate room if you can. When it is safe outdoors, open windows or "
                "use an exhaust fan that vents outside. A portable HEPA air cleaner can "
                "reduce airborne particles when power is available.",
            ),
            (
                "When you share space",
                "Keep your distance and wear a well-fitting mask. Cover coughs and sneezes. "
                "Wash your hands often. Take extra care around people at higher risk of severe illness.",
            ),
            (
                "When to resume activities",
                "CDC community guidance calls for at least 24 hours of both improving symptoms "
                "overall and no fever without fever medicine. Then take extra precautions "
                "around others for five days. Stay apart again if fever returns or you feel worse. "
                "Follow disease-specific instructions from your health department.",
            ),
        ],
        ["Where we can stay apart", "Clinic and phone"],
        [
            (
                "CDC · Precautions when sick",
                "https://www.cdc.gov/respiratory-viruses/prevention/precautions-when-sick.html",
            ),
            ("CDC · Cleaner air", "https://www.cdc.gov/respiratory-viruses/prevention/air-quality.html"),
            ("CDC · Prevention", "https://www.cdc.gov/respiratory-viruses/prevention/index.html"),
        ],
    ),
    (
        "Cuts during flood cleanup",
        "Get medical help right away for a dirty puncture, an embedded object, or signs "
        "of infection. Tell the clinician about any exposure to floodwater.",
        [
            (
                "Check for infection",
                "Seek immediate care for spreading redness, swelling, drainage, fever, or "
                "increasing pain. An open wound exposed to coastal floodwater can pick up "
                "bacteria that cause serious infections.",
            ),
            (
                "Protect small cuts",
                "Wash with soap and clean water. Cover a clean wound with a waterproof bandage. "
                "Keep it out of floodwater. Avoid cleanup in standing water while the wound is open.",
            ),
            (
                "Ask about tetanus today",
                "For punctures or wounds exposed to soil, feces, or saliva, have a clinician "
                "check your vaccination history and wound type. Bring your vaccine record if "
                "available. Tell them if you are unsure when you last had a tetanus shot or "
                "whether you completed the first series.",
            ),
        ],
        ["Clinic and phone", "Where we keep vaccine records"],
        [
            (
                "CDC · Floodwater safety",
                "https://www.cdc.gov/floods/safety/floodwater-after-a-disaster-or-emergency-safety.html",
            ),
            (
                "CDC · Wound management to prevent tetanus",
                "https://www.cdc.gov/tetanus/hcp/clinical-guidance/index.html",
            ),
        ],
    ),
]


HAZARDS = [
    (
        "Water across the road",
        "Turn around. Never drive or walk through floodwater. Even a shallow, fast "
        "current can sweep you away.",
        [
            (
                "Take a different route",
                "Obey road closures. A car or truck can stall or wash away. Don't send someone "
                "ahead on foot to test the depth. Use the evacuation routes local officials say are open.",
            ),
            (
                "Check local warnings",
                "Listen to local radio for road closures, evacuation orders, and shelter locations. "
                "Leave when told. An offline map can help you find another road, but it can't "
                "tell you whether the road is passable today.",
            ),
            (
                "Before flood season",
                "Practice getting to shelter by more than one route. Pick someone outside the "
                "area to call if you get separated. Give everyone their number on paper.",
            ),
        ],
        ["Alternate route to shelter", "Out-of-area contact and phone"],
        [
            (
                "CDC · Floodwater safety",
                "https://www.cdc.gov/floods/safety/floodwater-after-a-disaster-or-emergency-safety.html",
            ),
            ("CDC · Preparing for floods", "https://www.cdc.gov/floods/safety/index.html"),
        ],
    ),
    (
        "An earthquake indoors",
        "Drop to your hands and knees. Cover your head and neck under a sturdy desk or "
        "table. Hold on until the shaking stops.",
        [
            (
                "Stay inside while the building shakes",
                "Move only a few steps to cover. Stay away from windows and things that can fall. "
                "Don't run outside or stand in a doorway. If the table moves, move with it.",
            ),
            (
                "If you can't reach a table",
                "Get low by an inside wall away from glass. Shield your head and neck with your "
                "arms. If you're in bed, stay there and use your pillow to protect your head.",
            ),
            (
                "If you can't get down",
                "Sit down or stay seated. Lock the wheels on a wheelchair. Bend forward if you can "
                "and cover your head and neck. Keep protecting yourself until the shaking stops.",
            ),
        ],
        ["Cover in our main room", "Cover in our bedroom"],
        [
            (
                "CDC · During an earthquake",
                "https://www.cdc.gov/earthquakes/safety/stay-safe-during-an-earthquake.html",
            )
        ],
    ),
    (
        "A tornado warning at home",
        "Take shelter immediately. Use a storm shelter or basement. If you have "
        "neither, go to a small interior room on the lowest floor of a sturdy building.",
        [
            (
                "Put walls between you and the wind",
                "Pick a room without windows, such as a central closet, hall, or bathroom. "
                "Avoid places directly below heavy appliances or furniture that could "
                "fall through the floor.",
            ),
            (
                "Protect your head",
                "Get under a heavy table or workbench if you can. Cover your head with your arms. "
                "Use a blanket or mattress for extra protection if it's within reach.",
            ),
            (
                "If you live in a mobile home",
                "Leave for a nearby sturdy building. Tie-downs can't protect a mobile home from "
                "tornado winds. Pick a shelter ahead of time and practice getting there.",
            ),
        ],
        ["Our shelter", "How we'll get there"],
        [
            (
                "CDC · During a tornado",
                "https://www.cdc.gov/tornadoes/safety/stay-safe-during-a-tornado-safety.html",
            ),
            ("CDC · Preparing for a tornado", "https://www.cdc.gov/tornadoes/safety/index.html"),
        ],
    ),
    (
        "Frozen water pipes",
        "A trickle from a faucet in freezing weather can mean ice in a pipe. Never use "
        "a torch, open flame, or fuel heater to thaw it.",
        [
            (
                "Before pipes freeze",
                "Insulate exposed pipes. Close the garage door and open sink cabinets to let warm "
                "air reach the pipes. Move cleaners out of children's reach. In extreme cold, let "
                "cold water drip from the faucet on an exposed line if your utility allows it.",
            ),
            (
                "If the flow slows to a trickle",
                "Keep the faucet open. If the pipe is accessible and intact, wrap it with towels "
                "soaked in hot water. Start near the faucet. Never use electrical appliances in "
                "standing water. Check other faucets too.",
            ),
            (
                "When to call a plumber",
                "If there's no flow, you can't reach or thaw the pipe, or you see a leak, call a "
                "licensed plumber. Know where the main water shutoff is. If a pipe bursts, shut "
                "off the water if you can reach the valve safely.",
            ),
        ],
        ["Main water shutoff", "Plumber or building manager"],
        [
            (
                "American Red Cross · Frozen pipes",
                "https://www.redcross.org/get-help/how-to-prepare-for-emergencies/types-of-emergencies/winter-storm/frozen-pipes.html",
            ),
            (
                "Michigan State Police · Preventing frozen pipes",
                "https://www.michigan.gov/miready/be-informed/winter-prep/preventing-frozen-pipes",
            ),
        ],
    ),
]


FIRST_AID_GUIDELINES = "https://cpr.heart.org/en/resuscitation-science/2024-first-aid-guidelines"

FIRST_AID = [
    (
        "When someone is pinned or crushed",
        "Call 911 or your local emergency number. Ask for an ambulance and rescue "
        "help. Give your location. If phones are down, send someone for help.",
        [
            (
                "Stay safe",
                "Stay out of damaged buildings. Avoid fallen power lines and unstable debris. "
                "Never get under a load that could shift or fall. If you can't help safely, "
                "stay clear and tell rescuers where the person is.",
            ),
            (
                "Remove the weight as soon as it's safe for everyone",
                "If you can safely lift the weight off, do it now, even after hours of entrapment. "
                "Don't delay release to put on a tourniquet. Use a tourniquet only for actual "
                "or expected life-threatening bleeding from an arm or leg.",
            ),
            (
                "Give first aid as soon as you can safely reach the person",
                "Press firmly on bleeding wounds. If the person is unresponsive and isn't "
                "breathing normally or is only gasping, start CPR and use an AED if available. "
                "Keep them warm and check breathing often. A crush injury can damage the heart "
                "and kidneys. They need hospital care right away, even if they feel fine after release.",
            ),
        ],
        ["Time trapped under weight", "Time weight came off"],
        [
            (
                "ANZCOR · Guideline 9.1.7, First Aid Management of Crush Injury",
                "https://www.anzcor.org/assets/generated-anzcor-guideline-pdfs/"
                "guideline-9-1-7-first-aid-management-of-crush-injury-260.pdf?v=1790669234",
            ),
            (
                "CDC · Stay Safe After an Earthquake",
                "https://www.cdc.gov/earthquakes/safety/stay-safe-after-an-earthquake.html",
            ),
            (
                "American Red Cross · First Aid Steps",
                "https://www.redcross.org/take-a-class/first-aid/performing-first-aid/first-aid-steps",
            ),
        ],
    ),
    (
        "Open chest wound",
        "Call 911 or your local emergency number immediately. A hole through the chest "
        "wall can be life-threatening. You may hear air sucking through the wound.",
        [
            (
                "Leave the wound open to the air",
                "You can leave the wound uncovered. If you cover it, use clean, dry gauze or "
                "cloth that lets air pass through. A vented chest seal designed for this injury "
                "is another option.",
            ),
            (
                "Avoid an airtight seal",
                "An airtight (occlusive) covering can trap air inside the chest. The pressure "
                "can build up and make it harder to breathe.",
            ),
            (
                "Watch for changes in breathing",
                "If breathing gets worse after you cover the wound, loosen or remove the "
                "covering right away. Tell emergency responders what changed.",
            ),
        ],
        ["Time of injury", "Changes in breathing"],
        [
            (
                "American Heart Association and American Red Cross · "
                "2024 First Aid Guidelines, section 9.2",
                FIRST_AID_GUIDELINES,
            ),
        ],
    ),
    (
        "Snakebite in the U.S. or Canada",
        "If the snake could be venomous, call 911 now. Don't wait for symptoms. "
        "Don't drive yourself. These steps apply to snakes native to the U.S. and Canada.",
        [
            (
                "Get away from the snake",
                "Don't handle the snake or try to catch it. Tell the dispatcher where you are "
                "and when the bite happened.",
            ),
            (
                "Keep the bitten arm or leg still",
                "Rest and limit movement without delaying emergency care. Remove rings, watches, "
                "and tight items before swelling starts.",
            ),
            (
                "Don't tie off the limb or try to remove venom",
                "Don't use a tourniquet or a tight pressure bandage. Don't cut the wound, "
                "suck out venom, or use a suction device. Don't apply ice or electric shock.",
            ),
        ],
        ["Time of bite", "Where the bite happened"],
        [
            (
                "American Heart Association and American Red Cross · "
                "2024 First Aid Guidelines, section 7.4",
                FIRST_AID_GUIDELINES,
            ),
            (
                "CDC / NIOSH · Venomous Snakes at Work",
                "https://www.cdc.gov/niosh/outdoor-workers/about/venomous-snakes.html",
            ),
        ],
    ),
]


def build(path: Path, name: str, pages: list) -> None:
    """Produce a deterministic PDF with one reading column and no remote dependencies."""
    pdf = Canvas(str(path), pagesize=(612, 792), invariant=1, pageCompression=1)
    pdf.setTitle(name)
    pdf.setAuthor("Stormlamp")
    ink, accent = "#172f39", "#07594e"

    def line(y: float, text: str, size: int, *, bold: bool = False, color: str = ink) -> None:
        font = "Helvetica-Bold" if bold else "Helvetica"
        if pdf.stringWidth(text, font, size) > 516:
            raise ValueError(f"Line exceeds printable area: {text}")
        pdf.setFillColor(color)
        pdf.setFont(font, size)
        pdf.drawString(48, y, text)

    for n, (title, lead, sections, blanks, refs) in enumerate(pages, 1):
        line(
            744,
            f"STORMLAMP     /     {name.upper()}                                      "
            f"DEC 2026      ·      {n} OF {len(pages)}",
            11,
            bold=True,
            color=accent,
        )
        pdf.setStrokeColor(accent)
        pdf.line(48, 732, 564, 732)
        line(691, title, 27, bold=True)
        y = 656
        for text in simpleSplit(lead, "Helvetica-Bold", 15, 510):
            line(y, text, 15, bold=True, color=accent)
            y -= 20
        for heading, body in sections:
            y -= 16
            line(y, heading, 15, bold=True)
            for text in simpleSplit(body, "Helvetica", 13, 510):
                y -= 17
                line(y, text, 13)
            y -= 11
        if y < 215:
            raise ValueError(f"Page {n} overlaps notes")
        for i, prompt in enumerate(blanks):
            y = 192 - 39 * i
            line(y, prompt, 12, bold=True)
            pdf.line(263, y - 2, 564, y - 2)
        line(106, "Sources checked December 17, 2026", 10, bold=True)
        for i, (label, url) in enumerate(refs):
            y = 89 - 15 * i
            line(y, label, 10, color=accent)
            pdf.linkURL(url, (48, y - 2, 48 + pdf.stringWidth(label, "Helvetica", 10), y + 10))
        pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    for filename, name, pages in (
        ("household-health", "Household health", PAGES),
        ("household-hazards", "Home hazards", HAZARDS),
        ("household-first-aid", "First aid", FIRST_AID),
    ):
        output = Path(f"binder/{filename}.pdf")
        build(output, name, pages)
        print(sha256(output.read_bytes()).hexdigest(), output)
