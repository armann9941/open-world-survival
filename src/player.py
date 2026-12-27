from __future__ import annotations

import math

import pygame

from settings import PLAYER_SIZE, PLAYER_SPEED, PLAYER_SPRINT_SPEED


class Player:
    """Player movement and axis-separated collision resolution."""

    def __init__(self, x: float = 0.0, y: float = 0.0) -> None:
        self.x = x
        self.y = y
        self.health = 100.0
        self.max_health = 100.0
        self.hunger = 100.0
        self.max_hunger = 100.0
        self.thirst = 100.0
        self.max_thirst = 100.0
        self.stamina = 100.0
        self.max_stamina = 100.0
        self.temperature_c = 20.0
        self.dead = False
        self.width, self.height = PLAYER_SIZE
        self.facing = (0, 1)
        self.walk_time = 0.0

    @property
    def rect(self) -> pygame.Rect:
        return pygame.Rect(
            round(self.x - self.width / 2),
            round(self.y - self.height / 2),
            self.width,
            self.height,
        )

    def update(
        self,
        dt: float,
        world: object,
        direction_x: float,
        direction_y: float,
        sprint: bool = False,
        speed_multiplier: float = 1.0,
    ) -> None:
        length = math.hypot(direction_x, direction_y)
        if length:
            direction_x /= length
            direction_y /= length
            self.facing = (round(direction_x), round(direction_y))
            self.walk_time += dt * (1.35 if sprint else 1.0)

        speed = (PLAYER_SPRINT_SPEED if sprint else PLAYER_SPEED) * speed_multiplier
        self._move_axis(world, direction_x * speed * dt, horizontal=True)
        self._move_axis(world, direction_y * speed * dt, horizontal=False)

    def _move_axis(self, world: object, amount: float, horizontal: bool) -> None:
        if amount == 0:
            return

        if horizontal:
            self.x += amount
        else:
            self.y += amount

        for obstacle in world.colliders_near(self.rect):
            if self.rect.colliderect(obstacle):
                if horizontal:
                    if amount > 0:
                        self.x = obstacle.left - self.width / 2
                    else:
                        self.x = obstacle.right + self.width / 2
                elif amount > 0:
                    self.y = obstacle.top - self.height / 2
                else:
                    self.y = obstacle.bottom + self.height / 2
