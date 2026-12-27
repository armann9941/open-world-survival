from __future__ import annotations

import math
import random
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pygame

from settings import CHUNK_SIZE, CHUNK_TILES, TILE_SIZE
from src.biomes import BIOMES, Biome
from src.resources import GATHERABLES

if TYPE_CHECKING:
    from src.camera import Camera


MAX_CACHED_CHUNKS = 64
EXPLORATION_CELL_SIZE = 128
OBJECT_CELL_SIZE = 112
WATER_LEVEL = 0.34


@dataclass(frozen=True)
class Prop:
    kind: str
    x: int
    y: int
    collider: pygame.Rect
    biome: str = "grassland"
    node_id: str | None = None


@dataclass
class Chunk:
    x: int
    y: int
    tile_colors: list[tuple[int, int, int]]
    props: list[Prop]
    biome_ids: list[str]
    water_tiles: list[bool]
    ground: pygame.Surface


class World:
    """Seeded noise-based terrain streamed and cached in deterministic chunks."""

    def __init__(self, seed: int) -> None:
        if (
            isinstance(seed, bool)
            or not isinstance(seed, int)
            or not 0 <= seed <= 0xFFFFFFFF
        ):
            raise ValueError("World seed must be an integer from 0 through 4294967295")
        self.seed = seed
        self._chunks: OrderedDict[tuple[int, int], Chunk] = OrderedDict()
        self.explored_cells: set[tuple[int, int]] = set()
        self.explored_biomes: dict[tuple[int, int], tuple[str, bool]] = {}

    @property
    def cached_chunk_count(self) -> int:
        return len(self._chunks)

    def get_chunk(self, chunk_x: int, chunk_y: int) -> Chunk:
        key = (chunk_x, chunk_y)
        chunk = self._chunks.get(key)
        if chunk is not None:
            self._chunks.move_to_end(key)
            return chunk

        chunk = self._generate_chunk(chunk_x, chunk_y)
        self._chunks[key] = chunk
        if len(self._chunks) > MAX_CACHED_CHUNKS:
            self._chunks.popitem(last=False)
        return chunk

    def biome_at(self, x: float, y: float) -> Biome:
        biome_name, _water, _elevation = self._terrain_info(
            x / TILE_SIZE, y / TILE_SIZE
        )
        return BIOMES[biome_name]

    def terrain_at(self, x: float, y: float) -> str:
        biome_name, water, _elevation = self._terrain_info(
            x / TILE_SIZE, y / TILE_SIZE
        )
        return "water" if water else biome_name

    def movement_multiplier_at(self, x: float, y: float) -> float:
        return self.biome_at(x, y).movement_multiplier

    def update_exploration(self, x: float, y: float) -> None:
        center_x = math.floor(x / EXPLORATION_CELL_SIZE)
        center_y = math.floor(y / EXPLORATION_CELL_SIZE)
        for cell_y in range(center_y - 2, center_y + 3):
            for cell_x in range(center_x - 2, center_x + 3):
                if (cell_x - center_x) ** 2 + (cell_y - center_y) ** 2 > 5:
                    continue
                cell = (cell_x, cell_y)
                if cell in self.explored_cells:
                    continue
                sample_x = (cell_x + 0.5) * EXPLORATION_CELL_SIZE
                sample_y = (cell_y + 0.5) * EXPLORATION_CELL_SIZE
                biome_name, water, _elevation = self._terrain_info(
                    sample_x / TILE_SIZE, sample_y / TILE_SIZE
                )
                self.explored_cells.add(cell)
                self.explored_biomes[cell] = (biome_name, water)

    def restore_exploration(self, cells: list[list[int]]) -> None:
        if not isinstance(cells, list) or len(cells) > 1_000_000:
            raise ValueError("Invalid saved world exploration")
        restored: set[tuple[int, int]] = set()
        for cell in cells:
            if (
                not isinstance(cell, list)
                or len(cell) != 2
                or any(
                    isinstance(value, bool) or not isinstance(value, int)
                    for value in cell
                )
                or tuple(cell) in restored
            ):
                raise ValueError("Invalid saved world exploration cell")
            restored.add((cell[0], cell[1]))
        self.explored_cells = restored
        self.explored_biomes = {}
        for cell_x, cell_y in restored:
            sample_x = (cell_x + 0.5) * EXPLORATION_CELL_SIZE
            sample_y = (cell_y + 0.5) * EXPLORATION_CELL_SIZE
            biome_name, water, _elevation = self._terrain_info(
                sample_x / TILE_SIZE, sample_y / TILE_SIZE
            )
            self.explored_biomes[(cell_x, cell_y)] = (biome_name, water)

    def export_exploration(self) -> list[list[int]]:
        return [list(cell) for cell in sorted(self.explored_cells)]

    def chunks_in(self, area: pygame.Rect) -> list[Chunk]:
        left = area.left // CHUNK_SIZE
        right = area.right // CHUNK_SIZE
        top = area.top // CHUNK_SIZE
        bottom = area.bottom // CHUNK_SIZE
        return [
            self.get_chunk(cx, cy)
            for cy in range(top, bottom + 1)
            for cx in range(left, right + 1)
        ]

    def interactive_props_near(self, area: pygame.Rect) -> list[Prop]:
        nearby = [
            prop
            for chunk in self.chunks_in(area)
            for prop in chunk.props
            if prop.node_id is not None and area.collidepoint(prop.x, prop.y)
        ]

        left = area.left // TILE_SIZE
        right = area.right // TILE_SIZE
        top = area.top // TILE_SIZE
        bottom = area.bottom // TILE_SIZE
        for tile_y in range(top, bottom + 1):
            for tile_x in range(left, right + 1):
                x = tile_x * TILE_SIZE + TILE_SIZE // 2
                y = tile_y * TILE_SIZE + TILE_SIZE // 2
                if (
                    area.collidepoint(x, y)
                    and self.terrain_at(x, y) == "water"
                ):
                    nearby.append(
                        Prop(
                            "water_source", x, y, pygame.Rect(0, 0, 0, 0),
                            self.biome_at(x, y).name.lower(),
                            f"water:{tile_x}:{tile_y}",
                        )
                    )
        return nearby

    def colliders_near(self, area: pygame.Rect) -> list[pygame.Rect]:
        search_area = area.inflate(8, 8)
        colliders: list[pygame.Rect] = []
        for chunk in self.chunks_in(search_area):
            colliders.extend(
                prop.collider
                for prop in chunk.props
                if prop.collider.width > 0
                and prop.collider.colliderect(search_area)
            )

        left = search_area.left // TILE_SIZE
        right = search_area.right // TILE_SIZE
        top = search_area.top // TILE_SIZE
        bottom = search_area.bottom // TILE_SIZE
        for tile_y in range(top, bottom + 1):
            for tile_x in range(left, right + 1):
                world_x = tile_x * TILE_SIZE
                world_y = tile_y * TILE_SIZE
                if (
                    self.terrain_at(world_x + TILE_SIZE / 2, world_y + TILE_SIZE / 2)
                    == "water"
                ):
                    water_rect = pygame.Rect(world_x, world_y, TILE_SIZE, TILE_SIZE)
                    if water_rect.colliderect(search_area):
                        colliders.append(water_rect)
        return colliders

    def draw(
        self,
        surface: pygame.Surface,
        camera: Camera,
        wind_strength: float = 0.0,
        wind_phase: float = 0.0,
    ) -> None:
        view = camera.view_rect
        draw_area = view.inflate(TILE_SIZE * 2, TILE_SIZE * 2)
        for chunk in self.chunks_in(draw_area):
            world_x = chunk.x * CHUNK_SIZE
            world_y = chunk.y * CHUNK_SIZE
            screen_x, screen_y = camera.world_to_screen(world_x, world_y)
            surface.blit(chunk.ground, (screen_x, screen_y))
            for prop in chunk.props:
                if draw_area.collidepoint(prop.x, prop.y):
                    sway = (
                        math.sin(wind_phase + (prop.x + prop.y) * 0.009)
                        * max(0.0, min(1.0, wind_strength))
                        * 5
                    )
                    self._draw_prop(surface, camera, prop, sway)

    def _generate_chunk(self, chunk_x: int, chunk_y: int) -> Chunk:
        tile_colors: list[tuple[int, int, int]] = []
        biome_ids: list[str] = []
        water_tiles: list[bool] = []
        ground = pygame.Surface((CHUNK_SIZE, CHUNK_SIZE))
        terrain_grid = [
            [
                self._terrain_info(
                    chunk_x * CHUNK_TILES + tile_x - 1,
                    chunk_y * CHUNK_TILES + tile_y - 1,
                )
                for tile_x in range(CHUNK_TILES + 2)
            ]
            for tile_y in range(CHUNK_TILES + 2)
        ]
        base_colors = [
            [
                (68, 112, 166)
                if water
                else BIOMES[biome_name].ground_color
                for biome_name, water, _elevation in row
            ]
            for row in terrain_grid
        ]

        for tile_y in range(CHUNK_TILES):
            for tile_x in range(CHUNK_TILES):
                world_tile_x = chunk_x * CHUNK_TILES + tile_x
                world_tile_y = chunk_y * CHUNK_TILES + tile_y
                grid_x = tile_x + 1
                grid_y = tile_y + 1
                biome_name, water, _elevation = terrain_grid[grid_y][grid_x]
                adjacent_colors = (
                    base_colors[grid_y][grid_x - 1],
                    base_colors[grid_y][grid_x + 1],
                    base_colors[grid_y - 1][grid_x],
                    base_colors[grid_y + 1][grid_x],
                )
                center_color = base_colors[grid_y][grid_x]
                variation = round(
                    (self._lattice(world_tile_x, world_tile_y, 7) - 0.5) * 8
                )
                color = tuple(
                    max(
                        0,
                        min(
                            255,
                            (
                                center_color[channel] * 4
                                + sum(value[channel] for value in adjacent_colors)
                            )
                            // 8
                            + variation,
                        ),
                    )
                    for channel in range(3)
                )
                biome_ids.append(biome_name)
                water_tiles.append(water)
                tile_colors.append(color)
                local_x = tile_x * TILE_SIZE
                local_y = tile_y * TILE_SIZE
                pygame.draw.rect(
                    ground, color, (local_x, local_y, TILE_SIZE, TILE_SIZE)
                )
                detail_noise = self._lattice(world_tile_x, world_tile_y, 19)
                if detail_noise > 0.79:
                    detail = BIOMES[biome_name].detail_color
                    if water:
                        pygame.draw.line(
                            ground, (color[0] + 12, color[1] + 16, color[2] + 15),
                            (local_x + 8, local_y + 10),
                            (local_x + 19, local_y + 10),
                        )
                    else:
                        pygame.draw.line(
                            ground, detail, (local_x + 8, local_y + 23),
                            (local_x + 10, local_y + 19),
                        )

        props = self._generate_props(chunk_x, chunk_y)
        return Chunk(
            chunk_x, chunk_y, tile_colors, props, biome_ids, water_tiles, ground
        )

    def _terrain_info(self, tile_x: float, tile_y: float) -> tuple[str, bool, float]:
        if abs(tile_x) <= 3 and abs(tile_y) <= 3:
            return "grassland", False, 0.5

        broad_elevation = self._noise(tile_x, tile_y, 58, 1)
        fine_elevation = self._noise(tile_x, tile_y, 23, 2)
        elevation = broad_elevation * 0.74 + fine_elevation * 0.26
        if elevation < WATER_LEVEL:
            return "grassland", True, elevation

        moisture = (
            self._noise(tile_x, tile_y, 42, 3) * 0.72
            + self._noise(tile_x, tile_y, 17, 4) * 0.28
        )
        latitude = 0.5 + 0.5 * math.sin(tile_y / 125)
        temperature = (
            self._noise(tile_x, tile_y, 51, 5) * 0.84 + latitude * 0.16
        )

        if temperature < 0.30:
            biome_name = "snow"
        elif elevation > 0.72:
            biome_name = "mountain"
        elif moisture > 0.72 and elevation < 0.58:
            biome_name = "swamp"
        elif temperature > 0.69 and moisture < 0.43:
            biome_name = "desert"
        elif moisture > 0.56:
            biome_name = "forest"
        else:
            biome_name = "grassland"
        return biome_name, False, elevation

    def _generate_props(self, chunk_x: int, chunk_y: int) -> list[Prop]:
        props: list[Prop] = []
        chunk_left = chunk_x * CHUNK_SIZE
        chunk_top = chunk_y * CHUNK_SIZE
        first_cell_x = chunk_left // OBJECT_CELL_SIZE - 1
        last_cell_x = (chunk_left + CHUNK_SIZE) // OBJECT_CELL_SIZE + 1
        first_cell_y = chunk_top // OBJECT_CELL_SIZE - 1
        last_cell_y = (chunk_top + CHUNK_SIZE) // OBJECT_CELL_SIZE + 1

        for cell_y in range(first_cell_y, last_cell_y + 1):
            for cell_x in range(first_cell_x, last_cell_x + 1):
                rng = random.Random(self._coordinate_seed(cell_x, cell_y, 11))
                x = cell_x * OBJECT_CELL_SIZE + rng.randint(28, OBJECT_CELL_SIZE - 28)
                y = cell_y * OBJECT_CELL_SIZE + rng.randint(28, OBJECT_CELL_SIZE - 28)
                if x // CHUNK_SIZE != chunk_x or y // CHUNK_SIZE != chunk_y:
                    continue
                if x * x + y * y < 144 * 144:
                    continue
                biome_name, water, _elevation = self._terrain_info(
                    x / TILE_SIZE, y / TILE_SIZE
                )
                biome = BIOMES[biome_name]
                if water:
                    continue
                if biome_name == "mountain" and rng.random() < 0.035:
                    props.append(
                        Prop(
                            "cave_entrance",
                            x,
                            y,
                            pygame.Rect(0, 0, 0, 0),
                            biome_name,
                        )
                    )
                    continue
                if rng.random() >= biome.spawn_chance:
                    continue
                kinds, weights = zip(*biome.spawn_weights)
                kind = rng.choices(kinds, weights=weights, k=1)[0]
                collider = self._prop_collider(kind, x, y)
                node_id = (
                    f"node:{cell_x}:{cell_y}:{kind}"
                    if kind in GATHERABLES
                    else None
                )
                props.append(Prop(kind, x, y, collider, biome_name, node_id))
        return props

    @staticmethod
    def _prop_collider(kind: str, x: int, y: int) -> pygame.Rect:
        if kind in ("tree", "pine", "willow", "cactus"):
            return pygame.Rect(x - 7, y + 3, 14, 11)
        if kind in ("bush", "berry_plant", "mushroom_patch"):
            return pygame.Rect(x - 7, y, 14, 9)
        if kind == "rock" or kind.startswith("deposit_"):
            return pygame.Rect(x - 9, y - 5, 18, 13)
        return pygame.Rect(0, 0, 0, 0)

    def _noise(self, x: float, y: float, scale: int, salt: int) -> float:
        scaled_x = x / scale
        scaled_y = y / scale
        left = math.floor(scaled_x)
        top = math.floor(scaled_y)
        horizontal = self._smooth(scaled_x - left)
        vertical = self._smooth(scaled_y - top)
        top_value = self._lerp(
            self._lattice(left, top, salt),
            self._lattice(left + 1, top, salt),
            horizontal,
        )
        bottom_value = self._lerp(
            self._lattice(left, top + 1, salt),
            self._lattice(left + 1, top + 1, salt),
            horizontal,
        )
        return self._lerp(top_value, bottom_value, vertical)

    def _lattice(self, x: int, y: int, salt: int) -> float:
        value = (
            self.seed
            ^ (x * 0x9E3779B1)
            ^ (y * 0x85EBCA77)
            ^ (salt * 0xC2B2AE3D)
        ) & 0xFFFFFFFF
        value ^= value >> 16
        value = (value * 0x7FEB352D) & 0xFFFFFFFF
        value ^= value >> 15
        value = (value * 0x846CA68B) & 0xFFFFFFFF
        value ^= value >> 16
        return value / 0xFFFFFFFF

    def _coordinate_seed(self, x: int, y: int, salt: int) -> int:
        return (
            self.seed
            ^ (x * 0x9E3779B1)
            ^ (y * 0x85EBCA77)
            ^ (salt * 0xC2B2AE3D)
        ) & 0xFFFFFFFF

    @staticmethod
    def _smooth(value: float) -> float:
        return value * value * (3 - 2 * value)

    @staticmethod
    def _lerp(start: float, end: float, amount: float) -> float:
        return start + (end - start) * amount

    @staticmethod
    def _draw_prop(
        surface: pygame.Surface,
        camera: Camera,
        prop: Prop,
        sway: float = 0.0,
    ) -> None:
        sx, sy = camera.world_to_screen(prop.x, prop.y)
        canopy_x = sx + round(sway)
        biome = BIOMES[prop.biome]
        kind = prop.kind

        if kind == "cave_entrance":
            pygame.draw.ellipse(surface, (39, 45, 40), (sx - 17, sy - 6, 34, 18))
            pygame.draw.ellipse(surface, (24, 28, 28), (sx - 11, sy - 5, 22, 15))
            pygame.draw.polygon(
                surface,
                (118, 122, 112),
                ((sx - 18, sy - 3), (sx - 11, sy - 13), (sx - 5, sy - 7)),
            )
            pygame.draw.polygon(
                surface,
                (143, 144, 130),
                ((sx + 18, sy - 3), (sx + 10, sy - 14), (sx + 4, sy - 7)),
            )
        elif kind in ("tree", "pine", "willow", "cactus"):
            pygame.draw.ellipse(surface, (38, 56, 39), (sx - 17, sy + 4, 34, 11))
            if kind == "cactus":
                pygame.draw.rect(surface, (72, 128, 74), (sx - 4, sy - 17, 8, 27))
                pygame.draw.rect(surface, (72, 128, 74), (sx - 10, sy - 11, 6, 9))
                pygame.draw.rect(surface, (72, 128, 74), (sx + 4, sy - 7, 6, 8))
            elif kind == "pine":
                pygame.draw.rect(surface, (92, 70, 48), (sx - 3, sy + 1, 6, 12))
                for offset, width in ((-21, 24), (-13, 30), (-4, 36)):
                    pygame.draw.polygon(
                        surface, (44, 92, 65),
                        ((canopy_x, sy + offset - 12),
                         (canopy_x - width // 2, sy + offset + 5),
                         (canopy_x + width // 2, sy + offset + 5)),
                    )
            else:
                trunk_color = (103, 69, 43) if kind != "willow" else (96, 78, 54)
                pygame.draw.rect(surface, trunk_color, (sx - 4, sy - 1, 8, 15))
                leaf = (50, 94, 52) if kind != "willow" else (87, 119, 70)
                pygame.draw.circle(surface, leaf, (canopy_x, sy - 12), 15)
                pygame.draw.circle(
                    surface, biome.detail_color, (canopy_x - 7, sy - 16), 9
                )
                pygame.draw.circle(surface, leaf, (canopy_x + 7, sy - 16), 8)
        elif kind == "bush":
            pygame.draw.ellipse(surface, (47, 76, 48), (sx - 12, sy, 24, 9))
            pygame.draw.circle(surface, biome.detail_color, (sx - 5, sy - 3), 7)
            pygame.draw.circle(surface, biome.ground_color, (sx + 4, sy - 4), 7)
        elif kind == "berry_plant":
            pygame.draw.ellipse(surface, (45, 76, 49), (sx - 12, sy, 24, 8))
            pygame.draw.circle(surface, (64, 115, 65), (sx - 5, sy - 3), 7)
            pygame.draw.circle(surface, (72, 128, 70), (sx + 4, sy - 4), 7)
            pygame.draw.circle(surface, (159, 60, 83), (sx - 4, sy - 7), 2)
            pygame.draw.circle(surface, (159, 60, 83), (sx + 5, sy - 6), 2)
        elif kind == "mushroom_patch":
            pygame.draw.ellipse(surface, (47, 69, 49), (sx - 11, sy + 2, 22, 7))
            pygame.draw.rect(surface, (221, 209, 176), (sx - 6, sy - 6, 3, 9))
            pygame.draw.rect(surface, (221, 209, 176), (sx + 3, sy - 3, 3, 7))
            pygame.draw.ellipse(surface, (165, 95, 68), (sx - 9, sy - 9, 9, 6))
            pygame.draw.ellipse(surface, (187, 118, 76), (sx + 1, sy - 6, 9, 5))
        elif kind == "flower":
            pygame.draw.line(surface, (57, 102, 55), (sx, sy + 5), (sx, sy - 4), 2)
            pygame.draw.circle(surface, (235, 204, 112), (sx, sy - 5), 3)
            pygame.draw.circle(surface, (230, 226, 197), (sx - 3, sy - 5), 2)
            pygame.draw.circle(surface, (230, 226, 197), (sx + 3, sy - 5), 2)
        elif kind in ("grass", "reed"):
            blade = (103, 143, 75) if kind == "grass" else (110, 139, 82)
            tip_sway = round(sway * 1.7)
            pygame.draw.line(
                surface, blade, (sx - 3, sy + 4), (sx - 5 + tip_sway, sy - 5), 2
            )
            pygame.draw.line(
                surface, blade, (sx, sy + 4), (sx + 1 + tip_sway, sy - 7), 2
            )
            pygame.draw.line(
                surface, blade, (sx + 3, sy + 4), (sx + 6 + tip_sway, sy - 3), 2
            )
        elif kind == "rock" or kind.startswith("deposit_"):
            pygame.draw.ellipse(surface, (50, 68, 55), (sx - 13, sy + 4, 27, 9))
            rock_color = (133, 139, 127)
            pygame.draw.ellipse(surface, rock_color, (sx - 10, sy - 7, 20, 15))
            pygame.draw.ellipse(surface, (169, 174, 155), (sx - 5, sy - 6, 8, 4))
            if kind == "deposit_iron":
                pygame.draw.rect(surface, (107, 104, 93), (sx + 2, sy - 1, 4, 3))
            elif kind == "deposit_copper":
                pygame.draw.rect(surface, (179, 105, 62), (sx + 2, sy - 1, 4, 3))
            elif kind == "deposit_coal":
                pygame.draw.rect(surface, (58, 62, 62), (sx + 2, sy - 1, 4, 3))
            elif kind == "deposit_crystal":
                pygame.draw.polygon(
                    surface, (114, 190, 202),
                    ((sx, sy - 11), (sx + 4, sy - 4), (sx, sy + 1), (sx - 4, sy - 4)),
                )
        elif kind.startswith("wildlife_"):
            animal_color = {
                "wildlife_deer": (151, 105, 62),
                "wildlife_rabbit": (189, 181, 158),
                "wildlife_fox": (193, 107, 55),
                "wildlife_wolf": (116, 123, 126),
                "wildlife_goat": (205, 193, 162),
                "wildlife_frog": (83, 151, 73),
                "wildlife_lizard": (138, 151, 91),
                "wildlife_eagle": (83, 75, 64),
                "wildlife_boar": (117, 84, 61),
                "wildlife_heron": (190, 190, 171),
            }.get(kind, (148, 142, 112))
            pygame.draw.ellipse(surface, animal_color, (sx - 7, sy - 5, 14, 8))
            pygame.draw.circle(surface, animal_color, (sx + 6, sy - 4), 4)

