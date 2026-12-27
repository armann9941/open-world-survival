import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pygame

from settings import HEIGHT, WIDTH
from src.building import BuildingSystem
from src.camera import Camera
from src.environment import (
    BIOME_WEATHER_WEIGHTS,
    MAX_GROUND_PATCHES,
    MAX_WEATHER_PARTICLES,
    WEATHER_PROFILES,
    EnvironmentEffects,
    WeatherSystem,
)
from src.equipment import EquipmentSystem
from src.game import Game
from src.inventory import Inventory
from src.player import Player
from src.save import load_game_save
from src.survival import SURVIVAL_CONFIG, SurvivalSystem
from src.wildlife import Creature, WildlifeSystem
from src.world import World


class EnvironmentTests(unittest.TestCase):
    def make_weather_state(self, weather_id, remaining=100.0):
        return {
            "source_id": weather_id,
            "target_id": weather_id,
            "weather_remaining": remaining,
            "transition_elapsed": 0.0,
            "transition_duration": 0.0,
            "target_duration": remaining,
            "event_index": 0,
        }

    def position_in_biome(self, world, biome_id):
        for y in range(-12000, 12001, 384):
            for x in range(-12000, 12001, 384):
                if world.biome_at(x, y).name.lower() == biome_id:
                    return x, y
        self.fail(f"No {biome_id} terrain found in test search area")

    def test_weather_definitions_are_biome_appropriate(self):
        self.assertEqual(
            set(WEATHER_PROFILES),
            {
                "clear",
                "cloudy",
                "light_rain",
                "heavy_rain",
                "thunderstorm",
                "snowfall",
                "blizzard",
                "fog",
                "sandstorm",
            },
        )
        self.assertNotIn("sandstorm", BIOME_WEATHER_WEIGHTS["forest"])
        self.assertNotIn("snowfall", BIOME_WEATHER_WEIGHTS["desert"])
        self.assertIn("sandstorm", BIOME_WEATHER_WEIGHTS["desert"])
        self.assertIn("blizzard", BIOME_WEATHER_WEIGHTS["snow"])
        for biome_id, weights in BIOME_WEATHER_WEIGHTS.items():
            self.assertTrue(any(weight > 0 for weight in weights.values()), biome_id)

    def test_invalid_weather_save_state_is_rejected(self):
        state = self.make_weather_state("clear")
        state["target_id"] = []
        with self.assertRaises(ValueError):
            WeatherSystem.validate_state(state)

    def test_weather_changes_gradually_and_restores_transition_state(self):
        world = World(303)
        player = Player()
        first = WeatherSystem(world, player, 303)
        second = WeatherSystem(world, Player(), 303)
        self.assertEqual(first.export_state(), second.export_state())

        biome_id = world.biome_at(player.x, player.y).name.lower()
        event_index = next(
            index
            for index in range(1, 100)
            if first._choose_weather(biome_id, index) != "clear"
        )
        state = self.make_weather_state("clear", 0.1)
        state["event_index"] = event_index - 1
        weather = WeatherSystem(world, player, 303, state)
        weather.update(0.1)
        self.assertTrue(weather.transitioning)
        self.assertEqual(weather.transition_progress, 0)

        weather.update(8)
        self.assertAlmostEqual(weather.transition_progress, 0.5)
        saved = weather.export_state()
        resumed = WeatherSystem(world, player, 303, saved)
        self.assertEqual(resumed.export_state(), saved)
        resumed.update(8)
        self.assertFalse(resumed.transitioning)
        self.assertGreater(resumed.export_state()["weather_remaining"], 0)

    def test_day_cycle_has_all_phases_and_wraps_days(self):
        player = Player()
        world = World(307)
        survival = SurvivalSystem(player, world, EquipmentSystem(), 307)
        phases = (
            (6, "Dawn"),
            (9, "Morning"),
            (13, "Noon"),
            (16, "Evening"),
            (19, "Dusk"),
            (23, "Night"),
        )
        for hour, label in phases:
            survival.time_hours = hour
            self.assertEqual(survival.phase_label, label)

        survival.day = 4
        survival.time_hours = 23.5
        survival._advance_clock(SURVIVAL_CONFIG.day_length_seconds / 24)
        self.assertEqual(survival.day, 5)
        self.assertAlmostEqual(survival.time_hours, 0.5)

    def test_lighting_is_smooth_at_dawn_and_changes_over_the_day(self):
        world = World(309)
        player = Player()
        weather = WeatherSystem(
            world, player, 309, self.make_weather_state("clear")
        )
        effects = EnvironmentEffects(world, 309, WIDTH, HEIGHT)
        screen = pygame.Surface((WIDTH, HEIGHT))

        colors = []
        for hour in (5.99, 6.01, 12, 22):
            screen.fill((100, 100, 100))
            effects.draw(screen, weather, hour)
            colors.append(screen.get_at((400, 300))[:3])
        dawn_delta = max(
            abs(colors[0][channel] - colors[1][channel])
            for channel in range(3)
        )
        self.assertLessEqual(dawn_delta, 2)
        self.assertNotEqual(colors[2], colors[3])

    def test_weather_changes_temperature_and_shelter_reduces_exposure(self):
        world = World(311)
        snow = self.position_in_biome(world, "snow")
        weather_state = self.make_weather_state("blizzard")
        players = [Player(), Player()]
        systems = []
        for player in players:
            player.x, player.y = snow
            player.temperature_c = 0
            systems.append(
                SurvivalSystem(
                    player,
                    world,
                    EquipmentSystem(),
                    311,
                    {"time_hours": 2, "weather": weather_state},
                )
            )

        exposed = systems[0].ambient_temperature()
        sheltered = systems[1].ambient_temperature(sheltered=True)
        warmed = systems[1].ambient_temperature(near_campfire=True)
        self.assertLess(exposed, sheltered)
        self.assertGreaterEqual(warmed, 18)
        systems[0].update(1, sprinting=False)
        systems[1].update(1, sprinting=False, sheltered=True)
        self.assertLess(players[0].temperature_c, players[1].temperature_c)

    def test_rain_thirst_and_storm_exposed_campfire(self):
        world = World(312)
        forest = self.position_in_biome(world, "forest")
        clear_player = Player()
        rain_player = Player()
        clear_player.x, clear_player.y = forest
        rain_player.x, rain_player.y = forest
        clear = SurvivalSystem(
            clear_player,
            world,
            EquipmentSystem(),
            312,
            {"time_hours": 14, "weather": self.make_weather_state("clear")},
        )
        rain = SurvivalSystem(
            rain_player,
            world,
            EquipmentSystem(),
            312,
            {"time_hours": 14, "weather": self.make_weather_state("light_rain")},
        )
        clear.update(1, sprinting=False)
        rain.update(1, sprinting=False)
        self.assertGreater(rain_player.thirst, clear_player.thirst)

        buildings = BuildingSystem(world)
        inventory = Inventory()
        inventory.add_many({"campfire": 1, "wood": 1})
        fire = None
        for y in range(-96, 97, 32):
            for x in range(-96, 97, 32):
                valid, _reason = buildings.validate_placement(
                    "campfire", x, y, 0, inventory
                )
                if valid:
                    _placed, _message, fire = buildings.place(
                        "campfire", x, y, 0, inventory
                    )
                    break
            if fire is not None:
                break
        self.assertIsNotNone(fire)
        fueled, _message = buildings.add_fuel(str(fire["id"]), "wood", inventory)
        self.assertTrue(fueled)
        lit, _message = buildings.toggle_fire(str(fire["id"]))
        self.assertTrue(lit)
        remaining_fuel = fire["fuel_remaining"]
        buildings.update(
            0.1,
            SimpleNamespace(
                name="thunderstorm",
                intensity=1.0,
                rain_intensity=1.0,
            ),
        )
        self.assertFalse(fire["lit"])
        self.assertEqual(fire["fuel_remaining"], remaining_fuel)

    def test_survival_save_restores_time_and_weather_transition(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            game = Game(
                pygame.Surface((WIDTH, HEIGHT)), seed=313, save_path=path
            )
            biome = game.world.biome_at(game.player.x, game.player.y).name.lower()
            event = next(
                index
                for index in range(1, 100)
                if game.survival.weather_system._choose_weather(biome, index)
                != "clear"
            )
            state = self.make_weather_state("clear", 0.1)
            state["event_index"] = event - 1
            game.survival.weather_system = WeatherSystem(
                game.world, game.player, game.world.seed, state
            )
            game.survival.weather_system.update(0.1)
            game.survival.day = 12
            game.survival.time_hours = 3.75
            expected = game.survival.weather_system.export_state()
            game._save_current_world()

            saved = load_game_save(path)
            self.assertIsNotNone(saved)
            self.assertEqual(saved.survival_state["weather"], expected)
            self.assertEqual(saved.survival_state["day"], 12)
            self.assertEqual(saved.survival_state["time_hours"], 3.75)
            self.assertEqual(json.loads(path.read_text())["version"], 9)

            resumed = Game(pygame.Surface((WIDTH, HEIGHT)), save_path=path)
            self.assertEqual(resumed.survival.day, 12)
            self.assertEqual(resumed.survival.time_hours, 3.75)
            self.assertEqual(
                resumed.survival.weather_system.export_state(), expected
            )

            legacy_data = json.loads(path.read_text(encoding="utf-8"))
            legacy_data["version"] = 7
            legacy_data["survival_state"].pop("weather")
            legacy_path = Path(directory) / "legacy-world.json"
            legacy_path.write_text(json.dumps(legacy_data), encoding="utf-8")
            legacy = Game(
                pygame.Surface((WIDTH, HEIGHT)), save_path=legacy_path
            )
            self.assertEqual(legacy.survival.day, 12)
            self.assertEqual(legacy.survival.time_hours, 3.75)
            self.assertIn(legacy.survival.weather.name, WEATHER_PROFILES)

    def test_wildlife_shelters_in_storm_and_visibility_limits_detection(self):
        world = World(317)
        buildings = BuildingSystem(world)
        wildlife = WildlifeSystem(world, buildings, 317)
        player = SimpleNamespace(x=1000.0, y=1000.0, dead=False)
        deer = Creature(
            "animal:deer:storm", "deer", 0, 0, 0, 0, "forest", 42
        )
        wildlife._tick_creature(deer, 0.2, player, 12, "thunderstorm", [])
        self.assertEqual(deer.state, "sheltering")
        wildlife._tick_creature(deer, 0.2, player, 12, "clear", [])
        self.assertNotEqual(deer.state, "sheltering")

        clear_deer = Creature(
            "animal:deer:clear", "deer", 0, 0, 0, 0, "forest", 42
        )
        fogged_deer = Creature(
            "animal:deer:fog", "deer", 0, 0, 0, 0, "forest", 42
        )
        nearby_player = SimpleNamespace(x=110.0, y=0.0, dead=False)
        wildlife._tick_creature(
            clear_deer, 0.2, nearby_player, 12, "clear", [], 1.0
        )
        wildlife._tick_creature(
            fogged_deer, 0.2, nearby_player, 12, "fog", [], 0.4
        )
        self.assertEqual(clear_deer.state, "fleeing")
        self.assertNotEqual(fogged_deer.state, "fleeing")

    def test_particles_ground_effects_and_rendering_remain_bounded(self):
        world = World(331)
        player = Player()
        forest = self.position_in_biome(world, "forest")
        player.x, player.y = forest
        weather = WeatherSystem(
            world, player, 331, self.make_weather_state("heavy_rain")
        )
        camera = Camera(WIDTH, HEIGHT)
        camera.follow(player.x, player.y)
        effects = EnvironmentEffects(world, 331, WIDTH, HEIGHT)
        screen = pygame.Surface((WIDTH, HEIGHT))
        for _ in range(200):
            weather.update(0.05)
            effects.update(0.05, weather, camera, player.x, player.y)
        self.assertGreater(len(effects.particles), 0)
        self.assertTrue(
            any(0 <= particle.y <= HEIGHT for particle in effects.particles)
        )
        self.assertLessEqual(len(effects.particles), MAX_WEATHER_PARTICLES)
        self.assertLessEqual(len(effects.patches), MAX_GROUND_PATCHES)

        effects.draw_ground(screen, camera)
        effects.draw(screen, weather, 19.0)
        self.assertTrue(math.isfinite(effects.wind_phase))

        for weather_id in ("blizzard", "sandstorm", "thunderstorm"):
            biome_id = next(
                biome
                for biome, weights in BIOME_WEATHER_WEIGHTS.items()
                if weights.get(weather_id, 0) > 0
            )
            storm_player = Player()
            storm_player.x, storm_player.y = self.position_in_biome(
                world, biome_id
            )
            storm = WeatherSystem(
                world,
                storm_player,
                331,
                self.make_weather_state(weather_id),
            )
            storm_camera = Camera(WIDTH, HEIGHT)
            storm_camera.follow(storm_player.x, storm_player.y)
            storm_effects = EnvironmentEffects(world, 331, WIDTH, HEIGHT)
            for _ in range(120):
                storm.update(0.05)
                storm_effects.update(
                    0.05,
                    storm,
                    storm_camera,
                    storm_player.x,
                    storm_player.y,
                )
            self.assertLessEqual(
                len(storm_effects.particles), MAX_WEATHER_PARTICLES
            )
            self.assertTrue(
                any(0 <= particle.y <= HEIGHT for particle in storm_effects.particles)
            )
            self.assertLessEqual(len(storm_effects.patches), MAX_GROUND_PATCHES)
            storm_effects.draw(screen, storm, 23)
    def test_every_weather_condition_renders_in_a_compatible_biome(self):
        world = World(337)
        screen = pygame.Surface((WIDTH, HEIGHT))
        for weather_id in WEATHER_PROFILES:
            biome_id = next(
                biome
                for biome, weights in BIOME_WEATHER_WEIGHTS.items()
                if weights.get(weather_id, 0) > 0
            )
            player = Player()
            player.x, player.y = self.position_in_biome(world, biome_id)
            weather = WeatherSystem(
                world,
                player,
                337,
                self.make_weather_state(weather_id),
            )
            camera = Camera(WIDTH, HEIGHT)
            camera.follow(player.x, player.y)
            effects = EnvironmentEffects(world, 337, WIDTH, HEIGHT)
            effects.update(0.05, weather, camera, player.x, player.y)
            effects.draw_ground(screen, camera)
            effects.draw(screen, weather, 19.0)
            self.assertEqual(weather.weather.name, weather_id)

    def test_game_draw_integrates_environment_systems(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            game = Game(
                pygame.Surface((WIDTH, HEIGHT)),
                seed=347,
                save_path=Path(directory) / "world.json",
            )
            game.draw()
            self.assertEqual(game.environment_effects.width, WIDTH)
            self.assertEqual(game.environment_effects.height, HEIGHT)
