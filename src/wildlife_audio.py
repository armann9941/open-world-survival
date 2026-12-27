from __future__ import annotations

from array import array
import math
import random

import pygame

from src.wildlife import WILDLIFE_SETTINGS, WildlifeSystem


class WildlifeAudio:
    """Plays lightweight synthesized calls for nearby wildlife."""

    _PROFILES = {
        "bird": (1150, 2100, 0.18, 1),
        "eagle": (820, 1450, 0.24, 1),
        "heron": (700, 520, 0.28, 1),
        "wolf": (430, 245, 0.72, 3),
        "fox": (590, 410, 0.36, 2),
        "bear": (210, 145, 0.52, 4),
        "wild_boar": (285, 170, 0.38, 3),
        "forest_monster": (190, 110, 0.62, 4),
        "cave_creature": (155, 95, 0.68, 4),
        "night_creature": (245, 140, 0.58, 3),
        "frog": (440, 680, 0.16, 2),
        "deer": (560, 790, 0.25, 2),
        "rabbit": (920, 760, 0.12, 1),
        "goat": (480, 650, 0.2, 2),
        "lizard": (1050, 1220, 0.1, 1),
    }

    def __init__(self, audio_manager: object | None = None) -> None:
        mixer_format = pygame.mixer.get_init()
        self._enabled = (
            mixer_format is not None
            and mixer_format[1] == -16
            and mixer_format[2] in (1, 2)
        )
        self._sounds: dict[str, pygame.mixer.Sound] = {}
        self._remaining = 2.0
        self._call_index = 0
        if self._enabled and mixer_format is not None:
            self._sounds = {
                species: self._make_call(
                    *profile, mixer_format[0], mixer_format[2]
                )
                for species, profile in self._PROFILES.items()
            }
            if audio_manager is not None:
                for sound in self._sounds.values():
                    audio_manager.register(sound, "ambience", 0.6)

    @staticmethod
    def _make_call(
        start_hz: int,
        end_hz: int,
        duration: float,
        harmonics: int,
        sample_rate: int,
        channels: int,
    ) -> pygame.mixer.Sound:
        samples = array("h")
        count = round(sample_rate * duration)
        for index in range(count):
            progress = index / count
            time_seconds = progress * duration
            phase = math.tau * (
                start_hz * time_seconds
                + (end_hz - start_hz) * time_seconds * progress / 2
            )
            envelope = min(1.0, progress * 18, (1.0 - progress) * 7)
            tone = sum(
                math.sin(phase * harmonic) / harmonic
                for harmonic in range(1, harmonics + 1)
            ) / harmonics
            sample = max(-32767, min(32767, round(tone * envelope * 11000)))
            for _channel in range(channels):
                samples.append(sample)
        return pygame.mixer.Sound(buffer=samples.tobytes())

    def update(
        self,
        wildlife: WildlifeSystem,
        x: float,
        y: float,
        dt: float,
    ) -> None:
        if not self._enabled or not self._sounds:
            return
        self._remaining -= max(0.0, dt)
        if self._remaining > 0:
            return
        candidates = [
            creature
            for creature in wildlife.nearby_for_audio(x, y)
            if creature.state not in ("dead", "sleeping")
            and creature.species in self._sounds
        ]
        rng = random.Random(wildlife.seed ^ self._call_index)
        self._call_index += 1
        self._remaining = rng.uniform(4.5, 8.5)
        if not candidates:
            return
        creature = rng.choice(candidates)
        distance = math.hypot(creature.x - x, creature.y - y)
        radius = float(WILDLIFE_SETTINGS["active_radius"])
        channel = self._sounds[creature.species].play()
        if channel is not None:
            channel.set_volume(max(0.08, 1.0 - distance / radius))
