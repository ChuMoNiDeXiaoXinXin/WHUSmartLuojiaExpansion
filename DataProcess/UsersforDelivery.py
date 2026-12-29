"""配送员账户模块（Flask 蓝图）

- GET /Delivery   配送员「我的」页面
"""
import json
import os

from pathlib import Path
from flask import Blueprint, render_template, abort, request, session, jsonify, url_for, redirect

from DataProcess import DeliveryData

delivery_bp = Blueprint('delivery', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent
USERS_FILE = BASE_DIR / 'data' / 'users.json'


def _load_users():
    try:
        with open(USERS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


@delivery_bp.route('/Delivery')
def delivery_profile_page():
    """配送员「我的」面板"""
    if 'delivery' not in (session.get('roles') or []):
        return redirect(url_for('login'))

    uid = session.get('id')
    user = next((u for u in _load_users() if str(u.get('id')) == str(uid)), None)
    if user is None:
        return redirect(url_for('login'))

    rider = DeliveryData.get_rider(uid) or {}
    return render_template(
        'Deliveries/Delivery.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        deliveryname=(rider.get('deliveryname')
                      or user.get('deliveryname')
                      or user.get('username')
                      or '配送员'),
        user_id=uid,
    )
