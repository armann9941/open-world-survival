import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pygame

from src.building import BuildingSystem
from src.game import Game
from src.inventory import Inventory
from src.save import GameSave, load_game_save, save_game_state
from src.wildlife import CREATURES, WILDLIFE_SETTINGS, Creature, WildlifeSystem
from src.world import World


class WildlifeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.font.init()

    def make_system(self, seed=31):
        world = World(seed)
        buildings = BuildingSystem(world)
        return world, buildings, WildlifeSystem(world, buildings, seed)

    def test_config_covers_passive_predator_and_hostile_wildlife(self):
        self.assertTrue(
            {
                "deer",
                "rabbit",
                "bird",
                "fish",
                "wolf",
                "bear",
                "wild_boar",
                "forest_monster",
                "cave_creature",
                "night_creature",
            }.issubset(CREATURES)
        )
        self.assertFalse(CREATURES["wild_boar"].hunts_prey)
        self.assertTrue(CREATURES["bird"].flying)
        self.assertTrue(CREATURES["eagle"].flying)

    def test_seeded_spawning_is_stable_and_uses_biome_weights(self):
        def spawn(seed, hour=12):
            world, _buildings, wildlife = self.make_system(seed)
            world.biome_at = lambda _x, _y: SimpleNamespace(name="Forest")
            world.terrain_at = lambda _x, _y: "grass"
            wildlife._valid_spawn = lambda _x, _y, _definition: True
            wildlife._spawn_cave_creatures = lambda _x, _y: None
            wildlife._spawn_nearby(1800, 1800, hour)
            return [
                (actor.instance_id, actor.species, actor.x, actor.y)
                for actor in sorted(
                    wildlife.creatures.values(),
                    key=lambda creature: creature.instance_id,
                )
            ]

        first = spawn(2025)
        self.assertTrue(first)
        self.assertEqual(first, spawn(2025))
        self.assertNotEqual(first, spawn(2026))
        self.assertTrue(
            all(
                CREATURES[species].spawn_weights.get("forest", 0) > 0
                for _instance_id, species, _x, _y in first
            )
        )
        night = spawn(2025, 22)
        self.assertTrue(night)
        self.assertTrue(
            all(
                CREATURES[species].active_period == "night"
                for _instance_id, species, _x, _y in night
            )
        )

    def test_fleeing_and_hostile_attacks_use_creature_states(self):
        _world, _buildings, wildlife = self.make_system()
        wildlife._has_line_of_sight = lambda *_coordinates: True

        def move_toward(actor, target_x, target_y, speed, dt):
            dx, dy = target_x - actor.x, target_y - actor.y
            distance = max(1.0, (dx * dx + dy * dy) ** 0.5)
            actor.x += dx / distance * speed * dt
            actor.y += dy / distance * speed * dt
            return False

        wildlife._move_toward = move_toward
        deer = Creature("animal:deer:test", "deer", 100, 100, 100, 100, "forest", 42)
        wildlife.creatures[deer.instance_id] = deer
        player = SimpleNamespace(x=130.0, y=100.0, dead=False)
        events = []
        for _ in range(10):
            wildlife._tick_creature(deer, 0.2, player, 12, "clear", events)
        self.assertEqual(deer.state, "fleeing")
        self.assertLess(deer.x, 100)

        hostile = Creature(
            "animal:cave_creature:test",
            "cave_creature",
            100,
            200,
            100,
            200,
            "mountain",
            CREATURES["cave_creature"].health,
        )
        wildlife.creatures[hostile.instance_id] = hostile
        player.x, player.y = 120.0, 200.0
        events.clear()
        for _ in range(3):
            wildlife._tick_creature(hostile, 0.2, player, 12, "clear", events)
        self.assertEqual(events[0].kind, "player_damage")
        self.assertEqual(events[0].amount, CREATURES["cave_creature"].damage)

    def test_day_night_sleep_hearing_and_lost_sight_behaviors(self):
        _world, _buildings, wildlife = self.make_system()
        deer = Creature(
            "animal:deer:night", "deer", 1000, 1000, 1000, 1000, "forest", 42
        )
        wolf = Creature(
            "animal:wolf:night",
            "wolf",
            1050,
            1000,
            1050,
            1000,
            "forest",
            64,
            state="sleeping",
        )
        wildlife.creatures[deer.instance_id] = deer
        wildlife.creatures[wolf.instance_id] = wolf
        player = SimpleNamespace(x=5000.0, y=5000.0, dead=False)
        wildlife._tick_creature(deer, 0.2, player, 22, "clear", [])
        wildlife._tick_creature(wolf, 0.2, player, 22, "clear", [])
        self.assertEqual(deer.state, "sleeping")
        self.assertNotEqual(wolf.state, "sleeping")

        wildlife.emit_noise(1060, 1000, 150, "attack")
        wildlife._hear_noise(wolf, CREATURES["wolf"])
        self.assertEqual(wolf.state, "searching")

        hostile = Creature(
            "animal:cave_creature:tracking",
            "cave_creature",
            1000,
            1200,
            1000,
            1200,
            "mountain",
            CREATURES["cave_creature"].health,
        )
        wildlife.creatures[hostile.instance_id] = hostile
        player.x, player.y = 1100.0, 1200.0
        wildlife._has_line_of_sight = lambda *_coordinates: True
        wildlife._tick_creature(hostile, 0.2, player, 12, "clear", [])
        self.assertEqual(hostile.state, "chasing")
        wildlife._has_line_of_sight = lambda *_coordinates: False
        wildlife._tick_creature(hostile, 0.2, player, 12, "clear", [])
        self.assertEqual(hostile.state, "searching")

    def test_wild_boar_charges_and_despawn_has_a_respawn_cooldown(self):
        _world, _buildings, wildlife = self.make_system()
        wildlife._has_line_of_sight = lambda *_coordinates: True
        moved_speeds = []

        def move_toward(actor, target_x, target_y, speed, dt):
            moved_speeds.append(speed)
            actor.x += (target_x - actor.x) / 100
            actor.y += (target_y - actor.y) / 100
            return False

        wildlife._move_toward = move_toward
        boar = Creature(
            "animal:wild_boar:charge",
            "wild_boar",
            1000,
            1000,
            1000,
            1000,
            "grassland",
            CREATURES["wild_boar"].health,
        )
        player = SimpleNamespace(x=1100.0, y=1000.0, dead=False)
        wildlife.creatures[boar.instance_id] = boar
        wildlife._tick_creature(boar, 0.2, player, 12, "clear", [])
        self.assertEqual(boar.state, "charging")
        self.assertEqual(
            moved_speeds[0],
            CREATURES["wild_boar"].speed
            * CREATURES["wild_boar"].charge_multiplier,
        )
        wildlife._remove_creature(boar.instance_id, remember=False)
        self.assertIn(boar.instance_id, wildlife.spawn_cooldowns)

    def test_active_population_is_capped_and_ai_runs_on_intervals(self):
        _world, _buildings, wildlife = self.make_system()
        wildlife._spawn_nearby = (
            lambda _x, _y, _hour, scan_caves=False: None
        )
        wildlife._has_line_of_sight = lambda *_coordinates: True
        wildlife._move_toward = lambda *_args: False
        for index in range(int(WILDLIFE_SETTINGS["max_active"])):
            x = 3000 + index % 8 * 20
            y = 3000 + index // 8 * 20
            actor_id = f"animal:deer:capacity{index}"
            wildlife.creatures[actor_id] = Creature(
                actor_id, "deer", x, y, x, y, "forest", 42
            )

        wildlife.update(
            0.2,
            SimpleNamespace(x=3070.0, y=3070.0, dead=False),
            12,
            "clear",
        )
        self.assertEqual(
            len(wildlife.creatures), int(WILDLIFE_SETTINGS["max_active"])
        )
        self.assertTrue(
            all(actor.ai_steps == 1 for actor in wildlife.creatures.values())
        )

    def test_predator_hunts_prey_and_harvest_is_atomic(self):
        _world, _buildings, wildlife = self.make_system()
        wildlife._has_line_of_sight = lambda *_coordinates: True
        wolf = Creature(
            "animal:wolf:test", "wolf", 100, 100, 100, 100, "forest", 64, hunger=1
        )
        deer = Creature("animal:deer:test", "deer", 115, 100, 115, 100, "forest", 42)
        wildlife.creatures[wolf.instance_id] = wolf
        wildlife.creatures[deer.instance_id] = deer
        wildlife._predator_hunting(wolf, CREATURES["wolf"])
        self.assertEqual(wolf.state, "hunting")
        wildlife._hunt_prey(wolf, CREATURES["wolf"], 0.2)
        self.assertEqual(deer.state, "dead")
        self.assertTrue(deer.loot)

        full_inventory = Inventory(capacity=1)
        result = wildlife.harvest_nearby(deer.x, deer.y, full_inventory)
        self.assertIsNotNone(result)
        self.assertFalse(result[0])
        self.assertEqual(deer.state, "dead")
        self.assertTrue(deer.loot)

        result = wildlife.harvest_nearby(deer.x, deer.y, Inventory())
        self.assertTrue(result[0])
        self.assertNotIn(deer.instance_id, wildlife.creatures)
        self.assertIn(deer.instance_id, wildlife.removed_ids)

    def test_wildlife_save_round_trip_and_invalid_actor_rejection(self):
        _world, buildings, wildlife = self.make_system(99)
        actor = Creature(
            "animal:deer:1:2", "deer", 360, 420, 360, 420, "forest", 31
        )
        wildlife.creatures[actor.instance_id] = actor
        wildlife.spawn_cooldowns["animal:rabbit:3:4"] = 12.0
        state = wildlife.export_state()
        restored_world = World(99)
        restored = WildlifeSystem(
            restored_world, BuildingSystem(restored_world), 99, state
        )
        restored_actor = restored.creatures[actor.instance_id]
        self.assertEqual(restored_actor.health, 31)
        self.assertEqual(restored.spawn_cooldowns["animal:rabbit:3:4"], 12)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            save_game_state(path, GameSave(99, wildlife_state=state))
            saved = load_game_save(path)
            self.assertIsNotNone(saved)
            self.assertEqual(saved.wildlife_state, state)

        malformed = {"creatures": [{**actor.to_dict(), "biome": []}]}
        with self.assertRaises(ValueError):
            WildlifeSystem(wildlife.world, buildings, 99, malformed)

    def test_game_routes_attack_and_harvest_and_persists_actor_state(self):
        with tempfile.TemporaryDirectory() as directory:
            save_path = Path(directory) / "world.json"
            game = Game(
                pygame.Surface((960, 640)),
                seed=321,
                save_path=save_path,
            )
            game.wildlife._has_line_of_sight = lambda *_coordinates: True
            deer = Creature(
                "animal:deer:game",
                "deer",
                game.player.x,
                game.player.y + 30,
                game.player.x,
                game.player.y + 30,
                "forest",
                42,
            )
            game.wildlife.creatures[deer.instance_id] = deer
            game.player.facing = (0, 1)
            game.handle_event(
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE)
            )
            self.assertLess(deer.health, 42)
            self.assertTrue(game.wildlife._noises)

            deer.state = "dead"
            deer.health = 0
            deer.remains_remaining = 30
            deer.loot = {"raw_meat": 2}
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e))
            self.assertEqual(game.inventory.items.get("raw_meat"), 2)
            self.assertNotIn(deer.instance_id, game.wildlife.creatures)

            game.wildlife.creatures["animal:deer:saved"] = Creature(
                "animal:deer:saved", "deer", 500, 500, 500, 500, "forest", 20
            )
            game._save_current_world()
            resumed = Game(
                pygame.Surface((960, 640)),
                save_path=save_path,
            )
            self.assertIn("animal:deer:saved", resumed.wildlife.creatures)
            self.assertEqual(resumed.world.seed, 321)


if __name__ == "__main__":
    unittest.main()
