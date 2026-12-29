# templates/Deliveries

配送员端页面。

## 页面

| 文件 | 路由 | 作用 |
|---|---|---|
| `DeliveryIndex.html` | `/deliveryIndex` | 配送工作台：可接单、配送中、已完成、收益；底部「订单」滚动到订单大厅 |
| `Delivery.html` | `/Delivery` | 配送员“我的”：资料、状态、最大接单量、返回闲置物品商家端 |
| `OrdersforDelivery.html` | - | 未启用；配送订单统一在 `/deliveryIndex` 的订单大厅查看 |
| `Revenue.html` | `/Revenue` | 配送收益 |
| `DeliveryMessage.html` | `/DeliveryMessage` | 配送消息 |
| `SendMessageforDelivery.html` | `/SendMessageforDelivery` | 订单消息 |
| `Changes.html` | `/Changes` | 修改头像 |

## 运行方式

配送端数据来源：

- `data/Delivery.json`：配送员资料、在线状态、评分、准时率、最大接单量
- `data/Menus.json`：普通订单
- `data/SecondHandOrders.json`：闲置配送订单
- `data/BillforDelivery.json`：配送账单
- `data/MoneyforDelivery.json`：配送员余额
- `data/DeliveryWeather.json`：天气与加时

配送流程：

```text
配送员上线
→ 查看待接单
→ 接单
→ 配送中
→ 确认送达
→ 写入配送账单和配送员收益
```

接单时会校验：

- 是否在线
- 是否达到最大接单量
- 是否步行跨学部
- 暴雨期间步行限制

## 注意

- 配送员「我的」页在账号同时拥有 `student` / `merchant` 角色时，会显示「返回学生端」「返回闲置物品商家端」入口。
- 商家入口切换到 `merchant` 角色后进入 `/MerchantIndex2`，即闲置物品商家工作台。
- 身份切换统一调用 `POST /api/switch_role`，服务端会校验角色归属。
- 配送端订单 ETA 来自 `DeliveryAlgorithm.py`。
- 多单合并调度建议由 `DataProcess/Dispatch.py` 提供。
- 配送员资料统一保存在 `data/Delivery.json`。
