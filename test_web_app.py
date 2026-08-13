import unittest
from pathlib import Path

from order_loader import LoadedOrders, OrderLoadReport
from order_models import Order, OrderItem
from shipment_engine import FulfillmentRuleEngine
from web_app import render_results


class WebAppTests(unittest.TestCase):
    def test_renders_report_and_fulfillment_results(self) -> None:
        order = Order("用户A", (OrderItem("cld·小卡", 10),))
        loaded_orders = LoadedOrders(
            (order,),
            OrderLoadReport(Path("orders.csv"), "CSV", 1, 1, 1),
        )

        page = render_results(loaded_orders, (FulfillmentRuleEngine().evaluate(order),))

        self.assertIn("订单加载校验报告", page)
        self.assertIn("用户：用户A", page)
        self.assertIn("厂商直发", page)
        self.assertIn("小卡类商品累计10张，达到起订量10张", page)


if __name__ == "__main__":
    unittest.main()
