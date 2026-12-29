# 一、迁移总原则

1. **顺序不可颠倒**：`建表 → 双写 → 对账 → 切读 → 停写 JSON`。先切读再切写，会出现“读到旧数据、写入新库”的分裂。
2. **一表一文件**，字段先照搬为 `VARCHAR / TEXT / JSONB`，跑通后再规范化。不要一开始就追求完美 schema。
3. **所有“读—改—写”改成一条带条件的 `UPDATE`**，用 `rowcount` 判断成败。这一步可以直接消灭丢单与超卖。
4. **金额统一使用 `NUMERIC(10,2)`**，禁止 float；时间统一使用 `TIMESTAMP`，禁止按字符串排序。
5. 每个阶段都保留**回滚开关**：`DATA_SOURCE=json|db`。

---

# 二、JSON → 数据表映射

| 现有文件 | 目标表 | 主键 | 关键索引 | 写入模块 |
|---|---|---|---|---|
| `users.json` | `users` + `user_roles` | `id` | `user_roles(user_id, role)` | `register`、`Change`、`UsersforStudents`、`UsersforMerchants` |
| `Merchants.json` | `merchants` | `id` | `(merchantname)`、`(category)` | `register`、`UsersforMerchants`、`OrdersforMerchant` |
| `foods.json` | `foods` | `food_id` | `(merchant_id, status)` | `OrdersforMerchant` |
| `Menus.json` ⚠️ | `orders` + `order_items` | `id`（自增） | `UNIQUE(order_no, merchant_id)` | `CheckOrders`、`MoneyForDelivery`、`Dispatch` |
| `shoppingcar.json` | `carts` + `cart_items` | `id`（自增） | `UNIQUE(user_id, merchant_id)` | `shoppingcar`、`CheckOrders` |
| `MoneyforStudent.json` | `wallets(role='student')` | `(user_id, role)` | PK | `MoneyForStudent` |
| `MoneyforMerchant.json` | `wallets(role='merchant')` | `(user_id, role)` | PK | `MoneyForMerchant` |
| `MoneyforDelivery.json` | `wallets(role='delivery')` | `(user_id, role)` | PK | `MoneyForDelivery` |
| `BillforStudent.json` | `bills(role='student')` | `id`（BIGSERIAL） | `(user_id, role, created_at)` | `MoneyForStudent` |
| `BillforMerchant.json` | `bills(role='merchant')` | 同上 | 同上 | `MoneyForMerchant` |
| `BillforDelivery.json` | `bills(role='delivery')` + `detail JSONB` | 同上 | 同上 | `MoneyForDelivery` |
| `Messages.json` | `messages` | `id`（BIGSERIAL） | `(to_user, is_read, created_at)` | `Messages` |
| `address.json` | `addresses` + `address_selection` | `id` / `user_id` | `(user_id)` | `AddressBook` |
| `Delivery.json` | `riders` | `user_id` | `(status, online)` | `DeliveryData`、`Change` |
| `SecondHandProducts.json` | `secondhand_products` | `id` | `(merchant_id, status)` | `SecondHandMerchant` |
| `SecondHandOrders.json` | `secondhand_orders` + `secondhand_order_items` | `order_id` | `(buyer_id)`、`(seller_id)` | `SecondHandMerchant`、`Dispatch` |
| `appeals.json` | `appeals` | `id` | `(user_id, status)` | `Appeals` |
| `appeal_effects.json` | `appeal_effects` | `id` | `(appeal_id)` | `Appeals` |
| `appeal_config.json` | `app_config` | `key` | PK | `Appeals`、`DeliveryAlgorithm` |
| `DeliveryWeather.json` | `weather_state`（单行 `id=1`） | `id` | PK | `DeliveryAlgorithm` |
| `merchantrecommand.json` | `recommendations` | `merchant_id` | `(score DESC)` | `recommandation` |
| `newmerchantlist.json` | 并入 `merchants.is_new` | — | — | `UsersforMerchants` |
| `secondhand_banned_items.json` | `app_config`（值存 JSONB） | `key` | PK | `SecondHandMerchant` |

> ⚠️ **`Menus.json` 的三个迁移难点：**
>
> 1. 记录中的 `id` 实际是**用户 id**，不是订单号。
> 2. 真正的订单号是 `orderid`，且一个 `orderid` 可能对应多行（每个商家一行）。必须使用代理主键，并建立 `UNIQUE(order_no, merchant_id)`。
> 3. `items` 是 `{菜名: {qty, price}}` 形式的嵌套字典，需要拆分到 `order_items`。

---

# 三、核心 DDL 草案

以下为 PostgreSQL 版本；SQLite 仅需去掉 `JSONB` 与自增写法。

```sql
-- 用户与角色
CREATE TABLE users (
  id             VARCHAR(32) PRIMARY KEY,
  username       TEXT,
  merchant_name  TEXT,
  delivery_name  TEXT,
  password_hash  TEXT NOT NULL,
  image          TEXT,
  merchant_logo  TEXT,
  merchant_image TEXT,
  address        TEXT,
  phone          VARCHAR(32),
  created_at     TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE user_roles (
  user_id VARCHAR(32) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role    VARCHAR(16) NOT NULL,      -- student / merchant / delivery
  PRIMARY KEY (user_id, role)
);

-- 商家与菜品
CREATE TABLE merchants (
  id         VARCHAR(32) PRIMARY KEY,
  name       TEXT NOT NULL,
  address    TEXT,
  tags       JSONB,
  category   TEXT,
  rate       NUMERIC(3,2),
  sales      INT,                    -- 原值为字符串，迁移时强转
  open_time  TEXT,                   -- 原字段 time
  starts_at  TEXT,                   -- 原字段 from
  logo       TEXT,
  image      TEXT,
  loc        JSONB,
  is_new     BOOLEAN NOT NULL DEFAULT false,
  new_until  TIMESTAMP
);
CREATE INDEX idx_merchants_cat ON merchants(category);
CREATE INDEX idx_merchants_name ON merchants(name);

CREATE TABLE foods (
  food_id     VARCHAR(40) PRIMARY KEY,
  merchant_id VARCHAR(32) NOT NULL REFERENCES merchants(id),
  name        TEXT NOT NULL,
  price       NUMERIC(10,2) NOT NULL,
  stock       INT NOT NULL DEFAULT 0 CHECK (stock >= 0),
  description TEXT,
  category    TEXT,
  image       TEXT,
  status      VARCHAR(16) NOT NULL DEFAULT 'on_sale'
);
CREATE INDEX idx_foods_merchant ON foods(merchant_id, status);

-- 钱包按角色隔离：同一用户的三种角色余额相互独立
CREATE TABLE wallets (
  user_id    VARCHAR(32) NOT NULL,
  role       VARCHAR(16) NOT NULL,
  balance    NUMERIC(10,2) NOT NULL DEFAULT 0 CHECK (balance >= 0),
  updated_at TIMESTAMP NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, role)
);

CREATE TABLE bills (
  id         BIGSERIAL PRIMARY KEY,
  user_id    VARCHAR(32) NOT NULL,
  role       VARCHAR(16) NOT NULL,
  type       VARCHAR(16) NOT NULL,   -- recharge / consume / income / withdraw
  title      TEXT NOT NULL,
  amount     NUMERIC(10,2) NOT NULL,
  order_ref  VARCHAR(40),
  detail     JSONB,
  created_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX idx_bills_user ON bills(user_id, role, created_at DESC);

-- 订单
CREATE TABLE orders (
  id              BIGSERIAL PRIMARY KEY,
  order_no        VARCHAR(40) NOT NULL,
  student_id      VARCHAR(32) NOT NULL,
  merchant_id     VARCHAR(32) NOT NULL,
  merchant_name   TEXT,
  goods_total     NUMERIC(10,2) NOT NULL,
  cross_fee       NUMERIC(10,2) NOT NULL DEFAULT 0,
  weather_subsidy NUMERIC(10,2) NOT NULL DEFAULT 0,
  pay_total       NUMERIC(10,2) NOT NULL,
  status          VARCHAR(16) NOT NULL,  -- 等待商家接单/制作中/派单中/接单中/送达/已取消
  address         TEXT,
  phone           VARCHAR(32),
  remark          TEXT,
  rider_id        VARCHAR(32),
  delivery_status VARCHAR(16),
  weather_condition TEXT,
  weather_extra_minutes INT NOT NULL DEFAULT 0,
  create_time     TIMESTAMP NOT NULL,
  accepted_at     TIMESTAMP,
  delivered_at    TIMESTAMP,
  UNIQUE (order_no, merchant_id)
);
CREATE INDEX idx_orders_merchant ON orders(merchant_id, status, create_time DESC);
CREATE INDEX idx_orders_student  ON orders(student_id, create_time DESC);
CREATE INDEX idx_orders_rider    ON orders(rider_id, delivery_status);
CREATE INDEX idx_orders_pending  ON orders(status) WHERE status = '等待商家接单';

CREATE TABLE order_items (
  id       BIGSERIAL PRIMARY KEY,
  order_id BIGINT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  name     TEXT NOT NULL,
  qty      INT NOT NULL CHECK (qty > 0),
  price    NUMERIC(10,2) NOT NULL
);
CREATE INDEX idx_items_order ON order_items(order_id);

-- 购物车
CREATE TABLE carts (
  id            BIGSERIAL PRIMARY KEY,
  user_id       VARCHAR(32) NOT NULL,
  merchant_id   VARCHAR(32) NOT NULL,
  merchant_name TEXT,
  UNIQUE (user_id, merchant_id)
);

CREATE TABLE cart_items (
  cart_id BIGINT NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
  name    TEXT NOT NULL,
  qty     INT NOT NULL CHECK (qty > 0),
  price   NUMERIC(10,2) NOT NULL,
  PRIMARY KEY (cart_id, name)
);

-- 消息、地址、配送员
CREATE TABLE messages (
  id         BIGSERIAL PRIMARY KEY,
  to_user    VARCHAR(32) NOT NULL,
  role       VARCHAR(16),
  title      TEXT,
  content    TEXT,
  is_read    BOOLEAN NOT NULL DEFAULT false,
  created_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX idx_msg_user ON messages(to_user, is_read, created_at DESC);

CREATE TABLE addresses (
  id         VARCHAR(40) PRIMARY KEY,
  user_id    VARCHAR(32) NOT NULL,
  label      TEXT,
  address    TEXT NOT NULL,
  is_default BOOLEAN NOT NULL DEFAULT false,
  created_at TIMESTAMP,
  updated_at TIMESTAMP
);
CREATE INDEX idx_addr_user ON addresses(user_id);

CREATE TABLE address_selection (
  user_id     VARCHAR(32) PRIMARY KEY,
  selected_id VARCHAR(40)
);

CREATE TABLE riders (
  user_id         VARCHAR(32) PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  vehicle         TEXT,
  area            TEXT,
  status          VARCHAR(16),
  online          BOOLEAN NOT NULL DEFAULT false,
  max_orders      INT NOT NULL DEFAULT 5,
  online_hours    NUMERIC(6,2) NOT NULL DEFAULT 0,
  on_time_rate    NUMERIC(5,2),
  rating          NUMERIC(3,2),
  delivered_count INT NOT NULL DEFAULT 0,
  created_at      TIMESTAMP,
  updated_at      TIMESTAMP
);
```

二手交易与申诉两组表结构与此同构，可按上表主键照搬。`status` 暂时保留原中文字符串，先确保前端无需改动。

---

# 四、函数级替换清单

| 模块与函数 | 当前行为 | 迁移后 |
|---|---|---|
| `app.py` `load_users()` | 每次登录读取整个 `users.json` | `SELECT id, password_hash, ... FROM users WHERE id=%s` |
| `app.py` `login_submit()` | 明文比对 `account['password']` | `check_password_hash()`；登录只查一行 |
| `app.py` `merchant_page()` | 遍历 users 查找 merchantname | `SELECT merchant_name FROM users WHERE id=%s` |
| `app.py` `delivery_page()` | 读 `Delivery.json` 后再读 users | `SELECT r.*, u.delivery_name FROM riders r JOIN users u USING(user_id)` |
| `shoppingcar.py` `_load_carts/_save_carts` | 全量读、全量覆盖写 | `cart_items` 行级增删改 |
| `shoppingcar.py` `add_item()` | 读取全部购物车后写回 | `INSERT ... ON CONFLICT (user_id, merchant_id) DO ...`，明细使用 UPSERT |
| `CheckOrders.py` `_load_orders/_save_orders` | 全量读写 `Menus.json` | `orders` + `order_items` |
| `CheckOrders.py` `checkout_api()` | 扣钱、写订单、清购物车、商家入账、写账单、发消息，共 6 次独立写入并手工补偿 | **单事务**，见第五节 |
| `MoneyForStudent.py` `_load_money/_save_money` | 全量读写 | 使用原子扣款 SQL |
| `MoneyForStudent.py` `add_money()` | 读—加—写 | `UPDATE wallets SET balance=balance+%s ... RETURNING balance` |
| `MoneyForStudent.py` `deduct_money()` | 读—减—写，并发必错 | `UPDATE ... WHERE balance>=%s`，`rowcount=0` 即余额不足 |
| `MoneyForStudent.py` `add_bill()` | `insert(0)` 插入列表头部 | `INSERT INTO bills ...`，倒序由 `ORDER BY created_at DESC` 保证 |
| `MoneyForDelivery.py` `accept` | 读全表、改 `deliveryStatus`、写全表 | **条件更新**，确保只有一个配送员成功 |
| `MoneyForDelivery.py` `complete_delivery()` | 扣商家、加配送员、写 3 个文件 | 单事务 |
| `MoneyForDelivery.py` `withdraw` | 扣余额并写账单 | 单事务，附带 `balance >= amount` 条件 |
| `Messages.py` `_load_messages/_save_messages` | 全量读写 | `INSERT`；已读状态用 `UPDATE ... WHERE id=ANY(%s)` |
| `AddressBook.py` `_load_json/_save_json` | 一个文件同时保存“选中项 + 地址数组” | `addresses` + `address_selection` 两表 |
| `Dispatch.py` `load_pending_orders()` 等 | 全量读取三个文件后在内存过滤 | `SELECT ... WHERE status=%s ORDER BY create_time LIMIT %s` |
| `Appeals.py` `_load_appeals/_save_appeals` | 全量读写 | `UPDATE appeals SET status=%s WHERE id=%s AND status=%s`（乐观锁） |
| `SecondHandMerchant.py` `load_products/save_products` | 全量读写 | `UPDATE ... SET stock=stock-%s WHERE id=%s AND stock>=%s` |
| `register.py` `load_users/save_users` | 全量读取、追加、全量写回，并发会互相覆盖 | `INSERT ... ON CONFLICT (id) DO NOTHING` |
| `Change.py` `save_avatar_image()` | base64 解码后写入本地 | 上传对象存储，`users.image` 只存 URL |
| `recommandation.py` `SaveNewRecommand()` | 启动时重算并写文件 | 定时任务写入 `recommendations` 表或 Redis ZSET |
| `DeliveryAlgorithm.py` `load/save_weather_state()` | 请求内刷新天气 | 定时任务每 15 分钟刷新，请求只读 |
| `mapprocess.py` `load_map_pois/buildings/...` | 读取 `.ts` 文件 | 保留进程内缓存即可，数据只读且不随用户变化 |

---

# 五、必须改为事务或原子更新的 9 个点

## 1. 结算 `checkout`（最高风险）

当前由 6 次独立文件写入与手工退款补偿组成。应改为一个事务内完成：**校验余额 → 扣款 → 建单 → 建明细 → 扣库存 → 清购物车 → 商家入账 → 写账单 → 发消息**。

```sql
BEGIN;
UPDATE wallets SET balance = balance - :total
 WHERE user_id = :uid AND role = 'student' AND balance >= :total
  RETURNING balance;                    -- 无返回行 => 余额不足，ROLLBACK
INSERT INTO orders (...) VALUES (...) RETURNING id;
INSERT INTO order_items (order_id, name, qty, price) VALUES (...);
DELETE FROM cart_items WHERE cart_id IN (...);
UPDATE wallets SET balance = balance + :net WHERE user_id = :mid AND role = 'merchant';
INSERT INTO bills (...) VALUES (...);
INSERT INTO messages (...) VALUES (...);
COMMIT;
```

## 2. 配送员抢单 `MoneyForDelivery.accept`

当前可能出现两个配送员同时接单成功。

```sql
UPDATE orders
   SET rider_id = :rid, delivery_status = 'accepted', delivery_accepted_at = now()
 WHERE order_no = :no AND delivery_status = 'pending' AND rider_id IS NULL;
-- rowcount = 0 => 已被他人抢走，返回 409
```

## 3. 完成配送 `complete_delivery`

当前可能出现“扣了商家，却没有付配送员”。应在同一事务内：将 `orders` 置为 delivered，扣商家钱包，加配送员钱包，写入两条 `bills`。

## 4. 提现 `withdraw` 与充值 `topup`

```sql
UPDATE wallets SET balance = balance - :amt
 WHERE user_id=:uid AND role='delivery' AND balance >= :amt;
-- 成功后再 INSERT bills(type='withdraw')，同一事务
```

## 5. 商家接单与拒单 `accept` / `reject`

```sql
UPDATE orders SET status='制作中'
 WHERE order_no=:no AND merchant_id=:mid AND status='等待商家接单';
```

`rowcount=0` 表示订单已处理，应返回 409，而不是静默成功。

## 6. 二手下单扣库存

```sql
UPDATE secondhand_products
   SET stock = stock - :qty
 WHERE id=:pid AND stock >= :qty;
-- rowcount=0 => 库存不足，整单回滚
```

## 7. 申诉审核 `review`

在同一事务内完成：`UPDATE appeals SET status=:new WHERE id=:id AND status=:expected`、写入 `appeal_effects`、执行解封。

## 8. 超时自动关单

当前缺失。可用定时任务扫描 `status='等待商家接单' AND create_time < now() - interval '30 min'`，条件更新为已取消并退款。

## 9. 幂等

结算接口增加 `Idempotency-Key` 请求头与 `idempotency` 表唯一索引，防止前端重复提交导致重复扣款。

---

# 六、内存全局变量外部化

| 位置 | 变量 | 问题 | 处理 |
|---|---|---|---|
| `CheckOrders.py` | `_new_orderids = set()` | 每个 worker 各有一份。商家轮询若落到其他进程，会“看不到新订单” | 删除，改为 `SELECT ... WHERE create_time > :since`，或存入 Redis |
| `mapprocess.py` | `_MAP_PLACES_CACHE` / `_ROAD_GRAPH_CACHE` | 只读地图缓存，每个进程一份 | 可以保留，但 4～8 个 worker 会让内存翻倍 |
| `register.py` | `_AGREEMENT_CACHE` | 只读文本缓存 | 保留 |
| `recommandation.py` | 启动时生成的推荐列表 | 每次启动重算，多进程各算一遍 | 改为定时任务 + 数据库/Redis |

---

# 七、迁移执行顺序与验收线

- [ ] **P0 准备（0.5 天）**：将 `data/` 备份为 zip；建立 schema；编写 `migrate_json.py` 与对账脚本；增加 `DATA_SOURCE` 开关。
- [ ] **P1 双写（2 天）**：写接口同时写入 JSON 与数据库。同一函数内完成，失败先告警不回滚，确保兼容。
- [ ] **P2 对账（0.5 天）**：核对行数、金额总和与状态分布，差异必须为 0。
- [ ] **P3 切读（1 天）**：读接口切换到数据库，并完成压测回归。
- [ ] **P4 停写 JSON（0.5 天）**：关闭所有 `_save_*`，JSON 转为只读备份。
- [ ] **P5 事务重构（2 天）**：逐个改造第五节的 9 个点，并为每个点补充并发单测。
- [ ] **P6 缓存与会话（1 天）**：Redis session、购物车、推荐、天气。
- [ ] **P7 轮询改推送（2 天）**：SSE + 增量游标。
- [ ] **P8 压测验收（1 天）**：按第九节脚本压测，达标后上线。

> 顺序要点：**双写必须先于切读**，否则切换窗口内会丢失写入。

---

# 八、对账与校验清单

```sql
-- 行数
SELECT 'users', count(*) FROM users
UNION ALL SELECT 'merchants', count(*) FROM merchants
UNION ALL SELECT 'orders', count(*) FROM orders;

-- 金额守恒：每个用户“初始余额 + 流水合计”应等于钱包余额
SELECT w.user_id, w.role, w.balance,
       COALESCE(SUM(CASE b.type
         WHEN 'recharge' THEN b.amount
         WHEN 'income'   THEN b.amount
         WHEN 'consume'  THEN -b.amount
         WHEN 'withdraw' THEN -b.amount END), 0) AS bill_sum
  FROM wallets w
  LEFT JOIN bills b USING (user_id, role)
 GROUP BY w.user_id, w.role
HAVING w.balance <> COALESCE(SUM(...), 0);
```

另外必须检查：

- 迁移前查重：`users.json` 的 id、`Menus.json` 的 `(orderid, merchantid)` 是否存在重复。有重复则无法直接迁移。
- 抽样 100 条做字段级 diff。
- 状态机合法性：只允许 `等待商家接单 → 制作中 → 派单中 → 接单中 → 送达`，其余状态标记为异常。

---

# 九、压测脚本（k6）

```js
// k6 run --env BASE=http://127.0.0.1:8000 loadtest.js
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Trend, Rate } from 'k6/metrics';

const BASE = __ENV.BASE || 'http://127.0.0.1:8000';
const checkoutMs = new Trend('checkout_ms');
const bizError = new Rate('biz_error_rate');

export const options = {
  scenarios: {
    // 模拟在线但不操作：浏览首页、菜单与订单列表
    browse: {
      executor: 'ramping-vus', startVUs: 0, exec: 'browse',
      stages: [
        { duration: '2m', target: 800 },
        { duration: '6m', target: 1500 },
        { duration: '2m', target: 0 },
      ],
    },
    // 模拟下单：峰值 50 单/秒
    order: {
      executor: 'constant-arrival-rate', exec: 'order',
      rate: 50, timeUnit: '1s', duration: '10m',
      preAllocatedVUs: 200, maxVUs: 800, startTime: '1m',
    },
    // 模拟商家与配送员每 10 秒轮询
    poll: {
      executor: 'constant-arrival-rate', exec: 'poll',
      rate: 300, timeUnit: '1s', duration: '10m',
      preAllocatedVUs: 300, maxVUs: 600,
    },
  },
  thresholds: {
    http_req_failed:   ['rate<0.001'],   // 5xx < 0.1%
    http_req_duration: ['p(95)<300', 'p(99)<800'],
    biz_error_rate:    ['rate<0.005'],   // 业务失败 < 0.5%
    checkout_ms:       ['p(95)<800'],
  },
};

function login() {
  const id = `test${__VU}`;            // 预置 2000 个测试账号
  const r = http.post(`${BASE}/login_submit`, { id, password: 'test123' });
  check(r, { 'login 200': (x) => x.status === 200 });
  return r;
}

export function browse() {
  login();
  http.get(`${BASE}/api/foods?merchantid=3001`);
  http.get(`${BASE}/api/merchants`);
  http.get(`${BASE}/api/orders`);
  sleep(Math.random() * 3 + 2);
}

export function order() {
  login();
  http.post(`${BASE}/cart/api/add`, { merchantid: '3001', name: '酸辣里脊', qty: 1, price: 38 });
  const t0 = Date.now();
  const r = http.post(`${BASE}/ShoppingCar/api/checkout`, {});
  checkoutMs.add(Date.now() - t0);

  const ok = r.status === 200 && r.json('code') !== 400;
  bizError.add(!ok);
  check(r, { 'checkout ok': () => ok });
  sleep(1);
}

export function poll() {
  http.get(`${BASE}/api/merchant/orders?since=0`);
  http.get(`${BASE}/api/notifications`);
  sleep(10);
}
```

压测前需完成以下准备：

1. 灌入 2,000 个测试账号，并为每人准备 ¥10,000 余额，否则结果会被“余额不足”掩盖。
2. 测试库与生产库物理隔离。
3. 跑完后核对：`orders` 行数等于成功结算次数，无重复扣款，`wallets.balance` 与流水守恒。
4. 同时用 `htop`、`pg_stat_activity` 和慢查询日志观察真实瓶颈，不要只看 k6 指标。

---

# 十、迁移时最容易踩的坑

| 坑 | 位置 | 处理 |
|---|---|---|
| Windows 路径与反斜杠 | `app.py` | 已改为 `pathlib` 跨平台写法；迁移与 CI 中仍应避免硬编码 `\` |
| `foods.json` 的 `id` 是**商家 id**，`foodId` 才是菜品 id | `data/foods.json` | 建表时明确命名为 `merchant_id` 与 `food_id`，不要混用 |
| `sales` 为字符串 `"3567"` | `Merchants.json` | 迁移时执行 `int()`，否则排序会出错 |
| 金额混用 int、float、str | `Moneyfor*.json` | 统一为 `NUMERIC(10,2)`，Python 侧使用 `decimal.Decimal` |
| 时间存为 `'YYYY-MM-DD HH:MM:SS'` 字符串 | 所有 JSON | 转为 `TIMESTAMP`，不要依赖字符串排序 |
| 状态使用中文常量 | `CheckOrders.py`、`MoneyForDelivery.py` | 先原样存为 VARCHAR，暂不改枚举，否则前端会大量报错 |
| `image` 字段可能是 emoji | `users.json`、`Delivery.json` | 保持 TEXT，存 URL 或 emoji，不要按路径处理 |
| 历史数据可能存在重复 id | 所有 JSON | 迁移脚本先执行 `SELECT id, count(*) ... HAVING count > 1`，再人工处理 |
| `_new_orderids` 内存集合 | `CheckOrders.py` | 多 worker 下必然失效，需删除或迁入 Redis |
| `except Exception: pass` 把读失败当空数据 | 多模块 | 迁移后应让数据库异常返回 500，不再吞掉 |
| 上传图片存在本地 `data/` | `UsersforMerchants.py`、`SecondHandMerchant.py` | 多实例会丢图，应改用对象存储或共享盘 |

---

# 十一、三句话版本

1. **先建 `users / merchants / foods / orders / order_items / wallets / bills / carts / cart_items / messages` 这 10 张表**，其余按第二节照搬。
2. **双写 → 对账 → 切读 → 停写**。`checkout`、抢单、提现、完成配送、扣库存这 5 处必须改为单事务加条件 `UPDATE`。
3. **压测阈值**：`P95 < 300ms`、`5xx < 0.1%`、重复扣款为 0、余额与流水守恒，全部达标后再上线。
