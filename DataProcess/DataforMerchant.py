"""商家数据报表模块（Flask 蓝图）

- GET /Merchantdata          数据报表页面
- GET /api/merchant/report   当前商家的经营数据

数据来源：
- data/Menus.json            订单（订单号中带下单时间）
- data/users.json            商家名称
- data/Merchants.json        店铺 id
- data/MoneyforStudent.json  商家账户余额
"""
import json

from datetime import datetime, timedelta
from pathlib import Path
from flask import Blueprint, render_template, redirect, session, jsonify, url_for

from DataProcess import MoneyForMerchant as money_store
from DataProcess import orderstatus

data_merchant_bp = Blueprint('data_merchant', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent
ORDERS_FILE = BASE_DIR / 'data' / 'Menus.json'
USERS_FILE = BASE_DIR / 'data' / 'users.json'
MERCHANTS_FILE = BASE_DIR / 'data' / 'Merchants.json'

STATUS_WAITING = '等待商家接单'
STATUS_DEFAULT = '待确认'
STATUS_ACCEPTED = '商家已接单'
STATUS_CANCELLED = '已取消'


def _load_json(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _current_merchant():
    """返回 (商家名称, 可匹配的商家 id 集合, 店铺 id)"""
    uid = session.get('id')
    if not uid or 'merchant' not in (session.get('roles') or []):
        return None, set(), None

    user = next(
        (u for u in _load_json(USERS_FILE) if str(u.get('id')) == str(uid)),
        None
    )
    if user is None:
        return None, set(), None

    name = user.get('merchantname') or None
    shop = next(
        (m for m in _load_json(MERCHANTS_FILE) if str(m.get('id')) == str(uid)),
        None
    )
    if shop is None and name:
        shop = next(
            (m for m in _load_json(MERCHANTS_FILE) if m.get('merchantname') == name),
            None
        )

    shop_id = str(shop.get('id')) if shop else str(uid)
    ids = {str(uid), shop_id}
    return name, ids, shop_id


def _order_time(orderid):
    """从订单号 OD + yyyymmddHHMMSS + 随机数中解析时间"""
    digits = str(orderid or '')
    if digits.startswith('OD') and len(digits) >= 16 and digits[2:16].isdigit():
        try:
            return datetime.strptime(digits[2:16], '%Y%m%d%H%M%S')
        except ValueError:
            return None
    return None


def _merchant_orders(orders, name, ids):
    return [
        o for o in orders
        if (name and o.get('merchantname') == name)
        or str(o.get('merchantid')) in ids
    ]


def _revenue(order):
    """已取消 / 已拒绝订单不计入营业额"""
    if order.get('status') in (STATUS_CANCELLED, orderstatus.STATUS_REJECTED):
        return 0.0
    try:
        return float(order.get('value', 0) or 0)
    except (TypeError, ValueError):
        return 0.0


@data_merchant_bp.route('/Merchantdata')
def merchant_data_page():
    """商家数据报表"""
    if 'merchant' not in (session.get('roles') or []):
        return redirect(url_for('login'))

    name, _, _ = _current_merchant()
    if name is None:
        return redirect(url_for('login'))

    return render_template(
        'Merchants/Merchantdata.html',
        canteen_roles=session.get('roles') or [],
        shop_name=name,
        user_id=session.get('id'),
    )


@data_merchant_bp.route('/api/merchant/report', methods=['GET'])
def merchant_report_api():
    name, ids, shop_id = _current_merchant()
    if name is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    orders = _merchant_orders(_load_json(ORDERS_FILE), name, ids)
    today = datetime.now().date()
    month_prefix = today.strftime('%Y-%m')

    today_orders = 0
    today_revenue = 0.0
    month_revenue = 0.0
    total_revenue = 0.0
    pending = 0

    for order in orders:
        value = _revenue(order)
        total_revenue += value

        if order.get('status') in (STATUS_DEFAULT, STATUS_WAITING):
            pending += 1

        dt = _order_time(order.get('orderid'))
        if dt is None:
            continue
        if dt.date() == today:
            today_orders += 1
            today_revenue += value
        if dt.strftime('%Y-%m') == month_prefix:
            month_revenue += value

    # 最近 7 天趋势
    days = []
    for i in range(6, -1, -1):
        day = today - timedelta(days=i)
        day_orders = [
            o for o in orders
            if (_order_time(o.get('orderid')) is not None
                and _order_time(o.get('orderid')).date() == day)
        ]
        days.append({
            'date': day.strftime('%Y-%m-%d'),
            'label': day.strftime('%m-%d'),
            'orders': len(day_orders),
            'revenue': round(sum(_revenue(o) for o in day_orders), 2),
        })
    max_revenue = max([d['revenue'] for d in days] + [1])

    # 热销菜品 Top 5
    item_map = {}
    for order in orders:
        if order.get('status') == STATUS_CANCELLED:
            continue
        for item_name, item in (order.get('items') or {}).items():
            try:
                qty = int(item.get('qty', 0) or 0)
                price = float(item.get('price', 0) or 0)
            except (TypeError, ValueError):
                continue
            row = item_map.setdefault(item_name, {'name': item_name, 'qty': 0, 'amount': 0.0})
            row['qty'] += qty
            row['amount'] += qty * price
    top_items = sorted(item_map.values(), key=lambda x: x['qty'], reverse=True)[:5]
    for row in top_items:
        row['amount'] = round(row['amount'], 2)

    # 订单状态分布
    status_map = {}
    for order in orders:
        status = order.get('status') or STATUS_DEFAULT
        status_map[status] = status_map.get(status, 0) + 1
    status_counts = [
        {'status': status, 'count': count}
        for status, count in status_map.items()
    ]

    total_orders = len(orders)
    return jsonify({
        'code': 200,
        'shop_id': shop_id,
        'shop_name': name,
        'balance': money_store.get_balance(shop_id),
        'summary': {
            'today_orders': today_orders,
            'today_revenue': round(today_revenue, 2),
            'pending': pending,
            'month_revenue': round(month_revenue, 2),
            'total_orders': total_orders,
            'total_revenue': round(total_revenue, 2),
            'avg_order': round(total_revenue / total_orders, 2) if total_orders else 0,
        },
        'days': days,
        'max_revenue': round(max_revenue, 2),
        'top_items': top_items,
        'status_counts': status_counts,
    })
