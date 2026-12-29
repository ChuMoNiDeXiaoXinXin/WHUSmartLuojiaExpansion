"""管理员模块

管理员身份统一取 session['roles'] 中的 `admin`。

提供：
- /adminIndex 管理员工作台
- /api/admin/stats 基础统计
- /api/admin/users 用户概览
- /api/admin/riders 配送员概览
- /api/admin/orders 最近订单
"""
import json

from pathlib import Path

from flask import Blueprint, jsonify, redirect, render_template, session, url_for

from DataProcess import Dispatch
from DataProcess import DeliveryData
from DataProcess import orderstatus

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
USERS_FILE = DATA_DIR / 'users.json'
MENUS_FILE = DATA_DIR / 'Menus.json'
SECONDHAND_ORDERS_FILE = DATA_DIR / 'SecondHandOrders.json'
MESSAGES_FILE = DATA_DIR / 'Messages.json'
APPEALS_FILE = DATA_DIR / 'appeals.json'
DELIVERY_FILE = DATA_DIR / 'Delivery.json'

admin_bp = Blueprint('admin', __name__)


def _load(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, type(default)) else default
    except (OSError, json.JSONDecodeError):
        return default


def is_admin_session():
    roles = session.get('roles') or []
    return 'admin' in roles


def _admin_required():
    if not is_admin_session():
        return redirect(url_for('login'))
    return None


@admin_bp.route('/adminIndex')
def admin_index_page():
    denied = _admin_required()
    if denied is not None:
        return denied
    return render_template(
        'Admin/AdminIndex.html',
        canteen_roles=session.get('roles') or [],
        all_roles=session.get('all_roles') or session.get('roles') or [],
        user_id=session.get('id'),
    )


@admin_bp.route('/api/admin/stats', methods=['GET'])
def admin_stats_api():
    if not is_admin_session():
        return jsonify({'code': 403, 'msg': '仅管理员可访问'}), 403

    users = _load(USERS_FILE, [])
    menus = _load(MENUS_FILE, [])
    secondhand = _load(SECONDHAND_ORDERS_FILE, [])
    messages = _load(MESSAGES_FILE, [])
    appeals = _load(APPEALS_FILE, [])
    riders = DeliveryData.sync_riders()

    roles_count = {'student': 0, 'merchant': 0, 'delivery': 0, 'admin': 0}
    for user in users:
        for role in (user.get('roles') or []):
            if role in roles_count:
                roles_count[role] += 1

    return jsonify({
        'code': 200,
        'data': {
            'users': len(users),
            'students': roles_count['student'],
            'merchants': roles_count['merchant'],
            'riders': roles_count['delivery'],
            'admins': roles_count['admin'],
            'orders': len(menus),
            'secondhandOrders': len(secondhand),
            'messages': len(messages),
            'appeals': len(appeals),
            'onlineRiders': sum(1 for r in riders
                                if r.get('online') and not DeliveryData.in_rest_window()),
            'busyRiders': sum(1 for r in riders if r.get('status') in ('配送中', '接单中')),
        },
    })


@admin_bp.route('/api/admin/users', methods=['GET'])
def admin_users_api():
    if not is_admin_session():
        return jsonify({'code': 403, 'msg': '仅管理员可访问', 'data': []}), 403
    data = []
    for user in _load(USERS_FILE, []):
        data.append({
            'id': str(user.get('id', '')),
            'name': user.get('username') or user.get('deliveryname') or user.get('merchantname') or '',
            'roles': user.get('roles') or [],
            'merchantname': user.get('merchantname', ''),
            'deliveryname': user.get('deliveryname', ''),
            'address': user.get('address', ''),
            'phone': user.get('phone', ''),
        })
    return jsonify({'code': 200, 'data': data})


@admin_bp.route('/api/admin/riders', methods=['GET'])
def admin_riders_api():
    if not is_admin_session():
        return jsonify({'code': 403, 'msg': '仅管理员可访问', 'data': []}), 403
    data = []
    for rider in DeliveryData.sync_riders():
        data.append({
            'id': str(rider.get('id', '')),
            'name': rider.get('deliveryname', ''),
            'area': rider.get('area', ''),
            'vehicle': rider.get('vehicle', ''),
            'status': rider.get('status', ''),
            'online': bool(rider.get('online')),
            'maxOrders': DeliveryData.normalize_max_orders(rider.get('maxOrders')),
            'rating': rider.get('rating', 0),
            'onTimeRate': rider.get('onTimeRate', 0),
            'deliveredCount': rider.get('deliveredCount', 0),
        })
    return jsonify({'code': 200, 'data': data})


@admin_bp.route('/api/admin/orders', methods=['GET'])
def admin_orders_api():
    if not is_admin_session():
        return jsonify({'code': 403, 'msg': '仅管理员可访问', 'data': []}), 403
    result = []
    for order in _load(MENUS_FILE, []):
        result.append({
            'type': '普通订单',
            'orderId': order.get('orderid', ''),
            'merchant': order.get('merchantname', ''),
            'buyerId': order.get('id', ''),
            'value': order.get('value', 0),
            'status': orderstatus.normalize_status(order),
            'address': order.get('address', ''),
            'riderId': order.get('riderId', ''),
        })
    for order in _load(SECONDHAND_ORDERS_FILE, []):
        result.append({
            'type': '闲置订单',
            'orderId': order.get('orderId', ''),
            'merchant': order.get('sellerName', ''),
            'buyerId': order.get('buyerId', ''),
            'value': order.get('total', 0),
            'status': order.get('status', ''),
            'address': order.get('address', ''),
            'riderId': order.get('riderId', ''),
        })
    result.sort(key=lambda x: str(x.get('orderId', '')), reverse=True)
    return jsonify({'code': 200, 'data': result[:100]})


@admin_bp.route('/api/admin/dispatch', methods=['GET'])
def admin_dispatch_api():
    if not is_admin_session():
        return jsonify({'code': 403, 'msg': '仅管理员可访问'}), 403
    return jsonify({'code': 200, 'data': Dispatch.plan_dispatch(optimize=True)})
