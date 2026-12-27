from __future__ import annotations

import json
import math
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from src.bosses import BossSystem
from src.combat import ARMOR, WEAPONS
from src.environment import WeatherSystem
from src.resources import ITEMS, TOOLS


@dataclass
class GameSave:
    seed: int
    inventory: dict[str, int] = field(default_factory=dict)
    tool_durability: dict[str, int] = field(default_factory=dict)
    node_states: dict[str, dict[str, int | float | None]] = field(default_factory=dict)
    selected_tool: str = "basic_harvesting_tool"
    inventory_slots: list[dict[str, str | int] | None] | None = None
    equipment: dict[str, str | None] = field(default_factory=dict)
    ground_drops: list[dict[str, str | float | int]] = field(default_factory=list)
    craft_job: dict[str, str | float] | None = None
    player_stats: dict[str, float] = field(default_factory=dict)
    survival_state: dict[str, object] = field(default_factory=dict)
    campfires: list[dict[str, float]] = field(default_factory=list)
    container_water: int = 0
    structures: list[dict[str, object]] = field(default_factory=list)
    wildlife_state: dict[str, object] = field(default_factory=dict)
    combat_state: dict[str, object] = field(default_factory=dict)
    boss_state: dict[str, object] = field(default_factory=dict)
    player_position: tuple[float, float] | None = None
    explored_cells: list[list[int]] = field(default_factory=list)


def default_save_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / "Wilderland" / "world.json"


def load_game_save(path: Path) -> GameSave | None:
    backup = path.with_suffix(path.suffix + ".bak")
    if not path.exists():
        return _load_recovery_backup(backup, path) if backup.exists() else None
    try:
        return _load_game_save_file(path)
    except (OSError, ValueError, json.JSONDecodeError):
        if not backup.exists():
            raise
        return _load_recovery_backup(backup, path)


def _load_recovery_backup(backup: Path, primary: Path) -> GameSave:
    try:
        return _load_game_save_file(backup)
    except (OSError, ValueError, json.JSONDecodeError) as backup_error:
        raise ValueError(
            f"Save recovery backup is invalid: {primary}"
        ) from backup_error


def _load_game_save_file(path: Path) -> GameSave:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid world save data: {path}")
    version = data.get("version")
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version not in (1, 2, 3, 4, 5, 6, 7, 8, 9)
    ):
        raise ValueError(f"Unsupported world save format: {path}")
    seed = data.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 0xFFFFFFFF:
        raise ValueError(f"Invalid world seed in save file: {path}")
    if version == 1:
        return GameSave(seed)

    inventory = data.get("inventory", {})
    tool_durability = data.get("tool_durability", {})
    node_states = data.get("node_states", {})
    selected_tool = data.get("selected_tool", "basic_harvesting_tool")
    if not isinstance(inventory, dict) or not isinstance(tool_durability, dict):
        raise ValueError(f"Invalid inventory or tool data in save file: {path}")
    if not isinstance(node_states, dict) or not isinstance(selected_tool, str):
        raise ValueError(f"Invalid resource state in save file: {path}")

    for resource_id, quantity in inventory.items():
        if (
            resource_id not in ITEMS
            or isinstance(quantity, bool)
            or not isinstance(quantity, int)
            or quantity < 0
        ):
            raise ValueError(f"Invalid saved inventory item: {resource_id}")
    for tool_id, durability in tool_durability.items():
        if (
            tool_id not in TOOLS
            or isinstance(durability, bool)
            or not isinstance(durability, int)
            or not 0 <= durability <= TOOLS[tool_id].durability
        ):
            raise ValueError(f"Invalid saved tool durability: {tool_id}")
    if selected_tool not in TOOLS:
        raise ValueError(f"Invalid selected tool in save file: {path}")

    for node_id, node in node_states.items():
        if not isinstance(node_id, str) or not isinstance(node, dict):
            raise ValueError(f"Invalid saved resource node: {node_id}")
        health = node.get("health")
        harvest_count = node.get("harvest_count")
        regrow_at = node.get("regrow_at")
        if (
            isinstance(health, bool)
            or not isinstance(health, int)
            or health < 0
            or isinstance(harvest_count, bool)
            or not isinstance(harvest_count, int)
            or harvest_count < 0
            or (
                regrow_at is not None
                and (
                    isinstance(regrow_at, bool)
                    or not isinstance(regrow_at, (int, float))
                    or not math.isfinite(regrow_at)
                    or regrow_at < 0
                )
            )
        ):
            raise ValueError(f"Invalid saved resource node state: {node_id}")

    slots = data.get("inventory_slots") if version >= 3 else None
    equipment = data.get("equipment", {})
    drops = data.get("ground_drops", [])
    craft_job = data.get("craft_job")
    player_stats = data.get("player_stats", {})
    survival_state = data.get("survival_state", {})
    campfires = data.get("campfires", [])
    container_water = data.get("container_water", 0)
    structures = data.get("structures", []) if version >= 5 else []
    wildlife_state = data.get("wildlife_state", {}) if version >= 6 else {}
    combat_state = data.get("combat_state", {}) if version >= 7 else {}
    boss_state = data.get("boss_state", {}) if version >= 7 else {}
    player_position_data = data.get("player_position")
    explored_cells = data.get("explored_cells", [])
    water_capacity = int(ITEMS["water_container"].bonuses.get("water_capacity", 0))
    if (
        not isinstance(equipment, dict)
        or not isinstance(drops, list)
        or not isinstance(player_stats, dict)
        or not isinstance(survival_state, dict)
        or not isinstance(campfires, list)
        or not isinstance(structures, list)
        or not isinstance(wildlife_state, dict)
        or not isinstance(combat_state, dict)
        or not isinstance(boss_state, dict)
        or not isinstance(explored_cells, list)
        or len(explored_cells) > 1_000_000
        or len(structures) > 10000
        or isinstance(container_water, bool)
        or not isinstance(container_water, int)
        or not 0 <= container_water <= water_capacity
    ):
        raise ValueError(f"Invalid game state in save file: {path}")
    player_position: tuple[float, float] | None = None
    if player_position_data is not None:
        if (
            not isinstance(player_position_data, list)
            or len(player_position_data) != 2
            or any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                for value in player_position_data
            )
            or any(abs(value) > 1_000_000_000 for value in player_position_data)
        ):
            raise ValueError(f"Invalid saved player position: {path}")
        player_position = (
            float(player_position_data[0]),
            float(player_position_data[1]),
        )
    seen_cells: set[tuple[int, int]] = set()
    for cell in explored_cells:
        if (
            not isinstance(cell, list)
            or len(cell) != 2
            or any(
                isinstance(value, bool) or not isinstance(value, int)
                for value in cell
            )
            or any(abs(value) > 10_000_000 for value in cell)
            or tuple(cell) in seen_cells
        ):
            raise ValueError(f"Invalid saved exploration cell: {path}")
        seen_cells.add((cell[0], cell[1]))
    structure_ids: set[str] = set()
    for structure in structures:
        if not isinstance(structure, dict):
            raise ValueError(f"Invalid saved structure: {path}")
        instance_id = structure.get("id")
        structure_type = structure.get("type")
        rotation = structure.get("rotation", 0)
        if (
            not isinstance(instance_id, str)
            or instance_id in structure_ids
            or not isinstance(structure_type, str)
            or any(
                isinstance(structure.get(coordinate), bool)
                or not isinstance(structure.get(coordinate), (int, float))
                or not math.isfinite(structure[coordinate])
                for coordinate in ("x", "y")
            )
            or isinstance(rotation, bool)
            or not isinstance(rotation, int)
            or not 0 <= rotation <= 3
        ):
            raise ValueError(f"Invalid saved structure: {path}")
        structure_ids.add(instance_id)
    if slots is not None:
        if not isinstance(slots, list) or len(slots) > 36:
            raise ValueError(f"Invalid saved inventory slots: {path}")
        for saved_slot in slots:
            if saved_slot is None:
                continue
            if (
                not isinstance(saved_slot, dict)
                or saved_slot.get("item_id") not in ITEMS
                or isinstance(saved_slot.get("quantity"), bool)
                or not isinstance(saved_slot.get("quantity"), int)
                or not 1 <= saved_slot["quantity"] <= ITEMS[saved_slot["item_id"]].stack_limit
            ):
                raise ValueError(f"Invalid saved inventory slot: {path}")
    for slot, item_id in equipment.items():
        if slot not in ("main_hand", "off_hand", "head", "body", "backpack") or (
            item_id is not None
            and (item_id not in ITEMS or ITEMS[item_id].equipment_slot != slot)
        ):
            raise ValueError(f"Invalid saved equipment: {path}")
    for drop in drops:
        if (
            not isinstance(drop, dict)
            or drop.get("item_id") not in ITEMS
            or isinstance(drop.get("quantity"), bool)
            or not isinstance(drop.get("quantity"), int)
            or drop["quantity"] < 1
            or any(
                isinstance(drop.get(coordinate), bool)
                or not isinstance(drop.get(coordinate), (int, float))
                or not math.isfinite(drop[coordinate])
                for coordinate in ("x", "y")
            )
        ):
            raise ValueError(f"Invalid saved ground item: {path}")
    for stat, value in player_stats.items():
        if (
            stat not in ("health", "hunger", "thirst", "stamina", "temperature_c")
            or isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"Invalid saved player stat: {stat}")
        minimum = -100 if stat == "temperature_c" else 0
        maximum = 120 if stat == "stamina" else 100
        if not minimum <= value <= maximum:
            raise ValueError(f"Invalid saved player stat: {stat}")
    if craft_job is not None and (
        not isinstance(craft_job, dict)
        or not isinstance(craft_job.get("recipe_id"), str)
        or isinstance(craft_job.get("elapsed"), bool)
        or not isinstance(craft_job.get("elapsed"), (int, float))
        or not math.isfinite(craft_job["elapsed"])
        or craft_job["elapsed"] < 0
    ):
        raise ValueError(f"Invalid saved crafting job: {path}")
    if survival_state:
        if (
            not isinstance(survival_state.get("day", 1), int)
            or isinstance(survival_state.get("day", 1), bool)
            or survival_state.get("day", 1) < 1
            or isinstance(survival_state.get("time_hours", 8), bool)
            or not isinstance(survival_state.get("time_hours", 8), (int, float))
            or not math.isfinite(survival_state.get("time_hours", 8))
            or not 0 <= survival_state.get("time_hours", 8) < 24
            or isinstance(survival_state.get("temperature_c", 20), bool)
            or not isinstance(survival_state.get("temperature_c", 20), (int, float))
            or not math.isfinite(survival_state.get("temperature_c", 20))
            or not -100 <= survival_state.get("temperature_c", 20) <= 100
            or not isinstance(survival_state.get("dead", False), bool)
            or not isinstance(survival_state.get("buffs", {}), dict)
        ):
            raise ValueError(f"Invalid saved survival state: {path}")
        weather_state = survival_state.get("weather")
        if weather_state is not None:
            WeatherSystem.validate_state(weather_state)
        for buff_name, buff in survival_state.get("buffs", {}).items():
            if (
                not isinstance(buff_name, str)
                or not isinstance(buff, dict)
                or set(buff) != {"remaining", "multiplier"}
                or any(
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    for value in buff.values()
                )
                or buff["remaining"] < 0
                or buff["multiplier"] <= 0
            ):
                raise ValueError(f"Invalid saved survival buff: {buff_name}")
        stamina = survival_state.get("stamina", 100)
        respawn_remaining = survival_state.get("respawn_remaining", 0)
        if (
            isinstance(stamina, bool)
            or not isinstance(stamina, (int, float))
            or not math.isfinite(stamina)
            or not 0 <= stamina <= 120
            or isinstance(respawn_remaining, bool)
            or not isinstance(respawn_remaining, (int, float))
            or not math.isfinite(respawn_remaining)
            or respawn_remaining < 0
        ):
            raise ValueError(f"Invalid saved survival state: {path}")
    weapon_durability = combat_state.get("weapon_durability", {})
    armor_durability = combat_state.get("armor_durability", {})
    attack_count = combat_state.get("attack_count", 0)
    if (
        not isinstance(weapon_durability, dict)
        or not isinstance(armor_durability, dict)
        or isinstance(attack_count, bool)
        or not isinstance(attack_count, int)
        or attack_count < 0
    ):
        raise ValueError(f"Invalid combat state in save file: {path}")
    for item_id, durability in weapon_durability.items():
        if (
            item_id not in WEAPONS
            or item_id in TOOLS
            or isinstance(durability, bool)
            or not isinstance(durability, int)
            or not 0 <= durability <= WEAPONS[item_id].durability
        ):
            raise ValueError(f"Invalid saved weapon durability: {item_id}")
    for item_id, durability in armor_durability.items():
        if (
            item_id not in ARMOR
            or isinstance(durability, bool)
            or not isinstance(durability, int)
            or not 0 <= durability <= ARMOR[item_id].durability
        ):
            raise ValueError(f"Invalid saved armor durability: {item_id}")
    if boss_state:
        BossSystem(None, boss_state, seed)
    for campfire in campfires:
        if (
            not isinstance(campfire, dict)
            or any(
                isinstance(campfire.get(coordinate), bool)
                or not isinstance(campfire.get(coordinate), (int, float))
                or not math.isfinite(campfire[coordinate])
                for coordinate in ("x", "y")
            )
        ):
            raise ValueError(f"Invalid saved campfire: {path}")

    return GameSave(
        seed,
        inventory,
        tool_durability,
        node_states,
        selected_tool,
        slots,
        equipment,
        drops,
        craft_job,
        player_stats,
        survival_state,
        campfires,
        container_water,
        structures,
        wildlife_state,
        combat_state,
        boss_state,
        player_position,
        explored_cells,
    )


def load_world_seed(path: Path) -> int | None:
    game_save = load_game_save(path)
    return None if game_save is None else game_save.seed


def save_game_state(path: Path, game_save: GameSave) -> None:
    if (
        isinstance(game_save.seed, bool)
        or not isinstance(game_save.seed, int)
        or not 0 <= game_save.seed <= 0xFFFFFFFF
    ):
        raise ValueError("World seed must be an integer from 0 through 4294967295")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    backup_path = path.with_suffix(path.suffix + ".bak")
    backup_temporary_path = backup_path.with_suffix(backup_path.suffix + ".tmp")
    data = {
        "version": 9,
        "seed": game_save.seed,
        "inventory": game_save.inventory,
        "tool_durability": game_save.tool_durability,
        "node_states": game_save.node_states,
        "selected_tool": game_save.selected_tool,
        "inventory_slots": game_save.inventory_slots,
        "equipment": game_save.equipment,
        "ground_drops": game_save.ground_drops,
        "craft_job": game_save.craft_job,
        "player_stats": game_save.player_stats,
        "survival_state": game_save.survival_state,
        "campfires": game_save.campfires,
        "container_water": game_save.container_water,
        "structures": game_save.structures,
        "wildlife_state": game_save.wildlife_state,
        "combat_state": game_save.combat_state,
        "boss_state": game_save.boss_state,
        "player_position": (
            list(game_save.player_position)
            if game_save.player_position is not None
            else None
        ),
        "explored_cells": game_save.explored_cells,
    }
    try:
        with temporary_path.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(data, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        if path.exists():
            try:
                _load_game_save_file(path)
            except (OSError, ValueError, json.JSONDecodeError):
                pass
            else:
                shutil.copy2(path, backup_temporary_path)
                backup_temporary_path.replace(backup_path)
        temporary_path.replace(path)
    finally:
        for leftover in (temporary_path, backup_temporary_path):
            if leftover.exists():
                leftover.unlink()


def save_world_seed(path: Path, seed: int) -> None:
    save_game_state(path, GameSave(seed))
