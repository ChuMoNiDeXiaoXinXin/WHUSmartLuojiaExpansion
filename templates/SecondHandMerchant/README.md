# templates/SecondHandMerchant

闲置商家端页面。

## 页面

| 文件 | 路由 | 作用 |
|---|---|---|
| `MerchantIndex2.html` | `/MerchantIndex2` | 闲置商家首页 |
| `Merchant2.html` | `/Merchant2` | 闲置商家“我的” |
| `ProductManagement2.html` | `/ProductManagement2` | 闲置商品管理 |
| `TakeOrders2.html` | `/TakeOrders2` | 闲置订单接单 |
| `MakeOrders2.html` | `/MakeOrders2` | 闲置订单管理、买卖双方确认 |
| `Messege2.html` | `/Messege2` | 闲置交易消息 |
| `SendMessageforMerchant2.html` | `/SendMessageforMerchant2` | 闲置订单消息 |
| `Appeal2.html` | `/Appeal2` | 闲置交易申诉 |

## 运行方式

闲置交易数据：

- `data/SecondHandProducts.json`
- `data/SecondHandOrders.json`
- `data/MoneyforMerchant.json`
- `data/Messages.json`

流程：

```text
发布闲置商品
→ 学生加入购物车并结算
→ 买家确认购买
→ 卖家确认出售
→ 双方选择配送方式
→ 待配送 / 自行协商
→ 配送员送达或双方自行完成
```

## 注意

- 默认情况下闲置交易由买卖双方确认。
- 只有双方都选择由配送员配送，订单才进入配送端待接单。
- 取消订单会退款并恢复库存。
