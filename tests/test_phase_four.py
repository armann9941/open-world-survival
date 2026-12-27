import tempfile
import unittest
from pathlib import Path

import pygame

from src.crafting import RECIPES, CraftingSystem
from src.equipment import EquipmentSystem
from src.game import Game
from src.inventory import Inventory
from src.resources import ITEMS
from src.save import load_game_save, save_game_state, GameSave


class PhaseFourTests(unittest.TestCase):
    def test_inventory_stacks_move_split_and_remove_atomically(self):
        inventory = Inventory({"wood": 100}, capacity=3)
        self.assertEqual(inventory.used_slots, 2)
        self.assertEqual(inventory.slots[0].quantity, 99)
        self.assertTrue(inventory.split(0, 20))
        self.assertEqual(inventory.items["wood"], 100)
        self.assertEqual(inventory.used_slots, 3)
        self.assertFalse(inventory.add_many({"stone": 1}))
        self.assertEqual(inventory.items, {"wood": 100})
        self.assertFalse(inventory.remove_many({"wood": 101}))
        self.assertEqual(inventory.items["wood"], 100)

    def test_each_configured_recipe_crafts_exactly_once(self):
        for recipe in RECIPES.values():
            with self.subTest(recipe=recipe.recipe_id):
                inventory = Inventory(recipe.ingredients, capacity=24)
                crafting = CraftingSystem()
                stations = {recipe.station} if recipe.station is not None else set()
                started, _message = crafting.start(
                    recipe.recipe_id, inventory, stations
                )
                self.assertTrue(started)
                self.assertEqual(inventory.items, {})
                self.assertTrue(crafting.update(recipe.craft_seconds, inventory))
                self.assertEqual(inventory.items, recipe.output)
                self.assertFalse(crafting.update(recipe.craft_seconds, inventory))
                self.assertEqual(inventory.items, recipe.output)

    def test_recipe_rejects_missing_material_without_consuming_items(self):
        inventory = Inventory({"wood": 2})
        crafting = CraftingSystem()
        started, message = crafting.start("wooden_axe", inventory)

        self.assertFalse(started)
        self.assertIn("Missing", message)
        self.assertEqual(inventory.items, {"wood": 2})

    def test_cooking_recipes_require_a_campfire_station(self):
        inventory = Inventory({"raw_meat": 1, "coal": 1})
        crafting = CraftingSystem()
        started, message = crafting.start("cooked_meat", inventory)

        self.assertFalse(started)
        self.assertIn("campfire", message)
        self.assertEqual(inventory.items, {"raw_meat": 1, "coal": 1})
        self.assertTrue(
            crafting.start("cooked_meat", inventory, {"campfire"})[0]
        )

    def test_completed_craft_waits_for_inventory_space_without_losing_output(self):
        inventory = Inventory({"wood": 4}, capacity=1)
        crafting = CraftingSystem()
        self.assertTrue(crafting.start("wooden_floor", inventory)[0])
        self.assertTrue(inventory.add_many({"iron_ingot": 1}))

        self.assertFalse(crafting.update(1.0, inventory))
        self.assertEqual(crafting.progress, 1.0)
        self.assertEqual(inventory.items, {"iron_ingot": 1})
        self.assertTrue(inventory.remove("iron_ingot", 1))
        self.assertTrue(crafting.update(0.0, inventory))
        self.assertEqual(inventory.items, {"wooden_floor": 1})

    def test_equipping_backpack_adds_and_removes_capacity(self):
        inventory = Inventory({"basic_backpack": 1}, capacity=24)
        equipment = EquipmentSystem()
        success, _message = equipment.equip(inventory, 0)

        self.assertTrue(success)
        self.assertEqual(inventory.capacity, 36)
        self.assertEqual(equipment.slots["backpack"], "basic_backpack")
        success, _message = equipment.unequip(inventory, "backpack")

        self.assertTrue(success)
        self.assertEqual(inventory.capacity, 24)
        self.assertEqual(inventory.items, {"basic_backpack": 1})

    def test_game_consumable_drop_pickup_and_save_round_trip(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            game = Game(pygame.Surface((960, 640)), seed=31, save_path=path)
            game.inventory.add_many({"berries": 3})
            game.player.hunger = 70
            game.selected_inventory_slot = 0
            game.show_inventory = True
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_u))
            self.assertEqual(game.player.hunger, 88)
            self.assertEqual(game.inventory.items["berries"], 2)

            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x))
            self.assertEqual(game.inventory.items, {})
            self.assertEqual(len(game.ground_drops), 1)
            resumed = Game(pygame.Surface((960, 640)), save_path=path)
            self.assertEqual(resumed.inventory.items, {})
            self.assertEqual(len(resumed.ground_drops), 1)

            resumed._pickup_ground_drops()
            self.assertEqual(resumed.inventory.items, {"berries": 2})
            self.assertEqual(resumed.ground_drops, [])

    def test_phase_four_save_restores_slots_equipment_and_craft_progress(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            inventory = Inventory({"wood": 3, "branch": 2, "fiber": 1})
            crafting = CraftingSystem()
            self.assertTrue(crafting.start("wooden_axe", inventory)[0])
            state = GameSave(
                seed=27,
                inventory=inventory.to_dict(),
                inventory_slots=inventory.to_slots(),
                equipment=EquipmentSystem().to_dict(),
                craft_job=crafting.to_dict(),
            )
            save_game_state(path, state)
            loaded = load_game_save(path)

        self.assertEqual(loaded.inventory_slots, inventory.to_slots())
        self.assertEqual(loaded.craft_job, crafting.to_dict())
        self.assertIn("wooden_axe", ITEMS)

    def test_phase_three_save_migrates_without_losing_resources(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            path.write_text(
                '{"version":2,"seed":19,"inventory":{"wood":7},'
                '"tool_durability":{"wooden_axe":40},'
                '"node_states":{},"selected_tool":"wooden_axe"}',
                encoding="utf-8",
            )
            loaded = load_game_save(path)

        self.assertEqual(loaded.seed, 19)
        self.assertEqual(loaded.inventory, {"wood": 7})
        self.assertIsNone(loaded.inventory_slots)
        self.assertEqual(loaded.equipment, {})

    def test_crafting_button_and_equipped_iron_tool_render(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            game = Game(
                pygame.Surface((960, 640)),
                seed=53,
                save_path=Path(directory) / "world.json",
            )
            game.inventory.add_many({"wood": 3, "branch": 2, "fiber": 1})
            game.show_inventory = True
            game.show_crafting = True
            game._handle_inventory_click((807, 543))
            self.assertEqual(game.crafting.job.recipe_id, "wooden_axe")

            game.crafting.job = None
            game.inventory.add_many({"iron_axe": 1})
            game._equip_selected_item()
            self.assertEqual(game.tools.selected_tool, "iron_axe")
            game.draw()


if __name__ == "__main__":
    unittest.main()
