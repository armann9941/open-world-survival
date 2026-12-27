from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Biome:
    name: str
    ground_color: tuple[int, int, int]
    detail_color: tuple[int, int, int]
    spawn_chance: float
    spawn_weights: tuple[tuple[str, float], ...]
    vegetation: tuple[str, ...]
    wildlife: tuple[str, ...]
    temperature_c: int
    movement_multiplier: float


BIOMES: dict[str, Biome] = {
    "forest": Biome(
        "Forest", (51, 96, 56), (74, 119, 66), 0.72,
        (("tree", 5), ("bush", 2.5), ("berry_plant", 1.0),
         ("mushroom_patch", 0.45), ("grass", 2), ("flower", 1),
         ("rock", 1), ("deposit_iron", 0.18)),
        ("oak trees", "ferns", "berries"),
        (
            "deer", "rabbit", "bird", "fish", "wolf", "bear", "fox",
            "forest_monster",
        ),
        16,
        0.94,
    ),
    "grassland": Biome(
        "Grassland", (83, 132, 71), (111, 157, 84), 0.66,
        (("tree", 1), ("bush", 1.5), ("berry_plant", 0.8),
         ("grass", 4), ("flower", 3),
         ("rock", 1), ("deposit_stone", 0.2)),
        ("tall grass", "wildflowers", "scattered trees"),
        ("deer", "rabbit", "bird", "fish", "wild_boar", "wolf", "fox"),
        20, 1.0,
    ),
    "desert": Biome(
        "Desert", (183, 151, 91), (207, 176, 113), 0.58,
        (("cactus", 3), ("rock", 3), ("grass", 1), ("flower", 0.25),
         ("deposit_iron", 0.25), ("deposit_copper", 0.16),
         ("deposit_coal", 0.12), ("deposit_crystal", 0.06),
         ),
        ("cacti", "dry scrub", "desert flowers"), ("rabbit", "fox", "lizard"), 34, 0.96,
    ),
    "snow": Biome(
        "Snow", (193, 210, 216), (224, 233, 232), 0.62,
        (("pine", 4), ("bush", 1), ("grass", 1), ("rock", 2),
         ("mushroom_patch", 0.12), ("deposit_iron", 0.32),
         ("deposit_coal", 0.12)),
        ("pine trees", "hardy shrubs", "snow grass"),         ("wolf", "rabbit", "deer", "bear", "fish"), -12,
        0.84,
    ),
    "mountain": Biome(
        "Mountain", (112, 119, 112), (144, 149, 137), 0.57,
        (("pine", 1), ("rock", 4), ("grass", 1), ("deposit_stone", 1.2),
         ("deposit_iron", 0.75), ("deposit_copper", 0.5),
        ("deposit_coal", 0.45), ("deposit_crystal", 0.12)),
        ("alpine grass", "pines", "exposed rock"),
        ("goat", "eagle", "wolf", "fish", "cave_creature"), 4, 0.76,
    ),
    "swamp": Biome(
        "Swamp", (67, 103, 77), (96, 128, 86), 0.70,
        (("willow", 3), ("reed", 3), ("bush", 1.5),
         ("berry_plant", 0.25), ("mushroom_patch", 1.5), ("flower", 1),
        ("deposit_stone", 0.25)),
        ("willows", "reeds", "marsh flowers"),
        (
            "frog", "wild_boar", "heron", "fish", "forest_monster",
            "night_creature",
        ),
        24,
        0.78,
    ),
}
