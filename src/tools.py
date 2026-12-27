from __future__ import annotations

from src.resources import TOOL_ORDER, TOOLS, ToolDefinition


class ToolBelt:
    """Five persistent tools, with durability and direct slot selection."""

    def __init__(
        self,
        durability: dict[str, int] | None = None,
        selected_tool: str = "basic_harvesting_tool",
    ) -> None:
        self.durability = {tool_id: tool.durability for tool_id, tool in TOOLS.items()}
        for tool_id, remaining in (durability or {}).items():
            if tool_id not in TOOLS:
                raise ValueError(f"Unknown tool in save: {tool_id}")
            if (
                isinstance(remaining, bool)
                or not isinstance(remaining, int)
                or not 0 <= remaining <= TOOLS[tool_id].durability
            ):
                raise ValueError(f"Invalid durability for tool: {tool_id}")
            self.durability[tool_id] = remaining
        if selected_tool not in TOOLS:
            raise ValueError(f"Unknown selected tool: {selected_tool}")
        self.selected_tool = selected_tool

    @property
    def active(self) -> ToolDefinition:
        return TOOLS[self.selected_tool]

    @property
    def active_durability(self) -> int:
        return self.durability[self.selected_tool]

    def select_slot(self, slot: int) -> bool:
        if not 1 <= slot <= len(TOOL_ORDER):
            return False
        self.selected_tool = TOOL_ORDER[slot - 1]
        return True

    def select(self, tool_id: str) -> None:
        if tool_id not in TOOLS:
            raise ValueError(f"Unknown tool: {tool_id}")
        self.selected_tool = tool_id

    def use_active(self) -> None:
        if self.active_durability <= 0:
            raise ValueError("Cannot use a broken tool")
        self.durability[self.selected_tool] -= 1

    def to_dict(self) -> dict[str, int]:
        return self.durability.copy()
