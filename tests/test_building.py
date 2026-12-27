import json
import math
import tempfile
import unittest
from pathlib import Path

import pygame

from settings import TILE_SIZE
from src.building import (
    BUILDING_CATEGORIES,
    MAX_FUEL_SECONDS,
    STRUCTURES,
    BuildingSystem,
)
from src.crafting import CraftingSystem, RECIPES
from src.game import Game
from src.inventory import Inventory
from src.resources import ITEMS
from src.save import GameSave, load_game_save, save_game_state
from src.world import World


class BuildingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.font.init()

    def make_game(self, directory, seed=101):
        return Game(
            pygame.Surface((960, 640)),
            seed=seed,
            save_path=Path(directory) / "world.json",
        )

    def find_valid_position(
        self,
        buildings,
        structure_id,
        inventory,
        player_rect=None,
        player_position=None,
        radius=256,
    ):
        candidates = sorted(
            [
                (x, y)
                for y in range(-radius, radius + 1, TILE_SIZE)
                for x in range(-radius, radius + 1, TILE_SIZE)
            ],
            key=lambda point: math.hypot(*point),
        )
        for x, y in candidates:
            valid, _message = buildings.validate_placement(
                structure_id,
                x,
                y,
                0,
                inventory,
                player_rect,
                player_position,
            )
            if valid:
                return x, y
        self.fail(f"No valid nearby position for {structure_id}")

    def find_clear_shelter_cross(self, world):
        candidates = sorted(
            [
                (x, y)
                for y in range(-1024, 1025, TILE_SIZE)
                for x in range(-1024, 1025, TILE_SIZE)
            ],
            key=lambda point: math.hypot(*point),
        )
        for center_x, center_y in candidates:
            cells = (
                (center_x, center_y),
                (center_x - TILE_SIZE, center_y),
                (center_x + TILE_SIZE, center_y),
                (center_x, center_y - TILE_SIZE),
                (center_x, center_y + TILE_SIZE),
            )
            if all(
                world.terrain_at(x, y) != "water"
                and not world.colliders_near(
                    pygame.Rect(
                        x - TILE_SIZE // 2,
                        y - TILE_SIZE // 2,
                        TILE_SIZE,
                        TILE_SIZE,
                    )
                )
                for x, y in cells
            ):
                return center_x, center_y
        self.fail("Could not find a dry, clear shelter footprint")

    def place_with_kit(self, buildings, structure_id, inventory, x, y, rotation=0):
        definition = STRUCTURES[structure_id]
        before = inventory.items.get(definition.item_id, 0)
        valid, message, state = buildings.place(
            structure_id, x, y, rotation, inventory
        )
        self.assertTrue(valid, message)
        self.assertIsNotNone(state)
        self.assertEqual(
            inventory.items.get(definition.item_id, 0), before - 1
        )
        return state

    def test_definitions_cover_all_building_categories_and_items(self):
        self.assertEqual(len(STRUCTURES), 18)
        self.assertEqual(set(BUILDING_CATEGORIES), {"Basic", "Survival", "Advanced"})
        self.assertTrue(
            all(definition.item_id in ITEMS for definition in STRUCTURES.values())
        )

    def test_build_mode_rotation_and_cancel_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            game = self.make_game(directory)
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b))
            self.assertTrue(game.build_mode)
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_r))
            self.assertEqual(game.build_rotation, 1)
            game.handle_event(
                pygame.event.Event(
                    pygame.MOUSEBUTTONDOWN, button=3, pos=(500, 300)
                )
            )
            self.assertFalse(game.build_mode)

    def test_rotated_stair_footprint_and_orientation_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            game = self.make_game(directory, seed=107)
            game.inventory.add_many({"wooden_stairs": 1})
            candidates = sorted(
                [
                    (x, y)
                    for y in range(-256, 257, TILE_SIZE)
                    for x in range(-256, 257, TILE_SIZE)
                ],
                key=lambda point: math.hypot(*point),
            )
            position = next(
                (x, y)
                for x, y in candidates
                if game.buildings.validate_placement(
                    "wooden_stairs", x, y, 1, game.inventory
                )[0]
            )
            placed, message, stairs = game.buildings.place(
                "wooden_stairs", *position, 1, game.inventory
            )
            self.assertTrue(placed, message)
            self.assertEqual(game.buildings.structure_rect(stairs).size, (32, 64))
            destroyed, _drops = game.buildings.damage_structure(
                str(stairs["id"]), 10
            )
            self.assertFalse(destroyed)
            game._save_current_world()

            resumed = Game(
                pygame.Surface((960, 640)),
                save_path=Path(directory) / "world.json",
            )
            restored = resumed.buildings.structure(str(stairs["id"]))
            self.assertIsNotNone(restored)
            self.assertEqual(restored["rotation"], 1)
            self.assertEqual(restored["health"], 110)
            self.assertEqual(resumed.buildings.structure_rect(restored).size, (32, 64))

    def test_placement_checks_cost_water_collision_and_player_overlap(self):
        world = World(109)
        buildings = BuildingSystem(world)
        inventory = Inventory()
        inventory.add_many({"wooden_wall": 1})
        player_rect = pygame.Rect(-9, -12, 18, 24)

        valid, _message = buildings.validate_placement(
            "wooden_wall", 0, 0, 0, inventory, player_rect, (0, 0)
        )
        self.assertFalse(valid)

        x, y = self.find_valid_position(buildings, "wooden_wall", inventory)
        placed, _message, state = buildings.place(
            "wooden_wall", x, y, 0, inventory
        )
        self.assertTrue(placed)
        self.assertEqual(inventory.items.get("wooden_wall", 0), 0)
        collider = buildings.collider_for(state)
        self.assertIn(collider, buildings.colliders_near(collider.inflate(2, 2)))

        inventory.add_many({"wooden_wall": 1})
        placed_again, reason, _state = buildings.place(
            "wooden_wall", x, y, 0, inventory
        )
        self.assertFalse(placed_again)
        self.assertIn("occupies this layer", reason)
        self.assertEqual(inventory.items.get("wooden_wall", 0), 1)
        self.assertIsNotNone(state)

        materials = Inventory({"wood": 5, "fiber": 2})
        blocked, _message, _state = buildings.place(
            "wooden_wall", x, y, 0, materials
        )
        self.assertFalse(blocked)
        self.assertEqual(materials.items, {"wood": 5, "fiber": 2})
        material_position = self.find_valid_position(
            buildings, "wooden_wall", materials
        )
        paid, message, _state = buildings.place(
            "wooden_wall", *material_position, 0, materials
        )
        self.assertTrue(paid, message)
        self.assertEqual(materials.items, {})

        no_materials = Inventory()
        valid, reason = buildings.validate_placement(
            "wooden_floor", x, y, 0, no_materials
        )
        self.assertFalse(valid)
        self.assertIn("Missing", reason)

        water_inventory = Inventory({"wood": 5, "fiber": 2})
        water_position = next(
            (water_x, water_y)
            for water_x in range(-4000, 4001, 64)
            for water_y in range(-4000, 4001, 64)
            if world.terrain_at(water_x, water_y) == "water"
        )
        valid, reason = buildings.validate_placement(
            "wooden_wall", *water_position, 0, water_inventory
        )
        self.assertFalse(valid)
        self.assertEqual(reason, "Cannot build on water")

    def test_shelter_requires_floor_roof_and_four_closed_barriers(self):
        world = World(113)
        buildings = BuildingSystem(world)
        inventory = Inventory()
        inventory.add_many(
            {
                "wooden_floor": 1,
                "wooden_roof": 1,
                "wooden_wall": 3,
                "wooden_door": 1,
            }
        )
        center_x, center_y = self.find_clear_shelter_cross(world)
        self.place_with_kit(
            buildings, "wooden_floor", inventory, center_x, center_y
        )
        self.place_with_kit(
            buildings, "wooden_roof", inventory, center_x, center_y
        )
        walls = []
        wall_positions = (
            (center_x - TILE_SIZE, center_y),
            (center_x + TILE_SIZE, center_y),
            (center_x, center_y - TILE_SIZE),
        )
        for x, y in wall_positions:
            walls.append(
                self.place_with_kit(buildings, "wooden_wall", inventory, x, y)
            )
        self.assertFalse(buildings.is_sheltered(center_x, center_y))
        self.place_with_kit(
            buildings,
            "wooden_door",
            inventory,
            center_x,
            center_y + TILE_SIZE,
        )
        self.assertTrue(buildings.is_sheltered(center_x, center_y))
        buildings.toggle_door(str(buildings.structures[-1]["id"]))
        self.assertFalse(buildings.is_sheltered(center_x, center_y))

    def test_storage_transfers_are_atomic_and_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            game = self.make_game(directory, seed=127)
            game.inventory.add_many({"storage_chest": 1, "wood": 3})
            x, y = self.find_valid_position(
                game.buildings,
                "storage_chest",
                game.inventory,
                game.player.rect,
                (game.player.x, game.player.y),
                radius=160,
            )
            chest = self.place_with_kit(
                game.buildings, "storage_chest", game.inventory, x, y
            )
            game.player.x = float(chest["x"] + 40)
            game.player.y = float(chest["y"])
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e))
            self.assertEqual(game.open_storage_id, chest["id"])

            player_grid = game._storage_grid_rect("player")
            wood_slot = next(
                index
                for index, stack in enumerate(game.inventory.slots)
                if stack is not None and stack.item_id == "wood"
            )
            game._handle_storage_click(
                (
                    player_grid.x + (wood_slot % 6) * 51 + 20,
                    player_grid.y + (wood_slot // 6) * 51 + 20,
                )
            )
            storage = game.buildings.storage_inventory(str(chest["id"]))
            self.assertEqual(storage.items, {"wood": 3})
            self.assertEqual(game.inventory.items.get("wood", 0), 0)

            game._save_current_world()
            resumed = Game(
                pygame.Surface((960, 640)),
                save_path=Path(directory) / "world.json",
            )
            saved_chest = resumed.buildings.structure(str(chest["id"]))
            self.assertIsNotNone(saved_chest)
            self.assertEqual(
                resumed.buildings.storage_inventory(str(chest["id"])).items,
                {"wood": 3},
            )

            resumed.open_storage_id = str(chest["id"])
            storage_grid = resumed._storage_grid_rect("storage")
            resumed._handle_storage_click(
                (storage_grid.x + 20, storage_grid.y + 20)
            )
            self.assertEqual(resumed.inventory.items, {"wood": 3})
            self.assertEqual(
                resumed.buildings.storage_inventory(str(chest["id"])).items, {}
            )

    def test_fuelled_stations_require_fuel_and_stop_when_empty(self):
        world = World(131)
        buildings = BuildingSystem(world)
        inventory = Inventory()
        inventory.add_many({"campfire": 1, "wood": 1})
        x, y = self.find_valid_position(buildings, "campfire", inventory)
        fire = self.place_with_kit(buildings, "campfire", inventory, x, y)
        self.assertNotIn("campfire", buildings.available_stations(x, y))
        fueled, _message = buildings.add_fuel(
            str(fire["id"]), "wood", inventory
        )
        self.assertTrue(fueled)
        lit, _message = buildings.toggle_fire(str(fire["id"]))
        self.assertTrue(lit)
        self.assertIn("campfire", buildings.available_stations(x, y))
        buildings.update(MAX_FUEL_SECONDS + 1, "clear")
        self.assertFalse(fire["lit"])
        self.assertNotIn("campfire", buildings.available_stations(x, y))

    def test_workbench_and_lit_cooking_station_gate_recipes(self):
        world = World(133)
        buildings = BuildingSystem(world)
        kits = Inventory()
        kits.add_many(
            {"workbench": 1, "cooking_station": 1, "wood": 1}
        )
        workbench_position = self.find_valid_position(
            buildings, "workbench", kits
        )
        workbench = self.place_with_kit(
            buildings, "workbench", kits, *workbench_position
        )
        recipe = RECIPES["iron_ingot"]
        materials = Inventory(recipe.ingredients)
        crafting = CraftingSystem()
        started, message = crafting.start(
            recipe.recipe_id,
            materials,
            buildings.available_stations(10000, 10000),
        )
        self.assertFalse(started)
        self.assertIn("workbench", message)
        self.assertEqual(materials.items, recipe.ingredients)
        self.assertIn(
            "workbench",
            buildings.available_stations(
                float(workbench["x"]), float(workbench["y"])
            ),
        )

        cooking_position = self.find_valid_position(
            buildings, "cooking_station", kits
        )
        cooking_station = self.place_with_kit(
            buildings, "cooking_station", kits, *cooking_position
        )
        station_x = float(cooking_station["x"])
        station_y = float(cooking_station["y"])
        self.assertNotIn(
            "campfire", buildings.available_stations(station_x, station_y)
        )
        fueled, _message = buildings.add_fuel(
            str(cooking_station["id"]), "wood", kits
        )
        self.assertTrue(fueled)
        lit, _message = buildings.toggle_fire(str(cooking_station["id"]))
        self.assertTrue(lit)
        cooking_recipe = RECIPES["clean_water"]
        cooking_materials = Inventory(cooking_recipe.ingredients)
        started, message = crafting.start(
            cooking_recipe.recipe_id,
            cooking_materials,
            buildings.available_stations(station_x, station_y),
        )
        self.assertTrue(started, message)

    def test_collector_produces_water_only_in_rain_and_damage_can_be_repaired(self):
        world = World(137)
        buildings = BuildingSystem(world)
        inventory = Inventory()
        inventory.add_many(
            {
                "water_collector": 1,
                "wooden_wall": 1,
                "wood": 2,
            }
        )
        x, y = self.find_valid_position(
            buildings, "water_collector", inventory
        )
        collector = self.place_with_kit(
            buildings, "water_collector", inventory, x, y
        )
        collector_definition = STRUCTURES["water_collector"]
        buildings.update(collector_definition.collector_period_seconds, "clear")
        self.assertEqual(collector["collector_water"], 0)
        buildings.update(collector_definition.collector_period_seconds, "rain")
        restored_buildings = BuildingSystem(
            World(137), buildings.export_state()
        )
        restored_collector = restored_buildings.structure(str(collector["id"]))
        self.assertIsNotNone(restored_collector)
        self.assertEqual(restored_collector["collector_water"], 1)
        collected, _message = buildings.collect_water(
            str(collector["id"]), inventory
        )
        self.assertTrue(collected)
        self.assertEqual(inventory.items.get("water", 0), 1)

        wall_x, wall_y = self.find_valid_position(
            buildings, "wooden_wall", inventory
        )
        wall = self.place_with_kit(
            buildings, "wooden_wall", inventory, wall_x, wall_y
        )
        destroyed, _drops = buildings.damage_structure(
            str(wall["id"]), 1
        )
        self.assertFalse(destroyed)
        self.assertLess(wall["health"], STRUCTURES["wooden_wall"].max_health)
        repaired, _message = buildings.repair(str(wall["id"]), inventory)
        self.assertTrue(repaired)
        self.assertGreater(wall["health"], STRUCTURES["wooden_wall"].max_health - 1)
        destroyed, drops = buildings.damage_structure(
            str(wall["id"]), STRUCTURES["wooden_wall"].max_health
        )
        self.assertTrue(destroyed)
        self.assertIn("wood", drops)

    def test_version_four_campfires_migrate_to_structures(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.json"
            save_game_state(path, GameSave(seed=149, campfires=[{"x": 0.0, "y": 0.0}]))
            data = json.loads(path.read_text(encoding="utf-8"))
            data["version"] = 4
            data.pop("structures", None)
            path.write_text(json.dumps(data), encoding="utf-8")

            saved = load_game_save(path)
            self.assertIsNotNone(saved)
            buildings = BuildingSystem(
                World(saved.seed), saved.structures, saved.campfires
            )
            self.assertEqual(len(buildings.structures), 1)
            self.assertTrue(buildings.structures[0]["lit"])


if __name__ == "__main__":
    unittest.main()
