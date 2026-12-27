from __future__ import annotations

from array import array
import math

import pygame


class CombatAudio:
    """Small synthesized combat cues; disabled when no compatible mixer is available."""

    _TONES = {
        "swing": (290, 170, 0.10),
        "hit": (170, 82, 0.15),
        "block": (620, 380, 0.12),
        "dodge": (440, 760, 0.11),
        "boss": (110, 68, 0.42),
    }

    def __init__(self, audio_manager: object | None = None) -> None:
        mixer_format = pygame.mixer.get_init()
        self._sounds: dict[str, pygame.mixer.Sound] = {}
        if (
            mixer_format is not None
            and mixer_format[1] == -16
            and mixer_format[2] in (1, 2)
        ):
            self._sounds = {
                name: self._make_sound(start, end, duration, mixer_format[0], mixer_format[2])
                for name, (start, end, duration) in self._TONES.items()
            }
            if audio_manager is not None:
                for sound in self._sounds.values():
                    audio_manager.register(sound, "effects")

    @staticmethod
    def _make_sound(
        start_hz: int,
        end_hz: int,
        duration: float,
        sample_rate: int,
        channels: int,
    ) -> pygame.mixer.Sound:
        samples = array("h")
        count = round(sample_rate * duration)
        for index in range(count):
            progress = index / count
            elapsed = progress * duration
            phase = math.tau * (
                start_hz * elapsed
                + (end_hz - start_hz) * elapsed * progress / 2
            )
            envelope = min(1.0, progress * 16, (1.0 - progress) * 8)
            sample = round(math.sin(phase) * envelope * 9000)
            for _channel in range(channels):
                samples.append(sample)
        return pygame.mixer.Sound(buffer=samples.tobytes())

    def play(self, name: str) -> None:
        sound = self._sounds.get(name)
        if sound is not None:
            sound.play()
