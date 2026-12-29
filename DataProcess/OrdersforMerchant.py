"""商家菜单管理模块（Flask 蓝图）

- GET    /TakeOrders                     菜单管理页面
- GET    /api/merchant/menu              当前商家菜单
- POST   /api/merchant/menu              新增菜品
- PUT    /api/merchant/menu/<food_id>    修改菜品
- DELETE /api/merchant/menu/<food_id>    删除菜品
"""
import json
import math
import os
import time

from pathlib import Path
from flask import Blueprint, render_template, redirect, session, jsonify, request, url_for
from werkzeug.utils import secure_filename

orders_merchant_bp = Blueprint('orders_merchant', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent
FOODS_FILE = BASE_DIR / 'data' / 'foods.json'
USERS_FILE = BASE_DIR / 'data' / 'users.json'
MERCHANTS_FILE = BASE_DIR / 'data' / 'Merchants.json'
STATIC_IMAGES = BASE_DIR / 'static' / 'Images'

IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp'}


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


def _current_merchant():
    """返回 (users.json 商家记录, 店铺 id)"""
    uid = session.get('id')
    if not uid or 'merchant' not in (session.get('roles') or []):
        return None, None

    users = _load_json(USERS_FILE)
    user = next((u for u in users if str(u.get('id')) == str(uid)), None)
    if user is None:
        return None, None

    merchants = _load_json(MERCHANTS_FILE)
    shop = next((m for m in merchants if str(m.get('id')) == str(uid)), None)
    if shop is None:
        name = user.get('merchantname')
        shop = next((m for m in merchants if name and m.get('merchantname') == name), None)

    return user, str(shop.get('id')) if shop else str(uid)


def _image_url(value):
    if not value:
        return ''
    value = str(value).replace('\\', '/')
    if value.startswith('http') or value.startswith('data:image') or value.startswith('/static/'):
        return value
    last = value.split('/')[-1]
    if '.' in last:
        return url_for('static', filename='Images/' + last)
    return value


def _to_price(raw):
    try:
        price = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(price) or price < 0 or price > 100000:
        return None
    return round(price, 2)


def _to_stock(raw):
    try:
        stock = int(raw)
    except (TypeError, ValueError):
        return None
    if stock < 0 or stock > 100000:
        return None
    return stock


def _to_bool(raw):
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return raw != 0
    return str(raw).strip().lower() in ('1', 'true', 'on', 'yes')


def _food_payload(food):
    return {
        'foodId': food.get('foodId', ''),
        'id': food.get('id', ''),
        'foodname': food.get('foodname', ''),
        'price': float(food.get('price', 0) or 0),
        'stock': int(food.get('stock', 0) or 0),
        'description': food.get('description', ''),
        'foodimage': food.get('foodimage', ''),
        'image_url': _image_url(food.get('foodimage')),
        'status': food.get('status', 'on_sale'),
        'not_alone': bool(food.get('not_alone')),
    }


def _next_food_id(foods, merchant_id):
    """生成 foodId：商家 id + 三位序号，如 3001 -> 3001001"""
    prefix = str(merchant_id)
    used = []
    for f in foods:
        fid = str(f.get('foodId', ''))
        if fid.startswith(prefix):
            suffix = fid[len(prefix):]
            if suffix.isdigit():
                used.append(int(suffix))
    return f'{prefix}{max(used, default=0) + 1:03d}'


# ============ 页面路由 ============
@orders_merchant_bp.route('/TakeOrders')
def take_orders_page():
    """商家菜单管理"""
    if 'merchant' not in (session.get('roles') or []):
        return redirect(url_for('login'))
    user, _ = _current_merchant()
    if user is None:
        return redirect(url_for('login'))

    return render_template(
        'Merchants/TakeOrders.html',
        canteen_roles=session.get('roles') or [],
        shop_name=user.get('merchantname') or '',
        user_id=session.get('id'),
    )


# ============ 接口路由 ============
@orders_merchant_bp.route('/api/merchant/menu', methods=['GET'])
def merchant_menu_api():
    user, merchant_id = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    foods = [f for f in _load_json(FOODS_FILE) if str(f.get('id')) == merchant_id]
    return jsonify({
        'code': 200,
        'merchant_id': merchant_id,
        'data': [_food_payload(f) for f in foods],
    })


@orders_merchant_bp.route('/api/merchant/menu/image', methods=['POST'])
def merchant_menu_image_api():
    """上传菜品图片，返回可访问 URL"""
    user, merchant_id = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    file = request.files.get('image')
    if file is None or not getattr(file, 'filename', ''):
        return jsonify({'code': 400, 'msg': '请选择图片文件'}), 400

    original = secure_filename(file.filename)
    ext = os.path.splitext(original)[1].lower()
    if ext not in IMAGE_EXTS:
        return jsonify({'code': 400, 'msg': '仅支持 png / jpg / gif / webp / bmp 图片'}), 400

    STATIC_IMAGES.mkdir(parents=True, exist_ok=True)
    filename = f'dish_{merchant_id}_{int(time.time() * 1000)}{ext}'
    file.save(STATIC_IMAGES / filename)

    return jsonify({
        'code': 200,
        'msg': '图片上传成功',
        'url': '/static/Images/' + filename,
    })


@orders_merchant_bp.route('/api/merchant/menu', methods=['POST'])
def merchant_menu_add_api():
    user, merchant_id = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    data = request.get_json(silent=True) or request.form
    name = str(data.get('foodname', '') or '').strip()
    price = _to_price(data.get('price'))
    stock = _to_stock(data.get('stock', 0))
    if not name:
        return jsonify({'code': 400, 'msg': '菜品名称不能为空'}), 400
    if price is None:
        return jsonify({'code': 400, 'msg': '请输入有效的价格'}), 400
    if stock is None:
        return jsonify({'code': 400, 'msg': '请输入有效的库存'}), 400

    foods = _load_json(FOODS_FILE)
    food = {
        'foodId': _next_food_id(foods, merchant_id),
        'id': merchant_id,
        'foodname': name,
        'price': price,
        'stock': stock,
        'description': str(data.get('description', '') or name).strip(),
        'foodimage': str(data.get('foodimage', '') or '').strip(),
        'status': 'on_sale',
        'not_alone': _to_bool(data.get('not_alone')),
    }
    foods.append(food)
    _save_json(FOODS_FILE, foods)
    return jsonify({'code': 200, 'msg': '菜品已添加', 'data': _food_payload(food)})


@orders_merchant_bp.route('/api/merchant/menu/<food_id>', methods=['PUT'])
def merchant_menu_update_api(food_id):
    user, merchant_id = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    foods = _load_json(FOODS_FILE)
    target = next(
        (f for f in foods
         if str(f.get('foodId')) == str(food_id) and str(f.get('id')) == merchant_id),
        None
    )
    if target is None:
        return jsonify({'code': 404, 'msg': '菜品不存在'}), 404

    data = request.get_json(silent=True) or request.form

    if 'foodname' in data:
        name = str(data.get('foodname', '') or '').strip()
        if not name:
            return jsonify({'code': 400, 'msg': '菜品名称不能为空'}), 400
        target['foodname'] = name

    if 'price' in data:
        price = _to_price(data.get('price'))
        if price is None:
            return jsonify({'code': 400, 'msg': '请输入有效的价格'}), 400
        target['price'] = price

    if 'stock' in data:
        stock = _to_stock(data.get('stock'))
        if stock is None:
            return jsonify({'code': 400, 'msg': '请输入有效的库存'}), 400
        target['stock'] = stock

    if 'description' in data:
        target['description'] = str(data.get('description', '') or '').strip()
    if 'foodimage' in data:
        target['foodimage'] = str(data.get('foodimage', '') or '').strip()
    if 'not_alone' in data:
        target['not_alone'] = _to_bool(data.get('not_alone'))
    if 'status' in data:
        status = str(data.get('status', '') or '')
        if status not in ('on_sale', 'off_sale'):
            return jsonify({'code': 400, 'msg': '菜品状态不合法'}), 400
        target['status'] = status

    _save_json(FOODS_FILE, foods)
    return jsonify({'code': 200, 'msg': '菜品已更新', 'data': _food_payload(target)})


@orders_merchant_bp.route('/api/merchant/menu/<food_id>', methods=['DELETE'])
def merchant_menu_delete_api(food_id):
    user, merchant_id = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    foods = _load_json(FOODS_FILE)
    remain = [
        f for f in foods
        if not (str(f.get('foodId')) == str(food_id) and str(f.get('id')) == merchant_id)
    ]
    if len(remain) == len(foods):
        return jsonify({'code': 404, 'msg': '菜品不存在'}), 404

    _save_json(FOODS_FILE, remain)
    return jsonify({'code': 200, 'msg': '菜品已删除'})
