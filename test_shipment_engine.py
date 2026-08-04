import json
import tempfile
import unittest
from pathlib import Path

from shipment_engine import (
    FulfillmentMethod,
    FulfillmentRuleEngine,
    Order,
    OrderItem,
)


class FulfillmentRuleEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = FulfillmentRuleEngine()

    def test_small_cards_accumulate_within_one_order_but_keep_original_lines(self) -> None:
        order = Order("O-001", (
            OrderItem("A角色小卡", 3),
            OrderItem("B角色生日小卡", 4),
            OrderItem("C角色小卡", 5),
        ))

        result = self.engine.evaluate(order)

        self.assertEqual([d.method for d in result.decisions], [FulfillmentMethod.DIRECT_FACTORY] * 3)
        self.assertEqual([d.item.name for d in result.direct_factory_items], ["A角色小卡", "B角色生日小卡", "C角色小卡"])
        self.assertEqual([d.item.quantity for d in result.direct_factory_items], [3, 4, 5])
        self.assertNotIn("小卡 ×12", result.render())
        self.assertIn("A角色小卡 ×3", result.render())

    def test_orders_do_not_accumulate_with_each_other(self) -> None:
        first = self.engine.evaluate(Order("O-001", (OrderItem("A角色小卡", 6),)))
        second = self.engine.evaluate(Order("O-002", (OrderItem("B角色小卡", 6),)))

        self.assertEqual(first.decisions[0].method, FulfillmentMethod.LEADER_SORT)
        self.assertEqual(second.decisions[0].method, FulfillmentMethod.LEADER_SORT)
        self.assertEqual(first.decisions[0].aggregated_quantity, 6)
        self.assertEqual(second.decisions[0].aggregated_quantity, 6)

    def test_stock_has_highest_priority(self) -> None:
        result = self.engine.evaluate(Order("O-003", (OrderItem("现货 徽章", 1, is_in_stock=True),)))
        self.assertEqual(result.decisions[0].method, FulfillmentMethod.LEADER_SORT)

    def test_stock_keyword_in_name_uses_leader_sort(self) -> None:
        result = self.engine.evaluate(Order("O-003A", (OrderItem("现货徽章", 2),)))

        self.assertEqual(result.decisions[0].method, FulfillmentMethod.LEADER_SORT)
        self.assertIn("团长分拣", result.render())

    def test_default_direct_factory_categories(self) -> None:
        order = Order("O-004", (
            OrderItem("亚克力立牌", 1),
            OrderItem("特殊效果色纸", 1),
            OrderItem("角色组合贴纸", 1),
        ))
        result = self.engine.evaluate(order)
        self.assertEqual([d.method for d in result.decisions], [FulfillmentMethod.DIRECT_FACTORY] * 3)

    def test_process_or_size_difference_prevents_accumulation(self) -> None:
        order = Order("O-005", (
            OrderItem("雷射小卡 55x85mm", 6),
            OrderItem("普通小卡 55x85mm", 6),
            OrderItem("雷射小卡 60x90mm", 6),
        ))
        result = self.engine.evaluate(order)
        self.assertEqual([d.method for d in result.decisions], [FulfillmentMethod.LEADER_SORT] * 3)
        self.assertEqual([d.aggregated_quantity for d in result.decisions], [6, 6, 6])
        rendered = result.render()
        self.assertIn("团长分拣", rendered)
        self.assertNotIn("备注：", rendered)

    def test_single_sticker_and_ambiguous_sticker(self) -> None:
        direct = self.engine.evaluate(Order("O-006", (OrderItem("单张裁切贴纸", 10),)))
        uncertain = self.engine.evaluate(Order("O-007", (OrderItem("角色贴纸", 1),)))
        self.assertEqual(direct.decisions[0].method, FulfillmentMethod.DIRECT_FACTORY)
        self.assertEqual(uncertain.decisions[0].method, FulfillmentMethod.NEEDS_CONFIRMATION)

    def test_silver_card_postcard_minimum_is_five(self) -> None:
        result = self.engine.evaluate(Order("O-008", (OrderItem("银卡纸明信片", 5),)))
        self.assertEqual(result.decisions[0].method, FulfillmentMethod.DIRECT_FACTORY)
        self.assertEqual(result.decisions[0].minimum_quantity, 5)

    def test_special_paper_types_use_their_own_minimums(self) -> None:
        order = Order("O-009", (
            OrderItem("珠光明信片", 10),
            OrderItem("银卡纸方卡", 5),
        ))
        result = self.engine.evaluate(order)
        self.assertEqual([d.method for d in result.decisions], [FulfillmentMethod.DIRECT_FACTORY] * 2)
        self.assertEqual([d.minimum_quantity for d in result.decisions], [10, 5])

    def test_equivalent_mm_and_cm_sizes_can_accumulate(self) -> None:
        order = Order("O-010", (
            OrderItem("雷射小卡 55x85mm", 5),
            OrderItem("雷射小卡 5.5x8.5cm", 5),
        ))
        result = self.engine.evaluate(order)
        self.assertEqual([d.method for d in result.decisions], [FulfillmentMethod.DIRECT_FACTORY] * 2)
        self.assertEqual([d.aggregated_quantity for d in result.decisions], [10, 10])
        rendered = result.render()
        self.assertIn("厂商直发", rendered)
        self.assertIn("备注：同组累计 10 张，达到起订量 10 张。", rendered)

    def test_reads_minimum_quantity_from_product_rule_config(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            rules_path = Path(directory) / "product_rules.json"
            rules_path.write_text(
                json.dumps(
                    {"product_types": {"小卡": {"minimum_quantities": {"default": 6}}}},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            engine = FulfillmentRuleEngine(rules_path=rules_path)

            result = engine.evaluate(Order("O-011", (OrderItem("测试小卡", 6),)))

        self.assertEqual(result.decisions[0].method, FulfillmentMethod.DIRECT_FACTORY)
        self.assertEqual(result.decisions[0].minimum_quantity, 6)

    def test_product_name_rule_overrides_product_type_minimum(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            rules_path = Path(directory) / "product_rules.json"
            rules_path.write_text(
                json.dumps(
                    {
                        "product_types": {"小卡": {"minimum_quantities": {"default": 10}}},
                        "product_name_rules": {
                            "特供小卡": {"minimum_quantities": {"default": 3}}
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            engine = FulfillmentRuleEngine(rules_path=rules_path)
            result = engine.evaluate(
                Order("O-012", (OrderItem("特供小卡", 3), OrderItem("普通小卡", 3)))
            )

        self.assertEqual(
            [decision.method for decision in result.decisions],
            [FulfillmentMethod.DIRECT_FACTORY, FulfillmentMethod.LEADER_SORT],
        )
        self.assertEqual(
            [decision.minimum_quantity for decision in result.decisions], [3, 10]
        )


if __name__ == "__main__":
    unittest.main()
