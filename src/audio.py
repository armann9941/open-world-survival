from __future__ import annotations

from array import array
import math
import random
import weakref

import pygame


class AudioManager:
    """Central audio settings, generated ambience/music, and shared sound levels."""

    def __init__(
        self,
        master: float = 0.8,
        music: float = 0.35,
        effects: float = 0.7,
        muted: bool = False,
    ) -> None:
        self.master = master
        self.music_volume = music
        self.effects_volume = effects
        self.muted = muted
        self._sounds: weakref.WeakKeyDictionary[
            pygame.mixer.Sound, tuple[str, float]
        ] = weakref.WeakKeyDictionary()
        self._music: pygame.mixer.Sound | None = None
        self._music_channel: pygame.mixer.Channel | None = None
        self._ui_sound: pygame.mixer.Sound | None = None
        mixer_format = pygame.mixer.get_init()
        if (
            mixer_format is not None
            and mixer_format[1] == -16
            and mixer_format[2] in (1, 2)
        ):
            rate, channels = mixer_format[0], mixer_format[2]
            self._music = self._make_ambient_music(rate, channels)
            self._ui_sound = self._make_click(rate, channels)
            self.register(self._music, "music")
            self.register(self._ui_sound, "effects", 0.45)
            self._music_channel = self._music.play(loops=-1)
        self.apply()

    def register(
        self,
        sound: pygame.mixer.Sound,
        category: str,
        level: float = 1.0,
    ) -> None:
        if category not in ("music", "effects", "ambience"):
            raise ValueError(f"Unknown audio category: {category}")
        if not math.isfinite(level) or not 0 <= level <= 1:
            raise ValueError("Audio level must be between zero and one")
        self._sounds[sound] = (category, level)
        sound.set_volume(self._volume(category, level))

    def play_ui(self) -> None:
        if self._ui_sound is not None:
            self._ui_sound.play()

    def set_levels(
        self,
        master: float,
        music: float,
        effects: float,
        muted: bool,
    ) -> None:
        values = (master, music, effects)
        if any(not math.isfinite(value) or not 0 <= value <= 1 for value in values):
            raise ValueError("Audio settings must be between zero and one")
        if not isinstance(muted, bool):
            raise ValueError("Mute setting must be boolean")
        self.master, self.music_volume, self.effects_volume = values
        self.muted = muted
        self.apply()

    def apply(self) -> None:
        for sound, (category, level) in list(self._sounds.items()):
            sound.set_volume(self._volume(category, level))
        if self._music_channel is not None:
            self._music_channel.set_volume(1.0)

    def _volume(self, category: str, level: float) -> float:
        if self.muted:
            return 0.0
        category_volume = (
            self.music_volume if category == "music"
            else self.effects_volume
        )
        return max(0.0, min(1.0, self.master * category_volume * level))

    @staticmethod
    def _make_click(
        sample_rate: int, channels: int
    ) -> pygame.mixer.Sound:
        count = round(sample_rate * 0.025)
        samples = array("h")
        for index in range(count):
            envelope = 1.0 - index / count
            value = round(
                math.sin(math.tau * 920 * index / sample_rate)
                * envelope
                * 1800
            )
            for _channel in range(channels):
                samples.append(value)
        return pygame.mixer.Sound(buffer=samples.tobytes())

    @staticmethod
    def _make_ambient_music(
        sample_rate: int, channels: int
    ) -> pygame.mixer.Sound:
        duration = 8.0
        count = round(sample_rate * duration)
        samples = array("h")
        rng = random.Random(901)
        notes = (110.0, 130.81, 146.83, 164.81)
        phases = [rng.uniform(0, math.tau) for _ in notes]
        for index in range(count):
            position = index / count
            # Use periodic envelopes so the loop joins without a hard click.
            slow_wave = 0.5 + 0.5 * math.sin(math.tau * position)
            value = sum(
                math.sin(
                    math.tau * frequency * index / sample_rate + phase
                )
                * (0.32 if tone_index == 0 else 0.12)
                for tone_index, (frequency, phase) in enumerate(
                    zip(notes, phases)
                )
            ) / 4
            sample = round(value * (0.22 + 0.78 * slow_wave) * 950)
            for _channel in range(channels):
                samples.append(sample)
        return pygame.mixer.Sound(buffer=samples.tobytes())
