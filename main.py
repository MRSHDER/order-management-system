import sys
import unicodedata

from order_loader import load_orders_with_report
from shipment_engine import FulfillmentRuleEngine, ItemDecision


def _format_section(title: str, decisions: tuple[ItemDecision, ...]) -> list[str]:
    lines = [f"【{title}】"]
    if not decisions:
        return [*lines, "无"]

    name_width = max(_display_width(decision.item.name) for decision in decisions)
    for index, decision in enumerate(decisions, start=1):
        name = decision.item.name
        padding = " " * (name_width - _display_width(name))
        lines.append(f"{index}. {name}{padding} ×{decision.item.quantity}")
    return lines


def _display_width(text: str) -> int:
    """Return the number of terminal columns used by *text*."""
    return sum(2 if unicodedata.east_asian_width(char) in "WFA" else 1 for char in text)


def _format_remarks(decisions: tuple[ItemDecision, ...]) -> list[str]:
    remarks: list[str] = []
    seen_groups: set[tuple[str | None, tuple[str, ...], str | None]] = set()
    for decision in decisions:
        if (
            decision.aggregation_key is None
            or decision.aggregation_key in seen_groups
            or decision.aggregated_quantity is None
            or decision.minimum_quantity is None
        ):
            continue
        seen_groups.add(decision.aggregation_key)
        product_type = decision.aggregation_key[0] or "该类型"
        remarks.append(
            f"- {product_type}类商品累计{decision.aggregated_quantity}张，"
            f"达到起订量{decision.minimum_quantity}张"
        )

    return ["备注：", *remarks] if remarks else []


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    engine = FulfillmentRuleEngine()
    try:
        loaded_orders = load_orders_with_report()
    except ValueError as error:
        print(f"订单加载失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(loaded_orders.report.render())
    print()

    for user_order in loaded_orders.orders:
        result = engine.evaluate(user_order)
        lines = ["=" * 20, f"用户：{user_order.order_id}", "=" * 20, ""]
        lines.extend(_format_section("厂商直发", result.direct_factory_items))
        remarks = _format_remarks(result.direct_factory_items)
        if remarks:
            lines.extend(["", *remarks])
        lines.extend(["", "", *_format_section("团长分拣", result.leader_sort_items)])
        print("\n".join(lines))
        print("\n" + "-" * 20 + "\n")
