"""Source-independent order data structures shared by all input adapters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class OrderItem:
    """A normalized order item passed to the fulfillment engine."""

    name: str
    quantity: int
    is_in_stock: bool = False
    inventory_info: Any | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("商品名称不能为空")
        if self.quantity <= 0:
            raise ValueError("商品数量必须大于 0")


@dataclass(frozen=True)
class Order:
    """A normalized user order, independent of whether it came from CSV or JSON."""

    order_id: str
    items: tuple[OrderItem, ...]

    def __post_init__(self) -> None:
        if not self.order_id.strip():
            raise ValueError("order_id 不能为空")
