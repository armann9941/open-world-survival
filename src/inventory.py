from __future__ import annotations

from dataclasses import dataclass

from src.resources import ITEMS


@dataclass
class InventorySlot:
    item_id: str
    quantity: int

    def to_dict(self) -> dict[str, str | int]:
        return {"item_id": self.item_id, "quantity": self.quantity}


class Inventory:
    """Fixed grid of item stacks with atomic resource-count compatibility."""

    def __init__(
        self,
        items: dict[str, int] | list[dict[str, str | int] | None] | None = None,
        capacity: int = 24,
    ) -> None:
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            raise ValueError("Inventory capacity must be a positive integer")
        self.capacity = capacity
        self.slots: list[InventorySlot | None] = [None] * capacity
        if isinstance(items, dict):
            if not self.add_many(items):
                raise ValueError("Saved inventory exceeds its slot capacity")
        elif items is not None:
            if len(items) > capacity:
                raise ValueError("Saved inventory exceeds its slot capacity")
            for index, saved in enumerate(items):
                if saved is None:
                    continue
                item_id = saved.get("item_id")
                quantity = saved.get("quantity")
                self._validate_item_quantity(item_id, quantity)
                if quantity == 0:
                    continue
                if quantity > ITEMS[item_id].stack_limit:
                    raise ValueError(f"Saved stack exceeds its limit: {item_id}")
                self.slots[index] = InventorySlot(item_id, quantity)

    @property
    def items(self) -> dict[str, int]:
        totals: dict[str, int] = {}
        for slot in self.slots:
            if slot is not None:
                totals[slot.item_id] = totals.get(slot.item_id, 0) + slot.quantity
        return totals

    @property
    def used_slots(self) -> int:
        return sum(slot is not None for slot in self.slots)

    def set_capacity(self, capacity: int) -> None:
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < self.used_slots:
            raise ValueError("Inventory capacity cannot be smaller than occupied slots")
        if capacity > len(self.slots):
            self.slots.extend([None] * (capacity - len(self.slots)))
        elif capacity < len(self.slots):
            self.slots = self.slots[:capacity]
        self.capacity = capacity

    def can_add(self, additions: dict[str, int]) -> bool:
        trial = self._copy()
        return trial.add_many(additions)

    def add_many(self, additions: dict[str, int]) -> bool:
        for item_id, quantity in additions.items():
            self._validate_item_quantity(item_id, quantity)
        trial = self._copy()
        for item_id, quantity in additions.items():
            remaining = quantity
            stack_limit = ITEMS[item_id].stack_limit
            for slot in trial.slots:
                if slot is not None and slot.item_id == item_id and slot.quantity < stack_limit:
                    amount = min(remaining, stack_limit - slot.quantity)
                    slot.quantity += amount
                    remaining -= amount
                    if remaining == 0:
                        break
            while remaining:
                try:
                    empty = trial.slots.index(None)
                except ValueError:
                    return False
                amount = min(remaining, stack_limit)
                trial.slots[empty] = InventorySlot(item_id, amount)
                remaining -= amount
        self.slots = trial.slots
        return True

    def remove(self, item_id: str, quantity: int) -> bool:
        self._validate_item_quantity(item_id, quantity)
        if self.items.get(item_id, 0) < quantity:
            return False
        remaining = quantity
        for index, slot in enumerate(self.slots):
            if slot is None or slot.item_id != item_id:
                continue
            amount = min(remaining, slot.quantity)
            slot.quantity -= amount
            remaining -= amount
            if slot.quantity == 0:
                self.slots[index] = None
            if remaining == 0:
                break
        return True

    def remove_many(self, removals: dict[str, int]) -> bool:
        for item_id, quantity in removals.items():
            self._validate_item_quantity(item_id, quantity)
        if any(self.items.get(item_id, 0) < quantity for item_id, quantity in removals.items()):
            return False
        for item_id, quantity in removals.items():
            self.remove(item_id, quantity)
        return True

    def move(self, source: int, destination: int) -> bool:
        if not self._valid_slot_index(source) or not self._valid_slot_index(destination):
            return False
        if source == destination or self.slots[source] is None:
            return False
        first, second = self.slots[source], self.slots[destination]
        if second is None:
            self.slots[destination], self.slots[source] = first, None
            return True
        if first.item_id == second.item_id:
            limit = ITEMS[first.item_id].stack_limit
            moved = min(first.quantity, limit - second.quantity)
            if moved == 0:
                return False
            second.quantity += moved
            first.quantity -= moved
            if first.quantity == 0:
                self.slots[source] = None
            return True
        self.slots[source], self.slots[destination] = second, first
        return True

    def split(self, source: int, quantity: int) -> bool:
        if (
            not self._valid_slot_index(source)
            or isinstance(quantity, bool)
            or not isinstance(quantity, int)
            or quantity < 1
        ):
            return False
        slot = self.slots[source]
        if slot is None or quantity >= slot.quantity:
            return False
        try:
            destination = self.slots.index(None)
        except ValueError:
            return False
        slot.quantity -= quantity
        self.slots[destination] = InventorySlot(slot.item_id, quantity)
        return True

    def to_slots(self) -> list[dict[str, str | int] | None]:
        return [None if slot is None else slot.to_dict() for slot in self.slots]

    def to_dict(self) -> dict[str, int]:
        return self.items

    def _copy(self) -> Inventory:
        duplicate = Inventory(capacity=self.capacity)
        duplicate.slots = [
            None if slot is None else InventorySlot(slot.item_id, slot.quantity)
            for slot in self.slots
        ]
        return duplicate

    def _valid_slot_index(self, index: int) -> bool:
        return isinstance(index, int) and not isinstance(index, bool) and 0 <= index < self.capacity

    @staticmethod
    def _validate_item_quantity(item_id: object, quantity: object) -> None:
        if not isinstance(item_id, str) or item_id not in ITEMS:
            raise ValueError(f"Unknown item in inventory: {item_id}")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0:
            raise ValueError(f"Invalid quantity for item: {item_id}")
