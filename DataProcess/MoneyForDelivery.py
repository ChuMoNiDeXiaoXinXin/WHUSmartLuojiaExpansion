"""配送员资金与配送订单模块（Flask 蓝图）

资金文件 data/MoneyforDelivery.json：
    [{"id": "配送员 id", "money": 0.0}, ...]

配送订单文件 data/BillforDelivery.json：
    按约定格式保存已送达订单：
    orderId / userId / shopId / riderId / items / total / address /
    phone / addons / status / timeline / createTime

配送费统一由 MoneyForMerchant.delivery_fee 计算：
订单总价的 15%，最低 ¥2，最高 ¥60。
配送费由商家收入承担并从商家入账中扣除，配送员送达后获得该配送费，不向学生收取。
"""
import json
import math
import os
import random

from datetime import datetime, timedelta
from pathlib import Path
from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

from DataProcess import MoneyForMerchant as merchant_money
from DataProcess import Messages as messages
from DataProcess import SecondHandMerchant as secondhand
from DataProcess import DeliveryData
from DataProcess import DeliveryAlgorithm as algorithm
from DataProcess import orderstatus
from DataProcess import weather as weather_center

money_delivery_bp = Blueprint('money_delivery', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent
MONEY_FILE = BASE_DIR / 'data' / 'MoneyforDelivery.json'
BILL_FILE = BASE_DIR / 'data' / 'BillforDelivery.json'
USERS_FILE = BASE_DIR / 'data' / 'users.json'
MENUS_FILE = BASE_DIR / 'data' / 'Menus.json'
MERCHANTS_FILE = BASE_DIR / 'data' / 'Merchants.json'

STATUS_ACCEPTED = orderstatus.STATUS_PREPARING
STATUS_DELIVERING = orderstatus.STATUS_DELIVERING
STATUS_DONE = orderstatus.STATUS_DONE
STATUS_FAILED = orderstatus.STATUS_FAILED
STATUS_CANCELLED = orderstatus.STATUS_CANCELLED
FINAL_DELIVERY_STATUS = {'delivered', 'cancelled', 'failed'}


# ============ 基础读写 ============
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
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump([], f, ensure_ascii=False, indent=2)


def _load_money():
    _ensure_file(MONEY_FILE)
    return _load_json(MONEY_FILE)


def _find_record(records, uid):
    return next((r for r in records if str(r.get('id')) == str(uid)), None)


# ============ 资金 ============
def get_balance(uid):
    if uid is None:
        return 0.0
    record = _find_record(_load_money(), uid)
    try:
        return round(float(record.get('money', 0)), 2) if record else 0.0
    except (TypeError, ValueError):
        return 0.0


def add_money(uid, amount):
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
    """提现扣款，返回 (是否成功, 扣款后余额)"""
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


# ============ 配送订单 ============
def load_delivery_orders():
    _ensure_file(BILL_FILE)
    return _load_json(BILL_FILE)


def save_delivery_orders(orders):
    _save_json(BILL_FILE, orders)


def order_income(order):
    """配送员收入 = 配送费（向学生收取）+ 跨学部配送费 + 天气补贴。"""
    try:
        total = float(order.get('total', 0) or 0)
    except (TypeError, ValueError):
        total = 0.0
    try:
        base = float(order.get('deliveryFee', 0) or 0)
    except (TypeError, ValueError):
        base = 0.0
    if base <= 0:
        base = merchant_money.delivery_fee(total)
    try:
        cross = float(order.get('crossAreaFee', 0) or 0)
    except (TypeError, ValueError):
        cross = 0.0
    try:
        subsidy = float(order.get('weatherSubsidy', 0) or 0)
    except (TypeError, ValueError):
        subsidy = 0.0
    return round(base + cross + subsidy, 2)


def _normalize_items(items):
    result = []
    if not isinstance(items, list):
        return result
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            price = round(float(item.get('price', 0) or 0), 2)
            quantity = int(item.get('quantity', item.get('qty', 0)) or 0)
        except (TypeError, ValueError):
            continue
        result.append({
            'foodId': str(item.get('foodId', '')),
            'name': str(item.get('name', item.get('foodname', ''))),
            'price': price,
            'quantity': quantity,
        })
    return result


def _menu_items(items):
    """把 Menus.json 的 {菜名: {qty, price}} 转成订单明细列表"""
    result = []
    if not isinstance(items, dict):
        return result
    for name, item in items.items():
        if not isinstance(item, dict):
            continue
        try:
            price = round(float(item.get('price', 0) or 0), 2)
            quantity = int(item.get('qty', item.get('quantity', 0)) or 0)
        except (TypeError, ValueError):
            continue
        result.append({
            'foodId': '',
            'name': str(name),
            'price': price,
            'quantity': quantity,
        })
    return result


def _clean_order(data, rider_id):
    """按约定格式整理订单（兼容直接提交完整订单的情况）"""
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    order_id = str(data.get('orderId') or data.get('order_id') or '').strip()
    if not order_id:
        order_id = 'O' + datetime.now().strftime('%Y%m%d%H%M%S') + str(random.randint(100, 999))

    items = _normalize_items(data.get('items'))
    try:
        total = round(float(data.get('total', 0) or 0), 2)
    except (TypeError, ValueError):
        total = 0.0
    if total <= 0:
        total = round(sum(i['price'] * i['quantity'] for i in items), 2)

    timeline = data.get('timeline')
    timeline = timeline if isinstance(timeline, list) else []
    timeline.append({
        'time': now,
        'status': 'delivered',
        'desc': '配送员已送达',
    })

    return {
        'orderId': order_id,
        'userId': str(data.get('userId', '') or ''),
        'shopId': str(data.get('shopId', '') or ''),
        'riderId': str(rider_id),
        'items': items,
        'total': total,
        'address': str(data.get('address', '') or ''),
        'phone': str(data.get('phone', '') or ''),
        'addons': str(data.get('addons', '') or ''),
        'status': 'delivered',
        'timeline': timeline,
        'createTime': str(data.get('createTime', '') or now),
    }


# ============ 商家端订单提取 ============
def _load_menus():
    return _load_json(MENUS_FILE)


def _save_menus(records):
    _save_json(MENUS_FILE, records)


def _find_user(uid):
    return next((u for u in _load_json(USERS_FILE) if str(u.get('id')) == str(uid)), None)


def _find_shop(merchant_id, merchant_name=''):
    merchants = _load_json(MERCHANTS_FILE)
    shop = next((m for m in merchants if str(m.get('id')) == str(merchant_id)), None)
    if shop is None and merchant_name:
        shop = next((m for m in merchants if m.get('merchantname') == merchant_name), None)
    if shop is None:
        user = _find_user(merchant_id) or {}
        if user:
            shop = {
                'merchantname': user.get('merchantname') or merchant_name,
                'address': user.get('address', ''),
                'merchantlogo': user.get('merchantlogo', ''),
            }
    return shop or {}


def _order_time(orderid, fallback=''):
    digits = str(orderid or '')
    if digits.startswith('OD') and len(digits) >= 16 and digits[2:16].isdigit():
        s = digits[2:16]
        return f'{s[0:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}:{s[12:14]}'
    return fallback


def _menu_payload(record):
    """把 Menus.json 的一条商家订单转换成配送端订单"""
    order_id = str(record.get('orderid', ''))
    merchant_id = str(record.get('merchantid', ''))
    user = _find_user(record.get('id')) or {}
    shop = _find_shop(merchant_id, record.get('merchantname', ''))

    try:
        total = round(float(record.get('value', 0) or 0), 2)
    except (TypeError, ValueError):
        total = 0.0

    return {
        'key': order_id + '::' + merchant_id,
        'orderId': order_id,
        'merchantId': merchant_id,
        'shopName': record.get('merchantname', '') or shop.get('merchantname', ''),
        'shopAddr': shop.get('address', ''),
        'userId': record.get('id', ''),
        'customer': record.get('receiverName') or user.get('username') or '同学',
        'customerMasked': orderstatus.mask_name(
            record.get('receiverName') or user.get('username')),
        'phoneMasked': orderstatus.mask_phone(
            record.get('phone') or user.get('phone')),
        'address': record.get('address') or user.get('address', ''),
        'phone': record.get('phone') or user.get('phone', ''),
        'items': _menu_items(record.get('items')),
        'total': total,
        'deliveryFee': float(record.get('deliveryFee', 0) or 0),
        'crossAreaFee': float(record.get('crossAreaFee', 0) or 0),
        'weatherSubsidy': float(record.get('weatherSubsidy', 0) or 0),
        'extraFee': float(record.get('extraFee', 0) or 0),
        'addons': record.get('addons', ''),
        'status': orderstatus.normalize_status(record),
        'deliveryStatus': record.get('deliveryStatus', ''),
        'reservationTime': record.get('reservationTime', ''),
        'income': order_income({
            'total': total,
            'deliveryFee': record.get('deliveryFee', 0),
            'crossAreaFee': record.get('crossAreaFee', 0),
            'weatherSubsidy': record.get('weatherSubsidy', 0),
        }),
        'createTime': _order_time(order_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
        'pickupConfirmedAt': record.get('pickupConfirmedAt', ''),
        'deliveryStartAt': record.get('deliveryStartAt', ''),
        'estimatedMinutes': record.get('estimatedMinutes'),
        'estimatedArrivalAt': record.get('estimatedArrivalAt', ''),
        'timeline': record.get('timeline') or [],
    }


def _find_menu_record(order_id, merchant_id=None):
    return next(
        (r for r in _load_menus()
         if str(r.get('orderid')) == str(order_id)
         and (merchant_id is None or str(r.get('merchantid')) == str(merchant_id))),
        None
    )


def _is_available(record):
    return (
        orderstatus.is_preparing(record.get('status'))
        and not record.get('riderId')
        and str(record.get('deliveryStatus') or '') not in FINAL_DELIVERY_STATUS
        and record.get('status') not in (STATUS_FAILED, STATUS_CANCELLED)
    )


def _is_ongoing(record, rider_id):
    return (
        str(record.get('riderId')) == str(rider_id)
        and str(record.get('deliveryStatus') or '') not in FINAL_DELIVERY_STATUS
        and str(record.get('status') or '') not in (
            orderstatus.STATUS_REJECTED, orderstatus.STATUS_CANCELLED,
            orderstatus.STATUS_DONE, orderstatus.STATUS_FAILED)
    )


def _ongoing_payloads(rider_id):
    """配送员当前未完成订单（普通 + 闲置），用于算法合单计算。"""
    data = [_menu_payload(r) for r in _load_menus() if _is_ongoing(r, rider_id)]
    data += [secondhand.secondhand_delivery_payload(o)
             for o in secondhand.secondhand_delivery_ongoing(rider_id)]
    return data


def _duplicate_order(orders, rider_id, order_id, shop_id):
    return next(
        (o for o in orders
         if str(o.get('orderId')) == str(order_id)
         and str(o.get('shopId')) == str(shop_id)
         and str(o.get('riderId')) == str(rider_id)),
        None
    )


def _complete_secondhand(rider_id, order):
    """配送员完成闲置物品配送，配送费由卖家收入承担并从卖家收入中扣除。"""
    order_id = str(order.get('orderId'))
    seller_id = str(order.get('sellerId', ''))
    orders = load_delivery_orders()
    existing = _duplicate_order(orders, rider_id, order_id, seller_id)
    if existing is not None:
        return existing, 0.0, get_balance(rider_id), True, None

    total = float(order.get('total', 0) or 0)
    base_fee = float(order.get('deliveryFee', 0) or 0) or merchant_money.delivery_fee(total)
    income = order_income(order)

    # 商家收入依旧扣除配送费（配送费由商家承担，学生不支付配送费）
    ok, _ = merchant_money.deduct_money(seller_id, base_fee)
    if not ok:
        return None, 0.0, get_balance(rider_id), False, '卖家余额不足，暂时无法完成配送'

    try:
        order = secondhand.mark_secondhand_delivered(rider_id, order_id)
    except ValueError as exc:
        return None, 0.0, get_balance(rider_id), False, str(exc)

    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    bill = {
        'orderId': order_id,
        'userId': str(order.get('buyerId', '')),
        'shopId': seller_id,
        'riderId': str(rider_id),
        'items': order.get('items', []),
        'total': total,
        'deliveryFee': round(base_fee, 2),
        'crossAreaFee': float(order.get('crossAreaFee', 0) or 0),
        'weatherSubsidy': float(order.get('weatherSubsidy', 0) or 0),
        'extraFee': float(order.get('extraFee', 0) or 0),
        'address': order.get('address', ''),
        'phone': order.get('phone', ''),
        'addons': order.get('addons', ''),
        'status': 'delivered',
        'timeline': order.get('timeline', []),
        'createTime': order.get('createTime', now),
    }
    orders.append(bill)
    save_delivery_orders(orders)

    balance = add_money(rider_id, income)

    # 闲置配送同样计入超时统计
    try:
        late = _late_minutes(order, datetime.now())
        DeliveryData.record_timeout(rider_id, late, order_id, datetime.now())
    except Exception:
        pass

    try:
        messages.add_message(
            order.get('buyerId'),
            '闲置订单已送达',
            f'订单 {order_id} 已送达，配送费 ¥{income:.2f}。',
            'student'
        )
        messages.add_message(
            seller_id,
            '闲置订单已送达',
            f'订单 {order_id} 已完成配送，配送费 ¥{income:.2f} 已从收入中扣除。',
            'merchant'
        )
    except OSError:
        pass

    return bill, income, balance, False, None


def _late_minutes(record, delivered_at=None):
    """按预计送达时间计算超时分钟数；无预计时间时按 45 分钟兜底。"""
    delivered_at = delivered_at or datetime.now()
    expected = record.get('estimatedArrivalAt')
    if not expected:
        create = record.get('deliveryStartAt') or record.get('pickupConfirmedAt')
        if create:
            try:
                expected = (datetime.strptime(str(create)[:19], '%Y-%m-%d %H:%M:%S')
                            + timedelta(minutes=90)).strftime('%Y-%m-%d %H:%M:%S')
            except ValueError:
                expected = ''
    if not expected:
        return 0.0
    try:
        due = datetime.strptime(str(expected)[:19], '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return 0.0
    return round(max(0.0, (delivered_at - due).total_seconds() / 60.0), 1)


def complete_delivery(rider_id, data):
    """完成配送：写入 BillforDelivery.json 并增加配送员收入。

    返回 (order, income, balance, duplicate)
    """
    order_id = str(data.get('orderId') or data.get('order_id') or '').strip()
    merchant_id = data.get('merchantId', data.get('shopId'))
    menu_record = _find_menu_record(order_id, merchant_id) if order_id else None

    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    late_minutes = 0.0
    if menu_record is not None:
        if str(menu_record.get('riderId')) != str(rider_id):
            return None, 0.0, get_balance(rider_id), False

        user = _find_user(menu_record.get('id')) or {}
        total = round(float(menu_record.get('value', 0) or 0), 2)
        late_minutes = _late_minutes(menu_record, datetime.now())
        timeline = menu_record.get('timeline')
        timeline = timeline if isinstance(timeline, list) else []
        timeline.append({
            'time': now,
            'status': 'delivered',
            'desc': '配送员已送达',
        })

        order = {
            'orderId': order_id,
            'userId': str(menu_record.get('id', '')),
            'shopId': str(menu_record.get('merchantid', '')),
            'riderId': str(rider_id),
            'items': _menu_items(menu_record.get('items')),
            'total': total,
            'deliveryFee': float(menu_record.get('deliveryFee', 0) or 0),
            'crossAreaFee': float(menu_record.get('crossAreaFee', 0) or 0),
            'weatherSubsidy': float(menu_record.get('weatherSubsidy', 0) or 0),
            'extraFee': float(menu_record.get('extraFee', 0) or 0),
            'address': menu_record.get('address') or user.get('address', ''),
            'phone': menu_record.get('phone') or user.get('phone', ''),
            'receiverName': menu_record.get('receiverName') or user.get('username', ''),
            'addons': menu_record.get('addons', ''),
            'status': 'delivered',
            'timeline': timeline,
            'createTime': _order_time(order_id, now),
            'estimatedArrivalAt': menu_record.get('estimatedArrivalAt', ''),
            'deliveredAt': now,
            'lateMinutes': late_minutes,
        }
    else:
        # 兼容直接提交完整订单数据
        order = _clean_order(data, rider_id)
        if not order.get('orderId'):
            return None, 0.0, get_balance(rider_id), False

    orders = load_delivery_orders()
    existing = _duplicate_order(orders, rider_id, order['orderId'], order['shopId'])
    if existing is not None:
        return existing, 0.0, get_balance(rider_id), True

    income = order_income(order)
    orders.append(order)
    save_delivery_orders(orders)

    if menu_record is not None:
        menus = _load_menus()
        for record in menus:
            if (str(record.get('orderid')) == order_id
                    and str(record.get('merchantid')) == str(menu_record.get('merchantid'))):
                record['deliveryStatus'] = 'delivered'
                record['status'] = STATUS_DONE
                record['riderId'] = str(rider_id)
                record['deliveredAt'] = now
                record['lateMinutes'] = late_minutes
                break
        _save_menus(menus)

    # 超时统计与评分 / 派单权重
    timeout_info = DeliveryData.record_timeout(
        rider_id, late_minutes, order.get('orderId'), datetime.now())
    order['timeout'] = timeout_info

    # 极端天气：送完手中剩余订单后强制休息
    try:
        if algorithm.get_effective_weather().get('blockOrders'):
            if not _ongoing_payloads(rider_id):
                DeliveryData.update_rider(rider_id, status='休息中', online=False)
                messages.add_message(
                    rider_id, '强制休息',
                    '极端天气期间已完成全部剩余订单，配送员已强制休息。',
                    'delivery')
    except Exception:
        pass

    balance = add_money(rider_id, income)
    try:
        messages.add_message(
            rider_id,
            '配送完成',
            f'订单 {order["orderId"]} 已送达，配送收入 +¥{income:.2f}。',
            'delivery'
        )
    except OSError:
        pass

    return order, income, balance, False


# ============ 身份 ============
def _current_rider_id():
    uid = session.get('id')
    if not uid or 'delivery' not in (session.get('roles') or []):
        return None
    return str(uid)


def _valid_amount(raw):
    try:
        amount = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(amount) or amount <= 0 or amount > 100000:
        return None
    return round(amount, 2)


def _delivered_time(order):
    timeline = order.get('timeline')
    if isinstance(timeline, list) and timeline:
        return str(timeline[-1].get('time', ''))
    return str(order.get('createTime', ''))


# ============ 页面路由 ============
@money_delivery_bp.route('/Revenue')
def revenue_page():
    """我的收益"""
    rider_id = _current_rider_id()
    if rider_id is None:
        return redirect(url_for('login'))
    return render_template(
        'Deliveries/Revenue.html',
        canteen_roles=session.get('roles') or [],
        user_id=rider_id,
    )


# ============ 接口路由 ============
@money_delivery_bp.route('/api/delivery/money', methods=['GET'])
def delivery_money_api():
    rider_id = _current_rider_id()
    if rider_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无配送员权限'}), 401
    return jsonify({'code': 200, 'id': rider_id, 'money': get_balance(rider_id)})


@money_delivery_bp.route('/api/delivery/withdraw', methods=['POST'])
def delivery_withdraw_api():
    rider_id = _current_rider_id()
    if rider_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无配送员权限'}), 401

    data = request.get_json(silent=True) or request.form
    amount = _valid_amount(data.get('amount'))
    if amount is None:
        return jsonify({'code': 400, 'msg': '请输入有效的提现金额'}), 400

    ok, balance = deduct_money(rider_id, amount)
    if not ok:
        return jsonify({
            'code': 400,
            'msg': f'余额不足！当前余额：¥{balance:.2f}',
            'money': balance,
        }), 400

    return jsonify({
        'code': 200,
        'msg': '提现成功',
        'amount': amount,
        'money': balance,
    })


@money_delivery_bp.route('/api/delivery/available', methods=['GET'])
def delivery_available_api():
    """可接配送订单：来自商家已接单、尚未分配配送员的订单"""
    rider_id = _current_rider_id()
    if rider_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无配送员权限', 'data': []}), 401

    records = [r for r in _load_menus() if _is_available(r)]
    data = [_menu_payload(r) for r in records]
    data += [secondhand.secondhand_delivery_payload(o)
             for o in secondhand.secondhand_delivery_available()]
    weather = algorithm.get_effective_weather()
    if weather.get('blockOrders') or DeliveryData.in_rest_window():
        # 极端天气 / 强制休息时不再派新单，但手中订单继续配送
        data = []
    rider = DeliveryData.get_rider(rider_id) or {}
    algorithm.annotate_available_orders(data, rider)
    data.sort(key=lambda o: o.get('createTime', ''), reverse=True)
    return jsonify({
        'code': 200,
        'data': data,
        'count': len(data),
        'suspended': bool(weather.get('blockOrders') or DeliveryData.in_rest_window()),
        'suspendReason': weather.get('extremeReason') if weather.get('blockOrders')
                         else ('强制休息时间' if DeliveryData.in_rest_window() else ''),
    })


@money_delivery_bp.route('/api/delivery/ongoing', methods=['GET'])
def delivery_ongoing_api():
    """当前配送员手中未完成的订单"""
    rider_id = _current_rider_id()
    if rider_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无配送员权限', 'data': []}), 401

    records = [r for r in _load_menus() if _is_ongoing(r, rider_id)]
    data = [_menu_payload(r) for r in records]
    data += [secondhand.secondhand_delivery_payload(o)
             for o in secondhand.secondhand_delivery_ongoing(rider_id)]
    rider = DeliveryData.get_rider(rider_id) or {}
    algorithm.annotate_ongoing_orders(data, rider)
    data.sort(key=lambda o: o.get('createTime', ''), reverse=True)
    return jsonify({'code': 200, 'data': data, 'count': len(data)})


@money_delivery_bp.route('/api/delivery/accept', methods=['POST'])
def delivery_accept_api():
    """配送员接单"""
    rider_id = _current_rider_id()
    if rider_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无配送员权限'}), 401

    DeliveryData.enforce_rest_window(rider_id)
    if DeliveryData.in_rest_window():
        return jsonify({
            'code': 409,
            'msg': '22:30 至次日 06:30 为强制休息时间，06:30 后可自动上线接单',
        }), 409

    weather = algorithm.get_effective_weather()
    if weather.get('blockOrders'):
        return jsonify({
            'code': 409,
            'msg': '当前为%s，平台暂停派单；剩余订单继续配送，送完后强制休息。'
                   % (weather.get('extremeReason') or '极端天气'),
        }), 409

    cooling, until = weather_center.admin_cooldown_active(rider_id)
    if cooling and 'admin' in (session.get('all_roles') or session.get('roles') or []):
        return jsonify({
            'code': 409,
            'msg': '管理员完成天气判定后 40 分钟内不能接单（至 %s）' % until,
        }), 409

    if not DeliveryData.is_online(rider_id):
        return jsonify({'code': 409, 'msg': '当前为休息状态，请先切换为接单中'}), 409

    data = request.get_json(silent=True) or request.form
    order_id = data.get('orderId')
    merchant_id = data.get('merchantId')
    if not order_id or merchant_id is None:
        return jsonify({'code': 400, 'msg': '缺少订单信息'}), 400

    rider = DeliveryData.get_rider(rider_id) or {}
    ongoing = _ongoing_payloads(rider_id)

    # 闲置物品配送单：买卖双方确认后才可接单
    sh_order = secondhand.find_order(order_id)
    if sh_order is not None:
        if str(sh_order.get('riderId')) == rider_id:
            return jsonify({
                'code': 200,
                'msg': '订单已在配送中',
                'data': secondhand.secondhand_delivery_payload(sh_order),
            })
        payload = secondhand.secondhand_delivery_payload(sh_order)
        try:
            plan = algorithm.check_accept_order(rider, payload, ongoing, weather)
        except algorithm.DeliveryAlgorithmError as exc:
            return jsonify({'code': 409, 'msg': str(exc)}), 409
        try:
            sh_order = secondhand.accept_secondhand_delivery(
                rider_id, order_id, algorithm.accept_plan_fields(plan)
            )
        except ValueError as exc:
            return jsonify({'code': 409, 'msg': str(exc)}), 409
        result = secondhand.secondhand_delivery_payload(sh_order)
        algorithm.annotate_ongoing_orders(ongoing + [result], rider)
        return jsonify({
            'code': 200,
            'msg': '接单成功',
            'data': result,
        })

    menus = _load_menus()
    target = None
    for record in menus:
        if (str(record.get('orderid')) == str(order_id)
                and str(record.get('merchantid')) == str(merchant_id)):
            target = record
            break

    if target is None:
        return jsonify({'code': 404, 'msg': '订单不存在'}), 404
    if not _is_available(target):
        if str(target.get('riderId')) == rider_id:
            return jsonify({'code': 200, 'msg': '订单已在配送中', 'data': _menu_payload(target)})
        return jsonify({'code': 409, 'msg': '订单已被接单或不可接'}), 409

    payload = _menu_payload(target)
    try:
        plan = algorithm.check_accept_order(rider, payload, ongoing, weather)
    except algorithm.DeliveryAlgorithmError as exc:
        return jsonify({'code': 409, 'msg': str(exc)}), 409

    target.update(algorithm.accept_plan_fields(plan))
    target['riderId'] = rider_id
    target['status'] = STATUS_DELIVERING
    target['deliveryStatus'] = 'accepted'
    target['deliveryAcceptedAt'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    target.setdefault('timeline', []).append({
        'time': target['deliveryAcceptedAt'],
        'status': STATUS_DELIVERING,
        'desc': '配送员已接单，运输中',
    })
    _save_menus(menus)

    try:
        messages.add_message(
            rider_id,
            '接单成功',
            f'已接订单 {order_id}，请前往「{target.get("merchantname", "")}」取餐。',
            'delivery'
        )
    except OSError:
        pass

    result = _menu_payload(target)
    algorithm.annotate_ongoing_orders(ongoing + [result], rider)
    return jsonify({'code': 200, 'msg': '接单成功', 'data': result})


@money_delivery_bp.route('/api/delivery/orders', methods=['GET'])
def delivery_orders_api():
    rider_id = _current_rider_id()
    if rider_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无配送员权限', 'data': []}), 401

    orders = [
        o for o in load_delivery_orders()
        if str(o.get('riderId')) == rider_id
    ]
    orders.sort(key=lambda o: str(o.get('createTime', '')), reverse=True)

    data = []
    for order in orders:
        row = dict(order)
        row['income'] = order_income(order)
        shop = _find_shop(order.get('shopId'))
        user = _find_user(order.get('userId')) or {}
        row['shopName'] = shop.get('merchantname') or str(order.get('shopId', ''))
        row['shopAddr'] = shop.get('address', '')
        row['customer'] = user.get('username') or '同学'
        data.append(row)

    total_income = round(sum(row['income'] for row in data), 2)
    today_prefix = datetime.now().strftime('%Y-%m-%d')
    today_rows = [r for r in data if _delivered_time(r).startswith(today_prefix)]
    today_income = round(sum(r['income'] for r in today_rows), 2)

    return jsonify({
        'code': 200,
        'data': data,
        'summary': {
            'count': len(data),
            'total_income': total_income,
            'balance': get_balance(rider_id),
            'today_count': len(today_rows),
            'today_income': today_income,
        },
    })


@money_delivery_bp.route('/api/delivery/orders/complete', methods=['POST'])
def delivery_complete_order_api():
    """配送员确认送达：写入 BillforDelivery.json 并增加配送费收入"""
    rider_id = _current_rider_id()
    if rider_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无配送员权限'}), 401

    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict) or not data:
        return jsonify({'code': 400, 'msg': '订单数据不能为空'}), 400

    order_id = data.get('orderId') or data.get('order_id')
    sh_order = secondhand.find_order(order_id) if order_id else None
    if sh_order is not None:
        if str(sh_order.get('riderId')) != rider_id:
            return jsonify({'code': 404, 'msg': '订单不存在或不属于当前配送员'}), 404
        order, income, balance, duplicate, error = _complete_secondhand(rider_id, sh_order)
        if error:
            return jsonify({'code': 400, 'msg': error}), 400
        return jsonify({
            'code': 200,
            'msg': '订单已记录' if duplicate else '配送完成',
            'duplicate': duplicate,
            'income': income,
            'money': balance,
            'order': order,
        })

    order, income, balance, duplicate = complete_delivery(rider_id, data)
    if order is None:
        return jsonify({'code': 404, 'msg': '订单不存在或不属于当前配送员'}), 404

    return jsonify({
        'code': 200,
        'msg': '订单已记录' if duplicate else '配送完成',
        'duplicate': duplicate,
        'income': income,
        'money': balance,
        'order': order,
    })


@money_delivery_bp.route('/api/delivery/orders/fail', methods=['POST'])
def delivery_fail_order_api():
    """配送失败：订单进入「配送失败」，并自动发起申诉。"""
    rider_id = _current_rider_id()
    if rider_id is None:
        return jsonify({'code': 401, 'msg': '未登录或无配送员权限'}), 401

    data = request.get_json(silent=True) or {}
    order_id = str(data.get('orderId') or data.get('order_id') or '').strip()
    merchant_id = data.get('merchantId', data.get('shopId'))
    reason = str(data.get('reason') or '').strip()
    if not order_id or merchant_id is None:
        return jsonify({'code': 400, 'msg': '缺少订单信息'}), 400
    if len(reason) < 3:
        return jsonify({'code': 400, 'msg': '请填写配送失败原因'}), 400

    menus = _load_menus()
    target = next((r for r in menus
                   if str(r.get('orderid')) == order_id
                   and str(r.get('merchantid')) == str(merchant_id)), None)
    if target is None:
        return jsonify({'code': 404, 'msg': '订单不存在'}), 404
    if str(target.get('riderId')) != str(rider_id):
        return jsonify({'code': 403, 'msg': '订单不属于当前配送员'}), 403
    if orderstatus.normalize_status(target) not in (
            orderstatus.STATUS_DELIVERING,):
        return jsonify({'code': 409, 'msg': '当前订单状态不能上报配送失败'}), 409

    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    target['status'] = STATUS_FAILED
    target['deliveryStatus'] = 'failed'
    target['failedAt'] = now
    target['failReason'] = reason
    target.setdefault('timeline', []).append({
        'time': now, 'status': STATUS_FAILED,
        'desc': '配送失败：' + reason,
    })
    _save_menus(menus)

    appeal = None
    try:
        from DataProcess import Appeals as appeals
        appeal = appeals.create_delivery_failure_appeal(
            target.get('id') or rider_id, order_id, reason,
            target_id=str(target.get('merchantid') or ''),
            buyer_id=str(target.get('id') or ''),
            applicant_role='student' if target.get('id') else 'delivery',
        )
    except Exception as exc:
        print('[delivery] 创建配送失败申诉失败：%s' % exc)

    try:
        messages.add_message(
            target.get('id'), '配送失败',
            f'订单 {order_id} 配送失败：{reason}。平台已进入申诉流程，请留意处理结果。',
            'student')
        messages.add_message(
            target.get('merchantid'), '配送失败',
            f'订单 {order_id} 配送失败：{reason}。', 'merchant')
        messages.add_message(
            rider_id, '配送失败已上报',
            f'订单 {order_id} 已上报配送失败，申诉编号 {appeal.get("id") if appeal else "处理中"}。',
            'delivery')
    except OSError:
        pass

    return jsonify({
        'code': 200,
        'msg': '已上报配送失败，申诉已提交',
        'appealId': appeal.get('id') if appeal else '',
        'order': _menu_payload(target),
    })
