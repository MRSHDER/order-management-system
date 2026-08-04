import unittest

from main import _format_remarks
from shipment_engine import FulfillmentMethod, ItemDecision, OrderItem


class MainFormattingTests(unittest.TestCase):
    def test_remarks_use_product_type_for_a_shared_minimum_group(self) -> None:
        decisions = (
            ItemDecision(
                item=OrderItem("cld·小卡", 5),
                method=FulfillmentMethod.DIRECT_FACTORY,
                reason="小卡同组累计达到起订量",
                aggregation_key=("小卡", (), None),
                aggregated_quantity=10,
                minimum_quantity=10,
            ),
            ItemDecision(
                item=OrderItem("gpt·小卡", 5),
                method=FulfillmentMethod.DIRECT_FACTORY,
                reason="小卡同组累计达到起订量",
                aggregation_key=("小卡", (), None),
                aggregated_quantity=10,
                minimum_quantity=10,
            ),
        )

        self.assertEqual(
            _format_remarks(decisions),
            ["备注：", "- 小卡类商品累计10张，达到起订量10张"],
        )


if __name__ == "__main__":
    unittest.main()
