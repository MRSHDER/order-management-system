# 同人谷开团发货判断规则引擎

第一阶段为纯 Python 规则引擎：不含网页界面，不调用 AI 或外部 API。

## 运行示例

```powershell
python main.py
```

## 本地网页界面

不需要安装额外依赖。在项目目录运行：

```powershell
python web_app.py
```

也可以直接双击项目目录中的 `启动订单网页.bat`，无需记忆终端命令。

浏览器打开 `http://127.0.0.1:8000`，选择 CSV 或 JSON 订单文件并点击“上传并处理”。文件只在本机临时处理，不会上传到互联网；截图识别和 API 接入尚未启用。

可直接打开并另存 [data/订单导入模板.csv](data/订单导入模板.csv) 填写订单。保留首行 `用户名,商品名,数量`，将示例行替换为真实订单；数量必须是大于 0 的整数，例如 `3`。

## 运行测试

```powershell
python -m unittest -v
```

## 订单输入格式

订单加载层会按文件扩展名读取 CSV 或 JSON，并统一转换为 `Order` / `OrderItem` 后再交给发货引擎；发货规则不依赖输入来源。CSV 继续使用 `用户名`、`商品名`、`数量` 三列。JSON 使用以下本地文件结构：

```json
{
  "orders": [
    {
      "username": "用户A",
      "items": [
        {"name": "cld·小卡", "quantity": 1}
      ]
    }
  ]
}
```

同一用户的同名商品会和 CSV 输入一样自动合并。当前只支持本地 CSV/JSON 文件，不接入 API。

加载成功后，`load_orders_with_report()` 会返回统一订单及校验报告，报告包含输入格式、已校验原始商品项、合并后的订单/商品项数量和校验结果。数量必须为大于 0 的整数；例如 `十张`、`1.0` 不会被猜测或自动转换，错误会定位到 CSV 行号与字段，或 JSON 的订单/商品项与字段。

## 商品规则配置

商品发货方式和起订量定义在 [data/product_rules.json](data/product_rules.json)。可在不修改 Python 代码的情况下调整：

- `fulfillment_method`：商品类型的固定发货方式；当前使用“厂商直发”。
- `minimum_quantities`：起订量；`default` 为默认值，`single` 用于单张裁切贴纸。
- `product_name_rules`：按完整商品名匹配的特殊规则，优先于 `product_types`，可使用相同字段覆盖该商品类型的发货方式或起订量。

匹配优先级为：库存/现货、完整商品名特殊规则、商品类型规则、套装、贴纸形态确认、同组累计起订量、无法识别确认。未配置固定发货方式的商品类型仍按既有规则进入同组累计与起订量判断；库存、套装和商品名称解析规则仍由引擎处理。

## 使用方式

```python
from shipment_engine import FulfillmentRuleEngine, Order, OrderItem

order = Order("O-001", (
    OrderItem("A角色小卡", 3),
    OrderItem("B角色生日小卡", 4),
    OrderItem("C角色小卡", 5),
))
result = FulfillmentRuleEngine().evaluate(order)
print(result.render())
```

引擎只在传入的一个 `Order` 内累计，并按“商品类型 + 工艺 + 尺寸”分组。输出始终保留每条原始商品名称和购买数量；累计数量仅作为判定备注，不会成为新的输出商品行。

`OrderItem.inventory_info` 只要有明确库存信息（包括 0），即视为库存已知，按“现货优先”进入团长分拣；不应传入库存信息时请保持为 `None`。
