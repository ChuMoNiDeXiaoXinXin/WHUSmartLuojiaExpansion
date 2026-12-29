"""闲置物品交易模块（Flask 蓝图）

功能：
- 闲置物品商家首页 / 我的 / 发布闲置 / 商品管理 / 订单管理 / 申诉 / 消息
- 学生端闲置商品列表
- 购物车结算时由本模块直接处理闲置物品订单、库存与商家收入

数据文件：
- data/SecondHandProducts.json  闲置商品
- data/SecondHandOrders.json    闲置订单
"""
import json
import os
import time
import uuid

from datetime import datetime
from pathlib import Path
from flask import (
    Blueprint, render_template, redirect, session, url_for,
    request, jsonify
)
from werkzeug.utils import secure_filename

from DataProcess import MoneyForMerchant as merchant_money
from DataProcess import MoneyForStudent as student_money
from DataProcess import AddressBook as address_book
from DataProcess import Messages as messages
from DataProcess import orderstatus

secondhand_bp = Blueprint('secondhand', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
USERS_FILE = DATA_DIR / 'users.json'
MERCHANTS_FILE = DATA_DIR / 'Merchants.json'
PRODUCTS_FILE = DATA_DIR / 'SecondHandProducts.json'
ORDERS_FILE = DATA_DIR / 'SecondHandOrders.json'
STATIC_IMAGES = BASE_DIR / 'static' / 'Images'

CATEGORY = '闲置物品'
STATUS_ON_SALE = 'on_sale'
STATUS_OFF_SHELF = 'off_shelf'
STATUS_SOLD_OUT = 'sold_out'

ORDER_STATUS_TEXT = {
    'paid': '待确认',
    'ready': '待配送',
    'delivering': '配送中',
    'shipped': '已发货',
    'completed': '已完成交易',
    'cancelled': '已取消',
}


# ============ 读写 ============
def _load_json(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else (default if default is not None else [])
    except (OSError, json.JSONDecodeError):
        return default if default is not None else []


def _save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _ensure_files():
    if not PRODUCTS_FILE.exists():
        _save_json(PRODUCTS_FILE, [])
    if not ORDERS_FILE.exists():
        _save_json(ORDERS_FILE, [])


def load_products():
    _ensure_files()
    return _load_json(PRODUCTS_FILE, [])


def save_products(products):
    _save_json(PRODUCTS_FILE, products)


def load_orders():
    _ensure_files()
    return _load_json(ORDERS_FILE, [])


def active_product_ids():
    """存在未完成交易的闲置商品 id"""
    active = set()
    for order in load_orders():
        if order.get('status') in ('completed', 'cancelled'):
            continue
        for item in order.get('items') or []:
            pid = item.get('productId')
            if pid:
                active.add(str(pid))
    return active


def available_products():
    """已上架、库存大于 0 且没有未完成交易的闲置物品"""
    active = active_product_ids()
    return [
        p for p in load_products()
        if p.get('status') == STATUS_ON_SALE
        and int(p.get('stock', 0) or 0) > 0
        and str(p.get('id')) not in active
    ]


def merchants_with_products():
    """有「可购买」闲置商品的商家 id 集合。

    可购买 = 已上架 + 库存 > 0 + 没有被未完成订单占用，与 available_products 一致。
    """
    ids = set()
    for product in available_products():
        mid = str(product.get('merchantId') or '')
        if mid:
            ids.add(mid)
    return ids


def _visible_with(merchant, with_products):
    """按「是否有可购买商品」判断单个店铺是否对外可见"""
    if not isinstance(merchant, dict):
        return False
    if str(merchant.get('category') or '') != CATEGORY:
        return True
    return str(merchant.get('id') or '') in with_products


def is_store_hidden(merchant):
    """「闲置物品」店铺是否应当对外隐藏（无任何可购买商品）"""
    return not _visible_with(merchant, merchants_with_products())


def filter_visible_stores(merchants):
    """「闲置物品」分类的店铺：没有任何可购买商品时不对外展示。

    其它分类的店铺不受影响；店铺本身仍可登录后台补商品，补齐后自动恢复展示。
    """
    with_products = merchants_with_products()
    return [m for m in merchants or [] if _visible_with(m, with_products)]


def save_orders(orders):
    _save_json(ORDERS_FILE, orders)


def _now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _load_users():
    return _load_json(USERS_FILE, [])


def _load_merchants():
    return _load_json(MERCHANTS_FILE, [])


def _find_user(uid):
    return next((u for u in _load_users() if str(u.get('id')) == str(uid)), None)


def _image_url(value):
    if not value:
        return ''
    value = str(value).replace('\\', '/')
    if value.startswith('http') or value.startswith('data:image') or value.startswith('/static/'):
        return value
    last = value.split('/')[-1]
    if '.' in last:
        return '/static/Images/' + last
    return value


def _product_payload(product, merchant_view=False):
    seller = _find_user(product.get('merchantId')) or {}
    data = {
        'id': product.get('id', ''),
        'merchantId': product.get('merchantId', ''),
        'merchantname': product.get('merchantname', ''),
        'merchantAddress': seller.get('address', ''),
        'name': product.get('name', ''),
        'price': float(product.get('price', 0) or 0),
        'stock': int(product.get('stock', 0) or 0),
        'description': product.get('description', ''),
        'image': product.get('image', ''),
        'image_url': _image_url(product.get('image')),
        'status': product.get('status', STATUS_ON_SALE),
        'createTime': product.get('createTime', ''),
    }
    if merchant_view:
        data['updateTime'] = product.get('updateTime', '')
    return data


# ============ 身份 ============
def _current_merchant():
    uid = session.get('id')
    if not uid or 'merchant' not in (session.get('roles') or []):
        return None
    return _find_user(uid)


def _ensure_secondhand_merchant(user):
    """确保当前商家在 Merchants.json 中带有“闲置物品”分类标签"""
    uid = str(user.get('id'))
    name = user.get('merchantname') or user.get('username') or '闲置物品商家'
    merchants = _load_merchants()
    record = next((m for m in merchants if str(m.get('id')) == uid), None)
    if record is None:
        record = {
            'merchantname': name,
            'address': user.get('address', ''),
            'id': uid,
            'tags': [CATEGORY],
            'category': CATEGORY,
            'rate': 0,
            'sales': '0',
            'time': '30分钟',
            'from': '¥0起送',
            'merchantlogo': user.get('merchantlogo', ''),
            'merchantimage': user.get('merchantimage', ''),
        }
        merchants.append(record)
    else:
        record['merchantname'] = name
        record['category'] = CATEGORY
        tags = record.get('tags') if isinstance(record.get('tags'), list) else []
        if CATEGORY not in tags:
            tags.append(CATEGORY)
        record['tags'] = tags
    _save_json(MERCHANTS_FILE, merchants)
    return record


def _owns_product(product, uid):
    return str(product.get('merchantId')) == str(uid)


def _save_product_image(file_storage, merchant_id):
    if file_storage is None or not getattr(file_storage, 'filename', ''):
        return ''
    original = secure_filename(file_storage.filename) or 'image'
    ext = os.path.splitext(original)[1].lower()
    if ext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp'):
        return ''
    STATIC_IMAGES.mkdir(parents=True, exist_ok=True)
    filename = f'secondhand_{merchant_id}_{int(time.time() * 1000)}{ext}'
    file_storage.save(STATIC_IMAGES / filename)
    return '/static/Images/' + filename


# ============ 页面路由 ============
@secondhand_bp.route('/AllIdleItems')
def all_idle_items_page():
    """全部已上架且交易未完成的闲置物品"""
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template(
        'Students/AllIdleItems.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        user_id=session.get('id'),
    )


@secondhand_bp.route('/MerchantIndex2')
def merchant_index2_page():
    user = _current_merchant()
    if user is None:
        return redirect(url_for('login'))
    return render_template(
        'SecondHandMerchant/MerchantIndex2.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        merchant_name=user.get('merchantname') or user.get('username') or '闲置交易商家',
        user_id=session.get('id'),
    )


@secondhand_bp.route('/Merchant2')
def merchant_profile_page():
    user = _current_merchant()
    if user is None:
        return redirect(url_for('login'))
    return render_template(
        'SecondHandMerchant/Merchant2.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        merchant_name=user.get('merchantname') or user.get('username') or '闲置交易商家',
        user_id=session.get('id'),
    )


@secondhand_bp.route('/TakeOrders2')
def take_orders2_page():
    user = _current_merchant()
    if user is None:
        return redirect(url_for('login'))
    return render_template(
        'SecondHandMerchant/TakeOrders2.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        merchant_name=user.get('merchantname') or user.get('username') or '闲置交易商家',
        user_id=session.get('id'),
    )


@secondhand_bp.route('/ProductManagement2')
def product_management2_page():
    user = _current_merchant()
    if user is None:
        return redirect(url_for('login'))
    return render_template(
        'SecondHandMerchant/ProductManagement2.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        merchant_name=user.get('merchantname') or user.get('username') or '闲置交易商家',
        user_id=session.get('id'),
    )


@secondhand_bp.route('/MakeOrders2')
def make_orders2_page():
    user = _current_merchant()
    if user is None:
        return redirect(url_for('login'))
    return render_template(
        'SecondHandMerchant/MakeOrders2.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        merchant_name=user.get('merchantname') or user.get('username') or '闲置交易商家',
        user_id=session.get('id'),
    )


@secondhand_bp.route('/Appeal2')
def appeal2_page():
    user = _current_merchant()
    if user is None:
        return redirect(url_for('login'))
    return render_template(
        'SecondHandMerchant/Appeal2.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        user_id=session.get('id'),
    )


@secondhand_bp.route('/Messege2')
def message2_page():
    user = _current_merchant()
    if user is None:
        return redirect(url_for('login'))
    return render_template(
        'SecondHandMerchant/Messege2.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        merchant_name=user.get('merchantname') or user.get('username') or '闲置交易商家',
        user_id=session.get('id'),
    )


# ============ 商品接口 ============
@secondhand_bp.route('/api/secondhand/products', methods=['GET'])
def secondhand_products_api():
    """公开商品列表；?mine=1 返回当前商家的全部商品"""
    mine = request.args.get('mine') in ('1', 'true', 'yes')
    products = load_products()

    if mine:
        user = _current_merchant()
        if user is None:
            return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401
        products = [p for p in products if _owns_product(p, user.get('id'))]
        data = [_product_payload(p, merchant_view=True) for p in products]
    else:
        products = available_products()
        data = [_product_payload(p) for p in products]

    data.sort(key=lambda x: x.get('createTime', ''), reverse=True)
    return jsonify({'code': 200, 'data': data, 'count': len(data)})


@secondhand_bp.route('/api/secondhand/products', methods=['POST'])
def secondhand_product_create_api():
    user = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    data = request.get_json(silent=True) or request.form
    name = str(data.get('name', '') or '').strip()
    try:
        price = round(float(data.get('price', 0) or 0), 2)
        stock = int(data.get('stock', 1) or 0)
    except (TypeError, ValueError):
        return jsonify({'code': 400, 'msg': '价格或库存格式不正确'}), 400

    if not name:
        return jsonify({'code': 400, 'msg': '请填写商品名称'}), 400
    if price <= 0:
        return jsonify({'code': 400, 'msg': '商品价格必须大于 0'}), 400
    if stock < 0:
        return jsonify({'code': 400, 'msg': '库存不能为负数'}), 400

    products = load_products()
    if any(
        str(p.get('merchantId')) == str(user.get('id')) and p.get('name') == name
        for p in products
    ):
        return jsonify({'code': 400, 'msg': '已存在同名商品，请修改商品名称'}), 400

    image_url = str(data.get('image', '') or '').strip()
    upload = request.files.get('imageFile')
    if upload:
        saved = _save_product_image(upload, user.get('id'))
        if not saved:
            return jsonify({'code': 400, 'msg': '图片格式不正确'}), 400
        image_url = saved

    _ensure_secondhand_merchant(user)
    now = _now()
    product = {
        'id': 'SH' + uuid.uuid4().hex[:10].upper(),
        'merchantId': str(user.get('id')),
        'merchantname': user.get('merchantname') or user.get('username') or '',
        'name': name,
        'price': price,
        'stock': stock,
        'description': str(data.get('description', '') or '').strip(),
        'image': image_url,
        'status': STATUS_ON_SALE if stock > 0 else STATUS_SOLD_OUT,
        'createTime': now,
        'updateTime': now,
    }
    products = load_products()
    products.append(product)
    save_products(products)
    return jsonify({'code': 200, 'msg': '发布成功', 'data': _product_payload(product, True)})

@secondhand_bp.route('/api/secondhand/products/image', methods=['POST'])
def secondhand_product_image_api():
    user = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401
    url = _save_product_image(request.files.get('image'), user.get('id'))
    if not url:
        return jsonify({'code': 400, 'msg': '请选择正确的图片文件'}), 400
    return jsonify({'code': 200, 'msg': '上传成功', 'url': url})


@secondhand_bp.route('/api/secondhand/products/<product_id>', methods=['PUT'])
def secondhand_product_update_api(product_id):
    user = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    products = load_products()
    target = next((p for p in products if str(p.get('id')) == str(product_id)), None)
    if target is None or not _owns_product(target, user.get('id')):
        return jsonify({'code': 404, 'msg': '商品不存在'}), 404

    data = request.get_json(silent=True) or request.form

    if 'name' in data:
        name = str(data.get('name', '') or '').strip()
        if not name:
            return jsonify({'code': 400, 'msg': '商品名称不能为空'}), 400
        if any(
            str(p.get('id')) != str(product_id)
            and str(p.get('merchantId')) == str(user.get('id'))
            and p.get('name') == name
            for p in products
        ):
            return jsonify({'code': 400, 'msg': '已存在同名商品，请修改商品名称'}), 400
        target['name'] = name
    if 'price' in data:
        try:
            price = round(float(data.get('price', 0) or 0), 2)
        except (TypeError, ValueError):
            return jsonify({'code': 400, 'msg': '价格格式不正确'}), 400
        if price <= 0:
            return jsonify({'code': 400, 'msg': '商品价格必须大于 0'}), 400
        target['price'] = price
    if 'stock' in data:
        try:
            stock = int(data.get('stock', 0) or 0)
        except (TypeError, ValueError):
            return jsonify({'code': 400, 'msg': '库存格式不正确'}), 400
        if stock < 0:
            return jsonify({'code': 400, 'msg': '库存不能为负数'}), 400
        target['stock'] = stock
    if 'description' in data:
        target['description'] = str(data.get('description', '') or '').strip()
    if 'image' in data:
        target['image'] = str(data.get('image', '') or '').strip()
    if 'status' in data:
        status = str(data.get('status', '') or '')
        if status not in (STATUS_ON_SALE, STATUS_OFF_SHELF):
            return jsonify({'code': 400, 'msg': '商品状态不合法'}), 400
        target['status'] = status

    if int(target.get('stock', 0) or 0) <= 0:
        target['status'] = STATUS_SOLD_OUT
    elif target.get('status') == STATUS_SOLD_OUT:
        target['status'] = STATUS_ON_SALE
    target['updateTime'] = _now()
    save_products(products)
    return jsonify({'code': 200, 'msg': '已更新', 'data': _product_payload(target, True)})


@secondhand_bp.route('/api/secondhand/products/<product_id>', methods=['DELETE'])
def secondhand_product_delete_api(product_id):
    user = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    products = load_products()
    target = next((p for p in products if str(p.get('id')) == str(product_id)), None)
    if target is None or not _owns_product(target, user.get('id')):
        return jsonify({'code': 404, 'msg': '商品不存在'}), 404

    products = [p for p in products if str(p.get('id')) != str(product_id)]
    save_products(products)
    return jsonify({'code': 200, 'msg': '商品已删除'})


# ============ 订单接口 ============
def _status_text(order):
    """订单状态：双方确认后，无论是否由配送员配送，统一为「已完成交易」。"""
    status = order.get('status')
    if status == 'cancelled':
        return '已取消'
    if status == 'paid':
        if not order.get('buyerConfirmed'):
            return '待买家确认'
        if not order.get('sellerConfirmed'):
            return '待卖家确认'
        return '已完成交易'
    return '已完成交易' if status else ''


def _delivery_text(order):
    """配送状态：只有买卖双方都选择由配送员配送，才允许配送员接单。"""
    if not (order.get('buyerConfirmed') and order.get('sellerConfirmed')):
        return '待双方确认'
    if not (order.get('deliveryRequestedByBuyer') and order.get('deliveryRequestedBySeller')):
        return '双方自行协商配送'
    status = order.get('deliveryStatus')
    return {
        'awaiting_rider': '待配送员接单',
        'accepted': '配送员已接单',
        'delivering': '配送中',
        'delivered': '已送达',
        'self_shipped': '卖家已自行发货',
    }.get(status, '待配送员接单')


def order_delivery_text(order):
    """对外暴露的配送状态文案。"""
    return _delivery_text(order)


@secondhand_bp.route('/api/secondhand/orders', methods=['GET'])
def secondhand_orders_api():
    user = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限', 'data': []}), 401

    orders = [
        o for o in load_orders()
        if str(o.get('sellerId')) == str(user.get('id'))
    ]
    orders.sort(key=lambda o: str(o.get('createTime', '')), reverse=True)
    for order in orders:
        order['status_text'] = _status_text(order)
        order['delivery_text'] = _delivery_text(order)
    return jsonify({'code': 200, 'data': orders, 'count': len(orders)})


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or '').strip().lower() in ('1', 'true', 'yes', 'y', '是', 'on')


@secondhand_bp.route('/api/secondhand/orders/<order_id>/confirm', methods=['POST'])
def secondhand_confirm_api(order_id):
    """买家 / 卖家确认交易，并选择是否由配送员配送。

    双方都确认后交易即为「已完成交易」；仅当双方都选择由配送员配送时，
    订单才会进入「待配送」，允许配送员接单。
    """
    uid = session.get('id')
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    data = request.get_json(silent=True) or request.form
    role = str(data.get('role', '') or '')
    if role not in ('buyer', 'seller'):
        return jsonify({'code': 400, 'msg': '确认角色不合法'}), 400
    use_delivery = _as_bool(data.get('useDelivery', False))

    orders = load_orders()
    target = next((o for o in orders if str(o.get('orderId')) == str(order_id)), None)
    if target is None:
        return jsonify({'code': 404, 'msg': '订单不存在'}), 404
    if role == 'buyer' and str(target.get('buyerId')) != str(uid):
        return jsonify({'code': 403, 'msg': '仅买家可确认购买'}), 403
    if role == 'seller' and str(target.get('sellerId')) != str(uid):
        return jsonify({'code': 403, 'msg': '仅卖家可确认出售'}), 403
    if target.get('status') != 'paid':
        return jsonify({'code': 409, 'msg': '当前订单状态不能确认'}), 409
    if role == 'buyer' and target.get('buyerConfirmed'):
        return jsonify({'code': 409, 'msg': '已确认购买，请勿重复操作'}), 409
    if role == 'seller' and target.get('sellerConfirmed'):
        return jsonify({'code': 409, 'msg': '已确认出售，请勿重复操作'}), 409

    now = _now()
    if role == 'buyer':
        target['buyerConfirmed'] = True
        target['deliveryRequestedByBuyer'] = use_delivery
        target.setdefault('timeline', []).append({
            'time': now,
            'status': 'buyer_confirmed',
            'desc': '买家已确认购买（' + ('希望由配送员配送' if use_delivery else '选择与卖家自行协商配送') + '）',
        })
    else:
        target['sellerConfirmed'] = True
        target['deliveryRequestedBySeller'] = use_delivery
        target.setdefault('timeline', []).append({
            'time': now,
            'status': 'seller_confirmed',
            'desc': '卖家已确认出售（' + ('希望由配送员配送' if use_delivery else '选择与买家自行协商配送') + '）',
        })

    both_delivery = bool(
        target.get('deliveryRequestedByBuyer')
        and target.get('deliveryRequestedBySeller')
    )

    if target.get('buyerConfirmed') and target.get('sellerConfirmed'):
        # 交易完成：所有情况下订单状态均为已完成交易
        target['status'] = 'completed'
        if both_delivery:
            target['deliveryStatus'] = 'awaiting_rider'
            target.setdefault('timeline', []).append({
                'time': now,
                'status': 'ready',
                'desc': '买卖双方均已确认，交易完成，等待配送员接单',
            })
            try:
                messages.notify_delivery_riders(
                    '闲置物品配送单',
                    f'订单 {order_id} 买卖双方均已确认并由配送员配送，可前往配送端接单。'
                )
            except OSError:
                pass
        else:
            target['deliveryStatus'] = 'self_arranged'
            target.setdefault('timeline', []).append({
                'time': now,
                'status': 'completed',
                'desc': '买卖双方均已确认，交易完成，由双方自行协商配送',
            })

    save_orders(orders)

    # 通知对方
    notify_id = target.get('sellerId') if role == 'buyer' else target.get('buyerId')
    notify_role = 'merchant' if role == 'buyer' else 'student'
    delivery_hint = '由配送员配送' if use_delivery else '自行协商配送'
    if target.get('buyerConfirmed') and target.get('sellerConfirmed'):
        content = f'订单 {order_id} 买卖双方均已确认，交易已完成（{delivery_hint}）。'
    else:
        content = f'订单 {order_id}：{"买家" if role == "buyer" else "卖家"}已确认，请及时确认。'
    try:
        messages.add_message(notify_id, '闲置订单确认提醒', content, notify_role)
    except OSError:
        pass

    target['status_text'] = _status_text(target)
    target['delivery_text'] = _delivery_text(target)
    return jsonify({'code': 200, 'msg': '已确认', 'data': target})


def find_order(order_id):
    return next((o for o in load_orders() if str(o.get('orderId')) == str(order_id)), None)


def get_buyer_orders(buyer_id):
    return [
        o for o in load_orders()
        if str(o.get('buyerId')) == str(buyer_id)
    ]


def secondhand_delivery_available():
    return [
        o for o in load_orders()
        if o.get('deliveryStatus') == 'awaiting_rider'
        and o.get('deliveryRequestedByBuyer')
        and o.get('deliveryRequestedBySeller')
        and not o.get('riderId')
        and o.get('status') != 'cancelled'
    ]


def secondhand_delivery_ongoing(rider_id):
    return [
        o for o in load_orders()
        if str(o.get('riderId')) == str(rider_id)
        and o.get('deliveryStatus') in ('accepted', 'delivering')
    ]


def secondhand_delivery_payload(order):
    seller = _find_user(order.get('sellerId')) or {}
    total = float(order.get('total', 0) or 0)
    try:
        base_fee = float(order.get('deliveryFee', 0) or 0)
    except (TypeError, ValueError):
        base_fee = 0.0
    if base_fee <= 0:
        base_fee = merchant_money.delivery_fee(total)
    return {
        'type': 'secondhand',
        'key': 'SH::' + str(order.get('orderId')),
        'orderId': order.get('orderId'),
        'merchantId': str(order.get('sellerId', '')),
        'shopName': order.get('sellerName') or seller.get('merchantname') or '闲置物品卖家',
        'shopAddr': seller.get('address', ''),
        'userId': order.get('buyerId', ''),
        'customer': order.get('receiverName') or order.get('buyerName', ''),
        'customerMasked': orderstatus.mask_name(
            order.get('receiverName') or order.get('buyerName')),
        'phoneMasked': orderstatus.mask_phone(order.get('phone')),
        'address': order.get('address', ''),
        'phone': order.get('phone', ''),
        'items': order.get('items', []),
        'total': total,
        'deliveryFee': round(base_fee, 2),
        'crossAreaFee': float(order.get('crossAreaFee', 0) or 0),
        'weatherSubsidy': float(order.get('weatherSubsidy', 0) or 0),
        'extraFee': float(order.get('extraFee', 0) or 0),
        'addons': order.get('addons', ''),
        'status': order.get('status'),
        'deliveryStatus': order.get('deliveryStatus', ''),
        'income': round(base_fee
                        + float(order.get('crossAreaFee', 0) or 0)
                        + float(order.get('weatherSubsidy', 0) or 0), 2),
        'createTime': order.get('createTime', ''),
        'pickupConfirmedAt': order.get('pickupConfirmedAt', ''),
        'deliveryStartAt': order.get('deliveryStartAt', ''),
        'estimatedMinutes': order.get('estimatedMinutes'),
        'estimatedArrivalAt': order.get('estimatedArrivalAt', ''),
    }


def accept_secondhand_delivery(rider_id, order_id, algorithm_fields=None):
    """配送员接单：仅买卖双方都选择由配送员配送时可接。"""
    orders = load_orders()
    target = next((o for o in orders if str(o.get('orderId')) == str(order_id)), None)
    if target is None:
        raise ValueError('订单不存在')
    if (target.get('deliveryStatus') != 'awaiting_rider'
            or not (target.get('deliveryRequestedByBuyer')
                    and target.get('deliveryRequestedBySeller'))):
        raise ValueError('买卖双方未选择由配送员配送或订单不可配送')
    if target.get('riderId'):
        raise ValueError('订单已被接单')

    now = _now()
    target['riderId'] = str(rider_id)
    target['deliveryStatus'] = 'accepted'
    if isinstance(algorithm_fields, dict):
        target.update(algorithm_fields)
    target.setdefault('timeline', []).append({
        'time': now, 'status': 'delivering', 'desc': '配送员已接单'
    })
    save_orders(orders)

    try:
        messages.add_message(
            target.get('buyerId'), '闲置订单配送',
            f'订单 {order_id} 已由配送员接单，正在配送中。', 'student'
        )
        messages.add_message(
            target.get('sellerId'), '闲置订单配送',
            f'订单 {order_id} 已由配送员接单。', 'merchant'
        )
    except OSError:
        pass
    return target


def mark_secondhand_delivered(rider_id, order_id):
    """配送员完成配送，订单进入已完成状态。"""
    orders = load_orders()
    target = next((o for o in orders if str(o.get('orderId')) == str(order_id)), None)
    if target is None:
        raise ValueError('订单不存在')
    if str(target.get('riderId')) != str(rider_id):
        raise ValueError('订单不属于当前配送员')

    now = _now()
    target['deliveryStatus'] = 'delivered'
    target['status'] = 'completed'
    target.setdefault('timeline', []).append({
        'time': now, 'status': 'delivered', 'desc': '配送员已送达'
    })
    save_orders(orders)
    return target


@secondhand_bp.route('/api/secondhand/orders/<order_id>/status', methods=['POST'])
def secondhand_orderstatus_api(order_id):
    user = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    data = request.get_json(silent=True) or request.form
    new_status = str(data.get('status', '') or '')
    if new_status not in ('cancelled',):
        return jsonify({'code': 400, 'msg': '订单状态不合法'}), 400

    orders = load_orders()
    target = next((o for o in orders if str(o.get('orderId')) == str(order_id)), None)
    if target is None or str(target.get('sellerId')) != str(user.get('id')):
        return jsonify({'code': 404, 'msg': '订单不存在'}), 404

    # 取消订单：仅在买卖双方都确认之前可取消，退款给买家、扣回商家收入并恢复库存
    if target.get('status') != 'paid':
        return jsonify({'code': 400, 'msg': '交易已完成，无法取消订单'}), 400

    total = float(target.get('total', 0) or 0)
    try:
        cross_fee = float(target.get('crossAreaFee', 0) or 0)
    except (TypeError, ValueError):
        cross_fee = 0.0
    try:
        weather_subsidy = float(target.get('weatherSubsidy', 0) or 0)
    except (TypeError, ValueError):
        weather_subsidy = 0.0
    refund = round(total + cross_fee + weather_subsidy, 2)

    ok, _ = merchant_money.deduct_money(user.get('id'), total)
    if not ok:
        return jsonify({'code': 400, 'msg': '商家余额不足，暂时无法取消订单'}), 400

    student_money.add_money(target.get('buyerId'), refund)

    products = load_products()
    for item in target.get('items') or []:
        product = next(
            (p for p in products if str(p.get('id')) == str(item.get('productId'))),
            None
        )
        if product is None:
            continue
        product['stock'] = int(product.get('stock', 0) or 0) + int(item.get('quantity', 0) or 0)
        if product.get('status') == STATUS_SOLD_OUT:
            product['status'] = STATUS_ON_SALE
        product['updateTime'] = _now()
    save_products(products)

    target['status'] = 'cancelled'
    target.setdefault('timeline', []).append({
        'time': _now(),
        'status': 'cancelled',
        'desc': '订单已取消，款项已退回买家',
    })
    save_orders(orders)

    try:
        messages.add_message(
            target.get('buyerId'),
            '闲置订单状态更新',
            f'订单 {order_id} 已取消，款项已退回校园卡。',
            'student'
        )
    except OSError:
        pass

    target['status_text'] = _status_text(target)
    target['delivery_text'] = _delivery_text(target)
    return jsonify({'code': 200, 'msg': '已更新', 'data': target})


@secondhand_bp.route('/api/secondhand/stats', methods=['GET'])
def secondhand_stats_api():
    user = _current_merchant()
    if user is None:
        return jsonify({'code': 401, 'msg': '未登录或无商家权限'}), 401

    uid = str(user.get('id'))
    products = [p for p in load_products() if str(p.get('merchantId')) == uid]
    orders = [o for o in load_orders() if str(o.get('sellerId')) == uid]
    on_sale = sum(1 for p in products
                  if p.get('status') == STATUS_ON_SALE and int(p.get('stock', 0) or 0) > 0)
    pending = sum(1 for o in orders if o.get('status') == 'paid')
    today = datetime.now().strftime('%Y-%m-%d')
    today_sales = sum(
        float(o.get('total', 0) or 0) for o in orders
        if str(o.get('createTime', '')).startswith(today) and o.get('status') != 'cancelled'
    )
    return jsonify({
        'code': 200,
        'data': {
            'on_sale': on_sale,
            'pending': pending,
            'today_sales': round(today_sales, 2),
            'products': len(products),
            'orders': len(orders),
        },
    })


# ============ 购物车结算支持 ============
def is_secondhand_cart(cart):
    """判断购物车是否属于闲置物品商家"""
    merchant_id = cart.get('merchantid')
    if merchant_id is None:
        return False

    merchants = _load_merchants()
    record = next((m for m in merchants if str(m.get('id')) == str(merchant_id)), None)
    if record and (
        record.get('category') == CATEGORY
        or CATEGORY in (record.get('tags') or [])
    ):
        return True

    return any(str(p.get('merchantId')) == str(merchant_id) for p in load_products())


def validate_carts(carts):
    """结算前校验闲置商品是否存在、在售且库存足够。

    返回 (ok, message)
    """
    products = load_products()
    for cart in carts:
        merchant_id = str(cart.get('merchantid'))
        for name, item in (cart.get('items') or {}).items():
            product = next(
                (p for p in products
                 if str(p.get('merchantId')) == merchant_id and p.get('name') == name),
                None
            )
            if product is None:
                return False, f'商品「{name}」不存在或已下架'
            if product.get('status') != STATUS_ON_SALE:
                return False, f'商品「{name}」已下架'
            try:
                need = int(item.get('qty', 0) or 0)
            except (TypeError, ValueError):
                need = 0
            if need > int(product.get('stock', 0) or 0):
                return False, f'商品「{name}」库存不足'
    return True, ''


def create_orders_from_cart(buyer_id, carts, remarks=None, order_id=None, fees_by_merchant=None):
    """把购物车中的闲置物品生成订单，扣减库存并给商家入账。

    由 CheckOrders 在购物车结算时调用；失败抛 ValueError。
    fees_by_merchant 为 {商家id: {crossAreaFee, weatherSubsidy, ...}}，
    额外费用由学生支付，不属于卖家货款。
    """
    ok, message = validate_carts(carts)
    if not ok:
        raise ValueError(message)

    buyer = _find_user(buyer_id) or {}
    remarks = remarks if isinstance(remarks, dict) else {}
    fees_by_merchant = fees_by_merchant if isinstance(fees_by_merchant, dict) else {}
    products = load_products()
    orders = load_orders()
    created = []
    now = _now()

    for cart in carts:
        merchant_id = str(cart.get('merchantid'))
        merchant_name = cart.get('merchantname', '')
        fees = fees_by_merchant.get(merchant_id) or {}
        try:
            cross_fee = round(float(fees.get('crossAreaFee', 0) or 0), 2)
        except (TypeError, ValueError):
            cross_fee = 0.0
        try:
            weather_subsidy = round(float(fees.get('weatherSubsidy', 0) or 0), 2)
        except (TypeError, ValueError):
            weather_subsidy = 0.0
        try:
            delivery_fee = round(float(fees.get('deliveryFee', 0) or 0), 2)
        except (TypeError, ValueError):
            delivery_fee = 0.0
        items_payload = []
        total = 0.0
        remark = str(remarks.get(merchant_id, '') or '').strip()

        for name, item in (cart.get('items') or {}).items():
            product = next(
                (p for p in products
                 if str(p.get('merchantId')) == merchant_id and p.get('name') == name),
                None
            )
            if product is None:
                raise ValueError(f'商品「{name}」不存在或已下架')
            qty = int(item.get('qty', 0) or 0)
            price = float(item.get('price', product.get('price', 0)) or 0)
            if qty > int(product.get('stock', 0) or 0):
                raise ValueError(f'商品「{name}」库存不足')

            product['stock'] = int(product.get('stock', 0) or 0) - qty
            if product['stock'] <= 0:
                product['stock'] = 0
                product['status'] = STATUS_SOLD_OUT
            product['updateTime'] = now

            items_payload.append({
                'productId': product.get('id', ''),
                'name': product.get('name', ''),
                'price': round(price, 2),
                'quantity': qty,
            })
            total += price * qty

        total = round(total, 2)
        selected_address = address_book.get_selected_address(buyer_id) or {}
        order = {
            'orderId': 'OD' + datetime.now().strftime('%Y%m%d%H%M%S') + uuid.uuid4().hex[:4].upper(),
            'buyerId': str(buyer_id),
            'buyerName': buyer.get('username') or buyer.get('deliveryname') or '同学',
            'sellerId': merchant_id,
            'sellerName': merchant_name,
            'items': items_payload,
            'total': total,
            'deliveryFee': delivery_fee,
            'crossAreaFee': cross_fee,
            'weatherSubsidy': weather_subsidy,
            'extraFee': round(cross_fee + weather_subsidy, 2),
            'studentPayTotal': round(total + cross_fee + weather_subsidy, 2),
            'receiverName': selected_address.get('name') or buyer.get('username') or '同学',
            'address': selected_address.get('address') or address_book.get_selected_address_text(buyer_id) or buyer.get('address', ''),
            'phone': selected_address.get('phone') or buyer.get('phone', ''),
            'addons': remark,
            'status': 'paid',
            'buyerConfirmed': False,
            'sellerConfirmed': False,
            'deliveryRequestedByBuyer': False,
            'deliveryRequestedBySeller': False,
            'deliveryStatus': 'pending_confirmation',
            'riderId': '',
            'timeline': [{'time': now, 'status': 'paid', 'desc': '已付款，等待买卖双方确认'}],
            'createTime': now,
        }
        orders.append(order)
        created.append(order)

        # 闲置交易下单时给商家入账货款，配送费在送达时从卖家收入扣除
        try:
            merchant_money.add_money(merchant_id, total)
            merchant_money.add_bill(
                merchant_id, 'income',
                f'闲置交易收入（{order["orderId"]}）', total
            )
        except OSError:
            pass

        try:
            messages.add_message(
                merchant_id,
                '闲置物品新订单',
                f'您有一笔闲置物品订单 {order["orderId"]}，金额 ¥{total:.2f}。',
                'merchant'
            )
            messages.add_message(
                buyer_id,
                '闲置物品下单成功',
                f'订单 {order["orderId"]} 已提交，金额 ¥{order["studentPayTotal"]:.2f}。',
                'student'
            )
        except OSError:
            pass

    save_products(products)
    save_orders(orders)
    return created
