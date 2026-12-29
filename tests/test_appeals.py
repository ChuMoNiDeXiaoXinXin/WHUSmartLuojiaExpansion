"""申诉与复核模块的回归测试

用途
----
本文件覆盖 ``DataProcess/Appeals.py`` 的工单状态机、回避校验、禁止不利变更、
执行回写与统计接口。它不是「跑一遍看看」，而是把《申诉与复核流程》里的
硬规则固化成断言，防止后续改动把规则改坏。

重点保护的四条规则
------------------
1. 回避：复核人不得为申诉人本人、原处理人、原复核人、利害关系人。
2. 禁止不利变更：复核结论为「变更」时，新措施任一维度重于原措施必须被拒绝。
3. 执行回写：撤销/变更不直接改业务数据，而是写入 appeal_effects.json 待执行队列，
   且金额、分数按「原措施 - 新措施」的差额生成。
4. 时限：受理/复核期限按工作日计算，自动跳过周末。

运行方式
--------
    python -m unittest tests.test_appeals -v
    # 或
    python tests/test_appeals.py

注意
----
测试会**临时覆盖** data/appeals.json、data/appeal_effects.json、data/appeal_config.json，
在每个用例开始前清空，在全部用例结束后恢复为运行前的原样。因此可以安全地
在开发库上运行；但如果测试中途被强行中断（Ctrl+C / 崩溃），data 目录可能残留
测试数据，此时手动把这两个文件重置为 ``[]`` 即可（config 通常无需改动）。

依赖
----
只使用标准库 unittest，不依赖 pytest，和项目现有的 Flask + JSON 结构一致。
"""
import json
import sys
import unittest

from datetime import datetime, timedelta
from pathlib import Path

# 允许直接运行 python tests/test_appeals.py 时导入到项目根目录的 app / DataProcess
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import app  # noqa: E402  （必须在 sys.path 调整之后导入）

DATA_DIR = ROOT / 'data'
APPEALS_FILE = DATA_DIR / 'appeals.json'
EFFECTS_FILE = DATA_DIR / 'appeal_effects.json'
CONFIG_FILE = DATA_DIR / 'appeal_config.json'

# 测试中使用的虚拟账号，不对应真实用户
APPLICANT = 'TEST_APPLICANT'      # 申诉人
OTHER_APPLICANT = 'TEST_OTHER'    # 另一位申诉人，用于越权测试
HANDLER = 'TEST_HANDLER'          # 原处理人，用于回避测试
REVIEWER = 'TEST_REVIEWER'        # 正常复核人
REVIEWER_2 = 'TEST_REVIEWER_2'    # 二次复核候选


def _read(path):
    """读取 JSON 文件，失败时返回空列表，避免测试因数据文件损坏而崩溃。"""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return []


def _write(path, data):
    """写入 JSON，保证 utf-8 且不带 BOM（PowerShell 的 Set-Content 会带 BOM）。"""
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


class AppealTestCase(unittest.TestCase):
    """申诉接口测试基类：负责数据备份、隔离与登录态切换。"""

    # ---------- 数据快照 ----------
    @classmethod
    def setUpClass(cls):
        # 备份原始文件内容，测试结束后原样写回，避免污染开发数据
        cls._backup = {
            'appeals': APPEALS_FILE.read_bytes() if APPEALS_FILE.exists() else b'[]',
            'effects': EFFECTS_FILE.read_bytes() if EFFECTS_FILE.exists() else b'[]',
            'config': CONFIG_FILE.read_bytes() if CONFIG_FILE.exists() else b'{}',
        }
        app.config['TESTING'] = True

    @classmethod
    def tearDownClass(cls):
        APPEALS_FILE.write_bytes(cls._backup['appeals'])
        EFFECTS_FILE.write_bytes(cls._backup['effects'])
        CONFIG_FILE.write_bytes(cls._backup['config'])

    def setUp(self):
        # 每个用例从空库开始，保证用例之间互不影响
        _write(APPEALS_FILE, [])
        _write(EFFECTS_FILE, [])
        # 默认放开复核权限（便于覆盖业务逻辑），个别用例会切到严格模式
        self._set_config(strict=False)
        self.client = app.test_client()

    # ---------- 工具 ----------
    def _set_config(self, strict=False, reviewers=(REVIEWER, REVIEWER_2), holidays=()):
        """写入测试用配置。

        strict=False 时任何登录用户都可复核，用于测业务规则；
        strict=True 时只有 reviewer_ids 中的账号可复核，用于测权限与越权。
        """
        _write(CONFIG_FILE, {
            'reviewer_ids': list(reviewers),
            'admin_ids': [],
            'allow_any_logged_in_as_reviewer': not strict,
            'holidays': list(holidays),
            'timeouts': {
                'appeal_window_days': 7,
                'intake_workdays': 2,
                'supplement_workdays': 3,
                'review_workdays': 5,
                'extension_workdays': 5,
                'reexamine_workdays': 5,
                'execute_workdays': 3,
                'emergency_hours': 24,
            },
        })

    def login(self, uid):
        """切换当前登录用户。session 是接口判断身份的唯一来源。"""
        with self.client.session_transaction() as sess:
            sess['id'] = uid
            sess['roles'] = ['student']

    def create(self, **overrides):
        """提交一条申诉并返回工单数据，默认构造一个 L4 关店场景。"""
        payload = {
            'business_line': 'merchant',
            'type': 'penalty',
            'request': 'revoke',
            'target_type': 'shop',
            'target_id': '3001',
            'original_handler': HANDLER,
            'original_level': 'L4',
            'original_action': {
                'type': 'close_shop', 'level': 'L4',
                'score': 20, 'money': 100, 'days': 0,
            },
            'reason': '认定我无证经营，但我已提供小餐饮备案凭证',
            'evidence': ['备案凭证.jpg'],
        }
        payload.update(overrides)
        self.login(APPLICANT)
        resp = self.client.post('/api/appeal/create', json=payload)
        self.assertEqual(resp.status_code, 200, resp.get_json())
        return resp.get_json()['data']

    def accept(self, aid, reviewer=REVIEWER):
        """以指定复核人身份受理工单。"""
        self.login(reviewer)
        return self.client.post('/api/appeal/%s/accept' % aid,
                                json={'reviewer_id': reviewer})

    def accept_ok(self, aid, reviewer=REVIEWER):
        resp = self.accept(aid, reviewer)
        self.assertEqual(resp.status_code, 200, resp.get_json())
        return resp.get_json()['data']

    # ---------- 提交与校验 ----------
    def test_create_success_and_defaults(self):
        """正常提交：生成 AP 前缀编号、初始 pending、2 个工作日内受理。"""
        rec = self.create()
        self.assertTrue(rec['id'].startswith('AP'))
        self.assertEqual(rec['status'], 'pending')
        self.assertEqual(rec['applicant_id'], APPLICANT)
        self.assertTrue(rec['due_at'])

        # 期限应落在未来且不超过 5 个自然日（2 个工作日 + 周末余量）
        due = datetime.strptime(rec['due_at'], '%Y-%m-%d %H:%M:%S')
        gap = (due - datetime.now()).total_seconds() / 86400
        self.assertGreater(gap, 0)
        self.assertLess(gap, 5)

        # 时间线至少有一条 create 记录
        self.assertEqual(rec['timeline'][0]['action'], 'create')

    def test_create_validation(self):
        """参数校验：业务线、类型、请求、理由长度任一不合法都应 400。"""
        self.login(APPLICANT)
        base = {
            'business_line': 'merchant', 'type': 'penalty',
            'request': 'revoke', 'reason': '这是一个足够长的理由',
        }

        bad_line = dict(base, business_line='unknown')
        self.assertEqual(
            self.client.post('/api/appeal/create', json=bad_line).status_code, 400)

        bad_type = dict(base, type='unknown')
        self.assertEqual(
            self.client.post('/api/appeal/create', json=bad_type).status_code, 400)

        short_reason = dict(base, reason='短')
        self.assertEqual(
            self.client.post('/api/appeal/create', json=short_reason).status_code, 400)

        # 未登录不能提交
        with self.client.session_transaction() as sess:
            sess.clear()
        self.assertEqual(
            self.client.post('/api/appeal/create', json=base).status_code, 401)

    # ---------- 权限与越权 ----------
    def test_permission_strict_mode(self):
        """严格模式：非复核人不能看别人的工单，也不能执行复核操作。"""
        self._set_config(strict=True)
        self.create()
        aid = _read(APPEALS_FILE)[0]['id']

        # 另一位普通用户：列表看不到，详情 403
        self.login(OTHER_APPLICANT)
        mine = self.client.get('/api/appeal/list').get_json()['data']
        self.assertEqual(len(mine), 0)
        self.assertEqual(
            self.client.get('/api/appeal/%s' % aid).status_code, 403)

        # 非复核人受理 403
        self.assertEqual(
            self.client.post('/api/appeal/%s/accept' % aid,
                             json={'reviewer_id': OTHER_APPLICANT}).status_code, 403)

        # 复核人可以看全部
        self.login(REVIEWER)
        self.assertEqual(len(self.client.get('/api/appeal/list').get_json()['data']), 1)

    # ---------- 回避校验（四条规则） ----------
    def test_conflict_applicant(self):
        """回避规则一：申诉人不得复核自己的案件。"""
        rec = self.create()
        resp = self.accept(rec['id'], APPLICANT)
        self.assertEqual(resp.status_code, 409)
        self.assertIn('申诉人本人', resp.get_json()['conflict'])

    def test_conflict_original_handler(self):
        """回避规则二：原处理人不得复核自己被申诉的处理。"""
        rec = self.create()
        resp = self.accept(rec['id'], HANDLER)
        self.assertEqual(resp.status_code, 409)
        self.assertIn('原处理人', resp.get_json()['conflict'])

    def test_conflict_original_reviewer_on_reexamine(self):
        """回避规则三：一次复核人不得进入二次复核委员会。"""
        rec = self.create()
        self.accept_ok(rec['id'], REVIEWER)
        self.login(REVIEWER)
        self.client.post('/api/appeal/%s/review' % rec['id'],
                         json={'conclusion': 'maintain', 'note': '维持'})

        self.login(APPLICANT)
        resp = self.client.post('/api/appeal/%s/reexamine' % rec['id'],
                                json={'members': [REVIEWER, 'A', 'B']})
        self.assertEqual(resp.status_code, 409)
        self.assertIn('原复核人', resp.get_json()['msg'])

    def test_conflict_ids(self):
        """回避规则四：提交时声明的利害关系人同样要回避。"""
        rec = self.create(conflict_ids=['RELATED'])
        resp = self.accept(rec['id'], 'RELATED')
        self.assertEqual(resp.status_code, 409)
        self.assertIn('利害关系', resp.get_json()['conflict'])

    def test_accept_auto_assign_when_roster_empty(self):
        """名册为空时，受理人本人可复核；原处理人则因回避无法自行接手。"""
        self._set_config(strict=False, reviewers=())
        rec = self.create()

        # 原处理人受理：名册为空会回退到「本人复核」，但本人与原处理人冲突 → 409
        self.login(HANDLER)
        resp = self.client.post('/api/appeal/%s/accept' % rec['id'], json={})
        self.assertEqual(resp.status_code, 409)
        self.assertIn('原处理人', resp.get_json()['msg'])

        # 无冲突的第三人受理：自动分给自己
        self.login(REVIEWER)
        resp = self.client.post('/api/appeal/%s/accept' % rec['id'], json={})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()['data']['reviewer'], REVIEWER)

    # ---------- 禁止不利变更 ----------
    def test_change_heavier_rejected(self):
        """复核不得加重：提高扣分即应 409，并提示另案处理。"""
        rec = self.create()
        self.accept_ok(rec['id'])
        self.login(REVIEWER)

        resp = self.client.post('/api/appeal/%s/review' % rec['id'], json={
            'conclusion': 'change',
            'note': '改为更重的处罚',
            'new_action': {'level': 'L4', 'score': 50, 'money': 100, 'days': 0},
        })
        self.assertEqual(resp.status_code, 409)
        self.assertIn('不得加重', resp.get_json()['msg'])

    def test_change_lighter_allowed(self):
        """减轻应当允许，并按差额生成回写。"""
        rec = self.create()
        self.accept_ok(rec['id'])
        self.login(REVIEWER)

        resp = self.client.post('/api/appeal/%s/review' % rec['id'], json={
            'conclusion': 'change',
            'note': '违规成立但处罚过重，予以减轻',
            'new_action': {'level': 'L2', 'score': 5, 'money': 40, 'days': 0},
        })
        self.assertEqual(resp.status_code, 200, resp.get_json())

        effects = _read(EFFECTS_FILE)
        by_action = {e['action']: e for e in effects}
        # 20 - 5 = 15 分，100 - 40 = 60 元
        self.assertEqual(by_action['restore_score']['payload']['amount'], 15)
        self.assertEqual(by_action['refund_money']['payload']['amount'], 60)
        self.assertIn('adjust_penalty', by_action)

    # ---------- 执行回写 ----------
    def test_revoke_generates_effects(self):
        """撤销：按原措施生成反向回写，并允许 L4 走二次复核。"""
        rec = self.create()
        self.accept_ok(rec['id'])
        self.login(REVIEWER)

        body = self.client.post('/api/appeal/%s/review' % rec['id'], json={
            'conclusion': 'revoke',
            'note': '备案凭证真实有效，原认定有误',
            'elements': {'fact': 'pass', 'evidence': 'pass', 'basis': 'pass',
                         'procedure': 'pass', 'proportion': 'pass'},
        }).get_json()
        self.assertEqual(len(body['effects']), 3)
        # 撤销是对申诉人有利的结论，无需二次复核
        self.assertFalse(body['can_reexamine'])

        actions = {e['action'] for e in _read(EFFECTS_FILE)}
        self.assertEqual(actions, {'restore_score', 'refund_money', 'restore_shop'})

    def test_effect_done_marks_executed(self):
        """回写动作可被标记为已执行，重复标记应幂等。"""
        rec = self.create()
        self.accept_ok(rec['id'])
        self.login(REVIEWER)
        self.client.post('/api/appeal/%s/review' % rec['id'],
                         json={'conclusion': 'revoke', 'note': '撤销原处理，证据不足'})

        effect_id = _read(EFFECTS_FILE)[0]['id']
        resp = self.client.post('/api/appeal/effects/%s/done' % effect_id,
                                json={'note': '已退款'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()['data']['status'], 'done')

        # 幂等：再次调用仍 200
        self.assertEqual(
            self.client.post('/api/appeal/effects/%s/done' % effect_id,
                             json={}).status_code, 200)

    # ---------- 不予受理 / 补正 / 撤回 ----------
    def test_reject(self):
        """不予受理必须给出合法理由码，并附带救济途径。"""
        rec = self.create()
        self.login(REVIEWER)

        bad = self.client.post('/api/appeal/%s/reject' % rec['id'],
                               json={'reason_code': 'whatever'})
        self.assertEqual(bad.status_code, 400)

        ok = self.client.post('/api/appeal/%s/reject' % rec['id'],
                              json={'reason_code': 'repeated'})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()['data']['status'], 'rejected')
        self.assertIn('救济', ok.get_json()['relief'])

    def test_supplement_flow(self):
        """补正：复核人要求 → 申诉人提交 → 回到复核中，期限重算。"""
        rec = self.create()

        self.login(REVIEWER)
        r1 = self.client.post('/api/appeal/%s/supplement' % rec['id'],
                              json={'action': 'request',
                                    'items': ['扣款通知截图', '订单详情']})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.get_json()['data']['status'], 'supplement')

        self.login(APPLICANT)
        r2 = self.client.post('/api/appeal/%s/supplement' % rec['id'],
                              json={'action': 'submit', 'materials': ['a.jpg', 'b.jpg']})
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.get_json()['data']['status'], 'reviewing')

    def test_withdraw(self):
        """撤回：仅申诉人本人、且仅待受理/待补正状态可撤回。"""
        rec = self.create()

        # 他人撤回 403
        self.login(OTHER_APPLICANT)
        self.assertEqual(
            self.client.post('/api/appeal/%s/withdraw' % rec['id']).status_code, 403)

        # 本人撤回 200
        self.login(APPLICANT)
        self.assertEqual(
            self.client.post('/api/appeal/%s/withdraw' % rec['id']).status_code, 200)

    # ---------- 紧急恢复 ----------
    def test_emergency_restore_word_filter(self):
        """词库误拦：生成解封动作 + 规则回填动作（否则同一误拦会重复发生）。"""
        rec = self.create(business_line='secondhand', type='false_block',
                          request='restore', original_level='L2',
                          original_action={'type': 'delist', 'level': 'L2'},
                          reason='红酒杯属于餐具，被红酒关键词错误拦截')

        self.login(REVIEWER)
        resp = self.client.post('/api/appeal/%s/emergency-restore' % rec['id'], json={
            'reason': 'word_filter_misblock',
            'rule_id': 'D03',
            'exclude_keyword': '酒杯',
        })
        self.assertEqual(resp.status_code, 200)

        effects = _read(EFFECTS_FILE)
        actions = {e['action'] for e in effects}
        self.assertEqual(actions, {'unblock_content', 'rule_backfill'})

        backfill = next(e for e in effects if e['action'] == 'rule_backfill')
        self.assertEqual(backfill['payload']['rule_id'], 'D03')
        self.assertEqual(backfill['payload']['exclude_keyword'], '酒杯')

    # ---------- 二次复核 ----------
    def test_reexamine_only_l4(self):
        """二次复核只对 L4 开放，L2 工单申请应被拒绝。"""
        rec = self.create(original_level='L2',
                          original_action={'type': 'delist', 'level': 'L2'})
        self.accept_ok(rec['id'])
        self.login(REVIEWER)
        self.client.post('/api/appeal/%s/review' % rec['id'],
                         json={'conclusion': 'maintain', 'note': '维持'})

        self.login(APPLICANT)
        resp = self.client.post('/api/appeal/%s/reexamine' % rec['id'],
                                json={'members': ['A', 'B', 'C']})
        self.assertEqual(resp.status_code, 409)
        self.assertIn('L4', resp.get_json()['msg'])

    def test_reexamine_full_flow(self):
        """L4 完整链路：维持 → 申请 → 委员会撤销 → 终局并生成回写。"""
        rec = self.create()
        self.accept_ok(rec['id'], REVIEWER)
        self.login(REVIEWER)
        self.client.post('/api/appeal/%s/review' % rec['id'],
                         json={'conclusion': 'maintain', 'note': '轨迹与照片足以证明未送达'})

        self.login(APPLICANT)
        r1 = self.client.post('/api/appeal/%s/reexamine' % rec['id'],
                              json={'members': ['A', 'B', 'C']})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.get_json()['data']['status'], 'reexamining')

        self.login('A')
        r2 = self.client.post('/api/appeal/%s/reexamine/decide' % rec['id'],
                              json={'conclusion': 'revoke', 'note': '委员会认定证据不足'})
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.get_json()['data']['final'])

        # 二次复核撤销同样要生成回写（默认关店场景 → restore_shop）
        self.assertIn('restore_shop', {e['action'] for e in _read(EFFECTS_FILE)})

    def test_reexamine_members_must_be_min_three(self):
        """委员会人数不足 3 人应拒绝。"""
        rec = self.create()
        self.accept_ok(rec['id'])
        self.login(REVIEWER)
        self.client.post('/api/appeal/%s/review' % rec['id'],
                         json={'conclusion': 'maintain', 'note': '维持'})

        self.login(APPLICANT)
        resp = self.client.post('/api/appeal/%s/reexamine' % rec['id'],
                                json={'members': ['A', 'B']})
        self.assertEqual(resp.status_code, 400)

    # ---------- 发回重审 ----------
    def test_remand_keeps_ticket_open(self):
        """发回重审不结案：状态回到复核中、复核人清空、原复核人被加入回避名单。"""
        rec = self.create()
        self.accept_ok(rec['id'], REVIEWER)
        self.login(REVIEWER)
        resp = self.client.post('/api/appeal/%s/review' % rec['id'], json={
            'conclusion': 'remand',
            'note': '原处理未听取陈述，程序有瑕疵',
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()['data']
        self.assertEqual(data['status'], 'reviewing')
        self.assertEqual(data['reviewer'], '')
        self.assertIn(REVIEWER, data['original_reviewers'])

        # 原复核人不能再接手，换人应成功
        self.assertEqual(self.accept(rec['id'], REVIEWER).status_code, 409)
        self.assertEqual(self.accept(rec['id'], REVIEWER_2).status_code, 200)

    # ---------- 统计与规则 ----------
    def test_stats_and_rules(self):
        """统计口径：受理率 = 已受理/总数，撤销率 = 撤销或变更/已结案。"""
        rec = self.create()
        self.accept_ok(rec['id'])
        self.login(REVIEWER)
        self.client.post('/api/appeal/%s/review' % rec['id'],
                         json={'conclusion': 'revoke', 'note': '撤销原处理，证据不足'})

        stats = self.client.get('/api/appeal/stats').get_json()['data']
        self.assertEqual(stats['total'], 1)
        self.assertEqual(stats['accepted'], 1)
        self.assertEqual(stats['closed'], 1)
        self.assertEqual(stats['overturn_rate'], 100.0)

        rules = self.client.get('/api/appeal/rules').get_json()['data']
        self.assertEqual(rules['timeouts']['review_workdays'], 5)
        self.assertEqual(rules['second_review_requires_level'], 'L4')
        self.assertIn('merchant', rules['business_lines'])

    def test_rules_endpoint_public(self):
        """规则接口不要求登录，便于前端在登录前渲染枚举。"""
        with self.client.session_transaction() as sess:
            sess.clear()
        self.assertEqual(self.client.get('/api/appeal/rules').status_code, 200)


if __name__ == '__main__':
    unittest.main(verbosity=2)
