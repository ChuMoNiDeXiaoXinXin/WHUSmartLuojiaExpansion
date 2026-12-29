"""订单处理模块（Flask 蓝图）

购物车结算后，把订单保存到 data/Menus.json，并供商家端查询 / 接单 / 拒单。
Menus.json 记录格式 = shoppingcar.json 记录 + orderid / status / addons：
    {
        "id": "用户id", "orderid": "OD...", "merchantid": "1001",
        "merchantname": "兰州拉面", "value": 37.5,
        "items": {"拌面": {"qty": 3, "price": 12.5}},
        "status": "等待商家接单", "addons": ""
    }
"""
import json
import os
import random
from datetime import datetime

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

from DataProcess import shoppingcar
from DataProcess import MoneyForStudent as money_store
from DataProcess import MoneyForMerchant as merchant_money
from DataProcess import DeliveryAlgorithm as delivery_algorithm
from DataProcess import mapprocess
from DataProcess import AddressBook as address_book
from DataProcess import Messages as messages
from DataProcess import SecondHandMerchant as secondhand
from DataProcess import businesshours
from DataProcess import orderstatus
from DataProcess import weather as weather_center

check_orders_bp = Blueprint('check_orders', __name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORDERS_FILE = os.path.join(BASE_DIR, 'data', 'Menus.json')
USERS_FILE = os.path.join(BASE_DIR, 'data', 'users.json')
MERCHANTS_FILE = os.path.join(BASE_DIR, 'data', 'Merchants.json')
FOODS_FILE = os.path.join(BASE_DIR, 'data', 'foods.json')

# 订单状态：完整状态机见 DataProcess/orderstatus.py
# 待结算 → 等待商家接单 → 商家制作中 → 等待配送员接单 → 运输中 → 已完成
# 等待商家接单 → 商家已拒绝；运输中 → 配送失败（进入申诉）
STATUS_DEFAULT = orderstatus.LEGACY_DEFAULT
STATUS_WAITING = orderstatus.STATUS_WAITING
STATUS_ACCEPTED = orderstatus.STATUS_PREPARING
STATUS_REJECTED = orderstatus.STATUS_REJECTED
STATUS_DONE = orderstatus.STATUS_DONE
STATUS_CANCELLED = orderstatus.STATUS_CANCELLED

# 传给商家前端（MerchantIndex.html）的状态映射
MERCHANT_STATUS_MAP = {
    STATUS_WAITING: 'new',
    STATUS_DEFAULT: 'new',
    orderstatus.STATUS_PREPARING: 'preparing',
    orderstatus.LEGACY_ACCEPTED: 'preparing',
    orderstatus.STATUS_WAITING_RIDER: 'preparing',
    orderstatus.STATUS_DELIVERING: 'preparing',
    STATUS_DONE: 'done',
    STATUS_REJECTED: 'cancelled',
    STATUS_CANCELLED: 'cancelled',
    orderstatus.STATUS_FAILED: 'failed',
}

# 本次运行中新产生的订单号，供 /api/merchant/newOrders 轮询提醒（不落库）
_new_orderids = set()


# ============ 数据读写 ============
def _ensure_file():
    if not os.path.exists(ORDERS_FILE):
        os.makedirs(os.path.dirname(ORDERS_FILE), exist_ok=True)
        with open(ORDERS_FILE, 'w', encoding='utf-8') as f:
            json.dump([], f, ensure_ascii=False, indent=2)


def _load_orders():
    _ensure_file()
    try:
        with open(ORDERS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                return list(data.values())
    except (json.JSONDecodeError, FileNotFoundError):
        return []
    return []


def _save_orders(orders):
    _ensure_file()
    with open(ORDERS_FILE, 'w', encoding='utf-8') as f:
        json.dump(orders, f, ensure_ascii=False, indent=2)


def _current_user_id():
    """用户 id 唯一来源：后端 session['id']"""
    return session.get('id')


def _users():
    try:
        with open(USERS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _foods():
    try:
        with open(FOODS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _current_merchant_info():
    """返回当前登录商家的 (名称, 可匹配的商家 id 集合)"""
    uid = _current_user_id()
    if not uid or 'merchant' not in (session.get('roles') or []):
        return None, set()
    name = None
    for u in _users():
        if str(u.get('id')) == str(uid):
            name = u.get('merchantname') or None
            break
    if not name:
        return None, set()

    ids = {str(uid)}   # 兼容 users.json 与 Merchants.json 中 id 不一致的情况
    try:
        with open(MERCHANTS_FILE, 'r', encoding='utf-8') as f:
            merchants = json.load(f)
        if isinstance(merchants, list):
            for m in merchants:
                if m.get('merchantname') == name:
                    ids.add(str(m.get('id')))
    except (OSError, json.JSONDecodeError):
        pass
    return name, ids


def _gen_orderid():
    return 'OD' + datetime.now().strftime('%Y%m%d%H%M%S') + str(random.randint(100, 999))


def _normalize(order):
    """补齐默认字段：status 默认「待确认」，addons 默认空字符串"""
    order.setdefault('status', STATUS_DEFAULT)
    order.setdefault('addons', '')
    return order


def _time_from_orderid(orderid):
    digits = str(orderid or '')
    if digits.startswith('OD') and len(digits) >= 16 and digits[2:16].isdigit():
        s = digits[2:16]
        return f'{s[0:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}:{s[12:14]}'
    return ''


def _order_phone(user_id):
    try:
        _, phone = address_book.get_selected_contact(user_id)
        if phone:
            return phone
    except Exception:
        pass
    for u in _users():
        if str(u.get('id')) == str(user_id) and u.get('phone'):
            return str(u['phone'])
    return ''


def _order_name(user_id):
    try:
        name, _ = address_book.get_selected_contact(user_id)
        if name:
            return name
    except Exception:
        pass
    for u in _users():
        if str(u.get('id')) == str(user_id):
            return str(u.get('username') or u.get('deliveryname') or '同学')
    return '同学'


def _order_address(user_id):
    selected = address_book.get_selected_address_text(user_id)
    if selected:
        return selected
    for u in _users():
        if str(u.get('id')) == str(user_id) and u.get('address'):
            return str(u['address'])
    return ''


def _merchant_address(merchant_id, merchant_name=''):
    try:
        with open(MERCHANTS_FILE, 'r', encoding='utf-8') as f:
            merchants = json.load(f)
    except (OSError, json.JSONDecodeError):
        merchants = []
    for m in merchants if isinstance(merchants, list) else []:
        if str(m.get('id')) == str(merchant_id):
            return str(m.get('address') or '')
    for m in merchants if isinstance(merchants, list) else []:
        if merchant_name and m.get('merchantname') == merchant_name:
            return str(m.get('address') or '')
    for u in _users():
        if str(u.get('id')) == str(merchant_id):
            return str(u.get('address') or '')
    return ''


def _cart_origin_address(cart):
    merchant_id = str(cart.get('merchantid', ''))
    if secondhand.is_secondhand_cart(cart):
        for u in _users():
            if str(u.get('id')) == merchant_id:
                return str(u.get('address') or '')
    return _merchant_address(merchant_id, cart.get('merchantname', ''))


def _merchant_record(merchant_id, merchant_name=''):
    try:
        with open(MERCHANTS_FILE, 'r', encoding='utf-8') as f:
            merchants = json.load(f)
    except (OSError, json.JSONDecodeError):
        merchants = []
    for m in merchants if isinstance(merchants, list) else []:
        if str(m.get('id')) == str(merchant_id):
            return m
    for m in merchants if isinstance(merchants, list) else []:
        if merchant_name and m.get('merchantname') == merchant_name:
            return m
    return {}


def _cart_fees(cart, uid, weather):
    """按单个商家购物车计算配送费、跨学部费、天气补贴与营业状态。"""
    origin = _cart_origin_address(cart)
    dest = _order_address(uid)
    fees = delivery_algorithm.order_fees({
        'shopAddr': origin,
        'address': dest,
    }, weather)
    fees['originAddress'] = origin
    fees['destAddress'] = dest
    ok, message = mapprocess.validate_campus_address(origin)
    if ok:
        ok, message = mapprocess.validate_campus_address(dest)
    fees['mapError'] = '' if ok else message

    merchant = _merchant_record(cart.get('merchantid'), cart.get('merchantname', ''))
    is_open = businesshours.is_open(merchant)
    start, end = businesshours.get_hours(merchant)
    fees['isOpen'] = is_open
    fees['businessStart'] = start
    fees['businessEnd'] = end
    fees['businessHours'] = '%s-%s' % (start, end)
    fees['reservationRequired'] = not is_open
    fees['reservationSlots'] = businesshours.reservation_slots(merchant)

    try:
        goods = float(cart.get('value', 0) or 0)
    except (TypeError, ValueError):
        goods = 0.0
    base_fee = merchant_money.delivery_fee(goods)
    # 配送费由商家收入承担，不向学生收取；仍写入订单供商家扣款和配送员结算
    fees['deliveryFee'] = round(base_fee, 2)
    fees['deliveryFeePayer'] = 'merchant'
    fees['extraFee'] = round(
        float(fees.get('crossAreaFee', 0) or 0)
        + float(fees.get('weatherSubsidy', 0) or 0), 2)
    return fees


def _order_fee_total(record):
    try:
        cross_fee = float(record.get('crossAreaFee', 0) or 0)
    except (TypeError, ValueError):
        cross_fee = 0.0
    try:
        weather_subsidy = float(record.get('weatherSubsidy', 0) or 0)
    except (TypeError, ValueError):
        weather_subsidy = 0.0
    return round(cross_fee, 2), round(weather_subsidy, 2)


def _serialize(order):
    """把 Menus.json 记录转成商家前端需要的 JSON 形态"""
    items = order.get('items') or {}
    items_text = '、'.join(f'{nm} ×{it.get("qty", 0)}' for nm, it in items.items())
    status = orderstatus.normalize_status(order)
    receiver = order.get('receiverName') or _order_name(order.get('id'))
    phone = order.get('phone') or _order_phone(order.get('id'))
    masked = orderstatus.mask_record({'receiverName': receiver, 'phone': phone})
    return {
        'no': order.get('orderid', ''),
        'no_short': str(order.get('orderid', ''))[-4:],
        'time': _time_from_orderid(order.get('orderid')),
        'status': MERCHANT_STATUS_MAP.get(status, 'new'),
        'status_text': status,
        'icon': '🍽️',
        'items': items_text,
        'remark': order.get('addons', ''),
        'subtotal': order.get('value', 0),
        'phone': phone,
        'phoneMasked': masked['phoneMasked'],
        'receiverName': receiver,
        'receiverNameMasked': masked['receiverNameMasked'],
        'table': '配送',
        'is_new': bool(order.get('is_new', False)),
        'reservationTime': order.get('reservationTime', ''),
        'deliveryFee': float(order.get('deliveryFee', 0) or 0),
        'riderId': order.get('riderId', ''),
        'deliveryStatus': order.get('deliveryStatus', ''),
        'printText': '%s %s %s' % (
            masked['receiverNameMasked'], masked['phoneMasked'],
            order.get('address', '')),
    }


def _merchant_orders(orders):
    name, ids = _current_merchant_info()
    if name is None:
        return []
    return [o for o in orders
            if o.get('merchantname') == name or str(o.get('merchantid')) in ids]


# ============ 页面路由 ============
@check_orders_bp.route('/ShoppingCar')
def shoppingcar_page():
    """购物车 / 结算页"""
    return render_template('Students/ShoppingCar.html')


@check_orders_bp.route('/MyMenu')
@check_orders_bp.route('/MyMenu.html')   # 兼容学生/商家/配送页里的相对链接
def my_menu_page():
    """学生端：我的订单页（展示 Menus.json 中当前用户的所有订单）"""
    if 'student' not in (session.get('roles') or []):
        return redirect(url_for('login'))
    return render_template(
        'Students/MyMenu.html',
        canteen_roles=session.get('roles') or [],
        user_id=_current_user_id()
    )


@check_orders_bp.route('/Makeorders')
def make_orders_page():
    """商家端：订单管理页（与 MerchantIndex.html 共用订单后端）"""
    if 'merchant' not in (session.get('roles') or []):
        return redirect(url_for('login'))
    name, _ = _current_merchant_info()
    return render_template(
        'Merchants/Makeorders.html',
        canteen_roles=session.get('roles') or [],
        shop_name=name or '',
        user_id=_current_user_id()
    )


# ============ 学生端：结算 / 我的订单 ============
@check_orders_bp.route('/ShoppingCar/api/orders', methods=['GET'])
@check_orders_bp.route('/MyMenu/api/orders', methods=['GET'])
def my_orders_api():
    """当前用户已提交的订单"""
    uid = _current_user_id()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录', 'data': []}), 401
    orders = [_normalize(o) for o in _load_orders() if str(o.get('id')) == str(uid)]
    for o in orders:
        o['status'] = orderstatus.normalize_status(o)
        o.setdefault('deliveryFee', 0)
        o.setdefault('receiverName', o.get('receiverName') or _order_name(uid))

    # 追加闲置物品订单，供买家确认 / 查看
    for o in secondhand.get_buyer_orders(uid):
        items = {}
        for it in o.get('items') or []:
            items[it.get('name', '')] = {
                'qty': int(it.get('quantity', 0) or 0),
                'price': float(it.get('price', 0) or 0),
            }
        raw_status = o.get('status')
        if raw_status == 'cancelled':
            status_text = '已取消'
        elif raw_status == 'paid':
            if not o.get('buyerConfirmed'):
                status_text = '待我确认'
            elif not o.get('sellerConfirmed'):
                status_text = '待卖家确认'
            else:
                status_text = '已完成交易'
        else:
            status_text = '已完成交易'
        orders.append({
            'id': o.get('buyerId'),
            'orderid': o.get('orderId'),
            'merchantid': o.get('sellerId'),
            'merchantname': o.get('sellerName', ''),
            'value': o.get('total', 0),
            'crossAreaFee': float(o.get('crossAreaFee', 0) or 0),
            'weatherSubsidy': float(o.get('weatherSubsidy', 0) or 0),
            'extraFee': float(o.get('extraFee', 0) or 0),
            'payTotal': float(o.get('studentPayTotal', o.get('total', 0)) or 0),
            'items': items,
            'status': status_text,
            'addons': o.get('addons', ''),
            'address': o.get('address', ''),
            'phone': o.get('phone', ''),
            'deliveredAt': o.get('deliveredAt', ''),
            'secondhand': True,
            'buyerConfirmed': bool(o.get('buyerConfirmed')),
            'sellerConfirmed': bool(o.get('sellerConfirmed')),
            'deliveryRequestedByBuyer': bool(o.get('deliveryRequestedByBuyer')),
            'deliveryRequestedBySeller': bool(o.get('deliveryRequestedBySeller')),
            'deliveryStatus': o.get('deliveryStatus', ''),
            'deliveryText': secondhand.order_delivery_text(o),
            'riderId': o.get('riderId', ''),
        })

    return jsonify({'code': 200, 'data': orders})


@check_orders_bp.route('/ShoppingCar/api/orders/<orderid>', methods=['DELETE'])
@check_orders_bp.route('/MyMenu/api/orders/<orderid>', methods=['DELETE'])
def delete_my_order(orderid):
    """学生删除自己的一笔订单（按 orderid 删除该用户对应的所有商家记录）"""
    uid = _current_user_id()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    orders = _load_orders()
    remain = [o for o in orders
              if not (str(o.get('orderid')) == str(orderid) and str(o.get('id')) == str(uid))]
    if len(remain) == len(orders):
        return jsonify({'code': 404, 'msg': '订单不存在'}), 404
    _save_orders(remain)
    return jsonify({'code': 200, 'msg': '删除成功'})


@check_orders_bp.route('/ShoppingCar/api/fee-preview', methods=['GET'])
def fee_preview_api():
    """结算前预览配送费、跨学部费、天气补贴、营业状态与应付总额。"""
    uid = _current_user_id()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    carts = [c for c in shoppingcar.get_cart() if c.get('items')]
    weather = delivery_algorithm.get_effective_weather()
    goods_total = 0.0
    cross_total = 0.0
    subsidy_total = 0.0
    delivery_total = 0.0
    details = []
    for cart in carts:
        try:
            goods = float(cart.get('value', 0) or 0)
        except (TypeError, ValueError):
            goods = 0.0
        fees = _cart_fees(cart, uid, weather)
        goods_total += goods
        cross_total += float(fees.get('crossAreaFee', 0) or 0)
        subsidy_total += float(fees.get('weatherSubsidy', 0) or 0)
        delivery_total += float(fees.get('deliveryFee', 0) or 0)
        details.append({
            'merchantid': str(cart.get('merchantid', '')),
            'merchantname': cart.get('merchantname', ''),
            'goodsTotal': round(goods, 2),
            'deliveryFee': round(float(fees.get('deliveryFee', 0) or 0), 2),
            'crossAreaFee': round(float(fees.get('crossAreaFee', 0) or 0), 2),
            'weatherSubsidy': round(float(fees.get('weatherSubsidy', 0) or 0), 2),
            'originArea': fees.get('originArea', ''),
            'destArea': fees.get('destArea', ''),
            'mapError': fees.get('mapError', ''),
            'isOpen': bool(fees.get('isOpen')),
            'businessStart': fees.get('businessStart', ''),
            'businessEnd': fees.get('businessEnd', ''),
            'businessHours': fees.get('businessHours', ''),
            'reservationRequired': bool(fees.get('reservationRequired')),
            'reservationSlots': fees.get('reservationSlots') or [],
        })
    goods_total = round(goods_total, 2)
    cross_total = round(cross_total, 2)
    subsidy_total = round(subsidy_total, 2)
    delivery_total = round(delivery_total, 2)
    # 学生应付 = 货款 + 跨学部费 + 天气补贴；配送费由商家承担
    extra_total = round(cross_total + subsidy_total, 2)
    return jsonify({
        'code': 200,
        'goodsTotal': goods_total,
        'deliveryFee': delivery_total,
        'merchantDeliveryFee': delivery_total,
        'deliveryFeePayer': 'merchant',
        'crossAreaFee': cross_total,
        'weatherSubsidy': subsidy_total,
        'extraFee': extra_total,
        'total': round(goods_total + extra_total, 2),
        'weather': weather,
        'details': details,
        'blockOrders': bool(weather.get('blockOrders')),
        'extremeReason': weather.get('extremeReason', ''),
    })


@check_orders_bp.route('/ShoppingCar/api/checkout', methods=['POST'])
def checkout_api():
    """结算：校验并扣减学生余额，把购物车按商家拆成订单写入 Menus.json，
    同时把各商家应收金额写入 MoneyforStudent.json，最后清空购物车。

    请求 JSON：{remarks: {商家id: 备注}, addons: 兼容旧版全局备注, total: 前端合计}
    """
    data = request.get_json(silent=True) or request.form
    raw_addons = data.get('addons')
    remarks = data.get('remarks')
    reservations = data.get('reservations')
    reservations = reservations if isinstance(reservations, dict) else {}
    default_reservation = str(data.get('reservationTime') or '')
    if not isinstance(remarks, dict):
        remarks = raw_addons if isinstance(raw_addons, dict) else {}
    addons = '' if isinstance(raw_addons, dict) else str(raw_addons or '').strip()

    def remark_for(merchant_id):
        """每家店一条备注；旧版单条 addons 仍可兼容"""
        if remarks:
            return str(remarks.get(str(merchant_id), '') or '').strip()
        return addons

    uid = _current_user_id()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    carts = shoppingcar.get_cart()
    carts = [c for c in carts if c.get('items')]
    if not carts:
        return jsonify({'code': 400, 'msg': '购物车为空'}), 400

    # 区分普通餐饮订单与闲置物品订单
    regular_carts = []
    secondhand_carts = []
    for c in carts:
        if secondhand.is_secondhand_cart(c):
            secondhand_carts.append(c)
        else:
            regular_carts.append(c)

    # 校验「不可单点」菜品：每个商家的订单里至少要有一道可单点菜品
    foods = _foods()
    for c in regular_carts:
        names = list((c.get('items') or {}).keys())
        if not names:
            continue
        not_alone = {
            f.get('foodname')
            for f in foods
            if str(f.get('id')) == str(c.get('merchantid')) and f.get('not_alone')
        }
        normal = [name for name in names if name not in not_alone]
        if not normal:
            return jsonify({
                'code': 400,
                'msg': '「' + '、'.join(names) + '」不可单点，请搭配其他菜品后一起结算',
            }), 400

    # 闲置物品先校验库存与在售状态
    if secondhand_carts:
        ok, message = secondhand.validate_carts(secondhand_carts)
        if not ok:
            return jsonify({'code': 400, 'msg': message}), 400

    goods_total = round(sum(float(c.get('value', 0) or 0) for c in carts), 2)
    if goods_total <= 0:
        return jsonify({'code': 400, 'msg': '订单金额异常'}), 400

    # 极端天气：学生不可下单
    weather = delivery_algorithm.get_effective_weather()
    if weather.get('blockOrders'):
        return jsonify({
            'code': 409,
            'msg': '当前为%s，平台已暂停下单，请等待天气恢复。'
                   % (weather.get('extremeReason') or '极端天气'),
            'weather': weather,
        }), 409

    # 向学生收取跨学部费与天气补贴（配送费由商家承担，按每个商家/卖家订单分别计算）
    fee_map = {}
    reservation_map = {}
    extra_total = 0.0
    map_error = ''
    for c in carts:
        fees = _cart_fees(c, uid, weather)
        merchant_id = str(c.get('merchantid', ''))
        fee_map[merchant_id] = fees
        extra_total += float(fees.get('extraFee', 0) or 0)
        if fees.get('mapError') and not map_error:
            map_error = fees['mapError']
        if not fees.get('isOpen'):
            merchant = _merchant_record(c.get('merchantid'), c.get('merchantname', ''))
            raw = reservations.get(merchant_id) or default_reservation
            ok, message, parsed = businesshours.validate_reservation(merchant, raw)
            if not ok:
                return jsonify({
                    'code': 400,
                    'msg': '「%s」当前不在营业时间（%s），%s'
                           % (c.get('merchantname') or merchant_id,
                              fees.get('businessHours', ''),
                              message),
                    'reservationRequired': True,
                    'merchantId': merchant_id,
                    'businessHours': fees.get('businessHours', ''),
                }), 400
            reservation_map[merchant_id] = parsed.strftime('%Y-%m-%d %H:%M')
    extra_total = round(extra_total, 2)
    total = round(goods_total + extra_total, 2)
    if map_error:
        return jsonify({
            'code': 400,
            'msg': map_error,
            'goodsTotal': goods_total,
            'total': total,
        }), 400

    # 先扣学生余额：余额不足则不生成订单
    ok, balance = money_store.deduct_money(uid, total)
    if not ok:
        return jsonify({
            'code': 400,
            'msg': f'余额不足！当前余额：¥{balance:.2f}，需支付：¥{total:.2f}，请先充值',
            'balance': balance,
            'total': total,
        }), 400

    orderid = _gen_orderid()
    orders = _load_orders()
    created = []
    secondhand_created = []
    try:
        for c in regular_carts:
            # 默认状态「待确认」，结算后置为「等待商家接单」
            merchant_id = str(c.get('merchantid', ''))
            fees = fee_map.get(merchant_id) or {}
            goods_value = float(c.get('value', 0) or 0)
            cross_fee = float(fees.get('crossAreaFee', 0) or 0)
            weather_subsidy = float(fees.get('weatherSubsidy', 0) or 0)
            record = {
                'id': c.get('id'),
                'orderid': orderid,
                'merchantid': c.get('merchantid'),
                'merchantname': c.get('merchantname', ''),
                'value': c.get('value', 0.0),
                'items': c.get('items', {}),
                'status': STATUS_DEFAULT,
                'addons': remark_for(c.get('merchantid')),
                # 下单时的收货人 / 地址 / 电话快照
                'receiverName': _order_name(uid),
                'address': _order_address(uid),
                'phone': _order_phone(uid),
                # 向学生收取的配送费与额外费用（不属于商家货款）
                'deliveryFee': round(float(fees.get('deliveryFee', 0) or 0), 2),
                'crossAreaFee': round(cross_fee, 2),
                'weatherSubsidy': round(weather_subsidy, 2),
                'extraFee': round(float(fees.get('extraFee', 0) or 0), 2),
                'studentPayTotal': round(
                    goods_value + float(fees.get('extraFee', 0) or 0), 2),
                'weatherCondition': weather.get('condition', ''),
                'weatherExtraMinutes': weather.get('extraMinutes', 0),
                'reservationTime': reservation_map.get(merchant_id, ''),
                'businessHours': fees.get('businessHours', ''),
                'timeline': [{
                    'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    'status': STATUS_WAITING,
                    'desc': '订单已提交，等待商家接单',
                }],
            }
            record['status'] = STATUS_WAITING
            orders.append(record)
            created.append(record)

        _save_orders(orders)

        # 闲置物品订单完全交给 SecondHandMerchant 处理
        if secondhand_carts:
            secondhand_created = secondhand.create_orders_from_cart(
                uid, secondhand_carts, remarks, orderid, fee_map
            )

        shoppingcar.clear_cart()          # 下单成功后清空购物车
    except ValueError as exc:
        money_store.add_money(uid, total)
        return jsonify({'code': 400, 'msg': str(exc)}), 400
    except Exception:
        # 出现异常时把学生已扣的钱退回，避免钱货两空
        money_store.add_money(uid, total)
        raise

    # 商家入账 + 收入账单：商家收入依旧扣除配送费
    # 配送费同时向学生收取，商家侧仍按原规则扣除；配送员送达后获得配送费。
    for r in created:
        merchant_id = r.get('merchantid')
        if merchant_id in (None, ''):
            continue
        value = float(r.get('value', 0) or 0)
        try:
            net, fee, _ = merchant_money.add_order_income(merchant_id, value)
            merchant_money.add_bill(
                merchant_id,
                'income',
                f'订单收入（{orderid}，已扣配送费 ¥{fee:.2f}）',
                net
            )
        except OSError:
            pass

    # 站内消息：普通订单学生提交成功 / 商家收到新订单
    try:
        if created:
            messages.add_message(
                uid,
                '订单提交成功',
                f'您的订单 {orderid} 已提交，合计 ¥{total:.2f}，等待商家接单。',
                'student'
            )
        for r in created:
            merchant_id = r.get('merchantid')
            if merchant_id in (None, ''):
                continue
            messages.add_message(
                merchant_id,
                '新订单通知',
                f'您有一笔新订单 {orderid}，金额 ¥{float(r.get("value", 0) or 0):.2f}，请及时处理。',
                'merchant'
            )
    except OSError:
        pass

    # 记一条消费账单（失败不影响已完成的结算）
    names = [str(c.get('merchantname') or '') for c in carts]
    names = [n for n in names if n]
    bill_title = '购物车结算' + ('（' + '、'.join(names) + '）' if names else '')
    try:
        money_store.add_bill(uid, 'consume', bill_title, total)
    except OSError:
        pass

    if created:
        _new_orderids.add(orderid)

    response_orderid = orderid
    if not created and secondhand_created:
        response_orderid = secondhand_created[0].get('orderId', orderid)

    return jsonify({
        'code': 200,
        'msg': '结算成功',
        'orderid': response_orderid,
        'goodsTotal': goods_total,
        'extraFee': extra_total,
        'total': total,
        'balance': balance,
        'address': _order_address(uid),
        'receiverName': _order_name(uid),
        'phone': _order_phone(uid),
        'reservations': reservation_map,
        'weather': weather,
        'orders': created,
        'secondhand_orders': secondhand_created,
    })


# ============ 商家端：订单列表 / 轮询 / 接单 / 拒单 ============
@check_orders_bp.route('/api/merchant/orders', methods=['GET'])
def get_orders():
    orders = _merchant_orders(_load_orders())
    return jsonify({'orders': [_serialize(o) for o in orders]})


@check_orders_bp.route('/api/merchant/newOrders', methods=['GET'])
def get_new_orders():
    fresh = [o for o in _merchant_orders(_load_orders())
             if o.get('orderid') in _new_orderids]
    for o in fresh:
        o['is_new'] = True
    _new_orderids.difference_update(o.get('orderid') for o in fresh)
    return jsonify({'orders': [_serialize(o) for o in fresh]})


@check_orders_bp.route('/api/merchant/orders/<no>/accept', methods=['POST'])
def accept_order(no):
    orders = _load_orders()
    target = None
    for o in _merchant_orders(orders):
        if str(o.get('orderid')) == str(no):
            target = o
            break
    if target is None:
        return jsonify({'ok': False, 'msg': '订单不存在'}), 404
    if target.get('status') not in (STATUS_DEFAULT, STATUS_WAITING):
        return jsonify({'ok': False, 'msg': '订单状态不符，无法接单'}), 400
    target['status'] = STATUS_ACCEPTED
    target['deliveryStatus'] = 'awaiting_rider'
    target['preparingAt'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    target.setdefault('timeline', []).append({
        'time': target['preparingAt'],
        'status': STATUS_ACCEPTED,
        'desc': '商家已接单，制作中',
    })
    _save_orders(orders)
    try:
        messages.add_message(
            target.get('id'),
            '订单已接单',
            f'您的订单 {no} 已被商家接单，正在制作中。',
            'student'
        )
        messages.notify_delivery_riders(
            '新配送订单',
            f'商家已接单：{target.get("merchantname", "")}，订单号 {no}，可前往配送端接单。'
        )
    except OSError:
        pass
    return jsonify({'ok': True, 'order': _serialize(target)})


@check_orders_bp.route('/api/merchant/orders/<no>/ready', methods=['POST'])
def ready_order(no):
    """商家制作完成，订单进入「等待配送员接单」。"""
    orders = _load_orders()
    target = None
    for o in _merchant_orders(orders):
        if str(o.get('orderid')) == str(no):
            target = o
            break
    if target is None:
        return jsonify({'ok': False, 'msg': '订单不存在'}), 404
    if target.get('status') not in (STATUS_ACCEPTED, orderstatus.STATUS_WAITING_RIDER,
                                    orderstatus.LEGACY_ACCEPTED):
        return jsonify({'ok': False, 'msg': '订单状态不符，无法标记制作完成'}), 400
    target['status'] = orderstatus.STATUS_WAITING_RIDER
    target['deliveryStatus'] = 'awaiting_rider'
    target['readyAt'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    target.setdefault('timeline', []).append({
        'time': target['readyAt'],
        'status': orderstatus.STATUS_WAITING_RIDER,
        'desc': '商家制作完成，等待配送员接单',
    })
    _save_orders(orders)
    try:
        messages.add_message(
            target.get('id'), '订单制作完成',
            f'您的订单 {no} 已制作完成，正在等待配送员接单。', 'student')
    except OSError:
        pass
    return jsonify({'ok': True, 'order': _serialize(target)})


@check_orders_bp.route('/api/merchant/orders/<no>/reject', methods=['POST'])
def reject_order(no):
    orders = _load_orders()
    target = None
    for o in _merchant_orders(orders):
        if str(o.get('orderid')) == str(no):
            target = o
            break
    if target is None:
        return jsonify({'ok': False, 'msg': '订单不存在'}), 404
    if target.get('status') not in (STATUS_DEFAULT, STATUS_WAITING):
        return jsonify({'ok': False, 'msg': '订单状态不符，无法拒单'}), 400
    target['status'] = STATUS_REJECTED
    target['deliveryStatus'] = 'cancelled'
    target['rejectedAt'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    target.setdefault('timeline', []).append({
        'time': target['rejectedAt'],
        'status': STATUS_REJECTED,
        'desc': '商家已拒绝订单',
    })
    _save_orders(orders)

    # 拒单退款：学生拿回应付总额，商家冲回已入账的货款
    try:
        pay_total = float(target.get('studentPayTotal', target.get('value', 0)) or 0)
        goods_value = float(target.get('value', 0) or 0)
        if pay_total > 0:
            money_store.add_money(target.get('id'), pay_total)
            money_store.add_bill(target.get('id'), 'refund',
                                 f'商家拒单退款（{no}）', pay_total)
        if goods_value > 0:
            net_income = merchant_money.order_net_income(goods_value)
            merchant_money.deduct_money(target.get('merchantid'), net_income)
            merchant_money.add_bill(target.get('merchantid'), 'refund',
                                    f'拒单冲回（{no}，含配送费）', -net_income)
    except OSError:
        pass

    try:
        messages.add_message(
            target.get('id'),
            '订单已拒绝',
            f'您的订单 {no} 已被商家拒绝，款项 ¥{float(target.get("studentPayTotal", 0) or 0):.2f} 已退回。',
            'student'
        )
    except OSError:
        pass
    return jsonify({'ok': True, 'order': _serialize(target)})


@check_orders_bp.route('/api/merchant/stats', methods=['GET'])
def get_stats():
    orders = _merchant_orders(_load_orders())
    today = len(orders)
    pending = sum(1 for o in orders if o.get('status') == STATUS_WAITING)
    revenue = sum(o.get('value', 0) for o in orders if o.get('status') == STATUS_ACCEPTED)
    return jsonify({'today': today, 'pending': pending, 'revenue': round(revenue, 2)})
