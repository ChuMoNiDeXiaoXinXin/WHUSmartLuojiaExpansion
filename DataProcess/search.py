"""
搜索功能蓝图：从 data/Merchants.json 和 data/foods.json 读取数据，
按关键词搜索店铺和菜品，并渲染到 templates/Students/Search.html
"""
import json
import os
from flask import Blueprint, render_template, request

from DataProcess.SecondHandMerchant import available_products, filter_visible_stores

# 创建蓝图，路由前缀设为 /search
search_bp = Blueprint('search', __name__, url_prefix='/search')

# 项目根目录（DataProcess 的上一级），用于定位 data 目录
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'data')
MERCHANTS_FILE = os.path.join(DATA_DIR, 'Merchants.json')
FOODS_FILE = os.path.join(DATA_DIR, 'foods.json')
USERS_FILE = os.path.join(DATA_DIR, 'users.json')

def _load_json(path, default):
    """安全读取 JSON 文件，失败返回空容器"""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default

def _placeholder_char(name):
    """
    取名称的第一个有效字符作为图片占位。
    去掉首尾空白后取第一个非空字符，若为空返回 '？'。
    """
    if name:
        text = str(name).strip()
        if text:
            return text[0]
    return '？'

def _get_merchants():
    """读取店铺数据，取 merchantname / address / id / merchantlogo 字段"""
    data = _load_json(MERCHANTS_FILE, [])
    if isinstance(data, dict):
        data = data.get('merchants', [])
    # 「闲置物品」分类里没有在售商品的店铺不进入搜索结果（按原始字段判断，先过滤再取字段）
    data = filter_visible_stores([m for m in (data or []) if isinstance(m, dict)])
    merchants = []
    for m in data:
        name = m.get('merchantname', '')
        logo = m.get('merchantlogo', '')
        merchants.append({
            'id': m.get('id', ''),
            'name': name,
            'address': m.get('address', ''),
            'logo': logo,
            'placeholder': _placeholder_char(name) if not logo else '',
        })
    return merchants

def _get_foods():
    """
    读取菜品数据，取 foodId / id / foodname / foodimage 字段。
    注意：foods.json 中每个菜品的 id 字段即其所属商家的 id，
    因此搜索结果点击菜品时，用 fd['id'] 作为跳转到 /menu/<id> 的依据。
    """
    data = _load_json(FOODS_FILE, [])
    if isinstance(data, dict):
        data = data.get('foods', [])
    foods = []
    for fd in data or []:
        if not fd:
            continue
        name = fd.get('foodname', '')
        image = fd.get('foodimage', '')
        # f_id 即所属商家的 id（食物通过 id 关联商家）
        f_id = fd.get('id', '')
        foods.append({
            'foodId': fd.get('foodId', ''),
            'id': f_id,                      # 所属商家 id
            'name': name,
            'image': image,
            'placeholder': _placeholder_char(name) if not image else '',
            'merchant_id': f_id,             # = id，用于 /menu/<merchant_id>
        })
    return foods

def _image_url(value):
    if not value:
        return ''
    value = str(value).replace('\\', '/')
    if value.startswith('http') or value.startswith('data:image') or value.startswith('/static/'):
        return value
    last = value.split('/')[-1]
    if '.' in last:
        return '/static/Images/' + last
    return ''


def _get_idle_products():
    """已上架且交易未完成的闲置物品"""
    data = _load_json(MERCHANTS_FILE, [])
    merchant_map = {
        str(m.get('id')): m for m in (data or []) if isinstance(m, dict)
    }
    user_map = {
        str(u.get('id')): u for u in _load_json(USERS_FILE, []) if isinstance(u, dict)
    }
    items = []
    for product in available_products():
        merchant_id = str(product.get('merchantId', ''))
        merchant = merchant_map.get(merchant_id) or {}
        seller = user_map.get(merchant_id) or {}
        name = product.get('name', '')
        items.append({
            'id': product.get('id', ''),
            'name': name,
            'image': _image_url(product.get('image', '')),
            'placeholder': _placeholder_char(name),
            'merchant_name': product.get('merchantname', '') or merchant.get('merchantname', ''),
            'merchant_address': merchant.get('address', '') or seller.get('address', ''),
        })
    return items


@search_bp.route('/')
def search_page():
    keyword = request.args.get('q', '').strip().lower()
    merchants = _get_merchants()
    foods = _get_foods()
    idle_products = _get_idle_products()

    # 建立 id -> 商家 的映射，用于给菜品补上所属商家名称/地址
    merchant_map = {str(m['id']): m for m in merchants}
    results = []
    if keyword:
        # 店铺匹配：点击前往本店菜单页 /menu/<id>
        for m in merchants:
            if keyword in m['name'].lower() or keyword in str(m['id']).lower():
                results.append({
                    'type': '店铺',
                    'title': m['name'],
                    'detail': m['address'],
                    'img': m['logo'],
                    'placeholder': m['placeholder'],
                    'target_id': m['id'],
                    'target_url': '/menu/' + str(m['id']),
                })
        # 菜品匹配：点击前往所属商家菜单页 /menu/<merchant_id>
        for fd in foods:
            if keyword in fd['name'].lower() or keyword in str(fd['id']).lower():
                # 查出所属商家
                merchant = merchant_map.get(str(fd['merchant_id']))
                results.append({
                    'type': '菜品',
                    'title': fd['name'],
                    'detail': fd['image'],
                    'img': fd['image'],
                    'placeholder': fd['placeholder'],
                    'target_id': fd['merchant_id'],
                    'target_url': '/menu/' + str(fd['merchant_id']),
                    # 新增：所属商家的名称与地址
                    'merchant_name': merchant['name'] if merchant else fd['name'],
                    'merchant_address': merchant['address'] if merchant else '',
                })
        # 闲置物品匹配：点击前往全部闲置物品页面，并定位到对应商品
        for product in idle_products:
            if keyword in product['name'].lower() or keyword in str(product['id']).lower():
                results.append({
                    'type': '闲置物品',
                    'title': product['name'],
                    'detail': product['merchant_address'],
                    'img': product['image'],
                    'placeholder': product['placeholder'],
                    'target_id': product['id'],
                    'target_url': '/AllIdleItems#product-' + str(product['id']),
                    'merchant_name': product['merchant_name'],
                    'merchant_address': product['merchant_address'],
                })

    return render_template(
        'Students/Search.html',
        results=results,
        keyword=keyword
    )

@search_bp.route('/api/search')
def search_api():
    """
    （可选）JSON 接口：供前端异步搜索调用，返回 JSON。
    结果中同样携带 target_url，前端点击即跳转到 /menu/<merchant_id>。
    """
    keyword = request.args.get('q', '').strip().lower()
    merchants = _get_merchants()
    foods = _get_foods()
    idle_products = _get_idle_products()
    results = []
    if keyword:
        for m in merchants:
            if keyword in m['name'].lower() or keyword in str(m['id']).lower():
                results.append({
                    'type': '店铺', 'title': m['name'],
                    'detail': m['address'], 'img': m['logo'],
                    'placeholder': m['placeholder'],
                    'target_url': '/menu/' + str(m['id']), 'id': m['id'],
                })
        for fd in foods:
            if keyword in fd['name'].lower() or keyword in str(fd['id']).lower():
                results.append({
                    'type': '菜品', 'title': fd['name'],
                    'detail': fd['image'], 'img': fd['image'],
                    'placeholder': fd['placeholder'],
                    'target_url': '/menu/' + str(fd['merchant_id']), 'id': fd['id'],
                })
        for product in idle_products:
            if keyword in product['name'].lower() or keyword in str(product['id']).lower():
                results.append({
                    'type': '闲置物品', 'title': product['name'],
                    'detail': product['merchant_address'], 'img': product['image'],
                    'placeholder': product['placeholder'],
                    'target_url': '/AllIdleItems#product-' + str(product['id']),
                    'id': product['id'],
                    'merchant_name': product['merchant_name'],
                })
    return {'results': results}
