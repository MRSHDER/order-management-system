import csv
import json
import tempfile
import unittest
from pathlib import Path

from order_loader import evaluate_orders, load_orders, load_orders_with_report
from order_models import Order


class OrderLoaderTests(unittest.TestCase):
    def test_merges_identical_products_for_the_same_user(self) -> None:
        orders = self._load_rows(
            [
                ("用户A", "cld·小卡", 1),
                ("用户A", "cld·小卡", 1),
                ("用户A", "cld·小卡", 1),
            ]
        )

        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0].order_id, "用户A")
        self.assertEqual([(item.name, item.quantity) for item in orders[0].items], [("cld·小卡", 3)])

    def test_does_not_merge_different_users_or_products(self) -> None:
        orders = self._load_rows(
            [
                ("用户A", "cld·小卡", 1),
                ("用户A", "另一商品", 2),
                ("用户B", "cld·小卡", 3),
                ("用户A", "cld·小卡", 4),
            ]
        )

        self.assertEqual(
            [(order.order_id, [(item.name, item.quantity) for item in order.items]) for order in orders],
            [
                ("用户A", [("cld·小卡", 5), ("另一商品", 2)]),
                ("用户B", [("cld·小卡", 3)]),
            ],
        )

    def test_passes_merged_item_to_fulfillment_engine(self) -> None:
        engine = _RecordingEngine()

        with tempfile.TemporaryDirectory() as directory:
            evaluate_orders(
                self._write_rows(
                    [
                        ("用户A", "cld·小卡", 1),
                        ("用户A", "cld·小卡", 1),
                        ("用户A", "cld·小卡", 1),
                    ],
                    Path(directory),
                ),
                engine,
            )

        self.assertEqual(
            [(order.order_id, [(item.name, item.quantity) for item in order.items]) for order in engine.orders],
            [("用户A", [("cld·小卡", 3)])],
        )

    def test_loads_and_merges_json_orders_into_the_shared_order_model(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._write_json_orders(
                {
                    "orders": [
                        {
                            "username": "用户A",
                            "items": [
                                {"name": "cld·小卡", "quantity": 1},
                                {"name": "cld·小卡", "quantity": 2},
                                {"name": "另一商品", "quantity": 1},
                            ],
                        },
                        {"username": "用户B", "items": [{"name": "cld·小卡", "quantity": 1}]},
                    ]
                },
                Path(directory),
            )
            orders = load_orders(path)

        self.assertTrue(all(isinstance(order, Order) for order in orders))
        self.assertEqual(
            [(order.order_id, [(item.name, item.quantity) for item in order.items]) for order in orders],
            [
                ("用户A", [("cld·小卡", 3), ("另一商品", 1)]),
                ("用户B", [("cld·小卡", 1)]),
            ],
        )

    def test_passes_json_orders_to_fulfillment_engine(self) -> None:
        engine = _RecordingEngine()
        with tempfile.TemporaryDirectory() as directory:
            path = self._write_json_orders(
                {"orders": [{"username": "用户A", "items": [{"name": "cld·小卡", "quantity": 3}]}]},
                Path(directory),
            )
            evaluate_orders(path, engine)

        self.assertEqual(
            [(order.order_id, [(item.name, item.quantity) for item in order.items]) for order in engine.orders],
            [("用户A", [("cld·小卡", 3)])],
        )

    def test_returns_validation_report_after_successful_load(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._write_rows(
                [("用户A", "cld·小卡", 1), ("用户A", "cld·小卡", 2)],
                Path(directory),
            )
            loaded_orders = load_orders_with_report(path)

        self.assertEqual(loaded_orders.report.input_format, "CSV")
        self.assertEqual(loaded_orders.report.source_item_count, 2)
        self.assertEqual(loaded_orders.report.order_count, 1)
        self.assertEqual(loaded_orders.report.item_count, 1)
        self.assertEqual(loaded_orders.report.merged_item_count, 1)
        self.assertIn("校验结果：通过", loaded_orders.report.render())

    def test_csv_quantity_error_names_row_and_field_without_conversion(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._write_rows([("用户A", "cld·小卡", "十张")], Path(directory))

            with self.assertRaisesRegex(
                ValueError, r"CSV 第 2 行，字段「数量」的值无效：'十张'；必须是整数"
            ):
                load_orders(path)

    def test_json_quantity_error_names_item_and_field_without_conversion(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._write_json_orders(
                {"orders": [{"username": "用户A", "items": [{"name": "cld·小卡", "quantity": "1.0"}]}]},
                Path(directory),
            )

            with self.assertRaisesRegex(
                ValueError, r"JSON 第 1 个订单、第 1 个商品项，字段「quantity」的值无效：'1.0'；必须是整数"
            ):
                load_orders(path)

    def _load_rows(self, rows: list[tuple[str, str, int]]):
        with tempfile.TemporaryDirectory() as directory:
            path = self._write_rows(rows, Path(directory))
            return load_orders(path)

    @staticmethod
    def _write_rows(rows: list[tuple[str, str, object]], directory: Path) -> Path:
        path = directory / "orders.csv"
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["用户名", "商品名", "数量"])
            writer.writerows(rows)
        return path

    @staticmethod
    def _write_json_orders(payload: dict[str, object], directory: Path) -> Path:
        path = directory / "orders.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path


class _RecordingEngine:
    def __init__(self) -> None:
        self.orders = []

    def evaluate(self, order):
        self.orders.append(order)
        return order


if __name__ == "__main__":
    unittest.main()
