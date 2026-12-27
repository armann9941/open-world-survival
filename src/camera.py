from __future__ import annotations

from pygame import Rect


class Camera:
    """A world-space camera that keeps the player at the screen center."""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.x = 0.0
        self.y = 0.0

    def follow(self, target_x: float, target_y: float) -> None:
        self.x = target_x - self.width / 2
        self.y = target_y - self.height / 2

    def world_to_screen(self, x: float, y: float) -> tuple[int, int]:
        return round(x - self.x), round(y - self.y)

    @property
    def view_rect(self) -> Rect:
        return Rect(round(self.x), round(self.y), self.width, self.height)
