from __future__ import annotations

from src.inventory import Inventory
from src.resources import ITEMS

EQUIPMENT_SLOTS = ("main_hand", "off_hand", "head", "body", "backpack")


class EquipmentSystem:
    def __init__(
        self,
        saved: dict[str, str | None] | None = None,
        water_amount: int = 0,
    ) -> None:
        self.slots: dict[str, str | None] = {slot: None for slot in EQUIPMENT_SLOTS}
        for slot, item_id in (saved or {}).items():
            if slot not in self.slots:
                raise ValueError(f"Unknown equipment slot: {slot}")
            if item_id is not None and (
                item_id not in ITEMS or ITEMS[item_id].equipment_slot != slot
            ):
                raise ValueError(f"Invalid equipped item for slot: {slot}")
            self.slots[slot] = item_id
        if (
            isinstance(water_amount, bool)
            or not isinstance(water_amount, int)
            or not 0 <= water_amount <= self.water_capacity
        ):
            raise ValueError("Invalid water container amount")
        self.water_amount = water_amount

    @property
    def inventory_capacity(self) -> int:
        return self._capacity_for(self.slots)

    @property
    def water_capacity(self) -> int:
        return int(ITEMS["water_container"].bonuses.get("water_capacity", 0))

    def refill_water_container(self) -> bool:
        if (
            self.slots["off_hand"] != "water_container"
            or self.water_amount >= self.water_capacity
        ):
            return False
        self.water_amount = self.water_capacity
        return True

    def drink_container_water(self) -> bool:
        if self.slots["off_hand"] != "water_container" or self.water_amount <= 0:
            return False
        self.water_amount -= 1
        return True

    def equip(self, inventory: Inventory, inventory_slot: int) -> tuple[bool, str]:
        if not 0 <= inventory_slot < inventory.capacity:
            return False, "Select an inventory item first"
        stack = inventory.slots[inventory_slot]
        if stack is None:
            return False, "Select an inventory item first"
        definition = ITEMS[stack.item_id]
        slot = definition.equipment_slot
        if slot not in self.slots:
            return False, "That item cannot be equipped"
        trial = Inventory(inventory.to_slots(), inventory.capacity)
        if not trial.remove(stack.item_id, 1):
            return False, "Could not equip item"
        previous = self.slots[slot]
        if previous is not None and not trial.add_many({previous: 1}):
            return False, "Inventory full"
        new_equipment = self.slots.copy()
        new_equipment[slot] = stack.item_id
        new_capacity = self._capacity_for(new_equipment)
        if trial.used_slots > new_capacity:
            return False, "Not enough inventory space to change backpack"
        trial.set_capacity(new_capacity)
        inventory.slots = trial.slots
        inventory.capacity = trial.capacity
        self.slots = new_equipment
        return True, f"Equipped {definition.display_name}"

    def unequip(self, inventory: Inventory, slot: str) -> tuple[bool, str]:
        item_id = self.slots.get(slot)
        if slot not in self.slots or item_id is None:
            return False, "Nothing equipped there"
        trial = Inventory(inventory.to_slots(), inventory.capacity)
        if not trial.add_many({item_id: 1}):
            return False, "Inventory full"
        new_equipment = self.slots.copy()
        new_equipment[slot] = None
        new_capacity = self._capacity_for(new_equipment)
        if trial.used_slots > new_capacity:
            return False, "Remove items before unequipping this backpack"
        trial.set_capacity(new_capacity)
        inventory.slots = trial.slots
        inventory.capacity = trial.capacity
        self.slots = new_equipment
        return True, f"Unequipped {ITEMS[item_id].display_name}"

    def bonus(self, bonus_id: str) -> float:
        values = [
            float(ITEMS[item_id].bonuses.get(bonus_id, 0))
            for item_id in self.slots.values()
            if item_id is not None
        ]
        if bonus_id == "gathering_efficiency":
            return max([1.0, *values])
        return sum(values)

    def to_dict(self) -> dict[str, str | None]:
        return self.slots.copy()

    @staticmethod
    def _capacity_for(slots: dict[str, str | None]) -> int:
        backpack = slots.get("backpack")
        bonus = 0 if backpack is None else ITEMS[backpack].bonuses.get("inventory_slots", 0)
        return 24 + int(bonus)
