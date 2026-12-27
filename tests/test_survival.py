import math
import tempfile
import unittest
from pathlib import Path

import pygame

from src.equipment import EquipmentSystem
from src.game import Game
from src.player import Player
from src.resources import ITEMS
from src.save import load_game_save
from src.survival import SURVIVAL_CONFIG, SurvivalSystem
from src.world import World


class SurvivalTests(unittest.TestCase):
    def make_survival(self, seed=31):
        player = Player()
        world = World(seed)
        equipment = EquipmentSystem()
        return player, world, equipment, SurvivalSystem(
            player, world, equipment, seed
        )

    def place_test_campfire(self, game):
        game.build_category = "Survival"
        game.selected_structure_id = "campfire"
        game.inventory.add_many({"campfire": 1, "wood": 1})
        candidates = sorted(
            [
                (x, y)
                for y in range(-96, 97, 32)
                for x in range(-96, 97, 32)
            ],
            key=lambda point: math.hypot(*point),
        )
        for x, y in candidates:
            valid, _message = game.buildings.validate_placement(
                "campfire",
                x,
                y,
                0,
                game.inventory,
                game.player.rect,
                (game.player.x, game.player.y),
            )
            if valid:
                placed, _message, state = game.buildings.place(
                    "campfire",
                    x,
                    y,
                    0,
                    game.inventory,
                    game.player.rect,
                    (game.player.x, game.player.y),
                )
                self.assertTrue(placed)
                self.assertIsNotNone(state)
                fuelled, _message = game.buildings.add_fuel(
                    str(state["id"]), "wood", game.inventory
                )
                self.assertTrue(fuelled)
                return state
        self.fail("Could not find a valid nearby campfire placement")

    def test_needs_decrease_and_sprinting_uses_stamina(self):
        player, _world, _equipment, survival = self.make_survival()
        survival.update(2.0, sprinting=True)

        self.assertLess(player.hunger, 100)
        self.assertLess(player.thirst, 100)
        self.assertAlmostEqual(player.stamina, 40)
        survival.update(1.0, sprinting=False)
        self.assertGreater(player.stamina, 40)

    def test_depleted_hunger_and_thirst_damage_health(self):
        player, _world, _equipment, survival = self.make_survival()
        player.hunger = 0.01
        player.thirst = 0.01
        survival.update(2.0, sprinting=False)

        self.assertEqual(player.hunger, 0)
        self.assertEqual(player.thirst, 0)
        self.assertLess(player.health, player.max_health)

    def test_food_buffs_healing_and_consumable_caps(self):
        player, _world, _equipment, survival = self.make_survival()
        player.hunger = 90
        self.assertTrue(survival.consume(ITEMS["berries"])[0])
        self.assertEqual(player.hunger, 100)
        self.assertFalse(survival.consume(ITEMS["berries"])[0])
        player.stamina = 20
        self.assertTrue(survival.consume(ITEMS["mushrooms"])[0])
        self.assertIn("stamina_regeneration", survival.buffs)
        self.assertGreater(survival._buff_multiplier("stamina_regeneration"), 1)
        player.health = 50
        self.assertTrue(survival.consume(ITEMS["bandages"])[0])
        self.assertEqual(player.health, 85)
        self.assertTrue(survival.consume(ITEMS["raw_meat"])[0])
        self.assertEqual(player.health, 81)

    def test_sprinting_is_blocked_without_stamina_and_backpack_adds_capacity(self):
        player, _world, equipment, survival = self.make_survival()
        self.assertTrue(survival.can_sprint)
        player.stamina = 0
        self.assertFalse(survival.can_sprint)
        equipment.slots["backpack"] = "basic_backpack"
        player.stamina = 100
        survival.update(0.1, sprinting=False)
        self.assertEqual(survival.max_stamina, 112)
        self.assertGreaterEqual(player.stamina, 100)

    def test_biome_temperature_weather_and_clothing_protection(self):
        player, world, equipment, survival = self.make_survival()
        snow_position = next(
            (x, y)
            for x in range(-14000, 14001, 800)
            for y in range(-14000, 14001, 800)
            if world.biome_at(x, y).name == "Snow"
        )
        player.x, player.y = snow_position
        player.temperature_c = -15
        old_health = player.health
        survival.update(2.0, sprinting=False)
        self.assertLess(player.health, old_health)

        equipment.slots["body"] = "fur_coat"
        player.health = 100
        player.temperature_c = -15
        survival.update(0.1, sprinting=False)
        self.assertEqual(player.health, 100)

        ambient = survival.ambient_temperature()
        survival.time_hours = 2
        nighttime = survival.ambient_temperature() - survival.weather.temperature_offset_c
        survival.time_hours = 14
        daytime = survival.ambient_temperature() - survival.weather.temperature_offset_c
        self.assertGreater(daytime, nighttime)
        self.assertTrue(survival.weather.name)
        self.assertTrue(math.isfinite(ambient))

    def test_sleep_requires_safety_and_advances_time_and_recovers(self):
        player, _world, _equipment, survival = self.make_survival()
        survival.time_hours = 22
        player.health = 50
        player.stamina = 15
        denied, _ = survival.sleep(near_campfire=False, enemies_nearby=False)
        self.assertFalse(denied)
        denied, _ = survival.sleep(near_campfire=True, enemies_nearby=True)
        self.assertFalse(denied)
        slept, message = survival.sleep(near_campfire=True, enemies_nearby=False)

        self.assertTrue(slept)
        self.assertEqual(player.stamina, survival.max_stamina)
        self.assertGreater(player.health, 50)
        self.assertEqual(survival.time_hours, 6)
        self.assertIn("Day 2", message)

    def test_enemy_damage_uses_protection_and_death_respawns(self):
        player, _world, equipment, survival = self.make_survival()
        player.health = 50
        unprotected = survival.apply_damage(10)
        equipment.slots["body"] = "padded_vest"
        protected = survival.apply_damage(10)
        self.assertLess(protected, unprotected)

        player.health = 0.1
        survival.apply_damage(10)
        self.assertTrue(player.dead)
        events = survival.update(SURVIVAL_CONFIG.respawn_delay_seconds + 0.1, False)
        self.assertFalse(player.dead)
        self.assertEqual((player.x, player.y), (0, 0))
        self.assertGreater(player.health, 0)
        self.assertIn("starting camp", events[0])

    def test_campfire_placement_water_refill_and_survival_save(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            game = Game(pygame.Surface((960, 640)), seed=61, save_path=path)
            game.inventory.add_many({"campfire": 1, "water_container": 1})
            game.inventory.add_many({"wood": 1})
            game.equipment.equip(game.inventory, 1)
            game.build_category = "Survival"
            game.selected_structure_id = "campfire"
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b))
            self.assertTrue(game.build_mode)
            placement = min(
                [
                    (x, y)
                    for y in range(-96, 97, 32)
                    for x in range(-96, 97, 32)
                    if game.buildings.validate_placement(
                        "campfire",
                        x,
                        y,
                        0,
                        game.inventory,
                        game.player.rect,
                        (game.player.x, game.player.y),
                    )[0]
                ],
                key=lambda point: math.hypot(*point),
            )
            game.handle_event(
                pygame.event.Event(
                    pygame.MOUSEBUTTONDOWN,
                    button=1,
                    pos=game.camera.world_to_screen(*placement),
                )
            )
            self.assertTrue(game.build_mode)
            self.assertEqual(
                sum(state["type"] == "campfire" for state in game.buildings.structures),
                1,
            )
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b))
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_f))
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e))
            self.assertTrue(game._near_campfire())

            water_tile = next(
                (x, y)
                for x in range(-4000, 4001, 64)
                for y in range(-4000, 4001, 64)
                if game.world.terrain_at(x, y) == "water"
            )
            game.player.x, game.player.y = water_tile
            game.equipment.slots["off_hand"] = "water_container"
            game.player.thirst = 20
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_f))
            self.assertEqual(game.equipment.water_amount, 5)
            self.assertEqual(game.inventory.items.get("water", 0), 0)
            game.player.thirst = game.player.max_thirst
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_g))
            self.assertEqual(game.equipment.water_amount, 5)
            game.player.thirst = 20
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_g))
            self.assertEqual(game.player.thirst, 50)
            self.assertEqual(game.equipment.water_amount, 4)

            game.player.health = 73
            game.player.hunger = 54
            game.player.thirst = 45
            game.player.stamina = 31
            game.player.temperature_c = -8
            game.survival.time_hours = 2.5
            game.survival.day = 3
            game.survival.buffs["stamina_regeneration"] = {
                "remaining": 20,
                "multiplier": 1.3,
            }
            game._save_current_world()
            saved = load_game_save(path)
            resumed = Game(pygame.Surface((960, 640)), save_path=path)

            self.assertEqual(
                sum(
                    state["type"] == "campfire"
                    for state in resumed.buildings.structures
                ),
                1,
            )
            self.assertEqual(resumed.player.health, 73)
            self.assertEqual(resumed.player.hunger, 54)
            self.assertEqual(resumed.player.thirst, 45)
            self.assertEqual(resumed.player.stamina, 31)
            self.assertEqual(resumed.player.temperature_c, -8)
            self.assertEqual(resumed.survival.time_hours, 2.5)
            self.assertEqual(resumed.survival.day, 3)
            self.assertEqual(resumed.equipment.water_amount, 4)
            self.assertEqual(
                resumed.survival.buffs["stamina_regeneration"]["remaining"], 20
            )
            self.assertEqual(saved.survival_state["day"], 3)

    def test_game_refuses_sleep_in_daylight_and_notifies_at_night(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            game = Game(
                pygame.Surface((960, 640)),
                seed=67,
                save_path=Path(directory) / "world.json",
            )
            fire = self.place_test_campfire(game)
            game.buildings.toggle_fire(str(fire["id"]))
            game._enemies_nearby = lambda: False
            game.survival.time_hours = 12
            game._sleep()
            self.assertIn("only sleep at night", game.notices[-1].text)
            game.survival.time_hours = 22
            game._sleep()
            self.assertIn("Rested until", game.notices[-1].text)

    def test_death_and_respawn_timer_persist_across_restart(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            game = Game(pygame.Surface((960, 640)), seed=71, save_path=path)
            game.player.health = 0
            game.player.dead = True
            game.survival.respawn_remaining = 2
            game._save_current_world()

            resumed = Game(pygame.Surface((960, 640)), save_path=path)
            self.assertTrue(resumed.player.dead)
            self.assertEqual(resumed.survival.respawn_remaining, 2)
            resumed.update(2.1)

            self.assertFalse(resumed.player.dead)
            self.assertGreater(resumed.player.health, 0)


if __name__ == "__main__":
    unittest.main()
