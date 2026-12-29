# tests

回归测试目录。

## 当前测试

- `test_appeals.py`：申诉与复核模块回归测试。
- `test_reviews.py`：订单评价、评分、匿名化展示、2 小时 + 1 次修改限制。
- `test_recommendation.py`：首页推荐只允许 4 位数字 id 商家，且只展示营业中商家。
- `testweather.py`：3 站天气一致率、冻雨 / 大风、4 位管理员确认与冷却。
- `testdeliveryrules.py`：步行 1 公里、骑行跨学部 1.6 公里、同部门超 1.6 公里加时、每单独立计算。
- `testdispatchpeak.py`：500 单 / 50 条路线 / 200 名配送员的高峰期 Dispatch 适配，高峰每单 +30 分钟，验证超时订单和降权配送员均 ≤1%。
- `testtimeoutsimulation.py`：300 个随机订单 + 21 名配送员的超时与派单权重。
- `testbusinesshours.py`：营业时间、预约时间、首页推荐过滤。
- `testaddress.py`：地址姓名 / 联系方式、默认地址不可修改。
- `testorderstatus.py`：订单状态机与打印脱敏。
- `testfeerules.py`：配送费分摊规则（学生、商家、配送员）。
- `testpagejumps.py`：全站页面跳转与身份切换。
- `testregistration.py`：注册、加入商家、加入配送员。
- `testrolescenarios.py`：11 种角色组合的分角色流程。

申诉测试覆盖：

- 申诉创建与校验
- 复核回避规则
- 禁止不利变更
- 二次复核
- 发回重审
- 执行回写
- 统计接口
- 时限计算

## 运行方式

推荐用沙箱运行器（在系统临时目录里跑，**不会改动仓库里的 `data/` 和 `static/Images`**）：

```bash
python tests/run.py
```

跑单个模块或加详细输出时，把参数原样透传给 unittest：

```bash
python tests/run.py tests.testregistration -v
python tests/run.py discover -s tests -v
```

运行器会把 `app.py / DataProcess / data / static / templates / tests` 复制到临时目录，
在副本里执行 `python -m unittest discover -s tests -q`：

- 全部通过 → 临时目录自动删除；
- 有失败 → 保留临时目录并打印路径，可以进去查看测试残留的数据。

也可以直接对单个模块执行（速度最快，但**会改动仓库里的数据文件**，不推荐）：

```bash
python -m unittest tests.test_appeals -q
python -m unittest tests.test_registration -v
```

## 注意

测试不依赖数据库，使用 Flask test client 和临时 JSON 数据。

测试内部仍会按需覆盖 `data/` 下的文件并尝试恢复，但恢复并不完整
（例如 `DeliveryWeather.json`、`newmerchantlist.json` 会被留下改动）。
因此请优先使用 `tests/run.py`；若直接跑 unittest 后 `git status` 有 `data/` 改动，
执行 `git checkout -- data/` 还原即可。
