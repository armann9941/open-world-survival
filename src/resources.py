from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ResourceDefinition:
    id: str
    display_name: str
    description: str
    icon: str
    category: str
    rarity: str
    stack_limit: int = 99
    weight: float = 0.0
    consumable: bool = False
    effects: dict[str, float] | None = None
    equipment_slot: str | None = None
    bonuses: dict[str, float] | None = None
    buffs: dict[str, dict[str, float]] | None = None


@dataclass(frozen=True)
class DropRule:
    resource_id: str
    minimum: int
    maximum: int
    chance: float = 1.0


@dataclass(frozen=True)
class GatherableDefinition:
    display_name: str
    health: int
    required_tools: tuple[str, ...]
    gather_seconds: float
    drops: tuple[DropRule, ...]
    interaction_range: float = 68.0
    regeneration_seconds: float = 0.0


@dataclass(frozen=True)
class ToolDefinition:
    id: str
    display_name: str
    icon: str
    durability: int
    gathering_speed: float
    resource_effectiveness: float
    harvest_power: int


def _load_items() -> tuple[dict[str, ResourceDefinition], dict[str, dict]]:
    path = Path(__file__).resolve().parent.parent / "data" / "items.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError(f"Invalid item database: {path}")

    items: dict[str, ResourceDefinition] = {}
    records: dict[str, dict] = {}
    for record in data["items"]:
        if not isinstance(record, dict):
            raise ValueError(f"Invalid item record in {path}")
        item_id = record.get("id")
        if not isinstance(item_id, str) or item_id in items:
            raise ValueError(f"Invalid or duplicate item ID: {item_id}")
        effects = record.get("effects", {})
        bonuses = record.get("bonuses", {})
        buffs = record.get("buffs", {})
        if (
            not isinstance(effects, dict)
            or not isinstance(bonuses, dict)
            or not isinstance(buffs, dict)
        ):
            raise ValueError(f"Invalid item effects or bonuses: {item_id}")
        max_stack = record.get("max_stack")
        if isinstance(max_stack, bool) or not isinstance(max_stack, int) or max_stack < 1:
            raise ValueError(f"Invalid stack limit for item: {item_id}")
        if any(
            not isinstance(key, str)
            or isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for mapping in (effects, bonuses)
            for key, value in mapping.items()
        ):
            raise ValueError(f"Invalid item effect or bonus value: {item_id}")
        for buff_id, buff in buffs.items():
            if (
                not isinstance(buff_id, str)
                or not isinstance(buff, dict)
                or any(
                    key not in ("seconds", "multiplier")
                    or isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or value <= 0
                    for key, value in buff.items()
                )
                or set(buff) != {"seconds", "multiplier"}
            ):
                raise ValueError(f"Invalid item buff: {item_id}")
        items[item_id] = ResourceDefinition(
            item_id,
            record["display_name"],
            record["description"],
            record["icon"],
            record["category"],
            record["rarity"],
            max_stack,
            float(record.get("weight", 0.0)),
            bool(record.get("consumable", False)),
            effects,
            record.get("equipment_slot"),
            bonuses,
            buffs,
        )
        records[item_id] = record
    return items, records


ITEMS, _ITEM_RECORDS = _load_items()
RESOURCES = {
    item_id: item for item_id, item in ITEMS.items()
    if item.category in ("basic", "advanced")
}


def _drops(*rules: DropRule) -> tuple[DropRule, ...]:
    return tuple(rules)


GATHERABLES: dict[str, GatherableDefinition] = {
    "tree": GatherableDefinition(
        "Tree", 4, ("wooden_axe", "stone_axe", "iron_axe"), 1.15,
        _drops(DropRule("wood", 2, 3), DropRule("branch", 1, 2, 0.32)),
        regeneration_seconds=1800,
    ),
    "pine": GatherableDefinition(
        "Pine Tree", 4, ("wooden_axe", "stone_axe", "iron_axe"), 1.15,
        _drops(DropRule("wood", 2, 3), DropRule("branch", 1, 2, 0.32)),
        regeneration_seconds=1800,
    ),
    "willow": GatherableDefinition(
        "Willow Tree", 4, ("wooden_axe", "stone_axe", "iron_axe"), 1.15,
        _drops(DropRule("wood", 2, 3), DropRule("branch", 1, 2, 0.32)),
        regeneration_seconds=1800,
    ),
    "cactus": GatherableDefinition(
        "Cactus", 3, ("wooden_axe", "stone_axe", "iron_axe"), 1.0,
        _drops(DropRule("fiber", 1, 2), DropRule("water", 1, 1, 0.25)),
        regeneration_seconds=900,
    ),
    "rock": GatherableDefinition(
        "Rock", 3, ("pickaxe", "stone_pickaxe", "iron_pickaxe"), 1.0,
        _drops(DropRule("stone", 1, 2)),
    ),
    "deposit_stone": GatherableDefinition(
        "Stone Deposit", 4, ("pickaxe", "stone_pickaxe", "iron_pickaxe"), 1.05,
        _drops(DropRule("stone", 2, 3)),
    ),
    "bush": GatherableDefinition(
        "Bush", 2, ("basic_harvesting_tool",), 0.8,
        _drops(DropRule("fiber", 1, 2)), regeneration_seconds=300,
    ),
    "berry_plant": GatherableDefinition(
        "Berry Plant", 2, ("basic_harvesting_tool",), 0.75,
        _drops(DropRule("berries", 2, 3), DropRule("fiber", 1, 1, 0.18)),
        regeneration_seconds=180,
    ),
    "mushroom_patch": GatherableDefinition(
        "Mushroom Patch", 2, ("basic_harvesting_tool",), 0.75,
        _drops(DropRule("mushrooms", 1, 2)),
        regeneration_seconds=150,
    ),
    "deposit_iron": GatherableDefinition(
        "Iron Deposit", 5, ("stone_pickaxe", "pickaxe", "iron_pickaxe"), 1.45,
        _drops(DropRule("iron_ore", 1, 2)),
    ),
    "deposit_copper": GatherableDefinition(
        "Copper Deposit", 4, ("stone_pickaxe", "pickaxe", "iron_pickaxe"), 1.3,
        _drops(DropRule("copper", 1, 2)),
    ),
    "deposit_coal": GatherableDefinition(
        "Coal Deposit", 4, ("stone_pickaxe", "pickaxe", "iron_pickaxe"), 1.2,
        _drops(DropRule("coal", 1, 2)),
    ),
    "deposit_crystal": GatherableDefinition(
        "Crystal Deposit", 5, ("stone_pickaxe", "pickaxe", "iron_pickaxe"), 1.6,
        _drops(DropRule("rare_crystal", 1, 1)),
    ),
    "water_source": GatherableDefinition(
        "Fresh Water", 1, (), 0.65,
        _drops(DropRule("water", 1, 1), DropRule("fish", 1, 1, 0.08)),
        interaction_range=50.0, regeneration_seconds=4,
    ),
}


TOOLS: dict[str, ToolDefinition] = {
    item_id: ToolDefinition(
        item_id,
        item.display_name,
        item.icon,
        int(_ITEM_RECORDS[item_id]["tool"]["durability"]),
        float(_ITEM_RECORDS[item_id]["tool"]["gathering_speed"]),
        float(_ITEM_RECORDS[item_id]["tool"]["resource_effectiveness"]),
        int(_ITEM_RECORDS[item_id]["tool"]["harvest_power"]),
    )
    for item_id, item in ITEMS.items()
    if _ITEM_RECORDS[item_id].get("tool") is not None
}

TOOL_ORDER = (
    "wooden_axe",
    "stone_axe",
    "pickaxe",
    "stone_pickaxe",
    "basic_harvesting_tool",
)
