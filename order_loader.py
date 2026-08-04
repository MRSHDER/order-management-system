"""Load CSV or JSON orders and evaluate them with the existing fulfillment engine.

The loader deliberately keeps product names unchanged: parsing and shipment
decisions remain the responsibility of :mod:`shipment_engine`.
"""

from __future__ import annotations

import csv
from collections import OrderedDict
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Iterable, Protocol

from order_models import Order, OrderItem
from shipment_engine import FulfillmentResult, FulfillmentRuleEngine


DEFAULT_ORDERS_PATH = Path(__file__).parent / "data" / "orders.csv"

_USERNAME_COLUMN = "用户名"
_PRODUCT_NAME_COLUMN = "商品名"
_QUANTITY_COLUMN = "数量"
_REQUIRED_COLUMNS = (_USERNAME_COLUMN, _PRODUCT_NAME_COLUMN, _QUANTITY_COLUMN)


@dataclass(frozen=True)
class OrderInputRow:
    """A source-neutral order row used before same-user items are merged."""

    username: str
    name: str
    quantity: int


@dataclass(frozen=True)
class OrderLoadReport:
    """Summary of a successfully validated and normalized order file."""

    source_path: Path
    input_format: str
    source_item_count: int
    order_count: int
    item_count: int

    @property
    def merged_item_count(self) -> int:
        return self.source_item_count - self.item_count

    def render(self) -> str:
        return "\n".join(
            (
                "订单加载校验报告",
                f"- 输入文件：{self.source_path}",
                f"- 输入格式：{self.input_format}",
                f"- 已校验原始商品项：{self.source_item_count}",
                f"- 合并后用户订单：{self.order_count}",
                f"- 合并后商品项：{self.item_count}（合并 {self.merged_item_count} 项）",
                "- 校验结果：通过",
            )
        )


@dataclass(frozen=True)
class LoadedOrders:
    """Normalized orders together with their successful validation report."""

    orders: tuple[Order, ...]
    report: OrderLoadReport


class OrderInputLoader(Protocol):
    """Adapter interface for a local order input format."""

    def load_rows(self, path: Path) -> tuple[OrderInputRow, ...]: ...


class CsvOrderInputLoader:
    """CSV adapter using the existing 用户名、商品名、数量 columns."""

    def load_rows(self, path: Path) -> tuple[OrderInputRow, ...]:
        rows: list[OrderInputRow] = []
        with path.open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            _validate_columns(reader.fieldnames, path)

            for row_number, row in enumerate(reader, start=2):
                username = _required_value(row, _USERNAME_COLUMN, row_number, path)
                name = _required_value(row, _PRODUCT_NAME_COLUMN, row_number, path)
                quantity_text = _required_value(row, _QUANTITY_COLUMN, row_number, path)
                quantity = _parse_csv_quantity(quantity_text, row_number, path)
                rows.append(OrderInputRow(username, name, quantity))
        return tuple(rows)


class JsonOrderInputLoader:
    """JSON adapter for ``{\"orders\": [{\"username\": ..., \"items\": [...]}]}``."""

    def load_rows(self, path: Path) -> tuple[OrderInputRow, ...]:
        try:
            with path.open(encoding="utf-8") as file:
                payload = json.load(file)
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"无法读取 JSON 订单：{path}") from error

        orders = payload.get("orders") if isinstance(payload, dict) else None
        if not isinstance(orders, list):
            raise ValueError(f"{path}: orders 必须是数组")

        rows: list[OrderInputRow] = []
        for order_number, raw_order in enumerate(orders, start=1):
            if not isinstance(raw_order, dict):
                raise ValueError(f"{path}: order {order_number} 必须是对象")
            username = _required_json_string(raw_order, "username", f"order {order_number}", path)
            items = raw_order.get("items")
            if not isinstance(items, list):
                raise ValueError(f"{path}: order {order_number} 的 items 必须是数组")
            for item_number, raw_item in enumerate(items, start=1):
                if not isinstance(raw_item, dict):
                    raise ValueError(f"{path}: order {order_number} item {item_number} 必须是对象")
                location = f"order {order_number} item {item_number}"
                name = _required_json_string(raw_item, "name", location, path)
                quantity = raw_item.get("quantity")
                if type(quantity) is not int:
                    raise ValueError(
                        f"{path}: JSON 第 {order_number} 个订单、第 {item_number} 个商品项，"
                        f"字段「quantity」的值无效：{quantity!r}；必须是整数"
                    )
                if quantity <= 0:
                    raise ValueError(
                        f"{path}: JSON 第 {order_number} 个订单、第 {item_number} 个商品项，"
                        f"字段「quantity」的值无效：{quantity!r}；必须是大于 0 的整数"
                    )
                rows.append(OrderInputRow(username, name, quantity))
        return tuple(rows)


_INPUT_LOADERS: dict[str, OrderInputLoader] = {
    ".csv": CsvOrderInputLoader(),
    ".json": JsonOrderInputLoader(),
}


def load_orders(order_path: str | Path = DEFAULT_ORDERS_PATH) -> tuple[Order, ...]:
    """Load CSV or JSON *order_path* into source-independent :class:`Order` objects.

    Rows sharing both a username and product name are merged before the order
    is passed to the fulfillment engine. Users and products retain their first
    appearance order in their source document.
    """
    return load_orders_with_report(order_path).orders


def load_orders_with_report(order_path: str | Path = DEFAULT_ORDERS_PATH) -> LoadedOrders:
    """Load validated orders and return them with a successful validation report."""
    path = Path(order_path)
    try:
        loader = _INPUT_LOADERS[path.suffix.lower()]
    except KeyError as error:
        raise ValueError(f"不支持的订单文件格式：{path.suffix or '(无扩展名)'}") from error
    rows = loader.load_rows(path)
    orders = _merge_rows(rows)
    report = OrderLoadReport(
        source_path=path,
        input_format=path.suffix.removeprefix(".").upper(),
        source_item_count=len(rows),
        order_count=len(orders),
        item_count=sum(len(order.items) for order in orders),
    )
    return LoadedOrders(orders, report)


def _merge_rows(rows: Iterable[OrderInputRow]) -> tuple[Order, ...]:
    grouped_quantities: OrderedDict[str, OrderedDict[str, int]] = OrderedDict()
    for row in rows:
        user_quantities = grouped_quantities.setdefault(row.username, OrderedDict())
        user_quantities[row.name] = user_quantities.get(row.name, 0) + row.quantity

    return tuple(
        Order(
            username,
            tuple(OrderItem(name, quantity) for name, quantity in user_quantities.items()),
        )
        for username, user_quantities in grouped_quantities.items()
    )


def evaluate_orders(
    order_path: str | Path = DEFAULT_ORDERS_PATH,
    engine: FulfillmentRuleEngine | None = None,
) -> tuple[FulfillmentResult, ...]:
    """Load orders from CSV or JSON and evaluate them with ``FulfillmentRuleEngine``."""
    rule_engine = engine or FulfillmentRuleEngine()
    return tuple(rule_engine.evaluate(order) for order in load_orders(order_path))


def _validate_columns(fieldnames: Iterable[str] | None, path: Path) -> None:
    available = set(fieldnames or ())
    missing = [column for column in _REQUIRED_COLUMNS if column not in available]
    if missing:
        raise ValueError(f"{path}: CSV 第 1 行缺少字段「{'、'.join(missing)}」")


def _required_value(
    row: dict[str, str | None], column: str, row_number: int, path: Path
) -> str:
    value = row.get(column)
    if value is None or not value.strip():
        raise ValueError(f"{path}: CSV 第 {row_number} 行，字段「{column}」不能为空")
    return value


def _parse_csv_quantity(value: str, row_number: int, path: Path) -> int:
    try:
        quantity = int(value)
    except ValueError as error:
        raise ValueError(
            f"{path}: CSV 第 {row_number} 行，字段「{_QUANTITY_COLUMN}」的值无效：{value!r}；必须是整数"
        ) from error
    if quantity <= 0:
        raise ValueError(
            f"{path}: CSV 第 {row_number} 行，字段「{_QUANTITY_COLUMN}」的值无效：{value!r}；"
            "必须是大于 0 的整数"
        )
    return quantity


def _required_json_string(row: dict[str, object], key: str, location: str, path: Path) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path}: JSON {location}，字段「{key}」不能为空")
    return value


if __name__ == "__main__":
    for result in evaluate_orders():
        print(result.render())
