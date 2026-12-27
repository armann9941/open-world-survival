import tempfile
import unittest
from pathlib import Path

import pygame

from settings import CHUNK_SIZE
from src.game import Game
from src.gathering import GatheringSystem
from src.inventory import Inventory
from src.resources import GATHERABLES, RESOURCES
from src.save import GameSave, load_game_save, save_game_state
from src.tools import ToolBelt
from src.world import Prop


class TestWorld:
    def __init__(self, prop, seed=17):
        self.props = [prop]
        self.seed = seed

    def interactive_props_near(self, area):
        return [
            prop for prop in self.props
            if prop.node_id is not None and area.collidepoint(prop.x, prop.y)
        ]


def make_target(kind, x=20, y=0):
    return Prop(
        kind, x, y, pygame.Rect(x - 5, y - 5, 10, 10),
        "grassland", f"test:{kind}",
    )


class GatheringTests(unittest.TestCase):
    def make_system(self, kind, tool=None, x=20, inventory=None, saved_states=None):
        target = make_target(kind, x)
        world = TestWorld(target)
        items = inventory or Inventory()
        tools = ToolBelt()
        if tool is None:
            required = GATHERABLES[kind].required_tools
            tool = required[0] if required else "basic_harvesting_tool"
        tools.select(tool)
        system = GatheringSystem(world, items, tools, world.seed, saved_states)
        return system, items, tools, target

    def test_gathers_every_resource_kind(self):
        cases = (
            ("tree", "wood"),
            ("rock", "stone"),
            ("bush", "fiber"),
            ("berry_plant", "berries"),
            ("mushroom_patch", "mushrooms"),
            ("water_source", "water"),
            ("deposit_iron", "iron_ore"),
            ("deposit_coal", "coal"),
            ("deposit_copper", "copper"),
            ("deposit_crystal", "rare_crystal"),
        )
        for kind, resource_id in cases:
            with self.subTest(kind=kind):
                system, inventory, _tools, _target = self.make_system(kind)
                result = system.update(0, 0, 2.0, True, now=100)

                self.assertIsNotNone(result)
                self.assertFalse(result.error)
                self.assertGreater(inventory.items.get(resource_id, 0), 0)

    def test_tool_requirements_and_durability(self):
        system, inventory, tools, target = self.make_system(
            "deposit_iron", tool="wooden_axe"
        )
        blocked = system.update(target.x, target.y, 2.0, True, now=100)

        self.assertTrue(blocked.error)
        self.assertIn("Requires", blocked.message)
        self.assertEqual(inventory.items, {})
        self.assertEqual(tools.active_durability, tools.active.durability)

        tools.select("stone_pickaxe")
        gathered = system.update(target.x, target.y, 2.0, True, now=100)
        self.assertFalse(gathered.error)
        self.assertEqual(tools.active_durability, tools.active.durability - 1)

    def test_tool_speed_and_harvest_power_affect_gathering(self):
        wooden_system, _inventory, _tools, wooden_target = self.make_system(
            "tree", tool="wooden_axe"
        )
        stone_system, _inventory, _tools, stone_target = self.make_system(
            "tree", tool="stone_axe"
        )
        wooden_result = wooden_system.update(
            wooden_target.x, wooden_target.y, 0.9, True, now=100
        )
        stone_result = stone_system.update(
            stone_target.x, stone_target.y, 0.9, True, now=100
        )

        self.assertIsNone(wooden_result)
        self.assertGreater(wooden_system.progress, 0)
        self.assertFalse(stone_result.error)
        self.assertEqual(
            stone_system.node_states[stone_target.node_id].health,
            GATHERABLES["tree"].health - 2,
        )

    def test_interaction_range_and_inventory_capacity(self):
        system, _inventory, _tools, _target = self.make_system("tree", x=100)
        system.update(0, 0, 2.0, True, now=100)
        self.assertIsNone(system.current_target)

        full_inventory = Inventory({"wood": 99 * 24})
        system, _inventory, tools, target = self.make_system(
            "tree", inventory=full_inventory
        )
        initial_durability = tools.active_durability
        result = system.update(target.x, target.y, 2.0, True, now=100)

        self.assertTrue(result.error)
        self.assertEqual(result.message, "Inventory full")
        self.assertEqual(system.node_states[target.node_id].health, GATHERABLES["tree"].health)
        self.assertEqual(tools.active_durability, initial_durability)

    def test_depletion_and_regeneration(self):
        system, inventory, _tools, target = self.make_system("berry_plant")
        definition = GATHERABLES["berry_plant"]
        for _ in range(definition.health):
            result = system.update(target.x, target.y, 2.0, True, now=100)
            self.assertFalse(result.error)

        state = system.node_states[target.node_id]
        self.assertEqual(state.health, 0)
        self.assertEqual(state.regrow_at, 100 + definition.regeneration_seconds)
        depleted = system.update(target.x, target.y, 2.0, True, now=101)
        self.assertTrue(depleted.error)
        gathered_after_regrow = system.update(
            target.x, target.y, 2.0, True, now=100 + definition.regeneration_seconds
        )
        self.assertFalse(gathered_after_regrow.error)
        self.assertGreater(inventory.items["berries"], 0)

    def test_node_health_and_inventory_survive_save_reload(self):
        system, inventory, tools, target = self.make_system("tree")
        system.update(target.x, target.y, 2.0, True, now=100)
        saved = GameSave(
            17,
            inventory.to_dict(),
            tools.to_dict(),
            system.export_node_states(),
            tools.selected_tool,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            save_game_state(path, saved)
            loaded = load_game_save(path)

        self.assertEqual(loaded.inventory, inventory.to_dict())
        self.assertEqual(loaded.tool_durability, tools.to_dict())
        self.assertEqual(loaded.node_states, system.export_node_states())
        self.assertEqual(loaded.node_states[target.node_id]["harvest_count"], 1)

    def test_game_persists_a_gathered_node_and_inventory(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            game = Game(pygame.Surface((960, 640)), seed=43, save_path=path)
            nearby_area = pygame.Rect(0, 0, CHUNK_SIZE, CHUNK_SIZE)
            target = next(
                prop
                for prop in game.world.interactive_props_near(nearby_area)
                if prop.kind in GATHERABLES and GATHERABLES[prop.kind].required_tools
            )
            game.player.x, game.player.y = target.x, target.y
            game.tools.select(GATHERABLES[target.kind].required_tools[0])
            result = game.gathering.update(target.x, target.y, 2.0, True, now=100)
            self.assertFalse(result.error)
            game._on_gathered(result)

            resumed = Game(pygame.Surface((960, 640)), save_path=path)

            self.assertEqual(resumed.world.seed, 43)
            self.assertEqual(resumed.inventory.to_dict(), game.inventory.to_dict())
            self.assertEqual(
                resumed.gathering.export_node_states(),
                game.gathering.export_node_states(),
            )

    def test_saved_harvest_does_not_duplicate_first_drop(self):
        system, inventory, tools, target = self.make_system("tree")
        first_result = system.update(target.x, target.y, 2.0, True, now=100)
        original_count = inventory.items["wood"]
        saved_states = system.export_node_states()

        resumed, resumed_inventory, _tools, _target = self.make_system(
            "tree",
            tool=tools.selected_tool,
            inventory=Inventory(inventory.to_dict()),
            saved_states=saved_states,
        )
        resumed.update(target.x, target.y, 2.0, True, now=100)

        self.assertEqual(first_result.drops[0][0], "wood")
        self.assertGreater(resumed_inventory.items["wood"], original_count)
        self.assertEqual(resumed.node_states[target.node_id].harvest_count, 2)

    def test_biomes_define_gatherable_resource_rules(self):
        from src.biomes import BIOMES

        self.assertIn("berry_plant", dict(BIOMES["forest"].spawn_weights))
        self.assertIn("berry_plant", dict(BIOMES["grassland"].spawn_weights))
        self.assertIn("mushroom_patch", dict(BIOMES["swamp"].spawn_weights))
        for mineral in ("deposit_stone", "deposit_iron", "deposit_copper", "deposit_coal"):
            self.assertIn(mineral, dict(BIOMES["mountain"].spawn_weights))
        self.assertIn("cactus", dict(BIOMES["desert"].spawn_weights))
        self.assertIn("rare_crystal", RESOURCES)

    def test_generated_biomes_contain_their_configured_gatherables(self):
        from collections import Counter

        from src.world import World

        world = World(17)
        spawned = Counter(
            (prop.biome, prop.kind)
            for chunk_y in range(-4, 5)
            for chunk_x in range(-4, 5)
            for prop in world.get_chunk(chunk_x, chunk_y).props
        )

        self.assertGreater(spawned[("grassland", "berry_plant")], 0)
        self.assertGreater(spawned[("forest", "mushroom_patch")], 0)
        self.assertGreater(spawned[("swamp", "mushroom_patch")], 0)
        self.assertGreater(spawned[("mountain", "deposit_copper")], 0)

    def test_world_exposes_water_tiles_as_interaction_nodes(self):
        from src.world import World

        world = World(17)
        water_tile = next(
            (tile_x, tile_y)
            for tile_x in range(-80, 81)
            for tile_y in range(-80, 81)
            if world.terrain_at(
                tile_x * 32 + 16, tile_y * 32 + 16
            ) == "water"
        )
        center_x = water_tile[0] * 32 + 16
        center_y = water_tile[1] * 32 + 16
        nodes = world.interactive_props_near(
            pygame.Rect(center_x - 1, center_y - 1, 2, 2)
        )

        self.assertTrue(any(node.kind == "water_source" for node in nodes))

    def test_phase_two_seed_save_migrates_to_resource_save(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            path.write_text('{"version": 1, "seed": 73}', encoding="utf-8")

            game = Game(pygame.Surface((960, 640)), save_path=path)
            migrated = load_game_save(path)

        self.assertEqual(game.world.seed, 73)
        self.assertEqual(migrated.seed, 73)
        self.assertEqual(migrated.inventory, {})
        self.assertEqual(migrated.selected_tool, "basic_harvesting_tool")


if __name__ == "__main__":
    unittest.main()
