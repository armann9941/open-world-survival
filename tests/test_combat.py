import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pygame

from src.game import Game
from src.bosses import BOSSES, BossActor, BossSystem
from src.camera import Camera
from src.combat import ARMOR, WEAPONS, CombatSystem
from src.crafting import RECIPES
from src.equipment import EquipmentSystem
from src.inventory import Inventory
from src.player import Player
from src.save import GameSave, load_game_save, save_game_state
from src.tools import ToolBelt
from src.wildlife import Creature, WildlifeSystem
from src.building import BuildingSystem
from src.world import World


class CombatTests(unittest.TestCase):
    def make_combat(self, equipped="wooden_club", inventory=None, seed=51):
        world = World(seed)
        buildings = BuildingSystem(world)
        wildlife = WildlifeSystem(world, buildings, seed)
        equipment = EquipmentSystem({"main_hand": equipped})
        items = Inventory(inventory or {})
        player = Player()
        tools = ToolBelt()
        combat = CombatSystem(
            equipment, items, tools, player, seed=seed
        )
        bosses = BossSystem(world, seed=seed)
        return world, buildings, wildlife, bosses, equipment, items, player, tools, combat

    def test_configured_weapons_and_armor_have_crafting_and_valid_stats(self):
        self.assertTrue(
            {
                "wooden_club",
                "stone_axe",
                "iron_axe",
                "basic_spear",
                "iron_sword",
                "heavy_hammer",
                "bow",
                "improved_bow",
                "crossbow",
            }.issubset(WEAPONS)
        )
        self.assertTrue(
            {"leather_armor", "reinforced_armor", "iron_armor"}.issubset(ARMOR)
        )
        self.assertTrue(set(WEAPONS).issubset(RECIPES))
        self.assertTrue(
            all(definition.durability > 0 for definition in WEAPONS.values())
        )

    def test_melee_attack_uses_weapon_stamina_cooldown_and_durability(self):
        (
            _world, _buildings, wildlife, bosses, _equipment,
            _inventory, player, tools, combat,
        ) = self.make_combat()
        wildlife._has_line_of_sight = lambda *_coordinates: True
        _buildings.colliders_near = lambda _area: []
        deer = Creature(
            "animal:deer:combat", "deer", 0, 36, 0, 36, "forest", 42
        )
        wildlife.creatures[deer.instance_id] = deer
        player.facing = (0, 1)

        result = combat.attack(0, 0, player.facing, wildlife, bosses, "heavy")

        self.assertGreater(result.damage, 0)
        self.assertLess(deer.health, 42)
        self.assertGreater(deer.y, 36)
        self.assertLess(player.stamina, 100)
        self.assertEqual(combat.weapon_remaining, 99)
        self.assertEqual(tools.durability["wooden_axe"], 70)
        self.assertEqual(
            combat.attack(0, 0, player.facing, wildlife, bosses).message,
            "You need a moment before attacking again",
        )

    def test_ranged_attack_consumes_ammo_and_projectile_hits_target(self):
        (
            world, buildings, wildlife, bosses, _equipment,
            inventory, player, _tools, combat,
        ) = self.make_combat("bow", {"arrows": 2})
        world.colliders_near = lambda _area: []
        buildings.colliders_near = lambda _area: []
        target = Creature(
            "animal:rabbit:projectile", "rabbit", 0, 62, 0, 62, "forest", 25
        )
        wildlife.creatures[target.instance_id] = target

        result = combat.attack(0, 0, (0, 1), wildlife, bosses)
        self.assertTrue(result.projectile)
        self.assertEqual(inventory.items["arrows"], 1)
        combat.update_projectiles(0.12, player, wildlife, bosses, world, buildings)
        self.assertLess(target.health, 25)
        self.assertEqual(combat.weapon_remaining, 109)

    def test_block_dodge_armor_and_environmental_damage(self):
        (
            _world, _buildings, _wildlife, _bosses, _equipment,
            _inventory, player, _tools, combat,
        ) = self.make_combat("iron_sword")
        combat.equipment.slots["head"] = "iron_helmet"
        combat.equipment.slots["body"] = "iron_armor"
        combat.blocking = True
        mitigated = combat.mitigate_damage(100)
        self.assertLess(mitigated, 20)
        self.assertEqual(combat.armor_durability["iron_helmet"], ARMOR["iron_helmet"].durability - 1)
        self.assertEqual(combat.armor_durability["iron_armor"], ARMOR["iron_armor"].durability - 1)
        self.assertTrue(combat.start_dodge((1, 0)))
        self.assertEqual(combat.mitigate_damage(20), 0)
        self.assertEqual(combat.mitigate_damage(20, "exposure"), 20)
        self.assertNotEqual(combat.take_dodge_step(0.1), (0, 0))
        combat.armor_durability["iron_helmet"] = 0
        self.assertEqual(combat.protection_bonus(), 12)

    def test_boss_defeat_reward_is_one_time_and_persists(self):
        world = World(92)
        bosses = BossSystem(world, seed=92)
        definition = BOSSES["forest_guardian"]
        bosses.spawned.add(definition.boss_id)
        bosses.actors[definition.boss_id] = BossActor(
            definition.boss_id, 1200, 1200, definition.health
        )

        first = bosses.damage(definition.boss_id, definition.health + 20)
        second = bosses.damage(definition.boss_id, 1000)

        self.assertTrue(first.defeated)
        self.assertEqual(first.rewards, definition.reward)
        self.assertFalse(second.defeated)
        self.assertEqual(second.rewards, {})
        state = bosses.export_state()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "combat-save.json"
            save_game_state(path, GameSave(92, boss_state=state))
            restored = load_game_save(path)
            self.assertIsNotNone(restored)
            self.assertEqual(restored.boss_state, state)
            migrated = json.loads(path.read_text(encoding="utf-8"))
            migrated["version"] = 6
            migrated.pop("boss_state")
            migrated.pop("combat_state")
            path.write_text(json.dumps(migrated), encoding="utf-8")
            old_save = load_game_save(path)
            self.assertIsNotNone(old_save)
            self.assertEqual(old_save.boss_state, {})
            self.assertEqual(old_save.combat_state, {})

    def test_boss_encounter_spawns_telegraphs_and_attacks(self):
        pygame.font.init()
        world = World(93)
        buildings = BuildingSystem(world)
        wildlife = WildlifeSystem(world, buildings, 93)
        bosses = BossSystem(world, seed=93)
        actor = BossActor("forest_guardian", 135, 100, BOSSES["forest_guardian"].health)
        actor.attack_cooldown = 0
        bosses.spawned.add(actor.boss_id)
        bosses.actors[actor.boss_id] = actor
        player = Player(100, 100)

        self.assertEqual(bosses.update(0.1, player, buildings, wildlife), [])
        self.assertGreater(actor.windup, 0)
        events = bosses.update(1.0, player, buildings, wildlife)
        self.assertEqual(events[0].kind, "player_damage")
        self.assertEqual(events[0].amount, 22)
        world.colliders_near = lambda _area: []
        previous_x = actor.x
        bosses.knockback(actor.boss_id, (1, 0), 20)
        self.assertEqual(actor.x, previous_x + 20)

        camera = Camera(960, 640)
        camera.follow(actor.x, actor.y)
        surface = pygame.Surface((960, 640))
        bosses.draw(surface, camera, pygame.font.Font(None, 22))

    def test_cave_boss_and_final_boss_unlock_in_order(self):
        world = World(94)
        world.biome_at = lambda _x, _y: SimpleNamespace(name="Mountain")
        world.terrain_at = lambda _x, _y: "grass"
        world.colliders_near = lambda _area: []
        world.chunks_in = lambda _area: [
            SimpleNamespace(
                props=[SimpleNamespace(kind="cave_entrance", x=1200, y=0)]
            )
        ]
        buildings = BuildingSystem(world)
        buildings.colliders_near = lambda _area: []
        wildlife = WildlifeSystem(world, buildings, 94)
        bosses = BossSystem(world, seed=94)
        player = Player(1200, 0)

        events = bosses.update(0.1, player, buildings, wildlife)
        self.assertEqual(events[0].boss_id, "cave_beast")
        self.assertIn("cave_beast", bosses.actors)

        forest = BOSSES["forest_guardian"]
        bosses.spawned.add(forest.boss_id)
        bosses.actors[forest.boss_id] = BossActor(
            forest.boss_id, 1150, 0, forest.health
        )
        bosses.damage(forest.boss_id, forest.health)
        bosses.damage("cave_beast", BOSSES["cave_beast"].health)
        unlock_events = bosses.update(1.1, player, buildings, wildlife)
        self.assertIn("ancient_warden", {event.boss_id for event in unlock_events})

    def test_game_attack_input_and_weapon_state_survive_reload(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            game = Game(pygame.Surface((960, 640)), seed=72, save_path=path)
            game.wildlife._has_line_of_sight = lambda *_coordinates: True
            target = Creature(
                "animal:deer:input", "deer",
                game.player.x, game.player.y + 30,
                game.player.x, game.player.y + 30, "forest", 42,
            )
            game.wildlife.creatures[target.instance_id] = target
            game.handle_event(
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_q)
            )
            game.handle_event(
                pygame.event.Event(pygame.KEYUP, key=pygame.K_q)
            )
            self.assertLess(target.health, 42)
            game._save_current_world()

            resumed = Game(pygame.Surface((960, 640)), save_path=path)
            self.assertEqual(resumed.combat.attack_count, 1)
            self.assertIn(target.instance_id, resumed.wildlife.creatures)


if __name__ == "__main__":
    unittest.main()
