# templates/Students

学生端页面。

## 页面

| 文件 | 路由 | 作用 |
|---|---|---|
| `SmartCanteenIndex.html` | `/smartcanteenIndex` | 学生首页、地址、推荐商家 |
| `ChoosetheMerchant.html` | `/choosethemerchant` | 分类商家 |
| `allMerchants.html` | `/allmerchants` | 全部商家、分类筛选 |
| `ChoosetheMenu.html` | `/menu/<merchant_id>` | 商家菜单、商家评分与最新评价 |
| `Search.html` | `/search` | 搜索店铺、菜品、闲置物品 |
| `AllIdleItems.html` | `/AllIdleItems` | 全部闲置物品 |
| `ShoppingCar.html` | `/ShoppingCar` | 购物车、费用预览、结算 |
| `MyMenu.html` | `/MyMenu` | 我的订单、我的评价入口 |
| `MyReviews.html` | `/MyReviews` | 我的评价：待评价、查看评价、2 小时内修改 1 次 |
| `MyAddress.html` | `/MyAddress` | 地址簿 |
| `Messages.html` | `/Messages` | 站内消息 |
| `SendMessageforStudent.html` | `/SendMessageforStudent` | 订单消息 |
| `users.html` | `/Student` | 学生“我的” |
| `ModifyNickname.html` | `/ModifyNickname` | 修改昵称 / 头像 |
| `ModifyPassword.html` | `/ModifyPassword` | 修改密码 |
| `MyBill.html` | `/MyBill` | 我的账单 |
| `Topup.html` | `/Topup` | 校园卡充值 |
| `CardAccount.html` | `/CardAccount` | 校园卡账户 |
| `MyAppeals.html` | `/MyAppeals` | 我的申诉 |
| `JointoMerchant.html` | `/JointoMerchant` | 加入商家 |
| `JointoDelivery.html` | `/JointoDelivery` | 加入配送员 |
| `LuoJiaTime.html` | `/LuoJiaTime` | 珞珈时光地图 / 时间轴 / 3D 建筑体量 |
| `list.md` | - | 学生端说明资料 |

## 运行方式

所有页面由 Flask 渲染，依赖 `static/` 下的 CSS 和 JS。

学生端的主要流程：

```text
首页 → 商家 / 搜索 / 闲置物品 → 购物车 → 结算 → 我的订单
“我的” → 地址簿 / 消息 / 珞珈时光 / 充值 / 申诉
```

## 注意

- 地址簿默认地址来自 `data/users.json`。
- 下单使用 `data/address.json` 中选中的地址。
- 订单送达后可评价商家和配送员，评价保存到 `data/reviews.json`。
- 文字评价最多 200 字，评价完成 2 小时内可在 `/MyReviews` 修改 1 次。
- `LuoJiaTime.html` 的数据来自 `DataProcess/LuoJiaTime.py` 和 `whu-campus-map/data/`。
