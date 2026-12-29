"""商家账户模块（Flask 蓝图）

- GET  /Merchant            店铺设置页面
- GET  /api/merchant/shop   当前商家的店铺资料
- POST /api/merchant/shop   保存店铺资料（名称 / 地址 / 电话 / logo / 门面图）
"""
import json
import os
import re
import time

from pathlib import Path
from flask import Blueprint, render_template, abort, request, session, jsonify, url_for, redirect
from werkzeug.utils import secure_filename

from DataProcess import businesshours

merchant_bp = Blueprint('merchant', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent
USERS_FILE = BASE_DIR / 'data' / 'users.json'
MERCHANTS_FILE = BASE_DIR / 'data' / 'Merchants.json'
RECOMMAND_FILE = BASE_DIR / 'data' / 'merchantrecommand.json'
STATIC_IMAGES = BASE_DIR / 'static' / 'Images'


# ============ 数据读写 ============
def load_users():
    try:
        with open(USERS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_users(users):
    with open(USERS_FILE, 'w', encoding='utf-8') as f:
        json.dump(users, f, ensure_ascii=False, indent=4)


def load_merchants():
    try:
        with open(MERCHANTS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_merchants(merchants):
    with open(MERCHANTS_FILE, 'w', encoding='utf-8') as f:
        json.dump(merchants, f, ensure_ascii=False, indent=2)


def _load_recommand():
    try:
        with open(RECOMMAND_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save_recommand(data):
    with open(RECOMMAND_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _find_user(users, uid):
    return next((u for u in users if str(u.get('id')) == str(uid)), None)


def _current_merchant():
    """返回 (users.json 中的商家记录, Merchants.json 中的店铺记录, 店铺 id)"""
    uid = session.get('id')
    if not uid or 'merchant' not in (session.get('roles') or []):
        return None, None, None

    user = _find_user(load_users(), uid)
    if user is None:
        return None, None, None

    merchants = load_merchants()
    shop = next((m for m in merchants if str(m.get('id')) == str(uid)), None)
    if shop is None:
        name = user.get('merchantname')
        shop = next((m for m in merchants if name and m.get('merchantname') == name), None)

    shop_id = str(shop.get('id')) if shop else str(uid)
    return user, shop, shop_id


def _image_url(value):
    """把 users.json / Merchants.json 中保存的图片路径转成可访问的 URL"""
    if not value:
        return ''
    value = str(value).replace('\\', '/')
    if value.startswith('http') or value.startswith('data:image') or value.startswith('/static/'):
        return value
    last = value.split('/')[-1]
    if '.' in last:
        return url_for('static', filename='Images/' + last)
    return value


def _save_upload(file_storage, prefix):
    """保存上传图片到 static/Images，返回存储路径（无文件返回 None）"""
    if file_storage is None or not getattr(file_storage, 'filename', ''):
        return None

    original = secure_filename(file_storage.filename)
    ext = os.path.splitext(original)[1].lower()
    if ext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp'):
        return None

    STATIC_IMAGES.mkdir(parents=True, exist_ok=True)
    filename = f'{prefix}_{int(time.time() * 1000)}{ext}'
    file_storage.save(STATIC_IMAGES / filename)
    return 'static/Images/' + filename


def _shop_payload(user, shop, shop_id):
    shop = shop or {}
    min_order = _parse_min_order(user, shop)
    start, end = businesshours.get_hours(shop or user)
    return {
        'id': shop_id,
        'merchantname': user.get('merchantname') or shop.get('merchantname', ''),
        'address': user.get('address') or shop.get('address', ''),
        'phone': user.get('phone') or shop.get('phone', ''),
        'min_order': min_order,
        'from': _from_text(min_order),
        'merchantlogo': _image_url(user.get('merchantlogo') or shop.get('merchantlogo')),
        'merchantimage': _image_url(user.get('merchantimage') or shop.get('merchantimage')),
        'category': shop.get('category', ''),
        'rate': shop.get('rate', 0),
        'sales': shop.get('sales', '0'),
        'businessStart': start,
        'businessEnd': end,
        'businessHours': '%s-%s' % (start, end),
        'isOpen': businesshours.is_open(shop or user),
    }


def _parse_min_order(user, shop):
    """读取起送价：优先 min_order 字段，其次从 from 文本（如 ¥10起送）解析"""
    for source in (user, shop):
        value = source.get('min_order')
        if value not in (None, ''):
            try:
                return round(float(value), 2)
            except (TypeError, ValueError):
                pass

    match = re.search(r'(\d+(?:\.\d+)?)', str(shop.get('from', '') or ''))
    if match:
        return round(float(match.group(1)), 2)
    return 0.0


def _from_text(min_order):
    """生成学生端展示文案，如 ¥10起送"""
    return '¥' + f'{float(min_order):g}' + '起送'


# ============ 页面路由 ============
@merchant_bp.route('/Merchant')
def merchant_profile_page():
    """商家「我的」页面"""
    if 'merchant' not in (session.get('roles') or []):
        return redirect(url_for('login'))

    user, shop, shop_id = _current_merchant()
    if user is None:
        return redirect(url_for('login'))

    return render_template(
        'Merchants/Merchant.html',
        canteen_roles=session.get('roles') or [],
        all_roles=session.get('all_roles') or session.get('roles') or [],
        shop_name=user.get('merchantname') or '',
        user_id=session.get('id'),
    )


@merchant_bp.route('/MerchantSettings')
def merchant_settings_page():
    """商家店铺设置"""
    if 'merchant' not in (session.get('roles') or []):
        return redirect(url_for('login'))

    user, shop, shop_id = _current_merchant()
    if user is None:
        return redirect(url_for('login'))

    return render_template(
        'Merchants/MerchantSettings.html',
        canteen_roles=session.get('roles') or [],
        shop_name=user.get('merchantname') or '',
        user_id=session.get('id'),
    )


# ============ 接口路由 ============
@merchant_bp.route('/api/merchant/shop', methods=['GET'])
def merchant_shop_api():
    """当前商家的店铺资料"""
    user, shop, shop_id = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401
    return jsonify({'code': 200, 'shop': _shop_payload(user, shop, shop_id)})


@merchant_bp.route('/api/merchant/shop', methods=['POST'])
def merchant_shop_update_api():
    """保存店铺资料：名称 / 地址 / 电话，可上传 logo 与门面图"""
    user, shop, shop_id = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    data = request.form if request.form else (request.get_json(silent=True) or {})
    name = str(data.get('merchantname', user.get('merchantname', '')) or '').strip()
    address = str(data.get('address', user.get('address', '')) or '').strip()
    phone = str(data.get('phone', user.get('phone', '')) or '').strip()

    if not name:
        return jsonify({'code': 400, 'msg': '店铺名称不能为空'}), 400
    if len(name) > 30:
        return jsonify({'code': 400, 'msg': '店铺名称不能超过30个字符'}), 400

    logo_path = _save_upload(request.files.get('merchantlogo'), 'shoplogo_' + str(shop_id))
    image_path = _save_upload(request.files.get('merchantimage'), 'shopimage_' + str(shop_id))

    # 更新 users.json
    users = load_users()
    target = _find_user(users, session.get('id'))
    if target is None:
        return jsonify({'code': 404, 'msg': '商家账号不存在'}), 404

    min_order_raw = data.get('min_order')
    min_order = None
    if min_order_raw not in (None, ''):
        try:
            min_order = round(float(min_order_raw), 2)
        except (TypeError, ValueError):
            return jsonify({'code': 400, 'msg': '起送价格格式不正确'}), 400
        if min_order < 0 or min_order > 10000:
            return jsonify({'code': 400, 'msg': '起送价格需在 0 ~ 10000 元之间'}), 400

    old_shop_name = (shop or {}).get('merchantname', '')

    business_start = str(data.get('businessStart', '') or '').strip()
    business_end = str(data.get('businessEnd', '') or '').strip()
    if business_start or business_end:
        default_start, default_end = businesshours.get_hours(shop or target or {})
        business_start = businesshours.normalize_hhmm(
            business_start or default_start, default_start)
        business_end = businesshours.normalize_hhmm(
            business_end or default_end, default_end)
        if businesshours._minutes(business_start) == businesshours._minutes(business_end):
            return jsonify({'code': 400, 'msg': '营业开始与结束时间不能相同'}), 400

    # 更新 users.json
    users = load_users()
    target = _find_user(users, session.get('id'))
    if target is None:
        return jsonify({'code': 404, 'msg': '商家账号不存在'}), 404

    target['merchantname'] = name
    target['address'] = address
    target['phone'] = phone
    if business_start:
        target['businessStart'] = business_start
    if business_end:
        target['businessEnd'] = business_end
    if min_order is not None:
        target['min_order'] = min_order
    if logo_path:
        target['merchantlogo'] = logo_path
    if image_path:
        target['merchantimage'] = image_path
    save_users(users)

    effective_min_order = min_order if min_order is not None else _parse_min_order(target, shop or {})
    from_text = _from_text(effective_min_order)

    # 同步 Merchants.json（学生端商家列表使用）
    merchants = load_merchants()
    updated_shop = None
    for m in merchants:
        if str(m.get('id')) == str(shop_id) or (
            old_shop_name and m.get('merchantname') == old_shop_name
        ):
            m['merchantname'] = name
            m['address'] = address
            m['phone'] = phone
            if business_start:
                m['businessStart'] = business_start
            if business_end:
                m['businessEnd'] = business_end
            m['min_order'] = effective_min_order
            m['from'] = from_text
            if logo_path:
                m['merchantlogo'] = logo_path
            if image_path:
                m['merchantimage'] = image_path
            updated_shop = m
            break
    if updated_shop is not None:
        save_merchants(merchants)
    elif shop:
        updated_shop = shop

    # 同步首页推荐数据，保证学生端立即看到新的起送价
    try:
        recommand = _load_recommand()
        changed = False
        for m in recommand:
            if str(m.get('id')) == str(shop_id) or (
                old_shop_name and m.get('merchantname') == old_shop_name
            ):
                m['merchantname'] = name
                m['address'] = address
                m['phone'] = phone
                m['min_order'] = effective_min_order
                m['from'] = from_text
                if business_start:
                    m['businessStart'] = business_start
                if business_end:
                    m['businessEnd'] = business_end
                if logo_path:
                    m['merchantlogo'] = logo_path
                if image_path:
                    m['merchantimage'] = image_path
                changed = True
        if changed:
            _save_recommand(recommand)
    except OSError:
        pass

    return jsonify({
        'code': 200,
        'msg': '店铺资料已保存',
        'shop': _shop_payload(target, updated_shop or shop, shop_id),
    })
