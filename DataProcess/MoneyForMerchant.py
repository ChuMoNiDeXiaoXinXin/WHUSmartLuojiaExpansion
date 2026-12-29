"""商家资金与账单模块（Flask 蓝图）

资金文件 data/MoneyforMerchant.json：
    [{"id": "商家/店铺 id", "money": 0.0}, ...]

账单文件 data/BillforMerchant.json：
    [{"id": "...", "type": "income/withdraw",
      "title": "订单收入", "amount": 25.0, "time": "2026-01-01 12:00:00"}, ...]

- GET  /WithdrawFundsforMerchant   查看余额并提现
- GET  /MerchantBill               查看账单
- GET  /api/merchant/money         当前商家余额
- POST /api/merchant/withdraw      提现
- GET  /api/merchant/bills         当前商家账单
"""
import json
import math
import os

from datetime import datetime
from pathlib import Path
from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

money_merchant_bp = Blueprint('money_merchant', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent
MONEY_FILE = BASE_DIR / 'data' / 'MoneyforMerchant.json'
BILL_FILE = BASE_DIR / 'data' / 'BillforMerchant.json'
USERS_FILE = BASE_DIR / 'data' / 'users.json'
MERCHANTS_FILE = BASE_DIR / 'data' / 'Merchants.json'

# 配送费：订单总价的 15%，最低 2 元，最高 60 元
DELIVERY_FEE_RATE = 0.15
DELIVERY_FEE_MIN = 2.0
DELIVERY_FEE_MAX = 60.0


# ============ 数据读写 ============
def _load_json(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _ensure_file(path):
    if not os.path.exists(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump([], f, ensure_ascii=False, indent=2)


def _load_money():
    _ensure_file(MONEY_FILE)
    return _load_json(MONEY_FILE)


def _find_record(records, uid):
    return next((r for r in records if str(r.get('id')) == str(uid)), None)


# ============ 资金函数 ============
def get_balance(uid):
    """查询商家余额，无记录时返回 0.0"""
    if uid is None:
        return 0.0
    record = _find_record(_load_money(), uid)
    try:
        return round(float(record.get('money', 0)), 2) if record else 0.0
    except (TypeError, ValueError):
        return 0.0


def add_money(uid, amount):
    """商家入账，返回最新余额"""
    amount = round(float(amount), 2)
    records = _load_money()
    record = _find_record(records, uid)
    if record is None:
        record = {'id': str(uid), 'money': 0.0}
        records.append(record)
    record['money'] = round(float(record.get('money', 0) or 0) + amount, 2)
    _save_json(MONEY_FILE, records)
    return record['money']


def deduct_money(uid, amount):
    """商家提现扣款，返回 (是否成功, 扣款后余额)"""
    amount = round(float(amount), 2)
    records = _load_money()
    record = _find_record(records, uid)
    if record is None:
        record = {'id': str(uid), 'money': 0.0}
        records.append(record)

    try:
        balance = round(float(record.get('money', 0) or 0), 2)
    except (TypeError, ValueError):
        balance = 0.0

    if amount <= 0 or balance < amount:
        return False, balance

    record['money'] = round(balance - amount, 2)
    _save_json(MONEY_FILE, records)
    return True, record['money']


def delivery_fee(total):
    """计算配送费：订单总价的 15%，最低 2 元，最高 60 元"""
    try:
        total = float(total)
    except (TypeError, ValueError):
        return DELIVERY_FEE_MIN
    if not math.isfinite(total) or total <= 0:
        return DELIVERY_FEE_MIN

    fee = max(DELIVERY_FEE_MIN, min(DELIVERY_FEE_MAX, total * DELIVERY_FEE_RATE))
    # 四舍五入到分，与前端保持一致
    return math.floor(fee * 100 + 0.5) / 100


def order_net_income(total):
    """商家实际收入 = 订单总价 - 配送费"""
    try:
        total = float(total)
    except (TypeError, ValueError):
        total = 0.0
    net = total - delivery_fee(total)
    return math.floor(max(net, 0.0) * 100 + 0.5) / 100


def add_order_income(uid, total):
    """商家订单入账（已扣配送费），返回 (实际收入, 配送费, 最新余额)"""
    fee = delivery_fee(total)
    net = order_net_income(total)
    balance = add_money(uid, net)
    return net, fee, balance


# ============ 账单函数 ============
def _load_bills():
    _ensure_file(BILL_FILE)
    return _load_json(BILL_FILE)


def add_bill(uid, bill_type, title, amount):
    """新增商家账单：income=订单收入 / withdraw=提现"""
    bill = {
        'id': str(uid),
        'type': bill_type,
        'title': str(title or ''),
        'amount': round(float(amount), 2),
        'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    }
    bills = _load_bills()
    bills.insert(0, bill)
    _save_json(BILL_FILE, bills)
    return bill


def get_bills(uid, bill_type=None):
    """返回某商家账单，最新的在前"""
    if uid is None:
        return []
    bills = [b for b in _load_bills() if str(b.get('id')) == str(uid)]
    if bill_type in ('income', 'withdraw'):
        bills = [b for b in bills if b.get('type') == bill_type]
    bills.sort(key=lambda b: str(b.get('time', '')), reverse=True)
    return bills


# ============ 身份 ============
def _current_merchant_shop_id():
    """当前登录商家对应的店铺 id（用于资金 / 账单）"""
    uid = session.get('id')
    if not uid or 'merchant' not in (session.get('roles') or []):
        return None

    user = next(
        (u for u in _load_json(USERS_FILE) if str(u.get('id')) == str(uid)),
        None
    )
    if user is None:
        return None

    shop = next(
        (m for m in _load_json(MERCHANTS_FILE) if str(m.get('id')) == str(uid)),
        None
    )
    if shop is None:
        name = user.get('merchantname')
        shop = next(
            (m for m in _load_json(MERCHANTS_FILE) if name and m.get('merchantname') == name),
            None
        )
    return str(shop.get('id')) if shop else str(uid)


def _valid_amount(raw):
    try:
        amount = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(amount) or amount <= 0 or amount > 100000:
        return None
    return round(amount, 2)


# ============ 页面路由 ============
@money_merchant_bp.route('/WithdrawFundsforMerchant')
def withdraw_page():
    """查看余额并提现"""
    shop_id = _current_merchant_shop_id()
    if shop_id is None:
        return redirect(url_for('login'))
    return render_template(
        'Merchants/WithdrawFundsforMerchant.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


@money_merchant_bp.route('/MerchantBill')
def merchant_bill_page():
    """查看商家账单"""
    shop_id = _current_merchant_shop_id()
    if shop_id is None:
        return redirect(url_for('login'))
    return render_template(
        'Merchants/MerchantBill.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


# ============ 接口路由 ============
@money_merchant_bp.route('/api/merchant/money', methods=['GET'])
def merchant_money_api():
    shop_id = _current_merchant_shop_id()
    if shop_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401
    return jsonify({'code': 200, 'id': shop_id, 'money': get_balance(shop_id)})


@money_merchant_bp.route('/api/merchant/withdraw', methods=['POST'])
def merchant_withdraw_api():
    shop_id = _current_merchant_shop_id()
    if shop_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    data = request.get_json(silent=True) or request.form
    amount = _valid_amount(data.get('amount'))
    if amount is None:
        return jsonify({'code': 400, 'msg': '请输入有效的提现金额'}), 400

    ok, balance = deduct_money(shop_id, amount)
    if not ok:
        return jsonify({
            'code': 400,
            'msg': f'余额不足！当前余额：¥{balance:.2f}',
            'money': balance,
        }), 400

    try:
        add_bill(shop_id, 'withdraw', '提现', amount)
    except OSError:
        pass

    return jsonify({
        'code': 200,
        'msg': '提现成功',
        'amount': amount,
        'money': balance,
    })


@money_merchant_bp.route('/api/merchant/bills', methods=['GET'])
def merchant_bills_api():
    shop_id = _current_merchant_shop_id()
    if shop_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限', 'data': []}), 401

    bill_type = request.args.get('type') or 'all'
    if bill_type not in ('all', 'income', 'withdraw'):
        bill_type = 'all'

    all_bills = get_bills(shop_id)
    data = all_bills if bill_type == 'all' else [
        b for b in all_bills if b.get('type') == bill_type
    ]

    return jsonify({
        'code': 200,
        'filter': bill_type,
        'data': data,
        'summary': {
            'income': round(sum(float(b.get('amount', 0) or 0)
                                for b in all_bills if b.get('type') == 'income'), 2),
            'withdraw': round(sum(float(b.get('amount', 0) or 0)
                                  for b in all_bills if b.get('type') == 'withdraw'), 2),
        },
        'money': get_balance(shop_id),
    })
