from __future__ import annotations

from array import array
import json
import math
from dataclasses import dataclass
from pathlib import Path
import random

import pygame

from src.biomes import BIOMES
from src.world import World


WEATHER_IDS = {
    "clear",
    "cloudy",
    "light_rain",
    "heavy_rain",
    "thunderstorm",
    "snowfall",
    "blizzard",
    "fog",
    "sandstorm",
}
PRECIPITATION_TYPES = {"none", "rain", "snow", "fog", "sand"}
MAX_WEATHER_PARTICLES = 280
MAX_GROUND_PATCHES = 72


@dataclass(frozen=True)
class WeatherProfile:
    weather_id: str
    label: str
    temperature_offset_c: float
    thirst_multiplier: float
    precipitation: str
    intensity: float
    wind_strength: float
    visibility: float
    cloudiness: float
    duration_min_seconds: float
    duration_max_seconds: float


@dataclass(frozen=True)
class Weather:
    name: str
    label: str
    temperature_offset_c: float
    thirst_multiplier: float
    intensity: float
    wind_strength: float
    visibility: float
    rain_intensity: float
    snow_intensity: float
    sand_intensity: float
    fog_intensity: float
    cloudiness: float


def _finite_number(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


def _load_weather_config() -> tuple[
    dict[str, WeatherProfile], dict[str, dict[str, int]], float
]:
    path = Path(__file__).resolve().parent.parent / "data" / "weather.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid weather configuration: {path}")
    transition = data.get("transition_seconds")
    records = data.get("weather")
    biome_weights = data.get("biome_weights")
    if (
        not _finite_number(transition)
        or transition <= 0
        or not isinstance(records, dict)
        or set(records) != WEATHER_IDS
        or not isinstance(biome_weights, dict)
        or set(biome_weights) != set(BIOMES)
    ):
        raise ValueError(f"Invalid weather configuration: {path}")

    profiles: dict[str, WeatherProfile] = {}
    for weather_id, record in records.items():
        if not isinstance(record, dict):
            raise ValueError(f"Invalid weather definition: {weather_id}")
        label = record.get("label")
        precipitation = record.get("precipitation")
        numeric_keys = (
            "temperature_offset_c",
            "thirst_multiplier",
            "intensity",
            "wind_strength",
            "visibility",
            "cloudiness",
            "duration_min_seconds",
            "duration_max_seconds",
        )
        if (
            not isinstance(label, str)
            or not label
            or not isinstance(precipitation, str)
            or precipitation not in PRECIPITATION_TYPES
            or any(not _finite_number(record.get(key)) for key in numeric_keys)
            or record["thirst_multiplier"] <= 0
            or not 0 <= record["intensity"] <= 1
            or not 0 <= record["wind_strength"] <= 1
            or not 0 < record["visibility"] <= 1
            or not 0 <= record["cloudiness"] <= 1
            or record["duration_min_seconds"] <= 0
            or record["duration_max_seconds"] < record["duration_min_seconds"]
        ):
            raise ValueError(f"Invalid weather definition: {weather_id}")
        profiles[weather_id] = WeatherProfile(
            weather_id,
            label,
            float(record["temperature_offset_c"]),
            float(record["thirst_multiplier"]),
            precipitation,
            float(record["intensity"]),
            float(record["wind_strength"]),
            float(record["visibility"]),
            float(record["cloudiness"]),
            float(record["duration_min_seconds"]),
            float(record["duration_max_seconds"]),
        )

    parsed_weights: dict[str, dict[str, int]] = {}
    for biome_id, weights in biome_weights.items():
        if not isinstance(weights, dict) or not weights:
            raise ValueError(f"Invalid weather weights for biome: {biome_id}")
        if any(
            weather_id not in profiles
            or isinstance(weight, bool)
            or not isinstance(weight, int)
            or weight < 0
            for weather_id, weight in weights.items()
        ) or not any(weight > 0 for weight in weights.values()):
            raise ValueError(f"Invalid weather weights for biome: {biome_id}")
        parsed_weights[biome_id] = weights.copy()

    return profiles, parsed_weights, float(transition)


WEATHER_PROFILES, BIOME_WEATHER_WEIGHTS, WEATHER_TRANSITION_SECONDS = (
    _load_weather_config()
)


class WeatherSystem:
    """Seeded weather states driven by the existing survival clock."""

    def __init__(
        self,
        world: World,
        player: object,
        seed: int,
        saved_state: object | None = None,
    ) -> None:
        self.world = world
        self.player = player
        self.seed = seed
        if saved_state is None:
            biome = self._biome_id()
            weather_id = self._choose_weather(biome, 0)
            self._source_id = weather_id
            self._target_id = weather_id
            self._transition_elapsed = 0.0
            self._transition_duration = 0.0
            self._weather_remaining = self._choose_duration(weather_id, 0)
            self._target_duration = self._weather_remaining
            self._event_index = 0
        else:
            self.validate_state(saved_state)
            assert isinstance(saved_state, dict)
            self._source_id = str(saved_state["source_id"])
            self._target_id = str(saved_state["target_id"])
            self._weather_remaining = float(saved_state["weather_remaining"])
            self._transition_elapsed = float(saved_state["transition_elapsed"])
            self._transition_duration = float(saved_state["transition_duration"])
            self._target_duration = float(saved_state["target_duration"])
            self._event_index = int(saved_state["event_index"])
        self._ensure_biome_weather()

    @staticmethod
    def validate_state(state: object) -> None:
        required = {
            "source_id",
            "target_id",
            "weather_remaining",
            "transition_elapsed",
            "transition_duration",
            "target_duration",
            "event_index",
        }
        if (
            not isinstance(state, dict)
            or set(state) != required
            or not isinstance(state.get("source_id"), str)
            or state.get("source_id") not in WEATHER_PROFILES
            or not isinstance(state.get("target_id"), str)
            or state.get("target_id") not in WEATHER_PROFILES
            or any(
                not _finite_number(state.get(key))
                for key in (
                    "weather_remaining",
                    "transition_elapsed",
                    "transition_duration",
                    "target_duration",
                )
            )
            or state["weather_remaining"] < 0
            or state["transition_elapsed"] < 0
            or state["transition_duration"] < 0
            or state["target_duration"] <= 0
            or state["transition_elapsed"] > state["transition_duration"]
            or (
                state["transition_duration"] == 0
                and (
                    state["source_id"] != state["target_id"]
                    or state["transition_elapsed"] != 0
                )
            )
            or (
                state["transition_duration"] > 0
                and state["source_id"] == state["target_id"]
            )
            or isinstance(state.get("event_index"), bool)
            or not isinstance(state.get("event_index"), int)
            or state["event_index"] < 0
        ):
            raise ValueError("Invalid saved weather state")

    @property
    def transitioning(self) -> bool:
        return self._transition_duration > 0

    @property
    def transition_progress(self) -> float:
        if not self.transitioning:
            return 1.0
        return min(1.0, self._transition_elapsed / self._transition_duration)

    @property
    def active_profiles(self) -> tuple[tuple[WeatherProfile, float], ...]:
        if not self.transitioning:
            return ((WEATHER_PROFILES[self._target_id], 1.0),)
        progress = self.transition_progress
        active: list[tuple[WeatherProfile, float]] = []
        if progress < 1:
            active.append((WEATHER_PROFILES[self._source_id], 1.0 - progress))
        if progress > 0:
            active.append((WEATHER_PROFILES[self._target_id], progress))
        return tuple(active)

    @property
    def weather(self) -> Weather:
        active = self.active_profiles
        name, _weight = max(active, key=lambda entry: entry[1])
        blend = lambda attribute: sum(
            getattr(profile, attribute) * weight for profile, weight in active
        )
        return Weather(
            name.weather_id,
            name.label,
            blend("temperature_offset_c"),
            blend("thirst_multiplier"),
            blend("intensity"),
            blend("wind_strength"),
            blend("visibility"),
            self._blend_precipitation("rain", active),
            self._blend_precipitation("snow", active),
            self._blend_precipitation("sand", active),
            self._blend_precipitation("fog", active),
            blend("cloudiness"),
        )

    @property
    def event_index(self) -> int:
        return self._event_index

    def weight_for(self, weather_id: str) -> float:
        return sum(
            weight
            for profile, weight in self.active_profiles
            if profile.weather_id == weather_id
        )

    def update(self, dt: float) -> None:
        if not _finite_number(dt) or dt < 0:
            raise ValueError("Weather delta time must be finite and nonnegative")
        self._ensure_biome_weather()
        remaining = float(dt)
        while remaining > 0:
            if self.transitioning:
                step = min(
                    remaining,
                    self._transition_duration - self._transition_elapsed,
                )
                self._transition_elapsed += step
                remaining -= step
                if self._transition_elapsed >= self._transition_duration:
                    self._source_id = self._target_id
                    self._transition_elapsed = 0.0
                    self._transition_duration = 0.0
                    self._weather_remaining = self._target_duration
            else:
                step = min(remaining, self._weather_remaining)
                self._weather_remaining = max(0.0, self._weather_remaining - step)
                remaining -= step
                if self._weather_remaining <= 0:
                    self._begin_transition(self._biome_id())

    def export_state(self) -> dict[str, object]:
        return {
            "source_id": self._source_id,
            "target_id": self._target_id,
            "weather_remaining": self._weather_remaining,
            "transition_elapsed": self._transition_elapsed,
            "transition_duration": self._transition_duration,
            "target_duration": self._target_duration,
            "event_index": self._event_index,
        }

    def _ensure_biome_weather(self) -> None:
        biome = self._biome_id()
        allowed = BIOME_WEATHER_WEIGHTS[biome]
        if self._target_id in allowed and allowed[self._target_id] > 0:
            return
        if self.transitioning:
            current_id = (
                self._target_id
                if self.transition_progress >= 0.5
                else self._source_id
            )
        else:
            current_id = self._target_id
        self._source_id = current_id
        self._target_id = current_id
        self._begin_transition(biome)

    def _biome_id(self) -> str:
        return self.world.biome_at(float(self.player.x), float(self.player.y)).name.lower()

    def _begin_transition(self, biome_id: str) -> None:
        self._event_index += 1
        self._source_id = self._target_id
        self._target_id = self._choose_weather(biome_id, self._event_index)
        self._target_duration = self._choose_duration(
            self._target_id, self._event_index
        )
        self._transition_elapsed = 0.0
        self._transition_duration = (
            0.0
            if self._source_id == self._target_id
            else WEATHER_TRANSITION_SECONDS
        )
        if self._transition_duration == 0:
            self._weather_remaining = self._target_duration

    def _choose_weather(self, biome_id: str, event_index: int) -> str:
        weights = BIOME_WEATHER_WEIGHTS[biome_id]
        options = [
            (weather_id, weight)
            for weather_id, weight in weights.items()
            if weight > 0
        ]
        rng = random.Random((self.seed << 32) ^ event_index ^ 0x57454154)
        return rng.choices(
            [weather_id for weather_id, _weight in options],
            weights=[weight for _weather_id, weight in options],
            k=1,
        )[0]

    def _choose_duration(self, weather_id: str, event_index: int) -> float:
        profile = WEATHER_PROFILES[weather_id]
        rng = random.Random((self.seed << 32) ^ event_index ^ 0x44555241)
        return rng.uniform(
            profile.duration_min_seconds, profile.duration_max_seconds
        )

    @staticmethod
    def _blend_precipitation(
        kind: str, active: tuple[tuple[WeatherProfile, float], ...]
    ) -> float:
        return sum(
            profile.intensity * weight
            for profile, weight in active
            if profile.precipitation == kind
        )


@dataclass
class WeatherParticle:
    x: float
    y: float
    vx: float
    vy: float
    life: float
    kind: str
    size: int


@dataclass
class GroundPatch:
    x: float
    y: float
    kind: str
    amount: float
    size: int
    melt_rate: float


class EnvironmentEffects:
    """Bounded weather particles, ground effects, wind, lighting, and lightning."""

    def __init__(
        self,
        world: World,
        seed: int,
        width: int,
        height: int,
    ) -> None:
        self.world = world
        self.width = width
        self.height = height
        self._rng = random.Random(seed ^ 0x41544D4F)
        self.particle_quality = 1.0
        self.particles: list[WeatherParticle] = []
        self.patches: list[GroundPatch] = []
        self._spawn_elapsed = 0.0
        self._patch_elapsed = 0.0
        self.wind_phase = 0.0
        self.wind_strength = 0.0
        self.lightning_remaining = 0.0
        self._lightning_timer = self._rng.uniform(8, 18)
        self._thunder_remaining = 0.0
        self._storm_event = -1
        self._bolt_x = width // 2
        self._overlay = pygame.Surface((width, height), pygame.SRCALPHA)
        self._fog_overlay = pygame.Surface((width, height), pygame.SRCALPHA)

    def update(
        self,
        dt: float,
        weather_system: WeatherSystem,
        camera: object,
        player_x: float,
        player_y: float,
    ) -> bool:
        if not _finite_number(dt) or dt < 0:
            raise ValueError("Environment delta time must be finite and nonnegative")
        weather = weather_system.weather
        self.wind_strength = weather.wind_strength
        self.wind_phase = (self.wind_phase + dt * (1.7 + weather.wind_strength * 2.4)) % math.tau
        self.lightning_remaining = max(0.0, self.lightning_remaining - dt)
        thunder = False
        storm_weight = weather_system.weight_for("thunderstorm")
        if storm_weight <= 0.01:
            self._storm_event = -1
            self._thunder_remaining = 0.0
        else:
            if self._storm_event != weather_system.event_index:
                self._storm_event = weather_system.event_index
                self._lightning_timer = self._rng.uniform(6.0, 14.0)
            if self.lightning_remaining <= 0:
                self._lightning_timer -= dt
                if self._lightning_timer <= 0:
                    self.lightning_remaining = 0.16
                    self._bolt_x = self._rng.randint(28, max(29, self.width - 28))
                    self._thunder_remaining = self._rng.uniform(0.8, 2.6)
                    self._lightning_timer = self._rng.uniform(12.0, 24.0)
            if self._thunder_remaining > 0:
                self._thunder_remaining -= dt
                if self._thunder_remaining <= 0:
                    thunder = True

        self._update_particles(dt, weather_system.active_profiles)
        self._update_ground_patches(
            dt, weather_system, camera, player_x, player_y
        )
        return thunder

    def draw_ground(self, surface: pygame.Surface, camera: object) -> None:
        view = camera.view_rect.inflate(24, 24)
        for patch in self.patches:
            if patch.amount <= 0.02 or not view.collidepoint(patch.x, patch.y):
                continue
            sx, sy = camera.world_to_screen(patch.x, patch.y)
            alpha = min(1.0, patch.amount)
            if patch.kind == "puddle":
                color = (
                    round(73 + 23 * (1 - alpha)),
                    round(103 + 14 * (1 - alpha)),
                    round(117 + 8 * (1 - alpha)),
                )
                pygame.draw.ellipse(
                    surface,
                    color,
                    (sx - patch.size, sy - max(2, patch.size // 2),
                     patch.size * 2, max(4, patch.size)),
                )
            else:
                shade = round(171 + 72 * alpha)
                pygame.draw.ellipse(
                    surface,
                    (shade, min(255, shade + 3), min(255, shade + 4)),
                    (sx - patch.size, sy - max(2, patch.size // 2),
                     patch.size * 2, max(4, patch.size)),
                )

    def draw(
        self,
        surface: pygame.Surface,
        weather_system: WeatherSystem,
        time_hours: float,
    ) -> None:
        self._draw_lighting(surface, time_hours, weather_system.weather)
        weather = weather_system.weather
        fog_alpha = round(85 * weather.fog_intensity)
        if fog_alpha > 0:
            self._fog_overlay.fill((188, 199, 194, fog_alpha))
            surface.blit(self._fog_overlay, (0, 0))
        sand_alpha = round(34 * weather.sand_intensity)
        if sand_alpha > 0:
            self._overlay.fill((185, 143, 79, sand_alpha))
            surface.blit(self._overlay, (0, 0))
        self._draw_particles(surface)
        if self.lightning_remaining > 0:
            strength = self.lightning_remaining / 0.16
            flash_alpha = round(145 * strength * weather_system.weight_for("thunderstorm"))
            if flash_alpha > 0:
                self._overlay.fill((220, 230, 249, flash_alpha))
                surface.blit(self._overlay, (0, 0))
            self._draw_lightning(surface, strength)

    def _draw_lighting(
        self, surface: pygame.Surface, time_hours: float, weather: Weather
    ) -> None:
        sunrise = self._smoothstep((time_hours - 5.0) / 1.8)
        sunset = 1.0 - self._smoothstep((time_hours - 18.0) / 2.0)
        daylight = sunrise * sunset
        night = 1.0 - daylight
        dawn = math.exp(-((time_hours - 6.1) / 1.3) ** 2)
        dusk = math.exp(-((time_hours - 19.0) / 1.4) ** 2)
        morning = math.exp(-((time_hours - 9.0) / 2.5) ** 2)
        noon = math.exp(-((time_hours - 13.0) / 4.0) ** 2)
        evening = math.exp(-((time_hours - 16.5) / 2.5) ** 2)
        warm = min(1.0, dawn + dusk)
        overlay_color = (
            round(10 + 112 * warm + 10 * morning + 4 * noon + 14 * evening),
            round(17 + 67 * warm + 8 * morning + 8 * noon + 10 * evening),
            round(39 + 24 * warm + 12 * morning + 6 * noon + 6 * evening),
        )
        alpha = min(
            160,
            round(
                138 * night
                + 22 * warm
                + 10 * morning
                + 8 * noon
                + 14 * evening
                + 16 * weather.cloudiness
            ),
        )
        self._overlay.fill((*overlay_color, alpha))
        surface.blit(self._overlay, (0, 0))

    def _draw_particles(self, surface: pygame.Surface) -> None:
        for particle in self.particles:
            if particle.kind == "rain":
                pygame.draw.line(
                    surface,
                    (163, 194, 213),
                    (round(particle.x), round(particle.y)),
                    (round(particle.x - particle.vx * 0.018),
                     round(particle.y - particle.size)),
                    1,
                )
            elif particle.kind == "snow":
                pygame.draw.circle(
                    surface, (233, 239, 238),
                    (round(particle.x), round(particle.y)), particle.size,
                )
            else:
                pygame.draw.line(
                    surface,
                    (190, 160, 111),
                    (round(particle.x), round(particle.y)),
                    (round(particle.x - particle.size * 2), round(particle.y + 1)),
                    2,
                )

    def _draw_lightning(self, surface: pygame.Surface, strength: float) -> None:
        x = self._bolt_x
        points = [
            (x, 0),
            (x - 12, self.height // 5),
            (x + 4, self.height // 3),
            (x - 10, self.height // 2),
            (x + 6, self.height * 2 // 3),
        ]
        pygame.draw.lines(
            surface,
            (245, 247, 255),
            False,
            points,
            max(1, round(3 * strength)),
        )

    def _update_particles(
        self,
        dt: float,
        active: tuple[tuple[WeatherProfile, float], ...],
    ) -> None:
        rates = {"rain": 130.0, "snow": 54.0, "sand": 105.0}
        rate = sum(
            rates.get(profile.precipitation, 0.0)
            * profile.intensity
            * weight
            for profile, weight in active
        )
        rate *= max(0.0, min(1.0, self.particle_quality))
        particle_cap = round(MAX_WEATHER_PARTICLES * max(
            0.3, min(1.0, self.particle_quality)
        ))
        self._spawn_elapsed += min(dt, 5.0) * rate
        spawn_count = min(
            int(self._spawn_elapsed),
            particle_cap - len(self.particles),
        )
        self._spawn_elapsed -= max(0, spawn_count)
        if len(self.particles) >= particle_cap:
            self._spawn_elapsed = min(self._spawn_elapsed, 1.0)
        options = [
            (profile, weight * profile.intensity)
            for profile, weight in active
            if profile.precipitation in rates and weight > 0
        ]
        total_weight = sum(weight for _profile, weight in options)
        for _ in range(max(0, spawn_count)):
            if not options or total_weight <= 0:
                break
            selected = self._rng.random() * total_weight
            profile = options[-1][0]
            for candidate, weight in options:
                selected -= weight
                if selected <= 0:
                    profile = candidate
                    break
            wind = profile.wind_strength
            if profile.precipitation == "rain":
                particle = WeatherParticle(
                    self._rng.uniform(-8, self.width + 8),
                    self._rng.uniform(-self.height, 0),
                    28 + wind * 130,
                    self._rng.uniform(270, 420),
                    1.8,
                    "rain",
                    self._rng.randint(7, 14),
                )
            elif profile.precipitation == "snow":
                particle = WeatherParticle(
                    self._rng.uniform(0, self.width),
                    self._rng.uniform(-self.height, 0),
                    self._rng.uniform(-24, 24) + wind * 50,
                    self._rng.uniform(24, 76) + wind * 35,
                    7.0,
                    "snow",
                    self._rng.randint(1, 3),
                )
            else:
                particle = WeatherParticle(
                    self._rng.uniform(-12, self.width + 12),
                    self._rng.uniform(0, self.height),
                    110 + wind * 240,
                    self._rng.uniform(-10, 14),
                    1.6,
                    "sand",
                    self._rng.randint(2, 5),
                )
            self.particles.append(particle)

        live: list[WeatherParticle] = []
        for particle in self.particles:
            particle.x += particle.vx * dt
            particle.y += particle.vy * dt
            particle.life -= dt
            if (
                particle.life > 0
                and -20 <= particle.x <= self.width + 20
                and -self.height - 30 <= particle.y <= self.height + 30
            ):
                live.append(particle)
        self.particles = live

    def _update_ground_patches(
        self,
        dt: float,
        weather_system: WeatherSystem,
        camera: object,
        player_x: float,
        player_y: float,
    ) -> None:
        weather = weather_system.weather
        self._patch_elapsed += min(dt, 5.0)
        patch_kind = (
            "puddle" if weather.rain_intensity > 0.12
            else "snow" if weather.snow_intensity > 0.12
            else None
        )
        interval = 1.35 if patch_kind == "puddle" else 2.0
        while patch_kind is not None and self._patch_elapsed >= interval:
            self._patch_elapsed -= interval
            x = player_x + self._rng.uniform(-self.width * 0.7, self.width * 0.7)
            y = player_y + self._rng.uniform(-self.height * 0.7, self.height * 0.7)
            if self.world.terrain_at(x, y) == "water":
                continue
            if not any(
                patch.kind == patch_kind and math.hypot(patch.x - x, patch.y - y) < 52
                for patch in self.patches
            ):
                self.patches.append(
                    GroundPatch(
                        x,
                        y,
                        patch_kind,
                        0.08,
                        self._rng.randint(4, 10),
                        (
                            0.012
                            if self.world.biome_at(x, y).temperature_c > 0
                            else 0.002
                        )
                        if patch_kind == "snow"
                        else 0.008,
                    )
                )
                if len(self.patches) > MAX_GROUND_PATCHES:
                    self.patches.pop(0)

        for patch in self.patches:
            if patch.kind == "puddle":
                if weather.rain_intensity > 0.12:
                    patch.amount = min(1.0, patch.amount + dt * 0.035 * weather.rain_intensity)
                else:
                    patch.amount = max(0.0, patch.amount - dt * 0.008)
            elif weather.snow_intensity > 0.12:
                patch.amount = min(1.0, patch.amount + dt * 0.025 * weather.snow_intensity)
            else:
                patch.amount = max(0.0, patch.amount - dt * patch.melt_rate)
        self.patches = [patch for patch in self.patches if patch.amount > 0.02]

        view = camera.view_rect.inflate(self.width, self.height)
        self.patches = [
            patch
            for patch in self.patches
            if view.collidepoint(patch.x, patch.y)
            or math.hypot(patch.x - player_x, patch.y - player_y) < 1100
        ]

    @staticmethod
    def _smoothstep(value: float) -> float:
        value = max(0.0, min(1.0, value))
        return value * value * (3 - 2 * value)


class EnvironmentAudio:
    """Optional synthesized weather ambience and delayed thunder cues."""

    def __init__(self, audio_manager: object | None = None) -> None:
        mixer_format = pygame.mixer.get_init()
        self._rain_channel: pygame.mixer.Channel | None = None
        self._wind_channel: pygame.mixer.Channel | None = None
        self._rain: pygame.mixer.Sound | None = None
        self._wind: pygame.mixer.Sound | None = None
        self._thunder: pygame.mixer.Sound | None = None
        self._rain_volume = 0.0
        self._wind_volume = 0.0
        if (
            mixer_format is not None
            and mixer_format[1] == -16
            and mixer_format[2] in (1, 2)
        ):
            rate, channels = mixer_format[0], mixer_format[2]
            self._rain = self._make_noise(rate, channels, 0.55, 0.12, 1)
            self._wind = self._make_noise(rate, channels, 0.75, 0.055, 2)
            self._thunder = self._make_noise(rate, channels, 0.85, 0.24, 3)
            if audio_manager is not None:
                audio_manager.register(self._rain, "ambience", 0.7)
                audio_manager.register(self._wind, "ambience", 0.7)
                audio_manager.register(self._thunder, "effects", 0.8)

    def close(self) -> None:
        for channel_attribute in ("_rain_channel", "_wind_channel"):
            channel = getattr(self, channel_attribute)
            if channel is not None:
                channel.stop()
                setattr(self, channel_attribute, None)
        self._rain_volume = 0.0
        self._wind_volume = 0.0

    def update(
        self,
        weather: Weather,
        thunder: bool,
        dt: float,
    ) -> None:
        self._sync_loop(
            self._rain,
            "_rain_channel",
            weather.rain_intensity * 0.16,
            dt,
        )
        self._sync_loop(
            self._wind,
            "_wind_channel",
            max(0.0, weather.wind_strength - 0.18) * 0.16,
            dt,
        )
        if thunder and self._thunder is not None:
            self._thunder.play()

    def _sync_loop(
        self,
        sound: pygame.mixer.Sound | None,
        channel_attribute: str,
        target_volume: float,
        dt: float,
    ) -> None:
        channel = getattr(self, channel_attribute)
        if sound is None:
            return
        volume_attribute = (
            "_rain_volume" if channel_attribute == "_rain_channel" else "_wind_volume"
        )
        current_volume = getattr(self, volume_attribute)
        current_volume += (target_volume - current_volume) * min(1.0, max(0.0, dt) * 2.4)
        setattr(self, volume_attribute, current_volume)
        if current_volume <= 0.002:
            if channel is not None:
                channel.stop()
                setattr(self, channel_attribute, None)
            return
        if channel is None or not channel.get_busy():
            channel = sound.play(loops=-1)
            setattr(self, channel_attribute, channel)
        if channel is not None:
            channel.set_volume(min(0.16, current_volume))

    @staticmethod
    def _make_noise(
        sample_rate: int,
        channels: int,
        duration: float,
        volume: float,
        salt: int,
    ) -> pygame.mixer.Sound:
        rng = random.Random(salt)
        samples = array("h")
        count = round(sample_rate * duration)
        low_pass = 0.0
        for index in range(count):
            noise = rng.uniform(-1.0, 1.0)
            if salt == 1:
                value = noise
                envelope = 1.0
            elif salt == 2:
                low_pass += (noise - low_pass) * 0.045
                value = low_pass
                envelope = 0.8 + 0.2 * math.sin(math.tau * index / count)
            else:
                low_pass += (noise - low_pass) * 0.018
                value = low_pass + math.sin(math.tau * 48 * index / sample_rate) * 0.2
                envelope = max(0.0, 1.0 - index / count) ** 2
            sample = max(-32767, min(32767, round(value * envelope * volume * 32767)))
            for _channel in range(channels):
                samples.append(sample)
        return pygame.mixer.Sound(buffer=samples.tobytes())
