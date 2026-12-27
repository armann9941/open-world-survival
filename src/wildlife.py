from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path

import pygame

from settings import TILE_SIZE
from src.biomes import BIOMES
from src.building import BuildingSystem, STRUCTURES
from src.inventory import Inventory
from src.resources import ITEMS
from src.world import World


ANIMATION_STATES = {
    "idle",
    "wandering",
    "eating",
    "drinking",
    "sleeping",
    "sheltering",
    "fleeing",
    "chasing",
    "charging",
    "attacking",
    "searching",
    "returning",
    "hunting",
    "attacking_structure",
    "stunned",
    "dead",
}


@dataclass(frozen=True)
class LootRule:
    item_id: str
    minimum: int
    maximum: int
    chance: float


@dataclass(frozen=True)
class CreatureDefinition:
    creature_id: str
    name: str
    behavior: str
    aggression: str
    spawn_source: str
    spawn_weights: dict[str, float]
    health: float
    speed: float
    detection_range: float
    hearing_range: float
    attack_range: float
    damage: float
    attack_cooldown: float
    flee_range: float
    active_period: str
    pack_radius: float
    aggro_range: float
    charge_multiplier: float
    hunts_prey: bool
    flying: bool
    loot: tuple[LootRule, ...]


def _load_creature_data():
    path = Path(__file__).resolve().parent.parent / "data" / "creatures.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    settings = data.get("settings") if isinstance(data, dict) else None
    records = data.get("creatures") if isinstance(data, dict) else None
    if not isinstance(settings, dict) or not isinstance(records, list):
        raise ValueError(f"Invalid creature database: {path}")

    numeric_settings = (
        "spawn_cell_size",
        "spawn_chance",
        "active_radius",
        "despawn_radius",
        "max_active",
        "update_interval",
        "cave_scan_interval",
        "spawn_cooldown_seconds",
        "remains_seconds",
        "search_seconds",
        "player_attack_range",
        "player_attack_cooldown",
        "sprint_noise_radius",
        "gather_noise_radius",
        "attack_noise_radius",
        "noise_lifetime",
        "rain_visibility_multiplier",
        "night_visibility_multiplier",
        "safe_start_radius",
    )
    for key in numeric_settings:
        value = settings.get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            raise ValueError(f"Invalid wildlife setting {key}: {path}")
    if (
        not isinstance(settings["max_active"], int)
        or isinstance(settings["max_active"], bool)
        or not 1 <= settings["max_active"] <= 256
        or settings["spawn_cell_size"] < TILE_SIZE * 2
        or settings["despawn_radius"] <= settings["active_radius"]
        or settings["spawn_chance"] > 1
        or settings["rain_visibility_multiplier"] > 1
        or settings["night_visibility_multiplier"] > 1
    ):
        raise ValueError(f"Inconsistent wildlife settings: {path}")

    definitions: dict[str, CreatureDefinition] = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError(f"Invalid creature definition in {path}")
        creature_id = record.get("id")
        behavior = record.get("behavior")
        aggression = record.get("aggression")
        spawn_source = record.get("spawn_source")
        active_period = record.get("active_period")
        spawn_weights = record.get("spawn_weights")
        loot_records = record.get("loot")
        if (
            not isinstance(creature_id, str)
            or not creature_id
            or creature_id in definitions
            or not isinstance(record.get("name"), str)
            or behavior not in ("passive", "predator", "hostile", "aquatic")
            or aggression not in ("flee", "defensive", "aggressive", "hostile")
            or spawn_source not in ("land", "water", "cave")
            or active_period not in ("always", "day", "night")
            or not isinstance(spawn_weights, dict)
            or not isinstance(loot_records, list)
            or not isinstance(record.get("hunts_prey", behavior == "predator"), bool)
            or not isinstance(record.get("flying", False), bool)
        ):
            raise ValueError(f"Invalid creature definition: {creature_id}")

        parsed_weights: dict[str, float] = {}
        for biome_id, weight in spawn_weights.items():
            if (
                biome_id not in BIOMES
                or isinstance(weight, bool)
                or not isinstance(weight, (int, float))
                or not math.isfinite(weight)
                or weight < 0
            ):
                raise ValueError(f"Invalid spawn weight for {creature_id}: {biome_id}")
            parsed_weights[biome_id] = float(weight)
        if spawn_source != "cave" and not any(parsed_weights.values()):
            raise ValueError(f"Creature has no spawn habitat: {creature_id}")
        if spawn_source == "cave" and parsed_weights:
            raise ValueError(f"Cave spawn must use cave entrances: {creature_id}")

        loot: list[LootRule] = []
        for rule in loot_records:
            if not isinstance(rule, dict):
                raise ValueError(f"Invalid loot rule for {creature_id}")
            item_id = rule.get("item_id")
            minimum, maximum, chance = (
                rule.get("minimum"),
                rule.get("maximum"),
                rule.get("chance"),
            )
            if (
                not isinstance(item_id, str)
                or item_id not in ITEMS
                or isinstance(minimum, bool)
                or not isinstance(minimum, int)
                or minimum < 1
                or isinstance(maximum, bool)
                or not isinstance(maximum, int)
                or maximum < minimum
                or isinstance(chance, bool)
                or not isinstance(chance, (int, float))
                or not math.isfinite(chance)
                or not 0 <= chance <= 1
            ):
                raise ValueError(f"Invalid loot rule for {creature_id}")
            loot.append(LootRule(item_id, minimum, maximum, float(chance)))

        def number(key: str, default: float = 0.0) -> float:
            value = record.get(key, default)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
            ):
                raise ValueError(f"Invalid {key} for creature: {creature_id}")
            return float(value)

        health = number("health")
        speed = number("speed")
        cooldown = number("attack_cooldown")
        if health <= 0 or speed <= 0 or cooldown <= 0:
            raise ValueError(f"Creature stats must be positive: {creature_id}")
        attack_range = number("attack_range")
        damage = number("damage")
        if (attack_range > 0) != (damage > 0):
            raise ValueError(f"Creature attack data is incomplete: {creature_id}")
        definitions[creature_id] = CreatureDefinition(
            creature_id=creature_id,
            name=record["name"],
            behavior=behavior,
            aggression=aggression,
            spawn_source=spawn_source,
            spawn_weights=parsed_weights,
            health=health,
            speed=speed,
            detection_range=number("detection_range"),
            hearing_range=number("hearing_range"),
            attack_range=attack_range,
            damage=damage,
            attack_cooldown=cooldown,
            flee_range=number("flee_range"),
            active_period=active_period,
            pack_radius=number("pack_radius"),
            aggro_range=number("aggro_range"),
            charge_multiplier=number("charge_multiplier", 1),
            hunts_prey=record.get("hunts_prey", behavior == "predator"),
            flying=record.get("flying", False),
            loot=tuple(loot),
        )
    if not definitions:
        raise ValueError(f"No creatures configured: {path}")
    return settings, definitions


WILDLIFE_SETTINGS, CREATURES = _load_creature_data()


@dataclass
class Creature:
    instance_id: str
    species: str
    x: float
    y: float
    home_x: float
    home_y: float
    biome: str
    health: float
    state: str = "idle"
    state_time: float = 0.0
    attack_cooldown: float = 0.0
    hunger: float = 0.0
    animation_time: float = 0.0
    facing_x: float = 0.0
    facing_y: float = 1.0
    last_seen_x: float | None = None
    last_seen_y: float | None = None
    tracking_remaining: float = 0.0
    target_id: str | None = None
    target_x: float | None = None
    target_y: float | None = None
    threatened: bool = False
    ai_steps: int = 0
    remains_remaining: float = 0.0
    loot: dict[str, int] = field(default_factory=dict)
    stun_remaining: float = 0.0
    attack_windup_remaining: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.instance_id,
            "species": self.species,
            "x": self.x,
            "y": self.y,
            "home_x": self.home_x,
            "home_y": self.home_y,
            "biome": self.biome,
            "health": self.health,
            "state": self.state,
            "state_time": self.state_time,
            "attack_cooldown": self.attack_cooldown,
            "hunger": self.hunger,
            "animation_time": self.animation_time,
            "facing_x": self.facing_x,
            "facing_y": self.facing_y,
            "last_seen_x": self.last_seen_x,
            "last_seen_y": self.last_seen_y,
            "tracking_remaining": self.tracking_remaining,
            "target_id": self.target_id,
            "target_x": self.target_x,
            "target_y": self.target_y,
            "threatened": self.threatened,
            "ai_steps": self.ai_steps,
            "remains_remaining": self.remains_remaining,
            "loot": self.loot.copy(),
            "stun_remaining": self.stun_remaining,
            "attack_windup_remaining": self.attack_windup_remaining,
        }


@dataclass(frozen=True)
class WildlifeEvent:
    kind: str
    creature_id: str
    message: str
    amount: float = 0.0
    target_id: str | None = None


@dataclass(frozen=True)
class HuntResult:
    creature: Creature | None
    damage: float
    killed: bool
    message: str


@dataclass
class Noise:
    x: float
    y: float
    radius: float
    kind: str
    remaining: float


class WildlifeSystem:
    """Bounded, seeded animal spawning and state-based local creature AI."""

    def __init__(
        self,
        world: World,
        buildings: BuildingSystem,
        seed: int,
        saved_state: dict[str, object] | None = None,
    ) -> None:
        self.world = world
        self.buildings = buildings
        self.seed = seed
        self.creatures: dict[str, Creature] = {}
        self.removed_ids: set[str] = set()
        self.spawn_cooldowns: dict[str, float] = {}
        self._ai_elapsed = 0.0
        self._cave_scan_elapsed = float(WILDLIFE_SETTINGS["cave_scan_interval"])
        self._noises: list[Noise] = []
        self._hour = 12.0
        self._player_attack_cooldown = 0.0
        self._load_state(saved_state or {})

    def _load_state(self, saved: dict[str, object]) -> None:
        if not isinstance(saved, dict):
            raise ValueError("Invalid saved wildlife state")
        removed = saved.get("removed_ids", [])
        actors = saved.get("creatures", [])
        cooldowns = saved.get("spawn_cooldowns", {})
        if (
            not isinstance(removed, list)
            or len(removed) > 25000
            or any(
                not isinstance(instance_id, str)
                or not instance_id.startswith("animal:")
                for instance_id in removed
            )
            or len(set(removed)) != len(removed)
            or not isinstance(actors, list)
            or len(actors) > int(WILDLIFE_SETTINGS["max_active"])
            or not isinstance(cooldowns, dict)
            or len(cooldowns) > 25000
            or any(
                not isinstance(instance_id, str)
                or not instance_id.startswith("animal:")
                or not self._finite(remaining)
                or not 0 < remaining <= float(
                    WILDLIFE_SETTINGS["spawn_cooldown_seconds"]
                )
                for instance_id, remaining in cooldowns.items()
            )
            or set(cooldowns).intersection(removed)
        ):
            raise ValueError("Invalid saved wildlife collection")
        self.removed_ids = set(removed)
        self.spawn_cooldowns = {
            instance_id: float(remaining)
            for instance_id, remaining in cooldowns.items()
        }
        for values in actors:
            creature = self._creature_from_dict(values)
            if (
                creature.instance_id in self.creatures
                or creature.instance_id in self.removed_ids
                or creature.instance_id in self.spawn_cooldowns
            ):
                raise ValueError(f"Duplicate saved creature: {creature.instance_id}")
            self.creatures[creature.instance_id] = creature

    @staticmethod
    def _finite(value: object) -> bool:
        return (
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value)
        )

    def _creature_from_dict(self, values: object) -> Creature:
        if not isinstance(values, dict):
            raise ValueError("Invalid saved creature")
        instance_id = values.get("id")
        species = values.get("species")
        if (
            not isinstance(instance_id, str)
            or not instance_id.startswith("animal:")
            or not isinstance(species, str)
            or species not in CREATURES
        ):
            raise ValueError("Invalid saved creature identity")
        definition = CREATURES[species]
        numbers = (
            "x",
            "y",
            "home_x",
            "home_y",
            "health",
            "state_time",
            "attack_cooldown",
            "hunger",
            "animation_time",
            "facing_x",
            "facing_y",
            "tracking_remaining",
            "remains_remaining",
            "stun_remaining",
            "attack_windup_remaining",
        )
        required = {"x", "y", "home_x", "home_y", "health", "biome"}
        if not required.issubset(values) or any(
            not self._finite(values.get(key, 0)) for key in numbers
        ):
            raise ValueError(f"Invalid saved creature values: {instance_id}")
        biome = values.get("biome")
        state = values.get("state", "idle")
        target_id = values.get("target_id")
        threatened = values.get("threatened", False)
        ai_steps = values.get("ai_steps", 0)
        if (
            not isinstance(biome, str)
            or biome not in BIOMES
            or not isinstance(state, str)
            or state not in ANIMATION_STATES
            or not 0 <= values.get("health", 0) <= definition.health
            or values.get("state_time", 0) < 0
            or values.get("attack_cooldown", 0) < 0
            or not 0 <= values.get("hunger", 0) <= 1
            or values.get("animation_time", 0) < 0
            or values.get("tracking_remaining", 0) < 0
            or values.get("remains_remaining", 0) < 0
            or values.get("stun_remaining", 0) < 0
            or values.get("attack_windup_remaining", 0) < 0
            or not isinstance(threatened, bool)
            or isinstance(ai_steps, bool)
            or not isinstance(ai_steps, int)
            or ai_steps < 0
            or (target_id is not None and not isinstance(target_id, str))
        ):
            raise ValueError(f"Invalid saved creature state: {instance_id}")
        optional_coordinates: dict[str, float | None] = {}
        for key in ("last_seen_x", "last_seen_y", "target_x", "target_y"):
            value = values.get(key)
            if value is not None and not self._finite(value):
                raise ValueError(f"Invalid saved creature target: {instance_id}")
            optional_coordinates[key] = None if value is None else float(value)
        loot = values.get("loot", {})
        if not isinstance(loot, dict) or any(
            item_id not in ITEMS
            or isinstance(quantity, bool)
            or not isinstance(quantity, int)
            or quantity < 1
            or quantity > ITEMS[item_id].stack_limit
            for item_id, quantity in loot.items()
        ):
            raise ValueError(f"Invalid saved creature loot: {instance_id}")
        if (
            state == "dead"
            and (
                values.get("remains_remaining", 0) <= 0
                or values.get("health", 0) != 0
            )
        ) or (state != "dead" and values.get("health", 0) <= 0):
            raise ValueError(f"Invalid saved remains timer: {instance_id}")
        return Creature(
            instance_id=instance_id,
            species=species,
            x=float(values["x"]),
            y=float(values["y"]),
            home_x=float(values["home_x"]),
            home_y=float(values["home_y"]),
            biome=biome,
            health=float(values["health"]),
            state=state,
            state_time=float(values.get("state_time", 0)),
            attack_cooldown=float(values.get("attack_cooldown", 0)),
            hunger=float(values.get("hunger", 0)),
            animation_time=float(values.get("animation_time", 0)),
            facing_x=float(values.get("facing_x", 0)),
            facing_y=float(values.get("facing_y", 1)),
            last_seen_x=optional_coordinates["last_seen_x"],
            last_seen_y=optional_coordinates["last_seen_y"],
            tracking_remaining=float(values.get("tracking_remaining", 0)),
            target_id=target_id,
            target_x=optional_coordinates["target_x"],
            target_y=optional_coordinates["target_y"],
            threatened=threatened,
            ai_steps=ai_steps,
            remains_remaining=float(values.get("remains_remaining", 0)),
            loot=dict(loot),
            stun_remaining=float(values.get("stun_remaining", 0)),
            attack_windup_remaining=float(values.get("attack_windup_remaining", 0)),
        )

    def export_state(self) -> dict[str, object]:
        return {
            "removed_ids": sorted(self.removed_ids),
            "spawn_cooldowns": self.spawn_cooldowns.copy(),
            "creatures": [
                creature.to_dict()
                for creature in sorted(
                    self.creatures.values(), key=lambda actor: actor.instance_id
                )
            ],
        }

    def emit_noise(self, x: float, y: float, radius: float, kind: str) -> None:
        if (
            not all(self._finite(value) for value in (x, y, radius))
            or radius <= 0
            or kind not in ("sprint", "gather", "attack")
        ):
            raise ValueError("Invalid wildlife noise")
        self._noises.append(
            Noise(
                float(x),
                float(y),
                float(radius),
                kind,
                float(WILDLIFE_SETTINGS["noise_lifetime"]),
            )
        )
        if len(self._noises) > 12:
            self._noises = self._noises[-12:]

    def update(
        self,
        dt: float,
        player: object,
        time_hours: float,
        weather_name: str,
        weather_visibility: float | None = None,
    ) -> list[WildlifeEvent]:
        if not self._finite(dt) or dt < 0:
            raise ValueError("Wildlife delta time must be finite and nonnegative")
        if not self._finite(time_hours) or not 0 <= time_hours < 24:
            raise ValueError("Wildlife time must be between 0 and 24 hours")
        if weather_visibility is not None and (
            not self._finite(weather_visibility)
            or not 0 < weather_visibility <= 1
        ):
            raise ValueError("Weather visibility must be in the range (0, 1]")
        self._hour = float(time_hours)
        self._player_attack_cooldown = max(
            0.0, self._player_attack_cooldown - dt
        )
        for instance_id, remaining in list(self.spawn_cooldowns.items()):
            remaining -= dt
            if remaining <= 0:
                del self.spawn_cooldowns[instance_id]
            else:
                self.spawn_cooldowns[instance_id] = remaining
        events: list[WildlifeEvent] = []
        for noise in self._noises:
            noise.remaining -= dt
        self._noises = [noise for noise in self._noises if noise.remaining > 0]
        for instance_id, creature in list(self.creatures.items()):
            creature.animation_time += dt
            if creature.state == "dead":
                creature.remains_remaining -= dt
                if creature.remains_remaining <= 0:
                    self._remove_creature(instance_id, remember=True)
        if dt <= 0:
            return events

        self._ai_elapsed = min(
            float(WILDLIFE_SETTINGS["update_interval"]) * 5,
            self._ai_elapsed + dt,
        )
        interval = float(WILDLIFE_SETTINGS["update_interval"])
        steps = min(4, int(self._ai_elapsed / interval))
        if steps == 0:
            return events
        self._ai_elapsed -= steps * interval
        self._cave_scan_elapsed += steps * interval
        cave_scan_due = (
            self._cave_scan_elapsed
            >= float(WILDLIFE_SETTINGS["cave_scan_interval"])
        )
        if cave_scan_due:
            self._cave_scan_elapsed = 0.0
        for step in range(steps):
            self._spawn_nearby(
                float(player.x),
                float(player.y),
                time_hours,
                scan_caves=cave_scan_due and step == 0,
            )
            for instance_id, creature in list(self.creatures.items()):
                if creature.state == "dead":
                    continue
                distance = math.hypot(
                    creature.x - float(player.x), creature.y - float(player.y)
                )
                if distance > float(WILDLIFE_SETTINGS["despawn_radius"]):
                    self._remove_creature(instance_id, remember=False)
                    continue
                if distance > float(WILDLIFE_SETTINGS["active_radius"]):
                    continue
                self._tick_creature(
                    creature,
                    interval,
                    player,
                    time_hours,
                    weather_name,
                    events,
                    weather_visibility,
                )
        return events

    def _spawn_nearby(
        self, x: float, y: float, time_hours: float, scan_caves: bool = False
    ) -> None:
        self._hour = float(time_hours)
        if scan_caves:
            self._spawn_cave_creatures(x, y)
        cell_size = int(WILDLIFE_SETTINGS["spawn_cell_size"])
        radius = float(WILDLIFE_SETTINGS["active_radius"])
        left = math.floor((x - radius) / cell_size)
        right = math.floor((x + radius) / cell_size)
        top = math.floor((y - radius) / cell_size)
        bottom = math.floor((y + radius) / cell_size)
        for cell_y in range(top, bottom + 1):
            for cell_x in range(left, right + 1):
                if len(self.creatures) >= int(WILDLIFE_SETTINGS["max_active"]):
                    return
                rng = self._cell_rng(cell_x, cell_y, 31)
                spawn_x = cell_x * cell_size + rng.randint(24, cell_size - 24)
                spawn_y = cell_y * cell_size + rng.randint(24, cell_size - 24)
                if math.hypot(spawn_x - x, spawn_y - y) > radius:
                    continue
                if spawn_x * spawn_x + spawn_y * spawn_y < float(
                    WILDLIFE_SETTINGS["safe_start_radius"]
                ) ** 2:
                    continue
                terrain = self.world.terrain_at(spawn_x, spawn_y)
                biome_id = self.world.biome_at(spawn_x, spawn_y).name.lower()
                is_water = terrain == "water"
                if rng.random() >= float(WILDLIFE_SETTINGS["spawn_chance"]):
                    continue
                eligible = [
                    definition
                    for definition in CREATURES.values()
                    if definition.spawn_source in ("land", "water")
                    and (definition.spawn_source == "water") == is_water
                    and self._active_at(definition, time_hours)
                    and definition.spawn_weights.get(biome_id, 0) > 0
                ]
                if not eligible:
                    continue
                definition = rng.choices(
                    eligible,
                    weights=[item.spawn_weights[biome_id] for item in eligible],
                    k=1,
                )[0]
                instance_id = f"animal:{definition.creature_id}:{cell_x}:{cell_y}"
                if (
                    instance_id in self.creatures
                    or instance_id in self.removed_ids
                    or instance_id in self.spawn_cooldowns
                ):
                    continue
                if not self._valid_spawn(spawn_x, spawn_y, definition):
                    continue
                creature = self._make_creature(
                    instance_id, definition, spawn_x, spawn_y, biome_id, rng
                )
                self.creatures[instance_id] = creature
                self._spawn_pack(
                    creature, definition, cell_x, cell_y, biome_id, rng
                )

    def _spawn_pack(
        self,
        leader: Creature,
        definition: CreatureDefinition,
        cell_x: int,
        cell_y: int,
        biome_id: str,
        rng: random.Random,
    ) -> None:
        if definition.pack_radius <= 0:
            return
        for pack_index in range(rng.randint(1, 2)):
            if len(self.creatures) >= int(WILDLIFE_SETTINGS["max_active"]):
                return
            angle = rng.random() * math.tau
            distance = rng.uniform(30, definition.pack_radius * 0.35)
            x = leader.x + math.cos(angle) * distance
            y = leader.y + math.sin(angle) * distance
            instance_id = (
                f"{leader.instance_id}:pack{pack_index + 1}"
            )
            if (
                instance_id in self.creatures
                or instance_id in self.removed_ids
                or instance_id in self.spawn_cooldowns
                or not self._valid_spawn(x, y, definition)
            ):
                continue
            self.creatures[instance_id] = self._make_creature(
                instance_id, definition, x, y, biome_id, rng
            )

    def _spawn_cave_creatures(self, x: float, y: float) -> None:
        definition = CREATURES["cave_creature"]
        if len(self.creatures) >= int(WILDLIFE_SETTINGS["max_active"]):
            return
        radius = int(WILDLIFE_SETTINGS["active_radius"])
        area = pygame.Rect(round(x - radius), round(y - radius), radius * 2, radius * 2)
        for chunk in self.world.chunks_in(area):
            for prop in chunk.props:
                if prop.kind != "cave_entrance":
                    continue
                if math.hypot(prop.x - x, prop.y - y) > radius:
                    continue
                instance_id = f"animal:cave_creature:{prop.x}:{prop.y}"
                if (
                    instance_id in self.creatures
                    or instance_id in self.removed_ids
                    or instance_id in self.spawn_cooldowns
                ):
                    continue
                if not self._valid_spawn(prop.x, prop.y, definition):
                    continue
                rng = random.Random(self._stable_id(instance_id))
                self.creatures[instance_id] = self._make_creature(
                    instance_id,
                    definition,
                    prop.x,
                    prop.y,
                    "mountain",
                    rng,
                )
                if len(self.creatures) >= int(WILDLIFE_SETTINGS["max_active"]):
                    return

    def _valid_spawn(
        self, x: float, y: float, definition: CreatureDefinition
    ) -> bool:
        size = 10 if definition.behavior == "aquatic" else 16
        rect = pygame.Rect(round(x - size / 2), round(y - size / 2), size, size)
        if definition.spawn_source == "water":
            if any(
                collider.colliderect(rect)
                for state in self.buildings.structures_near(x, y, size + 20)
                if (collider := self.buildings.collider_for(state)).width
            ):
                return False
        elif not definition.flying and self.buildings.colliders_near(rect):
            return False
        return all(
            creature.state == "dead"
            or math.hypot(creature.x - x, creature.y - y) >= size
            for creature in self.creatures.values()
        )

    def _make_creature(
        self,
        instance_id: str,
        definition: CreatureDefinition,
        x: float,
        y: float,
        biome_id: str,
        rng: random.Random,
    ) -> Creature:
        return Creature(
            instance_id,
            definition.creature_id,
            float(x),
            float(y),
            float(x),
            float(y),
            biome_id,
            definition.health,
            state=(
                "sleeping"
                if not self._active_at(definition, self._current_hour)
                else "idle"
            ),
            hunger=rng.uniform(0.15, 0.55),
            facing_x=rng.choice((-1.0, 1.0)),
            facing_y=rng.choice((-1.0, 1.0)),
        )

    @property
    def _current_hour(self) -> float:
        return getattr(self, "_hour", 12.0)

    def _cell_rng(self, cell_x: int, cell_y: int, salt: int) -> random.Random:
        value = (
            self.seed
            ^ (cell_x * 0x9E3779B1)
            ^ (cell_y * 0x85EBCA77)
            ^ (salt * 0xC2B2AE3D)
        ) & 0xFFFFFFFF
        return random.Random(value)

    @staticmethod
    def _stable_id(instance_id: str) -> int:
        digest = hashlib.blake2b(instance_id.encode("utf-8"), digest_size=8).digest()
        return int.from_bytes(digest, "big")

    @staticmethod
    def _active_at(definition: CreatureDefinition, time_hours: float) -> bool:
        if definition.active_period == "always":
            return True
        is_day = 6 <= time_hours < 20
        return is_day if definition.active_period == "day" else not is_day

    def _tick_creature(
        self,
        creature: Creature,
        dt: float,
        player: object,
        time_hours: float,
        weather_name: str,
        events: list[WildlifeEvent],
        weather_visibility: float | None = None,
    ) -> None:
        definition = CREATURES[creature.species]
        creature.ai_steps += 1
        creature.state_time += dt
        creature.attack_cooldown = max(0.0, creature.attack_cooldown - dt)
        creature.tracking_remaining = max(0.0, creature.tracking_remaining - dt)
        creature.hunger = min(1.0, creature.hunger + dt * 0.0015)
        if creature.state == "stunned":
            creature.stun_remaining = max(0.0, creature.stun_remaining - dt)
            if creature.stun_remaining == 0:
                creature.state = (
                    "fleeing"
                    if definition.aggression == "flee"
                    else "chasing"
                )
                creature.state_time = 0.0
            return
        if not self._active_at(definition, time_hours) and not creature.threatened:
            creature.state = "sleeping"
            creature.attack_windup_remaining = 0.0
            return
        if creature.state == "sleeping":
            creature.state = "idle"
            creature.state_time = 0.0
        storm = weather_name.lower() in (
            "heavy_rain",
            "thunderstorm",
            "blizzard",
            "sandstorm",
            "storm",
        )
        if definition.aggression == "flee" and storm:
            home_distance = math.hypot(
                creature.x - creature.home_x, creature.y - creature.home_y
            )
            if home_distance > 72:
                creature.state = "returning"
                creature.state_time += dt
                creature.attack_windup_remaining = 0.0
                if self._move_toward(
                    creature, creature.home_x, creature.home_y, definition.speed, dt
                ):
                    creature.state = "sheltering"
                    creature.state_time = 0.0
            else:
                creature.state = "sheltering"
                creature.state_time += dt
                creature.target_x = None
                creature.target_y = None
                creature.attack_windup_remaining = 0.0
            return
        elif creature.state == "sheltering":
            creature.state = "idle"
            creature.state_time = 0.0

        dx = float(player.x) - creature.x
        dy = float(player.y) - creature.y
        distance = math.hypot(dx, dy)
        visibility = (
            float(WILDLIFE_SETTINGS["rain_visibility_multiplier"])
            if weather_name.lower() in (
                "rain",
                "storm",
                "light_rain",
                "heavy_rain",
                "thunderstorm",
                "snowfall",
                "blizzard",
                "fog",
                "sandstorm",
            )
            else 1.0
        )
        if weather_visibility is not None:
            visibility = weather_visibility
        if not 6 <= time_hours < 20:
            visibility *= float(WILDLIFE_SETTINGS["night_visibility_multiplier"])
        detection = definition.detection_range * visibility
        sees_player = (
            not bool(player.dead)
            and distance <= detection
            and self._has_line_of_sight(creature.x, creature.y, player.x, player.y)
        )
        if sees_player:
            creature.last_seen_x = float(player.x)
            creature.last_seen_y = float(player.y)
            creature.tracking_remaining = float(WILDLIFE_SETTINGS["search_seconds"])
            if (
                definition.behavior == "predator"
                and creature.threatened
                and creature.health <= definition.health * 0.2
            ):
                creature.state = "fleeing"
                creature.target_x = float(player.x)
                creature.target_y = float(player.y)
            elif definition.aggression == "flee":
                if creature.state != "fleeing":
                    creature.state_time = 0.0
                creature.state = "fleeing"
                creature.target_x = float(player.x)
                creature.target_y = float(player.y)
            elif (
                definition.aggression in ("hostile", "aggressive")
                or definition.aggression == "defensive"
                and (distance <= definition.aggro_range or creature.threatened)
            ):
                if definition.attack_range > 0 and distance <= definition.attack_range:
                    target_state = "attacking"
                elif creature.species == "wild_boar":
                    target_state = "charging"
                else:
                    target_state = "chasing"
                if creature.state != target_state:
                    creature.state_time = 0.0
                    if target_state != "attacking":
                        creature.attack_windup_remaining = 0.0
                creature.state = target_state
                creature.target_x = float(player.x)
                creature.target_y = float(player.y)
                if definition.pack_radius > 0:
                    self._alert_pack(creature, float(player.x), float(player.y))
        elif creature.state in ("chasing", "charging", "attacking"):
            creature.state = "searching"
            creature.state_time = 0.0
            creature.attack_windup_remaining = 0.0
        elif creature.state == "searching" and creature.tracking_remaining <= 0:
            creature.state = "returning"
            creature.state_time = 0.0

        if not sees_player and creature.state not in (
            "fleeing",
            "chasing",
            "charging",
            "attacking",
            "searching",
            "attacking_structure",
            "hunting",
        ):
            self._hear_noise(creature, definition)

        if creature.state in ("chasing", "charging", "searching"):
            target_x = creature.last_seen_x
            target_y = creature.last_seen_y
            if target_x is not None and target_y is not None:
                blocking = self._blocking_structure(
                    creature, target_x, target_y
                )
                if blocking is not None and definition.behavior == "hostile":
                    creature.state = "attacking_structure"
                    creature.target_id = str(blocking["id"])
                    creature.state_time = 0.0
                elif creature.state == "chasing":
                    self._move_toward(
                        creature, target_x, target_y, definition.speed, dt
                    )
                elif creature.state == "charging":
                    self._move_toward(
                        creature,
                        target_x,
                        target_y,
                        definition.speed * definition.charge_multiplier,
                        dt,
                    )
                elif creature.state == "searching":
                    self._move_toward(
                        creature, target_x, target_y, definition.speed * 0.72, dt
                    )
                    if (
                        math.hypot(creature.x - target_x, creature.y - target_y) < 18
                        or creature.tracking_remaining <= 0
                    ):
                        creature.state = "returning"
                        creature.state_time = 0.0
        elif creature.state == "attacking":
            if distance > definition.attack_range * 1.25:
                creature.state = "chasing"
                creature.attack_windup_remaining = 0.0
            elif creature.attack_cooldown <= 0 and not bool(player.dead):
                if creature.attack_windup_remaining <= 0:
                    creature.attack_windup_remaining = 0.32
                    creature.state_time = 0.0
                    return
                creature.attack_windup_remaining = max(
                    0.0, creature.attack_windup_remaining - dt
                )
                if creature.attack_windup_remaining > 0:
                    return
                events.append(
                    WildlifeEvent(
                        "player_damage",
                        creature.instance_id,
                        definition.name,
                        definition.damage
                        * (
                            definition.charge_multiplier
                            if creature.species == "wild_boar"
                            else 1.0
                        ),
                    )
                )
                creature.attack_cooldown = definition.attack_cooldown
                creature.state_time = 0.0
        elif creature.state == "attacking_structure":
            structure = (
                self.buildings.structure(creature.target_id)
                if creature.target_id is not None
                else None
            )
            if structure is None:
                creature.state = "searching"
                creature.target_id = None
            elif creature.attack_cooldown <= 0:
                events.append(
                    WildlifeEvent(
                        "structure_damage",
                        creature.instance_id,
                        definition.name,
                        max(1.0, definition.damage),
                        creature.target_id,
                    )
                )
                creature.attack_cooldown = definition.attack_cooldown
        elif creature.state == "fleeing":
            self._flee(creature, definition, dt)
        elif creature.state == "hunting":
            self._hunt_prey(creature, definition, dt)
        elif creature.state == "returning":
            if self._move_toward(
                creature, creature.home_x, creature.home_y, definition.speed, dt
            ):
                creature.state = "idle"
                creature.state_time = 0.0
                creature.threatened = False
        elif creature.state in ("eating", "drinking"):
            if (
                creature.state == "drinking"
                and creature.target_x is not None
                and creature.target_y is not None
                and math.hypot(
                    creature.x - creature.target_x,
                    creature.y - creature.target_y,
                ) > 14
            ):
                self._move_toward(
                    creature,
                    creature.target_x,
                    creature.target_y,
                    definition.speed * 0.6,
                    dt,
                )
            elif creature.state_time >= 2.5:
                creature.state = "wandering"
                creature.target_x = None
                creature.target_y = None
                creature.state_time = 0.0
        elif creature.state == "wandering":
            if creature.target_x is None or creature.target_y is None:
                self._choose_wander_target(creature, definition)
            if creature.target_x is not None and creature.target_y is not None:
                reached = self._move_toward(
                    creature, creature.target_x, creature.target_y, definition.speed * 0.55, dt
                )
                if reached or creature.state_time > 5.0:
                    creature.state = "idle"
                    creature.target_x = None
                    creature.target_y = None
                    creature.state_time = 0.0
        else:
            self._predator_hunting(creature, definition)
            if creature.state == "idle" and creature.state_time >= 2.0:
                rng = self._actor_rng(creature)
                creature.state_time = 0.0
                choice = rng.random()
                if choice < 0.62:
                    creature.state = "wandering"
                    self._choose_wander_target(creature, definition, rng)
                elif choice < 0.81:
                    creature.state = "eating"
                elif choice < 0.9:
                    water = self._find_water(creature.x, creature.y)
                    if water is not None:
                        creature.state = "drinking"
                        creature.target_x, creature.target_y = water
                else:
                    creature.state = "idle"

    def _hear_noise(
        self, creature: Creature, definition: CreatureDefinition
    ) -> None:
        if definition.hearing_range <= 0:
            return
        heard = [
            noise
            for noise in self._noises
            if math.hypot(noise.x - creature.x, noise.y - creature.y)
            <= min(noise.radius, definition.hearing_range)
        ]
        if not heard:
            return
        noise = min(
            heard,
            key=lambda item: math.hypot(item.x - creature.x, item.y - creature.y),
        )
        if definition.aggression == "flee":
            creature.state = "fleeing"
            creature.target_x, creature.target_y = noise.x, noise.y
        else:
            creature.state = "searching"
            creature.last_seen_x, creature.last_seen_y = noise.x, noise.y
            creature.tracking_remaining = float(WILDLIFE_SETTINGS["search_seconds"])
        creature.state_time = 0.0

    def _flee(
        self, creature: Creature, definition: CreatureDefinition, dt: float
    ) -> None:
        source_x = creature.target_x
        source_y = creature.target_y
        if source_x is None or source_y is None:
            source_x, source_y = creature.last_seen_x, creature.last_seen_y
        if source_x is None or source_y is None:
            creature.state = "returning"
            return
        dx, dy = creature.x - source_x, creature.y - source_y
        length = max(1.0, math.hypot(dx, dy))
        target_x = creature.x + dx / length * max(definition.flee_range, 96)
        target_y = creature.y + dy / length * max(definition.flee_range, 96)
        self._move_toward(creature, target_x, target_y, definition.speed * 1.55, dt)
        if creature.state_time >= 3.2:
            creature.state = "returning"
            creature.state_time = 0.0
            creature.target_x = None
            creature.target_y = None

    def _predator_hunting(
        self, creature: Creature, definition: CreatureDefinition
    ) -> None:
        if not definition.hunts_prey or creature.hunger < 0.72:
            return
        prey = [
            other
            for other in self.creatures.values()
            if other.instance_id != creature.instance_id
            and other.state != "dead"
            and CREATURES[other.species].behavior in ("passive", "aquatic")
            and math.hypot(other.x - creature.x, other.y - creature.y) <= 220
        ]
        if not prey:
            return
        target = min(
            prey,
            key=lambda other: math.hypot(other.x - creature.x, other.y - creature.y),
        )
        creature.state = "hunting"
        creature.target_id = target.instance_id
        creature.target_x, creature.target_y = target.x, target.y
        creature.state_time = 0.0

    def _hunt_prey(
        self, creature: Creature, definition: CreatureDefinition, dt: float
    ) -> None:
        prey = (
            self.creatures.get(creature.target_id)
            if creature.target_id is not None
            else None
        )
        if prey is None or prey.state == "dead":
            creature.state = "returning"
            creature.target_id = None
            return
        creature.target_x, creature.target_y = prey.x, prey.y
        if math.hypot(prey.x - creature.x, prey.y - creature.y) <= 22:
            self._kill_creature(prey)
            creature.state = "eating"
            creature.state_time = 0.0
            creature.hunger = 0.0
            creature.target_id = None
            creature.target_x = None
            creature.target_y = None
        else:
            self._move_toward(creature, prey.x, prey.y, definition.speed, dt)

    def _choose_wander_target(
        self,
        creature: Creature,
        definition: CreatureDefinition,
        rng: random.Random | None = None,
    ) -> None:
        picker = rng or self._actor_rng(creature)
        radius = 118 if definition.spawn_source == "water" else 160
        for _attempt in range(4):
            angle = picker.random() * math.tau
            distance = picker.uniform(30, radius)
            x = creature.home_x + math.cos(angle) * distance
            y = creature.home_y + math.sin(angle) * distance
            if definition.spawn_source == "water":
                if self.world.terrain_at(x, y) != "water":
                    continue
            elif not definition.flying and self.world.terrain_at(x, y) == "water":
                continue
            creature.target_x, creature.target_y = x, y
            return
        creature.target_x, creature.target_y = creature.home_x, creature.home_y

    def _find_water(self, x: float, y: float) -> tuple[float, float] | None:
        for radius in (64, 128, 192):
            for y_offset in range(-radius, radius + 1, 32):
                for x_offset in range(-radius, radius + 1, 32):
                    target_x, target_y = x + x_offset, y + y_offset
                    if self.world.terrain_at(target_x, target_y) == "water":
                        return target_x, target_y
        return None

    def _move_toward(
        self,
        creature: Creature,
        target_x: float,
        target_y: float,
        speed: float,
        dt: float,
    ) -> bool:
        dx, dy = target_x - creature.x, target_y - creature.y
        distance = math.hypot(dx, dy)
        if distance <= 5:
            return True
        direction_x, direction_y = dx / distance, dy / distance
        creature.facing_x, creature.facing_y = direction_x, direction_y
        rotations = (0.0, 0.6, -0.6, 1.2, -1.2, math.pi)
        definition = CREATURES[creature.species]
        for angle in rotations:
            cosine, sine = math.cos(angle), math.sin(angle)
            move_x = (direction_x * cosine - direction_y * sine) * min(speed * dt, distance)
            move_y = (direction_x * sine + direction_y * cosine) * min(speed * dt, distance)
            new_x, new_y = creature.x + move_x, creature.y + move_y
            rect = pygame.Rect(round(new_x - 7), round(new_y - 5), 14, 10)
            if definition.spawn_source == "water":
                if self.world.terrain_at(new_x, new_y) != "water":
                    continue
                blocked = any(
                    (collider := self.buildings.collider_for(state)).width
                    and collider.colliderect(rect)
                    for state in self.buildings.structures_near(new_x, new_y, 32)
                )
            elif definition.flying:
                blocked = False
            else:
                blocked = bool(self.buildings.colliders_near(rect))
            if blocked:
                continue
            creature.x, creature.y = new_x, new_y
            return math.hypot(target_x - new_x, target_y - new_y) <= 5
        return False

    def _has_line_of_sight(
        self, start_x: float, start_y: float, end_x: float, end_y: float
    ) -> bool:
        bounds = pygame.Rect(
            round(min(start_x, end_x)),
            round(min(start_y, end_y)),
            max(1, round(abs(end_x - start_x))),
            max(1, round(abs(end_y - start_y))),
        )
        for obstacle in self.buildings.colliders_near(bounds):
            if obstacle.clipline(
                (round(start_x), round(start_y)),
                (round(end_x), round(end_y)),
            ):
                return False
        return True

    def _blocking_structure(
        self, creature: Creature, target_x: float, target_y: float
    ) -> dict[str, object] | None:
        for state in self.buildings.structures_near(
            creature.x, creature.y, 112
        ):
            definition = STRUCTURES[str(state["type"])]
            collider = self.buildings.collider_for(state)
            if (
                definition.blocks_movement
                and collider.width
                and collider.clipline(
                    (round(creature.x), round(creature.y)),
                    (round(target_x), round(target_y)),
                )
            ):
                return state
        return None

    def _alert_pack(
        self, creature: Creature, player_x: float, player_y: float
    ) -> None:
        radius = CREATURES[creature.species].pack_radius
        if radius <= 0:
            return
        for ally in self.creatures.values():
            if (
                ally.instance_id != creature.instance_id
                and ally.species == creature.species
                and ally.state != "dead"
                and math.hypot(ally.x - creature.x, ally.y - creature.y) <= radius
            ):
                ally.last_seen_x, ally.last_seen_y = player_x, player_y
                ally.tracking_remaining = float(WILDLIFE_SETTINGS["search_seconds"])
                ally.target_x, ally.target_y = player_x, player_y
                ally.state = "chasing"
                ally.state_time = 0.0

    def _actor_rng(self, creature: Creature) -> random.Random:
        return random.Random(
            self._stable_id(creature.instance_id)
            ^ self.seed
            ^ creature.ai_steps
        )

    def _kill_creature(self, creature: Creature) -> None:
        if creature.state == "dead":
            return
        creature.health = 0.0
        creature.state = "dead"
        creature.state_time = 0.0
        creature.remains_remaining = float(WILDLIFE_SETTINGS["remains_seconds"])
        rng = random.Random(self._stable_id(creature.instance_id) ^ self.seed)
        creature.loot = {}
        for rule in CREATURES[creature.species].loot:
            if rng.random() > rule.chance:
                continue
            quantity = rng.randint(rule.minimum, rule.maximum)
            creature.loot[rule.item_id] = (
                creature.loot.get(rule.item_id, 0) + quantity
            )

    def strike(
        self,
        x: float,
        y: float,
        facing: tuple[float, float],
        damage: float,
        attack_range: float | None = None,
        target_id: str | None = None,
        use_cooldown: bool = True,
        knockback: float = 0.0,
    ) -> HuntResult:
        if (
            not all(self._finite(value) for value in (x, y, damage))
            or damage <= 0
            or not self._finite(knockback)
            or knockback < 0
        ):
            raise ValueError("Wildlife attack values must be finite and positive")
        radius = float(
            WILDLIFE_SETTINGS["player_attack_range"]
            if attack_range is None
            else attack_range
        )
        if not self._finite(radius) or radius <= 0:
            raise ValueError("Player attack range must be finite and positive")
        if use_cooldown and self._player_attack_cooldown > 0:
            return HuntResult(None, 0.0, False, "You need a moment before attacking again")
        fx, fy = facing
        if not all(self._finite(value) for value in (fx, fy)):
            raise ValueError("Player facing must be finite")
        candidates = []
        for creature in self.creatures.values():
            if creature.state == "dead" or (
                target_id is not None and creature.instance_id != target_id
            ):
                continue
            dx, dy = creature.x - x, creature.y - y
            distance = math.hypot(dx, dy)
            if distance > radius:
                continue
            if distance > 0 and (dx * fx + dy * fy) / distance < -0.25:
                continue
            if not self._has_line_of_sight(x, y, creature.x, creature.y):
                continue
            candidates.append((distance, creature))
        if not candidates:
            return HuntResult(None, 0.0, False, "No wildlife within reach")
        _distance, target = min(candidates, key=lambda item: item[0])
        applied = min(damage, target.health)
        target.health -= applied
        if use_cooldown:
            self._player_attack_cooldown = float(
                WILDLIFE_SETTINGS["player_attack_cooldown"]
            )
        target.threatened = True
        target.last_seen_x, target.last_seen_y = x, y
        target.tracking_remaining = float(WILDLIFE_SETTINGS["search_seconds"])
        definition = CREATURES[target.species]
        if target.health <= 0:
            self._kill_creature(target)
            return HuntResult(
                target, applied, True, f"Hunted {definition.name}"
            )
        if knockback > 0:
            self._knockback(target, x, y, knockback)
        target.state = "stunned"
        target.stun_remaining = 0.22
        target.attack_windup_remaining = 0.0
        target.target_x, target.target_y = x, y
        target.state_time = 0.0
        return HuntResult(target, applied, False, f"Hit {definition.name}")

    def _knockback(
        self, creature: Creature, source_x: float, source_y: float, distance: float
    ) -> None:
        dx, dy = creature.x - source_x, creature.y - source_y
        length = math.hypot(dx, dy)
        if length == 0:
            return
        dx, dy = dx / length, dy / length
        creature.facing_x, creature.facing_y = dx, dy
        rect = pygame.Rect(round(creature.x - 8), round(creature.y - 6), 16, 12)
        creature.x += dx * distance
        rect.centerx = round(creature.x)
        if any(rect.colliderect(item) for item in self.buildings.colliders_near(rect)):
            creature.x -= dx * distance
        creature.y += dy * distance
        rect.centery = round(creature.y)
        if any(rect.colliderect(item) for item in self.buildings.colliders_near(rect)):
            creature.y -= dy * distance

    def spawn_boss_adds(
        self,
        boss_id: str,
        x: float,
        y: float,
        species: str,
        count: int,
        summon_index: int = 0,
    ) -> int:
        if (
            not isinstance(boss_id, str)
            or not self._finite(x)
            or not self._finite(y)
            or species not in CREATURES
            or isinstance(count, bool)
            or not isinstance(count, int)
            or not 0 <= count <= 8
            or isinstance(summon_index, bool)
            or not isinstance(summon_index, int)
            or summon_index < 0
        ):
            raise ValueError("Invalid boss summon request")
        definition = CREATURES[species]
        added = 0
        for index in range(count):
            if len(self.creatures) >= int(WILDLIFE_SETTINGS["max_active"]):
                break
            angle = (summon_index * 2.4 + index * math.tau / max(1, count))
            px = x + math.cos(angle) * 76
            py = y + math.sin(angle) * 76
            instance_id = (
                f"animal:{species}:boss:{boss_id}:{summon_index}:{index}"
            )
            if (
                instance_id in self.creatures
                or instance_id in self.removed_ids
                or not self._valid_spawn(px, py, definition)
            ):
                continue
            biome = self.world.biome_at(px, py).name.lower()
            self.creatures[instance_id] = Creature(
                instance_id, species, px, py, px, py, biome,
                definition.health, state="chasing", threatened=True,
                last_seen_x=x, last_seen_y=y,
                tracking_remaining=float(WILDLIFE_SETTINGS["search_seconds"]),
                target_x=x, target_y=y,
            )
            added += 1
        return added

    def harvest_nearby(
        self, x: float, y: float, inventory: Inventory, radius: float = 72
    ) -> tuple[bool, str, dict[str, int]] | None:
        remains = [
            creature
            for creature in self.creatures.values()
            if creature.state == "dead"
            and math.hypot(creature.x - x, creature.y - y) <= radius
            and self._has_line_of_sight(x, y, creature.x, creature.y)
        ]
        if not remains:
            return None
        creature = min(
            remains, key=lambda actor: math.hypot(actor.x - x, actor.y - y)
        )
        definition = CREATURES[creature.species]
        if not creature.loot:
            return False, f"{definition.name} has no useful remains", {}
        if not inventory.add_many(creature.loot):
            return False, "Inventory full - remains were not harvested", {}
        collected = creature.loot.copy()
        creature.loot.clear()
        self._remove_creature(creature.instance_id, remember=True)
        return True, f"Harvested {definition.name}", collected

    def _remove_creature(self, instance_id: str, remember: bool) -> None:
        self.creatures.pop(instance_id, None)
        if remember:
            self.spawn_cooldowns.pop(instance_id, None)
            self.removed_ids.add(instance_id)
        else:
            self.spawn_cooldowns[instance_id] = float(
                WILDLIFE_SETTINGS["spawn_cooldown_seconds"]
            )

    def threatening_nearby(self, x: float, y: float, radius: float) -> bool:
        return any(
            creature.state != "dead"
            and math.hypot(creature.x - x, creature.y - y) <= radius
            and (
                CREATURES[creature.species].aggression in ("hostile", "aggressive")
                or creature.threatened
                or creature.state in (
                    "chasing",
                    "charging",
                    "attacking",
                    "attacking_structure",
                )
            )
            for creature in self.creatures.values()
        )

    def interaction_prompt(self, x: float, y: float) -> str | None:
        nearby = [
            creature
            for creature in self.creatures.values()
            if math.hypot(creature.x - x, creature.y - y) <= 82
        ]
        if not nearby:
            return None
        creature = min(
            nearby, key=lambda actor: math.hypot(actor.x - x, actor.y - y)
        )
        definition = CREATURES[creature.species]
        if creature.state == "dead":
            return f"E harvest {definition.name}"
        if definition.attack_range:
            return f"SPACE defend from {definition.name}"
        return f"SPACE hunt {definition.name}"

    def nearby_for_audio(self, x: float, y: float) -> list[Creature]:
        radius = float(WILDLIFE_SETTINGS["active_radius"]) * 0.55
        return [
            creature
            for creature in self.creatures.values()
            if creature.state != "dead"
            and math.hypot(creature.x - x, creature.y - y) <= radius
        ]

    def _draw_creature(
        self, surface: pygame.Surface, camera: object, creature: Creature
    ) -> None:
        screen_x, screen_y = camera.world_to_screen(creature.x, creature.y)
        definition = CREATURES[creature.species]
        bob = int(creature.animation_time * (12 if creature.state != "idle" else 5)) % 2
        color = {
            "deer": (151, 105, 62),
            "rabbit": (189, 181, 158),
            "bird": (92, 103, 87),
            "fish": (97, 167, 192),
            "wolf": (116, 123, 126),
            "bear": (94, 67, 51),
            "wild_boar": (117, 84, 61),
            "fox": (193, 107, 55),
            "goat": (205, 193, 162),
            "frog": (83, 151, 73),
            "lizard": (138, 151, 91),
            "eagle": (83, 75, 64),
            "heron": (190, 190, 171),
            "forest_monster": (88, 111, 82),
            "cave_creature": (94, 94, 109),
            "night_creature": (89, 71, 113),
        }[creature.species]
        if creature.state == "dead":
            pygame.draw.ellipse(
                surface, (51, 42, 38), (screen_x - 9, screen_y - 3, 18, 7)
            )
            pygame.draw.ellipse(
                surface, color, (screen_x - 8, screen_y - 4, 16, 7)
            )
            pygame.draw.circle(
                surface, (219, 177, 129), (screen_x + 7, screen_y - 1), 2
            )
            return
        y_offset = (
            bob
            if creature.state in ("wandering", "fleeing", "chasing", "charging")
            else 0
        )
        pygame.draw.ellipse(
            surface, (39, 49, 39), (screen_x - 10, screen_y + 3, 20, 6)
        )
        if creature.species in ("bird", "eagle", "heron"):
            pygame.draw.ellipse(
                surface, color, (screen_x - 8, screen_y - 5 - y_offset, 16, 8)
            )
            pygame.draw.polygon(
                surface,
                (219, 192, 112),
                (
                    (screen_x + 6, screen_y - 3 - y_offset),
                    (screen_x + 12, screen_y - 1 - y_offset),
                    (screen_x + 6, screen_y + y_offset),
                ),
            )
            pygame.draw.line(
                surface,
                (225, 213, 167),
                (screen_x - 3, screen_y - 2 - y_offset),
                (screen_x + 3, screen_y - 6 - y_offset),
                2,
            )
            pygame.draw.line(
                surface,
                (225, 213, 167),
                (screen_x - 3, screen_y - 2 - y_offset),
                (screen_x + 3, screen_y + 2 - y_offset),
                2,
            )
        elif creature.species == "fish":
            pygame.draw.ellipse(
                surface, color, (screen_x - 8, screen_y - 4, 16, 8)
            )
            pygame.draw.polygon(
                surface,
                (180, 213, 204),
                ((screen_x - 7, screen_y), (screen_x - 13, screen_y - 5),
                 (screen_x - 13, screen_y + 5)),
            )
            pygame.draw.circle(surface, (25, 38, 39), (screen_x + 4, screen_y - 1), 1)
        else:
            pygame.draw.ellipse(
                surface,
                color,
                (screen_x - 8, screen_y - 5 - y_offset, 16, 10),
            )
            head_x = screen_x + (6 if creature.facing_x >= 0 else -6)
            pygame.draw.circle(
                surface, color, (head_x, screen_y - 5 - y_offset), 4
            )
            leg_offset = bob
            for leg_x in (screen_x - 5, screen_x + 3):
                pygame.draw.line(
                    surface,
                    (70, 56, 43),
                    (leg_x, screen_y + 2 - y_offset),
                    (leg_x + leg_offset, screen_y + 7 - y_offset),
                    2,
                )
            if creature.species == "rabbit":
                pygame.draw.line(
                    surface, color, (head_x - 1, screen_y - 8 - y_offset),
                    (head_x - 3, screen_y - 13 - y_offset), 2,
                )
                pygame.draw.line(
                    surface, color, (head_x + 2, screen_y - 8 - y_offset),
                    (head_x + 4, screen_y - 13 - y_offset), 2,
                )
        if definition.aggression in ("hostile", "aggressive") or creature.threatened:
            marker = (245, 91, 75) if definition.aggression == "hostile" else (238, 164, 73)
            pygame.draw.polygon(
                surface,
                marker,
                ((screen_x, screen_y - 17), (screen_x - 4, screen_y - 11),
                 (screen_x + 4, screen_y - 11)),
            )
            pygame.draw.rect(surface, (255, 232, 197), (screen_x - 1, screen_y - 15, 2, 3))
            health_bar = pygame.Rect(screen_x - 13, screen_y - 24, 26, 3)
            pygame.draw.rect(surface, (39, 38, 35), health_bar)
            pygame.draw.rect(
                surface,
                (189, 70, 66),
                (
                    health_bar.x,
                    health_bar.y,
                    round(
                        health_bar.width
                        * max(0.0, creature.health)
                        / definition.health
                    ),
                    health_bar.height,
                ),
            )
        if creature.attack_windup_remaining > 0:
            pygame.draw.circle(surface, (248, 178, 92), (screen_x, screen_y), 18, 1)

    def draw(self, surface: pygame.Surface, camera: object) -> None:
        view = camera.view_rect.inflate(TILE_SIZE * 2, TILE_SIZE * 2)
        for creature in self.creatures.values():
            if view.collidepoint(round(creature.x), round(creature.y)):
                self._draw_creature(surface, camera, creature)

