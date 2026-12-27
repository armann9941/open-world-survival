from __future__ import annotations

import math
import secrets
import time
from dataclasses import dataclass
from pathlib import Path

import pygame

from settings import BACKGROUND, HEIGHT, HUD_COLOR, TILE_SIZE, WIDTH
from src.biomes import BIOMES
from src.building import (
    BUILDING_CATEGORIES,
    INTERACTION_RANGE,
    STRUCTURES,
    BuildingSystem,
)
from src.camera import Camera
from src.bosses import BossSystem
from src.audio import AudioManager
from src.combat import ARMOR, WEAPONS, CombatSystem
from src.combat_audio import CombatAudio
from src.crafting import CRAFTING_CATEGORIES, RECIPES, CraftingSystem
from src.equipment import EQUIPMENT_SLOTS, EquipmentSystem
from src.environment import EnvironmentAudio, EnvironmentEffects
from src.gathering import GatherResult, GatheringSystem
from src.inventory import Inventory
from src.player import Player
from src.resources import ITEMS, RESOURCES, TOOL_ORDER, TOOLS
from src.save import (
    GameSave,
    default_save_path,
    load_game_save,
    save_game_state,
)
from src.survival import SURVIVAL_CONFIG, SurvivalSystem
from src.tools import ToolBelt
from src.wildlife import WILDLIFE_SETTINGS, WildlifeSystem
from src.wildlife_audio import WildlifeAudio
from src.world import EXPLORATION_CELL_SIZE, World


@dataclass
class FloatingNotice:
    text: str
    x: float
    y: float
    started: float
    color: tuple[int, int, int]


class Game:
    """Coordinates input, simulation, camera movement, and rendering."""

    def __init__(
        self,
        screen: pygame.Surface,
        seed: int | None = None,
        save_path: Path | None = None,
        audio_manager: AudioManager | None = None,
    ) -> None:
        self.screen = screen
        self.audio_manager = audio_manager or AudioManager()
        self.screen_shake_enabled = True
        self.save_path = save_path or default_save_path()
        saved_game: GameSave | None = None
        if seed is None:
            saved_game = load_game_save(self.save_path)
            if saved_game is None:
                seed = secrets.randbits(32)
                saved_game = GameSave(seed)
            else:
                seed = saved_game.seed
        else:
            saved_game = GameSave(seed)
        self.world = World(seed)
        if saved_game.explored_cells:
            self.world.restore_exploration(saved_game.explored_cells)
        self.buildings = BuildingSystem(
            self.world, saved_game.structures, saved_game.campfires
        )
        self.player = Player()
        if saved_game.player_position is not None:
            self.player.x, self.player.y = saved_game.player_position
        self.equipment = EquipmentSystem(
            saved_game.equipment, saved_game.container_water
        )
        self.inventory = Inventory(
            saved_game.inventory_slots
            if saved_game.inventory_slots is not None
            else saved_game.inventory,
            self.equipment.inventory_capacity,
        )
        self.player.health = saved_game.player_stats.get("health", 100.0)
        self.player.hunger = saved_game.player_stats.get("hunger", 100.0)
        self.player.thirst = saved_game.player_stats.get("thirst", 100.0)
        self.player.stamina = saved_game.player_stats.get(
            "stamina", SURVIVAL_CONFIG.stamina_max
        )
        self.player.temperature_c = saved_game.player_stats.get("temperature_c", 20.0)
        self.player.dead = bool(saved_game.survival_state.get("dead", False))
        self.ground_drops = [drop.copy() for drop in saved_game.ground_drops]
        self.crafting = CraftingSystem(saved_game.craft_job)
        self.tools = ToolBelt(
            saved_game.tool_durability, saved_game.selected_tool
        )
        self.gathering = GatheringSystem(
            self.world,
            self.inventory,
            self.tools,
            seed,
            saved_game.node_states,
        )
        self.wildlife = WildlifeSystem(
            self.world,
            self.buildings,
            seed,
            saved_game.wildlife_state,
        )
        self.wildlife_audio = WildlifeAudio(self.audio_manager)
        self.combat_audio = CombatAudio(self.audio_manager)
        survival_state = saved_game.survival_state or saved_game.player_stats
        self.survival = SurvivalSystem(
            self.player, self.world, self.equipment, seed, survival_state
        )
        self.environment_effects = EnvironmentEffects(
            self.world, seed, WIDTH, HEIGHT
        )
        self.environment_audio = EnvironmentAudio(self.audio_manager)
        self.combat = CombatSystem(
            self.equipment,
            self.inventory,
            self.tools,
            self.player,
            saved_game.combat_state,
            seed,
        )
        self.bosses = BossSystem(self.world, saved_game.boss_state, seed)
        self.camera = Camera(WIDTH, HEIGHT)
        self.camera.follow(self.player.x, self.player.y)
        self.font = pygame.font.Font(None, 22)
        self.small_font = pygame.font.Font(None, 18)
        self.inventory_font = pygame.font.Font(None, 24)
        self.show_inventory = False
        self.show_crafting = False
        self.open_storage_id: str | None = None
        self.build_mode = False
        self.build_category = BUILDING_CATEGORIES[0]
        self.build_rotation = 0
        self.build_message = "Choose a structure and place it on the grid"
        self.selected_structure_id = next(
            structure_id
            for structure_id, definition in STRUCTURES.items()
            if definition.category == self.build_category
        )
        self._last_mouse_position = (WIDTH // 2, HEIGHT // 2)
        self.selected_inventory_slot = 0
        self._move_source: int | None = None
        self.selected_recipe = 0
        self.recipe_category = CRAFTING_CATEGORIES[0]
        self.notices: list[FloatingNotice] = []
        self._last_gather_error: str | None = None
        self._craft_save_elapsed = 0.0
        self._survival_save_elapsed = 0.0
        self._frame_dt = 0.0
        self._consume_animation_remaining = 0.0
        self._attack_animation_remaining = 0.0
        self._attack_charge_started = 0.0
        self._attack_charge_active = False
        self._screen_shake_remaining = 0.0
        self._wildlife_noise_elapsed = 0.0
        self._hud_values = {
            "health": self.player.health,
            "hunger": self.player.hunger,
            "thirst": self.player.thirst,
            "stamina": self.player.stamina,
        }
        self._death_overlay = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        self._death_overlay.fill((15, 19, 18, 150))
        self.world.update_exploration(self.player.x, self.player.y)
        self._save_current_world()

    def close(self) -> None:
        self.environment_audio.close()

    def _collect_combat_feedback(self) -> None:
        for x, y, damage, critical in self.combat.take_damage_numbers():
            label = f"{'CRIT ' if critical else ''}{damage:.0f}"
            self._notify(
                label,
                x,
                y - 22,
                (255, 219, 117) if critical else (244, 157, 123),
            )

    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.MOUSEMOTION:
            self._last_mouse_position = event.pos
        if self.open_storage_id is not None:
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                self._handle_storage_click(event.pos)
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_e:
                self.open_storage_id = None
            return
        if self.build_mode:
            self._handle_build_event(event)
            return
        if self.show_inventory:
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                self._handle_inventory_click(event.pos)
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_i:
                    self.show_inventory = False
                    self.show_crafting = False
                elif event.key == pygame.K_c:
                    self.show_crafting = not self.show_crafting
                elif event.key == pygame.K_x:
                    self._drop_selected_item()
                elif event.key == pygame.K_u:
                    self._use_selected_item()
                elif event.key == pygame.K_e:
                    self._equip_selected_item()
                elif event.key == pygame.K_b:
                    self._toggle_build_mode()
                elif event.key == pygame.K_f:
                    self._handle_f_action()
                elif event.key == pygame.K_g:
                    self._drink_container_water()
                elif event.key == pygame.K_h:
                    self._repair_nearby_structure()
                elif pygame.K_1 <= event.key <= pygame.K_5:
                    self._unequip_slot(EQUIPMENT_SLOTS[event.key - pygame.K_1])
                elif event.key == pygame.K_q:
                    self._split_selected_stack()
                elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self._start_selected_recipe()
                elif event.key == pygame.K_LEFT:
                    self._cycle_recipe_category(-1)
                elif event.key == pygame.K_RIGHT:
                    self._cycle_recipe_category(1)
                elif event.key == pygame.K_UP:
                    self._cycle_recipe(-1)
                elif event.key == pygame.K_DOWN:
                    self._cycle_recipe(1)
            return
        if event.type == pygame.KEYDOWN and event.key == pygame.K_n:
            self.new_world()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_i:
            self.show_inventory = not self.show_inventory
            self.show_crafting = False
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_c:
            self.show_inventory = True
            self.show_crafting = True
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_e:
            if not self._interact_with_nearby_structure():
                if not self._interact_with_wildlife():
                    self._pickup_ground_drops()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
            self._attack_wildlife()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_q:
            self._attack_charge_started = time.monotonic()
            self._attack_charge_active = True
        elif event.type == pygame.KEYUP and event.key == pygame.K_q:
            if self._attack_charge_active:
                mode = (
                    "charged"
                    if time.monotonic() - self._attack_charge_started >= 0.7
                    else "heavy"
                )
                self._attack_charge_active = False
                self._attack_wildlife(mode)
        elif event.type == pygame.KEYDOWN and event.key in (
            pygame.K_LCTRL, pygame.K_RCTRL
        ):
            if self.combat.start_dodge(self.player.facing):
                self.combat_audio.play("dodge")
                self._notify(
                    "Dodge", self.player.x, self.player.y - 28, (164, 205, 232)
                )
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_TAB:
            message = self.combat.cycle_weapon()
            self._notify(message, self.player.x, self.player.y - 28, (218, 226, 156))
            self._save_current_world()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_f:
            self._handle_f_action()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_g:
            self._drink_container_water()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_b:
            self._toggle_build_mode()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_h:
            self._repair_nearby_structure()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_r:
            self._sleep()
        elif event.type == pygame.KEYDOWN:
            slot = event.key - pygame.K_1 + 1
            if self.tools.select_slot(slot):
                self._save_current_world()

    def _handle_build_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.MOUSEMOTION:
            self._last_mouse_position = event.pos
        elif event.type == pygame.MOUSEBUTTONDOWN:
            self._last_mouse_position = event.pos
            if event.button == 3:
                self.build_mode = False
                return
            if event.button == 1 and not self._handle_build_panel_click(event.pos):
                self._place_selected_structure(event.pos)
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_b:
                self.build_mode = False
            elif event.key == pygame.K_i:
                self.build_mode = False
                self.show_inventory = True
                self.show_crafting = False
            elif event.key == pygame.K_r:
                self.build_rotation = (self.build_rotation + 1) % 4
            elif event.key == pygame.K_LEFT:
                self._cycle_build_category(-1)
            elif event.key == pygame.K_RIGHT:
                self._cycle_build_category(1)
            elif event.key == pygame.K_UP:
                self._cycle_build_structure(-1)
            elif event.key == pygame.K_DOWN:
                self._cycle_build_structure(1)

    def _toggle_build_mode(self) -> None:
        if self.player.dead:
            return
        self.build_mode = not self.build_mode
        if self.build_mode:
            self.show_inventory = False
            self.show_crafting = False
            self.open_storage_id = None
            self._notify(
                "Build mode - choose a structure, rotate with R, right-click to exit",
                self.player.x,
                self.player.y - 30,
                (157, 218, 151),
            )

    def _cycle_build_category(self, direction: int) -> None:
        index = BUILDING_CATEGORIES.index(self.build_category)
        self._select_build_category(
            BUILDING_CATEGORIES[(index + direction) % len(BUILDING_CATEGORIES)]
        )

    def _select_build_category(self, category: str) -> None:
        if category not in BUILDING_CATEGORIES:
            return
        self.build_category = category
        options = [
            structure_id
            for structure_id, definition in STRUCTURES.items()
            if definition.category == category
        ]
        if options and self.selected_structure_id not in options:
            self.selected_structure_id = options[0]

    def _cycle_build_structure(self, direction: int) -> None:
        options = [
            structure_id
            for structure_id, definition in STRUCTURES.items()
            if definition.category == self.build_category
        ]
        if options:
            index = options.index(self.selected_structure_id)
            self.selected_structure_id = options[(index + direction) % len(options)]

    def _build_panel(self) -> pygame.Rect:
        return pygame.Rect(14, HEIGHT - 224, 410, 214)

    def _build_panel_items(self) -> list[str]:
        return [
            structure_id
            for structure_id, definition in STRUCTURES.items()
            if definition.category == self.build_category
        ]

    def _build_window_start(self, count: int) -> int:
        options = self._build_panel_items()
        if not options:
            return 0
        selected = options.index(self.selected_structure_id)
        return max(0, min(selected - 2, count - 6))

    def _handle_build_panel_click(self, position: tuple[int, int]) -> bool:
        panel = self._build_panel()
        if not panel.collidepoint(position):
            return False
        for index, category in enumerate(BUILDING_CATEGORIES):
            tab = pygame.Rect(panel.x + 7 + index * 132, panel.y + 7, 126, 24)
            if tab.collidepoint(position):
                self._select_build_category(category)
                return True
        options = self._build_panel_items()
        start = self._build_window_start(len(options))
        list_rect = pygame.Rect(panel.x + 7, panel.y + 38, panel.width - 14, 6 * 25)
        if list_rect.collidepoint(position):
            index = start + (position[1] - list_rect.y) // 25
            if index < len(options):
                self.selected_structure_id = options[index]
        return True

    def _place_selected_structure(
        self, screen_position: tuple[int, int]
    ) -> None:
        world_x = screen_position[0] + self.camera.x
        world_y = screen_position[1] + self.camera.y
        success, message, _structure = self.buildings.place(
            self.selected_structure_id,
            world_x,
            world_y,
            self.build_rotation,
            self.inventory,
            self.player.rect,
            (self.player.x, self.player.y),
        )
        self.build_message = message
        color = (157, 218, 151) if success else (244, 157, 123)
        self._notify(message, world_x, world_y - 24, color)
        if success:
            self._save_current_world()

    def _draw_build_mode(self) -> None:
        panel = self._build_panel()
        mouse_x, mouse_y = self._last_mouse_position
        over_panel = panel.collidepoint((mouse_x, mouse_y))
        world_x = mouse_x + self.camera.x
        world_y = mouse_y + self.camera.y
        snapped_x = self.buildings.snap(world_x)
        snapped_y = self.buildings.snap(world_y)
        valid, reason = self.buildings.validate_placement(
            self.selected_structure_id,
            snapped_x,
            snapped_y,
            self.build_rotation,
            self.inventory,
            self.player.rect,
            (self.player.x, self.player.y),
        )
        if not over_panel:
            self.buildings.draw_preview(
                self.screen,
                self.camera,
                self.selected_structure_id,
                snapped_x,
                snapped_y,
                self.build_rotation,
                valid,
            )
        pygame.draw.rect(self.screen, (19, 31, 28), panel, border_radius=4)
        pygame.draw.rect(self.screen, (174, 185, 151), panel, 2, border_radius=4)
        for index, category in enumerate(BUILDING_CATEGORIES):
            tab = pygame.Rect(panel.x + 7 + index * 132, panel.y + 7, 126, 24)
            pygame.draw.rect(
                self.screen,
                (78, 103, 74) if category == self.build_category else (40, 53, 46),
                tab,
                border_radius=3,
            )
            self.screen.blit(
                self.small_font.render(category, True, HUD_COLOR),
                (tab.x + 8, tab.y + 4),
            )
        options = self._build_panel_items()
        start = self._build_window_start(len(options))
        for row, structure_id in enumerate(options[start : start + 6]):
            y = panel.y + 38 + row * 25
            if structure_id == self.selected_structure_id:
                pygame.draw.rect(
                    self.screen,
                    (65, 82, 64),
                    (panel.x + 7, y, panel.width - 14, 24),
                    border_radius=2,
                )
            candidate = STRUCTURES[structure_id]
            has_kit = self.inventory.items.get(candidate.item_id, 0) > 0
            affordable = has_kit or all(
                self.inventory.items.get(item_id, 0) >= quantity
                for item_id, quantity in candidate.cost.items()
            )
            costs = (
                f"kit x{self.inventory.items[candidate.item_id]}"
                if has_kit
                else " ".join(
                    f"{ITEMS[item_id].icon} "
                    f"{self.inventory.items.get(item_id, 0)}/{quantity}"
                    for item_id, quantity in candidate.cost.items()
                )
            )
            label = self.small_font.render(
                f"{candidate.name}   {costs}",
                True,
                (187, 218, 162) if affordable else (208, 135, 118),
            )
            self.screen.blit(label, (panel.x + 12, y + 3))
        if not over_panel:
            self.build_message = reason
        status_color = (157, 218, 151) if valid else (244, 157, 123)
        status = self.small_font.render(
            f"{self.build_message}  |  LMB place  R rotate  RMB exit",
            True,
            status_color,
        )
        self.screen.blit(status, (panel.x + 8, panel.bottom - 19))

    def new_world(self) -> None:
        seed = secrets.randbits(32)
        while seed == self.world.seed:
            seed = secrets.randbits(32)
        self.world = World(seed)
        self.buildings = BuildingSystem(self.world)
        self.player = Player()
        self.equipment = EquipmentSystem()
        self.inventory = Inventory()
        self.tools = ToolBelt()
        self.ground_drops = []
        self.crafting = CraftingSystem()
        self.gathering = GatheringSystem(
            self.world, self.inventory, self.tools, seed
        )
        self.wildlife = WildlifeSystem(self.world, self.buildings, seed)
        self.survival = SurvivalSystem(
            self.player, self.world, self.equipment, seed
        )
        self.environment_effects = EnvironmentEffects(
            self.world, seed, WIDTH, HEIGHT
        )
        self.combat = CombatSystem(
            self.equipment, self.inventory, self.tools, self.player, seed=seed
        )
        self.bosses = BossSystem(self.world, seed=seed)
        self.notices.clear()
        self.show_inventory = False
        self.show_crafting = False
        self.open_storage_id = None
        self.build_mode = False
        self.selected_inventory_slot = 0
        self._move_source = None
        self._last_gather_error = None
        self._survival_save_elapsed = 0.0
        self._consume_animation_remaining = 0.0
        self._attack_animation_remaining = 0.0
        self._attack_charge_started = 0.0
        self._attack_charge_active = False
        self._screen_shake_remaining = 0.0
        self._wildlife_noise_elapsed = 0.0
        self._hud_values = {
            "health": self.player.health,
            "hunger": self.player.hunger,
            "thirst": self.player.thirst,
            "stamina": self.player.stamina,
        }
        self.camera.follow(self.player.x, self.player.y)
        self.world.update_exploration(self.player.x, self.player.y)
        self._save_current_world()

    def take_damage(self, amount: float, source: str = "enemy") -> float:
        reduced = self.combat.mitigate_damage(amount, source)
        environmental = source.lower() in (
            "exposure", "starvation", "dehydration"
        )
        actual = self.survival.apply_damage(
            reduced,
            source,
            protection_override=(
                None if environmental else self.combat.protection_bonus()
            ),
        )
        if actual > 0:
            self.combat_audio.play("block" if self.combat.blocking else "hit")
            if self.screen_shake_enabled:
                self._screen_shake_remaining = 0.14
            self._notify(
                f"{source.title()} damage: {actual:.0f}",
                self.player.x,
                self.player.y - 30,
                (244, 157, 123),
            )
            if self.player.dead:
                self._notify(
                    "You died - respawning soon",
                    self.player.x,
                    self.player.y - 46,
                    (244, 157, 123),
                )
            self._save_current_world()
        return actual

    def update(self, dt: float) -> None:
        self._frame_dt = max(0.0, dt)
        self._screen_shake_remaining = max(
            0.0, self._screen_shake_remaining - self._frame_dt
        )
        blocking = bool(
            pygame.display.get_init()
            and not self.show_inventory
            and self.open_storage_id is None
            and not self.build_mode
            and pygame.mouse.get_pressed()[2]
        )
        self.combat.tick(dt, blocking)
        self._consume_animation_remaining = max(
            0.0, self._consume_animation_remaining - self._frame_dt
        )
        self._attack_animation_remaining = max(
            0.0, self._attack_animation_remaining - self._frame_dt
        )
        previous_crafting_message = self.crafting.message
        job = self.crafting.job
        stations = self.buildings.available_stations(self.player.x, self.player.y)
        station_ready = job is None or job.station is None or job.station in stations
        if job is not None and not station_ready:
            self.crafting.message = f"Paused - requires a nearby {job.station}"
        elif job is not None and self.crafting.message.startswith("Paused"):
            self.crafting.message = f"Crafting {job.name}"
        craft_finished = False
        if not self.player.dead and station_ready:
            craft_finished = self.crafting.update(dt, self.inventory)
        if craft_finished:
            self._notify(
                self.crafting.message, self.player.x, self.player.y - 30,
                (218, 226, 156),
            )
            self._save_current_world()
        elif (
            self.crafting.job is not None
            and self.crafting.progress >= 1.0
            and self.crafting.message != previous_crafting_message
        ):
            self._save_current_world()
        elif self.crafting.job is not None:
            self._craft_save_elapsed += max(0.0, dt)
            if self._craft_save_elapsed >= 1.0:
                self._save_current_world()
        if self.show_inventory:
            self._advance_survival(dt, False)
            return
        if self.open_storage_id is not None:
            self._advance_survival(dt, False)
            return
        if self.player.dead:
            self._advance_survival(dt, False)
            self.camera.follow(self.player.x, self.player.y)
            return
        keys = pygame.key.get_pressed()
        direction_x = float(keys[pygame.K_d]) - float(keys[pygame.K_a])
        direction_y = float(keys[pygame.K_s]) - float(keys[pygame.K_w])
        sprinting = bool(
            (keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT])
            and (direction_x or direction_y)
            and self.survival.can_sprint
            and not self.combat.blocking
            and self.combat.dodge_remaining <= 0
        )
        dodge_x, dodge_y = self.combat.take_dodge_step(dt)
        self.player._move_axis(self.buildings, dodge_x, horizontal=True)
        self.player._move_axis(self.buildings, dodge_y, horizontal=False)
        self.player.update(
            dt,
            self.buildings,
            direction_x,
            direction_y,
            sprint=sprinting,
            speed_multiplier=self.world.movement_multiplier_at(
                self.player.x, self.player.y
            ),
        )
        self.camera.follow(self.player.x, self.player.y)
        self.world.update_exploration(self.player.x, self.player.y)
        self._advance_survival(dt, sprinting)
        if self.player.dead:
            return
        held_interact = not self.build_mode and bool(keys[pygame.K_e])
        result = self.gathering.update(
            self.player.x,
            self.player.y,
            dt,
            held_interact,
            gathering_efficiency=(
                self.equipment.bonus("gathering_efficiency")
                * self.survival.gathering_efficiency
            ),
        )
        if result is not None:
            if result.error:
                if result.message != self._last_gather_error:
                    self._notify(
                        result.message, self.player.x, self.player.y - 28,
                        (244, 157, 123),
                    )
                self._last_gather_error = result.message
            else:
                self._last_gather_error = None
                self._on_gathered(result)
                if result.drops:
                    self.wildlife.emit_noise(
                        self.player.x,
                        self.player.y,
                        float(WILDLIFE_SETTINGS["gather_noise_radius"]),
                        "gather",
                    )
        elif not held_interact:
            self._last_gather_error = None

    def _advance_survival(self, dt: float, sprinting: bool) -> None:
        was_dead = self.player.dead
        if sprinting:
            self._wildlife_noise_elapsed += max(0.0, dt)
            if self._wildlife_noise_elapsed >= 0.55:
                self.wildlife.emit_noise(
                    self.player.x,
                    self.player.y,
                    float(WILDLIFE_SETTINGS["sprint_noise_radius"]),
                    "sprint",
                )
                self._wildlife_noise_elapsed = 0.0
        else:
            self._wildlife_noise_elapsed = 0.0
        wildlife_events = self.wildlife.update(
            dt,
            self.player,
            self.survival.time_hours,
            self.survival.weather.name,
            self.survival.weather.visibility,
        )
        self.wildlife_audio.update(
            self.wildlife, self.player.x, self.player.y, dt
        )
        for wildlife_event in wildlife_events:
            if wildlife_event.kind == "player_damage":
                self.take_damage(wildlife_event.amount, wildlife_event.message)
            elif (
                wildlife_event.kind == "structure_damage"
                and wildlife_event.target_id is not None
            ):
                self.damage_structure(
                    wildlife_event.target_id, wildlife_event.amount
                )
        for boss_event in self.bosses.update(
            dt, self.player, self.buildings, self.wildlife
        ):
            if boss_event.kind == "spawn":
                self.combat_audio.play("boss")
                self._notify(
                    boss_event.message, self.player.x, self.player.y - 48,
                    (244, 193, 123),
                )
            elif boss_event.kind == "projectile":
                self.combat.spawn_projectile(
                    self.bosses.actors[boss_event.boss_id].x,
                    self.bosses.actors[boss_event.boss_id].y,
                    boss_event.direction,
                    boss_event.amount,
                    "enemy",
                    boss_event.message,
                    speed=330,
                    lifetime=2.8,
                )
            elif boss_event.kind == "player_damage":
                self.take_damage(boss_event.amount, boss_event.message)
        for damage, source in self.combat.update_projectiles(
            dt, self.player, self.wildlife, self.bosses,
            self.world, self.buildings,
        ):
            self.take_damage(damage, source)
        self._collect_combat_rewards()
        self._collect_combat_feedback()
        sheltered = self.buildings.is_sheltered(self.player.x, self.player.y)
        messages = self.survival.update(
            dt,
            sprinting,
            near_campfire=self._near_campfire(),
            sheltered=sheltered,
        )
        weather = self.survival.weather
        self.buildings.update(dt, weather)
        thunder = self.environment_effects.update(
            dt,
            self.survival.weather_system,
            self.camera,
            self.player.x,
            self.player.y,
        )
        self.environment_audio.update(weather, thunder, dt)
        for message in messages:
            color = (244, 157, 123) if (
                "danger" in message.lower()
                or "hurting" in message.lower()
                or "died" in message.lower()
            ) else (238, 210, 135)
            self._notify(message, self.player.x, self.player.y - 34, color)
        if was_dead and not self.player.dead:
            self.world.update_exploration(self.player.x, self.player.y)
            self._save_current_world()
        elif self.player.dead and not was_dead:
            self._save_current_world()
        else:
            self._survival_save_elapsed += max(0.0, dt)
            if self._survival_save_elapsed >= 5.0:
                self._save_current_world()

    def draw(self) -> None:
        self.screen.fill(BACKGROUND)
        shake = self._screen_shake_remaining / 0.14
        shake_x = round(math.sin(time.monotonic() * 83) * shake * 3)
        shake_y = round(math.cos(time.monotonic() * 71) * shake * 2)
        self.camera.x -= shake_x
        self.camera.y -= shake_y
        weather = self.survival.weather
        self.world.draw(
            self.screen,
            self.camera,
            weather.wind_strength,
            self.environment_effects.wind_phase,
        )
        self.environment_effects.draw_ground(self.screen, self.camera)
        self.buildings.draw(self.screen, self.camera)
        self.wildlife.draw(self.screen, self.camera)
        self.bosses.draw(self.screen, self.camera, self.font)
        self.combat.draw_projectiles(self.screen, self.camera)
        self._draw_ground_drops()
        self._draw_player()
        self._draw_day_night()
        self.camera.x += shake_x
        self.camera.y += shake_y
        self._draw_hud()
        self._draw_minimap()
        self._draw_gathering_feedback()
        self._draw_floating_notices()
        if self.player.dead:
            self._draw_death_overlay()
        if self.show_inventory:
            self._draw_inventory()
        if self.open_storage_id is not None:
            self._draw_storage()
        if self.build_mode:
            self._draw_build_mode()

    def _draw_day_night(self) -> None:
        self.environment_effects.draw(
            self.screen,
            self.survival.weather_system,
            self.survival.time_hours,
        )

    def _draw_death_overlay(self) -> None:
        self.screen.blit(self._death_overlay, (0, 0))
        label = self.inventory_font.render(
            f"YOU DIED - returning in {math.ceil(self.survival.respawn_remaining)}",
            True,
            (244, 164, 139),
        )
        self.screen.blit(
            label,
            (WIDTH // 2 - label.get_width() // 2, HEIGHT // 2 - label.get_height() // 2),
        )

    def _draw_player(self) -> None:
        sx, sy = self.camera.world_to_screen(self.player.x, self.player.y)
        bob = 1 if int(self.player.walk_time * 10) % 2 else 0
        if self._attack_animation_remaining > 0:
            facing_x, facing_y = self.player.facing
            pygame.draw.line(
                self.screen,
                (246, 224, 151),
                (sx + facing_x * 12, sy + facing_y * 5),
                (sx + facing_x * 44, sy + facing_y * 24),
                3,
            )
        if self._consume_animation_remaining > 0:
            frame = int(self._consume_animation_remaining * 12) % 2
            pygame.draw.circle(
                self.screen,
                (255, 219, 134),
                (sx, sy - 19 - frame * 2),
                4 + frame,
                1,
            )
        pygame.draw.ellipse(self.screen, (36, 55, 39), (sx - 10, sy + 7, 20, 7))
        pygame.draw.rect(self.screen, (161, 96, 59), (sx - 7, sy - 3 + bob, 14, 14))
        pygame.draw.rect(self.screen, (70, 107, 143), (sx - 8, sy - 4 + bob, 16, 11))
        pygame.draw.rect(self.screen, (220, 179, 132), (sx - 6, sy - 14 + bob, 12, 11))
        pygame.draw.rect(self.screen, (74, 54, 42), (sx - 7, sy - 15 + bob, 14, 5))
        eye_x = sx + (3 if self.player.facing[0] >= 0 else -4)
        pygame.draw.rect(self.screen, (44, 44, 39), (eye_x, sy - 10 + bob, 2, 2))

    def _draw_hud(self) -> None:
        panel = pygame.Surface((WIDTH, 94), pygame.SRCALPHA)
        panel.fill((18, 29, 25, 220))
        self.screen.blit(panel, (0, 0))
        needs = (
            ("health", "HP", self.player.health, self.player.max_health, (190, 83, 73)),
            ("hunger", "FOOD", self.player.hunger, self.player.max_hunger, (200, 157, 76)),
            ("thirst", "WATER", self.player.thirst, self.player.max_thirst, (83, 152, 190)),
            ("stamina", "STAM", self.player.stamina, self.survival.max_stamina, (114, 184, 116)),
        )
        for index, (key, label, value, maximum, color) in enumerate(needs):
            y = 7 + index * 19
            displayed = self._hud_values[key]
            factor = 1.0 - math.exp(-max(0.0, self._frame_dt) * 9.0)
            displayed += (value - displayed) * factor
            self._hud_values[key] = displayed
            ratio = max(0.0, min(1.0, displayed / max(1.0, maximum)))
            text = self.small_font.render(label, True, HUD_COLOR)
            self.screen.blit(text, (15, y))
            bar = pygame.Rect(66, y + 2, 118, 9)
            pygame.draw.rect(self.screen, (41, 48, 42), bar)
            bar_color = (202, 83, 72) if ratio <= 0.2 else color
            pygame.draw.rect(
                self.screen,
                bar_color,
                (bar.x, bar.y, round(bar.width * ratio), bar.height),
            )

        biome = self.world.biome_at(self.player.x, self.player.y)
        location_x = int(self.player.x // TILE_SIZE)
        location_y = int(self.player.y // TILE_SIZE)
        details = self.font.render(
            f"{biome.name}  |  {location_x}, {location_y}  |  Seed {self.world.seed}",
            True,
            (164, 193, 148),
        )
        self.screen.blit(details, (212, 12))
        temperature_protection = self.equipment.bonus("temperature_protection")
        thermal_warning = (
            (
                self.player.temperature_c + temperature_protection <= 0
                and not self._near_campfire()
            )
            or self.player.temperature_c - temperature_protection * 0.5 >= 40
        )
        weather = self.survival.weather
        weather_intensity = (
            f" {round(weather.intensity * 100)}%"
            if weather.intensity > 0.05
            else ""
        )
        environment = self.font.render(
            f"{self.survival.time_label}  |  {self.survival.phase_label}  |  "
            f"{weather.label}{weather_intensity}  |  "
            f"{self.player.temperature_c:+.1f} C  |  "
            f"Terrain {round(biome.movement_multiplier * 100)}%",
            True,
            (
                (244, 157, 123)
                if thermal_warning or weather.visibility <= 0.5
                else (216, 205, 153)
            ),
        )
        self.screen.blit(environment, (212, 39))
        self._draw_weather_icon((198, 50), self.survival.weather.name)
        controls = self.small_font.render(
            "WASD move | Shift sprint | E interact | Space attack | "
            "Q heavy/hold charge | Ctrl dodge | RMB block | Tab weapon",
            True,
            HUD_COLOR,
        )
        secondary_controls = self.small_font.render(
            "B build | I inventory | C craft | F fuel | G water | R sleep | H repair",
            True,
            HUD_COLOR,
        )
        self.screen.blit(controls, (212, 65))
        self.screen.blit(secondary_controls, (212, 80))

    def _draw_weather_icon(self, center: tuple[int, int], weather: str) -> None:
        x, y = center
        if weather == "clear":
            pygame.draw.circle(self.screen, (246, 209, 113), center, 5)
            for dx, dy in ((0, -9), (0, 9), (-9, 0), (9, 0)):
                pygame.draw.line(
                    self.screen,
                    (246, 209, 113),
                    (x + dx // 2, y + dy // 2),
                    (x + dx, y + dy),
                    2,
                )
        elif weather in ("snowfall", "blizzard"):
            pygame.draw.circle(self.screen, (224, 238, 241), center, 3)
            pygame.draw.line(self.screen, (224, 238, 241), (x - 7, y), (x + 7, y), 2)
            pygame.draw.line(self.screen, (224, 238, 241), (x, y - 7), (x, y + 7), 2)
        elif weather == "thunderstorm":
            pygame.draw.lines(
                self.screen,
                (239, 208, 106),
                False,
                ((x + 2, y - 8), (x - 2, y), (x + 2, y), (x - 2, y + 8)),
                3,
            )
        elif weather == "sandstorm":
            for offset in (-5, 0, 5):
                pygame.draw.line(
                    self.screen, (208, 176, 124),
                    (x - 8, y + offset), (x + 7, y + offset - 2), 2,
                )
        elif weather == "fog":
            for offset in (-4, 0, 4):
                pygame.draw.line(
                    self.screen, (196, 207, 202),
                    (x - 7, y + offset), (x + 7, y + offset), 2,
                )
        else:
            pygame.draw.circle(self.screen, (178, 201, 214), (x - 2, y - 3), 5)
            pygame.draw.circle(self.screen, (178, 201, 214), (x + 2, y - 3), 5)
            if weather in ("light_rain", "heavy_rain"):
                pygame.draw.line(
                    self.screen, (147, 195, 224), (x - 5, y + 5), (x - 7, y + 9), 2
                )
                pygame.draw.line(
                    self.screen, (147, 195, 224), (x + 2, y + 5), (x, y + 9), 2
                )

    def _draw_minimap(self) -> None:
        map_x = WIDTH - 204
        map_y = 104
        map_width = 190
        map_height = 142
        cell_pixels = 4
        cells_wide = map_width // cell_pixels
        cells_high = map_height // cell_pixels
        center_x = self.player.x / EXPLORATION_CELL_SIZE
        center_y = self.player.y / EXPLORATION_CELL_SIZE
        left_cell = math.floor(center_x - cells_wide / 2)
        top_cell = math.floor(center_y - cells_high / 2)

        pygame.draw.rect(
            self.screen, (19, 28, 28),
            (map_x - 3, map_y - 3, map_width + 6, map_height + 6),
        )
        for cell_y in range(top_cell, top_cell + cells_high + 1):
            for cell_x in range(left_cell, left_cell + cells_wide + 1):
                cell = (cell_x, cell_y)
                explored = self.world.explored_biomes.get(cell)
                if explored is None:
                    continue
                biome_name, water = explored
                color = (
                    (65, 111, 157)
                    if water
                    else BIOMES[biome_name].ground_color
                )
                pixel_x = map_x + round(
                    (cell_x - center_x + cells_wide / 2) * cell_pixels
                )
                pixel_y = map_y + round(
                    (cell_y - center_y + cells_high / 2) * cell_pixels
                )
                pygame.draw.rect(
                    self.screen, color, (pixel_x, pixel_y, cell_pixels, cell_pixels)
                )

        pygame.draw.rect(
            self.screen, (193, 190, 160),
            (map_x - 3, map_y - 3, map_width + 6, map_height + 6), 1,
        )
        pygame.draw.circle(
            self.screen, (255, 228, 124),
            (map_x + map_width // 2, map_y + map_height // 2), 3,
        )
        label = self.small_font.render("EXPLORED", True, HUD_COLOR)
        self.screen.blit(
            label, (map_x + map_width - label.get_width(), map_y + map_height + 7)
        )

    def _draw_gathering_feedback(self) -> None:
        panel_y = HEIGHT - 72
        panel = pygame.Surface((WIDTH, 72), pygame.SRCALPHA)
        panel.fill((18, 29, 25, 220))
        self.screen.blit(panel, (0, panel_y))

        selected_tool = self.tools.active
        remaining = self.tools.active_durability
        tool_slot = (
            f"Slot {TOOL_ORDER.index(self.tools.selected_tool) + 1}"
            if self.tools.selected_tool in TOOL_ORDER
            else "Equipped"
        )
        tool_line = self.font.render(
            f"{selected_tool.display_name}  {remaining}/{selected_tool.durability}  "
            f"| {tool_slot}",
            True,
            (216, 205, 153) if remaining else (230, 125, 110),
        )
        wildlife_prompt = self.wildlife.interaction_prompt(
            self.player.x, self.player.y
        )
        prompt = self.font.render(
            wildlife_prompt or self.gathering.status_text,
            True,
            (238, 210, 135) if wildlife_prompt else HUD_COLOR,
        )
        self.screen.blit(tool_line, (18, panel_y + 10))
        self.screen.blit(prompt, (18, panel_y + 39))
        weapon_id = self.combat.weapon_id
        if weapon_id is None:
            weapon_status = "Weapon: fists"
        else:
            definition = WEAPONS[weapon_id]
            remaining = self.combat.weapon_remaining
            weapon_status = (
                f"{ITEMS[weapon_id].display_name}  {remaining}/{definition.durability}"
            )
            if definition.ammunition is not None:
                weapon_status += (
                    f"  | {ITEMS[definition.ammunition].display_name}: "
                    f"{self.inventory.items.get(definition.ammunition, 0)}"
                )
        armor_status = "  ".join(
            f"{ITEMS[item_id].display_name} {self.combat.armor_durability[item_id]}"
            for item_id in self.equipment.slots.values()
            if item_id in ARMOR
        )
        status = self.small_font.render(
            weapon_status + (f"  |  {armor_status}" if armor_status else ""),
            True,
            (216, 205, 153),
        )
        self.screen.blit(status, (360, panel_y + 16))

        target = self.gathering.current_target
        if target is not None:
            sx, sy = self.camera.world_to_screen(target.x, target.y)
            pygame.draw.circle(self.screen, (238, 223, 159), (sx, sy), 23, 1)
            if self.gathering.progress > 0:
                bar = pygame.Rect(sx - 31, sy - 42, 62, 7)
                pygame.draw.rect(self.screen, (26, 32, 29), bar)
                pygame.draw.rect(
                    self.screen, (222, 193, 111),
                    (bar.x, bar.y, round(bar.width * self.gathering.progress), bar.height),
                )

    def _draw_inventory(self) -> None:
        panel = pygame.Rect(WIDTH // 2 - 425, HEIGHT // 2 - 260, 850, 520)
        pygame.draw.rect(self.screen, (22, 34, 31), panel, border_radius=5)
        pygame.draw.rect(self.screen, (170, 175, 146), panel, 2, border_radius=5)
        title_text = "Crafting" if self.show_crafting else "Inventory"
        title = self.inventory_font.render(
            f"{title_text}  (I close  C switch)", True, HUD_COLOR
        )
        capacity = self.font.render(
            f"{self.inventory.used_slots}/{self.inventory.capacity} slots",
            True,
            (168, 195, 151),
        )
        self.screen.blit(title, (panel.x + 18, panel.y + 14))
        self.screen.blit(capacity, (panel.right - capacity.get_width() - 18, panel.y + 18))
        slot_size, gap = 52, 6
        mouse_position = pygame.mouse.get_pos() if pygame.display.get_init() else (-1, -1)
        for index in range(self.inventory.capacity):
            column, row = index % 6, index // 6
            rect = pygame.Rect(
                panel.x + 20 + column * (slot_size + gap),
                panel.y + 62 + row * (slot_size + gap),
                slot_size,
                slot_size,
            )
            pygame.draw.rect(self.screen, (39, 52, 46), rect, border_radius=3)
            selected = index == self.selected_inventory_slot
            hovered = rect.collidepoint(mouse_position)
            pygame.draw.rect(
                self.screen,
                (235, 205, 123) if selected else (
                    (180, 197, 151) if hovered else (104, 119, 101)
                ),
                rect,
                2 if selected else 1,
                border_radius=3,
            )
            stack = self.inventory.slots[index]
            if stack is not None:
                item = ITEMS[stack.item_id]
                icon = self.font.render(item.icon, True, (222, 217, 178))
                self.screen.blit(icon, (rect.centerx - icon.get_width() // 2, rect.y + 9))
                if stack.quantity > 1:
                    amount = self.small_font.render(str(stack.quantity), True, HUD_COLOR)
                    self.screen.blit(amount, (rect.right - amount.get_width() - 4, rect.bottom - 17))

        selected_stack = self.inventory.slots[self.selected_inventory_slot]
        info_y = panel.y + 62 + ((self.inventory.capacity + 5) // 6) * (slot_size + gap) + 8
        if selected_stack is not None:
            item = ITEMS[selected_stack.item_id]
            info = self.font.render(
                f"{item.display_name} x{selected_stack.quantity} - {item.description}",
                True,
                (221, 213, 177),
            )
            self.screen.blit(info, (panel.x + 18, min(info_y, panel.bottom - 70)))
        controls = self.small_font.render(
            "Click move  Q split  X drop  U use  E equip  1-5 unequip",
            True,
            (168, 195, 151),
        )
        self.screen.blit(controls, (panel.x + 18, panel.bottom - 28))

        right_x = panel.x + 395
        if self.show_crafting:
            self._draw_crafting_panel(panel, right_x)
        else:
            self._draw_equipment_panel(right_x, panel.y + 62)

    def _storage_panel(self) -> pygame.Rect:
        return pygame.Rect(30, 70, WIDTH - 60, HEIGHT - 140)

    def _storage_grid_rect(self, side: str) -> pygame.Rect:
        panel = self._storage_panel()
        x = panel.x + 20 if side == "player" else panel.x + 470
        return pygame.Rect(x, panel.y + 75, 6 * 51 - 5, 6 * 51 - 5)

    def _handle_storage_click(self, position: tuple[int, int]) -> None:
        if self.open_storage_id is None:
            return
        storage = self.buildings.storage_inventory(self.open_storage_id)
        for side, source, destination in (
            ("player", self.inventory, storage),
            ("storage", storage, self.inventory),
        ):
            grid = self._storage_grid_rect(side)
            if not grid.collidepoint(position):
                continue
            column = (position[0] - grid.x) // 51
            row = (position[1] - grid.y) // 51
            index = row * 6 + column
            if index >= source.capacity:
                return
            stack = source.slots[index]
            if stack is None:
                return
            source_trial = Inventory(source.to_slots(), source.capacity)
            destination_trial = Inventory(
                destination.to_slots(), destination.capacity
            )
            if not destination_trial.add_many({stack.item_id: stack.quantity}):
                self.crafting.message = "No room in the other inventory"
                return
            if not source_trial.remove(stack.item_id, stack.quantity):
                raise RuntimeError("Storage transfer source changed unexpectedly")
            source.slots = source_trial.slots
            destination.slots = destination_trial.slots
            self.crafting.message = (
                f"Transferred {stack.quantity} {ITEMS[stack.item_id].display_name}"
            )
            self._save_current_world()
            return

    def _draw_storage(self) -> None:
        if self.open_storage_id is None:
            return
        state = self.buildings.structure(self.open_storage_id)
        if state is None:
            self.open_storage_id = None
            return
        storage = self.buildings.storage_inventory(self.open_storage_id)
        panel = self._storage_panel()
        pygame.draw.rect(self.screen, (22, 34, 31), panel, border_radius=5)
        pygame.draw.rect(self.screen, (170, 175, 146), panel, 2, border_radius=5)
        self.screen.blit(
            self.inventory_font.render(
                f"Storage Chest  (E close) - {self.crafting.message}",
                True,
                HUD_COLOR,
            ),
            (panel.x + 18, panel.y + 13),
        )
        slot_size, gap = 46, 5
        for side, inventory, title in (
            ("player", self.inventory, "Player Inventory"),
            ("storage", storage, "Chest Contents"),
        ):
            grid = self._storage_grid_rect(side)
            self.screen.blit(
                self.font.render(
                    f"{title}: {inventory.used_slots}/{inventory.capacity} slots",
                    True,
                    (168, 195, 151),
                ),
                (grid.x, panel.y + 48),
            )
            for index in range(inventory.capacity):
                column, row = index % 6, index // 6
                rect = pygame.Rect(
                    grid.x + column * (slot_size + gap),
                    grid.y + row * (slot_size + gap),
                    slot_size,
                    slot_size,
                )
                pygame.draw.rect(self.screen, (39, 52, 46), rect, border_radius=3)
                pygame.draw.rect(self.screen, (104, 119, 101), rect, 1, border_radius=3)
                stack = inventory.slots[index]
                if stack is None:
                    continue
                item = ITEMS[stack.item_id]
                icon = self.font.render(item.icon, True, (222, 217, 178))
                self.screen.blit(
                    icon,
                    (rect.centerx - icon.get_width() // 2, rect.y + 5),
                )
                amount = self.small_font.render(str(stack.quantity), True, HUD_COLOR)
                self.screen.blit(
                    amount, (rect.right - amount.get_width() - 3, rect.bottom - 16)
                )
        self.screen.blit(
            self.small_font.render(
                "Click a stack to transfer it. Full stacks stay in their source.",
                True,
                (218, 205, 153),
            ),
            (panel.x + 20, panel.bottom - 24),
        )

    def _draw_equipment_panel(self, x: int, y: int) -> None:
        heading = self.font.render("Equipment", True, (168, 195, 151))
        self.screen.blit(heading, (x, y))
        for index, slot in enumerate(EQUIPMENT_SLOTS):
            item_id = self.equipment.slots[slot]
            label = "Empty" if item_id is None else ITEMS[item_id].display_name
            line = self.font.render(
                f"{index + 1}. {slot.replace('_', ' ').title()}: {label}",
                True,
                HUD_COLOR,
            )
            self.screen.blit(line, (x, y + 32 + index * 29))
        capacity = self.font.render(
            f"Gathering bonus: {self.equipment.bonus('gathering_efficiency'):.2f}x",
            True,
            (218, 204, 157),
        )
        self.screen.blit(capacity, (x, y + 190))
        stats = self.small_font.render(
            f"Protection {self.equipment.bonus('protection'):g}  |  "
            f"Combat {self.equipment.bonus('combat_effectiveness'):g}",
            True,
            (218, 204, 157),
        )
        self.screen.blit(stats, (x, y + 214))
        water = self.font.render(
            f"Container water: {self.equipment.water_amount}/"
            f"{self.equipment.water_capacity}",
            True,
            (151, 204, 231),
        )
        self.screen.blit(water, (x, y + 237))
        tools_top = y + 270
        self.screen.blit(
            self.font.render("Tool durability (1-5 select)", True, (168, 195, 151)),
            (x, tools_top),
        )
        for slot, tool_id in enumerate(TOOL_ORDER, start=1):
            tool = TOOLS[tool_id]
            remaining = self.tools.durability[tool_id]
            line = self.small_font.render(
                f"{slot}. {tool.display_name} {remaining}/{tool.durability}",
                True,
                (238, 218, 145) if tool_id == self.tools.selected_tool else HUD_COLOR,
            )
            self.screen.blit(line, (x, tools_top + 29 + (slot - 1) * 24))

    def _draw_crafting_panel(self, panel: pygame.Rect, x: int) -> None:
        y = panel.y + 58
        for index, category in enumerate(CRAFTING_CATEGORIES):
            rect = pygame.Rect(x + index * 100, y, 96, 25)
            active = category == self.recipe_category
            pygame.draw.rect(self.screen, (77, 96, 76) if active else (39, 52, 46), rect)
            label = self.small_font.render(category, True, HUD_COLOR)
            self.screen.blit(label, (rect.x + 5, rect.y + 5))
        recipes = self._visible_recipes()
        list_y = y + 34
        first_visible = self._recipe_window_start(len(recipes))
        visible_recipes = recipes[first_visible:first_visible + 8]
        available_stations = self.buildings.available_stations(
            self.player.x, self.player.y
        )
        for index, recipe in enumerate(visible_recipes):
            rect = pygame.Rect(x, list_y + index * 29, 405, 26)
            if first_visible + index == self.selected_recipe:
                pygame.draw.rect(self.screen, (71, 84, 66), rect)
            affordable = all(
                self.inventory.items.get(item_id, 0) >= quantity
                for item_id, quantity in recipe.ingredients.items()
            ) and (
                recipe.station is None or recipe.station in available_stations
            )
            label = self.small_font.render(
                f"{recipe.name} ({recipe.craft_seconds:g}s)",
                True,
                (218, 204, 157) if affordable else (153, 153, 143),
            )
            self.screen.blit(label, (rect.x + 6, rect.y + 5))
        if recipes:
            recipe = recipes[self.selected_recipe % len(recipes)]
            details_y = list_y + len(visible_recipes) * 29 + 8
            for index, (item_id, quantity) in enumerate(recipe.ingredients.items()):
                available = self.inventory.items.get(item_id, 0)
                details = self.small_font.render(
                    f"{ITEMS[item_id].display_name}: {available}/{quantity}",
                    True,
                    (218, 204, 157) if available >= quantity else (204, 137, 119),
                )
                self.screen.blit(details, (x, details_y + index * 18))
            if recipe.station is not None:
                station_color = (
                    (218, 204, 157)
                    if recipe.station in available_stations
                    else (204, 137, 119)
                )
                station = self.small_font.render(
                    f"Station: {recipe.station.title()}",
                    True,
                    station_color,
                )
                self.screen.blit(station, (x + 210, details_y))
        self.screen.blit(
            self.small_font.render(self.crafting.message, True, HUD_COLOR),
            (x, panel.bottom - 68),
        )
        bar = pygame.Rect(x, panel.bottom - 42, 300, 9)
        pygame.draw.rect(self.screen, (39, 46, 40), bar)
        pygame.draw.rect(
            self.screen, (214, 180, 98),
            (bar.x, bar.y, round(bar.width * self.crafting.progress), bar.height),
        )
        self.screen.blit(
            self.small_font.render("Enter craft  /  arrows navigate", True, HUD_COLOR),
            (x, panel.bottom - 24),
        )
        craft_button = pygame.Rect(x + 310, panel.bottom - 49, 94, 25)
        pygame.draw.rect(self.screen, (87, 106, 72), craft_button, border_radius=3)
        button_label = self.small_font.render("CRAFT", True, HUD_COLOR)
        self.screen.blit(
            button_label,
            (craft_button.centerx - button_label.get_width() // 2,
             craft_button.centery - button_label.get_height() // 2),
        )

    def _inventory_panel(self) -> pygame.Rect:
        return pygame.Rect(WIDTH // 2 - 425, HEIGHT // 2 - 260, 850, 520)

    def _handle_inventory_click(self, position: tuple[int, int]) -> None:
        panel = self._inventory_panel()
        grid = pygame.Rect(panel.x + 20, panel.y + 62, 6 * 58 - 6, 6 * 58 - 6)
        if grid.collidepoint(position):
            column = (position[0] - grid.x) // 58
            row = (position[1] - grid.y) // 58
            index = row * 6 + column
            if index >= self.inventory.capacity:
                return
            if self._move_source is not None and index != self._move_source:
                self.inventory.move(self._move_source, index)
                self._move_source = None
                self._save_current_world()
            else:
                self.selected_inventory_slot = index
                self._move_source = index if self.inventory.slots[index] is not None else None
            return
        if not self.show_crafting:
            return
        x, y = panel.x + 395, panel.y + 58
        craft_button = pygame.Rect(x + 310, panel.bottom - 49, 94, 25)
        if craft_button.collidepoint(position):
            self._start_selected_recipe()
            return
        if y <= position[1] <= y + 25:
            category_index = (position[0] - x) // 100
            if 0 <= category_index < len(CRAFTING_CATEGORIES):
                self.recipe_category = CRAFTING_CATEGORIES[category_index]
                self.selected_recipe = 0
            return
        list_y = y + 34
        if position[0] >= x and position[1] >= list_y:
            recipes = self._visible_recipes()
            index = (position[1] - list_y) // 29
            first_visible = self._recipe_window_start(len(recipes))
            if 0 <= index < min(8, len(recipes) - first_visible):
                self.selected_recipe = first_visible + index

    def _visible_recipes(self):
        return [
            recipe for recipe in RECIPES.values()
            if recipe.category == self.recipe_category
        ]

    def _cycle_recipe_category(self, direction: int) -> None:
        current = CRAFTING_CATEGORIES.index(self.recipe_category)
        self.recipe_category = CRAFTING_CATEGORIES[
            (current + direction) % len(CRAFTING_CATEGORIES)
        ]
        self.selected_recipe = 0

    def _cycle_recipe(self, direction: int) -> None:
        recipes = self._visible_recipes()
        if recipes:
            self.selected_recipe = (self.selected_recipe + direction) % len(recipes)

    def _recipe_window_start(self, count: int) -> int:
        return max(0, min(self.selected_recipe - 3, count - 8))

    def _start_selected_recipe(self) -> None:
        if self.player.dead:
            self.crafting.message = "You cannot craft while incapacitated"
            return
        recipes = self._visible_recipes()
        if not recipes:
            return
        recipe = recipes[self.selected_recipe % len(recipes)]
        stations = self.buildings.available_stations(
            self.player.x, self.player.y
        )
        started, message = self.crafting.start(
            recipe.recipe_id, self.inventory, stations
        )
        self.crafting.message = message
        if started:
            self._save_current_world()

    def _drop_selected_item(self) -> None:
        stack = self.inventory.slots[self.selected_inventory_slot]
        if stack is None:
            self.crafting.message = "Select an item to drop"
            return
        self.ground_drops.append({
            "item_id": stack.item_id,
            "quantity": stack.quantity,
            "x": self.player.x + self.player.facing[0] * 28,
            "y": self.player.y + self.player.facing[1] * 28,
        })
        self.inventory.remove(stack.item_id, stack.quantity)
        self._notify(f"Dropped {ITEMS[stack.item_id].display_name}", self.player.x, self.player.y - 28, (205, 190, 145))
        self._save_current_world()

    def _split_selected_stack(self) -> None:
        stack = self.inventory.slots[self.selected_inventory_slot]
        if stack is None or stack.quantity < 2:
            self.crafting.message = "Select a stack of at least two items"
            return
        if self.inventory.split(self.selected_inventory_slot, stack.quantity // 2):
            self._save_current_world()
            self.crafting.message = "Stack split"
        else:
            self.crafting.message = "No empty slot for split stack"

    def _use_selected_item(self) -> None:
        if self.player.dead:
            self.crafting.message = "You cannot use items while incapacitated"
            return
        stack = self.inventory.slots[self.selected_inventory_slot]
        if stack is None:
            self.crafting.message = "Select an item to use"
            return
        item = ITEMS[stack.item_id]
        used, message = self.survival.consume(item)
        if not used:
            self.crafting.message = message
            return
        self.inventory.remove(stack.item_id, 1)
        self.crafting.message = message
        self._consume_animation_remaining = 0.7
        self._notify(self.crafting.message, self.player.x, self.player.y - 28, (218, 226, 156))
        self._save_current_world()

    def _interact_with_nearby_structure(self) -> bool:
        if self.player.dead:
            return False
        state = self.buildings.nearest(
            self.player.x,
            self.player.y,
            INTERACTION_RANGE,
            interactive_only=True,
        )
        if state is None:
            return False
        structure_id = str(state["id"])
        definition = STRUCTURES[str(state["type"])]
        success = True
        if definition.interaction == "storage":
            self.open_storage_id = structure_id
            self.show_inventory = False
            self.show_crafting = False
            self.crafting.message = f"{definition.name} opened"
            return True
        if definition.interaction == "campfire":
            success, message = self.buildings.toggle_fire(structure_id)
        elif definition.interaction == "door":
            success, message = self.buildings.toggle_door(structure_id)
        elif definition.interaction == "collector":
            success, message = self.buildings.collect_water(
                structure_id, self.inventory
            )
        elif definition.interaction == "bed":
            message = "Press R to rest near a lit fire or inside a complete shelter"
        elif definition.interaction == "station":
            self.show_inventory = True
            self.show_crafting = True
            category = "Materials" if definition.station == "workbench" else "Survival"
            if category in CRAFTING_CATEGORIES:
                self.recipe_category = category
                self.selected_recipe = 0
            message = f"{definition.name} ready for crafting"
        else:
            return False
        color = (157, 218, 151) if success else (244, 157, 123)
        self._notify(message, self.player.x, self.player.y - 28, color)
        if success and definition.interaction != "bed":
            self._save_current_world()
        return True

    def _interact_with_wildlife(self) -> bool:
        result = self.wildlife.harvest_nearby(
            self.player.x, self.player.y, self.inventory
        )
        if result is None:
            return False
        success, message, collected = result
        self._notify(
            message,
            self.player.x,
            self.player.y - 28,
            (157, 218, 151) if success else (244, 157, 123),
        )
        if success:
            for item_id, quantity in collected.items():
                self._notify(
                    f"+{quantity} {ITEMS[item_id].display_name}",
                    self.player.x,
                    self.player.y - 44,
                    (218, 226, 156),
                )
            self._save_current_world()
        return True

    def _attack_wildlife(self, mode: str = "light") -> None:
        if self.player.dead or self.show_inventory or self.open_storage_id is not None or self.build_mode:
            return
        result = self.combat.attack(
            self.player.x,
            self.player.y,
            self.player.facing,
            self.wildlife,
            self.bosses,
            mode,
        )
        if result.message in (
            "No ammunition",
            "Too exhausted to attack",
            "Finish your defensive action first",
            "You cannot attack while incapacitated",
            "You need a moment before attacking again",
        ):
            self._notify(
                result.message, self.player.x, self.player.y - 28, (244, 157, 123)
            )
            return
        self.combat_audio.play("hit" if result.damage > 0 else "swing")
        self._attack_animation_remaining = 0.34 if mode != "light" else 0.18
        self.wildlife.emit_noise(
            self.player.x,
            self.player.y,
            float(WILDLIFE_SETTINGS["attack_noise_radius"]),
            "attack",
        )
        message = (
            f"{result.message} ({result.damage:.0f})"
            if result.damage > 0 else result.message
        )
        if result.critical and not result.projectile:
            message = f"CRITICAL! {message}"
        if result.boss_defeated:
            message = "Boss defeated!"
        self._notify(
            message,
            self.player.x,
            self.player.y - 28,
            (244, 201, 107) if result.critical and not result.projectile or result.boss_defeated
            else (157, 218, 151) if result.projectile
            else (218, 226, 156) if result.damage > 0
            else (244, 157, 123),
        )
        self._collect_combat_rewards()
        self._collect_combat_feedback()
        self._save_current_world()

    def _collect_combat_rewards(self) -> None:
        rewards = self.combat.take_pending_rewards()
        if not rewards:
            return
        for boss_id, items in rewards:
            actor = self.bosses.actors[boss_id]
            if self.inventory.add_many(items):
                for item_id, quantity in items.items():
                    self._notify(
                        f"+{quantity} {ITEMS[item_id].display_name}",
                        actor.x, actor.y - 40, (245, 207, 117),
                    )
            else:
                for item_id, quantity in items.items():
                    self.ground_drops.append(
                        {
                            "item_id": item_id,
                            "quantity": quantity,
                            "x": actor.x,
                            "y": actor.y,
                        }
                    )
                self._notify(
                    "Boss loot dropped nearby - inventory full",
                    actor.x, actor.y - 52, (244, 157, 123),
                )
        self._save_current_world()

    def _handle_f_action(self) -> None:
        if self.player.dead:
            return
        fires = [
            state
            for state in self.buildings.structures_near(
                self.player.x, self.player.y, INTERACTION_RANGE
            )
            if STRUCTURES[str(state["type"])].fuelled
        ]
        if fires:
            state = fires[0]
            item_id = next(
                (
                    fuel_id
                    for fuel_id in ("wood", "coal")
                    if self.inventory.items.get(fuel_id, 0) > 0
                ),
                "wood",
            )
            success, message = self.buildings.add_fuel(
                str(state["id"]), item_id, self.inventory
            )
            color = (157, 218, 151) if success else (244, 157, 123)
            self._notify(message, self.player.x, self.player.y - 28, color)
            if success:
                self._save_current_world()
            return
        self._refill_water_container()

    def _repair_nearby_structure(self) -> None:
        if self.player.dead:
            return
        state = self.buildings.nearest(
            self.player.x, self.player.y, INTERACTION_RANGE
        )
        if state is None:
            self._notify("No structure close enough to repair", self.player.x, self.player.y - 28, (244, 157, 123))
            return
        success, message = self.buildings.repair(str(state["id"]), self.inventory)
        self._notify(
            message,
            self.player.x,
            self.player.y - 28,
            (157, 218, 151) if success else (244, 157, 123),
        )
        if success:
            self._save_current_world()

    def damage_structure(self, instance_id: str, damage: float) -> bool:
        state = self.buildings.structure(instance_id)
        if state is None:
            return False
        x, y = float(state["x"]), float(state["y"])
        destroyed, drops = self.buildings.damage_structure(instance_id, damage)
        if not destroyed:
            return False
        if self.open_storage_id == instance_id:
            self.open_storage_id = None
        for item_id, quantity in drops.items():
            self.ground_drops.append({
                "item_id": item_id,
                "quantity": quantity,
                "x": x,
                "y": y,
            })
        self._notify("Structure destroyed", x, y - 24, (244, 157, 123))
        self._save_current_world()
        return True

    def _refill_water_container(self) -> None:
        if self.player.dead:
            return
        if self.equipment.slots["off_hand"] != "water_container":
            self._notify("Equip a water container in your off hand", self.player.x, self.player.y - 28, (244, 157, 123))
            return
        radius = 88
        area = pygame.Rect(
            round(self.player.x - radius),
            round(self.player.y - radius),
            radius * 2,
            radius * 2,
        )
        at_water = any(
            prop.kind == "water_source"
            and math.hypot(prop.x - self.player.x, prop.y - self.player.y) <= radius
            for prop in self.world.interactive_props_near(area)
        )
        if not at_water:
            self._notify("Move closer to a lake or river to refill", self.player.x, self.player.y - 28, (244, 157, 123))
            return
        if not self.equipment.refill_water_container():
            self._notify("Your water container is already full", self.player.x, self.player.y - 28, (244, 157, 123))
            return
        amount = self.equipment.water_amount
        self._notify(f"Refilled {amount} water", self.player.x, self.player.y - 28, (151, 204, 231))
        self._save_current_world()

    def _drink_container_water(self) -> None:
        if self.player.dead:
            return
        if self.equipment.slots["off_hand"] != "water_container":
            self._notify("Equip a water container in your off hand", self.player.x, self.player.y - 28, (244, 157, 123))
            return
        if self.equipment.water_amount <= 0:
            self._notify("Your water container is empty", self.player.x, self.player.y - 28, (244, 157, 123))
            return
        water_effects = ITEMS["water"].effects
        if water_effects is None or "thirst" not in water_effects:
            raise ValueError("Water item is missing its thirst effect")
        thirst_restored = water_effects["thirst"]
        if not self.survival.drink(thirst_restored):
            self._notify("You are not thirsty", self.player.x, self.player.y - 28, (218, 226, 156))
            return
        self.equipment.drink_container_water()
        self._consume_animation_remaining = 0.7
        self._notify("Drank clean water", self.player.x, self.player.y - 28, (151, 204, 231))
        self._save_current_world()

    def _sleep(self) -> None:
        if self.player.dead:
            return
        sheltered = self.buildings.is_sheltered(self.player.x, self.player.y)
        slept, message = self.survival.sleep(
            self._near_campfire() or sheltered,
            self._enemies_nearby(),
        )
        color = (218, 226, 156) if slept else (244, 157, 123)
        self._notify(message, self.player.x, self.player.y - 28, color)
        if slept:
            self._save_current_world()

    def _near_campfire(self) -> bool:
        return self.buildings.nearby_active_campfire(
            self.player.x, self.player.y
        )

    def _enemies_nearby(self) -> bool:
        return self.wildlife.threatening_nearby(
            self.player.x, self.player.y, 180
        ) or any(
            not boss.defeated
            and math.hypot(
                boss.x - self.player.x, boss.y - self.player.y
            ) <= 180
            for boss in self.bosses.actors.values()
        )

    def _equip_selected_item(self) -> None:
        success, message = self.equipment.equip(
            self.inventory, self.selected_inventory_slot
        )
        self.crafting.message = message
        if not success:
            return
        main_hand = self.equipment.slots["main_hand"]
        if main_hand in TOOLS:
            self.tools.select(main_hand)
        else:
            self.tools.select("basic_harvesting_tool")
        self.selected_inventory_slot = min(
            self.selected_inventory_slot, self.inventory.capacity - 1
        )
        self._save_current_world()

    def _unequip_slot(self, slot: str) -> None:
        success, message = self.equipment.unequip(self.inventory, slot)
        self.crafting.message = message
        if success and slot == "main_hand":
            self.tools.select("basic_harvesting_tool")
        if success:
            self._save_current_world()

    def _pickup_ground_drops(self) -> None:
        remaining: list[dict[str, str | float | int]] = []
        collected: list[dict[str, str | float | int]] = []
        for drop in self.ground_drops:
            distance = math.hypot(
                float(drop["x"]) - self.player.x,
                float(drop["y"]) - self.player.y,
            )
            if distance <= 64 and self.inventory.add_many({
                str(drop["item_id"]): int(drop["quantity"])
            }):
                collected.append(drop)
            else:
                remaining.append(drop)
        if collected:
            self.ground_drops = remaining
            for drop in collected:
                item = ITEMS[str(drop["item_id"])]
                self._notify(
                    f"+{drop['quantity']} {item.display_name}",
                    self.player.x,
                    self.player.y - 28,
                    (218, 226, 156),
                )
            self._save_current_world()
        elif any(
            math.hypot(float(drop["x"]) - self.player.x, float(drop["y"]) - self.player.y) <= 64
            for drop in self.ground_drops
        ):
            self._notify("Inventory full", self.player.x, self.player.y - 28, (244, 157, 123))

    def _draw_ground_drops(self) -> None:
        view = self.screen.get_rect()
        for drop in self.ground_drops:
            sx, sy = self.camera.world_to_screen(float(drop["x"]), float(drop["y"]))
            if not view.collidepoint(sx, sy):
                continue
            pygame.draw.rect(self.screen, (43, 39, 30), (sx - 10, sy - 9, 20, 18))
            item = ITEMS[str(drop["item_id"])]
            label = self.small_font.render(item.icon, True, (238, 220, 150))
            self.screen.blit(label, (sx - label.get_width() // 2, sy - label.get_height() // 2))

    def _draw_floating_notices(self) -> None:
        now = time.monotonic()
        visible: list[FloatingNotice] = []
        for notice in self.notices:
            elapsed = now - notice.started
            if elapsed >= 1.8:
                continue
            visible.append(notice)
            sx, sy = self.camera.world_to_screen(
                notice.x, notice.y - elapsed * 24
            )
            label = self.small_font.render(notice.text, True, notice.color)
            self.screen.blit(label, (sx - label.get_width() // 2, sy - label.get_height()))
        self.notices = visible

    def _notify(
        self, text: str, x: float, y: float, color: tuple[int, int, int]
    ) -> None:
        self.notices.append(FloatingNotice(text, x, y, time.monotonic(), color))

    def _on_gathered(self, result: GatherResult) -> None:
        if result.target is not None:
            x, y = result.target.x, result.target.y - 22
        else:
            x, y = self.player.x, self.player.y - 30
        for resource_id, quantity in result.drops:
            resource = RESOURCES[resource_id]
            self._notify(
                f"+{quantity} {resource.display_name}",
                x,
                y,
                (218, 226, 156),
            )
            y -= 15
        self._save_current_world()

    def _save_current_world(self) -> bool:
        self._craft_save_elapsed = 0.0
        self._survival_save_elapsed = 0.0
        game_save = GameSave(
            seed=self.world.seed,
            inventory=self.inventory.to_dict(),
            tool_durability=self.tools.to_dict(),
            node_states=self.gathering.export_node_states(),
            selected_tool=self.tools.selected_tool,
            inventory_slots=self.inventory.to_slots(),
            equipment=self.equipment.to_dict(),
            ground_drops=[drop.copy() for drop in self.ground_drops],
            craft_job=self.crafting.to_dict(),
            player_stats={
                "health": self.player.health,
                "hunger": self.player.hunger,
                "thirst": self.player.thirst,
                "stamina": self.player.stamina,
                "temperature_c": self.player.temperature_c,
            },
            survival_state=self.survival.export_state(),
            campfires=[],
            container_water=self.equipment.water_amount,
            structures=self.buildings.export_state(),
            wildlife_state=self.wildlife.export_state(),
            combat_state=self.combat.export_state(),
            boss_state=self.bosses.export_state(),
            player_position=(self.player.x, self.player.y),
            explored_cells=self.world.export_exploration(),
        )
        try:
            save_game_state(self.save_path, game_save)
        except OSError as error:
            self._notify(
                f"Could not save: {error}", self.player.x, self.player.y - 28,
                (244, 157, 123),
            )
            return False
        return True
