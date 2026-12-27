import tempfile
import unittest
from pathlib import Path

import pygame

from src.camera import Camera
from src.game import Game
from src.player import Player
from src.save import load_world_seed, save_world_seed
from src.world import MAX_CACHED_CHUNKS, World


class EmptyWorld:
    def colliders_near(self, _area):
        return []


class PrototypeTests(unittest.TestCase):
    def test_world_chunks_are_deterministic(self):
        first = World(seed=17).get_chunk(-2, 3)
        second = World(seed=17).get_chunk(-2, 3)

        self.assertEqual(first.tile_colors, second.tile_colors)
        self.assertEqual(first.props, second.props)

    def test_world_seed_changes_generated_terrain(self):
        first = World(seed=17).get_chunk(2, -1)
        second = World(seed=18).get_chunk(2, -1)

        self.assertNotEqual(first.tile_colors, second.tile_colors)
        self.assertNotEqual(first.props, second.props)

    def test_world_has_all_biomes_in_a_large_region(self):
        world = World(seed=17)
        found = {
            world.biome_at(x * 96, y * 96).name
            for x in range(-45, 46, 2)
            for y in range(-45, 46, 2)
        }

        self.assertEqual(
            found,
            {"Forest", "Grassland", "Desert", "Snow", "Mountain", "Swamp"},
        )

    def test_world_cache_reuses_chunks_and_is_bounded(self):
        world = World(seed=17)
        first = world.get_chunk(0, 0)
        self.assertIs(first, world.get_chunk(0, 0))
        for chunk_x in range(1, MAX_CACHED_CHUNKS + 1):
            world.get_chunk(chunk_x, 20)
        self.assertEqual(world.cached_chunk_count, MAX_CACHED_CHUNKS)
        self.assertIsNot(first, world.get_chunk(0, 0))

    def test_world_draw_loads_only_nearby_chunks(self):
        world = World(seed=17)
        world.draw(pygame.Surface((960, 640)), Camera(960, 640))

        self.assertGreater(world.cached_chunk_count, 0)
        self.assertLessEqual(world.cached_chunk_count, 9)

    def test_generated_props_do_not_overlap(self):
        world = World(seed=17)
        props = [
            prop
            for chunk_y in range(-1, 2)
            for chunk_x in range(-1, 2)
            for prop in world.get_chunk(chunk_x, chunk_y).props
        ]
        bounds = [
            pygame.Rect(prop.x - 20, prop.y - 34, 40, 50)
            for prop in props
        ]

        for index, first in enumerate(bounds):
            self.assertFalse(
                any(first.colliderect(other) for other in bounds[index + 1 :])
            )

    def test_water_terrain_blocks_player_area(self):
        world = World(seed=17)
        water_position = next(
            (x, y)
            for x in range(-12000, 12001, 64)
            for y in range(-12000, 12001, 64)
            if world.terrain_at(x, y) == "water"
        )
        area = pygame.Rect(water_position[0] - 4, water_position[1] - 4, 8, 8)

        self.assertTrue(world.colliders_near(area))

    def test_exploration_tracks_revealed_cells(self):
        world = World(seed=17)
        world.update_exploration(0, 0)
        initial_cells = set(world.explored_cells)

        self.assertTrue(initial_cells)
        self.assertEqual(initial_cells, set(world.explored_biomes))

        world.update_exploration(1200, 0)
        self.assertGreater(len(world.explored_cells), len(initial_cells))

    def test_world_seed_save_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            self.assertIsNone(load_world_seed(path))
            save_world_seed(path, 0)
            self.assertEqual(load_world_seed(path), 0)

    def test_world_seed_save_rejects_unknown_version(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            path.write_text('{"version": 10, "seed": 17}', encoding="utf-8")

            with self.assertRaises(ValueError):
                load_world_seed(path)

    def test_game_reuses_saved_seed_on_restart(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            save_path = Path(directory) / "world.json"
            screen = pygame.Surface((960, 640))
            first_game = Game(screen, save_path=save_path)
            resumed_game = Game(screen, save_path=save_path)

            self.assertEqual(first_game.world.seed, resumed_game.world.seed)
            self.assertEqual(load_world_seed(save_path), first_game.world.seed)

    def test_new_world_replaces_seed_and_resets_player(self):
        pygame.font.init()
        with tempfile.TemporaryDirectory() as directory:
            save_path = Path(directory) / "world.json"
            game = Game(pygame.Surface((960, 640)), seed=17, save_path=save_path)
            game.player.x = 500
            game.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_n))

            self.assertNotEqual(game.world.seed, 17)
            self.assertEqual(load_world_seed(save_path), game.world.seed)
            self.assertEqual((game.player.x, game.player.y), (0, 0))

    def test_player_moves_diagonally_without_speed_bonus(self):
        player = Player()
        player.update(1.0, EmptyWorld(), 1, 1)

        self.assertAlmostEqual(player.x, 150 / (2**0.5))
        self.assertAlmostEqual(player.y, 150 / (2**0.5))

    def test_player_stops_at_obstacle(self):
        obstacle = pygame.Rect(10, -20, 20, 40)

        class BlockedWorld:
            def colliders_near(self, _area):
                return [obstacle]

        player = Player()
        player.update(0.2, BlockedWorld(), 1, 0)

        self.assertEqual(player.rect.right, obstacle.left)

    def test_camera_centers_target(self):
        camera = Camera(800, 600)
        camera.follow(150, -40)

        self.assertEqual(camera.world_to_screen(150, -40), (400, 300))


if __name__ == "__main__":
    unittest.main()
