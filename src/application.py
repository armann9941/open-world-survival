from __future__ import annotations

import json
import secrets
from pathlib import Path
import time

import pygame

from settings import HEIGHT, WIDTH, WINDOW_TITLE
from src.audio import AudioManager
from src.game import Game
from src.save import default_save_path, load_game_save
from src.user_settings import (
    PARTICLE_QUALITIES,
    RESOLUTIONS,
    default_settings,
    load_settings,
    save_settings,
    settings_path,
)


SLOT_COUNT = 5


class GameApplication:
    """Top-level menus, save slots, display settings, and game lifecycle."""

    def __init__(
        self,
        settings_file: Path | None = None,
        slots_directory: Path | None = None,
        legacy_save: Path | None = None,
    ) -> None:
        self.settings_file = settings_file or settings_path()
        self.slots_directory = slots_directory or (
            self.settings_file.parent / "saves"
        )
        self.legacy_save = legacy_save or default_save_path()
        self.settings, settings_warning = load_settings(self.settings_file)
        self.canvas = pygame.Surface((WIDTH, HEIGHT))
        self.window = self._create_display()
        self.audio = AudioManager(
            float(self.settings["master_volume"]),
            float(self.settings["music_volume"]),
            float(self.settings["effects_volume"]),
            bool(self.settings["muted"]),
        )
        self.game: Game | None = None
        self.screen = "main"
        self.return_screen = "main"
        self.selected_slot = 0
        self.focus = 0
        self.status = settings_warning or ""
        self._buttons: list[tuple[str, pygame.Rect, bool]] = []
        self._last_autosave = time.monotonic()
        self.title_font = pygame.font.Font(None, 54)
        self.button_font = pygame.font.Font(None, 30)
        self.body_font = pygame.font.Font(None, 23)
        self.small_font = pygame.font.Font(None, 18)
        self._apply_ui_scale()

    def handle_event(self, event: pygame.event.Event) -> bool:
        if event.type == pygame.QUIT:
            return False
        event = self._to_canvas_event(event)
        if self.screen in ("playing", "game_over"):
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                if self.screen == "game_over":
                    if self._save_game():
                        self._close_game()
                        self.screen = "main"
                else:
                    self.screen = "pause"
                    self.focus = 0
                    self.audio.play_ui()
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_F5:
                if self._save_game() and self.game is not None:
                    self.game._notify(
                        "World saved",
                        self.game.player.x,
                        self.game.player.y - 28,
                        (218, 226, 156),
                    )
            elif (
                self.screen == "playing"
                and event.type == pygame.KEYDOWN
                and event.key == pygame.K_n
            ):
                self.screen = "confirm_restart"
                self.focus = 0
            elif self.screen == "playing" and self.game is not None:
                self.game.handle_event(event)
            return True

        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_w):
                self._move_focus(-1)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                self._move_focus(1)
            elif event.key in (pygame.K_LEFT, pygame.K_RIGHT):
                self._adjust_setting(-1 if event.key == pygame.K_LEFT else 1)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self._activate_focus()
            elif event.key == pygame.K_ESCAPE:
                self._back()
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for index, (_label, rect, enabled) in enumerate(self._buttons):
                if enabled and rect.collidepoint(event.pos):
                    self.focus = index
                    self.audio.play_ui()
                    self._activate_focus()
                    break
        return True

    def update(self, dt: float) -> None:
        if self.screen not in ("playing", "game_over") or self.game is None:
            return
        self.game.update(dt)
        if self.screen == "playing" and self.game.player.dead:
            self.screen = "game_over"
        elif self.screen == "game_over" and not self.game.player.dead:
            self.screen = "playing"
        now = time.monotonic()
        if now - self._last_autosave >= 30:
            self._save_game()

    def draw(self) -> None:
        if self.screen in (
            "playing",
            "pause",
            "settings_pause",
            "confirm_restart",
            "game_over",
        ):
            if self.game is not None:
                self.game.draw()
            else:
                self.canvas.fill((18, 30, 27))
        else:
            self.canvas.fill((18, 30, 27))
            self._draw_backdrop()

        if self.screen in ("main", "new_slot", "load_slot", "settings", "credits"):
            self._draw_menu()
        elif self.screen == "pause":
            self._draw_overlay("PAUSED", ("Resume", "Save and return to menu", "Settings", "Restart", "Main menu"))
        elif self.screen == "game_over":
            self._draw_overlay(
                "DOWNED",
                ("Wait for recovery", "Save and return to menu"),
            )
        elif self.screen == "settings_pause":
            shade = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            shade.fill((8, 14, 12, 190))
            self.canvas.blit(shade, (0, 0))
            self._draw_settings()
        elif self.screen in ("confirm_new", "confirm_restart"):
            self._draw_confirmation()
        if self.game is not None and self.game.player.dead and self.screen in (
            "playing",
            "pause",
        ):
            self._draw_downed()

        display_width, display_height = self.window.get_size()
        scale = min(display_width / WIDTH, display_height / HEIGHT)
        scaled_size = (round(WIDTH * scale), round(HEIGHT * scale))
        offset = (
            (display_width - scaled_size[0]) // 2,
            (display_height - scaled_size[1]) // 2,
        )
        self.window.fill((0, 0, 0))
        scaled = pygame.transform.scale(self.canvas, scaled_size)
        self.window.blit(scaled, offset)

    def _create_display(self) -> pygame.Surface:
        width, height = self.settings["resolution"]
        flags = pygame.FULLSCREEN if self.settings["fullscreen"] else 0
        try:
            return pygame.display.set_mode(
                (width, height),
                flags,
                vsync=1 if self.settings["vsync"] else 0,
            )
        except (pygame.error, TypeError):
            self.settings["vsync"] = False
            return pygame.display.set_mode((width, height), flags)

    def _to_canvas_event(self, event: pygame.event.Event) -> pygame.event.Event:
        if event.type not in (
            pygame.MOUSEBUTTONDOWN,
            pygame.MOUSEBUTTONUP,
            pygame.MOUSEMOTION,
        ) or not hasattr(event, "pos"):
            return event
        width, height = self.window.get_size()
        scale = min(width / WIDTH, height / HEIGHT)
        offset_x = (width - WIDTH * scale) / 2
        offset_y = (height - HEIGHT * scale) / 2
        values = event.dict.copy()
        values["pos"] = (
            round((event.pos[0] - offset_x) / scale),
            round((event.pos[1] - offset_y) / scale),
        )
        return pygame.event.Event(event.type, values)

    def _backdrop_title(self, text: str, subtitle: str = "") -> None:
        title = self.title_font.render(text, True, (229, 218, 174))
        self.canvas.blit(title, (WIDTH // 2 - title.get_width() // 2, 58))
        if subtitle:
            label = self.body_font.render(subtitle, True, (173, 194, 164))
            self.canvas.blit(label, (WIDTH // 2 - label.get_width() // 2, 111))

    def _draw_backdrop(self) -> None:
        for y in range(0, HEIGHT, 32):
            shade = (23, 39, 31) if (y // 32) % 2 else (21, 35, 29)
            pygame.draw.rect(self.canvas, shade, (0, y, WIDTH, 32))
        pygame.draw.rect(self.canvas, (38, 63, 45), (0, 360, WIDTH, HEIGHT - 360))
        pygame.draw.polygon(
            self.canvas,
            (49, 78, 57),
            ((0, 400), (170, 265), (350, 411), (530, 249), (760, 420), (960, 300), (960, 640), (0, 640)),
        )
        pygame.draw.rect(self.canvas, (23, 35, 31), (0, 0, WIDTH, 190))

    def _draw_menu(self) -> None:
        title = {
            "main": ("WILDERLAND", "OPEN-WORLD SURVIVAL"),
            "new_slot": ("NEW WORLD", "Choose a save slot"),
            "load_slot": ("LOAD WORLD", "Select an existing save"),
            "settings": ("SETTINGS", "Changes are saved automatically"),
            "credits": ("CREDITS", "A Python and Pygame survival game"),
        }[self.screen]
        self._backdrop_title(*title)
        if self.screen == "main":
            options = [
                ("New Game", True),
                ("Continue", self._latest_valid_slot() is not None),
                ("Load Game", self._has_any_slot()),
                ("Settings", True),
                ("Credits", True),
                ("Exit", True),
            ]
            self._buttons = self._draw_buttons(options, 178, 52)
            if self.status:
                self._draw_status(512)
        elif self.screen in ("new_slot", "load_slot"):
            self._draw_slots(is_new=self.screen == "new_slot")
        elif self.screen == "settings":
            self._draw_settings()
        else:
            self._draw_credits()

    def _draw_buttons(
        self,
        options: list[tuple[str, bool]],
        start_y: int,
        gap: int,
    ) -> list[tuple[str, pygame.Rect, bool]]:
        rows: list[tuple[str, pygame.Rect, bool]] = []
        for index, (label, enabled) in enumerate(options):
            rect = pygame.Rect(WIDTH // 2 - 170, start_y + index * gap, 340, 42)
            selected = index == self.focus
            color = (
                (90, 119, 77) if selected and enabled
                else (52, 72, 57) if enabled
                else (42, 48, 43)
            )
            pygame.draw.rect(self.canvas, color, rect, border_radius=5)
            pygame.draw.rect(
                self.canvas,
                (187, 190, 148) if selected else (94, 112, 88),
                rect,
                2 if selected else 1,
                border_radius=5,
            )
            text = self.button_font.render(
                label,
                True,
                (232, 229, 203) if enabled else (111, 121, 112),
            )
            self.canvas.blit(
                text,
                (rect.centerx - text.get_width() // 2,
                 rect.centery - text.get_height() // 2),
            )
            rows.append((label, rect, enabled))
        return rows

    def _draw_slots(self, is_new: bool) -> None:
        self._buttons = []
        for index in range(SLOT_COUNT):
            y = 172 + index * 64
            rect = pygame.Rect(174, y, 612, 54)
            slot_path = self._slot_path(index)
            info = self._slot_summary(slot_path)
            label = f"Slot {index + 1}  |  {info}"
            enabled = is_new or self._slot_exists(index)
            pygame.draw.rect(
                self.canvas,
                (73, 94, 67) if index == self.selected_slot else (36, 52, 43),
                rect,
                border_radius=4,
            )
            pygame.draw.rect(
                self.canvas,
                (191, 199, 157) if index == self.focus else (80, 103, 78),
                rect,
                2 if index == self.focus else 1,
                border_radius=4,
            )
            text = self.body_font.render(
                label[:58], True,
                (228, 223, 195) if enabled else (112, 119, 110),
            )
            self.canvas.blit(text, (rect.x + 14, rect.y + 17))
            self._buttons.append((f"slot:{index}", rect, enabled))
        back = pygame.Rect(340, 520, 280, 42)
        pygame.draw.rect(
            self.canvas,
            (72, 96, 68) if self.focus == SLOT_COUNT else (49, 64, 51),
            back,
            border_radius=4,
        )
        pygame.draw.rect(
            self.canvas,
            (191, 199, 157) if self.focus == SLOT_COUNT else (80, 103, 78),
            back,
            2 if self.focus == SLOT_COUNT else 1,
            border_radius=4,
        )
        text = self.body_font.render("Back", True, (226, 222, 195))
        self.canvas.blit(text, (back.centerx - text.get_width() // 2, back.y + 10))
        self._buttons.append(("Back", back, True))
        self.focus = min(self.focus, len(self._buttons) - 1)
        self._draw_status(574)

    def _draw_settings(self) -> None:
        options = self._settings_rows()
        self._buttons = []
        for index, (label, rect, enabled) in enumerate(options):
            selected = index == self.focus
            pygame.draw.rect(
                self.canvas,
                (61, 82, 61) if selected else (35, 51, 42),
                rect,
                border_radius=3,
            )
            pygame.draw.rect(
                self.canvas,
                (169, 185, 143) if selected else (77, 97, 77),
                rect,
                1,
                border_radius=3,
            )
            text = self.body_font.render(
                label,
                True,
                (229, 226, 202) if enabled else (121, 128, 119),
            )
            self.canvas.blit(text, (rect.x + 14, rect.y + 10))
            self._buttons.append((label, rect, enabled))
        self._draw_status(571)

    def _settings_rows(self) -> list[tuple[str, pygame.Rect, bool]]:
        rows: list[tuple[str, pygame.Rect, bool]] = []
        values = [
            f"Resolution: {self.settings['resolution'][0]} x {self.settings['resolution'][1]}",
            f"Display mode: {'Fullscreen' if self.settings['fullscreen'] else 'Windowed'}",
            f"VSync: {'On' if self.settings['vsync'] else 'Off'}",
            f"Master volume: {round(float(self.settings['master_volume']) * 100)}%",
            f"Music volume: {round(float(self.settings['music_volume']) * 100)}%",
            f"Effects volume: {round(float(self.settings['effects_volume']) * 100)}%",
            f"Audio: {'Muted' if self.settings['muted'] else 'Unmuted'}",
            f"Particle quality: {self.settings['particle_quality'].title()}",
            f"Screen shake: {'On' if self.settings['screen_shake'] else 'Off'}",
            f"UI scale: {round(float(self.settings['ui_scale']) * 100)}%",
        ]
        for index, label in enumerate(values):
            rows.append(
                (label, pygame.Rect(200, 154 + index * 38, 560, 32), True)
            )
        rows.append(("Back", pygame.Rect(340, 548, 280, 36), True))
        return rows

    def _draw_credits(self) -> None:
        lines = (
            "Built with Python 3 and Pygame.",
            "Pixel-style world and creature visuals are drawn at runtime.",
            "Weather, wildlife, and combat sounds are synthesized when audio is available.",
            "No third-party artwork or audio files are bundled.",
        )
        y = 210
        for line in lines:
            text = self.body_font.render(line, True, (219, 220, 194))
            self.canvas.blit(text, (WIDTH // 2 - text.get_width() // 2, y))
            y += 42
        rect = pygame.Rect(340, 484, 280, 42)
        self._buttons = [("Back", rect, True)]
        pygame.draw.rect(self.canvas, (56, 76, 57), rect, border_radius=4)
        label = self.body_font.render("Back", True, (231, 227, 199))
        self.canvas.blit(label, (rect.centerx - label.get_width() // 2, rect.y + 10))

    def _draw_overlay(self, title: str, options: tuple[str, ...]) -> None:
        shade = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        shade.fill((8, 14, 12, 190))
        self.canvas.blit(shade, (0, 0))
        self._backdrop_title(title)
        self._buttons = self._draw_buttons(
            [(option, True) for option in options], 182, 56
        )

    def _draw_confirmation(self) -> None:
        shade = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        shade.fill((8, 14, 12, 205))
        self.canvas.blit(shade, (0, 0))
        title = "REPLACE THIS SAVE?" if self.screen == "confirm_new" else "RESTART WORLD?"
        self._backdrop_title(title, "This action replaces the selected world save.")
        self._buttons = self._draw_buttons(
            [("Confirm", True), ("Cancel", True)], 260, 62
        )

    def _draw_downed(self) -> None:
        shade = pygame.Surface((WIDTH, 78), pygame.SRCALPHA)
        shade.fill((20, 17, 15, 195))
        self.canvas.blit(shade, (0, HEIGHT // 2 - 39))
        label = self.body_font.render(
            f"DOWNED - recovering in {max(0, self.game.survival.respawn_remaining):.1f}s"
            "  |  Esc: pause and save",
            True,
            (245, 180, 151),
        )
        self.canvas.blit(
            label, (WIDTH // 2 - label.get_width() // 2, HEIGHT // 2 - 11)
        )

    def _draw_status(self, y: int) -> None:
        if not self.status:
            return
        text = self.small_font.render(self.status[:100], True, (241, 161, 133))
        self.canvas.blit(text, (WIDTH // 2 - text.get_width() // 2, y))

    def _move_focus(self, direction: int) -> None:
        if self.screen in ("new_slot", "load_slot"):
            next_slot = (self.focus + direction) % (SLOT_COUNT + 1)
            self.focus = next_slot
            if next_slot < SLOT_COUNT:
                self.selected_slot = next_slot
            return
        if not self._buttons:
            if self.screen == "settings":
                self._draw_settings()
            elif self.screen == "main":
                self._draw_menu()
            elif self.screen == "pause":
                self._draw_overlay(
                    "PAUSED",
                    ("Resume", "Save and return to menu", "Settings", "Restart", "Main menu"),
                )
            return
        enabled = [i for i, button in enumerate(self._buttons) if button[2]]
        if not enabled:
            return
        try:
            position = enabled.index(self.focus)
        except ValueError:
            position = 0
        self.focus = enabled[(position + direction) % len(enabled)]

    def _adjust_setting(self, direction: int) -> None:
        if self.screen not in ("settings", "settings_pause"):
            return
        self._adjust_setting_index(self.focus, direction)

    def _adjust_setting_index(self, index: int, direction: int) -> None:
        if index == 0:
            current = tuple(self.settings["resolution"])
            options = list(RESOLUTIONS)
            next_index = (options.index(current) + direction) % len(options)
            self.settings["resolution"] = list(options[next_index])
            self._apply_display()
        elif index == 1:
            self.settings["fullscreen"] = not self.settings["fullscreen"]
            self._apply_display()
        elif index == 2:
            self.settings["vsync"] = not self.settings["vsync"]
            self._apply_display()
        elif index in (3, 4, 5):
            key = ("master_volume", "music_volume", "effects_volume")[index - 3]
            self.settings[key] = max(
                0.0, min(1.0, float(self.settings[key]) + direction * 0.05)
            )
            self._apply_audio()
        elif index == 6:
            self.settings["muted"] = not self.settings["muted"]
            self._apply_audio()
        elif index == 7:
            options = list(PARTICLE_QUALITIES)
            current = options.index(str(self.settings["particle_quality"]))
            self.settings["particle_quality"] = options[
                (current + direction) % len(options)
            ]
            self._apply_game_settings()
        elif index == 8:
            self.settings["screen_shake"] = not self.settings["screen_shake"]
            self._apply_game_settings()
        elif index == 9:
            self.settings["ui_scale"] = max(
                0.8, min(1.25, float(self.settings["ui_scale"]) + direction * 0.05)
            )
            self._apply_ui_scale()
        self._persist_settings()
        self._refresh_current_screen()

    def _activate_focus(self) -> None:
        if self.screen == "main":
            options = ("new", "continue", "load", "settings", "credits", "exit")
            enabled = self._main_enabled()
            self.focus = max(0, min(self.focus, len(options) - 1))
            if not enabled[self.focus]:
                self.status = "No saved worlds are available."
                return
            action = options[self.focus]
            if action == "new":
                self.screen = "new_slot"
                self.focus = self.selected_slot
                self.status = ""
            elif action == "continue":
                latest = self._latest_valid_slot()
                if latest is not None:
                    self._load_slot(latest)
            elif action == "load":
                self.screen = "load_slot"
                self.focus = self.selected_slot
                self.status = ""
            elif action == "settings":
                self.return_screen = "main"
                self.screen = "settings"
                self.focus = 0
            elif action == "credits":
                self.screen = "credits"
                self.focus = 0
            else:
                pygame.event.post(pygame.event.Event(pygame.QUIT))
        elif self.screen in ("new_slot", "load_slot"):
            if self.focus == SLOT_COUNT:
                self._back()
                return
            if self.focus < SLOT_COUNT:
                self.selected_slot = self.focus
                self._select_slot()
        elif self.screen == "settings":
            if self.focus == 10:
                self._back()
            else:
                self._adjust_setting_index(self.focus, 1)
        elif self.screen == "settings_pause":
            if self.focus == 10:
                self.screen = "pause"
                self.focus = 0
            else:
                self._adjust_setting_index(self.focus, 1)
        elif self.screen == "game_over":
            if self.focus == 0:
                self.screen = "playing"
                self.focus = 0
            elif self._save_game():
                self._close_game()
                self.screen = "main"
        elif self.screen == "credits":
            self._back()
        elif self.screen == "pause":
            actions = ("resume", "save_menu", "settings", "restart", "menu")
            action = actions[min(self.focus, len(actions) - 1)]
            if action == "resume":
                self.screen = "playing"
            elif action == "save_menu":
                if self._save_game():
                    self._close_game()
                    self.screen = "main"
            elif action == "settings":
                self.return_screen = "pause"
                self.screen = "settings_pause"
                self.focus = 0
            elif action == "restart":
                self.screen = "confirm_restart"
                self.focus = 0
            else:
                if self._save_game():
                    self._close_game()
                    self.screen = "main"
        elif self.screen in ("confirm_new", "confirm_restart"):
            if self.focus == 1:
                self.screen = "new_slot" if self.screen == "confirm_new" else "pause"
                self.focus = self.selected_slot if self.screen == "new_slot" else 0
            elif self.screen == "confirm_new":
                self._start_new_game(self.selected_slot)
            else:
                self._start_new_game(self.selected_slot)

    def _select_slot(self) -> None:
        if self.screen == "new_slot":
            if self._slot_exists(self.selected_slot):
                self.screen = "confirm_new"
                self.focus = 0
            else:
                self._start_new_game(self.selected_slot)
        else:
            self._load_slot(self.selected_slot)

    def _start_new_game(self, slot: int) -> None:
        try:
            game = Game(
                self.canvas,
                seed=secrets.randbits(32),
                save_path=self._slot_path(slot),
                audio_manager=self.audio,
            )
        except (OSError, ValueError, json.JSONDecodeError) as error:
            self.status = f"Could not create world: {error}"
            self.screen = "new_slot"
            return
        self._close_game()
        self.game = game
        self.selected_slot = slot
        self.screen = "playing"
        self._last_autosave = time.monotonic()
        self._apply_game_settings()

    def _load_slot(self, slot: int) -> None:
        path = self._slot_path(slot)
        try:
            if not self._slot_exists(slot):
                self.status = "That save slot is empty."
                return
            game = Game(
                self.canvas,
                save_path=path,
                audio_manager=self.audio,
            )
        except (OSError, ValueError, json.JSONDecodeError) as error:
            self.status = f"Could not load slot {slot + 1}: {error}"
            return
        self._close_game()
        self.game = game
        self.selected_slot = slot
        self.screen = "playing"
        self._last_autosave = time.monotonic()
        self._apply_game_settings()

    def _save_game(self) -> bool:
        if self.game is None:
            return True
        try:
            saved = self.game._save_current_world()
        except (OSError, ValueError) as error:
            self.status = f"Save failed: {error}"
            return False
        if not saved:
            self.status = "Save failed; see the in-game notification for details."
            return False
        self._last_autosave = time.monotonic()
        self.status = "World saved."
        return True

    def _close_game(self) -> None:
        if self.game is not None:
            self.game.close()
            self.game = None

    def _slot_path(self, slot: int) -> Path:
        if not 0 <= slot < SLOT_COUNT:
            raise ValueError("Invalid save slot")
        numbered = self.slots_directory / f"slot_{slot + 1}.json"
        legacy_backup = self.legacy_save.with_suffix(
            self.legacy_save.suffix + ".bak"
        )
        if (
            slot == 0
            and not numbered.exists()
            and (self.legacy_save.exists() or legacy_backup.exists())
        ):
            return self.legacy_save
        return numbered

    def _slot_exists(self, slot: int) -> bool:
        path = self._slot_path(slot)
        backup = path.with_suffix(path.suffix + ".bak")
        return path.exists() or backup.exists()

    def _has_any_slot(self) -> bool:
        return any(self._slot_exists(slot) for slot in range(SLOT_COUNT))

    def _main_enabled(self) -> list[bool]:
        exists = self._has_any_slot()
        return [True, exists, exists, True, True, True]

    def _slot_summary(self, path: Path) -> str:
        if not path.exists():
            return "Empty"
        try:
            saved = load_game_save(path)
            if saved is None:
                return "Empty"
            timestamp_path = path if path.exists() else path.with_suffix(
                path.suffix + ".bak"
            )
            modified = time.strftime(
                "%Y-%m-%d %H:%M",
                time.localtime(timestamp_path.stat().st_mtime),
            )
            return f"Seed {saved.seed}  |  Saved {modified}"
        except (OSError, ValueError, json.JSONDecodeError):
            return "Corrupt save (recovery unavailable)"

    def _latest_valid_slot(self) -> int | None:
        candidates: list[tuple[float, int]] = []
        for slot in range(SLOT_COUNT):
            path = self._slot_path(slot)
            if not self._slot_exists(slot):
                continue
            try:
                if load_game_save(path) is not None:
                    timestamp_path = path if path.exists() else path.with_suffix(
                        path.suffix + ".bak"
                    )
                    candidates.append((timestamp_path.stat().st_mtime, slot))
            except (OSError, ValueError, json.JSONDecodeError):
                continue
        return max(candidates)[1] if candidates else None

    def _apply_audio(self) -> None:
        self.audio.set_levels(
            float(self.settings["master_volume"]),
            float(self.settings["music_volume"]),
            float(self.settings["effects_volume"]),
            bool(self.settings["muted"]),
        )

    def _apply_game_settings(self) -> None:
        if self.game is None:
            return
        self.game.screen_shake_enabled = bool(self.settings["screen_shake"])
        quality = {"low": 0.35, "medium": 0.65, "high": 1.0}[
            str(self.settings["particle_quality"])
        ]
        self.game.environment_effects.particle_quality = quality
        self._apply_ui_scale()

    def _apply_ui_scale(self) -> None:
        scale = float(self.settings["ui_scale"])
        self.title_font = pygame.font.Font(None, round(54 * scale))
        self.button_font = pygame.font.Font(None, round(30 * scale))
        self.body_font = pygame.font.Font(None, round(23 * scale))
        self.small_font = pygame.font.Font(None, round(18 * scale))
        if self.game is not None:
            self.game.font = pygame.font.Font(None, round(22 * scale))
            self.game.small_font = pygame.font.Font(None, round(18 * scale))
            self.game.inventory_font = pygame.font.Font(None, round(24 * scale))

    def _apply_display(self) -> None:
        previous_vsync = bool(self.settings["vsync"])
        self.window = self._create_display()
        if previous_vsync and not self.settings["vsync"]:
            self.status = "VSync is unavailable on this display; disabled."

    def _persist_settings(self) -> None:
        try:
            save_settings(self.settings, self.settings_file)
        except (OSError, ValueError) as error:
            self.status = f"Could not save settings: {error}"

    def _refresh_current_screen(self) -> None:
        if self.screen == "settings_pause":
            self._draw_settings()
        elif self.screen == "settings":
            self._draw_settings()

    def _back(self) -> None:
        if self.screen == "pause":
            self.screen = "playing"
        elif self.screen == "settings":
            self.screen = self.return_screen
            self.focus = 0
        elif self.screen == "settings_pause":
            self.screen = "pause"
            self.focus = 0
        elif self.screen in ("new_slot", "load_slot", "credits"):
            self.screen = "main"
            self.focus = 0
        elif self.screen == "confirm_new":
            self.screen = "new_slot"
            self.focus = self.selected_slot
        elif self.screen == "confirm_restart":
            self.screen = "pause"
            self.focus = 0
        elif self.screen == "playing":
            self.screen = "pause"
            self.focus = 0

