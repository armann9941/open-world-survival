from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from src.environment import Weather, WeatherSystem
from src.equipment import EquipmentSystem
from src.player import Player
from src.resources import ResourceDefinition
from src.world import World


@dataclass(frozen=True)
class SurvivalConfig:
    day_length_seconds: float
    time_speed: float
    hunger_drain_per_second: float
    thirst_drain_per_second: float
    starvation_damage_per_second: float
    dehydration_damage_per_second: float
    health_regeneration_per_second: float
    stamina_max: float
    sprint_stamina_per_second: float
    stamina_regeneration_per_second: float
    temperature_adjustment_per_second: float
    cold_damage_threshold_c: float
    heat_damage_threshold_c: float
    temperature_damage_per_degree: float
    respawn_delay_seconds: float
    sleep_hours: float
    sleep_hunger_cost_per_second: float
    sleep_thirst_cost_per_second: float


def _load_config() -> SurvivalConfig:
    path = Path(__file__).resolve().parent.parent / "data" / "survival.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    numeric = {
        key: data.get(key)
        for key in (
            "day_length_seconds",
            "time_speed",
            "hunger_drain_per_second",
            "thirst_drain_per_second",
            "starvation_damage_per_second",
            "dehydration_damage_per_second",
            "health_regeneration_per_second",
            "stamina_max",
            "sprint_stamina_per_second",
            "stamina_regeneration_per_second",
            "temperature_adjustment_per_second",
            "cold_damage_threshold_c",
            "heat_damage_threshold_c",
            "temperature_damage_per_degree",
            "respawn_delay_seconds",
            "sleep_hours",
            "sleep_hunger_cost_per_second",
            "sleep_thirst_cost_per_second",
        )
    }
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        for value in numeric.values()
    ):
        raise ValueError(f"Invalid survival configuration: {path}")
    for key in numeric.keys() - {
        "cold_damage_threshold_c",
        "heat_damage_threshold_c",
    }:
        if numeric[key] <= 0:
            raise ValueError(f"Survival setting must be positive: {key}")
    return SurvivalConfig(**numeric)


SURVIVAL_CONFIG = _load_config()


class SurvivalSystem:
    """Needs, climate, time, damage, sleep, and respawn for one player."""

    def __init__(
        self,
        player: Player,
        world: World,
        equipment: EquipmentSystem,
        seed: int,
        saved_state: dict[str, object] | None = None,
    ) -> None:
        self.player = player
        self.world = world
        self.equipment = equipment
        self.seed = seed
        state = saved_state or {}
        self.day = self._saved_integer(state, "day", 1, minimum=1)
        self.time_hours = self._saved_number(state, "time_hours", 8.0)
        if not 0 <= self.time_hours < 24:
            raise ValueError("Saved time must be in the range 0 through 24")
        self.player.stamina = self._saved_number(
            state, "stamina", SURVIVAL_CONFIG.stamina_max
        )
        self.player.temperature_c = self._saved_finite_number(
            state, "temperature_c", float(world.biome_at(player.x, player.y).temperature_c)
        )
        self.weather_system = WeatherSystem(
            world, player, seed, state.get("weather")
        )
        dead = state.get("dead", False)
        if not isinstance(dead, bool):
            raise ValueError("Invalid saved death state")
        self.player.dead = dead
        self.respawn_remaining = self._saved_number(state, "respawn_remaining", 0.0)
        self.buffs: dict[str, dict[str, float]] = {}
        saved_buffs = state.get("buffs", {})
        if not isinstance(saved_buffs, dict):
            raise ValueError("Invalid saved survival buffs")
        for name, buff in saved_buffs.items():
            if (
                not isinstance(name, str)
                or not isinstance(buff, dict)
                or not self._valid_nonnegative_number(buff.get("remaining"))
                or not self._valid_nonnegative_number(buff.get("multiplier"))
                or buff["multiplier"] <= 0
            ):
                raise ValueError(f"Invalid saved survival buff: {name}")
            self.buffs[name] = {
                "remaining": float(buff["remaining"]),
                "multiplier": float(buff["multiplier"]),
            }
        self._active_warnings: set[str] = set()
        self.last_damage_source = ""
        self.player.max_health = 100.0
        self.player.max_hunger = 100.0
        self.player.max_thirst = 100.0
        self.player.max_stamina = SURVIVAL_CONFIG.stamina_max
        self.player.health = min(self.player.max_health, max(0.0, player.health))
        self.player.hunger = min(self.player.max_hunger, max(0.0, player.hunger))
        self.player.thirst = min(self.player.max_thirst, max(0.0, player.thirst))
        self.player.stamina = min(self.max_stamina, max(0.0, self.player.stamina))

    @property
    def max_stamina(self) -> float:
        return SURVIVAL_CONFIG.stamina_max + self.equipment.bonus("stamina_max")

    @property
    def can_sprint(self) -> bool:
        return not self.player.dead and self.player.stamina > 0.5

    @property
    def gathering_efficiency(self) -> float:
        return 0.72 if self.player.stamina <= 10 else 1.0

    @property
    def weather(self) -> Weather:
        return self.weather_system.weather

    @property
    def time_label(self) -> str:
        hour = int(self.time_hours)
        minute = int((self.time_hours - hour) * 60)
        return f"Day {self.day}  {hour:02d}:{minute:02d}"

    @property
    def phase_label(self) -> str:
        if 5 <= self.time_hours < 7:
            return "Dawn"
        if 7 <= self.time_hours < 11:
            return "Morning"
        if 11 <= self.time_hours < 15:
            return "Noon"
        if 15 <= self.time_hours < 18:
            return "Evening"
        if 18 <= self.time_hours < 20:
            return "Dusk"
        return "Night"

    def update(
        self,
        dt: float,
        sprinting: bool,
        near_campfire: bool = False,
        sheltered: bool = False,
    ) -> list[str]:
        if not math.isfinite(dt) or dt < 0:
            raise ValueError("Survival delta time must be finite and nonnegative")
        if self.player.dead:
            self.respawn_remaining = max(0.0, self.respawn_remaining - dt)
            if self.respawn_remaining == 0:
                self._respawn()
                return ["You recovered at the starting camp"]
            return []
        if dt == 0:
            return []

        self._advance_clock(dt)
        self.weather_system.update(dt)
        config = SURVIVAL_CONFIG
        self.player.max_stamina = self.max_stamina
        self.player.stamina = min(self.max_stamina, self.player.stamina)
        if sprinting and self.can_sprint:
            self.player.stamina = max(
                0.0,
                self.player.stamina - config.sprint_stamina_per_second * dt,
            )
        else:
            stamina_regen = (
                config.stamina_regeneration_per_second
                + self.equipment.bonus("stamina_regeneration")
            ) * self._buff_multiplier("stamina_regeneration")
            self.player.stamina = min(
                self.max_stamina, self.player.stamina + stamina_regen * dt
            )

        self.player.hunger = max(
            0.0, self.player.hunger - config.hunger_drain_per_second * dt
        )
        ambient = self.ambient_temperature(near_campfire, sheltered)
        thirst_rate = config.thirst_drain_per_second * self.weather.thirst_multiplier
        if ambient >= 30:
            thirst_rate *= 1.35
        self.player.thirst = max(0.0, self.player.thirst - thirst_rate * dt)
        self.player.temperature_c += (
            ambient - self.player.temperature_c
        ) * min(1.0, config.temperature_adjustment_per_second * dt)
        self._update_buffs(dt)

        events: list[str] = []
        if self.player.hunger <= 0:
            self._raw_damage(config.starvation_damage_per_second * dt, "starvation")
        if self.player.thirst <= 0:
            self._raw_damage(config.dehydration_damage_per_second * dt, "dehydration")
        thermal_hazard = self._thermal_damage_rate()
        if sheltered:
            thermal_hazard *= 0.25
        if thermal_hazard > 0:
            self._raw_damage(thermal_hazard * dt, "exposure")
        elif (
            self.player.health < self.player.max_health
            and self.player.hunger >= 50
            and self.player.thirst >= 50
            and self.player.hunger > 0
            and self.player.thirst > 0
        ):
            self.player.health = min(
                self.player.max_health,
                self.player.health + config.health_regeneration_per_second * dt,
            )
        if self.player.dead:
            events.append("You died - respawning soon")
        events.extend(self._warning_transitions(near_campfire, sheltered))
        return events

    def consume(self, item: ResourceDefinition) -> tuple[bool, str]:
        effects = item.effects or {}
        if not item.consumable or not effects and not item.buffs:
            return False, f"{item.display_name} cannot be used"
        changed = False
        for stat, amount in effects.items():
            if stat == "health":
                if amount < 0:
                    self._raw_damage(-amount, f"{item.display_name}")
                    changed = True
                elif self.player.health < self.player.max_health:
                    self.player.health = min(self.player.max_health, self.player.health + amount)
                    changed = True
            elif stat == "hunger":
                if amount < 0 or self.player.hunger < self.player.max_hunger:
                    self.player.hunger = min(
                        self.player.max_hunger,
                        max(0.0, self.player.hunger + amount),
                    )
                    changed = True
            elif stat == "thirst":
                if amount < 0 or self.player.thirst < self.player.max_thirst:
                    self.player.thirst = min(
                        self.player.max_thirst,
                        max(0.0, self.player.thirst + amount),
                    )
                    changed = True
            elif stat == "stamina":
                if amount < 0 or self.player.stamina < self.max_stamina:
                    self.player.stamina = min(
                        self.max_stamina, max(0.0, self.player.stamina + amount)
                    )
                    changed = True
        for name, values in (item.buffs or {}).items():
            duration = float(values["seconds"])
            multiplier = float(values["multiplier"])
            self.buffs[name] = {"remaining": duration, "multiplier": multiplier}
            changed = True
        if not changed:
            return False, "You do not need that right now"
        return True, f"Used {item.display_name}"

    def drink(self, thirst_points: float) -> bool:
        if (
            not self._valid_nonnegative_number(thirst_points)
            or thirst_points <= 0
        ):
            raise ValueError("Drink amount must be a positive finite number")
        if self.player.dead:
            return False
        previous = self.player.thirst
        self.player.thirst = min(
            self.player.max_thirst, previous + thirst_points
        )
        return self.player.thirst > previous

    def apply_damage(
        self,
        amount: float,
        source: str = "enemy",
        protection_override: float | None = None,
    ) -> float:
        if not math.isfinite(amount) or amount < 0:
            raise ValueError("Damage must be finite and nonnegative")
        if protection_override is not None and (
            isinstance(protection_override, bool)
            or not isinstance(protection_override, (int, float))
            or not math.isfinite(protection_override)
            or protection_override < 0
        ):
            raise ValueError("Protection must be finite and nonnegative")
        if self.player.dead or amount == 0:
            return 0.0
        protection = (
            self.equipment.bonus("protection")
            if protection_override is None
            else protection_override
        )
        reduced = amount * (1.0 - min(0.7, protection / (protection + 20.0)))
        self._raw_damage(reduced, source)
        return reduced

    def sleep(
        self,
        near_campfire: bool,
        enemies_nearby: bool,
    ) -> tuple[bool, str]:
        if self.player.dead:
            return False, "You cannot sleep while incapacitated"
        if enemies_nearby:
            return False, "It is too dangerous to sleep nearby"
        if not near_campfire:
            return False, "You need a nearby campfire or shelter to sleep"
        if 6 <= self.time_hours < 20:
            return False, "You can only sleep at night"

        seconds = (
            SURVIVAL_CONFIG.day_length_seconds
            * SURVIVAL_CONFIG.sleep_hours
            / (24 * SURVIVAL_CONFIG.time_speed)
        )
        self._advance_clock(seconds)
        self.weather_system.update(seconds)
        hunger_before = self.player.hunger
        thirst_before = self.player.thirst
        self.player.hunger = max(
            0.0,
            self.player.hunger
            - SURVIVAL_CONFIG.sleep_hunger_cost_per_second * seconds,
        )
        self.player.thirst = max(
            0.0,
            self.player.thirst
            - SURVIVAL_CONFIG.sleep_thirst_cost_per_second * seconds,
        )
        if self.player.hunger == 0:
            empty_seconds = max(
                0.0,
                seconds - hunger_before / SURVIVAL_CONFIG.sleep_hunger_cost_per_second,
            )
            self._raw_damage(
                SURVIVAL_CONFIG.starvation_damage_per_second * empty_seconds,
                "starvation",
            )
        if self.player.thirst == 0:
            empty_seconds = max(
                0.0,
                seconds - thirst_before / SURVIVAL_CONFIG.sleep_thirst_cost_per_second,
            )
            self._raw_damage(
                SURVIVAL_CONFIG.dehydration_damage_per_second * empty_seconds,
                "dehydration",
            )
        if self.player.dead:
            return False, "You became too weak during the night"

        self._update_buffs(seconds)
        self.player.stamina = self.max_stamina
        healing = 28.0 if self.player.hunger >= 25 and self.player.thirst >= 25 else 8.0
        self.player.health = min(self.player.max_health, self.player.health + healing)
        self.player.temperature_c = max(
            self.player.temperature_c,
            18.0 - self.equipment.bonus("temperature_protection"),
        )
        return True, f"Rested until {self.time_label}"

    def ambient_temperature(
        self, near_campfire: bool = False, sheltered: bool = False
    ) -> float:
        solar = 7.0 * math.cos((self.time_hours - 14.0) * math.pi / 12.0)
        exposure = 0.15 if sheltered else 1.0
        base_temperature = (
            self.world.biome_at(self.player.x, self.player.y).temperature_c
            + solar
        )
        wind_chill = (
            self.weather.wind_strength * 5.0 * exposure
            if base_temperature < 20
            else 0.0
        )
        ambient = (
            base_temperature
            + self.weather.temperature_offset_c * exposure
            - wind_chill
        )
        if near_campfire and ambient < 18:
            ambient = 18.0
        return ambient

    def export_state(self) -> dict[str, object]:
        return {
            "day": self.day,
            "time_hours": self.time_hours,
            "temperature_c": self.player.temperature_c,
            "stamina": self.player.stamina,
            "dead": self.player.dead,
            "respawn_remaining": self.respawn_remaining,
            "weather": self.weather_system.export_state(),
            "buffs": {
                name: values.copy() for name, values in self.buffs.items()
            },
        }

    def _advance_clock(self, seconds: float) -> None:
        hours = (
            self.time_hours
            + seconds
            * 24
            * SURVIVAL_CONFIG.time_speed
            / SURVIVAL_CONFIG.day_length_seconds
        )
        elapsed_days = math.floor(hours / 24)
        self.day += elapsed_days
        self.time_hours = hours % 24

    def _thermal_damage_rate(self) -> float:
        protection = self.equipment.bonus("temperature_protection")
        cold_temperature = self.player.temperature_c + protection
        hot_temperature = self.player.temperature_c - protection * 0.5
        cold_degrees = max(0.0, SURVIVAL_CONFIG.cold_damage_threshold_c - cold_temperature)
        hot_degrees = max(0.0, hot_temperature - SURVIVAL_CONFIG.heat_damage_threshold_c)
        return max(cold_degrees, hot_degrees) * SURVIVAL_CONFIG.temperature_damage_per_degree

    def _raw_damage(self, amount: float, source: str) -> None:
        if self.player.dead or amount <= 0:
            return
        self.player.health = max(0.0, self.player.health - amount)
        self.last_damage_source = source
        if self.player.health == 0:
            self.player.dead = True
            self.respawn_remaining = SURVIVAL_CONFIG.respawn_delay_seconds

    def _respawn(self) -> None:
        self.player.x, self.player.y = 0.0, 0.0
        self.player.health = self.player.max_health * 0.6
        self.player.hunger = max(self.player.hunger, 40.0)
        self.player.thirst = max(self.player.thirst, 40.0)
        self.player.stamina = self.max_stamina
        self.player.temperature_c = self.world.biome_at(0, 0).temperature_c
        self.player.dead = False
        self.respawn_remaining = 0.0

    def _warning_transitions(
        self, near_campfire: bool, sheltered: bool = False
    ) -> list[str]:
        warnings: dict[str, tuple[bool, str]] = {
            "hunger": (
                self.player.hunger <= 20,
                "You are getting hungry" if self.player.hunger > 0 else "Starvation is hurting you",
            ),
            "thirst": (
                self.player.thirst <= 20,
                "You are getting thirsty" if self.player.thirst > 0 else "Dehydration is hurting you",
            ),
            "stamina": (self.player.stamina <= 15, "Stamina is low"),
            "cold": (
                self.player.temperature_c <= 0
                and self.player.temperature_c + self.equipment.bonus("temperature_protection")
                <= 0
                and not near_campfire
                and not sheltered,
                "You are dangerously cold",
            ),
            "heat": (
                self.player.temperature_c >= 40,
                "You are dangerously hot",
            ),
        }
        messages: list[str] = []
        active: set[str] = set()
        for key, (is_active, message) in warnings.items():
            if is_active:
                active.add(key)
                if key not in self._active_warnings:
                    messages.append(message)
        self._active_warnings = active
        return messages

    def _update_buffs(self, dt: float) -> None:
        expired = []
        for name, values in self.buffs.items():
            values["remaining"] -= dt
            if values["remaining"] <= 0:
                expired.append(name)
        for name in expired:
            del self.buffs[name]

    def _buff_multiplier(self, name: str) -> float:
        buff = self.buffs.get(name)
        return 1.0 if buff is None else buff["multiplier"]

    @staticmethod
    def _valid_nonnegative_number(value: object) -> bool:
        return (
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value)
            and value >= 0
        )

    @classmethod
    def _saved_number(
        cls, state: dict[str, object], key: str, default: float
    ) -> float:
        value = state.get(key, default)
        if not cls._valid_nonnegative_number(value):
            raise ValueError(f"Invalid saved survival value: {key}")
        return float(value)

    @staticmethod
    def _saved_finite_number(
        state: dict[str, object], key: str, default: float
    ) -> float:
        value = state.get(key, default)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"Invalid saved survival value: {key}")
        return float(value)

    @classmethod
    def _saved_integer(
        cls,
        state: dict[str, object],
        key: str,
        default: int,
        minimum: int,
    ) -> int:
        value = state.get(key, default)
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < minimum
        ):
            raise ValueError(f"Invalid saved survival value: {key}")
        return value
