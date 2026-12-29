# 一、项目真正的瓶颈

| # | 问题 | 位置 | 影响 |
|---|---|---|---|
| 1 | 以 Flask 开发服务器承载正式流量 | `app.py` 启动入口 | 单进程、调试器与 reloader 会放大延迟；请求稍多便开始排队。当前已默认关闭 debug，但开发服务器仍不适合生产 |
| 2 | 以 JSON 文件充当数据库，每次请求全量读、全量覆盖写 | `DataProcess/*.py`，如 `shoppingcar.py` | 读放大严重；写入采用“截断后重写”，中途异常可能损坏文件。若异常又被 `except` 吞掉并返回 `[]`，数据会像凭空消失 |
| 3 | 缺少并发控制 | 全项目 | 两个请求同时读改写同一文件时，后写会覆盖先写，造成丢单、金额错乱或重复抢单 |
| 4 | 在请求线程内同步调用外部服务 | `DeliveryAlgorithm.py`、`Messages.py` | 外部接口一旦变慢，工作线程会被迅速占满，进而引发雪崩 |
| 5 | 在请求线程内执行重计算 | `Dispatch.py`、`mapprocess.py` | 单次请求可能耗时数百毫秒至数秒，持续占用 CPU |
| 6 | 前端每 10 秒轮询一次 | `MerchantIndex.html`、`Makeorders.html` | 一万在线用户仅轮询就会产生约 1,000 req/s 的底噪，且多数响应是“无变化” |
| 7 | 每次请求重新读取 `users.json` 完成登录或取名 | `app.py` | 登录和进入首页都伴随全表扫描与整文件解析 |
| 8 | 安全基础仍不完整 | `app.py`、`users.json` | `CORS(app)` 仍然全开，密码仍为明文存储。密钥已改为环境变量，但前两项仍需处理 |

> 一句话概括：Flask 本身足以支撑一万在线用户，真正拖住系统的是“文件即数据库 + 单进程 + 轮询 + 同步外部依赖”这套组合。

---

# 二、把“一万人同时在线”换算成可验收指标

“在线”并不等于“一万 QPS”。按校园场景估算：

- 在线 10,000 人，同时活跃约 10%～20%，峰值约为 **800～2,000 req/s**。
- 轮询占据主要流量：每 10 秒一次、一万人即约 1,000 req/s。真实业务写入并不多，峰值通常只有几十至一两百 TPS。
- 验收目标：**P95 < 300ms，5xx < 0.1%，进程内存 24 小时不增长**。

这个量级用单机 8C16G 即可支撑，前提是完成下面几层改造，无需一开始就上 Kubernetes。

---

# 三、改造建议（按投入产出比排序）

## 第 0 步：先量化现状（半天）

- 用 `locust` 或 `k6` 覆盖三个场景：登录、浏览首页与菜单、下单并修改状态。
- 先记录当前基线。多数情况下，几十 RPS 就会出现 500。
- 增加 `/healthz` 与结构化请求日志，记录 `request_id`、耗时和用户 id，作为后续每一步的验收依据。

## 第 1 步：调整部署形态（1 天，收益最大）

- 前置 **Nginx**，负责反向代理、静态资源、上传文件和限流。
- 应用改用 **Gunicorn**（Linux，`-k gthread -w 2*核+1`）或 **Waitress**（Windows）。
- 关闭 debug 与 reloader，设置 `timeout=30`，按需启用 `preload_app`。
- `static/` 中的带 hash 资源交给 Nginx，并设置 `Cache-Control: public, max-age=31536000, immutable`。
- 上传图片不经过 Flask，直接由 Nginx 或对象存储承接。

> 注意：启用多 worker 之前必须先解决存储问题。多个进程同时写入同一 JSON 文件，只会让数据丢失得更快。

## 第 2 步：将 JSON 迁移到数据库（核心，2～5 天）

这一步不做，系统迟早会崩。

- **起步**：SQLite 开启 **WAL 模式**。单机读多写少的场景可以支撑很久。
- **正式**：PostgreSQL 或 MySQL，配合 SQLAlchemy 连接池，`pool_size=10～20`。
- 建表：`users / merchants / menus / orders / order_items / carts / cart_items / messages / bills / deliveries / addresses / appeals / secondhand_*`。
- 用**事务与行锁**解决三个高风险场景：
  - 抢单：`SELECT ... FOR UPDATE`，或 `UPDATE ... WHERE status='pending'` 后检查 `rowcount`。
  - 扣余额或库存：在同一事务内执行 `UPDATE balance = balance - x WHERE balance >= x`。
  - 重复下单：建立业务唯一索引，并引入幂等键。
- 编写一次性迁移脚本，将 `data/*.json` 导入数据库；代码改为 DAO 层，把各模块的 `_load_xxx/_save_xxx` 替换为 SQL 调用，接口层保持不变。
- **如果暂时必须保留 JSON**：至少改为“写临时文件 → `fsync` → `os.replace`”的原子替换，并配合进程内 `threading.Lock`、跨进程文件锁（`portalocker`）和按用户分片。这只是止血，不是最终方案。

## 第 3 步：用 Redis 承接热点与会话（1～2 天）

- **会话**：使用 `Flask-Session` 存入 Redis，使应用无状态，才能支持多实例与滚动发布。`SECRET_KEY` 从环境变量读取。
- **缓存**：菜单、商家列表、推荐结果、天气和地图数据，TTL 设为 30～300 秒。
- **购物车**：`shoppingcar.json` 是写入最频繁的文件，最适合放入 Redis Hash。
- **读接口**：增加 `ETag` / `Last-Modified`，返回 304，可显著减少轮询流量。

## 第 4 步：将前端轮询改为推送（1～3 天）

- `MerchantIndex`、`Makeorders` 和消息页的 10 秒轮询，改为 **SSE**（最简单）或 WebSocket。
- 退一步也应做到：页面隐藏时暂停轮询、失败后退避至 30～60 秒、多接口合并为 `/api/poll?since=xxx`。
- 使用增量拉取：客户端携带 cursor，只获取新增数据。

## 第 5 步：将慢操作移出请求线程

- 天气抓取、短信与消息推送交给定时任务（APScheduler / Celery beat）写入缓存，接口只读缓存。
- 派单算法（`Dispatch.py`、`DeliveryAlgorithm.py`）交给后台队列 worker，接口立即返回 `task_id`，前端通过轮询或推送获取结果。
- 所有外部调用都应具备**短超时、重试退避与熔断**，不要让 10 秒超时挂在请求线程里。

## 第 6 步：列表与响应体瘦身

- 消息、订单、二手商品和商家列表强制分页：`limit` 默认 20，上限 100。
- 检查是否将整张表序列化返回，例如 `available_products`、`Menus.json`。
- 图片返回缩略图，列表页不要携带原图。

## 第 7 步：稳定性与安全（上线前必须完成）

- 密码改用 `werkzeug.security.generate_password_hash` 存储。明文密码与硬编码密钥都极易被直接攻破。
- `CORS` 收敛为白名单，只允许前端域名。
- 增加限流：Nginx `limit_req` 或 `Flask-Limiter`，登录接口按 IP 与账号双重限制。
- 增加全局异常处理，避免 `except: pass` 把“读取失败”伪装成“空列表”。
- 数据定时备份，JSON 或数据库快照至少保留 7 天。
- 检查模块级全局缓存（地图、推荐），确认没有无限增长的字典。

---

# 四、落地路线与验收线

| 阶段 | 内容 | 验收目标 | 工期 |
|---|---|---|---|
| 0 | 压测脚本 + 日志与健康检查 | 获得基线数据 | 0.5 天 |
| 1 | Nginx + Gunicorn/Waitress 多 worker | 200～300 RPS，P95 < 200ms | 1 天 |
| 2 | JSON → SQLite(WAL)/PostgreSQL + 事务 | 800+ RPS，压测零丢单 | 3～5 天 |
| 3 | Redis（session、缓存、购物车）+ ETag | 1,500 RPS，数据库 QPS 降低一半 | 1～2 天 |
| 4 | 轮询改 SSE + 慢操作入队列 | 2,000+ RPS，轮询流量下降 80% | 2～3 天 |
| 5 | 双实例 + 负载均衡 + 告警 | 下线一台实例业务不中断 | 1～2 天 |

**机器参考（支撑一万在线）：**

- 方案 A（节省成本）：单机 8C16G，运行 Nginx、4～8 个 Gunicorn worker、SQLite(WAL) 与 Redis。
- 方案 B（更稳）：2 台 4C8G 无状态应用 + 1 台 4C16G PostgreSQL + 1 台 2C4G Redis + 1 台 Nginx/负载均衡。

---

# 五、如果只做三件事

时间与人力有限时，按以下顺序推进，其余可以暂缓：

1. **停用 Flask 开发服务器**，改用 Gunicorn/Waitress + Nginx。半天即可让系统从“不可用”变为“可用”。
2. **将订单、购物车、余额、消息四类写入从 JSON 迁移到 SQLite(WAL)/PostgreSQL**，并引入事务。这是丢单的根因。
3. **将 10 秒轮询改为 SSE、增量拉取与缓存**。这是流量过高的根因。

完成这三步，一万在线基本不会崩溃；其余工作都是为了更稳、更省、更安全。
