from __future__ import annotations

import hashlib
import math
import random
import time
from dataclasses import dataclass

import pygame

from src.inventory import Inventory
from src.resources import GATHERABLES, RESOURCES, TOOLS, ToolDefinition
from src.tools import ToolBelt
from src.world import Prop, World


@dataclass
class NodeState:
    health: int
    harvest_count: int = 0
    regrow_at: float | None = None

    def to_dict(self) -> dict[str, int | float | None]:
        return {
            "health": self.health,
            "harvest_count": self.harvest_count,
            "regrow_at": self.regrow_at,
        }


@dataclass(frozen=True)
class GatherResult:
    message: str
    target: Prop | None = None
    drops: tuple[tuple[str, int], ...] = ()
    error: bool = False


class GatheringSystem:
    INTERACTION_RANGE = 72.0

    def __init__(
        self,
        world: World,
        inventory: Inventory,
        tools: ToolBelt,
        seed: int,
        saved_node_states: dict[str, dict[str, int | float | None]] | None = None,
    ) -> None:
        self.world = world
        self.inventory = inventory
        self.tools = tools
        self.seed = seed
        self.node_states: dict[str, NodeState] = {}
        for node_id, values in (saved_node_states or {}).items():
            self.node_states[node_id] = NodeState(
                int(values["health"]),
                int(values["harvest_count"]),
                values["regrow_at"],
            )
        self.current_target: Prop | None = None
        self.progress = 0.0
        self.status_text = "Explore to find resources"

    def update(
        self,
        x: float,
        y: float,
        dt: float,
        holding_interact: bool,
        now: float | None = None,
        gathering_efficiency: float = 1.0,
    ) -> GatherResult | None:
        current_time = time.time() if now is None else now
        target = self._nearest_target(x, y)
        if target is None or target.node_id is None:
            self.current_target = None
            self.progress = 0.0
            self.status_text = "No gatherable nearby"
            return None

        if self.current_target is None or self.current_target.node_id != target.node_id:
            self.progress = 0.0
        self.current_target = target
        definition = GATHERABLES[target.kind]
        state = self._state_for(target, definition.health)
        if (
            state.health <= 0
            and state.regrow_at is not None
            and current_time >= state.regrow_at
        ):
            state.health = definition.health
            state.regrow_at = None

        if state.health <= 0:
            self.progress = 0.0
            self.status_text = "Depleted" if state.regrow_at is None else "Depleted - regrowing"
            if holding_interact:
                return GatherResult(self.status_text, target, error=True)
            return None

        active_tool = None
        if definition.required_tools:
            if self.tools.selected_tool not in definition.required_tools:
                required = " or ".join(
                    TOOLS[tool_id].display_name for tool_id in definition.required_tools
                )
                self.progress = 0.0
                self.status_text = f"Requires {required}"
                if holding_interact:
                    return GatherResult(self.status_text, target, error=True)
                return None
            active_tool = self.tools.active
            if self.tools.active_durability <= 0:
                self.progress = 0.0
                self.status_text = f"{active_tool.display_name} is broken"
                if holding_interact:
                    return GatherResult(self.status_text, target, error=True)
                return None

        self.status_text = f"Hold E to gather {definition.display_name}"
        if not holding_interact:
            self.progress = 0.0
            return None

        duration = definition.gather_seconds
        if not math.isfinite(gathering_efficiency) or gathering_efficiency <= 0:
            raise ValueError("Gathering efficiency must be a positive finite number")
        if active_tool is not None:
            duration /= active_tool.gathering_speed
        duration /= gathering_efficiency
        self.progress = min(1.0, self.progress + max(0.0, dt) / duration)
        if self.progress < 1.0:
            return None

        drops = self._roll_drops(
            target.node_id, target.kind, state.harvest_count, active_tool
        )
        if not self.inventory.add_many(drops):
            self.progress = 0.0
            self.status_text = "Inventory full"
            return GatherResult(self.status_text, target, error=True)

        state.harvest_count += 1
        state.health = max(
            0,
            state.health - (active_tool.harvest_power if active_tool else 1),
        )
        if active_tool is not None:
            self.tools.use_active()
        if state.health == 0 and definition.regeneration_seconds > 0:
            state.regrow_at = current_time + definition.regeneration_seconds
        self.progress = 0.0
        self.status_text = "Gathered " + ", ".join(
            f"{quantity} {RESOURCES[resource_id].display_name}"
            for resource_id, quantity in drops.items()
        )
        return GatherResult(self.status_text, target, tuple(drops.items()))

    def export_node_states(self) -> dict[str, dict[str, int | float | None]]:
        return {node_id: state.to_dict() for node_id, state in self.node_states.items()}

    def _nearest_target(self, x: float, y: float) -> Prop | None:
        radius = self.INTERACTION_RANGE
        area = pygame.Rect(
            round(x - radius),
            round(y - radius),
            math.ceil(radius * 2),
            math.ceil(radius * 2),
        )
        in_range = []
        for target in self.world.interactive_props_near(area):
            if target.node_id is None:
                continue
            definition = GATHERABLES[target.kind]
            distance_squared = (target.x - x) ** 2 + (target.y - y) ** 2
            if distance_squared <= definition.interaction_range**2:
                in_range.append((distance_squared, target))
        return min(in_range, key=lambda item: item[0])[1] if in_range else None

    def _state_for(self, target: Prop, initial_health: int) -> NodeState:
        if target.node_id is None:
            raise ValueError("Cannot track a gatherable without a stable node ID")
        state = self.node_states.get(target.node_id)
        if state is None:
            state = NodeState(initial_health)
            self.node_states[target.node_id] = state
        if not 0 <= state.health <= initial_health:
            raise ValueError(f"Invalid saved health for gatherable node: {target.node_id}")
        return state

    def _roll_drops(
        self,
        node_id: str,
        gatherable_kind: str,
        harvest_count: int,
        tool: ToolDefinition | None,
    ) -> dict[str, int]:
        digest = hashlib.blake2b(
            f"{self.seed}:{node_id}:{harvest_count}".encode("utf-8"),
            digest_size=8,
        ).digest()
        rng = random.Random(int.from_bytes(digest, "big"))
        definition = GATHERABLES[gatherable_kind]
        drops: dict[str, int] = {}
        for rule in definition.drops:
            if rng.random() > rule.chance:
                continue
            quantity = rng.randint(rule.minimum, rule.maximum)
            if tool is not None:
                bonus = tool.resource_effectiveness - 1.0
                if bonus > 0 and rng.random() < bonus:
                    quantity += 1
            drops[rule.resource_id] = drops.get(rule.resource_id, 0) + quantity
        return drops
