"""学生/商家资金处理模块（Flask 蓝图）

所有资金统一保存到 data/MoneyforStudent.json，格式：
    [
        {"id": "用户/商家 id", "money": 100.0},
        ...
    ]

充值、结算扣款、商家入账都通过本模块的函数完成。
账单统一保存到 data/BillforStudent.json，格式：
    [
        {"id": "用户id", "type": "recharge/consume",
         "title": "e卡充值", "amount": 100.0, "time": "2026-01-01 12:00:00"},
        ...
    ]
"""
import json
import math
import os
from datetime import datetime

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for, send_from_directory

money_bp = Blueprint('money', __name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MONEY_FILE = os.path.join(BASE_DIR, 'data', 'MoneyforStudent.json')
BILL_FILE = os.path.join(BASE_DIR, 'data', 'BillforStudent.json')


# ============ 数据读写 ============
def _ensure_file():
    if not os.path.exists(MONEY_FILE):
        os.makedirs(os.path.dirname(MONEY_FILE), exist_ok=True)
        with open(MONEY_FILE, 'w', encoding='utf-8') as f:
            json.dump([], f, ensure_ascii=False, indent=2)


def _load_money():
    _ensure_file()
    try:
        with open(MONEY_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                # 兼容 {id: money} 或 {id: {"id":..., "money":...}} 两种写法
                return [
                    v if isinstance(v, dict) else {"id": k, "money": v}
                    for k, v in data.items()
                ]
    except (json.JSONDecodeError, FileNotFoundError):
        return []
    return []


def _save_money(records):
    _ensure_file()
    with open(MONEY_FILE, 'w', encoding='utf-8') as f:
        json.dump(records, f, ensure_ascii=False, indent=2)


def _find_record(records, uid):
    return next((r for r in records if str(r.get('id')) == str(uid)), None)


# ============ 账单读写 ============
def _ensure_bill_file():
    if not os.path.exists(BILL_FILE):
        os.makedirs(os.path.dirname(BILL_FILE), exist_ok=True)
        with open(BILL_FILE, 'w', encoding='utf-8') as f:
            json.dump([], f, ensure_ascii=False, indent=2)


def _load_bills():
    _ensure_bill_file()
    try:
        with open(BILL_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, FileNotFoundError):
        return []


def _save_bills(bills):
    _ensure_bill_file()
    with open(BILL_FILE, 'w', encoding='utf-8') as f:
        json.dump(bills, f, ensure_ascii=False, indent=2)


def add_bill(uid, bill_type, title, amount):
    """新增一条账单记录（recharge=充值 / consume=消费）"""
    bill = {
        'id': str(uid),
        'type': bill_type,
        'title': str(title or ''),
        'amount': round(float(amount), 2),
        'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    }
    bills = _load_bills()
    bills.insert(0, bill)   # 最新的放最前
    _save_bills(bills)
    return bill


def get_bills(uid, bill_type=None):
    """返回某用户的账单，最新的在前"""
    if uid is None:
        return []
    bills = [b for b in _load_bills() if str(b.get('id')) == str(uid)]
    if bill_type in ('recharge', 'consume'):
        bills = [b for b in bills if b.get('type') == bill_type]
    bills.sort(key=lambda b: str(b.get('time', '')), reverse=True)
    return bills


# ============ 对外函数 ============
def get_balance(uid):
    """查询余额，无记录时返回 0.0"""
    if uid is None:
        return 0.0
    record = _find_record(_load_money(), uid)
    try:
        return round(float(record.get('money', 0)), 2) if record else 0.0
    except (TypeError, ValueError):
        return 0.0


def add_money(uid, amount):
    """入账（充值 / 商家收入），返回最新余额"""
    amount = round(float(amount), 2)
    records = _load_money()
    record = _find_record(records, uid)
    if record is None:
        record = {"id": str(uid), "money": 0.0}
        records.append(record)
    record['money'] = round(float(record.get('money', 0) or 0) + amount, 2)
    _save_money(records)
    return record['money']


def deduct_money(uid, amount):
    """扣款，返回 (是否成功, 扣款后余额)。

    余额不足时不修改文件，返回 (False, 当前余额)。
    """
    amount = round(float(amount), 2)
    records = _load_money()
    record = _find_record(records, uid)
    if record is None:
        record = {"id": str(uid), "money": 0.0}
        records.append(record)

    try:
        balance = round(float(record.get('money', 0) or 0), 2)
    except (TypeError, ValueError):
        balance = 0.0

    if balance < amount:
        return False, balance

    record['money'] = round(balance - amount, 2)
    _save_money(records)
    return True, record['money']


def _current_user_id():
    """用户 id 唯一来源：后端 session['id']"""
    return session.get('id')


def _valid_amount(raw):
    """校验金额，返回 float；非法返回 None"""
    try:
        amount = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(amount) or amount <= 0 or amount > 100000:
        return None
    return round(amount, 2)


# ============ 页面路由 ============
@money_bp.route('/CardAccount')
def card_account_page():
    """我的珞珈e卡（余额展示）"""
    if not _current_user_id():
        return redirect(url_for('login'))
    return render_template('Students/CardAccount.html')


@money_bp.route('/SchoolCard.png')
def school_card_image():
    """校园卡图片：直接读取 data/SchoolCard.png"""
    return send_from_directory(os.path.join(BASE_DIR, 'data'), 'SchoolCard.png')


@money_bp.route('/Topup')
def topup_page():
    """e卡充值"""
    if not _current_user_id():
        return redirect(url_for('login'))
    return render_template('Students/Topup.html')


@money_bp.route('/MyBill')
def my_bill_page():
    """我的账单"""
    if not _current_user_id():
        return redirect(url_for('login'))
    return render_template('Students/MyBill.html')


# ============ 接口路由 ============
@money_bp.route('/api/money', methods=['GET'])
def money_api():
    """当前登录用户的余额"""
    uid = _current_user_id()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    return jsonify({'code': 200, 'id': uid, 'money': get_balance(uid)})


@money_bp.route('/api/topup', methods=['POST'])
def topup_api():
    """充值：{amount: 金额}，写入 MoneyforStudent.json"""
    uid = _current_user_id()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    data = request.get_json(silent=True) or request.form
    amount = _valid_amount(data.get('amount'))
    if amount is None:
        return jsonify({'code': 400, 'msg': '请输入有效的充值金额'}), 400

    balance = add_money(uid, amount)
    try:
        add_bill(uid, 'recharge', 'e卡充值', amount)
    except OSError:
        pass
    return jsonify({
        'code': 200,
        'msg': '充值成功',
        'id': uid,
        'amount': amount,
        'money': balance,
    })


@money_bp.route('/api/bills', methods=['GET'])
def bills_api():
    """当前用户账单：?type=recharge / consume（不传或 all 返回全部）"""
    uid = _current_user_id()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录', 'data': []}), 401

    bill_type = request.args.get('type') or 'all'
    if bill_type not in ('all', 'recharge', 'consume'):
        bill_type = 'all'

    all_bills = get_bills(uid)
    data = all_bills if bill_type == 'all' else [
        b for b in all_bills if b.get('type') == bill_type
    ]
    summary = {
        'recharge': round(sum(float(b.get('amount', 0) or 0)
                             for b in all_bills if b.get('type') == 'recharge'), 2),
        'consume': round(sum(float(b.get('amount', 0) or 0)
                            for b in all_bills if b.get('type') == 'consume'), 2),
    }

    return jsonify({
        'code': 200,
        'filter': bill_type,
        'data': data,
        'summary': summary,
        'money': get_balance(uid),
    })
