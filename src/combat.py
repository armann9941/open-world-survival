from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from pathlib import Path

import pygame

from src.equipment import EquipmentSystem
from src.inventory import Inventory
from src.resources import ITEMS, TOOLS
from src.tools import ToolBelt


@dataclass(frozen=True)
class WeaponDefinition:
    item_id: str
    category: str
    damage: float
    attack_speed: float
    attack_range: float
    durability: int
    stamina_cost: float
    heavy_multiplier: float
    charged_multiplier: float
    critical_chance: float
    critical_multiplier: float
    projectile_speed: float
    projectile_lifetime: float
    ammunition: str | None


@dataclass(frozen=True)
class ArmorDefinition:
    item_id: str
    durability: int
    damage_reduction: float


@dataclass
class Projectile:
    x: float
    y: float
    velocity_x: float
    velocity_y: float
    damage: float
    remaining: float
    owner: str
    source: str
    color: tuple[int, int, int]
    critical: bool = False


@dataclass(frozen=True)
class CombatResult:
    message: str
    damage: float = 0.0
    target_id: str | None = None
    critical: bool = False
    projectile: bool = False
    boss_defeated: bool = False


def _load_definitions() -> tuple[dict[str, WeaponDefinition], dict[str, ArmorDefinition]]:
    path = Path(__file__).resolve().parent.parent / "data" / "weapons.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("weapons"), list):
        raise ValueError(f"Invalid weapon database: {path}")
    weapons: dict[str, WeaponDefinition] = {}
    for record in data["weapons"]:
        if not isinstance(record, dict):
            raise ValueError(f"Invalid weapon record in {path}")
        item_id = record.get("item_id")
        category = record.get("category")
        if (
            not isinstance(item_id, str)
            or item_id not in ITEMS
            or item_id in weapons
            or category not in ("melee", "ranged")
            or not isinstance(record.get("ammunition"), (str, type(None)))
        ):
            raise ValueError(f"Invalid weapon definition: {item_id}")
        if record["ammunition"] is not None and record["ammunition"] not in ITEMS:
            raise ValueError(f"Unknown weapon ammunition: {item_id}")
        values = {
            key: record.get(key)
            for key in (
                "damage",
                "attack_speed",
                "attack_range",
                "durability",
                "stamina_cost",
                "heavy_multiplier",
                "charged_multiplier",
                "critical_chance",
                "critical_multiplier",
                "projectile_speed",
                "projectile_lifetime",
            )
        }
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in values.values()
        ):
            raise ValueError(f"Invalid weapon statistics: {item_id}")
        if (
            values["damage"] <= 0
            or values["attack_speed"] <= 0
            or values["attack_range"] <= 0
            or isinstance(values["durability"], bool)
            or not isinstance(values["durability"], int)
            or values["durability"] <= 0
            or values["stamina_cost"] < 0
            or values["heavy_multiplier"] < 1
            or values["charged_multiplier"] < values["heavy_multiplier"]
            or not 0 <= values["critical_chance"] <= 1
            or values["critical_multiplier"] < 1
            or values["projectile_speed"] < 0
            or values["projectile_lifetime"] < 0
            or (category == "ranged") != (values["projectile_speed"] > 0)
        ):
            raise ValueError(f"Inconsistent weapon statistics: {item_id}")
        weapons[item_id] = WeaponDefinition(
            item_id, category,
            float(values["damage"]), float(values["attack_speed"]),
            float(values["attack_range"]), int(values["durability"]),
            float(values["stamina_cost"]), float(values["heavy_multiplier"]),
            float(values["charged_multiplier"]), float(values["critical_chance"]),
            float(values["critical_multiplier"]), float(values["projectile_speed"]),
            float(values["projectile_lifetime"]), record["ammunition"],
        )

    armor_records = data.get("armor")
    if not isinstance(armor_records, list):
        raise ValueError(f"Invalid armor database: {path}")
    armor: dict[str, ArmorDefinition] = {}
    for record in armor_records:
        if not isinstance(record, dict):
            raise ValueError(f"Invalid armor record in {path}")
        item_id = record.get("item_id")
        durability = record.get("durability")
        reduction = record.get("damage_reduction")
        if (
            not isinstance(item_id, str)
            or item_id not in ITEMS
            or item_id in armor
            or ITEMS[item_id].equipment_slot not in ("head", "body")
            or isinstance(durability, bool)
            or not isinstance(durability, int)
            or durability <= 0
            or isinstance(reduction, bool)
            or not isinstance(reduction, (int, float))
            or not math.isfinite(reduction)
            or not 0 <= reduction < 0.7
        ):
            raise ValueError(f"Invalid armor definition: {item_id}")
        armor[item_id] = ArmorDefinition(item_id, durability, float(reduction))
    return weapons, armor


WEAPONS, ARMOR = _load_definitions()
UNARMED_DAMAGE = 8.0
UNARMED_RANGE = 42.0
UNARMED_COOLDOWN = 0.62
DODGE_COST = 22.0
DODGE_SECONDS = 0.38
INVINCIBILITY_SECONDS = 0.46
BLOCK_DAMAGE_MULTIPLIER = 0.32


class CombatSystem:
    """Combat actions and projectiles layered over existing actor and survival systems."""

    def __init__(
        self,
        equipment: EquipmentSystem,
        inventory: Inventory,
        tools: ToolBelt,
        player: object,
        saved: dict[str, object] | None = None,
        seed: int = 0,
    ) -> None:
        self.equipment = equipment
        self.inventory = inventory
        self.tools = tools
        self.weapon_durability = {
            item_id: definition.durability
            for item_id, definition in WEAPONS.items()
            if item_id not in TOOLS
        }
        self.armor_durability = {
            item_id: definition.durability for item_id, definition in ARMOR.items()
        }
        self.cooldown = 0.0
        self.combo_remaining = 0.0
        self.combo_count = 0
        self.dodge_remaining = 0.0
        self.invincibility_remaining = 0.0
        self.dodge_direction = (0.0, 0.0)
        self.blocking = False
        self.attack_count = 0
        self.projectiles: list[Projectile] = []
        self.pending_rewards: list[tuple[str, dict[str, int]]] = []
        self.damage_numbers: list[tuple[float, float, float, bool]] = []
        self.hit_effects: list[list[float | bool]] = []
        self._seed = seed
        self._player = player
        self._rng = random.Random(seed)
        self._load_state(saved or {})

    @property
    def weapon_id(self) -> str | None:
        item_id = self.equipment.slots["main_hand"]
        return item_id if item_id in WEAPONS else None

    @property
    def weapon(self) -> WeaponDefinition | None:
        item_id = self.weapon_id
        return WEAPONS.get(item_id) if item_id is not None else None

    @property
    def weapon_remaining(self) -> int | None:
        item_id = self.weapon_id
        if item_id is None:
            return None
        return (
            self.tools.durability[item_id]
            if item_id in TOOLS
            else self.weapon_durability[item_id]
        )

    def cycle_weapon(self) -> str:
        choices = [
            index for index, stack in enumerate(self.inventory.slots)
            if stack is not None and stack.item_id in WEAPONS
        ]
        if not choices:
            return "No weapons in inventory"
        current = self.equipment.slots["main_hand"]
        target_slot = next(
            (
                index for index in choices
                if self.inventory.slots[index] is not None
                and self.inventory.slots[index].item_id != current
            ),
            choices[0],
        )
        _success, message = self.equipment.equip(self.inventory, target_slot)
        return message

    def attack(
        self,
        x: float,
        y: float,
        facing: tuple[float, float],
        wildlife: object,
        bosses: object,
        mode: str = "light",
    ) -> CombatResult:
        if mode not in ("light", "heavy", "charged"):
            raise ValueError("Unknown attack mode")
        if self._player.dead:
            return CombatResult("You cannot attack while incapacitated")
        if self.dodge_remaining > 0 or self.blocking:
            return CombatResult("Finish your defensive action first")
        if self.cooldown > 0:
            return CombatResult("You need a moment before attacking again")
        fx, fy = facing
        length = math.hypot(fx, fy)
        if not all(math.isfinite(value) for value in (x, y, fx, fy)) or length == 0:
            raise ValueError("Combat position and facing must be finite and nonzero")
        fx, fy = fx / length, fy / length

        weapon = self.weapon
        weapon_id = self.weapon_id
        remaining = self.weapon_remaining
        if weapon is not None and remaining == 0:
            weapon = None
            weapon_id = None
        if (
            weapon is not None
            and weapon.category == "ranged"
            and (
                weapon.ammunition is None
                or self.inventory.items.get(weapon.ammunition, 0) < 1
            )
        ):
            return CombatResult("No ammunition")
        cost = 0.0 if weapon is None else weapon.stamina_cost
        multiplier = 1.0
        if mode == "heavy":
            cost *= 1.55
            multiplier = 1.45 if weapon is None else weapon.heavy_multiplier
        elif mode == "charged":
            cost *= 2.0
            multiplier = 1.8 if weapon is None else weapon.charged_multiplier
        if self._stamina() < cost:
            return CombatResult("Too exhausted to attack")
        self._spend_stamina(cost)
        self.attack_count += 1
        self.combo_count = self.combo_count + 1 if self.combo_remaining > 0 else 1
        combo_multiplier = 1.0 + min(2, self.combo_count - 1) * 0.08
        self.combo_remaining = 1.1

        if weapon is not None and weapon.category == "ranged":
            assert weapon.ammunition is not None
            self.inventory.remove(weapon.ammunition, 1)
            damage, critical = self._damage(
                weapon.damage, multiplier * combo_multiplier, weapon
            )
            self.projectiles.append(
                Projectile(
                    x + fx * 18, y + fy * 18,
                    fx * weapon.projectile_speed, fy * weapon.projectile_speed,
                    damage, weapon.projectile_lifetime, "player", weapon.item_id,
                    (237, 211, 143), critical,
                )
            )
            self._wear_weapon(weapon_id)
            self.cooldown = 1.0 / weapon.attack_speed
            return CombatResult(
                "Fired arrow",
                0.0, None, critical, True,
            )

        reach = UNARMED_RANGE if weapon is None else weapon.attack_range
        base_damage = UNARMED_DAMAGE if weapon is None else weapon.damage
        if weapon is None:
            cooldown = UNARMED_COOLDOWN
        else:
            cooldown = 1.0 / weapon.attack_speed
        self.cooldown = cooldown * (1.28 if mode == "charged" else 1.0)
        targets: list[tuple[float, str, object]] = []
        for creature in wildlife.creatures.values():
            if creature.state == "dead":
                continue
            target_id, tx, ty = creature.instance_id, creature.x, creature.y
            distance = math.hypot(tx - x, ty - y)
            if self._in_arc(x, y, fx, fy, tx, ty, reach) and wildlife._has_line_of_sight(x, y, tx, ty):
                targets.append((distance, target_id, creature))
        for boss in bosses.actors.values():
            if boss.defeated:
                continue
            distance = math.hypot(boss.x - x, boss.y - y)
            if self._in_arc(x, y, fx, fy, boss.x, boss.y, reach):
                targets.append((distance, boss.boss_id, boss))
        if not targets:
            self._wear_weapon(weapon_id)
            return CombatResult("Attack missed")

        targets.sort(key=lambda entry: entry[0])
        max_targets = 3 if mode != "light" else 1
        total_damage = 0.0
        hit_ids: list[str] = []
        had_critical = False
        boss_defeated = False
        for _distance, target_id, target in targets[:max_targets]:
            damage, critical = self._damage(
                base_damage, multiplier * combo_multiplier, weapon
            )
            had_critical = had_critical or critical
            target_dx, target_dy = target.x - x, target.y - y
            target_distance = max(1.0, math.hypot(target_dx, target_dy))
            push = 8.0 if mode == "light" else 18.0 if mode == "heavy" else 30.0
            if target_id in bosses.actors:
                hit = bosses.damage(target_id, damage)
                applied = hit.damage
                if applied > 0:
                    bosses.knockback(
                        target_id,
                        (target_dx / target_distance, target_dy / target_distance),
                        push,
                    )
                boss_defeated = boss_defeated or hit.defeated
                if hit.defeated and hit.rewards:
                    self.pending_rewards.append((target_id, hit.rewards))
            else:
                hit = wildlife.strike(
                    x, y, (fx, fy), damage, reach,
                    target_id=target_id, use_cooldown=False,
                    knockback=push,
                )
                applied = hit.damage
            if applied > 0:
                hit_ids.append(target_id)
                total_damage += applied
                self._record_hit(target.x, target.y, applied, critical)
        self._wear_weapon(weapon_id)
        if not hit_ids:
            return CombatResult("Attack missed")
        return CombatResult(
            "Critical hit" if had_critical else "Hit",
            total_damage, hit_ids[0], had_critical,
            boss_defeated=boss_defeated,
        )

    def start_dodge(self, facing: tuple[float, float]) -> bool:
        if (
            self._player.dead
            or self.dodge_remaining > 0
            or self._stamina() < DODGE_COST
        ):
            return False
        length = math.hypot(*facing)
        if length == 0:
            return False
        self._spend_stamina(DODGE_COST)
        self.dodge_direction = (facing[0] / length, facing[1] / length)
        self.dodge_remaining = DODGE_SECONDS
        self.invincibility_remaining = INVINCIBILITY_SECONDS
        self.blocking = False
        return True

    def take_dodge_step(self, dt: float) -> tuple[float, float]:
        elapsed = min(max(0.0, dt), self.dodge_remaining)
        if elapsed <= 0:
            return 0.0, 0.0
        self.dodge_remaining = max(0.0, self.dodge_remaining - elapsed)
        speed = 470.0
        return (
            self.dodge_direction[0] * speed * elapsed,
            self.dodge_direction[1] * speed * elapsed,
        )

    def tick(self, dt: float, blocking: bool = False) -> None:
        elapsed = max(0.0, dt)
        self.cooldown = max(0.0, self.cooldown - elapsed)
        self.combo_remaining = max(0.0, self.combo_remaining - elapsed)
        if self.combo_remaining == 0:
            self.combo_count = 0
        self.invincibility_remaining = max(0.0, self.invincibility_remaining - elapsed)
        for effect in self.hit_effects:
            effect[2] = max(0.0, float(effect[2]) - elapsed)
        self.hit_effects = [
            effect for effect in self.hit_effects if float(effect[2]) > 0
        ]
        self.blocking = bool(blocking and self.dodge_remaining <= 0)
        if self.blocking and self._stamina() > 0:
            self._spend_stamina(min(self._stamina(), 28.0 * elapsed))

    def mitigate_damage(self, amount: float, source: str = "enemy") -> float:
        if (
            isinstance(amount, bool)
            or not isinstance(amount, (int, float))
            or not math.isfinite(amount)
            or amount < 0
            or not isinstance(source, str)
        ):
            raise ValueError("Combat damage must be finite and nonnegative")
        if amount == 0:
            return 0.0
        if self._player.dead:
            return 0.0
        if source.lower() in ("exposure", "starvation", "dehydration"):
            return amount
        if self.invincibility_remaining > 0:
            return 0.0
        if self.blocking and self._stamina() > 0:
            amount *= BLOCK_DAMAGE_MULTIPLIER
            self._spend_stamina(min(self._stamina(), amount * 0.25))
        reduction = 0.0
        for slot in ("head", "body"):
            item_id = self.equipment.slots[slot]
            armor = ARMOR.get(item_id) if item_id is not None else None
            if armor is None:
                continue
            remaining = self.armor_durability[item_id]
            if remaining > 0:
                reduction += armor.damage_reduction * remaining / armor.durability
                self.armor_durability[item_id] = max(0, remaining - 1)
        return amount * (1.0 - min(0.65, reduction))

    def protection_bonus(self) -> float:
        protection = self.equipment.bonus("protection")
        for slot in ("head", "body"):
            item_id = self.equipment.slots[slot]
            if (
                item_id in ARMOR
                and self.armor_durability[item_id] <= 0
            ):
                protection -= float(ITEMS[item_id].bonuses.get("protection", 0))
        return max(0.0, protection)

    def spawn_projectile(
        self,
        x: float,
        y: float,
        direction: tuple[float, float],
        damage: float,
        owner: str,
        source: str,
        speed: float = 280.0,
        lifetime: float = 2.5,
    ) -> None:
        length = math.hypot(*direction)
        if (
            not all(math.isfinite(value) for value in (x, y, damage, speed, lifetime))
            or length <= 0
            or damage <= 0
            or speed <= 0
            or lifetime <= 0
            or owner not in ("player", "enemy")
        ):
            raise ValueError("Invalid projectile data")
        dx, dy = direction[0] / length, direction[1] / length
        self.projectiles.append(
            Projectile(
                x, y, dx * speed, dy * speed, damage, lifetime,
                owner, source,
                (237, 211, 143) if owner == "player" else (209, 106, 112),
            )
        )

    def update_projectiles(
        self,
        dt: float,
        player: object,
        wildlife: object,
        bosses: object,
        world: object,
        buildings: object,
    ) -> list[tuple[float, str]]:
        events: list[tuple[float, str]] = []
        elapsed = max(0.0, dt)
        kept: list[Projectile] = []
        for projectile in self.projectiles:
            travel = math.hypot(projectile.velocity_x, projectile.velocity_y) * elapsed
            steps = max(1, math.ceil(travel / 12))
            step_dt = elapsed / steps
            collided = False
            for _ in range(steps):
                projectile.x += projectile.velocity_x * step_dt
                projectile.y += projectile.velocity_y * step_dt
                projectile.remaining -= step_dt
                if projectile.owner == "player":
                    targets = [
                        (math.hypot(actor.x - projectile.x, actor.y - projectile.y), actor.instance_id)
                        for actor in wildlife.creatures.values()
                        if actor.state != "dead"
                        and math.hypot(actor.x - projectile.x, actor.y - projectile.y) <= 17
                    ]
                    targets.extend(
                        (math.hypot(actor.x - projectile.x, actor.y - projectile.y), actor.boss_id)
                        for actor in bosses.actors.values()
                        if not actor.defeated
                        and math.hypot(actor.x - projectile.x, actor.y - projectile.y) <= 24
                    )
                    if targets:
                        target_id = min(targets)[1]
                        if target_id in bosses.actors:
                            hit = bosses.damage(target_id, projectile.damage)
                            direction_length = math.hypot(
                                projectile.velocity_x, projectile.velocity_y
                            )
                            bosses.knockback(
                                target_id,
                                (
                                    projectile.velocity_x / direction_length,
                                    projectile.velocity_y / direction_length,
                                ),
                                10.0,
                            )
                            if hit.defeated and hit.rewards:
                                self.pending_rewards.append((target_id, hit.rewards))
                            applied = hit.damage
                            target = bosses.actors[target_id]
                        else:
                            hit = wildlife.strike(
                                projectile.x, projectile.y, (0.0, 1.0),
                                projectile.damage, attack_range=24,
                                target_id=target_id, use_cooldown=False,
                                knockback=10.0,
                            )
                            applied = hit.damage
                            target = wildlife.creatures[target_id]
                        if applied > 0:
                            self._record_hit(
                                target.x, target.y, applied, projectile.critical
                            )
                        collided = True
                elif math.hypot(player.x - projectile.x, player.y - projectile.y) <= 18:
                    events.append((projectile.damage, projectile.source))
                    collided = True
                if collided:
                    break
                collision_rect = pygame.Rect(
                    round(projectile.x - 2), round(projectile.y - 2), 4, 4
                )
                building_obstacles = buildings.colliders_near(collision_rect)
                if any(collision_rect.colliderect(rect) for rect in building_obstacles):
                    collided = True
                    break
                if projectile.remaining <= 0:
                    collided = True
                    break
            if not collided and projectile.remaining > 0:
                kept.append(projectile)
        self.projectiles = kept
        return events

    def take_pending_rewards(self) -> list[tuple[str, dict[str, int]]]:
        rewards = self.pending_rewards
        self.pending_rewards = []
        return rewards

    def draw_projectiles(self, surface: pygame.Surface, camera: object) -> None:
        for projectile in self.projectiles:
            sx, sy = camera.world_to_screen(projectile.x, projectile.y)
            dx, dy = projectile.velocity_x, projectile.velocity_y
            length = max(1.0, math.hypot(dx, dy))
            pygame.draw.line(
                surface, projectile.color, (sx, sy),
                (sx - round(dx / length * 9), sy - round(dy / length * 9)), 3,
            )
        for x, y, remaining, critical in self.hit_effects:
            sx, sy = camera.world_to_screen(float(x), float(y))
            radius = round(7 + (0.25 - float(remaining)) * 30)
            color = (255, 219, 117) if critical else (231, 139, 112)
            pygame.draw.circle(surface, color, (sx, sy), radius, 1)

    def take_damage_numbers(self) -> list[tuple[float, float, float, bool]]:
        numbers = self.damage_numbers
        self.damage_numbers = []
        return numbers

    def export_state(self) -> dict[str, object]:
        return {
            "weapon_durability": self.weapon_durability.copy(),
            "armor_durability": self.armor_durability.copy(),
            "attack_count": self.attack_count,
        }

    def _damage(
        self, base: float, multiplier: float, weapon: WeaponDefinition | None
    ) -> tuple[float, bool]:
        damage = base * multiplier * max(
            1.0, self.equipment.bonus("combat_effectiveness")
        )
        critical = weapon is not None and self._rng.random() < weapon.critical_chance
        if critical and weapon is not None:
            damage *= weapon.critical_multiplier
        return damage, critical

    @staticmethod
    def _in_arc(
        x: float,
        y: float,
        fx: float,
        fy: float,
        tx: float,
        ty: float,
        radius: float,
    ) -> bool:
        dx, dy = tx - x, ty - y
        distance = math.hypot(dx, dy)
        return distance <= radius and (
            distance == 0 or (dx * fx + dy * fy) / distance >= -0.15
        )

    def _wear_weapon(self, item_id: str | None) -> None:
        if item_id is None:
            return
        if item_id in TOOLS:
            self.tools.durability[item_id] = max(0, self.tools.durability[item_id] - 1)
        else:
            self.weapon_durability[item_id] = max(
                0, self.weapon_durability[item_id] - 1
            )

    def _record_hit(
        self, x: float, y: float, damage: float, critical: bool
    ) -> None:
        self.damage_numbers.append((x, y, damage, critical))
        self.hit_effects.append([x, y, 0.25, critical])

    def _stamina(self) -> float:
        return max(0.0, float(self._player.stamina))

    def _spend_stamina(self, amount: float) -> None:
        self._player.stamina = max(0.0, self._player.stamina - amount)

    def _load_state(self, saved: dict[str, object]) -> None:
        if not isinstance(saved, dict):
            raise ValueError("Invalid saved combat state")
        weapon_state = saved.get("weapon_durability", {})
        armor_state = saved.get("armor_durability", {})
        attack_count = saved.get("attack_count", 0)
        if not isinstance(weapon_state, dict) or not isinstance(armor_state, dict):
            raise ValueError("Invalid saved combat durability")
        for item_id, value in weapon_state.items():
            if (
                item_id not in self.weapon_durability
                or isinstance(value, bool)
                or not isinstance(value, int)
                or not 0 <= value <= WEAPONS[item_id].durability
            ):
                raise ValueError(f"Invalid saved weapon durability: {item_id}")
            self.weapon_durability[item_id] = value
        for item_id, value in armor_state.items():
            if (
                item_id not in ARMOR
                or isinstance(value, bool)
                or not isinstance(value, int)
                or not 0 <= value <= ARMOR[item_id].durability
            ):
                raise ValueError(f"Invalid saved armor durability: {item_id}")
            self.armor_durability[item_id] = value
        if isinstance(attack_count, bool) or not isinstance(attack_count, int) or attack_count < 0:
            raise ValueError("Invalid saved combat progression")
        self.attack_count = attack_count
        self._rng.seed(self._seed + attack_count)
