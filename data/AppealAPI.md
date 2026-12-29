# 申诉工单接口说明

**模块：**`DataProcess/Appeals.py`　**蓝图：**`appeal_bp`　**前缀：**`/api/appeal`  
**存储：**`data/appeals.json`、`data/appeal_effects.json`、`data/appeal_config.json`

---

## 一、状态机

```
pending ──accept──▶ reviewing ──review──▶ closed
   │                   ▲                    │
   ├──reject──▶ rejected                   │
   ├──supplement(request)──▶ supplement ──submit──▶ reviewing
   ├──withdraw──▶ withdrawn
   └──emergency-restore（不改变状态，仅标记 + 置顶）

closed(L4, 结论 maintain/change) ──reexamine──▶ reexamining ──decide──▶ closed(final)
```

| 状态 | 含义 | 可执行操作 |
| --- | --- | --- |
| `pending` | 待受理 | accept / reject / supplement(request) / emergency-restore / withdraw |
| `supplement` | 待补正 | supplement(submit) / emergency-restore |
| `reviewing` | 复核中 | review |
| `reexamining` | 二次复核中 | reexamine_decide |
| `closed` | 已结案 | L4 且维持/变更时可 reexamine |
| `rejected` | 不予受理 | — |
| `withdrawn` | 已撤回 | — |

结论为 `remand`（发回重审）时**不结案**，状态回到 `reviewing`，复核人清空，由新承办人重做。

---

## 二、接口一览

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| POST | `/create` | 提交申诉 | 登录 |
| GET | `/list` | 工单列表（`mine`、`status`、`business_line`、`overdue`） | 登录（非复核人仅见自己） |
| GET | `/<id>` | 详情（含时间线、可用操作） | 本人或复核人 |
| POST | `/<id>/accept` | 受理并分案（含回避校验） | 复核人 |
| POST | `/<id>/reject` | 不予受理 | 复核人 |
| POST | `/<id>/supplement` | 要求补正 / 提交补正 | 复核人 / 申诉人 |
| POST | `/<id>/review` | 提交复核结论 | 复核人 |
| POST | `/<id>/reexamine` | 申请二次复核 | 申诉人 / 管理员 |
| POST | `/<id>/reexamine/decide` | 二次复核结论 | 委员会成员 / 管理员 |
| POST | `/<id>/emergency-restore` | 紧急恢复 | 复核人 |
| POST | `/<id>/withdraw` | 撤回 | 申诉人 |
| GET | `/effects` | 执行回写队列 | 复核人 |
| POST | `/effects/<id>/done` | 标记回写已执行 | 复核人 |
| GET | `/stats` | 统计指标 | 复核人 |
| GET | `/rules` | 时限与枚举 | 公开 |

响应统一为 `{code, msg, data}`；`data` 内每条工单附带 `status_label`、`overdue`、`actions`。

---

## 三、请求示例

### 3.1 提交申诉

```javascript
fetch('/api/appeal/create', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    business_line: 'merchant',        // merchant | delivery | secondhand
    type: 'penalty',                  // penalty | dispute | false_block | settlement | admission
    request: 'revoke',                // revoke | change | restore | refund
    target_type: 'shop',
    target_id: '3001',
    original_handler: '10086',        // 原处理人，用于回避校验
    original_level: 'L4',             // L1–L4
    original_action: { type: 'close_shop', level: 'L4', score: 20, money: 100, days: 0 },
    reason: '认定我无证经营，但我已提供小餐饮备案凭证',
    evidence: ['备案凭证.jpg'],
    conflict_ids: []                  // 已知的利害关系人，可选
  })
})
```

### 3.2 受理（回避校验在这里发生）

```javascript
fetch(`/api/appeal/${id}/accept`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ reviewer_id: 'R1' })   // 不传则自动分案
})
```

冲突时返回 **409**：

```json
{ "code": 409, "msg": "回避校验未通过：复核人不得为原处理人", "conflict": "复核人不得为原处理人" }
```

四条回避规则：申诉人本人、原处理人、原复核人、`conflict_ids` 中的利害关系人。

### 3.3 提交复核结论

```javascript
fetch(`/api/appeal/${id}/review`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    conclusion: 'revoke',             // maintain | revoke | change | remand
    note: '备案凭证真实有效，原认定有误',
    elements: {                       // 五要素，缺项会在响应中 warning
      fact: 'pass', evidence: 'pass', basis: 'pass',
      procedure: 'pass', proportion: 'pass'
    }
  })
})
```

**禁止不利变更**：`conclusion: 'change'` 时必须带 `new_action`；若新措施任一维度（level / score / money / days）重于原措施，返回 **409**。

### 3.4 二次复核（仅 L4）

```javascript
// 申请：须 3 名成员，自动剔除与原处理人、原复核人有冲突的
fetch(`/api/appeal/${id}/reexamine`, {
  method: 'POST',
  body: JSON.stringify({ members: ['A', 'B', 'C'] })
})

// 结论：仅成员或管理员
fetch(`/api/appeal/${id}/reexamine/decide`, {
  method: 'POST',
  body: JSON.stringify({ conclusion: 'revoke', note: '委员会认定证据不足' })
})
```

### 3.5 紧急恢复

```javascript
fetch(`/api/appeal/${id}/emergency-restore`, {
  method: 'POST',
  body: JSON.stringify({
    reason: 'word_filter_misblock',   // system_error | word_filter_misblock | batch_misjudge | wrong_target
    rule_id: 'D03',                   // 词库规则编号
    exclude_keyword: '酒杯'            // 需要回填的排除词
  })
})
```

---

## 四、执行回写

撤销 / 变更**不直接改业务数据**，而是写入 `appeal_effects.json` 待执行队列。业务模块自行消费，避免申诉模块越权改账。

| 原措施 | 生成动作 |
| --- | --- |
| `score_deduction` | `restore_score` |
| `money_deduction` | `refund_money` |
| `restriction` / `days` | `restore_access` |
| `delist` | `restore_listing` |
| `close_shop` | `restore_shop` |
| `ban` | `restore_account` |
| 变更 | 追加 `adjust_penalty`（建议人工复核） |
| 词库误拦 | `unblock_content` + `rule_backfill` |

```json
{
  "id": "EF3E1E435F4E",
  "appeal_id": "AP20261225BFC366",
  "action": "restore_score",
  "payload": { "amount": 20.0 },
  "status": "pending",
  "created_at": "2026-12-25 17:27:48"
}
```

执行完成后调用 `POST /effects/<id>/done` 标记，便于统计「结论是否真正落地」。

---

## 五、配置

`data/appeal_config.json`：

```json
{
  "reviewer_ids": [],
  "admin_ids": [],
  "allow_any_logged_in_as_reviewer": true,
  "holidays": [],
  "timeouts": {
    "appeal_window_days": 7,
    "intake_workdays": 2,
    "supplement_workdays": 3,
    "review_workdays": 5,
    "extension_workdays": 5,
    "reexamine_workdays": 5,
    "execute_workdays": 3,
    "emergency_hours": 24
  }
}
```

> **上线前必须把 `allow_any_logged_in_as_reviewer` 改为 `false`**，并在 `reviewer_ids` 中维护复核人名册，否则任何登录用户都能执行复核操作。
>
> `holidays` 填 `YYYY-MM-DD`，用于工作日计算；不填则只跳过周末。

---

## 六、前端接入建议

1. 详情接口返回的 `actions` 直接映射为按钮，不要在前端重写状态判断。
2. `overdue` 为 `true` 的工单标红，对应《申诉与复核流程》7.3 的超时升级。
3. 列表默认 `mine=1`；复核人进入审核台时传 `status=pending`。
4. 提交申诉前先调 `/rules` 取枚举，避免写死中文标签。
5. 复核表单建议强制填写五要素，后端缺项虽不拦截，但会返回 `warning`，长期看应在前端拦住。

---

## 七、页面路由

| 页面 | 路径 | 模板 | 入口 |
| --- | --- | --- | --- |
| 我的申诉 | `/MyAppeals` | `templates/Students/MyAppeals.html` | 学生端「我的」→ 我的申诉；商家端「我的」→ 我的申诉；配送端「我的」→ 我的申诉 |
| 复核台 | `/AppealDesk` | `templates/Admin/AppealDesk.html` | 直接访问，建议挂到管理后台 |
| 回写队列 | `/AppealEffects` | `templates/Admin/AppealEffects.html` | 直接访问，建议挂到管理后台 |

三个页面均要求登录，未登录跳转 `/login`。

### 7.1 我的申诉

- 顶部「＋ 申诉」打开提交表单，字段与 `/create` 一一对应；
- 四个状态页签：全部 / 待受理 / 复核中 / 已结案；
- 卡片显示业务线、类型、状态、理由摘要、超时标记；
- 详情页展示完整时间线，并按 `actions` 渲染「撤回」「提交补正」。

### 7.2 复核台

- 顶部统计：总数、已受理、处理中、已超时、撤销率、平均复核时长；
- 左侧工单列表，右侧详情与操作区；
- 按 `actions` 渲染受理 / 不予受理 / 要求补正 / 紧急恢复 / 提交复核 / 发起二次复核 / 终局结论；
- 复核表单内置五要素勾选与「变更后的措施」输入，变更过重时后端 409，前端直接弹出提示。

### 7.3 回写队列

- 按状态与业务线筛选；
- 展示动作类型、来源工单、对象、参数 JSON；
- 「标记已执行」提交执行说明，写入 `executed_by` / `executed_at`。

---

## 八、测试

```bash
python -m unittest tests.test_appeals -v
```

`tests/test_appeals.py` 覆盖 22 个用例：状态机、回避四规则、禁止不利变更、差额回写、发回重审、二次复核、统计口径。

测试会临时清空 `data/appeals.json` 与 `data/appeal_effects.json`，结束后自动恢复原文件，可安全在开发库运行。
