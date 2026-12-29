# templates/Merchants

普通商家端页面。

## 页面

| 文件 | 路由 | 作用 |
|---|---|---|
| `MerchantIndex.html` | `/merchantIndex` | 商家首页 / 工作台 |
| `Merchant.html` | `/Merchant` | 商家“我的” |
| `Makeorders.html` | `/Makeorders` | 商家订单管理 |
| `MerchantReviews.html` | `/MerchantReviews` | 我的评价：评分汇总、星级分布、评价列表 |
| `TakeOrders.html` | `/TakeOrders` | 接单页 |
| `MerchantBill.html` | `/MerchantBill` | 商家账单 |
| `Merchantdata.html` | `/Merchantdata` | 经营数据 |
| `MerchantSettings.html` | `/MerchantSettings` | 商家设置 |
| `MerchantMessage.html` | `/MerchantMessage` | 商家消息 |
| `SendMessageforMerchant.html` | `/SendMessageforMerchant` | 订单消息 |
| `WithdrawFundsforMerchant.html` | `/WithdrawFundsforMerchant` | 商家提现 |

## 运行方式

页面由 Flask 路由渲染，数据来自：

- `data/users.json`
- `data/Merchants.json`
- `data/Menus.json`
- `data/MoneyforMerchant.json`
- `data/BillforMerchant.json`
- `data/Messages.json`
- `data/reviews.json`

商家接单后，订单进入配送端可接单列表。

## 注意

- 商家 ID 可能与 `Merchants.json` 中的展示 ID 不完全一致，后端会兼容用户表。
- 商家接单、拒单接口位于 `DataProcess/CheckOrders.py`。
- 订单评价与评分接口位于 `DataProcess/Reviews.py`，商家评分会回写 `Merchants.json`。
