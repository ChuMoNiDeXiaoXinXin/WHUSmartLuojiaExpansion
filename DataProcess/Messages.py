"""消息模块（Flask 蓝图）

包含两部分功能：
1. 订单转发：POST /api/send_order
2. 站内消息：学生 / 商家的消息列表、未读数量、标记已读

消息保存到 data/Messages.json：
    [{
        "id": "MSG...",
        "to": "接收人 id",          # 学生为学号，商家为店铺 id
        "role": "student/merchant",
        "title": "消息标题",
        "content": "消息内容",
        "time": "2026-01-01 12:00:00",
        "read": false
    }]
"""
import datetime
import json
import random
import uuid

from pathlib import Path

import requests
from flask import (
    Blueprint, jsonify, redirect, render_template, request, session, url_for
)

messages_bp = Blueprint('messages', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent
MESSAGES_FILE = BASE_DIR / 'data' / 'Messages.json'
USERS_FILE = BASE_DIR / 'data' / 'users.json'
MERCHANTS_FILE = BASE_DIR / 'data' / 'Merchants.json'
MENUS_FILE = BASE_DIR / 'data' / 'Menus.json'
SECONDHAND_ORDERS_FILE = BASE_DIR / 'data' / 'SecondHandOrders.json'

# DataProcess.py 所在的服务地址（跨文件夹推荐用 HTTP 服务）
DATAPROCESS_URL = 'http://127.0.0.1:5001/api/data_process/accept_order'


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


def _ensure_messages_file():
    if not MESSAGES_FILE.exists():
        MESSAGES_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(MESSAGES_FILE, 'w', encoding='utf-8') as f:
            json.dump([], f, ensure_ascii=False, indent=2)


def _load_messages():
    _ensure_messages_file()
    return _load_json(MESSAGES_FILE)


def _save_messages(messages):
    _save_json(MESSAGES_FILE, messages)


# ============ 消息函数 ============
def add_message(to_id, title, content, role='student', extra=None):
    """新增一条消息，返回消息记录"""
    message = {
        'id': 'MSG' + uuid.uuid4().hex[:12],
        'to': str(to_id),
        'role': role if role in ('student', 'merchant', 'delivery', 'admin') else 'student',
        'title': str(title or ''),
        'content': str(content or ''),
        'time': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'read': False,
    }
    if isinstance(extra, dict):
        message.update(extra)
    messages = _load_messages()
    messages.insert(0, message)
    _save_messages(messages)
    return message


def notify_delivery_riders(title, content):
    """给所有配送员发送消息（如新的可接配送订单）"""
    count = 0
    for user in _load_json(USERS_FILE):
        roles = user.get('roles') or []
        if not isinstance(roles, list) or 'delivery' not in roles:
            continue
        add_message(user.get('id'), title, content, 'delivery')
        count += 1
    return count


def _messages_for(to_id, role):
    messages = [
        m for m in _load_messages()
        if str(m.get('to')) == str(to_id) and m.get('role') == role
    ]
    messages.sort(key=lambda m: str(m.get('time', '')), reverse=True)
    return messages


def _shop_id_for_merchant(uid):
    """把商家登录账号 id 映射为店铺 id（订单 / 资金使用店铺 id）"""
    user = next(
        (u for u in _load_json(USERS_FILE) if str(u.get('id')) == str(uid)),
        None
    )
    if user is None:
        return str(uid)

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


def _role_from_request():
    """从参数 / 表单 / JSON 中取 role，默认 student"""
    role = request.args.get('role')
    if not role:
        data = request.get_json(silent=True) or request.form
        role = data.get('role') if data else None
    if role == 'merchant':
        return 'merchant'
    if role == 'delivery':
        return 'delivery'
    return 'student'


def _recipient_id(role):
    """当前登录用户的接收人 id：学生=学号，商家=店铺 id"""
    uid = session.get('id')
    if not uid:
        return None
    if role == 'merchant':
        return _shop_id_for_merchant(uid)
    return str(uid)


# ============ 订单消息 ============
def _time_from_orderid(orderid):
    digits = str(orderid or '')
    if digits.startswith('OD') and len(digits) >= 16 and digits[2:16].isdigit():
        s = digits[2:16]
        return f'{s[0:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}:{s[12:14]}'
    return ''


def _items_summary(items):
    if isinstance(items, dict):
        return '、'.join(f'{name} ×{int(it.get("qty", 0) or 0)}'
                         for name, it in items.items())
    if isinstance(items, list):
        return '、'.join(f'{it.get("name", "")} ×{int(it.get("quantity", 0) or 0)}'
                         for it in items)
    return ''


def _order_participants(order_id):
    """返回订单参与方：买家、商家 id 集合、商家名称集合、配送员"""
    result = {
        'buyer': '',
        'merchants': [],
        'merchant_names': [],
        'rider': '',
        'source': '',
    }

    menus = [r for r in _load_json(MENUS_FILE)
             if str(r.get('orderid')) == str(order_id)]
    if menus:
        result['source'] = 'menu'
        result['buyer'] = str(menus[0].get('id', ''))
        for r in menus:
            mid = str(r.get('merchantid', ''))
            name = str(r.get('merchantname', ''))
            if mid and mid not in result['merchants']:
                result['merchants'].append(mid)
            if name and name not in result['merchant_names']:
                result['merchant_names'].append(name)
            if r.get('riderId'):
                result['rider'] = str(r.get('riderId'))

    secondhand = next(
        (o for o in _load_json(SECONDHAND_ORDERS_FILE)
         if str(o.get('orderId')) == str(order_id)),
        None
    )
    if secondhand is not None:
        result['source'] = 'secondhand'
        result['buyer'] = str(secondhand.get('buyerId', ''))
        seller = str(secondhand.get('sellerId', ''))
        seller_name = str(secondhand.get('sellerName', ''))
        if seller and seller not in result['merchants']:
            result['merchants'].append(seller)
        if seller_name and seller_name not in result['merchant_names']:
            result['merchant_names'].append(seller_name)
        if secondhand.get('riderId'):
            result['rider'] = str(secondhand.get('riderId'))

    return result


def _can_access_order(uid, role, order_id):
    p = _order_participants(order_id)
    uid = str(uid)
    if role == 'student':
        return uid == p['buyer']
    if role == 'merchant':
        user = next((u for u in _load_json(USERS_FILE)
                     if str(u.get('id')) == uid), None) or {}
        return uid in p['merchants'] or (
            user.get('merchantname') and user.get('merchantname') in p['merchant_names']
        )
    if role == 'delivery':
        return uid == p['rider']
    return False


def _order_context(uid, role, scope=''):
    uid = str(uid)
    user = next((u for u in _load_json(USERS_FILE)
                 if str(u.get('id')) == uid), None) or {}
    result = []
    seen = set()

    menus = _load_json(MENUS_FILE)
    orders = _load_json(SECONDHAND_ORDERS_FILE)

    if scope != 'secondhand' and role in ('student', 'merchant', 'delivery'):
        grouped = {}
        for record in menus:
            order_id = record.get('orderid')
            if not order_id:
                continue
            match = False
            if role == 'student':
                match = str(record.get('id')) == uid
            elif role == 'merchant':
                match = (
                    str(record.get('merchantid')) == uid
                    or (user.get('merchantname')
                        and record.get('merchantname') == user.get('merchantname'))
                )
            elif role == 'delivery':
                match = str(record.get('riderId')) == uid
            if not match:
                continue
            grouped.setdefault(order_id, []).append(record)

        for order_id, records in grouped.items():
            if order_id in seen:
                continue
            seen.add(order_id)
            names = []
            for r in records:
                name = r.get('merchantname') or str(r.get('merchantid'))
                if name and name not in names:
                    names.append(name)
            result.append({
                'orderId': order_id,
                'type': 'menu',
                'title': '、'.join(names) or '商家订单',
                'subtitle': _items_summary(records[0].get('items', {})),
                'address': records[0].get('address', ''),
                'time': _time_from_orderid(order_id),
                'status': records[0].get('status', ''),
            })

    if role in ('student', 'merchant', 'delivery'):
        for order in orders:
            match = False
            if role == 'student':
                match = str(order.get('buyerId')) == uid
            elif role == 'merchant':
                match = str(order.get('sellerId')) == uid
            elif role == 'delivery':
                match = str(order.get('riderId')) == uid
            if not match:
                continue
            order_id = order.get('orderId')
            if order_id in seen:
                continue
            seen.add(order_id)
            result.append({
                'orderId': order_id,
                'type': 'secondhand',
                'title': order.get('sellerName') or '闲置物品订单',
                'subtitle': _items_summary(order.get('items', [])),
                'address': order.get('address', ''),
                'time': order.get('createTime', ''),
                'status': order.get('status', ''),
            })

    result.sort(key=lambda x: str(x.get('time', '')), reverse=True)
    return result


def _order_thread(uid, order_id, role='student'):
    uid = str(uid)
    receiver_ids = {uid}
    if role == 'merchant':
        receiver_ids.add(str(_shop_id_for_merchant(uid)))

    messages = [
        m for m in _load_messages()
        if str(m.get('orderId')) == str(order_id)
        and (str(m.get('to')) in receiver_ids or str(m.get('from')) == uid)
    ]
    messages.sort(key=lambda m: str(m.get('time', '')))
    return [{
        'id': m.get('id'),
        'from': m.get('from', ''),
        'fromRole': m.get('fromRole', m.get('role', '')),
        'content': m.get('content', ''),
        'time': m.get('time', ''),
        'mine': str(m.get('from')) == uid,
    } for m in messages]


# ============ 页面路由 ============
@messages_bp.route('/Messages')
def student_messages_page():
    """学生消息中心"""
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template(
        'Students/Messages.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


@messages_bp.route('/MerchantMessage')
def merchant_messages_page():
    """商家消息中心"""
    if 'merchant' not in (session.get('roles') or []):
        return redirect(url_for('login'))
    return render_template(
        'Merchants/MerchantMessage.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


@messages_bp.route('/DeliveryMessage')
def delivery_messages_page():
    """配送员消息中心"""
    if 'delivery' not in (session.get('roles') or []):
        return redirect(url_for('login'))
    return render_template(
        'Deliveries/DeliveryMessage.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


@messages_bp.route('/SendMessageforStudent')
def send_message_student_page():
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template(
        'Students/SendMessageforStudent.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        user_id=session.get('id'),
    )


@messages_bp.route('/SendMessageforMerchant')
def send_message_merchant_page():
    if 'merchant' not in (session.get('roles') or []):
        return redirect(url_for('login'))
    return render_template(
        'Merchants/SendMessageforMerchant.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        user_id=session.get('id'),
    )


@messages_bp.route('/SendMessageforMerchant2')
def send_message_merchant2_page():
    if 'merchant' not in (session.get('roles') or []):
        return redirect(url_for('login'))
    return render_template(
        'SecondHandMerchant/SendMessageforMerchant2.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        user_id=session.get('id'),
    )


@messages_bp.route('/SendMessageforDelivery')
def send_message_delivery_page():
    if 'delivery' not in (session.get('roles') or []):
        return redirect(url_for('login'))
    return render_template(
        'Deliveries/SendMessageforDelivery.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        user_id=session.get('id'),
    )


# ============ 消息接口 ============
@messages_bp.route('/api/messages', methods=['GET'])
def messages_api():
    """当前用户的消息列表"""
    role = _role_from_request()
    receiver = _recipient_id(role)
    if receiver is None:
        return jsonify({'code': 401, 'msg': '未登录', 'data': []}), 401

    messages = _messages_for(receiver, role)
    return jsonify({
        'code': 200,
        'role': role,
        'unread': sum(1 for m in messages if not m.get('read')),
        'data': messages,
    })


@messages_bp.route('/api/messages/unread', methods=['GET'])
def messages_unread_api():
    """当前用户的未读消息数量（用于角标）"""
    role = _role_from_request()
    receiver = _recipient_id(role)
    if receiver is None:
        return jsonify({'code': 401, 'msg': '未登录', 'count': 0}), 401

    count = sum(1 for m in _messages_for(receiver, role) if not m.get('read'))
    return jsonify({'code': 200, 'role': role, 'count': count})


@messages_bp.route('/api/messages/read', methods=['POST'])
def messages_read_all_api():
    """把当前用户的消息全部标记为已读"""
    role = _role_from_request()
    receiver = _recipient_id(role)
    if receiver is None:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    messages = _load_messages()
    changed = False
    for m in messages:
        if (str(m.get('to')) == receiver and m.get('role') == role
                and not m.get('read')):
            m['read'] = True
            changed = True
    if changed:
        _save_messages(messages)
    return jsonify({'code': 200, 'msg': '已标记为已读', 'count': 0})


@messages_bp.route('/api/messages/<msg_id>/read', methods=['POST'])
def messages_read_one_api(msg_id):
    """把指定消息标记为已读"""
    role = _role_from_request()
    receiver = _recipient_id(role)
    if receiver is None:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    messages = _load_messages()
    target = next(
        (m for m in messages
         if str(m.get('id')) == str(msg_id)
         and str(m.get('to')) == receiver
         and m.get('role') == role),
        None
    )
    if target is None:
        return jsonify({'code': 404, 'msg': '消息不存在'}), 404

    target['read'] = True
    _save_messages(messages)
    return jsonify({'code': 200, 'msg': '已标记为已读'})


# ============ 订单消息发送 ============
@messages_bp.route('/api/messages/order-context', methods=['GET'])
def order_message_context_api():
    uid = session.get('id')
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录', 'data': []}), 401

    role = request.args.get('role') or 'student'
    if role not in ('student', 'merchant', 'delivery'):
        role = 'student'
    scope = request.args.get('scope') or ''

    return jsonify({
        'code': 200,
        'role': role,
        'data': _order_context(uid, role, scope),
    })


@messages_bp.route('/api/messages/order-thread', methods=['GET'])
def order_message_thread_api():
    uid = session.get('id')
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录', 'data': []}), 401

    order_id = request.args.get('orderId')
    role = request.args.get('role') or 'student'
    if not order_id:
        return jsonify({'code': 400, 'msg': '缺少订单号', 'data': []}), 400
    if not _can_access_order(uid, role, order_id):
        return jsonify({'code': 403, 'msg': '无权查看该订单消息', 'data': []}), 403

    return jsonify({
        'code': 200,
        'data': _order_thread(uid, order_id, role),
    })


@messages_bp.route('/api/messages/send-order', methods=['POST'])
def send_order_message_api():
    uid = session.get('id')
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    data = request.get_json(silent=True) or request.form
    order_id = str(data.get('orderId', '') or '').strip()
    role = str(data.get('role', '') or 'student')
    content = str(data.get('content', '') or '').strip()

    if role not in ('student', 'merchant', 'delivery'):
        return jsonify({'code': 400, 'msg': '发送角色不合法'}), 400
    if not order_id:
        return jsonify({'code': 400, 'msg': '缺少订单号'}), 400
    if not content:
        return jsonify({'code': 400, 'msg': '请输入消息内容'}), 400
    if len(content) > 500:
        return jsonify({'code': 400, 'msg': '消息内容不能超过500字'}), 400
    if not _can_access_order(uid, role, order_id):
        return jsonify({'code': 403, 'msg': '无权向该订单发送消息'}), 403

    p = _order_participants(order_id)
    recipients = []

    if role == 'student':
        for mid in p['merchants']:
            recipients.append((mid, 'merchant'))
        if p['rider']:
            recipients.append((p['rider'], 'delivery'))
    elif role == 'merchant':
        if p['buyer']:
            recipients.append((p['buyer'], 'student'))
        if p['rider']:
            recipients.append((p['rider'], 'delivery'))
    else:  # delivery
        if p['buyer']:
            recipients.append((p['buyer'], 'student'))
        for mid in p['merchants']:
            recipients.append((mid, 'merchant'))

    # 去重且不给自己重复发送
    seen = set()
    final_recipients = []
    for to_id, to_role in recipients:
        if not to_id or str(to_id) == str(uid):
            continue
        key = (str(to_id), to_role)
        if key in seen:
            continue
        seen.add(key)
        final_recipients.append((str(to_id), to_role))

    if not final_recipients:
        return jsonify({'code': 400, 'msg': '当前订单没有可发送的对象'}), 400

    title = f'订单消息 · {order_id}'
    extra_base = {
        'from': str(uid),
        'fromRole': role,
        'orderId': order_id,
        'self': False,
    }
    for to_id, to_role in final_recipients:
        add_message(to_id, title, content, to_role, extra=dict(extra_base))

    # 发送者自己的副本，便于在会话中查看已发送内容
    add_message(uid, title, content, role, extra={
        'from': str(uid),
        'fromRole': role,
        'orderId': order_id,
        'read': True,
        'self': True,
    })

    return jsonify({
        'code': 200,
        'msg': '消息已发送',
        'count': len(final_recipients),
    })


# ============ 订单转发（原 SendOrders.py 功能） ============
@messages_bp.route('/api/send_order', methods=['POST'])
def send_order():
    """接收前端传来的订单 JSON，转发给 DataProcess 服务"""
    order_data = request.get_json(silent=True)
    if not order_data:
        return jsonify({'code': 400, 'msg': '无订单数据'})

    # 为订单生成唯一订单号，并设置初始状态
    order_data['order_id'] = (
        datetime.datetime.now().strftime('%Y%m%d%H%M%S') +
        str(random.randint(100, 999))
    )
    order_data['status'] = 'pending'  # 初始状态：待接单

    # 把订单数据转发给另一个文件夹的 DataProcess.py
    try:
        resp = requests.post(
            DATAPROCESS_URL,
            json=order_data,          # 自动序列化为 JSON 发送
            timeout=10
        )
        result = resp.json()
        return jsonify({
            'code': 200,
            'order_id': order_data['order_id'],
            'forward': result,
        })
    except requests.exceptions.ConnectionError:
        # 转发失败时保留订单号返回，前端不影响本地流程
        return jsonify({
            'code': 500,
            'msg': '转发DataProcess失败，订单已本地保存',
            'order_id': order_data['order_id'],
        })
