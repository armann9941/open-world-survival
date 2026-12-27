from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from src.inventory import Inventory
from src.resources import ITEMS


@dataclass(frozen=True)
class Recipe:
    recipe_id: str
    name: str
    category: str
    ingredients: dict[str, int]
    output: dict[str, int]
    craft_seconds: float
    station: str | None = None


def load_recipes() -> dict[str, Recipe]:
    path = Path(__file__).resolve().parent.parent / "data" / "recipes.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("recipes"), list):
        raise ValueError(f"Invalid recipe database: {path}")
    recipes: dict[str, Recipe] = {}
    for record in data["recipes"]:
        if not isinstance(record, dict):
            raise ValueError(f"Invalid recipe record in {path}")
        recipe_id = record.get("id")
        ingredients = record.get("ingredients")
        output = record.get("output")
        craft_seconds = record.get("craft_seconds")
        station = record.get("station")
        if (
            not isinstance(recipe_id, str)
            or recipe_id in recipes
            or not isinstance(ingredients, dict)
            or not isinstance(output, dict)
            or not isinstance(craft_seconds, (int, float))
            or isinstance(craft_seconds, bool)
            or not math.isfinite(craft_seconds)
            or craft_seconds <= 0
            or (station is not None and (not isinstance(station, str) or not station))
        ):
            raise ValueError(f"Invalid recipe: {recipe_id}")
        for item_map in (ingredients, output):
            if not item_map:
                raise ValueError(f"Recipe needs items: {recipe_id}")
            for item_id, quantity in item_map.items():
                if (
                    item_id not in ITEMS
                    or isinstance(quantity, bool)
                    or not isinstance(quantity, int)
                    or quantity < 1
                ):
                    raise ValueError(f"Invalid item amount in recipe: {recipe_id}")
        recipes[recipe_id] = Recipe(
            recipe_id,
            str(record["name"]),
            str(record["category"]),
            dict(ingredients),
            dict(output),
            float(craft_seconds),
            station,
        )
    return recipes


RECIPES = load_recipes()
CRAFTING_CATEGORIES = tuple(dict.fromkeys(recipe.category for recipe in RECIPES.values()))


class CraftingSystem:
    def __init__(self, saved_job: dict[str, str | float] | None = None) -> None:
        self.job: Recipe | None = None
        self.elapsed = 0.0
        self.message = "Choose a recipe"
        if saved_job is not None:
            recipe_id = saved_job.get("recipe_id")
            elapsed = saved_job.get("elapsed")
            if (
                not isinstance(recipe_id, str)
                or recipe_id not in RECIPES
                or isinstance(elapsed, bool)
                or not isinstance(elapsed, (int, float))
                or not math.isfinite(elapsed)
                or not 0 <= elapsed <= RECIPES[recipe_id].craft_seconds
            ):
                raise ValueError("Invalid saved crafting job")
            self.job = RECIPES[recipe_id]
            self.elapsed = float(elapsed)
            self.message = f"Crafting {self.job.name}"

    @property
    def progress(self) -> float:
        if self.job is None:
            return 0.0
        return min(1.0, self.elapsed / self.job.craft_seconds)

    def start(
        self,
        recipe_id: str,
        inventory: Inventory,
        available_stations: set[str] | None = None,
    ) -> tuple[bool, str]:
        if self.job is not None:
            return False, "Finish the current craft first"
        recipe = RECIPES.get(recipe_id)
        if recipe is None:
            return False, "Unknown recipe"
        if recipe.station is not None and recipe.station not in (available_stations or set()):
            return False, f"Requires a nearby {recipe.station}"
        available = inventory.items
        missing = [
            f"{quantity - available.get(item_id, 0)} {ITEMS[item_id].display_name}"
            for item_id, quantity in recipe.ingredients.items()
            if available.get(item_id, 0) < quantity
        ]
        if missing:
            return False, "Missing " + ", ".join(missing)

        trial = Inventory(inventory.to_slots(), inventory.capacity)
        if not trial.remove_many(recipe.ingredients) or not trial.can_add(recipe.output):
            return False, "Inventory full"
        if not inventory.remove_many(recipe.ingredients):
            return False, "Materials changed; try again"
        self.job = recipe
        self.elapsed = 0.0
        self.message = f"Crafting {recipe.name}"
        return True, self.message

    def update(self, dt: float, inventory: Inventory) -> bool:
        if self.job is None:
            return False
        self.elapsed = min(self.job.craft_seconds, self.elapsed + max(0.0, dt))
        if self.elapsed < self.job.craft_seconds:
            return False
        if not inventory.add_many(self.job.output):
            self.message = "Craft complete - inventory full"
            return False
        self.message = f"Crafted {self.job.name}"
        self.job = None
        self.elapsed = 0.0
        return True

    def to_dict(self) -> dict[str, str | float] | None:
        if self.job is None:
            return None
        return {"recipe_id": self.job.recipe_id, "elapsed": self.elapsed}
