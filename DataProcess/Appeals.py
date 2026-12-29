"""申诉与复核模块（Flask 蓝图）

实现《申诉与复核流程》的工单、状态机、回避校验与执行回写。

数据文件
--------
data/appeals.json          申诉工单列表
data/appeal_effects.json   执行回写队列（待业务模块消费）
data/appeal_config.json    时限、复核人名册、节假日

工单状态机
----------
    pending ──accept──▶ reviewing ──review──▶ closed
       │                   ▲                    │
       ├──reject──▶ rejected                   │
       ├──supplement(request)──▶ supplement ──submit──▶ reviewing
       ├──withdraw──▶ withdrawn
       └──emergency-restore（不改变状态，仅标记与置顶）

    closed(L4 且结论为 maintain/change) ──reexamine──▶ reexamining ──decide──▶ closed

关键规则
--------
1. 回避：复核人不得为申诉人本人、原处理人、原复核人、利害关系人。
2. 非法加重：复核结论为 change 时，新措施任一维度重于原措施即拒绝（禁止不利变更）。
3. 执行回写：撤销/变更不直接改业务数据，而是写入 appeal_effects.json 待执行队列。
4. 时限：按工作日计算，自动跳过周末与 config.holidays 中的日期。

接口一览
--------
POST /api/appeal/create                      提交申诉
GET  /api/appeal/list                        工单列表
GET  /api/appeal/<id>                        工单详情（含时间线、可用操作）
POST /api/appeal/<id>/accept                 受理并分案（含回避校验）
POST /api/appeal/<id>/reject                 不予受理
POST /api/appeal/<id>/supplement             要求补正 / 提交补正
POST /api/appeal/<id>/review                 提交复核结论
POST /api/appeal/<id>/reexamine              申请二次复核（仅 L4）
POST /api/appeal/<id>/reexamine/decide       二次复核结论
POST /api/appeal/<id>/emergency-restore      紧急恢复（词库误拦等四种情形）
POST /api/appeal/<id>/withdraw               申诉人撤回
GET  /api/appeal/effects                     执行回写队列
POST /api/appeal/effects/<id>/done           标记回写动作已执行
GET  /api/appeal/stats                       统计指标
GET  /api/appeal/rules                       时限与枚举（供前端渲染）
"""
import json
import uuid

from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

appeal_bp = Blueprint('appeal', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent
APPEALS_FILE = BASE_DIR / 'data' / 'appeals.json'
EFFECTS_FILE = BASE_DIR / 'data' / 'appeal_effects.json'
CONFIG_FILE = BASE_DIR / 'data' / 'appeal_config.json'

DT_FMT = '%Y-%m-%d %H:%M:%S'

# ============ 枚举与标签 ============
BUSINESS_LINES = {
    'merchant': '商家',
    'delivery': '配送',
    'secondhand': '闲置交易',
}

APPEAL_TYPES = {
    'penalty': '处罚申诉',
    'dispute': '争议协调申诉',
    'false_block': '误拦申诉',
    'settlement': '结算申诉',
    'admission': '准入申诉',
}

REQUESTS = {
    'revoke': '撤销',
    'change': '变更',
    'restore': '恢复',
    'refund': '退款',
}

STATUSES = {
    'pending': '待受理',
    'supplement': '待补正',
    'reviewing': '复核中',
    'reexamining': '二次复核中',
    'closed': '已结案',
    'rejected': '不予受理',
    'withdrawn': '已撤回',
}

CONCLUSIONS = {
    'maintain': '维持',
    'revoke': '撤销',
    'change': '变更',
    'remand': '发回重审',
}

REJECT_REASONS = {
    'in_litigation': '已进入诉讼、仲裁或行政程序',
    'repeated': '同一事项已复核且无新证据',
    'unauthorized': '非处理措施的相对方且未获授权',
    'expired': '超过申诉期限且无正当理由',
    'unclear': '诉求不明确、无法识别具体处理决定',
    'abusive': '内容涉及侮辱、威胁、虚假陈述',
}

EMERGENCY_REASONS = {
    'system_error': '系统故障或数据错误',
    'word_filter_misblock': '禁限售词库误拦',
    'batch_misjudge': '同一规则批量误判',
    'wrong_target': '处理对象错误',
}

LEVEL_ORDER = {'L1': 1, 'L2': 2, 'L3': 3, 'L4': 4}

# 默认时限（工作日），可被 data/appeal_config.json 覆盖
DEFAULT_TIMEOUTS = {
    'appeal_window_days': 7,    # 申诉期限（自然日）
    'intake_workdays': 2,       # 形式审查
    'supplement_workdays': 3,   # 补正期限
    'review_workdays': 5,       # 复核期限
    'extension_workdays': 5,    # 可延长期限
    'reexamine_workdays': 5,    # 二次复核期限
    'execute_workdays': 3,      # 结论执行
    'emergency_hours': 24,      # 紧急恢复
}


# ============ 基础读写 ============
def _load_json(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, type(default)) else default
    except (OSError, json.JSONDecodeError):
        return default


def _save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _ensure_files():
    if not APPEALS_FILE.exists():
        _save_json(APPEALS_FILE, [])
    if not EFFECTS_FILE.exists():
        _save_json(EFFECTS_FILE, [])


def _load_appeals():
    _ensure_files()
    return _load_json(APPEALS_FILE, [])


def _save_appeals(appeals):
    _save_json(APPEALS_FILE, appeals)


def _load_effects():
    _ensure_files()
    return _load_json(EFFECTS_FILE, [])


def _save_effects(effects):
    _save_json(EFFECTS_FILE, effects)


def _config():
    cfg = _load_json(CONFIG_FILE, {}) or {}
    timeouts = dict(DEFAULT_TIMEOUTS)
    timeouts.update(cfg.get('timeouts') or {})
    return {
        'reviewer_ids': [str(x) for x in (cfg.get('reviewer_ids') or [])],
        'admin_ids': [str(x) for x in (cfg.get('admin_ids') or [])],
        'holidays': set(cfg.get('holidays') or []),
        'allow_any_logged_in_as_reviewer': bool(
            cfg.get('allow_any_logged_in_as_reviewer', True)
        ),
        'timeouts': timeouts,
    }


# ============ 时间工具 ============
def _now():
    return datetime.now()


def _fmt(dt):
    return dt.strftime(DT_FMT)


def _parse(text):
    try:
        return datetime.strptime(str(text), DT_FMT)
    except (TypeError, ValueError):
        return None


def _add_workdays(start, days, holidays=None):
    """在 start 之后加 days 个工作日（跳过周末与节假日）。"""
    holidays = holidays or set()
    cur = start
    added = 0
    guard = 0
    while added < int(days) and guard < 400:
        guard += 1
        cur += timedelta(days=1)
        if cur.weekday() >= 5:
            continue
        if cur.strftime('%Y-%m-%d') in holidays:
            continue
        added += 1
    return cur


def _due_after(workdays):
    cfg = _config()
    return _fmt(_add_workdays(_now(), workdays, cfg['holidays']))


# ============ 权限 ============
def _current_uid():
    uid = session.get('id')
    return str(uid) if uid else None


def _roles():
    roles = session.get('roles') or []
    return roles if isinstance(roles, list) else []


def _is_admin(uid):
    # 管理员身份统一取 session 中的 admin 角色
    return 'admin' in _roles()


def _is_reviewer(uid):
    cfg = _config()
    if uid in cfg['reviewer_ids'] or _is_admin(uid):
        return True
    return cfg['allow_any_logged_in_as_reviewer']


def _conflict_reason(rec, reviewer_id):
    """返回回避理由；无冲突返回 None。"""
    rid = str(reviewer_id or '')
    if not rid:
        return '复核人不能为空'
    if rid == str(rec.get('applicant_id') or ''):
        return '复核人不得为申诉人本人'
    if rid == str(rec.get('original_handler') or ''):
        return '复核人不得为原处理人'
    if rid in {str(x) for x in (rec.get('original_reviewers') or [])}:
        return '原复核人不得再次复核本案'
    if rid in {str(x) for x in (rec.get('conflict_ids') or [])}:
        return '复核人与本案存在利害关系，应回避'
    return None


# ============ 工单工具 ============
def _find(appeals, appeal_id):
    return next((a for a in appeals if str(a.get('id')) == str(appeal_id)), None)


def _timeline(rec, action, operator, note=''):
    rec.setdefault('timeline', []).append({
        'time': _fmt(_now()),
        'action': action,
        'operator': str(operator or ''),
        'note': str(note or ''),
    })


def _payload():
    if request.is_json:
        return request.get_json(silent=True) or {}
    return request.form.to_dict()


def _is_overdue(rec):
    if rec.get('status') in ('closed', 'rejected', 'withdrawn'):
        return False
    due = _parse(rec.get('due_at'))
    return bool(due and due < _now())


def _with_runtime(rec):
    item = dict(rec)
    item['status_label'] = STATUSES.get(rec.get('status'), rec.get('status'))
    item['business_line_label'] = BUSINESS_LINES.get(rec.get('business_line'), '')
    item['type_label'] = APPEAL_TYPES.get(rec.get('type'), '')
    item['request_label'] = REQUESTS.get(rec.get('request'), '')
    item['conclusion_label'] = CONCLUSIONS.get(rec.get('conclusion'), '')
    item['overdue'] = _is_overdue(rec)
    return item


def _actions_for(rec, uid):
    """当前用户在该工单上可执行的操作，供前端渲染按钮。"""
    status = rec.get('status')
    is_applicant = uid == str(rec.get('applicant_id') or '')
    reviewer = _is_reviewer(uid)
    acts = []

    if status == 'pending':
        if reviewer:
            acts += ['accept', 'reject', 'request_supplement', 'emergency_restore']
        if is_applicant:
            acts.append('withdraw')
    elif status == 'supplement':
        if is_applicant:
            acts.append('submit_supplement')
        if reviewer:
            acts.append('emergency_restore')
    elif status == 'reviewing':
        if reviewer and (rec.get('reviewer') in ('', uid) or _is_admin(uid)):
            acts.append('review')
    elif status == 'closed':
        if (reviewer and rec.get('original_level') == 'L4'
                and rec.get('conclusion') in ('maintain', 'change')
                and (is_applicant or _is_admin(uid))):
            acts.append('reexamine')
    elif status == 'reexamining':
        if reviewer:
            acts.append('reexamine_decide')
    return acts


# ============ 禁止不利变更 ============
def _num(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _is_heavier(new_action, old_action):
    """新措施是否重于原措施（任一维度更大即为加重）。"""
    new_action = new_action or {}
    old_action = old_action or {}
    if LEVEL_ORDER.get(new_action.get('level'), 0) > LEVEL_ORDER.get(old_action.get('level'), 0):
        return True
    for key in ('score', 'money', 'days'):
        if _num(new_action.get(key)) > _num(old_action.get(key)):
            return True
    return False


# ============ 执行回写 ============
def _add_effect(rec, action, payload, operator):
    effects = _load_effects()
    effect = {
        'id': 'EF' + uuid.uuid4().hex[:10].upper(),
        'appeal_id': rec.get('id'),
        'business_line': rec.get('business_line'),
        'target_type': rec.get('target_type'),
        'target_id': rec.get('target_id'),
        'action': action,
        'payload': payload,
        'status': 'pending',
        'created_at': _fmt(_now()),
        'executed_at': '',
        'executed_by': '',
        'operator': str(operator or ''),
    }
    effects.insert(0, effect)
    _save_effects(effects)
    return effect


def _effects_for(rec, operator, new_action=None):
    """根据原措施与复核结论生成回写动作。

    撤销：把原措施逐项反向。
    变更：按原措施与新措施的差额反向。
    """
    original = rec.get('original_action') or {}
    base = new_action if new_action else {}
    is_change = bool(new_action)

    def delta(field):
        return max(_num(original.get(field)) - _num(base.get(field)), 0.0)

    created = []
    score = delta('score')
    money = delta('money')
    days = delta('days')

    if score > 0:
        created.append(_add_effect(
            rec, 'restore_score', {'amount': score}, operator))
    if money > 0:
        created.append(_add_effect(
            rec, 'refund_money', {'amount': round(money, 2)}, operator))
    if days > 0:
        created.append(_add_effect(
            rec, 'restore_access', {'days': days}, operator))

    action_type = original.get('type') or ''
    if action_type == 'delist':
        created.append(_add_effect(
            rec, 'restore_listing',
            {'target_type': rec.get('target_type'), 'target_id': rec.get('target_id')},
            operator))
    elif action_type == 'close_shop':
        created.append(_add_effect(
            rec, 'restore_shop', {'shop_id': rec.get('target_id')}, operator))
    elif action_type == 'ban':
        created.append(_add_effect(
            rec, 'restore_account', {'user_id': rec.get('target_id')}, operator))

    if is_change:
        created.append(_add_effect(
            rec, 'adjust_penalty',
            {'original': original, 'new': base, 'recommend_manual_check': True},
            operator))

    return created


# ============ 页面路由 ============
@appeal_bp.route('/MyAppeals')
def my_appeals_page():
    """用户端「我的申诉」：提交、查看进度、补正、撤回。"""
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template(
        'Students/MyAppeals.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


@appeal_bp.route('/AppealDesk')
@appeal_bp.route('/Admin/AppealDesk')
def appeal_desk_page():
    """复核台：待办工单、受理分案、提交复核结论、二次复核。"""
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template(
        'Admin/AppealDesk.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


@appeal_bp.route('/AppealEffects')
@appeal_bp.route('/Admin/AppealEffects')
def appeal_effects_page():
    """管理端：执行回写队列。"""
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template(
        'Admin/AppealEffects.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


# ============ 接口：提交申诉 ============
@appeal_bp.route('/api/appeal/create', methods=['POST'])
def create_appeal():
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    data = _payload()
    business_line = str(data.get('business_line') or '').strip()
    appeal_type = str(data.get('type') or '').strip()
    req = str(data.get('request') or '').strip()
    reason = str(data.get('reason') or '').strip()

    if business_line not in BUSINESS_LINES:
        return jsonify({'code': 400, 'msg': '业务线不合法'}), 400
    if appeal_type not in APPEAL_TYPES:
        return jsonify({'code': 400, 'msg': '申诉类型不合法'}), 400
    if req not in REQUESTS:
        return jsonify({'code': 400, 'msg': '申诉请求不合法'}), 400
    if len(reason) < 5:
        return jsonify({'code': 400, 'msg': '请填写具体的事实与理由（不少于 5 字）'}), 400

    original_action = data.get('original_action')
    if original_action is not None and not isinstance(original_action, dict):
        return jsonify({'code': 400, 'msg': 'original_action 应为对象'}), 400
    original_action = original_action or {}

    evidence = data.get('evidence') or []
    if not isinstance(evidence, list):
        return jsonify({'code': 400, 'msg': 'evidence 应为数组'}), 400

    rec = {
        'id': 'AP' + _now().strftime('%Y%m%d') + uuid.uuid4().hex[:6].upper(),
        'business_line': business_line,
        'type': appeal_type,
        'applicant_id': uid,
        'applicant_role': '/'.join(_roles()),
        'target_type': str(data.get('target_type') or '').strip(),
        'target_id': str(data.get('target_id') or '').strip(),
        'related_record_id': str(data.get('related_record_id') or '').strip(),
        'original_handler': str(data.get('original_handler') or '').strip(),
        'original_level': str(data.get('original_level')
                               or original_action.get('level') or '').strip().upper(),
        'original_action': original_action,
        'request': req,
        'reason': reason,
        'evidence': evidence,
        'conflict_ids': [str(x) for x in (data.get('conflict_ids') or [])],
        'status': 'pending',
        'original_reviewers': [],
        'reviewer': '',
        'conclusion': '',
        'conclusion_note': '',
        'new_action': None,
        'elements': {},
        'supplementary_items': [],
        'supplementary_materials': [],
        'reject_reason': '',
        'emergency_restored': False,
        'emergency_reason': '',
        'emergency_at': '',
        'reexamine_members': [],
        'created_at': _fmt(_now()),
        'accepted_at': '',
        'supplement_at': '',
        'closed_at': '',
        'due_at': '',
        'timeline': [],
    }
    rec['due_at'] = _due_after(_config()['timeouts']['intake_workdays'])
    _timeline(rec, 'create', uid, f'提交{APPEAL_TYPES[appeal_type]}')

    appeals = _load_appeals()
    appeals.insert(0, rec)
    _save_appeals(appeals)

    return jsonify({
        'code': 200,
        'msg': '申诉已提交',
        'data': _with_runtime(rec),
        'actions': _actions_for(rec, uid),
    })


# ============ 接口：列表 / 详情 ============
@appeal_bp.route('/api/appeal/list', methods=['GET'])
def list_appeals():
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录', 'data': []}), 401

    business_line = request.args.get('business_line')
    status = request.args.get('status')
    mine = request.args.get('mine') in ('1', 'true', 'yes')
    only_overdue = request.args.get('overdue') in ('1', 'true', 'yes')

    appeals = _load_appeals()
    # 非复核人只能看自己的工单
    if mine or not _is_reviewer(uid):
        appeals = [a for a in appeals if str(a.get('applicant_id')) == uid]
    if business_line:
        appeals = [a for a in appeals if a.get('business_line') == business_line]
    if status:
        appeals = [a for a in appeals if a.get('status') == status]

    items = [_with_runtime(a) for a in appeals]
    if only_overdue:
        items = [a for a in items if a['overdue']]

    items.sort(key=lambda x: str(x.get('created_at', '')), reverse=True)
    return jsonify({
        'code': 200,
        'count': len(items),
        'data': items,
    })


@appeal_bp.route('/api/appeal/<appeal_id>', methods=['GET'])
def appeal_detail(appeal_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    appeals = _load_appeals()
    rec = _find(appeals, appeal_id)
    if rec is None:
        return jsonify({'code': 404, 'msg': '工单不存在'}), 404
    if str(rec.get('applicant_id')) != uid and not _is_reviewer(uid):
        return jsonify({'code': 403, 'msg': '无权查看该工单'}), 403

    return jsonify({
        'code': 200,
        'data': _with_runtime(rec),
        'actions': _actions_for(rec, uid),
    })


# ============ 接口：受理 / 不予受理 ============
@appeal_bp.route('/api/appeal/<appeal_id>/accept', methods=['POST'])
def accept_appeal(appeal_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    if not _is_reviewer(uid):
        return jsonify({'code': 403, 'msg': '无复核权限'}), 403

    appeals = _load_appeals()
    rec = _find(appeals, appeal_id)
    if rec is None:
        return jsonify({'code': 404, 'msg': '工单不存在'}), 404
    if rec.get('status') != 'pending':
        # 发回重审后状态回到 reviewing 且复核人为空，允许重新分案
        remanded = rec.get('status') == 'reviewing' and not rec.get('reviewer')
        if not remanded:
            return jsonify({'code': 409, 'msg': f"当前状态为{STATUSES.get(rec.get('status'))}，不能受理"}), 409

    data = _payload()
    reviewer = str(data.get('reviewer_id') or '').strip()

    # 未指定复核人时，从名册中挑第一个无冲突的；名册为空则由受理人本人复核
    if not reviewer:
        cfg = _config()
        candidates = [x for x in cfg['reviewer_ids']
                      if not _conflict_reason(rec, x)]
        if not candidates and not _conflict_reason(rec, uid):
            candidates = [uid]
        if not candidates:
            own = _conflict_reason(rec, uid)
            hint = f'（您本人：{own}）' if own else ''
            return jsonify({
                'code': 409,
                'msg': f'暂无无冲突的复核人{hint}，请指定其他复核人或维护 appeal_config.json 的 reviewer_ids',
            }), 409
        reviewer = candidates[0]

    reason = _conflict_reason(rec, reviewer)
    if reason:
        return jsonify({
            'code': 409,
            'msg': f'回避校验未通过：{reason}',
            'conflict': reason,
        }), 409

    timeout = _config()['timeouts']
    rec['status'] = 'reviewing'
    rec['reviewer'] = reviewer
    rec['accepted_at'] = _fmt(_now())
    rec['due_at'] = _due_after(timeout['review_workdays'])
    rec.setdefault('original_reviewers', []).append(reviewer)
    _timeline(rec, 'accept', uid, f'受理并分派给 {reviewer}')
    _save_appeals(appeals)

    return jsonify({
        'code': 200,
        'msg': '已受理',
        'data': _with_runtime(rec),
        'actions': _actions_for(rec, uid),
    })


@appeal_bp.route('/api/appeal/<appeal_id>/reject', methods=['POST'])
def reject_appeal(appeal_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    if not _is_reviewer(uid):
        return jsonify({'code': 403, 'msg': '无复核权限'}), 403

    appeals = _load_appeals()
    rec = _find(appeals, appeal_id)
    if rec is None:
        return jsonify({'code': 404, 'msg': '工单不存在'}), 404
    if rec.get('status') != 'pending':
        return jsonify({'code': 409, 'msg': '仅待受理工单可作出不予受理决定'}), 409

    data = _payload()
    code_ = str(data.get('reason_code') or '').strip()
    if code_ not in REJECT_REASONS:
        return jsonify({'code': 400, 'msg': '不予受理理由不合法'}), 400

    rec['status'] = 'rejected'
    rec['reject_reason'] = code_
    rec['closed_at'] = _fmt(_now())
    rec['due_at'] = ''
    _timeline(rec, 'reject', uid, REJECT_REASONS[code_])
    _save_appeals(appeals)

    return jsonify({
        'code': 200,
        'msg': '已作出不予受理决定',
        'data': _with_runtime(rec),
        'relief': '您仍可依法向市场监管、人社部门投诉，或通过诉讼等途径寻求救济。',
    })


# ============ 接口：补正 ============
@appeal_bp.route('/api/appeal/<appeal_id>/supplement', methods=['POST'])
def supplement_appeal(appeal_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    appeals = _load_appeals()
    rec = _find(appeals, appeal_id)
    if rec is None:
        return jsonify({'code': 404, 'msg': '工单不存在'}), 404

    data = _payload()
    action = str(data.get('action') or '').strip()
    timeout = _config()['timeouts']

    if action == 'request':
        if not _is_reviewer(uid):
            return jsonify({'code': 403, 'msg': '无复核权限'}), 403
        if rec.get('status') not in ('pending', 'reviewing'):
            return jsonify({'code': 409, 'msg': '当前状态不能要求补正'}), 409
        items = data.get('items') or []
        if not isinstance(items, list) or not items:
            return jsonify({'code': 400, 'msg': '请一次性列明需补正的全部材料'}), 400

        rec['status'] = 'supplement'
        rec['supplementary_items'] = [str(x) for x in items]
        rec['supplement_at'] = _fmt(_now())
        rec['due_at'] = _due_after(timeout['supplement_workdays'])
        _timeline(rec, 'request_supplement', uid, '；'.join(str(x) for x in items))

    elif action == 'submit':
        if str(rec.get('applicant_id')) != uid:
            return jsonify({'code': 403, 'msg': '仅申诉人可提交补正材料'}), 403
        if rec.get('status') != 'supplement':
            return jsonify({'code': 409, 'msg': '当前状态无需补正'}), 409

        materials = data.get('materials') or []
        if not isinstance(materials, list):
            return jsonify({'code': 400, 'msg': 'materials 应为数组'}), 400

        rec['status'] = 'reviewing'
        rec['supplementary_materials'] = materials
        rec['due_at'] = _due_after(timeout['review_workdays'])
        _timeline(rec, 'submit_supplement', uid, f'提交 {len(materials)} 项材料')

    else:
        return jsonify({'code': 400, 'msg': "action 应为 request 或 submit"}), 400

    _save_appeals(appeals)
    return jsonify({
        'code': 200,
        'msg': '已更新',
        'data': _with_runtime(rec),
        'actions': _actions_for(rec, uid),
    })


# ============ 接口：复核结论 ============
@appeal_bp.route('/api/appeal/<appeal_id>/review', methods=['POST'])
def review_appeal(appeal_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    if not _is_reviewer(uid):
        return jsonify({'code': 403, 'msg': '无复核权限'}), 403

    appeals = _load_appeals()
    rec = _find(appeals, appeal_id)
    if rec is None:
        return jsonify({'code': 404, 'msg': '工单不存在'}), 404
    if rec.get('status') != 'reviewing':
        return jsonify({'code': 409, 'msg': '仅复核中工单可提交结论'}), 409
    if str(rec.get('reviewer')) not in ('', uid) and not _is_admin(uid):
        return jsonify({'code': 403, 'msg': '该工单已分派给其他复核人'}), 403
    # 发回重审后，原复核人不得再次接手本案（管理员除外）
    if (uid in {str(x) for x in (rec.get('original_reviewers') or [])}
            and uid != str(rec.get('reviewer') or '')
            and not _is_admin(uid)):
        return jsonify({'code': 409, 'msg': '原复核人不得再次复核本案'}), 409

    data = _payload()
    conclusion = str(data.get('conclusion') or '').strip()
    if conclusion not in CONCLUSIONS:
        return jsonify({'code': 400, 'msg': '复核结论不合法'}), 400

    note = str(data.get('note') or '').strip()
    if conclusion in ('revoke', 'change', 'remand') and len(note) < 5:
        return jsonify({'code': 400, 'msg': '撤销／变更／发回须说明理由'}), 400

    elements = data.get('elements') or {}
    if elements and not isinstance(elements, dict):
        return jsonify({'code': 400, 'msg': 'elements 应为对象'}), 400
    missing = [k for k in ('fact', 'evidence', 'basis', 'procedure', 'proportion')
               if not (elements or {}).get(k)]

    new_action = data.get('new_action')
    if new_action is not None and not isinstance(new_action, dict):
        return jsonify({'code': 400, 'msg': 'new_action 应为对象'}), 400

    # 禁止不利变更
    if conclusion == 'change':
        if not new_action:
            return jsonify({'code': 400, 'msg': '变更结论须提供 new_action'}), 400
        if _is_heavier(new_action, rec.get('original_action') or {}):
            return jsonify({
                'code': 409,
                'msg': '复核不得加重对申诉人的处理；如发现新的严重违规，请另案立案',
            }), 409

    rec['conclusion'] = conclusion
    rec['conclusion_note'] = note
    rec['elements'] = elements or {}
    rec['reviewer'] = str(rec.get('reviewer') or uid)

    if conclusion == 'remand':
        # 发回重审：不结案，换人重做
        rec['status'] = 'reviewing'
        rec.setdefault('original_reviewers', []).append(uid)
        rec['reviewer'] = ''
        rec['due_at'] = _due_after(_config()['timeouts']['review_workdays'])
        _timeline(rec, 'remand', uid, note or '程序瑕疵，发回重审')
        _save_appeals(appeals)
        return jsonify({
            'code': 200,
            'msg': '已发回重审，将由新的承办人重新处理',
            'data': _with_runtime(rec),
            'actions': _actions_for(rec, uid),
        })

    rec['status'] = 'closed'
    rec['closed_at'] = _fmt(_now())
    rec['due_at'] = ''
    rec['new_action'] = new_action
    _timeline(rec, 'review', uid, f"{CONCLUSIONS[conclusion]}；{note}")

    effects = []
    if conclusion == 'revoke':
        effects = _effects_for(rec, uid)
    elif conclusion == 'change':
        effects = _effects_for(rec, uid, new_action)

    _save_appeals(appeals)

    resp = {
        'code': 200,
        'msg': f"复核完成：{CONCLUSIONS[conclusion]}",
        'data': _with_runtime(rec),
        'actions': _actions_for(rec, uid),
        'effects': [e['id'] for e in effects],
        'can_reexamine': (rec.get('original_level') == 'L4'
                          and conclusion in ('maintain', 'change')),
    }
    if missing:
        resp['warning'] = f"五要素未填写完整：{'、'.join(missing)}"
    return jsonify(resp)


# ============ 接口：二次复核 ============
@appeal_bp.route('/api/appeal/<appeal_id>/reexamine', methods=['POST'])
def reexamine_appeal(appeal_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    appeals = _load_appeals()
    rec = _find(appeals, appeal_id)
    if rec is None:
        return jsonify({'code': 404, 'msg': '工单不存在'}), 404
    if rec.get('status') != 'closed':
        return jsonify({'code': 409, 'msg': '仅已结案工单可申请二次复核'}), 409
    if rec.get('original_level') != 'L4':
        return jsonify({'code': 409, 'msg': '二次复核仅适用于永久封禁、关店、终止合作（L4）'}), 409
    if rec.get('conclusion') not in ('maintain', 'change'):
        return jsonify({'code': 409, 'msg': '撤销类结论无需二次复核'}), 409
    if str(rec.get('applicant_id')) != uid and not _is_admin(uid):
        return jsonify({'code': 403, 'msg': '仅申诉人或管理员可申请二次复核'}), 403

    data = _payload()
    members = data.get('members') or []
    members = [str(x) for x in members if str(x).strip()]
    if len(members) < 3:
        return jsonify({'code': 400, 'msg': '二次复核须由 3 名成员合议'}), 400
    members = list(dict.fromkeys(members))  # 去重
    if len(members) < 3:
        return jsonify({'code': 400, 'msg': '成员不得重复'}), 400

    for member in members:
        reason = _conflict_reason(rec, member)
        if reason:
            return jsonify({
                'code': 409,
                'msg': f'成员 {member} 回避校验未通过：{reason}',
            }), 409
    if str(rec.get('reviewer')) in members:
        return jsonify({'code': 409, 'msg': '一次复核人不得参与二次复核'}), 409

    rec['status'] = 'reexamining'
    rec['reexamine_members'] = members
    rec['due_at'] = _due_after(_config()['timeouts']['reexamine_workdays'])
    _timeline(rec, 'reexamine', uid, '二次复核成员：' + '、'.join(members))
    _save_appeals(appeals)

    return jsonify({
        'code': 200,
        'msg': '已受理二次复核',
        'data': _with_runtime(rec),
        'actions': _actions_for(rec, uid),
    })


@appeal_bp.route('/api/appeal/<appeal_id>/reexamine/decide', methods=['POST'])
def reexamine_decide(appeal_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    appeals = _load_appeals()
    rec = _find(appeals, appeal_id)
    if rec is None:
        return jsonify({'code': 404, 'msg': '工单不存在'}), 404
    if rec.get('status') != 'reexamining':
        return jsonify({'code': 409, 'msg': '当前不在二次复核中'}), 409
    if uid not in {str(x) for x in (rec.get('reexamine_members') or [])} and not _is_admin(uid):
        return jsonify({'code': 403, 'msg': '仅复核委员会成员可作出结论'}), 403

    data = _payload()
    conclusion = str(data.get('conclusion') or '').strip()
    if conclusion not in ('maintain', 'revoke', 'change'):
        return jsonify({'code': 400, 'msg': '二次复核结论应为维持、撤销或变更'}), 400

    new_action = data.get('new_action')
    if conclusion == 'change':
        if not new_action:
            return jsonify({'code': 400, 'msg': '变更结论须提供 new_action'}), 400
        if _is_heavier(new_action, rec.get('original_action') or {}):
            return jsonify({'code': 409, 'msg': '复核不得加重处理'}), 409

    rec['status'] = 'closed'
    rec['conclusion'] = conclusion
    rec['conclusion_note'] = str(data.get('note') or '').strip()
    rec['new_action'] = new_action
    rec['closed_at'] = _fmt(_now())
    rec['due_at'] = ''
    rec['final'] = True
    _timeline(rec, 'reexamine_decide', uid, f"终局结论：{CONCLUSIONS[conclusion]}")

    effects = []
    if conclusion == 'revoke':
        effects = _effects_for(rec, uid)
    elif conclusion == 'change':
        effects = _effects_for(rec, uid, new_action)

    _save_appeals(appeals)

    return jsonify({
        'code': 200,
        'msg': f"二次复核完成：{CONCLUSIONS[conclusion]}（平台内部终局）",
        'data': _with_runtime(rec),
        'effects': [e['id'] for e in effects],
        'relief': '平台结论不影响您依法投诉、申请仲裁或提起诉讼。',
    })


# ============ 接口：紧急恢复 / 撤回 ============
@appeal_bp.route('/api/appeal/<appeal_id>/emergency-restore', methods=['POST'])
def emergency_restore(appeal_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    if not _is_reviewer(uid):
        return jsonify({'code': 403, 'msg': '无复核权限'}), 403

    appeals = _load_appeals()
    rec = _find(appeals, appeal_id)
    if rec is None:
        return jsonify({'code': 404, 'msg': '工单不存在'}), 404
    if rec.get('status') in ('closed', 'rejected', 'withdrawn'):
        return jsonify({'code': 409, 'msg': '已结案工单不适用紧急恢复'}), 409

    data = _payload()
    reason = str(data.get('reason') or '').strip()
    if reason not in EMERGENCY_REASONS:
        return jsonify({'code': 400, 'msg': '紧急恢复原因不合法'}), 400

    hours = _config()['timeouts']['emergency_hours']
    rec['emergency_restored'] = True
    rec['emergency_reason'] = reason
    rec['emergency_at'] = _fmt(_now())
    rec['emergency_due_at'] = _fmt(_now() + timedelta(hours=hours))
    rec['priority'] = 'high'
    _timeline(rec, 'emergency_restore', uid, EMERGENCY_REASONS[reason])

    effects = []
    # 先恢复：写入立即生效的回写动作
    if reason == 'word_filter_misblock':
        effects.append(_add_effect(
            rec, 'unblock_content',
            {'target_type': rec.get('target_type'), 'target_id': rec.get('target_id')},
            uid))
        effects.append(_add_effect(
            rec, 'rule_backfill',
            {'rule_id': data.get('rule_id', ''), 'exclude_keyword': data.get('exclude_keyword', '')},
            uid))
    else:
        effects.append(_add_effect(
            rec, 'restore_access',
            {'reason': reason, 'target_type': rec.get('target_type'),
             'target_id': rec.get('target_id')},
            uid))

    _save_appeals(appeals)
    return jsonify({
        'code': 200,
        'msg': f'已登记紧急恢复（{EMERGENCY_REASONS[reason]}），应在 {hours} 小时内完成',
        'data': _with_runtime(rec),
        'effects': [e['id'] for e in effects],
    })


@appeal_bp.route('/api/appeal/<appeal_id>/withdraw', methods=['POST'])
def withdraw_appeal(appeal_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    appeals = _load_appeals()
    rec = _find(appeals, appeal_id)
    if rec is None:
        return jsonify({'code': 404, 'msg': '工单不存在'}), 404
    if str(rec.get('applicant_id')) != uid:
        return jsonify({'code': 403, 'msg': '仅申诉人可撤回'}), 403
    if rec.get('status') not in ('pending', 'supplement'):
        return jsonify({'code': 409, 'msg': '仅待受理或待补正工单可撤回'}), 409

    rec['status'] = 'withdrawn'
    rec['closed_at'] = _fmt(_now())
    rec['due_at'] = ''
    _timeline(rec, 'withdraw', uid, '申诉人撤回')
    _save_appeals(appeals)

    return jsonify({'code': 200, 'msg': '已撤回', 'data': _with_runtime(rec)})


# ============ 接口：执行回写队列 ============
@appeal_bp.route('/api/appeal/effects', methods=['GET'])
def list_effects():
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录', 'data': []}), 401
    if not _is_reviewer(uid):
        return jsonify({'code': 403, 'msg': '无复核权限'}), 403

    status = request.args.get('status')
    business_line = request.args.get('business_line')
    effects = _load_effects()
    if status:
        effects = [e for e in effects if e.get('status') == status]
    if business_line:
        effects = [e for e in effects if e.get('business_line') == business_line]
    return jsonify({'code': 200, 'count': len(effects), 'data': effects})


@appeal_bp.route('/api/appeal/effects/<effect_id>/done', methods=['POST'])
def effect_done(effect_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    if not _is_reviewer(uid):
        return jsonify({'code': 403, 'msg': '无复核权限'}), 403

    effects = _load_effects()
    effect = next((e for e in effects if str(e.get('id')) == str(effect_id)), None)
    if effect is None:
        return jsonify({'code': 404, 'msg': '回写动作不存在'}), 404
    if effect.get('status') == 'done':
        return jsonify({'code': 200, 'msg': '该动作已执行', 'data': effect})

    data = _payload()
    effect['status'] = 'done'
    effect['executed_at'] = _fmt(_now())
    effect['executed_by'] = uid
    effect['note'] = str(data.get('note') or '')
    _save_effects(effects)

    return jsonify({'code': 200, 'msg': '已标记为执行完成', 'data': effect})


# ============ 接口：统计 / 规则 ============
@appeal_bp.route('/api/appeal/stats', methods=['GET'])
def appeal_stats():
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    if not _is_reviewer(uid):
        return jsonify({'code': 403, 'msg': '无复核权限'}), 403

    business_line = request.args.get('business_line')
    appeals = _load_appeals()
    if business_line:
        appeals = [a for a in appeals if a.get('business_line') == business_line]

    total = len(appeals)
    rejected = sum(1 for a in appeals if a.get('status') == 'rejected')
    withdrawn = sum(1 for a in appeals if a.get('status') == 'withdrawn')
    accepted = sum(1 for a in appeals if a.get('accepted_at'))
    closed = [a for a in appeals if a.get('status') == 'closed']
    overturned = [a for a in closed if a.get('conclusion') in ('revoke', 'change')]

    hours = []
    for a in closed:
        start = _parse(a.get('accepted_at'))
        end = _parse(a.get('closed_at'))
        if start and end:
            hours.append((end - start).total_seconds() / 3600)

    open_items = [a for a in appeals
                  if a.get('status') not in ('closed', 'rejected', 'withdrawn')]
    overdue = sum(1 for a in open_items if _is_overdue(a))
    l4 = [a for a in closed if a.get('original_level') == 'L4']

    def ratio(x, y):
        return round(x / y * 100, 1) if y else 0.0

    return jsonify({
        'code': 200,
        'data': {
            'total': total,
            'accepted': accepted,
            'closed': len(closed),
            'rejected': rejected,
            'withdrawn': withdrawn,
            'accept_rate': ratio(accepted, total),
            'overturn_rate': ratio(len(overturned), len(closed)),
            'avg_review_hours': round(sum(hours) / len(hours), 2) if hours else 0,
            'avg_review_days': round(sum(hours) / len(hours) / 24, 2) if hours else 0,
            'open': len(open_items),
            'overdue': overdue,
            'overdue_rate': ratio(overdue, len(open_items)),
            'reexamine_rate': ratio(len([a for a in l4 if a.get('final')]), len(l4)),
        },
    })


@appeal_bp.route('/api/appeal/rules', methods=['GET'])
def appeal_rules():
    cfg = _config()
    return jsonify({
        'code': 200,
        'data': {
            'timeouts': cfg['timeouts'],
            'holidays': sorted(cfg['holidays']),
            'business_lines': BUSINESS_LINES,
            'types': APPEAL_TYPES,
            'requests': REQUESTS,
            'statuses': STATUSES,
            'conclusions': CONCLUSIONS,
            'reject_reasons': REJECT_REASONS,
            'emergency_reasons': EMERGENCY_REASONS,
            'second_review_requires_level': 'L4',
        },
    })


# ============ 配送失败自动进入申诉流程 ============
def create_delivery_failure_appeal(applicant_id, order_id, reason,
                                   target_id='', buyer_id='',
                                   applicant_role='delivery'):
    """配送失败时自动生成一条配送争议申诉，等待管理员 / 复核人处理。"""
    _ensure_files()
    now = _now()
    rec = {
        'id': 'AP' + now.strftime('%Y%m%d') + uuid.uuid4().hex[:6].upper(),
        'business_line': 'delivery',
        'type': 'dispute',
        'applicant_id': str(applicant_id or ''),
        'applicant_role': str(applicant_role or 'delivery'),
        'target_type': 'order',
        'target_id': str(target_id or order_id),
        'related_record_id': str(order_id),
        'original_handler': '',
        'original_level': '',
        'original_action': {
            'desc': '配送失败',
            'reason': str(reason or ''),
            'buyerId': str(buyer_id or ''),
        },
        'request': 'change',
        'reason': str(reason or '配送失败，申请复核'),
        'evidence': [],
        'conflict_ids': [],
        'status': 'pending',
        'original_reviewers': [],
        'reviewer': '',
        'conclusion': '',
        'conclusion_note': '',
        'new_action': None,
        'elements': {},
        'supplementary_items': [],
        'supplementary_materials': [],
        'reject_reason': '',
        'emergency_restored': False,
        'emergency_reason': '',
        'emergency_at': '',
        'reexamine_members': [],
        'created_at': _fmt(now),
        'accepted_at': '',
        'supplement_at': '',
        'closed_at': '',
        'due_at': _due_after(_config()['timeouts']['intake_workdays']),
        'timeline': [],
    }
    _timeline(rec, 'create', str(applicant_id or ''), '配送失败自动申诉')
    appeals = _load_appeals()
    appeals.insert(0, rec)
    _save_appeals(appeals)
    return rec
