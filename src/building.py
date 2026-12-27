from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import pygame

from settings import TILE_SIZE
from src.biomes import BIOMES
from src.camera import Camera
from src.inventory import Inventory
from src.resources import ITEMS
from src.world import World


@dataclass(frozen=True)
class StructureDefinition:
    structure_id: str
    name: str
    item_id: str
    category: str
    footprint: tuple[int, int]
    layer: str
    max_health: int
    blocks_movement: bool
    collider: str
    shelter_role: str | None
    interaction: str
    cost: dict[str, int]
    repair_cost: dict[str, int]
    salvage: dict[str, int]
    station: str | None
    fuelled: bool
    storage_capacity: int
    collector_capacity: int
    collector_period_seconds: float


def _load_structure_data():
    path = Path(__file__).resolve().parent.parent / "data" / "structures.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("grid_size") != TILE_SIZE:
        raise ValueError(f"Invalid structure grid size: {path}")
    interaction_range = data.get("interaction_range")
    maximum_fuel = data.get("maximum_fuel_seconds")
    fuel_items = data.get("fuel_items")
    records = data.get("structures")
    if (
        isinstance(interaction_range, bool)
        or not isinstance(interaction_range, (int, float))
        or not math.isfinite(interaction_range)
        or interaction_range <= 0
        or isinstance(maximum_fuel, bool)
        or not isinstance(maximum_fuel, (int, float))
        or not math.isfinite(maximum_fuel)
        or maximum_fuel <= 0
        or not isinstance(fuel_items, dict)
        or not isinstance(records, list)
    ):
        raise ValueError(f"Invalid structure configuration: {path}")
    parsed_fuel: dict[str, float] = {}
    for item_id, seconds in fuel_items.items():
        if (
            item_id not in ITEMS
            or isinstance(seconds, bool)
            or not isinstance(seconds, (int, float))
            or not math.isfinite(seconds)
            or seconds <= 0
        ):
            raise ValueError(f"Invalid structure fuel item: {item_id}")
        parsed_fuel[item_id] = float(seconds)

    definitions: dict[str, StructureDefinition] = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("Invalid structure definition")
        structure_id = record.get("id")
        footprint = record.get("footprint")
        costs = record.get("cost")
        repair_cost = record.get("repair_cost")
        salvage = record.get("salvage")
        max_health = record.get("max_health")
        storage_capacity = record.get("storage_capacity", 0)
        collector_capacity = record.get("collector_capacity", 0)
        collector_period = record.get("collector_period_seconds", 0)
        station = record.get("station")
        shelter_role = record.get("shelter_role")
        interaction = record.get("interaction")
        collider = record.get("collider")
        item_id = record.get("item_id")
        if (
            not isinstance(structure_id, str)
            or not structure_id
            or structure_id in definitions
            or not isinstance(item_id, str)
            or item_id not in ITEMS
            or not isinstance(record.get("name"), str)
            or not isinstance(record.get("category"), str)
            or not isinstance(footprint, list)
            or len(footprint) != 2
            or any(
                isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= 8
                for size in footprint
            )
            or record.get("layer") not in ("ground", "wall", "roof", "utility")
            or isinstance(max_health, bool)
            or not isinstance(max_health, int)
            or max_health <= 0
            or not isinstance(record.get("blocks_movement"), bool)
            or collider not in ("full", "small", "none")
            or shelter_role not in (None, "floor", "roof", "wall")
            or interaction not in (
                "none", "campfire", "storage", "door", "collector", "bed", "station"
            )
            or not isinstance(record.get("fuelled", False), bool)
            or (station is not None and (not isinstance(station, str) or not station))
            or not isinstance(storage_capacity, int)
            or isinstance(storage_capacity, bool)
            or storage_capacity < 0
            or not isinstance(collector_capacity, int)
            or isinstance(collector_capacity, bool)
            or collector_capacity < 0
            or isinstance(collector_period, bool)
            or not isinstance(collector_period, (int, float))
            or not math.isfinite(collector_period)
            or collector_period < 0
        ):
            raise ValueError(f"Invalid structure definition: {structure_id}")
        if (
            interaction == "storage" and storage_capacity < 1
            or interaction == "collector"
            and (collector_capacity < 1 or collector_period <= 0)
            or record.get("fuelled", False) and interaction != "campfire"
            or record.get("fuelled", False) and not parsed_fuel
            or interaction == "station" and station is None
            or interaction == "campfire" and (station is None or not record.get("fuelled", False))
            or (shelter_role == "wall" and record.get("layer") != "wall")
        ):
            raise ValueError(f"Incomplete structure functionality: {structure_id}")

        def item_counts(values: object, allow_empty: bool) -> dict[str, int]:
            if not isinstance(values, dict) or (not allow_empty and not values):
                raise ValueError(f"Invalid structure material list: {structure_id}")
            result: dict[str, int] = {}
            for item_id, quantity in values.items():
                if (
                    item_id not in ITEMS
                    or isinstance(quantity, bool)
                    or not isinstance(quantity, int)
                    or quantity < 1
                ):
                    raise ValueError(f"Invalid structure material: {structure_id}")
                result[item_id] = quantity
            return result

        definitions[structure_id] = StructureDefinition(
            structure_id=structure_id,
            name=record["name"],
            item_id=item_id,
            category=record["category"],
            footprint=(footprint[0], footprint[1]),
            layer=record["layer"],
            max_health=max_health,
            blocks_movement=record["blocks_movement"],
            collider=collider,
            shelter_role=shelter_role,
            interaction=interaction,
            cost=item_counts(costs, allow_empty=False),
            repair_cost=item_counts(repair_cost, allow_empty=False),
            salvage=item_counts(salvage, allow_empty=True),
            station=station,
            fuelled=record.get("fuelled", False),
            storage_capacity=storage_capacity,
            collector_capacity=collector_capacity,
            collector_period_seconds=float(collector_period),
        )
    if not definitions:
        raise ValueError(f"No structures configured: {path}")
    return (
        definitions,
        tuple(dict.fromkeys(item.category for item in definitions.values())),
        float(interaction_range),
        parsed_fuel,
        float(maximum_fuel),
    )


STRUCTURES, BUILDING_CATEGORIES, INTERACTION_RANGE, FUEL_ITEMS, MAX_FUEL_SECONDS = (
    _load_structure_data()
)


class BuildingSystem:
    """Grid placement, structure simulation, storage, shelter, and damage."""

    def __init__(
        self,
        world: World,
        saved_structures: list[dict[str, object]] | None = None,
        legacy_campfires: list[dict[str, float]] | None = None,
    ) -> None:
        self.world = world
        self.structures: list[dict[str, object]] = []
        self._by_id: dict[str, dict[str, object]] = {}
        self._storage: dict[str, Inventory] = {}
        self._cell_index: dict[tuple[int, int], list[str]] = {}
        self._fuelled_ids: set[str] = set()
        self._collector_ids: set[str] = set()
        self._next_id = 1
        for saved in saved_structures or []:
            self._load_structure(saved)
        if not self.structures:
            for fire in legacy_campfires or []:
                self._add_legacy_campfire(fire)
        self._rebuild_index()

    @staticmethod
    def snap(value: float) -> int:
        cell = math.floor(value / TILE_SIZE)
        return cell * TILE_SIZE + TILE_SIZE // 2

    @staticmethod
    def _finite(value: object) -> bool:
        return (
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value)
        )

    def definition(self, structure_id: str) -> StructureDefinition:
        try:
            return STRUCTURES[structure_id]
        except KeyError as error:
            raise ValueError(f"Unknown structure: {structure_id}") from error

    def structure(self, instance_id: str) -> dict[str, object] | None:
        return self._by_id.get(instance_id)

    def structures_near(
        self,
        x: float,
        y: float,
        radius: float = INTERACTION_RANGE,
        interactive_only: bool = False,
    ) -> list[dict[str, object]]:
        if radius < 0 or not math.isfinite(radius):
            raise ValueError("Structure search radius must be finite and nonnegative")
        left = math.floor((x - radius) / TILE_SIZE)
        right = math.floor((x + radius) / TILE_SIZE)
        top = math.floor((y - radius) / TILE_SIZE)
        bottom = math.floor((y + radius) / TILE_SIZE)
        ids: set[str] = set()
        for cell_y in range(top, bottom + 1):
            for cell_x in range(left, right + 1):
                ids.update(self._cell_index.get((cell_x, cell_y), ()))
        candidates = []
        for instance_id in ids:
            state = self._by_id[instance_id]
            definition = self.definition(str(state["type"]))
            if interactive_only and definition.interaction == "none":
                continue
            center_x, center_y = self._center(state)
            if math.hypot(center_x - x, center_y - y) <= radius:
                candidates.append((math.hypot(center_x - x, center_y - y), state))
        return [state for _distance, state in sorted(candidates, key=lambda item: item[0])]

    def nearest(
        self,
        x: float,
        y: float,
        radius: float = INTERACTION_RANGE,
        interactive_only: bool = False,
    ) -> dict[str, object] | None:
        found = self.structures_near(x, y, radius, interactive_only)
        return found[0] if found else None

    def world_rect(
        self,
        structure_id: str,
        x: float,
        y: float,
        rotation: int = 0,
    ) -> pygame.Rect:
        definition = self.definition(structure_id)
        width_tiles, height_tiles = definition.footprint
        if rotation % 2:
            width_tiles, height_tiles = height_tiles, width_tiles
        width, height = width_tiles * TILE_SIZE, height_tiles * TILE_SIZE
        anchor_x, anchor_y = self.snap(x), self.snap(y)
        return pygame.Rect(
            anchor_x - TILE_SIZE // 2,
            anchor_y - TILE_SIZE // 2,
            width,
            height,
        )

    def structure_rect(self, state: dict[str, object]) -> pygame.Rect:
        return self.world_rect(
            str(state["type"]),
            float(state["x"]),
            float(state["y"]),
            int(state["rotation"]),
        )

    def collider_for(self, state: dict[str, object]) -> pygame.Rect:
        definition = self.definition(str(state["type"]))
        if (
            not definition.blocks_movement
            or definition.collider == "none"
            or definition.interaction == "door" and state["door_open"]
        ):
            return pygame.Rect(0, 0, 0, 0)
        rect = self.structure_rect(state)
        if definition.collider == "small":
            width = min(24, rect.width)
            height = min(22, rect.height)
            return pygame.Rect(
                rect.centerx - width // 2,
                rect.centery - height // 2,
                width,
                height,
            )
        return rect

    def colliders_near(self, area: pygame.Rect) -> list[pygame.Rect]:
        colliders = self.world.colliders_near(area)
        nearby_ids = self._ids_in_rect(area)
        for instance_id in nearby_ids:
            collider = self.collider_for(self._by_id[instance_id])
            if collider.width and collider.colliderect(area):
                colliders.append(collider)
        return colliders

    def validate_placement(
        self,
        structure_id: str,
        x: float,
        y: float,
        rotation: int,
        inventory: Inventory,
        player_rect: pygame.Rect | None = None,
        player_position: tuple[float, float] | None = None,
    ) -> tuple[bool, str]:
        definition = self.definition(structure_id)
        if isinstance(rotation, bool) or not isinstance(rotation, int):
            return False, "Invalid rotation"
        rotation %= 4
        anchor_x, anchor_y = self.snap(x), self.snap(y)
        rect = self.world_rect(structure_id, anchor_x, anchor_y, rotation)
        if player_position is not None and math.hypot(
            rect.centerx - player_position[0], rect.centery - player_position[1]
        ) > TILE_SIZE * 6:
            return False, "Too far away"

        left = rect.left // TILE_SIZE
        top = rect.top // TILE_SIZE
        for cell_y in range(top, top + rect.height // TILE_SIZE):
            for cell_x in range(left, left + rect.width // TILE_SIZE):
                x_center = cell_x * TILE_SIZE + TILE_SIZE // 2
                y_center = cell_y * TILE_SIZE + TILE_SIZE // 2
                if self.world.terrain_at(x_center, y_center) == "water":
                    return False, "Cannot build on water"

        if any(rect.colliderect(obstacle) for obstacle in self.world.colliders_near(rect)):
            return False, "Blocked by terrain or an object"

        candidate = self._new_state(
            "preview", structure_id, anchor_x, anchor_y, rotation
        )
        candidate_collider = self.collider_for(candidate)
        for instance_id in self._ids_in_rect(rect):
            existing = self._by_id[instance_id]
            existing_rect = self.structure_rect(existing)
            existing_def = self.definition(str(existing["type"]))
            if definition.layer == existing_def.layer and rect.colliderect(existing_rect):
                return False, "Another structure occupies this layer"
            existing_collider = self.collider_for(existing)
            if (
                candidate_collider.width
                and existing_collider.width
                and candidate_collider.colliderect(existing_collider)
            ):
                return False, "Structures cannot overlap"
        if (
            player_rect is not None
            and candidate_collider.width
            and candidate_collider.colliderect(player_rect)
        ):
            return False, "Too close to the player"

        if not inventory.items.get(definition.item_id, 0) and any(
            inventory.items.get(item_id, 0) < quantity
            for item_id, quantity in definition.cost.items()
        ):
            missing = ", ".join(
                f"{quantity - inventory.items.get(item_id, 0)} {ITEMS[item_id].display_name}"
                for item_id, quantity in definition.cost.items()
                if inventory.items.get(item_id, 0) < quantity
            )
            return False, f"Missing {missing}"
        return True, "Ready to place"

    def place(
        self,
        structure_id: str,
        x: float,
        y: float,
        rotation: int,
        inventory: Inventory,
        player_rect: pygame.Rect | None = None,
        player_position: tuple[float, float] | None = None,
    ) -> tuple[bool, str, dict[str, object] | None]:
        valid, message = self.validate_placement(
            structure_id,
            x,
            y,
            rotation,
            inventory,
            player_rect,
            player_position,
        )
        if not valid:
            return False, message, None
        definition = self.definition(structure_id)
        trial = Inventory(inventory.to_slots(), inventory.capacity)
        if trial.items.get(definition.item_id, 0):
            trial.remove(definition.item_id, 1)
        elif not trial.remove_many(definition.cost):
            return False, "Materials changed; try again", None

        anchor_x, anchor_y = self.snap(x), self.snap(y)
        instance_id = f"structure:{self._next_id}"
        self._next_id += 1
        state = self._new_state(instance_id, structure_id, anchor_x, anchor_y, rotation % 4)
        inventory.slots = trial.slots
        self.structures.append(state)
        self._by_id[instance_id] = state
        if definition.interaction == "storage":
            self._storage[instance_id] = Inventory(capacity=definition.storage_capacity)
        self._index_structure(state)
        return True, f"Placed {definition.name}", state

    def toggle_fire(self, instance_id: str) -> tuple[bool, str]:
        state = self._by_id.get(instance_id)
        if state is None:
            return False, "That structure no longer exists"
        definition = self.definition(str(state["type"]))
        if not definition.fuelled:
            return False, "This structure does not use fuel"
        if state["lit"]:
            state["lit"] = False
            return True, f"Extinguished {definition.name}"
        if float(state["fuel_remaining"]) <= 0:
            return False, "Add wood or coal before lighting it"
        state["lit"] = True
        return True, f"Lit {definition.name}"

    def toggle_door(self, instance_id: str) -> tuple[bool, str]:
        state = self._by_id.get(instance_id)
        if state is None or self.definition(str(state["type"])).interaction != "door":
            return False, "No door nearby"
        state["door_open"] = not bool(state["door_open"])
        return True, "Door opened" if state["door_open"] else "Door closed"

    def add_fuel(
        self, instance_id: str, item_id: str, inventory: Inventory
    ) -> tuple[bool, str]:
        state = self._by_id.get(instance_id)
        if state is None or not self.definition(str(state["type"])).fuelled:
            return False, "No fuel-powered station nearby"
        seconds = FUEL_ITEMS.get(item_id)
        if seconds is None:
            return False, "Fuel with wood or coal"
        remaining = float(state["fuel_remaining"])
        if remaining + seconds > MAX_FUEL_SECONDS:
            return False, "The fuel supply is full"
        trial = Inventory(inventory.to_slots(), inventory.capacity)
        if not trial.remove(item_id, 1):
            return False, f"You need {ITEMS[item_id].display_name}"
        inventory.slots = trial.slots
        state["fuel_remaining"] = remaining + seconds
        return True, f"Added {ITEMS[item_id].display_name} fuel"

    def collect_water(
        self, instance_id: str, inventory: Inventory
    ) -> tuple[bool, str]:
        state = self._by_id.get(instance_id)
        if state is None or self.definition(str(state["type"])).interaction != "collector":
            return False, "No water collector nearby"
        if int(state["collector_water"]) <= 0:
            return False, "The collector has no water yet"
        if not inventory.add_many({"water": 1}):
            return False, "Inventory full"
        state["collector_water"] = int(state["collector_water"]) - 1
        return True, "Collected 1 water"

    def update(self, dt: float, weather_name: object) -> None:
        if not self._finite(dt) or dt < 0:
            raise ValueError("Building delta time must be finite and nonnegative")
        if isinstance(weather_name, str):
            name = weather_name.lower()
            rain_intensity = 1.0 if name in ("rain", "storm") else 0.0
            intensity = 1.0 if name in ("storm", "thunderstorm", "blizzard") else 0.0
        else:
            name = str(getattr(weather_name, "name", "")).lower()
            rain_intensity = float(getattr(weather_name, "rain_intensity", 0.0))
            intensity = float(getattr(weather_name, "intensity", 0.0))
        raining = rain_intensity > 0.05
        for instance_id in tuple(self._fuelled_ids):
            state = self._by_id[instance_id]
            if state["lit"]:
                exposed_storm = (
                    name in ("thunderstorm", "blizzard")
                    and intensity >= 0.7
                    and not self.is_sheltered(*self._center(state))
                )
                if exposed_storm:
                    state["lit"] = False
                else:
                    state["fuel_remaining"] = max(
                        0.0, float(state["fuel_remaining"]) - dt
                    )
                if state["fuel_remaining"] == 0:
                    state["lit"] = False
        for instance_id in tuple(self._collector_ids):
            state = self._by_id[instance_id]
            definition = self.definition(str(state["type"]))
            if int(state["collector_water"]) >= definition.collector_capacity:
                state["collector_elapsed"] = 0.0
                continue
            if not raining:
                continue
            elapsed = float(state["collector_elapsed"]) + dt * rain_intensity
            while (
                elapsed >= definition.collector_period_seconds
                and int(state["collector_water"]) < definition.collector_capacity
            ):
                elapsed -= definition.collector_period_seconds
                state["collector_water"] = int(state["collector_water"]) + 1
            state["collector_elapsed"] = elapsed

    def nearby_active_campfire(self, x: float, y: float, radius: float = 128) -> bool:
        return any(
            self.definition(str(state["type"])).station == "campfire"
            and bool(state["lit"])
            and float(state["fuel_remaining"]) > 0
            and math.hypot(self._center(state)[0] - x, self._center(state)[1] - y) <= radius
            for state in self.structures_near(x, y, radius)
        )

    def available_stations(self, x: float, y: float, radius: float = 112) -> set[str]:
        stations: set[str] = set()
        for state in self.structures_near(x, y, radius):
            definition = self.definition(str(state["type"]))
            if definition.station is None:
                continue
            if definition.fuelled and (
                not state["lit"] or float(state["fuel_remaining"]) <= 0
            ):
                continue
            stations.add(definition.station)
            if definition.station == "cooking_station":
                stations.add("campfire")
        return stations

    def is_sheltered(self, x: float, y: float) -> bool:
        cell_x = math.floor(x / TILE_SIZE)
        cell_y = math.floor(y / TILE_SIZE)
        here = self._cell_index.get((cell_x, cell_y), ())
        floor = any(
            self.definition(str(self._by_id[item_id]["type"])).shelter_role == "floor"
            for item_id in here
        )
        roof = any(
            self.definition(str(self._by_id[item_id]["type"])).shelter_role == "roof"
            for item_id in here
        )
        if not floor or not roof:
            return False
        for neighbor in (
            (cell_x - 1, cell_y),
            (cell_x + 1, cell_y),
            (cell_x, cell_y - 1),
            (cell_x, cell_y + 1),
        ):
            barriers = self._cell_index.get(neighbor, ())
            if not any(
                self.definition(str(self._by_id[item_id]["type"])).shelter_role == "wall"
                and not (
                    self.definition(str(self._by_id[item_id]["type"])).interaction == "door"
                    and bool(self._by_id[item_id]["door_open"])
                )
                for item_id in barriers
            ):
                return False
        return True

    def storage_inventory(self, instance_id: str) -> Inventory:
        state = self._by_id.get(instance_id)
        if (
            state is None
            or self.definition(str(state["type"])).interaction != "storage"
        ):
            raise ValueError("Structure is not a storage chest")
        return self._storage[instance_id]

    def repair(
        self, instance_id: str, inventory: Inventory
    ) -> tuple[bool, str]:
        state = self._by_id.get(instance_id)
        if state is None:
            return False, "That structure no longer exists"
        definition = self.definition(str(state["type"]))
        if float(state["health"]) >= definition.max_health:
            return False, "Structure is already at full health"
        trial = Inventory(inventory.to_slots(), inventory.capacity)
        if not trial.remove_many(definition.repair_cost):
            missing = ", ".join(
                f"{quantity - inventory.items.get(item_id, 0)} {ITEMS[item_id].display_name}"
                for item_id, quantity in definition.repair_cost.items()
                if inventory.items.get(item_id, 0) < quantity
            )
            return False, f"Missing {missing} to repair"
        inventory.slots = trial.slots
        state["health"] = min(
            definition.max_health,
            float(state["health"]) + max(20, round(definition.max_health * 0.35)),
        )
        return True, f"Repaired {definition.name}"

    def damage_structure(
        self, instance_id: str, damage: float
    ) -> tuple[bool, dict[str, int]]:
        if not self._finite(damage) or damage < 0:
            raise ValueError("Structure damage must be finite and nonnegative")
        state = self._by_id.get(instance_id)
        if state is None or damage == 0:
            return False, {}
        definition = self.definition(str(state["type"]))
        state["health"] = max(0.0, float(state["health"]) - damage)
        if state["health"] > 0:
            return False, {}
        drops = definition.salvage.copy()
        storage = self._storage.get(instance_id)
        if storage is not None:
            for item_id, quantity in storage.items.items():
                drops[item_id] = drops.get(item_id, 0) + quantity
        self.structures.remove(state)
        del self._by_id[instance_id]
        self._storage.pop(instance_id, None)
        self._rebuild_index()
        return True, drops

    def export_state(self) -> list[dict[str, object]]:
        result = []
        for state in self.structures:
            saved = state.copy()
            storage = self._storage.get(str(state["id"]))
            if storage is not None:
                saved["storage"] = storage.to_slots()
            result.append(saved)
        return result

    def draw(self, surface: pygame.Surface, camera: Camera) -> None:
        view = camera.view_rect.inflate(TILE_SIZE * 2, TILE_SIZE * 2)
        visible = (self._by_id[item_id] for item_id in self._ids_in_rect(view))
        for state in sorted(visible, key=lambda item: self.structure_rect(item).bottom):
            rect = self.structure_rect(state)
            if not view.colliderect(rect):
                continue
            screen_x, screen_y = camera.world_to_screen(rect.left, rect.top)
            draw_rect = pygame.Rect(screen_x, screen_y, rect.width, rect.height)
            self._draw_structure(surface, draw_rect, state)

    def draw_preview(
        self,
        surface: pygame.Surface,
        camera: Camera,
        structure_id: str,
        x: float,
        y: float,
        rotation: int,
        valid: bool,
    ) -> pygame.Rect:
        rect = self.world_rect(structure_id, x, y, rotation)
        screen_x, screen_y = camera.world_to_screen(rect.left, rect.top)
        preview_rect = pygame.Rect(screen_x, screen_y, rect.width, rect.height)
        tint = (99, 216, 120, 92) if valid else (231, 88, 78, 100)
        ghost = pygame.Surface(preview_rect.size, pygame.SRCALPHA)
        ghost.fill(tint)
        pygame.draw.rect(ghost, tint[:3] + (220,), ghost.get_rect(), 2)
        for offset in range(TILE_SIZE, min(rect.width, rect.height), TILE_SIZE):
            pygame.draw.line(ghost, tint[:3] + (90,), (offset, 0), (offset, rect.height), 1)
            pygame.draw.line(ghost, tint[:3] + (90,), (0, offset), (rect.width, offset), 1)
        surface.blit(ghost, preview_rect.topleft)
        return preview_rect

    def _new_state(
        self,
        instance_id: str,
        structure_id: str,
        x: int,
        y: int,
        rotation: int,
    ) -> dict[str, object]:
        definition = self.definition(structure_id)
        return {
            "id": instance_id,
            "type": structure_id,
            "x": x,
            "y": y,
            "rotation": rotation,
            "health": definition.max_health,
            "lit": False,
            "fuel_remaining": 0.0,
            "door_open": False,
            "collector_water": 0,
            "collector_elapsed": 0.0,
        }

    def _load_structure(self, saved: dict[str, object]) -> None:
        if not isinstance(saved, dict):
            raise ValueError("Invalid saved structure")
        instance_id = saved.get("id")
        structure_id = saved.get("type")
        x, y = saved.get("x"), saved.get("y")
        rotation = saved.get("rotation", 0)
        if (
            not isinstance(instance_id, str)
            or instance_id in self._by_id
            or not instance_id.startswith("structure:")
            or not isinstance(structure_id, str)
            or structure_id not in STRUCTURES
            or not self._finite(x)
            or not self._finite(y)
            or isinstance(rotation, bool)
            or not isinstance(rotation, int)
            or not 0 <= rotation <= 3
            or self.snap(float(x)) != x
            or self.snap(float(y)) != y
        ):
            raise ValueError("Invalid saved structure identity or position")
        definition = self.definition(structure_id)
        health = saved.get("health", definition.max_health)
        fuel = saved.get("fuel_remaining", 0.0)
        lit = saved.get("lit", False)
        door_open = saved.get("door_open", False)
        collector_water = saved.get("collector_water", 0)
        collector_elapsed = saved.get("collector_elapsed", 0.0)
        if (
            not self._finite(health)
            or not 0 <= health <= definition.max_health
            or not self._finite(fuel)
            or not 0 <= fuel <= MAX_FUEL_SECONDS
            or not isinstance(lit, bool)
            or (lit and (not definition.fuelled or fuel <= 0))
            or not isinstance(door_open, bool)
            or (door_open and definition.interaction != "door")
            or isinstance(collector_water, bool)
            or not isinstance(collector_water, int)
            or not 0 <= collector_water <= definition.collector_capacity
            or not self._finite(collector_elapsed)
            or not 0 <= collector_elapsed <= max(0, definition.collector_period_seconds)
        ):
            raise ValueError(f"Invalid saved structure state: {instance_id}")
        state = self._new_state(instance_id, structure_id, int(x), int(y), rotation)
        state.update(
            health=float(health),
            lit=lit,
            fuel_remaining=float(fuel),
            door_open=door_open,
            collector_water=collector_water,
            collector_elapsed=float(collector_elapsed),
        )
        if definition.interaction == "storage":
            slots = saved.get("storage", [])
            if not isinstance(slots, list):
                raise ValueError(f"Invalid storage contents: {instance_id}")
            self._storage[instance_id] = Inventory(
                slots, capacity=definition.storage_capacity
            )
        elif "storage" in saved:
            raise ValueError(f"Non-storage structure contains a chest: {instance_id}")
        self.structures.append(state)
        self._by_id[instance_id] = state
        try:
            serial = int(instance_id.split(":", 1)[1])
        except ValueError as error:
            raise ValueError(f"Invalid saved structure ID: {instance_id}") from error
        if serial < 1:
            raise ValueError(f"Invalid saved structure ID: {instance_id}")
        self._next_id = max(self._next_id, serial + 1)

    def _add_legacy_campfire(self, fire: dict[str, float]) -> None:
        x, y = fire.get("x"), fire.get("y")
        if not self._finite(x) or not self._finite(y):
            raise ValueError("Invalid legacy campfire position")
        state = self._new_state(
            f"structure:{self._next_id}", "campfire",
            self.snap(float(x)), self.snap(float(y)), 0,
        )
        state["lit"] = True
        state["fuel_remaining"] = MAX_FUEL_SECONDS
        self._next_id += 1
        self.structures.append(state)
        self._by_id[str(state["id"])] = state

    def _rebuild_index(self) -> None:
        self._cell_index.clear()
        self._fuelled_ids.clear()
        self._collector_ids.clear()
        for state in self.structures:
            self._index_structure(state)

    def _index_structure(self, state: dict[str, object]) -> None:
        definition = self.definition(str(state["type"]))
        instance_id = str(state["id"])
        if definition.fuelled:
            self._fuelled_ids.add(instance_id)
        if definition.interaction == "collector":
            self._collector_ids.add(instance_id)
        rect = self.structure_rect(state)
        for cell_y in range(rect.top // TILE_SIZE, (rect.bottom - 1) // TILE_SIZE + 1):
            for cell_x in range(rect.left // TILE_SIZE, (rect.right - 1) // TILE_SIZE + 1):
                self._cell_index.setdefault((cell_x, cell_y), []).append(str(state["id"]))

    def _ids_in_rect(self, rect: pygame.Rect) -> set[str]:
        if rect.width <= 0 or rect.height <= 0:
            return set()
        return {
            instance_id
            for cell_y in range(rect.top // TILE_SIZE, (rect.bottom - 1) // TILE_SIZE + 1)
            for cell_x in range(rect.left // TILE_SIZE, (rect.right - 1) // TILE_SIZE + 1)
            for instance_id in self._cell_index.get((cell_x, cell_y), ())
        }

    def _center(self, state: dict[str, object]) -> tuple[float, float]:
        rect = self.structure_rect(state)
        return float(rect.centerx), float(rect.centery)

    @staticmethod
    def _draw_structure(
        surface: pygame.Surface,
        rect: pygame.Rect,
        state: dict[str, object],
    ) -> None:
        kind = str(state["type"])
        rotation = int(state["rotation"])
        wood = (129, 87, 54)
        dark_wood = (79, 57, 40)
        stone = (125, 132, 128)
        border = (52, 56, 48)
        pygame.draw.ellipse(
            surface, (39, 47, 37),
            (rect.x + 3, rect.bottom - 7, max(8, rect.width - 6), 9),
        )
        if kind in ("wooden_foundation", "wooden_floor", "stone_foundation"):
            base = stone if kind == "stone_foundation" else (119, 81, 49)
            pygame.draw.rect(surface, base, rect.inflate(-3, -3))
            pygame.draw.rect(surface, border, rect, 2)
            if kind == "stone_foundation":
                pygame.draw.line(surface, (158, 160, 148), rect.midleft, rect.midright, 2)
                pygame.draw.line(surface, border, rect.midtop, rect.midbottom, 1)
            else:
                for y in range(rect.top + 10, rect.bottom, 9):
                    pygame.draw.line(surface, dark_wood, (rect.left + 3, y), (rect.right - 3, y), 1)
                pygame.draw.line(surface, (166, 123, 79), rect.midtop, rect.midbottom, 1)
        elif kind in ("wooden_wall", "stone_wall", "wooden_window", "wooden_door", "reinforced_door"):
            if kind == "stone_wall":
                pygame.draw.rect(surface, stone, rect.inflate(-3, -3))
                for y in (rect.top + rect.height // 3, rect.top + 2 * rect.height // 3):
                    pygame.draw.line(surface, (78, 86, 82), (rect.left + 2, y), (rect.right - 2, y), 2)
                pygame.draw.line(surface, (78, 86, 82), rect.center, (rect.centerx, rect.top + rect.height // 3), 1)
            else:
                pygame.draw.rect(surface, wood, rect.inflate(-4, -2))
                pygame.draw.rect(surface, dark_wood, rect, 2)
                for y in range(rect.top + 8, rect.bottom, 8):
                    pygame.draw.line(surface, (99, 68, 44), (rect.left + 3, y), (rect.right - 3, y), 1)
                pygame.draw.line(surface, (81, 58, 42), (rect.left + 4, rect.top), (rect.left + 4, rect.bottom), 3)
                pygame.draw.line(surface, (81, 58, 42), (rect.right - 5, rect.top), (rect.right - 5, rect.bottom), 3)
                if kind == "wooden_window":
                    window = rect.inflate(-12, -12)
                    pygame.draw.rect(surface, (102, 158, 175), window)
                    pygame.draw.rect(surface, (228, 208, 160), window, 2)
                    pygame.draw.line(surface, (228, 208, 160), window.midtop, window.midbottom, 2)
                    pygame.draw.line(surface, (228, 208, 160), window.midleft, window.midright, 2)
                elif kind in ("wooden_door", "reinforced_door"):
                    if state["door_open"]:
                        pygame.draw.line(surface, (196, 144, 84), rect.midleft, rect.midtop, 4)
                    else:
                        door = rect.inflate(-8, -3)
                        pygame.draw.rect(surface, (138, 93, 56), door)
                        pygame.draw.rect(surface, (61, 48, 38), door, 2)
                        pygame.draw.circle(surface, (227, 194, 111), (door.right - 4, door.centery), 2)
                        if kind == "reinforced_door":
                            pygame.draw.line(surface, stone, door.midtop, door.midbottom, 2)
                            pygame.draw.line(surface, stone, door.midleft, door.midright, 2)
        elif kind == "wooden_roof":
            pygame.draw.rect(surface, (106, 63, 43), rect)
            pygame.draw.rect(surface, border, rect, 2)
            for y in range(rect.top + 4, rect.bottom, 7):
                pygame.draw.line(surface, (167, 104, 64), (rect.left + 2, y), (rect.right - 2, y), 2)
            for x in range(rect.left + 8, rect.right, 12):
                pygame.draw.line(surface, (81, 53, 40), (x, rect.top + 2), (x, rect.bottom - 2), 1)
        elif kind == "wooden_stairs":
            pygame.draw.rect(surface, border, rect)
            for index in range(4):
                if rotation % 2:
                    step = pygame.Rect(
                        rect.left + index * rect.width // 4,
                        rect.top + index * rect.height // 4,
                        max(3, rect.width // 4),
                        max(3, rect.height - index * rect.height // 4),
                    )
                else:
                    step = pygame.Rect(
                        rect.left + index * rect.width // 4,
                        rect.bottom - (index + 1) * rect.height // 4,
                        rect.width - index * rect.width // 4,
                        max(3, rect.height // 4),
                    )
                pygame.draw.rect(surface, wood, step)
                pygame.draw.line(surface, (181, 137, 84), step.topleft, step.topright, 2)
        elif kind == "campfire":
            center = rect.center
            pygame.draw.line(surface, dark_wood, (center[0] - 8, center[1] + 5), (center[0] + 8, center[1] - 3), 4)
            pygame.draw.line(surface, wood, (center[0] - 8, center[1] - 3), (center[0] + 8, center[1] + 5), 4)
            if state["lit"]:
                pygame.draw.polygon(
                    surface, (237, 129, 55),
                    ((center[0], center[1] - 14), (center[0] - 6, center[1] + 1),
                     (center[0] + 7, center[1] + 1)),
                )
                pygame.draw.polygon(
                    surface, (255, 213, 112),
                    ((center[0], center[1] - 8), (center[0] - 3, center[1] + 1),
                     (center[0] + 4, center[1] + 1)),
                )
        elif kind == "storage_chest":
            box = rect.inflate(-5, -9)
            pygame.draw.rect(surface, (123, 78, 47), box)
            pygame.draw.rect(surface, dark_wood, box, 2)
            pygame.draw.rect(surface, (191, 151, 83), (box.x, box.y + 5, box.width, 4))
            pygame.draw.rect(surface, (219, 196, 128), (box.centerx - 2, box.centery, 4, 6))
        elif kind == "workbench":
            pygame.draw.rect(surface, dark_wood, (rect.x + 5, rect.y + 11, rect.width - 10, 8))
            pygame.draw.rect(surface, wood, (rect.x + 4, rect.y + 6, rect.width - 8, 7))
            pygame.draw.rect(surface, dark_wood, (rect.x + 7, rect.y + 13, 4, rect.height - 14))
            pygame.draw.rect(surface, dark_wood, (rect.right - 11, rect.y + 13, 4, rect.height - 14))
        elif kind == "bed":
            bed = rect.inflate(-4, -4)
            pygame.draw.rect(surface, (111, 77, 54), bed)
            pygame.draw.rect(surface, (194, 177, 145), bed.inflate(-7, -7))
            pygame.draw.rect(surface, (109, 142, 154), (bed.x + 5, bed.y + 5, bed.width - 10, bed.height // 3))
            pygame.draw.rect(surface, border, bed, 2)
        elif kind == "water_collector":
            pygame.draw.rect(surface, (95, 111, 91), rect.inflate(-7, -5))
            pygame.draw.rect(surface, border, rect.inflate(-7, -5), 2)
            pygame.draw.rect(surface, (93, 151, 183), (rect.x + 6, rect.y + 10, rect.width - 12, rect.height - 15))
            for index in range(int(state["collector_water"])):
                pygame.draw.line(
                    surface, (145, 204, 222),
                    (rect.x + 5 + index * 5, rect.y + 5),
                    (rect.x + 5 + index * 5, rect.y + 9), 2,
                )
        elif kind == "cooking_station":
            pygame.draw.rect(surface, (83, 86, 77), rect.inflate(-5, -5))
            pygame.draw.rect(surface, border, rect.inflate(-5, -5), 2)
            pygame.draw.rect(surface, (59, 57, 48), (rect.x + 7, rect.y + 12, rect.width - 14, rect.height - 16))
            if state["lit"]:
                pygame.draw.circle(surface, (240, 133, 59), rect.center, 5)
        elif kind == "defensive_fence":
            for x in range(rect.left + 4, rect.right, 9):
                pygame.draw.rect(surface, wood, (x, rect.top + 4, 5, rect.height - 8))
                pygame.draw.polygon(surface, dark_wood, ((x, rect.top + 4), (x + 2, rect.top), (x + 5, rect.top + 4)))
            pygame.draw.rect(surface, dark_wood, (rect.left + 2, rect.top + 10, rect.width - 4, 3))
            pygame.draw.rect(surface, dark_wood, (rect.left + 2, rect.bottom - 13, rect.width - 4, 3))
        elif kind == "watchtower":
            for x in (rect.left + 5, rect.right - 10):
                pygame.draw.rect(surface, dark_wood, (x, rect.top + 5, 5, rect.height - 8))
            platform = pygame.Rect(rect.left + 2, rect.top + 5, rect.width - 4, 10)
            pygame.draw.rect(surface, wood, platform)
            pygame.draw.rect(surface, border, platform, 2)
            pygame.draw.rect(surface, (103, 74, 50), rect.inflate(-9, -10), 2)
        if rotation % 2:
            marker = (rect.centerx, rect.top + 3)
            pygame.draw.rect(surface, (235, 221, 165), (marker[0] - 2, marker[1], 4, 4))

        definition = STRUCTURES[kind]
        health = float(state["health"])
        if health < definition.max_health:
            bar = pygame.Rect(rect.x + 2, rect.y + 2, max(8, rect.width - 4), 4)
            pygame.draw.rect(surface, (45, 40, 35), bar)
            pygame.draw.rect(
                surface,
                (189, 91, 74),
                (bar.x, bar.y, round(bar.width * health / definition.max_health), bar.height),
            )
        if definition.interaction == "campfire" and state["lit"]:
            color = BIOMES["grassland"].detail_color
            pygame.draw.circle(surface, color, (rect.right - 5, rect.top + 5), 2)
        if definition.fuelled and float(state["fuel_remaining"]) > 0:
            fuel_bar = pygame.Rect(
                rect.x + 3, rect.bottom - 5, max(4, rect.width - 6), 3
            )
            pygame.draw.rect(surface, (42, 39, 34), fuel_bar)
            pygame.draw.rect(
                surface,
                (235, 166, 74),
                (
                    fuel_bar.x,
                    fuel_bar.y,
                    round(
                        fuel_bar.width
                        * float(state["fuel_remaining"])
                        / MAX_FUEL_SECONDS
                    ),
                    fuel_bar.height,
                ),
            )
