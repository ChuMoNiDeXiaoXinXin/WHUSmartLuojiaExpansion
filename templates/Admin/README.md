# templates/Admin

管理员页面。

## 页面

| 文件 | 路由 | 作用 |
|---|---|---|
| `AdminIndex.html` | `/adminIndex` | 管理员工作台、统计、调度概况 |
| `AppealDesk.html` | `/Admin/AppealDesk`（兼容 `/AppealDesk`） | 申诉处理台 |
| `AppealEffects.html` | `/Admin/AppealEffects`（兼容 `/AppealEffects`） | 申诉执行回写 |
| `DeliveryWeather.html` | `/Admin/DeliveryWeather` | 配送天气抓取、管理员二次确认 |

## 运行方式

管理员身份统一取当前 session 的 `admin` 角色：

```python
'admin' in session.get('roles', [])
```

管理员账号在 `data/users.json` 中的 `roles` 需要包含 `admin`。

如果账号同时拥有 `student` 角色，登录后优先进入学生端：

```text
/smartcanteenIndex
```

然后从学生「我的」页面点击「进入管理员端」，或调用角色切换接口进入：

```text
/adminIndex
```

如果账号只有 `admin` 角色，则登录后直接进入 `/adminIndex`。

天气确认流程：

```text
每天 00:10 起每 20 分钟抓取 3 个天气网站
→ 同类天气频率 >= 60% 时生成提案
→ 雨天 / 冻雨需要 4 位管理员确认
→ 体感温度、大风、特大暴雨由系统自动判定
→ 配送算法读取生效天气
→ 管理员判定后 40 分钟内管理员身份的配送员不能接单
```

## 注意

- 天气抓取位置为武汉八一路附近。
- 天气数据保存在 `data/DeliveryWeather.json`。
- 申诉数据保存在 `data/appeals.json`，执行回写保存在 `data/appeal_effects.json`。
