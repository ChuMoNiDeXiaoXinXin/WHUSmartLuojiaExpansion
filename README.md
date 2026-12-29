# 智慧珞珈点餐与购物系统

这是一个基于 Flask + JSON 数据文件的校园点餐、闲置交易、配送调度、地址簿和校园地图综合系统。

项目不依赖数据库，业务数据直接保存在 `data/*.json` 中，适合课程设计、原型演示和本地联调。

> 仓库中的用户、订单、地址、余额等业务数据均为虚拟演示数据，不对应真实用户。
> 本项目是课程 / 原型项目，不建议直接作为生产环境使用。

---

## 1. 技术栈

- Python 3
- Flask
- flask-cors
- requests
- Jinja2 模板
- 原生 HTML / CSS / JavaScript
- Leaflet（2D 校园地图）
- 高德地图瓦片
- Three.js（原 whu-campus-map 三维模型源码，当前运行逻辑已迁移到 Flask）

安装依赖：

```bash
pip install -r requirements.txt
```

---

## 2. 启动方式

在项目根目录执行：

```bash
python app.py
```

默认地址：

```text
http://127.0.0.1:5000
```

可以通过环境变量调整启动参数，也可以复制 `.env.example` 为 `.env` 后修改：

```text
FLASK_SECRET_KEY=change-me-to-a-random-string
FLASK_DEBUG=0
FLASK_HOST=127.0.0.1
FLASK_PORT=5000
```

`.env` 已被 `.gitignore` 忽略，不要提交。

> `node_modules/` 和 `data/whu-campus-map-next/` 是原 whu-campus-map 的依赖和构建产物，当前 Flask 页面运行不需要它们，也不会提交到 Git。

---

## 3. 测试账号

`data/users.json` 中预置了虚拟演示账号：

| 身份 | 账号 | 密码 |
|---|---|---|
| 学生 | `2020312119038` | `abcdef` |
| 普通商家 | `3003` | `123456` |
| 配送员 | `2019312118037` | `1@3456` |
| 管理员 / 闲置商家 / 配送员 | `2019602112506` | `123456` |

以上账号仅用于本地演示。账号可同时拥有多个角色，登录后通过 `session['roles']` 切换。

---

## 4. 项目目录

```text
CanteenTakeout/
├─ app.py                  Flask 主入口、登录、角色切换、首页路由
├─ README.md               总说明文档
├─ requirements.txt        Python 依赖
├─ .env.example            环境变量示例
├─ data/                   业务 JSON 数据和地图素材
├─ DataProcess/            Flask 蓝图与业务模块
├─ templates/              Jinja2 页面模板
├─ static/                 静态 CSS、JS 和图片
├─ tests/                  回归测试
└─ whu-campus-map/         校园地图数据、文档和原 Next 页面源码
```

---

## 5. 整体运行逻辑

### 5.1 应用启动

启动 `app.py` 时会：

1. 创建 Flask 应用。
2. 注册 `DataProcess` 中的全部蓝图。
3. 生成推荐商家数据。
4. 启动页面和 API 服务。

主要蓝图：

```text
register_bp             注册 / 加入商家 / 加入配送员
student_bp              学生“我的”页面
merchant_bp             商家“我的”页面
orders_merchant_bp      商家订单
data_merchant_bp        商家数据
money_merchant_bp       商家资金
money_delivery_bp       配送员资金与配送订单
secondhand_bp           闲置交易
delivery_bp             配送员页面
change_bp               昵称、密码、配送资料
money_bp                学生资金
messages_bp             站内消息与订单消息
appeal_bp               申诉与复核
delivery_algorithm_bp   配送算法、天气确认
luojiatime_bp           珞珈时光地图与时间轴
address_bp              学生地址簿
dispatch_bp             多单合并调度
admin_bp                管理员工作台
```

### 5.2 登录与角色

- 登录页：`/login`
- 登录接口：`POST /login_submit`
- 登录账号限制：4～13 位数字
- 角色切换：`POST /api/switch_role`
- 同时拥有学生和管理员角色时，优先进入学生端
- 13 位学生账号可以在已分配角色之间切换
- 非 13 位账号只能保持当前角色

用户可以有多个身份：

- `student`
- `merchant`
- `delivery`
- `admin`

系统根据当前角色进入：

```text
管理员 → /adminIndex
学生   → /smartcanteenIndex
商家   → /merchantIndex
配送员 → /deliveryIndex
```

### 5.2.1 管理员模块

管理员身份统一取当前 session 的 `admin` 角色：

```python
'admin' in session.get('roles', [])
```

管理员账号需要在其 `data/users.json` 的 `roles` 中包含 `admin`。

入口：

```text
/adminIndex
```

管理员工作台提供：

- 用户、学生、商家、配送员数量
- 普通订单、闲置订单、消息、申诉统计
- 当前天气、天气待确认消息
- 配送员在线状态
- 最近订单
- 调度概况
- 申诉处理台入口
- 天气确认入口
- 其他身份入口（学生端 / 闲置物品商家端 / 配送端）

管理员主界面不再保留返回按钮；有其它角色的账号可从工作台直接跳转到对应端，
其中商家身份统一跳转到闲置物品商家主页 `/MerchantIndex2`。

管理员相关页面：

```text
/adminIndex
/Admin/AppealDesk
/Admin/AppealEffects
/Admin/DeliveryWeather
```

### 5.3 学生点餐流程

1. 学生进入首页 `/smartcanteenIndex`。
2. 首页显示当前选中地址、推荐商家。
   - 只有 4 位数字 id 的商家可以进入推荐
   - 13 位学生账号创建的闲置商家不会出现在首页推荐和推荐轮播中
   - 「闲置物品」分类的店铺，如果没有任何**可购买**商品（已上架、库存 > 0、
     且没有被未完成订单占用），不会出现在 `/allmerchants`、分类页和搜索结果里，
     直接访问 `/menu/<id>` 也会返回 404；补上商品后自动恢复展示
   - 上面这条只拦顾客：店主本人（`session['id']` 等于店铺 id）和当前身份带 `admin`
     的账号仍可打开该菜单页预览，但店铺同样不会出现在列表和搜索里
3. 点击商家进入菜单，加入购物车。
4. 购物车页面 `/ShoppingCar`：
   - 读取购物车商品
   - 请求费用预览
   - 显示商品金额、跨学部配送费、天气补贴
   - 配送费由商家承担，不向学生收取
5. 结算时后端按当前选中地址创建订单：
   - 写入 `data/Menus.json`
   - 写入消费账单
   - 给商家入账
   - 清空购物车
6. 学生可以在 `/MyMenu` 查看订单。

### 5.4 地址簿流程

1. 学生从「我的 → 我的地址」进入 `/MyAddress`。
2. 默认地址来自 `data/users.json` 的 `address`，姓名 / 联系方式来自账户资料。
3. 地址记录保存在 `data/address.json`，每条地址包含地址、收货人姓名、联系方式。
4. 支持新增、编辑、删除、选择当前地址；默认地址、默认姓名和默认联系方式不可修改、不可删除。
5. 首页和下单使用当前选中地址；订单会保存下单时的收货人、地址和电话快照。
6. 打印订单时收货人与电话自动脱敏，例如 `王*茜`、`135****4673`。

### 5.5 商家接单流程

1. 商家在 `/merchantIndex` 或订单页查看订单。
2. 商家接单后，订单状态变为「商家制作中」。
3. 配送端待接单列表出现该订单，配送员接单后变为「运输中」。
4. 商家可查看收入、账单、提现。
5. 商家在 `/MerchantSettings` 设置营业时间；首页推荐只显示当前营业中的商家。
6. 学生购买非营业时间商家的商品时，必须在购物车选择预约时间，订单会保存预约时间。

订单状态机（`DataProcess/orderstatus.py`）：

```text
待结算 → 等待商家接单 → 商家制作中 → 等待配送员接单 → 运输中 → 已完成
待结算 → 等待商家接单 → 商家已拒绝
待结算 → 等待商家接单 → 商家制作中 → 等待配送员接单 → 运输中 → 配送失败（进入申诉流程）
```

### 5.5.1 订单评价与评分

学生订单完成后，`/MyMenu` 只保留「我的评价」入口，不再在订单卡片上展示评价。
待评价订单、已评价内容和修改操作统一进入单独页面：

```text
/MyReviews
```

评价内容：

- 商家评分：1～5 星（必填）
- 配送评分：1～5 星（订单有配送员时填写）
- 快速标签：味道好、分量足、配送快等
- 文字评价：最多 200 字
- 匿名评价
- 评价完成 2 小时内可修改，且每条评价只能修改 1 次
- 超过 2 小时或已经修改过 1 次，不可再修改

商家 / 配送员查看评价时，只能看到匿名化账号：

```text
前 3 位 + ****** + 最后 1 位
例：2020312119038 → 202******8
```

匿名评价显示为「匿名用户」。

评价资格：

```text
普通订单：配送状态为 delivered
闲置订单：买卖双方均已确认 / 交易完成
已取消订单：不可评价
```

评价数据：

```text
data/reviews.json
```

评价接口：

```text
GET  /api/reviews/order/<order_id>?merchantId=...
POST /api/reviews/order/<order_id>
GET  /api/reviews/pending
GET  /api/reviews/mine
GET  /api/reviews/merchant/<merchant_id>
GET  /api/reviews/rider/<rider_id>
GET  /MyReviews
```

评分回写：

- 商家平均分回写 `data/Merchants.json`，并同步 `data/merchantrecommand.json`
- 配送员平均分回写 `data/Delivery.json`
- 商家可在 `/MerchantReviews` 查看评分汇总、星级分布和评价列表
- 学生可在 `/MyReviews` 查看自己的全部评价，并在 2 小时内修改 1 次
- 学生端商家菜单会展示商家评分和最新评价

### 5.6 配送与调度流程

配送端：

```text
/ deliveryIndex   配送工作台
/ Delivery        配送员“我的”
```

配送工作台底部「订单」入口会滚动到订单大厅，不再跳转未启用的订单页面。

配送员「我的」页会根据账号全部角色显示：

- 有 `student` 角色：返回学生端
- 有 `merchant` 角色：返回闲置物品商家端 `/MerchantIndex2`
- 有 `admin` 角色：进入管理员端

配送端接口：

```text
/api/delivery/available       可接订单
/api/delivery/accept          接单
/api/delivery/ongoing         配送中订单
/api/delivery/orders/complete 完成配送
/api/delivery/orders/fail     上报配送失败并进入申诉
/api/delivery/profile         配送员资料
/api/delivery/status          在线/休息状态
/api/delivery/weather         当前天气与配送影响
```

配送算法：

- `DeliveryAlgorithm.py`
  - 基础配送时间 12 分钟
  - 每增加 200 米：骑行 +1 分钟，步行 +3 分钟
  - 步行最远 1 公里，取消学部限制
  - 骑行跨学部距离按 1.6 公里计算
  - 同一学部骑行超过 1.6 公里加时 5 分钟
  - 已取消同目的地合并规则，每单独立计算加时
  - 高峰时段每单基础加时 30 分钟
  - 最大接单量、暴雨步行限制

配送费与超时：

- 配送费由商家收入承担，不向学生收取
- 学生支付 = 货款 + 跨学部配送费 + 天气补贴
- 商家收入 = 货款 − 配送费
- 配送员收入 = 配送费 + 跨学部配送费 + 天气补贴
- 每天前 3 个「超时不超过 3 分钟」的订单免罚，也不计入超时单
- 超时 3 分钟以上的订单降低配送员评分与准时率
- 一天累计 4 单超时后，从次日起连续 7 天降低派单权重，可叠加
- 22:30 至次日 06:30 强制休息；06:30 后进入配送端自动上线

调度算法：

- `Dispatch.py`
  - 待派订单聚类
  - 贪心最近邻初始路线
  - 禁忌搜索路径优化
  - 新订单动态插入
  - 局部重调度
  - 时间 / 距离 / 顺路度 / 负载 / 服务质量综合评分
  - 高峰时段加时：
    - 11:35～12:40
    - 17:00～18:00
  - 高峰期使用独立权重（时间权重提高、距离权重降低）
  - 高峰基础加时：每单 +30 分钟，并计入承诺送达时间
  - 默认调度配送窗口 90 分钟，高峰订单在窗口上再加每单 30 分钟
  - 为降低超时：平峰单批次最多 2 单，高峰单批次最多 1 单
  - 调度计划返回 `peakAdaptation`，明确标记高峰适配是否启用

调度接口：

```text
GET /api/dispatch/plan
GET /api/dispatch/suggest?orderId=订单号
GET /api/delivery/dispatch/plan
GET /api/delivery/dispatch/suggest?orderId=订单号
```

当前高峰适配基准模拟：

```text
场景：500 单 / 50 条路线 / 200 名配送员
高峰订单：246 单
配送批次：375
已分配订单：500
未分配订单：0
计入超时订单：0 / 500
触发降权配送员：0 / 200
平均接菜→送达：22.0 分钟
高峰接菜→送达平均：15.5 分钟
平峰接菜→送达平均：28.3 分钟
平均下单→送达：55.2 分钟
```

### 5.7 闲置交易流程

闲置商家：

```text
/MerchantIndex2       闲置商家首页
/Merchant2            闲置商家“我的”
/ProductManagement2   商品管理
/TakeOrders2          接单
/MakeOrders2          订单管理
```

学生：

```text
/AllIdleItems         全部闲置物品
```

流程：

1. 闲置商家发布商品。
2. 学生加入购物车并结算。
3. 生成 `data/SecondHandOrders.json` 订单。
4. 买家确认购买。
5. 卖家确认出售。
6. 双方都选择由配送员配送时，订单进入待配送。
7. 配送员接单并完成配送。
8. 取消订单时退款并恢复库存。

### 5.8 消息流程

消息页面：

```text
/Students/Messages.html
/Merchants/MerchantMessage.html
/SecondHandMerchant/Messege2.html
/Deliveries/DeliveryMessage.html
```

订单消息页面：

```text
/SendMessageforStudent
/SendMessageforMerchant
/SendMessageforMerchant2
/SendMessageforDelivery
```

消息保存到：

```text
data/Messages.json
```

按 `student / merchant / delivery` 角色隔离未读状态。

### 5.9 珞珈时光

入口：

```text
学生“我的” → 珞珈时光
/LuoJiaTime
```

功能：

- 校园地图
- POI 分类筛选
- 地点搜索
- 点击点位查看信息
- 3D 建筑体量示意叠加在原校园地图底图上
- 珞珈时光轴
- 经典建筑卡片

数据来源：

```text
whu-campus-map/data/poi.ts
whu-campus-map/data/buildings.ts
whu-campus-map/data/timeline.ts
whu-campus-map/data/geo.ts
```

运行时读取逻辑在：

```text
DataProcess/mapprocess.py
DataProcess/LuoJiaTime.py
```

### 5.10 天气与管理员确认

天气中心统一在 `DataProcess/weather.py`：

- 每天 00:10 起，每 20 分钟抓取一次
- 至少从 3 个天气网站抓取：Open-Meteo、wttr.in、MET Norway
- 某一时刻同类天气频率达到 60% 以上时，判定为该天气
- 雨天、冻雨需要 4 位管理员确认；出现雨天或冻雨时向管理员发送确认消息
- 体感温度、大风、特大暴雨由系统自动判定，管理员不能修改
- 管理员完成天气判定后 40 分钟内，拥有管理员身份的配送员不能接单

天气影响：

```text
冻雨：加时 10 分钟，加配送费 4 元
大风 3～5 级：加时 3 分钟，加配送费 1 元
大风 6～8 级：加时 5 分钟，加配送费 3 元
8 级以上大风或特大暴雨：学生不可下单，配送员送完剩余订单后强制休息
体感温度：35～37℃ +10 分钟 / ¥2；37～39℃ +20 分钟 / ¥3；39℃以上 +30 分钟 / ¥5
```

学生端、商家端、配送端、管理员端首页均展示当前天气与配送影响。

管理员确认页面：

```text
/Admin/DeliveryWeather
```

### 5.11 申诉与复核

页面：

```text
/MyAppeals
/Admin/AppealDesk
/Admin/AppealEffects
```

相关数据：

```text
data/appeals.json
data/appeal_config.json
data/appeal_effects.json
```

回归测试：

```bash
python tests/run.py tests.test_appeals -q
python tests/run.py tests.test_reviews -q
```

---

## 6. 数据文件

主要业务数据：

| 文件 | 用途 |
|---|---|
| `data/users.json` | 用户、角色、默认地址、商家资料、配送资料 |
| `data/Merchants.json` | 商家展示信息 |
| `data/Menus.json` | 普通餐饮订单 |
| `data/shoppingcar.json` | 购物车 |
| `data/SecondHandProducts.json` | 闲置商品 |
| `data/SecondHandOrders.json` | 闲置订单 |
| `data/reviews.json` | 订单评价、商家 / 配送员评分 |
| `data/Messages.json` | 站内消息 |
| `data/address.json` | 学生地址簿 |
| `data/Delivery.json` | 配送员资料、状态、评分、准时率、最大接单量 |
| `data/DeliveryWeather.json` | 天气抓取、提案、管理员确认 |
| `data/MoneyforStudent.json` | 学生余额 |
| `data/MoneyforMerchant.json` | 商家余额 |
| `data/MoneyforDelivery.json` | 配送员余额 |
| `data/BillforStudent.json` | 学生账单 |
| `data/BillforMerchant.json` | 商家账单 |
| `data/BillforDelivery.json` | 配送账单 |
| `data/foods.json` | 菜品数据 |
| `data/appeals.json` | 申诉数据 |

地图和说明文件：

- `data/WHUmap.pdf`：校园边界参考
- `data/KouQiangYiXueYuan.png`、`HongBo.png`、`SanHuan.png`：扩展地图
- `whu-campus-map/data/*.ts`：真实 POI、建筑、路网、时间轴

---

## 7. 测试

运行全部回归测试：

```bash
python tests/run.py
```

> `tests/run.py` 会把项目复制到系统临时目录再跑测试，仓库里的 `data/`、
> `static/Images` 不会被改动。若直接用 `python -m unittest discover -s tests -q`，
> 测试会写进仓库数据文件，跑完用 `git checkout -- data/` 还原。

也可以单独运行：

```bash
python tests/run.py tests.test_appeals -q
python tests/run.py tests.test_reviews -q
python tests/run.py tests.test_recommendation -q
python tests/run.py tests.testweather -q
python tests/run.py tests.testdeliveryrules -q
python tests/run.py tests.testdispatchpeak -q
python tests/run.py tests.testtimeoutsimulation -q
python tests/run.py tests.testbusinesshours -q
python tests/run.py tests.testaddress -q
python tests/run.py tests.testorderstatus -q
python tests/run.py tests.testfeerules -q
python tests/run.py tests.testpagejumps -q
python tests/run.py tests.testregistration -q
python tests/run.py tests.testrolescenarios -q
```

新增的回归测试覆盖：

- 3 个天气网站 60% 一致率、冻雨 / 大风效果、4 位管理员确认与 40 分钟冷却
- 步行 1 公里限制、骑行跨学部 1.6 公里、同部门超 1.6 公里加时、每单独立计算
- 300 个随机时间订单 + 21 名配送员的超时、免罚、评分与派单权重叠加
- 500 单 / 50 条路线 / 200 名配送员的高峰期 Dispatch 适配，高峰每单 +30 分钟
- 超时目标验证：计入超时订单 ≤1%、触发降权配送员 ≤1%
- 当前基准模拟：375 个配送批次，0 单计入超时，0 名配送员触发降权
- 接菜→送达平均 22.0 分钟；下单→送达平均 55.2 分钟
- 营业时间、预约时间、首页推荐过滤
- 地址姓名 / 联系方式、默认地址不可修改、订单打印脱敏
- 配送费分摊：学生不付配送费、商家收入扣配送费、配送员收入含配送费
- 全站页面跳转、注册与加入商家 / 配送员
- 11 种角色组合（8 种学生组合 + 仅商家 + 仅配送员 + 仅管理员）

术语迁移脚本：

```bash
python DataProcess/rename.py
```

页面巡检脚本：

```bash
python DataProcess/sweep.py
```

手动检查页面：

```text
/smartcanteenIndex
/Student
/MyAddress
/LuoJiaTime
/ShoppingCar
/MyMenu
/MyReviews
/menu/3001
/MerchantReviews
/adminIndex
/Delivery
```

---

## 8. 注意事项

1. 项目使用 JSON 文件存储数据，调试时请先备份 `data/`。
2. `node_modules/` 和 `static/chunks/` 等目录是原 Next.js 项目的依赖或构建产物，Flask 运行不依赖它们。
3. `whu-campus-map/` 中的 `3d / map / timeline / page.tsx` 是保留的页面源码，当前实际功能由 `DataProcess/LuoJiaTime.py` 提供。
4. 地图坐标来自 WGS84，展示在高德底图时会转换为 GCJ-02。
5. 地址、天气、调度等演示数据均可通过对应 JSON 文件或接口调整。
6. 项目使用 Flask 开发服务器和 JSON 文件存储，适合演示，不适合高并发生产环境。
7. 线上部署时请关闭 `debug`，使用 Gunicorn / Waitress 等 WSGI 服务器。

### 8.1 仅保留为想法的功能（未写入代码）

以下内容仅为后续产品设想，当前代码中没有实现：

- 根据学生课程表自动设置强制休息：下午 14 点有课时 13:20 停止接单并休息到 17:00；
  晚上 18:30 有课时 17:40 停止接单并休息到 21:20；早上 8 点有课时强制休息延长到 10:00。
- 课程表来源可以是学生上传图片后进行识别，或直接调用智慧珞珈原版课表接口。

---

## 9. 许可证与致谢

本项目使用 MIT License，见根目录 `LICENSE`。

校园地图数据与部分原始页面源码来自 [whu-campus-map](https://github.com/tonycaixr-arch/whu-campus-map)，遵循其 MIT License，感谢原作者的贡献。
