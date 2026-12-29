# DataProcess

`DataProcess` 存放本项目的 Flask 蓝图、业务逻辑、算法和 JSON 数据读写代码。

Flask 主入口 `app.py` 会导入并注册这里的蓝图。

## 模块说明

| 文件 | 作用 |
|---|---|
| `register.py` | 注册学生 / 商家 / 配送员，加入商家，加入配送员 |
| `UsersforStudents.py` | 学生“我的”页面、头像接口 |
| `UsersforMerchants.py` | 商家“我的”页面、商家资料 |
| `UsersforDelivery.py` | 配送员“我的”页面 |
| `Change.py` | 修改昵称、密码、头像、配送方式、配送区域、最大接单量 |
| `ChoosetheMerchant.py` | 商家分类页、全部商家页 |
| `ChoosetheMenu.py` | 商家菜单页 |
| `search.py` | 搜索店铺、菜品、闲置物品 |
| `recommandation.py` | 推荐商家（仅 4 位数字 id 商家可进入首页推荐） |
| `shoppingcar.py` | 购物车增删改查 |
| `CheckOrders.py` | 学生结算、跨学部费 / 天气补贴收取、预约时间、订单读取、商家接单 / 制作完成 / 拒单、费用预览 |
| `Reviews.py` | 订单评价、商家 / 配送员评分、评价汇总、2 小时 + 1 次修改限制、商家评分回写 |
| `SecondHandMerchant.py` | 闲置商品、闲置订单、买卖双方确认、闲置配送 |
| `AddressBook.py` | 学生地址簿、姓名 / 联系方式、当前地址选择 |
| `Messages.py` | 站内消息、订单消息、天气消息、未读数量 |
| `Appeals.py` | 申诉、复核、执行回写、配送失败自动申诉 |
| `MoneyForStudent.py` | 学生余额、充值、消费账单 |
| `MoneyForMerchant.py` | 商家余额、账单、提现、配送费计算 |
| `MoneyForDelivery.py` | 配送员余额、配送订单、接单、送达、配送失败 |
| `DeliveryData.py` | 配送员统一资料、在线状态、评分、准时率、超时统计、派单权重、强制休息 |
| `weather.py` | 天气中心：3 站抓取、60% 一致率、冻雨 / 大风 / 极端天气、4 位管理员确认、定时任务 |
| `businesshours.py` | 商家营业时间、是否营业、预约时间、首页推荐过滤 |
| `orderstatus.py` | 订单状态机、状态兼容、姓名 / 电话脱敏 |
| `DeliveryAlgorithm.py` | 基础配送时间、1 公里步行 / 1.6 公里骑行、高峰每单 30 分钟 |
| `mapprocess.py` | 校园地图数据、地址识别、路网距离、校园范围校验 |
| `Dispatch.py` | 多单合并配送调度、禁忌搜索、动态插入、高峰权重、每单 30 分钟高峰加时、平峰批次≤2 / 高峰批次≤1、派单权重 |
| `LuoJiaTime.py` | 珞珈时光地图、时间轴、3D 建筑体量数据接口 |
| `Admin.py` | 管理员工作台、统计、配送员与订单概览、调度概况 |
| `rename.py` | 术语迁移脚本（旧称统一为“配送员”） |
| `sweep.py` | 页面路由巡检脚本 |

## 运行方式

这些模块本身不单独启动，由 `app.py` 统一加载。

```bash
python app.py
```

每个蓝图在被注册后提供对应的页面路由和 API。

## 数据流

```text
用户请求
  ↓
app.py / Flask 蓝图
  ↓
DataProcess 业务模块
  ↓
data/*.json
```

## 关键依赖关系

- `CheckOrders.py` 使用 `shoppingcar.py`、`MoneyForStudent`、`MoneyForMerchant`、`SecondHandMerchant`、`DeliveryAlgorithm`、`mapprocess`、`AddressBook`、`businesshours`、`orderstatus`、`weather`
- `Reviews.py` 读取 `Menus.json` / `SecondHandOrders.json` 判断评价资格，回写 `Merchants.json`、`merchantrecommand.json`、`Delivery.json`
- `MoneyForDelivery.py` 使用 `DeliveryData`、`DeliveryAlgorithm`、`SecondHandMerchant`、`orderstatus`、`weather`
- `Dispatch.py` 使用 `DeliveryData`、`DeliveryAlgorithm`、`mapprocess`、`orderstatus`
- `LuoJiaTime.py` 使用 `mapprocess`
- `DeliveryAlgorithm.py` 使用 `mapprocess`、`DeliveryData`、`weather`
- `weather.py` 定时抓取天气，必要时通过 `Messages` 通知管理员和全体用户

## 测试

```bash
python -m unittest tests.test_appeals -q
python -m unittest tests.test_reviews -q
python -m unittest tests.test_recommendation -q
python -m unittest tests.testweather -q
python -m unittest tests.testdeliveryrules -q
python -m unittest tests.testdispatchpeak -q
python -m unittest tests.testtimeoutsimulation -q
python -m unittest tests.testbusinesshours -q
python -m unittest tests.testaddress -q
python -m unittest tests.testorderstatus -q
python -m unittest tests.testfeerules -q
python -m unittest tests.testpagejumps -q
python -m unittest tests.testregistration -q
python -m unittest tests.testrolescenarios -q
```

页面巡检：

```bash
python DataProcess/sweep.py
```

## 注意

- 所有业务数据仍写入项目根目录的 `data/`。
- 调试时如需备份代码，请使用独立临时目录，避免把 `.bak` 文件混入运行目录。
