# data

项目所有业务数据、地图素材、协议和说明文件都保存在这里。

系统不使用数据库，运行过程中直接读写 JSON 文件。

> 仓库中的用户、订单、地址、余额等业务数据均为虚拟演示数据，不对应真实用户。

## 核心业务数据

| 文件 | 说明 |
|---|---|
| `users.json` | 用户、角色、默认地址、商家资料、配送资料 |
| `Merchants.json` | 商家展示信息、分类、地址、评分 |
| `foods.json` | 菜品数据 |
| `shoppingcar.json` | 购物车数据 |
| `Menus.json` | 普通餐饮订单 |
| `SecondHandProducts.json` | 闲置商品 |
| `SecondHandOrders.json` | 闲置订单 |
| `reviews.json` | 订单评价、商家 / 配送员评分 |
| `Messages.json` | 站内消息、订单消息 |
| `address.json` | 学生地址簿 |
| `Delivery.json` | 配送员资料、在线状态、评分、准时率、最大接单量 |
| `DeliveryWeather.json` | 天气抓取、提案、管理员确认结果 |

## 资金与账单

| 文件 | 说明 |
|---|---|
| `MoneyforStudent.json` | 学生余额 |
| `MoneyforMerchant.json` | 商家余额 |
| `MoneyforDelivery.json` | 配送员余额 |
| `BillforStudent.json` | 学生账单 |
| `BillforMerchant.json` | 商家账单 |
| `BillforDelivery.json` | 配送账单 |

## 推荐 / 其他数据

| 文件 | 说明 |
|---|---|
| `merchantrecommand.json` | 推荐商家 |
| `newmerchantlist.json` | 新商家列表 |
| `secondhand_banned_items.json` | 闲置交易禁售物品 |
| `appeals.json` | 申诉工单 |
| `appeal_effects.json` | 申诉执行回写 |
| `appeal_config.json` | 管理员、复核人、时限配置 |

## 地图与图片素材

| 文件 | 说明 |
|---|---|
| `WHUmap.pdf` | 校园边界参考，不再作为真实地图 |
| `KouQiangYiXueYuan.png` | 口腔医学院扩展地图 |
| `HongBo.png` | 弘博区域扩展地图 |
| `SanHuan.png` | 三环区域扩展地图 |
| `xx18.png`、`xx3.png`、`wl12.png` | 信息学部 / 珞珈广场西侧地图样例 |
| `wenli1.png` | 珞珈广场西侧样例 |
| `yxb.png` | 医学部地图样例 |
| `Changemap.png` | 地图变更参考 |
| `SchoolCard.png` | 校园卡图片 |

## 协议、规则与说明

- `UserAgreementfor*.md`
- `PrivacyPolicyfor*.md`
- `ReviewerManualfor*.md`
- `SecondHandTradingRules.md`
- `AppealAndReviewProcedure.md`
- `AppealAPI.md`
- `AgreementReviewReport.md`

## 地图构建产物

`whu-campus-map-next/` 保存原 whu-campus-map 的 Next.js 构建产物，当前 Flask 运行不依赖。

## 数据读写方式

- Python 模块直接使用 `json.load()` / `json.dump()`。
- 所有文件使用 UTF-8 编码。
- 修改数据前建议先备份 `data/`。
- 调试测试结束后应恢复业务 JSON，避免把测试订单、消息、余额留在正式数据中。

## 注意

`address.json` 中的默认地址来自 `users.json` 的 `address` 字段；默认地址不可删除。
