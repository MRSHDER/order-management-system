"""Local web interface for uploading and evaluating order files.

Run ``python web_app.py`` and open http://127.0.0.1:8000 in a browser.
"""

from __future__ import annotations

from email import policy
from email.parser import BytesParser
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
from typing import Iterable

from order_loader import LoadedOrders, load_orders_with_report
from shipment_engine import FulfillmentResult, FulfillmentRuleEngine, ItemDecision


HOST = "127.0.0.1"
PORT = 8000
_ALLOWED_SUFFIXES = frozenset({".csv", ".json"})


def render_results(loaded_orders: LoadedOrders, results: Iterable[FulfillmentResult]) -> str:
    """Render validated order results as safe HTML without changing any rules."""
    report = loaded_orders.report
    report_html = "".join(
        f"<li><strong>{escape(label)}：</strong>{escape(value)}</li>"
        for label, value in (
            ("输入文件", report.source_path.name),
            ("输入格式", report.input_format),
            ("已校验原始商品项", str(report.source_item_count)),
            ("合并后用户订单", str(report.order_count)),
            ("合并后商品项", f"{report.item_count}（合并 {report.merged_item_count} 项）"),
            ("校验结果", "通过"),
        )
    )
    order_html = "".join(_render_order(result) for result in results)
    return f"<section class=\"report\"><h2>订单加载校验报告</h2><ul>{report_html}</ul></section>{order_html}"


def _render_order(result: FulfillmentResult) -> str:
    direct = _render_section("厂商直发", result.direct_factory_items)
    remarks = _render_remarks(result.direct_factory_items)
    leader = _render_section("团长分拣", result.leader_sort_items)
    confirmation = _render_section("需要确认", result.confirmation_items)
    return (
        f"<section class=\"order\"><h2>用户：{escape(result.order_id)}</h2>"
        f"{direct}{remarks}{leader}{confirmation}</section>"
    )


def _render_section(title: str, decisions: tuple[ItemDecision, ...]) -> str:
    if not decisions:
        return f"<section><h3>{escape(title)}</h3><p class=\"empty\">无</p></section>"
    items = "".join(
        f"<li><span>{escape(decision.item.name)}</span><strong>×{decision.item.quantity}</strong></li>"
        for decision in decisions
    )
    return f"<section><h3>{escape(title)}</h3><ol>{items}</ol></section>"


def _render_remarks(decisions: tuple[ItemDecision, ...]) -> str:
    seen_groups: set[tuple[str | None, tuple[str, ...], str | None]] = set()
    remarks: list[str] = []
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
            f"<li>{escape(product_type)}类商品累计{decision.aggregated_quantity}张，"
            f"达到起订量{decision.minimum_quantity}张</li>"
        )
    return f"<section class=\"remarks\"><h3>备注</h3><ul>{''.join(remarks)}</ul></section>" if remarks else ""


class OrderWebHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self._send_html(_page())

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/upload":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            filename, content = _read_uploaded_order_file(self.headers, self.rfile)
            suffix = Path(filename).suffix.lower()
            if suffix not in _ALLOWED_SUFFIXES:
                raise ValueError("只支持 CSV 或 JSON 订单文件")
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temporary_file:
                temporary_file.write(content)
                temporary_path = Path(temporary_file.name)
            try:
                loaded_orders = load_orders_with_report(temporary_path)
                engine = FulfillmentRuleEngine()
                content = render_results(
                    loaded_orders, (engine.evaluate(order) for order in loaded_orders.orders)
                )
                self._send_html(_page(content=content))
            finally:
                temporary_path.unlink(missing_ok=True)
        except (KeyError, ValueError) as error:
            self._send_html(_page(error=str(error)), HTTPStatus.BAD_REQUEST)

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send_html(self, body: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def _read_uploaded_order_file(headers, stream) -> tuple[str, bytes]:
    """Read the ``order_file`` multipart field using Python's supported email parser."""
    content_type = headers.get("Content-Type", "")
    if not content_type.startswith("multipart/form-data"):
        raise ValueError("请求必须包含订单文件")
    try:
        content_length = int(headers["Content-Length"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("缺少有效的文件长度") from error
    message = BytesParser(policy=policy.default).parsebytes(
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode() + stream.read(content_length)
    )
    for part in message.iter_attachments():
        if part.get_param("name", header="content-disposition") == "order_file":
            filename = part.get_filename()
            if not filename:
                raise ValueError("请选择 CSV 或 JSON 订单文件")
            return filename, part.get_payload(decode=True) or b""
    raise ValueError("请选择 CSV 或 JSON 订单文件")


def _page(content: str = "", error: str = "") -> str:
    message = f"<p class=\"error\">{escape(error)}</p>" if error else ""
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>订单管理系统</title><style>
body {{ max-width: 900px; margin: 32px auto; padding: 0 18px; background:#f6f7fb; color:#1d2433; font:16px system-ui,sans-serif; }}
h1 {{ margin-bottom: 4px; }} .hint {{ color:#5f6775; }} form,.report,.order {{ background:#fff; border-radius:10px; padding:20px; margin:20px 0; box-shadow:0 1px 3px #0002; }}
button {{ margin-left:10px; padding:8px 14px; background:#2563eb; color:#fff; border:0; border-radius:6px; cursor:pointer; }}
h2 {{ border-bottom:2px solid #2563eb; padding-bottom:8px; }} h3 {{ margin-bottom:8px; }} li {{ padding:4px 0; }} ol li {{ display:flex; justify-content:space-between; gap:20px; }}
.error {{ background:#fee2e2; color:#991b1b; padding:12px; border-radius:6px; }} .empty {{ color:#6b7280; }} .remarks {{ background:#fffbeb; padding:1px 14px; border-radius:6px; }}
</style><body><h1>订单管理系统</h1><p class="hint">上传 CSV 或 JSON 订单文件，系统将在本机完成校验、合并与发货分类。</p>
<form action="/upload" method="post" enctype="multipart/form-data"><label>订单文件：<input type="file" name="order_file" accept=".csv,.json" required></label><button type="submit">上传并处理</button></form>{message}{content}</body></html>"""


def run_server() -> None:
    """Start the local-only web interface."""
    server = ThreadingHTTPServer((HOST, PORT), OrderWebHandler)
    print(f"订单网页界面已启动：http://{HOST}:{PORT}")
    print("按 Ctrl+C 停止服务。")
    server.serve_forever()


if __name__ == "__main__":
    run_server()
