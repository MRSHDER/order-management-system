"""同人谷开团发货判断规则引擎（第一阶段：无 UI、无 AI API）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import json
from pathlib import Path
import re
from typing import Iterable

from order_models import Order, OrderItem


DEFAULT_PRODUCT_RULES_PATH = Path(__file__).parent / "data" / "product_rules.json"


class FulfillmentMethod(str, Enum):
    DIRECT_FACTORY = "厂商直发"
    LEADER_SORT = "团长分拣"
    NEEDS_CONFIRMATION = "需要确认"


@dataclass(frozen=True)
class ProductRule:
    """A product type's configurable fulfillment behavior."""

    fulfillment_method: FulfillmentMethod | None = None
    reason: str | None = None
    minimum_quantities: dict[str, int] = field(default_factory=dict)

    def minimum_quantity(self, paper_form: str | None) -> int | None:
        return self.minimum_quantities.get(paper_form or "default", self.minimum_quantities.get("default"))


@dataclass(frozen=True)
class ProductRuleConfig:
    """Product fulfillment rules loaded from ``data/product_rules.json``."""

    product_types: dict[str, ProductRule]
    product_names: dict[str, ProductRule]

    @classmethod
    def from_file(cls, path: str | Path = DEFAULT_PRODUCT_RULES_PATH) -> "ProductRuleConfig":
        rules_path = Path(path)
        try:
            with rules_path.open(encoding="utf-8") as file:
                payload = json.load(file)
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"无法读取商品规则配置：{rules_path}") from error

        raw_product_types = payload.get("product_types") if isinstance(payload, dict) else None
        raw_product_names = payload.get("product_name_rules", {}) if isinstance(payload, dict) else None
        if not isinstance(raw_product_types, dict) or not isinstance(raw_product_names, dict):
            raise ValueError(f"{rules_path}: product_types 必须是对象")

        def parse_rules(raw_rules: dict[object, object]) -> dict[str, ProductRule]:
            parsed_rules: dict[str, ProductRule] = {}
            for rule_name, raw_rule in raw_rules.items():
                if not isinstance(rule_name, str) or not isinstance(raw_rule, dict):
                    raise ValueError(f"{rules_path}: 商品规则格式无效")

                method_name = raw_rule.get("fulfillment_method")
                try:
                    method = FulfillmentMethod(method_name) if method_name is not None else None
                except ValueError as error:
                    raise ValueError(f"{rules_path}: {rule_name} 的发货方式无效") from error

                reason = raw_rule.get("reason")
                quantities = raw_rule.get("minimum_quantities", {})
                if not isinstance(reason, (str, type(None))) or not isinstance(quantities, dict):
                    raise ValueError(f"{rules_path}: {rule_name} 的规则格式无效")
                if any(
                    not isinstance(form, str) or not isinstance(quantity, int) or quantity <= 0
                    for form, quantity in quantities.items()
                ):
                    raise ValueError(f"{rules_path}: {rule_name} 的起订量必须为正整数")

                parsed_rules[rule_name] = ProductRule(method, reason, quantities)
            return parsed_rules

        return cls(parse_rules(raw_product_types), parse_rules(raw_product_names))

    def rule_for(
        self, product_name: str, product_type: str | None
    ) -> tuple[ProductRule | None, tuple[str, str] | None]:
        if product_name in self.product_names:
            return self.product_names[product_name], ("product_name", product_name)
        if product_type is not None and product_type in self.product_types:
            return self.product_types[product_type], ("product_type", product_type)
        return None, None


@dataclass(frozen=True)
class ProductAttributes:
    """由本地名称解析器得到的结构化属性，未来可由 AI 解析器替换。"""

    product_type: str | None
    processes: tuple[str, ...] = ()
    size: str | None = None
    material: str | None = None
    surface_finish: str | None = None
    paper_form: str | None = None  # single / bundle / unknown / None

    @property
    def aggregation_key(self) -> tuple[str | None, tuple[str, ...], str | None]:
        """同一订单内，按商品类型 + 工艺 + 尺寸累计。"""
        return (self.product_type, self.processes, self.size)


@dataclass(frozen=True)
class ItemDecision:
    item: OrderItem
    method: FulfillmentMethod
    reason: str
    aggregation_key: tuple[str | None, tuple[str, ...], str | None] | None = None
    aggregated_quantity: int | None = None
    minimum_quantity: int | None = None


@dataclass(frozen=True)
class FulfillmentResult:
    order_id: str
    decisions: tuple[ItemDecision, ...]

    @property
    def direct_factory_items(self) -> tuple[ItemDecision, ...]:
        return tuple(d for d in self.decisions if d.method is FulfillmentMethod.DIRECT_FACTORY)

    @property
    def leader_sort_items(self) -> tuple[ItemDecision, ...]:
        return tuple(d for d in self.decisions if d.method is FulfillmentMethod.LEADER_SORT)

    @property
    def confirmation_items(self) -> tuple[ItemDecision, ...]:
        return tuple(d for d in self.decisions if d.method is FulfillmentMethod.NEEDS_CONFIRMATION)

    def render(self) -> str:
        """面向团长的文本输出：永远逐条展示原始订单行，不合并商品。"""
        sections: list[tuple[str, Iterable[ItemDecision]]] = [
            (FulfillmentMethod.DIRECT_FACTORY.value, self.direct_factory_items),
            (FulfillmentMethod.LEADER_SORT.value, self.leader_sort_items),
            (FulfillmentMethod.NEEDS_CONFIRMATION.value, self.confirmation_items),
        ]
        lines: list[str] = []
        for title, decisions in sections:
            decisions = tuple(decisions)
            if not decisions:
                continue
            if lines:
                lines.append("")
            lines.append(title)
            for decision in decisions:
                lines.append(f"- {decision.item.name} ×{decision.item.quantity}")
                if (
                    decision.method is FulfillmentMethod.DIRECT_FACTORY
                    and decision.aggregated_quantity is not None
                ):
                    lines.append(
                        f"  备注：同组累计 {decision.aggregated_quantity} 张，"
                        f"达到起订量 {decision.minimum_quantity} 张。"
                    )
                elif decision.method is FulfillmentMethod.NEEDS_CONFIRMATION:
                    lines.append(f"  原因：{decision.reason}")
        return "\n".join(lines)


class ProductNameParser:
    """第一阶段的本地解析器；接口可在第二阶段替换为 LLM 实现。"""

    _NON_PAPER_KEYWORDS = (
        "徽章", "吧唧", "钥匙扣", "亚克力", "挂件", "流苏", "手机挂绳", "帆布袋", "pvc",
    )
    _PROCESSES = ("磨砂银卡纸", "雷射", "双闪", "拉丝", "烫金", "烫色")
    _BUNDLE_MARKERS = ("套装", "组合", "整张", "一套")

    def parse(self, name: str) -> ProductAttributes:
        normalized = name.lower().replace("×", "x").replace("＊", "x")
        processes = tuple(p for p in self._PROCESSES if p in name)
        size = self._parse_size(normalized)
        surface_finish = "珠光" if "珠光" in name else None
        material = "银卡纸" if "银卡纸" in name else None

        if any(marker in name for marker in self._BUNDLE_MARKERS) or re.search(r"\d+\s*张起购", name):
            paper_form = "bundle"
        elif "贴纸" in name and any(marker in name for marker in ("单张", "独立", "单个裁切", "裁切")):
            paper_form = "single"
        elif "贴纸" in name:
            paper_form = "unknown"
        else:
            paper_form = None

        # 先识别更具体的纸制品，避免“邮票贴纸”被泛化为“贴纸”。
        if "银卡纸明信片" in name:
            product_type = "银卡纸明信片"
        elif "珠光明信片" in name:
            product_type = "珠光明信片"
        elif "银卡纸方卡" in name:
            product_type = "银卡纸方卡"
        elif "小卡" in name:
            product_type = "小卡"
        elif "方卡" in name:
            product_type = "方卡"
        elif "明信片" in name:
            product_type = "明信片"
        elif "拍立得" in name:
            product_type = "拍立得"
        elif "卡牌" in name:
            product_type = "卡牌"
        elif "邮票贴纸" in name:
            product_type = "邮票贴纸"
        elif "邮票" in name:
            product_type = "邮票"
        elif "贴纸" in name:
            product_type = "贴纸"
        elif any(keyword in normalized for keyword in self._NON_PAPER_KEYWORDS):
            product_type = "非纸制品"
        elif "色纸" in name:
            product_type = "色纸"
        else:
            product_type = None

        return ProductAttributes(
            product_type=product_type,
            processes=processes,
            size=size,
            material=material,
            surface_finish=surface_finish,
            paper_form=paper_form,
        )

    @staticmethod
    def _parse_size(name: str) -> str | None:
        match = re.search(r"(\d+(?:\.\d+)?)\s*[x*]\s*(\d+(?:\.\d+)?)\s*(mm|cm)", name)
        if not match:
            return None
        width, height, unit = match.groups()
        if unit == "cm":
            width, height = float(width) * 10, float(height) * 10

        def canonical(value: str | float) -> str:
            numeric = float(value)
            return str(int(numeric)) if numeric.is_integer() else str(numeric)

        return f"{canonical(width)}x{canonical(height)}mm"


class FulfillmentRuleEngine:
    """按规则顺序计算单个订单，绝不跨 order_id 累计。"""

    def __init__(
        self,
        parser: ProductNameParser | None = None,
        rules_path: str | Path = DEFAULT_PRODUCT_RULES_PATH,
    ) -> None:
        self.parser = parser or ProductNameParser()
        self.product_rules = ProductRuleConfig.from_file(rules_path)

    def evaluate(self, order: Order) -> FulfillmentResult:
        preliminary: list[tuple[OrderItem, ProductAttributes, ItemDecision | None]] = []
        pending_groups: dict[
            tuple[tuple[str | None, tuple[str, ...], str | None], tuple[str, str] | None],
            list[tuple[OrderItem, ProductAttributes, ProductRule]],
        ] = {}

        for item in order.items:
            attributes = self.parser.parse(item.name)
            product_rule, rule_key = self.product_rules.rule_for(item.name, attributes.product_type)
            immediate = self._evaluate_immediate(item, attributes, product_rule)
            preliminary.append((item, attributes, immediate))
            if immediate is None:
                assert product_rule is not None
                pending_groups.setdefault((attributes.aggregation_key, rule_key), []).append(
                    (item, attributes, product_rule)
                )

        group_decisions: dict[int, ItemDecision] = {}
        for (aggregation_key, _), grouped_items in pending_groups.items():
            total = sum(item.quantity for item, _, _ in grouped_items)
            attributes = grouped_items[0][1]
            product_rule = grouped_items[0][2]
            minimum = self._minimum_quantity(product_rule, attributes)
            for item, _, _ in grouped_items:
                if total >= minimum:
                    group_decisions[id(item)] = ItemDecision(
                        item=item,
                        method=FulfillmentMethod.DIRECT_FACTORY,
                        reason=f"{attributes.product_type}同组累计达到起订量",
                        aggregation_key=aggregation_key,
                        aggregated_quantity=total,
                        minimum_quantity=minimum,
                    )
                else:
                    group_decisions[id(item)] = ItemDecision(
                        item=item,
                        method=FulfillmentMethod.LEADER_SORT,
                        reason=f"{attributes.product_type}同组累计 {total} 张，未达到起订量 {minimum} 张",
                        aggregation_key=aggregation_key,
                        aggregated_quantity=total,
                        minimum_quantity=minimum,
                    )

        decisions = tuple(
            immediate if immediate is not None else group_decisions[id(item)]
            for item, _, immediate in preliminary
        )
        return FulfillmentResult(order_id=order.order_id, decisions=decisions)

    def _evaluate_immediate(
        self,
        item: OrderItem,
        attributes: ProductAttributes,
        product_rule: ProductRule | None,
    ) -> ItemDecision | None:
        # 规则 1：现货与库存信息优先级最高，必须在厂商直发规则之前处理。
        stock_keywords = ("现货", "库存", "余量")
        if (
            item.is_in_stock
            or item.inventory_info is not None
            or any(keyword in item.name for keyword in stock_keywords)
        ):
            return ItemDecision(item, FulfillmentMethod.LEADER_SORT, "标记为现货或含库存信息")
        if product_rule is not None and product_rule.fulfillment_method is not None:
            return ItemDecision(
                item,
                product_rule.fulfillment_method,
                product_rule.reason or "商品规则指定的发货方式",
            )
        if attributes.paper_form == "bundle":
            return ItemDecision(item, FulfillmentMethod.DIRECT_FACTORY, "明确套装、组合或整张商品")
        if attributes.product_type == "贴纸" and attributes.paper_form == "unknown":
            return ItemDecision(item, FulfillmentMethod.NEEDS_CONFIRMATION, "无法判断贴纸是整张组合还是单张裁切")
        if product_rule is None:
            return ItemDecision(item, FulfillmentMethod.NEEDS_CONFIRMATION, "无法识别商品类型")
        if self._minimum_quantity(product_rule, attributes) is None:
            return ItemDecision(item, FulfillmentMethod.NEEDS_CONFIRMATION, "该纸制品暂无适用起订量规则")
        return None

    @staticmethod
    def _minimum_quantity(product_rule: ProductRule, attributes: ProductAttributes) -> int | None:
        return product_rule.minimum_quantity(attributes.paper_form)
