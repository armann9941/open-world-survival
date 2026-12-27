import gc
import json
from pathlib import Path
import tempfile
import unittest
import weakref

import pygame

from src.application import GameApplication
from src.audio import AudioManager
from src.environment import EnvironmentAudio
from src.save import GameSave, load_game_save, save_game_state
from src.user_settings import default_settings, load_settings, save_settings


class PhaseTenTests(unittest.TestCase):
    def test_arrow_keys_outside_settings_do_not_mutate_display(self):
        pygame.init()
        pygame.display.set_mode((960, 640))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app = GameApplication(
                settings_file=root / "settings.json",
                slots_directory=root / "saves",
                legacy_save=root / "legacy.json",
            )
            try:
                before = app.settings.copy()
                app.handle_event(
                    pygame.event.Event(
                        pygame.KEYDOWN,
                        key=pygame.K_RIGHT,
                        mod=0,
                        unicode="",
                    )
                )
                self.assertEqual(app.settings, before)
                self.assertFalse((root / "settings.json").exists())
            finally:
                pygame.quit()

    def test_audio_manager_does_not_retain_discarded_sounds(self):
        pygame.init()
        try:
            if pygame.mixer.get_init() is None:
                self.skipTest("Pygame mixer is unavailable")
            audio = AudioManager()
            initial_count = len(audio._sounds)
            sound = pygame.mixer.Sound(buffer=b"\x00\x00" * 8)
            sound_reference = weakref.ref(sound)
            audio.register(sound, "effects")

            del sound
            gc.collect()

            self.assertIsNone(sound_reference())
            self.assertEqual(len(audio._sounds), initial_count)
        finally:
            pygame.quit()

    def test_environment_audio_close_stops_weather_loops(self):
        pygame.init()
        try:
            if pygame.mixer.get_init() is None:
                self.skipTest("Pygame mixer is unavailable")
            environment_audio = EnvironmentAudio()
            channel = environment_audio._rain.play(loops=-1)
            self.assertIsNotNone(channel)
            environment_audio._rain_channel = channel

            environment_audio.close()

            self.assertFalse(channel.get_busy())
        finally:
            pygame.quit()

    def test_save_round_trip_preserves_position_and_exploration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "slot.json"
            save_game_state(
                path,
                GameSave(
                    seed=451,
                    player_position=(123.5, -81.25),
                    explored_cells=[[-2, 4], [3, 5]],
                ),
            )

            saved = load_game_save(path)
            self.assertEqual(saved.player_position, (123.5, -81.25))
            self.assertEqual(saved.explored_cells, [[-2, 4], [3, 5]])
            self.assertEqual(json.loads(path.read_text())["version"], 9)

    def test_corrupt_primary_recovers_last_valid_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "slot.json"
            save_game_state(path, GameSave(seed=18))
            save_game_state(path, GameSave(seed=19))
            path.write_text("{broken", encoding="utf-8")

            recovered = load_game_save(path)
            self.assertEqual(recovered.seed, 18)

    def test_backup_only_save_slot_can_be_loaded(self):
        pygame.init()
        pygame.display.set_mode((960, 640))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            slots = root / "saves"
            path = slots / "slot_1.json"
            save_game_state(path, GameSave(seed=41))
            save_game_state(path, GameSave(seed=42))
            path.unlink()
            app = GameApplication(
                settings_file=root / "settings.json",
                slots_directory=slots,
                legacy_save=root / "legacy.json",
            )
            try:
                self.assertTrue(app._slot_exists(0))
                self.assertEqual(app._latest_valid_slot(), 0)
                self.assertIn("Seed 41", app._slot_summary(path))
                app._load_slot(0)
                self.assertEqual(app.game.world.seed, 41)
            finally:
                app._close_game()
                pygame.quit()

    def test_invalid_survival_buff_is_rejected_without_boss_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "slot.json"
            save_game_state(
                path,
                GameSave(
                    seed=20,
                    survival_state={
                        "day": 1,
                        "time_hours": 8.0,
                        "temperature_c": 20.0,
                        "dead": False,
                        "buffs": {"invalid": {"remaining": -1, "multiplier": 1}},
                    },
                ),
            )

            with self.assertRaises(ValueError):
                load_game_save(path)

    def test_settings_round_trip_and_invalid_settings_fall_back(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            values = default_settings()
            values["resolution"] = [1280, 720]
            values["muted"] = True
            save_settings(values, path)

            loaded, warning = load_settings(path)
            self.assertIsNone(warning)
            self.assertEqual(loaded["resolution"], [1280, 720])
            self.assertTrue(loaded["muted"])

            path.write_text('{"resolution": [1, 1]}', encoding="utf-8")
            loaded, warning = load_settings(path)
            self.assertIsNotNone(warning)
            self.assertEqual(loaded, default_settings())

    def test_menu_new_save_pause_and_return_to_continue(self):
        pygame.init()
        pygame.display.set_mode((960, 640))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app = GameApplication(
                settings_file=root / "settings.json",
                slots_directory=root / "saves",
                legacy_save=root / "legacy.json",
            )
            try:
                app.selected_slot = 3
                app._activate_focus()
                self.assertEqual(app.screen, "new_slot")
                self.assertEqual(app.focus, 3)
                app.handle_event(
                    pygame.event.Event(
                        pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""
                    )
                )
                app.selected_slot = 0

                app.focus = 3
                app._activate_focus()
                app.focus = 5
                app._activate_focus()
                self.assertEqual(app.settings["effects_volume"], 0.75)
                self.assertEqual(
                    load_settings(root / "settings.json")[0]["effects_volume"],
                    0.75,
                )
                app.handle_event(
                    pygame.event.Event(
                        pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""
                    )
                )
                self.assertEqual(app.screen, "main")

                enter = pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="\r"
                )
                app.handle_event(enter)
                self.assertEqual(app.screen, "new_slot")
                app.handle_event(enter)
                self.assertEqual(app.screen, "playing")
                self.assertTrue((root / "saves" / "slot_1.json").exists())
                registered_sounds = len(app.audio._sounds)

                app.handle_event(
                    pygame.event.Event(
                        pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""
                    )
                )
                self.assertEqual(app.screen, "pause")
                app.draw()
                app.handle_event(
                    pygame.event.Event(
                        pygame.KEYDOWN, key=pygame.K_DOWN, mod=0, unicode=""
                    )
                )
                app.handle_event(enter)
                self.assertEqual(app.screen, "main")
                app.focus = 1
                app.handle_event(enter)
                self.assertEqual(app.screen, "playing")
                gc.collect()
                self.assertEqual(len(app.audio._sounds), registered_sounds)
                self.assertEqual(app.game.world.seed, load_game_save(
                    root / "saves" / "slot_1.json"
                ).seed)

                app.handle_event(
                    pygame.event.Event(
                        pygame.KEYDOWN, key=pygame.K_n, mod=0, unicode="n"
                    )
                )
                self.assertEqual(app.screen, "confirm_restart")
                app.handle_event(
                    pygame.event.Event(
                        pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""
                    )
                )
                self.assertEqual(app.screen, "pause")
                previous_seed = app.game.world.seed
                app.handle_event(
                    pygame.event.Event(
                        pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""
                    )
                )
                app.handle_event(
                    pygame.event.Event(
                        pygame.KEYDOWN, key=pygame.K_n, mod=0, unicode="n"
                    )
                )
                app.handle_event(enter)
                self.assertEqual(app.screen, "playing")
                self.assertNotEqual(app.game.world.seed, previous_seed)
                backup_path = root / "saves" / "slot_1.json.bak"
                self.assertEqual(load_game_save(backup_path).seed, previous_seed)
            finally:
                app._close_game()
                pygame.quit()

    def test_multiple_slots_continue_uses_newest_valid_save(self):
        pygame.init()
        pygame.display.set_mode((960, 640))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app = GameApplication(
                settings_file=root / "settings.json",
                slots_directory=root / "saves",
                legacy_save=root / "legacy.json",
            )
            try:
                app._start_new_game(0)
                first_seed = app.game.world.seed
                app._start_new_game(1)
                second_seed = app.game.world.seed

                self.assertNotEqual(first_seed, second_seed)
                self.assertTrue((root / "saves" / "slot_1.json").exists())
                self.assertTrue((root / "saves" / "slot_2.json").exists())
                self.assertEqual(app._latest_valid_slot(), 1)
                app._load_slot(app._latest_valid_slot())
                self.assertEqual(app.game.world.seed, second_seed)
            finally:
                app._close_game()
                pygame.quit()


if __name__ == "__main__":
    unittest.main()
