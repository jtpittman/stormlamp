"""Whole-package suggestions shared by the supply planner and its offline page."""

from __future__ import annotations

from dataclasses import dataclass
from math import floor


# An editable starting mix, not a nutrition prescription. Interpolate from two
# weeks ready to eat to 68 days in the 180-day example, then keep the same slope.
def suggested_no_cook_days(days: int) -> int:
    return days if days <= 14 else 14 + ((days - 14) * 54 + 83) // 166


@dataclass(frozen=True)
class Package:
    key: str
    name: str
    size: str
    unit: str
    kcal: int
    ready: bool
    group: str
    share: int  # relative number of packages within the ready or cooking group
    fdc: int  # representative USDA FoodData Central SR Legacy record

    @property
    def lb(self) -> float:
        number, unit = self.size.split()
        if unit == "qt":  # Canola oil, four 218 g cups per quart.
            return float(number) * 872 / 453.59237
        return float(number) / (16 if unit == "oz" else 1)


# Approximate kcal per package, rounded from kcal per 100 g of the example food.
# Cans use the edible portion, not the weight of the can. Estimates assume
# 258 g drained pinto beans, 180 g chicken, 113 g tuna, peaches with juice,
# and 265 g drained mixed vegetables. The package label takes precedence.
# https://fdc.nal.usda.gov/download-datasets/ (SR Legacy, April 2018)
GRAINS = "Grains & pasta"
PROTEIN = "Beans, meat & fish"
PRODUCE = "Fruit & vegetables"
SNACKS = "Crackers & snacks"
PANTRY = "Pantry basics"

PACKAGES = (
    Package("rice", "White rice", "20 lb", "bag", 33100, False, GRAINS, 6, 168877),
    Package("oats", "Rolled oats", "42 oz", "tub", 4500, False, GRAINS, 8, 173904),
    Package("pasta", "Pasta", "1 lb", "box", 1680, False, GRAINS, 25, 169736),
    Package("beans", "Canned beans", "15 oz", "can", 300, True, PROTEIN, 48, 173797),
    Package("dry_beans", "Dry beans", "4 lb", "bag", 6190, False, PROTEIN, 12, 173734),
    Package("lentils", "Dry lentils", "4 lb", "bag", 6390, False, PROTEIN, 10, 172420),
    Package("meat", "Canned meat", "12.5 oz", "can", 300, True, PROTEIN, 48, 171099),
    Package("fish", "Canned fish", "5 oz", "can", 100, True, PROTEIN, 36, 173709),
    Package("fruit", "Canned fruit", "15 oz", "can", 190, True, PRODUCE, 48, 169930),
    Package("vegetables", "Canned vegetables", "15 oz", "can", 130, True, PRODUCE, 36, 170065),
    Package("dried", "Dried fruit", "20 oz", "bag", 1700, True, PRODUCE, 12, 168165),
    Package("crackers", "Crackers", "13.7 oz", "box", 1620, True, SNACKS, 18, 172746),
    Package("granola", "Granola", "28 oz", "bag", 3270, True, SNACKS, 16, 172975),
    Package("nuts", "Mixed nuts", "2 lb", "jar", 5390, True, SNACKS, 12, 168599),
    Package("butter", "Peanut butter", "40 oz", "jar", 6780, True, PANTRY, 8, 174266),
    Package("oil", "Cooking oil", "1 qt", "bottle", 7710, False, PANTRY, 9, 172336),
    Package("meals", "Canned meals", "15 oz", "can", 420, True, PROTEIN, 0, 173330),
)


def starter_packages(days: int, daily: int, no_cook: int) -> dict[str, int]:
    """Round package counts, crediting any extra ready-to-eat calories to the total."""
    counts: dict[str, int] = {}

    def allocate(ready: bool, target: int) -> int:
        # Largest remainders first. When a large bag would overshoot the
        # remaining calories, favor a smaller package. Mirrored in groceries.js.
        items = [p for p in PACKAGES if p.ready == ready and p.share]
        scale = max(0, target) / sum(p.share * p.kcal for p in items)
        for p in items:
            counts[p.key] = floor(p.share * scale)
        energy = sum(p.kcal * counts[p.key] for p in items)

        def priority(p: Package) -> float:
            excess = max(0, p.kcal - (target - energy))
            return p.share * scale - counts[p.key] - (excess / (daily / 3)) ** 2

        while energy < target:
            picked = max(items, key=priority)
            counts[picked.key] += 1
            energy += picked.kcal
        return energy

    ready_kcal = allocate(True, daily * no_cook)
    allocate(False, daily * days - ready_kcal)
    return counts
