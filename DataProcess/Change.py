import base64
import json
import os
import re

from pathlib import Path
from flask import Blueprint, render_template, request, session, jsonify, redirect, url_for

from DataProcess import DeliveryData

# 创建蓝图：修改昵称/头像、修改密码
change_bp = Blueprint('change', __name__)

USERS_FILE = Path(__file__).resolve().parent.parent / "data" / "users.json"
STATIC_IMAGES = Path(__file__).resolve().parent.parent / "static" / "Images"
DELIVERY_BILL_FILE = Path(__file__).resolve().parent.parent / "data" / "BillforDelivery.json"
MENUS_FILE = Path(__file__).resolve().parent.parent / "data" / "Menus.json"

DELIVERY_VEHICLES = ['步行', '自行车', '电动车', '摩托车']
DELIVERY_AREAS = ['文理学部', '工学部', '信息学部', '医学部', '口腔医学院']

# 订单处于这些状态时，视为已经结束，不再占用配送员
DELIVERY_FINISHED_STATUS = {
    'delivered', 'completed', 'finished', 'cancelled', 'canceled', 'failed',
    '已送达', '已完成', '已取消', '配送失败', '商家已拒绝',
}

# 允许保存的头像图片格式
IMAGE_EXT_MAP = {
    'png': 'png',
    'jpeg': 'jpg',
    'jpg': 'jpg',
    'gif': 'gif',
    'webp': 'webp',
    'bmp': 'bmp',
}


def load_users():
    """读取 users.json，若不存在则返回空列表"""
    if os.path.exists(USERS_FILE):
        with open(USERS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    return []


def save_users(users):
    """写回 users.json"""
    with open(USERS_FILE, 'w', encoding='utf-8') as f:
        json.dump(users, f, ensure_ascii=False, indent=4)


def find_user(users, uid):
    """按 id 精准匹配用户"""
    return next((u for u in users if str(u.get('id')) == str(uid)), None)


def avatar_value(img):
    """把 users.json 中保存的头像转换成前端可直接使用的值（emoji 原样返回）"""
    if not img:
        return ''
    img = str(img).replace('\\', '/')
    if img.startswith('data:'):
        return img
    last = img.split('/')[-1]
    if '.' in last:
        return url_for('static', filename='Images/' + last)
    return img


def save_avatar_image(uid, data_url):
    """把前端裁剪后的 base64 图片保存到 static/Images，返回文件名；失败返回 None"""
    match = re.match(r'^data:image/([a-zA-Z0-9]+);base64,(.+)$', data_url, re.S)
    if not match:
        return None

    ext = IMAGE_EXT_MAP.get(match.group(1).lower())
    if not ext:
        return None

    try:
        raw = base64.b64decode(match.group(2))
    except (ValueError, TypeError):
        return None

    # 文件名只保留安全字符，避免路径穿越
    safe_id = re.sub(r'[^0-9A-Za-z_-]', '', str(uid)) or 'user'
    filename = f'avatar_{safe_id}.{ext}'

    STATIC_IMAGES.mkdir(parents=True, exist_ok=True)
    with open(STATIC_IMAGES / filename, 'wb') as f:
        f.write(raw)

    return filename


# ----------------------------
# 页面路由
# ----------------------------
@change_bp.route('/ModifyNickname')
def modify_nickname():
    """修改昵称和头像页面"""
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template('Students/ModifyNickname.html')


@change_bp.route('/ModifyPassword')
def modify_password():
    """修改密码页面"""
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template('Students/ModifyPassword.html')


@change_bp.route('/Changes')
def delivery_avatar_page():
    """配送员修改头像页面"""
    if 'delivery' not in (session.get('roles') or []):
        return redirect(url_for('login'))
    return render_template(
        'Deliveries/Changes.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


def _delivery_profile_payload(user):
    """组装配送员「我的」页面需要的资料（数据来自 Delivery.json）"""
    rider = DeliveryData.get_rider(user.get('id')) or {}

    delivered = 0
    try:
        with open(DELIVERY_BILL_FILE, 'r', encoding='utf-8') as f:
            bills = json.load(f)
        if isinstance(bills, list):
            delivered = sum(
                1 for o in bills if str(o.get('riderId')) == str(user.get('id'))
            )
    except (OSError, json.JSONDecodeError):
        delivered = 0

    active_orders = _active_delivery_count(user.get('id'))
    status = rider.get('status') or '空闲'
    if active_orders > 0:
        status = '配送中'

    return {
        'success': True,
        'id': user.get('id'),
        'name': rider.get('deliveryname') or user.get('deliveryname') or user.get('username') or '配送员',
        'avatar': avatar_value(rider.get('image') or user.get('image')),
        'vehicle': rider.get('vehicle') or '电动车',
        'area': rider.get('area') or '',
        'status': status,
        'online': bool(rider.get('online')),
        'online_hours': float(rider.get('onlineHours', 5.2) or 0),
        'on_time_rate': float(rider.get('onTimeRate', 100.0) or 0),
        'rating': float(rider.get('rating', 5.0) or 0),
        'max_orders': DeliveryData.normalize_max_orders(rider.get('maxOrders')),
        'delivered_count': delivered or int(rider.get('deliveredCount', 0) or 0),
        'active_orders': active_orders,
        'roles': session.get('roles') or [],
    }


def _load_json_list(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _active_delivery_count(uid):
    """统计配送员当前手中未完成的订单数量"""
    if uid is None:
        return 0

    count = 0
    for path in (DELIVERY_BILL_FILE, MENUS_FILE):
        for order in _load_json_list(path):
            rider = (
                order.get('riderId')
                or order.get('rider_id')
                or order.get('deliveryId')
                or order.get('deliveryid')
            )
            if rider is None or str(rider) != str(uid):
                continue

            delivery_status = str(order.get('deliveryStatus', '') or '').strip().lower()
            if delivery_status in DELIVERY_FINISHED_STATUS:
                continue

            status = str(order.get('status', '') or '').strip().lower()
            if status and status not in DELIVERY_FINISHED_STATUS:
                count += 1
    return count


@change_bp.route('/api/delivery/profile', methods=['GET'])
def api_delivery_profile():
    """配送员资料"""
    uid = session.get('id')
    if not uid or 'delivery' not in (session.get('roles') or []):
        return jsonify({'success': False, 'message': '未登录或无配送员权限'}), 401

    user = find_user(load_users(), uid)
    if user is None:
        return jsonify({'success': False, 'message': '用户不存在'}), 404

    return jsonify(_delivery_profile_payload(user))


@change_bp.route('/api/delivery/profile', methods=['POST'])
def api_delivery_profile_update():
    """更改配送方式 / 配送区域"""
    uid = session.get('id')
    if not uid or 'delivery' not in (session.get('roles') or []):
        return jsonify({'success': False, 'message': '未登录或无配送员权限'}), 401

    data = request.get_json(silent=True) or request.form
    vehicle = data.get('vehicle')
    area = data.get('area')
    max_orders_raw = data.get('maxOrders', data.get('max_orders'))

    if vehicle is None and area is None and max_orders_raw is None:
        return jsonify({'success': False, 'message': '没有需要修改的内容'}), 400

    if vehicle is not None and vehicle not in DELIVERY_VEHICLES:
        return jsonify({'success': False, 'message': '配送方式不合法'}), 400
    if area is not None and area not in DELIVERY_AREAS:
        return jsonify({'success': False, 'message': '配送区域不合法'}), 400

    max_orders = None
    if max_orders_raw is not None:
        try:
            max_orders = int(max_orders_raw)
        except (TypeError, ValueError):
            return jsonify({'success': False, 'message': '最大接单量必须是整数'}), 400
        if max_orders < DeliveryData.MIN_MAX_ORDERS or max_orders > DeliveryData.MAX_MAX_ORDERS:
            return jsonify({
                'success': False,
                'message': '最大接单量需在 %d～%d 单之间' % (
                    DeliveryData.MIN_MAX_ORDERS, DeliveryData.MAX_MAX_ORDERS
                ),
            }), 400

    users = load_users()
    user = find_user(users, uid)
    if user is None:
        return jsonify({'success': False, 'message': '用户不存在'}), 404

    rider = DeliveryData.get_rider(uid) or {}

    # 只有没有配送任务时，才允许修改配送方式 / 配送区域
    busy_status = str(rider.get('status') or '').strip()
    active_orders = _active_delivery_count(uid)
    if active_orders > 0 or busy_status in ('配送中', '派送中'):
        return jsonify({
            'success': False,
            'message': '当前还有未完成的配送订单，完成所有订单后才能修改配送信息',
            'active_orders': active_orders,
        }), 400

    fields = {}
    if vehicle is not None:
        fields['vehicle'] = vehicle
    if area is not None:
        fields['area'] = area
    if max_orders is not None:
        fields['maxOrders'] = max_orders
    DeliveryData.update_rider(uid, **fields)

    # users.json 只保留基础配送信息，配送状态与统计指标统一放在 Delivery.json
    info = user.get('deliveryInfo')
    if not isinstance(info, dict):
        info = {}
    info.pop('status', None)
    if vehicle is not None:
        info['vehicle'] = vehicle
    if area is not None:
        info['area'] = area
    user['deliveryInfo'] = info

    save_users(users)

    payload = _delivery_profile_payload(user)
    payload['message'] = '保存成功'
    return jsonify(payload)


def _to_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or '').strip().lower() in ('1', 'true', 'yes', 'y', '是', 'on')


def _delivery_status_payload(uid, message=None):
    rider = DeliveryData.get_rider(uid) or {}
    active_orders = _active_delivery_count(uid)
    status = rider.get('status') or '空闲'
    if active_orders > 0:
        status = '配送中'
    payload = {
        'success': True,
        'id': str(uid),
        'status': status,
        'online': bool(rider.get('online')),
        'online_hours': float(rider.get('onlineHours', 5.2) or 0),
        'on_time_rate': float(rider.get('onTimeRate', 100.0) or 0),
        'rating': float(rider.get('rating', 5.0) or 0),
        'max_orders': DeliveryData.normalize_max_orders(rider.get('maxOrders')),
        'delivered_count': int(rider.get('deliveredCount', 0) or 0),
        'active_orders': active_orders,
    }
    if message:
        payload['message'] = message
    return payload


@change_bp.route('/api/delivery/status', methods=['GET'])
def api_delivery_status():
    """配送端在线状态与统计指标，统一读取 Delivery.json。"""
    uid = session.get('id')
    if not uid or 'delivery' not in (session.get('roles') or []):
        return jsonify({'success': False, 'message': '未登录或无配送员权限'}), 401
    DeliveryData.enforce_rest_window(uid)
    return jsonify(_delivery_status_payload(uid))


@change_bp.route('/api/delivery/status', methods=['POST'])
def api_delivery_status_update():
    """切换接单 / 休息状态，写入 Delivery.json。"""
    uid = session.get('id')
    if not uid or 'delivery' not in (session.get('roles') or []):
        return jsonify({'success': False, 'message': '未登录或无配送员权限'}), 401

    data = request.get_json(silent=True) or request.form
    if 'online' in data:
        online = _to_bool(data.get('online'))
        status = '接单中' if online else '休息中'
    elif 'status' in data:
        status = str(data.get('status', '') or '').strip()
        if status not in DeliveryData.DELIVERY_STATUSES:
            return jsonify({'success': False, 'message': '配送状态不合法'}), 400
        online = status != '休息中'
    else:
        return jsonify({'success': False, 'message': '没有需要修改的状态'}), 400

    if online and DeliveryData.in_rest_window():
        return jsonify({
            'success': False,
            'message': '22:30 至次日 06:30 为强制休息时间，无法上线接单',
            'restWindow': True,
        }), 403

    rider = DeliveryData.update_rider(uid, status=status, online=online)
    if rider is None:
        return jsonify({'success': False, 'message': '配送员资料不存在'}), 404

    return jsonify(_delivery_status_payload(uid, '状态已更新'))


@change_bp.route('/api/delivery/avatar', methods=['POST'])
def api_delivery_avatar():
    """配送员修改头像"""
    uid = session.get('id')
    if not uid or 'delivery' not in (session.get('roles') or []):
        return jsonify({'success': False, 'message': '未登录或无配送员权限'}), 401

    data = request.get_json(silent=True) or request.form
    avatar = data.get('avatar', '')
    if not isinstance(avatar, str) or not avatar:
        return jsonify({'success': False, 'message': '请选择头像'}), 400

    users = load_users()
    user = find_user(users, uid)
    if user is None:
        return jsonify({'success': False, 'message': '用户不存在'}), 404

    if avatar.startswith('data:image'):
        filename = save_avatar_image(uid, avatar)
        if not filename:
            return jsonify({'success': False, 'message': '头像图片格式不正确'}), 400
        user['image'] = filename
    elif avatar.startswith('http') or avatar.startswith('/static/'):
        # 已经是服务器地址，保留原值
        pass
    else:
        user['image'] = avatar

    save_users(users)
    DeliveryData.update_rider(uid, image=user.get('image', ''))

    return jsonify({
        'success': True,
        'message': '头像已更新',
        'avatar': avatar_value(user.get('image')),
    })


# ----------------------------
# 接口路由
# ----------------------------
@change_bp.route('/api/profile', methods=['GET'])
def api_profile():
    """返回当前登录用户的最新昵称和头像"""
    uid = session.get('id')
    if not uid:
        return jsonify({'success': False, 'message': '未登录'}), 401

    user = find_user(load_users(), uid)
    if user is None:
        return jsonify({'success': False, 'message': '用户不存在'}), 404

    return jsonify({
        'success': True,
        'id': user.get('id'),
        'username': user.get('username', ''),
        'avatar': avatar_value(user.get('image')),
    })


@change_bp.route('/api/change_nickname', methods=['POST'])
def api_change_nickname():
    """修改昵称和头像，并写回 users.json"""
    uid = session.get('id')
    if not uid:
        return jsonify({'success': False, 'message': '未登录'}), 401

    data = request.get_json(silent=True) or {}
    nickname = str(data.get('nickname', '')).strip()
    avatar = data.get('avatar', '')

    if not nickname:
        return jsonify({'success': False, 'message': '昵称不能为空'}), 400
    if len(nickname) > 20:
        return jsonify({'success': False, 'message': '昵称不能超过20个字符'}), 400

    users = load_users()
    user = find_user(users, uid)
    if user is None:
        return jsonify({'success': False, 'message': '用户不存在'}), 404

    user['username'] = nickname

    # 头像：base64 图片落盘保存；emoji 直接存；服务器地址则保留原有值
    if isinstance(avatar, str) and avatar:
        if avatar.startswith('data:image'):
            filename = save_avatar_image(uid, avatar)
            if not filename:
                return jsonify({'success': False, 'message': '头像图片格式不正确'}), 400
            user['image'] = filename
        elif avatar.startswith('http') or avatar.startswith('/static/'):
            pass
        else:
            user['image'] = avatar

    save_users(users)

    return jsonify({
        'success': True,
        'message': '保存成功',
        'username': user.get('username', ''),
        'avatar': avatar_value(user.get('image')),
    })


@change_bp.route('/api/change_password', methods=['POST'])
def api_change_password():
    """校验原密码后修改密码，并写回 users.json"""
    uid = session.get('id')
    if not uid:
        return jsonify({'success': False, 'message': '未登录'}), 401

    data = request.get_json(silent=True) or {}
    old_password = str(data.get('old_password', ''))
    new_password = str(data.get('new_password', ''))

    if not old_password:
        return jsonify({'success': False, 'message': '请输入原密码'}), 400
    if not new_password:
        return jsonify({'success': False, 'message': '新密码不能为空'}), 400
    if len(new_password) < 6:
        return jsonify({'success': False, 'message': '新密码至少需要6位'}), 400

    users = load_users()
    user = find_user(users, uid)
    if user is None:
        return jsonify({'success': False, 'message': '用户不存在'}), 404

    if str(user.get('password', '')) != old_password:
        return jsonify({'success': False, 'message': '原密码不正确'}), 400

    user['password'] = new_password
    save_users(users)

    # 修改成功后要求重新登录
    session.clear()

    return jsonify({'success': True, 'message': '密码修改成功，请重新登录'})
