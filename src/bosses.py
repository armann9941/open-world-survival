from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import pygame

from src.resources import ITEMS
@dataclass(frozen=True)
class BossDefinition:
    boss_id: str
    name: str
    biome: str
    health: float
    speed: float
    detection_range: float
    reward: dict[str, int]
    requirements: tuple[str, ...]
    attacks: dict[str, dict[str, float | str]]
    phases: tuple[tuple[str, ...], ...]
    color: tuple[int, int, int]


@dataclass
class BossActor:
    boss_id: str
    x: float
    y: float
    health: float
    attack_cooldown: float = 2.0
    windup: float = 0.0
    attack_index: int = 0
    phase: int = 0
    pending_attack: str | None = None
    defeated: bool = False
    animation_time: float = 0.0
    defeat_remaining: float = 0.0


@dataclass(frozen=True)
class BossEvent:
    kind: str
    boss_id: str
    message: str
    amount: float = 0.0
    direction: tuple[float, float] = (0.0, 0.0)


@dataclass(frozen=True)
class BossHit:
    damage: float
    defeated: bool
    rewards: dict[str, int]
    name: str


def _load_definitions() -> dict[str, BossDefinition]:
    path = Path(__file__).resolve().parent.parent / "data" / "bosses.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    records = data.get("bosses") if isinstance(data, dict) else None
    if not isinstance(records, list):
        raise ValueError(f"Invalid boss database: {path}")
    definitions: dict[str, BossDefinition] = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError(f"Invalid boss definition in {path}")
        boss_id = record.get("id")
        attacks = record.get("attacks")
        phases = record.get("phases")
        reward = record.get("reward")
        requirements = record.get("requires", [])
        color = record.get("color")
        numeric = (
            record.get("health"), record.get("speed"),
            record.get("detection_range"),
        )
        if (
            not isinstance(boss_id, str)
            or not boss_id
            or boss_id in definitions
            or not isinstance(record.get("name"), str)
            or not isinstance(record.get("biome"), str)
            or any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
                for value in numeric
            )
            or not isinstance(attacks, dict)
            or not isinstance(phases, list)
            or not phases
            or not isinstance(reward, dict)
            or not isinstance(requirements, list)
            or any(not isinstance(value, str) for value in requirements)
            or not isinstance(color, list)
            or len(color) != 3
            or any(
                isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 255
                for value in color
            )
        ):
            raise ValueError(f"Invalid boss statistics: {boss_id}")
        checked_attacks: dict[str, dict[str, float | str]] = {}
        for attack_id, attack in attacks.items():
            if (
                not isinstance(attack_id, str)
                or not isinstance(attack, dict)
                or attack.get("kind") not in ("melee", "shockwave", "charge", "projectile", "summon")
                or any(
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or value < 0
                    for key, value in attack.items()
                    if key != "kind"
                )
                or any(
                    not isinstance(attack.get(key), (int, float))
                    for key in ("damage", "range", "cooldown", "windup")
                )
            ):
                raise ValueError(f"Invalid boss attack: {boss_id}/{attack_id}")
            checked_attacks[attack_id] = {
                key: value for key, value in attack.items()
            }
        checked_phases: list[tuple[str, ...]] = []
        for phase in phases:
            if (
                not isinstance(phase, list)
                or not phase
                or any(not isinstance(value, str) or value not in checked_attacks for value in phase)
            ):
                raise ValueError(f"Invalid boss attack phase: {boss_id}")
            checked_phases.append(tuple(phase))
        for item_id, quantity in reward.items():
            if (
                item_id not in ITEMS
                or isinstance(quantity, bool)
                or not isinstance(quantity, int)
                or quantity < 1
            ):
                raise ValueError(f"Invalid boss reward: {boss_id}")
        definitions[boss_id] = BossDefinition(
            boss_id, record["name"], record["biome"].lower(),
            float(numeric[0]), float(numeric[1]), float(numeric[2]),
            dict(reward), tuple(requirements), checked_attacks,
            tuple(checked_phases), tuple(color),
        )
    if any(
        requirement not in definitions
        for definition in definitions.values()
        for requirement in definition.requirements
    ):
        raise ValueError(f"Boss requirement references an unknown encounter: {path}")
    return definitions


BOSSES = _load_definitions()


class BossSystem:
    """Biome-discovered boss encounters with telegraphed attacks and saved rewards."""

    def __init__(
        self,
        world: object,
        saved: dict[str, object] | None = None,
        seed: int = 0,
    ) -> None:
        self.world = world
        self._buildings: object | None = None
        self.seed = seed
        self.actors: dict[str, BossActor] = {}
        self.spawned: set[str] = set()
        self.defeated: set[str] = set()
        self.reward_claimed: set[str] = set()
        self._spawn_scan_remaining = 0.0
        self._load_state(saved or {})

    def update(
        self,
        dt: float,
        player: object,
        buildings: object,
        wildlife: object,
    ) -> list[BossEvent]:
        events: list[BossEvent] = []
        self._buildings = buildings
        self._spawn_scan_remaining = max(0.0, self._spawn_scan_remaining - max(0.0, dt))
        biome = self.world.biome_at(player.x, player.y).name.lower()
        for boss_id, definition in BOSSES.items():
            if boss_id in self.spawned or boss_id in self.defeated:
                continue
            if not all(requirement in self.defeated for requirement in definition.requirements):
                continue
            if definition.biome != biome:
                continue
            if math.hypot(player.x, player.y) < 1100 or self._spawn_scan_remaining > 0:
                continue
            position = None
            if boss_id == "cave_beast":
                position = self._nearby_cave(player.x, player.y)
                if position is None:
                    self._spawn_scan_remaining = 1.0
                    continue
            else:
                position = self._find_spawn(
                    player.x, player.y, definition, buildings, boss_id
                )
            if position is None:
                self._spawn_scan_remaining = 1.0
                continue
            self.spawned.add(boss_id)
            self.actors[boss_id] = BossActor(
                boss_id, position[0], position[1], definition.health
            )
            events.append(
                BossEvent("spawn", boss_id, f"{definition.name} approaches")
            )
            self._spawn_scan_remaining = 1.0

        if bool(player.dead):
            return events
        for actor in self.actors.values():
            if actor.defeated:
                actor.defeat_remaining = max(0.0, actor.defeat_remaining - max(0.0, dt))
                continue
            definition = BOSSES[actor.boss_id]
            distance = math.hypot(player.x - actor.x, player.y - actor.y)
            actor.animation_time += max(0.0, dt)
            actor.attack_cooldown = max(0.0, actor.attack_cooldown - max(0.0, dt))
            if actor.windup > 0:
                actor.windup = max(0.0, actor.windup - max(0.0, dt))
                if actor.windup == 0 and actor.pending_attack is not None:
                    events.extend(
                        self._perform_attack(actor, definition, player, wildlife)
                    )
                continue
            if distance > definition.detection_range:
                continue
            self._move_toward(actor, player, dt, buildings)
            if actor.attack_cooldown > 0:
                continue
            attack_name = self._next_attack(actor, definition)
            attack = definition.attacks[attack_name]
            attack_range = float(attack.get("range", 0))
            if distance <= max(attack_range + 90, 120):
                actor.pending_attack = attack_name
                actor.windup = float(attack["windup"])
        return events

    def damage(self, boss_id: str, amount: float) -> BossHit:
        if (
            isinstance(amount, bool)
            or not isinstance(amount, (int, float))
            or not math.isfinite(amount)
            or amount <= 0
        ):
            raise ValueError("Boss damage must be finite and positive")
        if not isinstance(boss_id, str) or boss_id not in BOSSES:
            raise ValueError(f"Unknown boss: {boss_id}")
        actor = self.actors.get(boss_id)
        if actor is None or actor.defeated:
            return BossHit(0.0, False, {}, BOSSES[boss_id].name)
        applied = min(actor.health, amount)
        actor.health -= applied
        definition = BOSSES[boss_id]
        actor.phase = self._phase_for(actor.health, definition.health, len(definition.phases))
        if actor.health > 0:
            return BossHit(applied, False, {}, definition.name)
        actor.health = 0.0
        actor.defeated = True
        actor.defeat_remaining = 1.1
        self.defeated.add(boss_id)
        rewards: dict[str, int] = {}
        if boss_id not in self.reward_claimed:
            rewards = definition.reward.copy()
            self.reward_claimed.add(boss_id)
        return BossHit(applied, True, rewards, definition.name)

    def knockback(
        self, boss_id: str, direction: tuple[float, float], distance: float
    ) -> None:
        if (
            not isinstance(boss_id, str)
            or boss_id not in BOSSES
            or not all(
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                for value in (*direction, distance)
            )
            or distance < 0
        ):
            raise ValueError("Invalid boss knockback")
        actor = self.actors.get(boss_id)
        if actor is None or actor.defeated or distance == 0:
            return
        length = math.hypot(*direction)
        if length == 0:
            return
        dx, dy = direction[0] / length * distance, direction[1] / length * distance
        rect = pygame.Rect(round(actor.x - 18), round(actor.y - 16), 36, 32)
        actor.x += dx
        rect.centerx = round(actor.x)
        colliders = (
            self._buildings.colliders_near(rect)
            if self._buildings is not None
            else self.world.colliders_near(rect)
        )
        if any(rect.colliderect(item) for item in colliders):
            actor.x -= dx
        actor.y += dy
        rect.centery = round(actor.y)
        colliders = (
            self._buildings.colliders_near(rect)
            if self._buildings is not None
            else self.world.colliders_near(rect)
        )
        if any(rect.colliderect(item) for item in colliders):
            actor.y -= dy

    def export_state(self) -> dict[str, object]:
        return {
            "spawned": sorted(self.spawned),
            "defeated": sorted(self.defeated),
            "reward_claimed": sorted(self.reward_claimed),
            "actors": [
                {
                    "id": actor.boss_id,
                    "x": actor.x,
                    "y": actor.y,
                    "health": actor.health,
                    "attack_cooldown": actor.attack_cooldown,
                    "windup": actor.windup,
                    "attack_index": actor.attack_index,
                    "phase": actor.phase,
                    "pending_attack": actor.pending_attack,
                    "animation_time": actor.animation_time,
                    "defeat_remaining": actor.defeat_remaining,
                    "defeated": actor.defeated,
                }
                for actor in sorted(self.actors.values(), key=lambda item: item.boss_id)
            ],
        }

    def draw(self, surface: pygame.Surface, camera: object, font: pygame.font.Font) -> None:
        view = camera.view_rect.inflate(100, 100)
        for actor in self.actors.values():
            if (
                (actor.defeated and actor.defeat_remaining <= 0)
                or not view.collidepoint(round(actor.x), round(actor.y))
            ):
                continue
            definition = BOSSES[actor.boss_id]
            sx, sy = camera.world_to_screen(actor.x, actor.y)
            pulse = 2 if actor.windup > 0 and int(actor.animation_time * 12) % 2 else 0
            size = max(8, round(44 * actor.defeat_remaining / 1.1)) if actor.defeated else 44
            pygame.draw.ellipse(surface, (35, 42, 35), (sx - 28, sy + 13, 56, 12))
            pygame.draw.rect(
                surface,
                definition.color,
                (sx - size // 2 - pulse, sy - size * 2 // 3 - pulse, size + pulse * 2, size + pulse * 2),
            )
            pygame.draw.rect(surface, (61, 48, 43), (sx - 23, sy - 30, 46, 15))
            pygame.draw.circle(surface, (240, 103, 84), (sx - 10, sy - 19), 3)
            pygame.draw.circle(surface, (240, 103, 84), (sx + 10, sy - 19), 3)
            if actor.defeated:
                continue
            bar = pygame.Rect(sx - 31, sy - 44, 62, 6)
            pygame.draw.rect(surface, (39, 38, 35), bar)
            pygame.draw.rect(
                surface, (184, 69, 70),
                (bar.x, bar.y, round(bar.width * actor.health / definition.health), bar.height),
            )
            if actor.windup > 0:
                pygame.draw.circle(surface, (245, 182, 101), (sx, sy), 38, 1)
        active = next(
            (
                actor for actor in self.actors.values()
                if not actor.defeated
                and math.hypot(
                    actor.x - camera.view_rect.centerx,
                    actor.y - camera.view_rect.centery,
                ) < 1100
            ),
            None,
        )
        if active is not None:
            definition = BOSSES[active.boss_id]
            label = font.render(
                f"{definition.name}  {math.ceil(active.health)}/{int(definition.health)}",
                True, (245, 196, 160),
            )
            surface.blit(label, (surface.get_width() // 2 - label.get_width() // 2, 100))

    def _load_state(self, saved: dict[str, object]) -> None:
        if not isinstance(saved, dict):
            raise ValueError("Invalid saved boss progression")
        spawned = saved.get("spawned", [])
        defeated = saved.get("defeated", [])
        claimed = saved.get("reward_claimed", [])
        actors = saved.get("actors", [])
        if (
            not all(isinstance(values, list) for values in (spawned, defeated, claimed, actors))
            or any(
                not isinstance(value, str) or value not in BOSSES
                for values in (spawned, defeated, claimed)
                for value in values
            )
            or len(set(spawned)) != len(spawned)
            or len(set(defeated)) != len(defeated)
            or len(set(claimed)) != len(claimed)
            or not set(defeated).issubset(spawned)
            or not set(claimed).issubset(defeated)
            or len(actors) > len(BOSSES)
        ):
            raise ValueError("Invalid saved boss progression")
        self.spawned, self.defeated, self.reward_claimed = (
            set(spawned), set(defeated), set(claimed)
        )
        for saved_actor in actors:
            if not isinstance(saved_actor, dict):
                raise ValueError("Invalid saved boss actor")
            boss_id = saved_actor.get("id")
            if (
                not isinstance(boss_id, str)
                or boss_id not in BOSSES
                or boss_id in self.actors
                or boss_id not in self.spawned
            ):
                raise ValueError(f"Invalid saved boss actor: {boss_id}")
            definition = BOSSES[boss_id]
            x, y, health = (
                saved_actor.get("x"), saved_actor.get("y"), saved_actor.get("health")
            )
            cooldown, windup = (
                saved_actor.get("attack_cooldown"), saved_actor.get("windup")
            )
            attack_index, phase = (
                saved_actor.get("attack_index"), saved_actor.get("phase")
            )
            pending = saved_actor.get("pending_attack")
            animation = saved_actor.get("animation_time")
            defeat_remaining = saved_actor.get("defeat_remaining", 0)
            defeated_actor = saved_actor.get("defeated")
            if (
                any(
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    for value in (
                        x, y, health, cooldown, windup, animation, defeat_remaining
                    )
                )
                or not 0 <= health <= definition.health
                or cooldown < 0
                or not 0 <= windup <= 10
                or animation < 0
                or not 0 <= defeat_remaining <= 1.1
                or isinstance(attack_index, bool)
                or not isinstance(attack_index, int)
                or attack_index < 0
                or isinstance(phase, bool)
                or not isinstance(phase, int)
                or not 0 <= phase < len(definition.phases)
                or (
                    pending is not None
                    and (
                        not isinstance(pending, str)
                        or pending not in definition.attacks
                    )
                )
                or not isinstance(defeated_actor, bool)
                or defeated_actor != (boss_id in self.defeated)
                or (defeated_actor and health != 0)
                or (not defeated_actor and health <= 0)
            ):
                raise ValueError(f"Invalid saved boss actor: {boss_id}")
            self.actors[boss_id] = BossActor(
                boss_id, float(x), float(y), float(health),
                float(cooldown), float(windup), attack_index, phase,
                pending, defeated_actor, float(animation), float(defeat_remaining),
            )
        if self.defeated - self.actors.keys() or self.spawned != self.actors.keys():
            raise ValueError("Defeated boss state is missing its actor")

    def _nearby_cave(self, x: float, y: float) -> tuple[float, float] | None:
        radius = 560
        chunks = self.world.chunks_in(
            pygame.Rect(round(x - radius), round(y - radius), radius * 2, radius * 2)
        )
        candidates = [
            (math.hypot(prop.x - x, prop.y - y), prop.x, prop.y)
            for chunk in chunks
            for prop in chunk.props
            if prop.kind == "cave_entrance"
            and math.hypot(prop.x - x, prop.y - y) <= radius
        ]
        if not candidates:
            return None
        _distance, cave_x, cave_y = min(candidates)
        return float(cave_x), float(cave_y)

    def _find_spawn(
        self,
        x: float,
        y: float,
        definition: BossDefinition,
        buildings: object,
        boss_id: str,
    ) -> tuple[float, float] | None:
        offset = ((self.seed ^ sum((index + 1) * ord(char) for index, char in enumerate(boss_id))) % 628) / 100
        for index in range(24):
            angle = offset + index * math.tau / 24
            radius = 210 + (index % 3) * 38
            px, py = x + math.cos(angle) * radius, y + math.sin(angle) * radius
            if self.world.biome_at(px, py).name.lower() != definition.biome:
                continue
            if self.world.terrain_at(px, py) == "water":
                continue
            rect = pygame.Rect(round(px - 24), round(py - 20), 48, 40)
            if any(rect.colliderect(item) for item in self.world.colliders_near(rect)):
                continue
            if any(rect.colliderect(item) for item in buildings.colliders_near(rect)):
                continue
            return px, py
        return None

    @staticmethod
    def _phase_for(health: float, maximum: float, count: int) -> int:
        ratio = health / maximum
        return min(count - 1, max(0, int((1.0 - ratio) * count)))

    @staticmethod
    def _next_attack(actor: BossActor, definition: BossDefinition) -> str:
        actor.phase = BossSystem._phase_for(
            actor.health, definition.health, len(definition.phases)
        )
        choices = definition.phases[actor.phase]
        attack = choices[actor.attack_index % len(choices)]
        actor.attack_index += 1
        return attack

    def _perform_attack(
        self,
        actor: BossActor,
        definition: BossDefinition,
        player: object,
        wildlife: object,
    ) -> list[BossEvent]:
        attack_name = actor.pending_attack
        actor.pending_attack = None
        if attack_name is None:
            return []
        attack = definition.attacks[attack_name]
        actor.attack_cooldown = float(attack["cooldown"])
        dx, dy = player.x - actor.x, player.y - actor.y
        distance = max(1.0, math.hypot(dx, dy))
        direction = (dx / distance, dy / distance)
        kind = str(attack["kind"])
        damage = float(attack["damage"])
        if kind == "projectile":
            return [
                BossEvent(
                    "projectile", actor.boss_id, f"{definition.name} casts a bolt",
                    damage, direction,
                )
            ]
        if kind == "charge":
            actor.x += direction[0] * 105
            actor.y += direction[1] * 105
            dx, dy = player.x - actor.x, player.y - actor.y
            distance = math.hypot(dx, dy)
        if kind == "summon":
            wildlife.spawn_boss_adds(
                actor.boss_id, actor.x, actor.y,
                "forest_monster" if actor.boss_id == "forest_guardian" else "cave_creature",
                2, actor.attack_index,
            )
            return []
        radius = float(attack.get("range", 0))
        if distance <= radius:
            return [
                BossEvent(
                    "player_damage", actor.boss_id,
                    f"{definition.name} {attack_name.replace('_', ' ')}",
                    damage, direction,
                )
            ]
        return []

    @staticmethod
    def _move_toward(actor: BossActor, player: object, dt: float, buildings: object) -> None:
        dx, dy = player.x - actor.x, player.y - actor.y
        distance = math.hypot(dx, dy)
        if distance < 1:
            return
        step = min(distance - 45, BOSSES[actor.boss_id].speed * max(0.0, dt))
        if step <= 0:
            return
        vx, vy = dx / distance * step, dy / distance * step
        rect = pygame.Rect(round(actor.x - 18), round(actor.y - 16), 36, 32)
        actor.x += vx
        rect.centerx = round(actor.x)
        if any(rect.colliderect(obstacle) for obstacle in buildings.colliders_near(rect)):
            actor.x -= vx
        actor.y += vy
        rect.centery = round(actor.y)
        if any(rect.colliderect(obstacle) for obstacle in buildings.colliders_near(rect)):
            actor.y -= vy
