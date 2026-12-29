import json
from pathlib import Path
from flask import Blueprint, render_template, abort, request, session, jsonify

from DataProcess.SecondHandMerchant import is_store_hidden

choose_menu_bp = Blueprint('choose_menu', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent  # 项目根目录
MERCHANTS_FILE = BASE_DIR / 'data' / 'Merchants.json'
FOODS_FILE = BASE_DIR / 'data' / 'foods.json'


def _load_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def _is_owner_or_admin(merchant):
    """当前会话是否是该店铺店主，或拥有 admin 身份。

    用于空店铺（闲置物品分类且没有可购买商品）的菜单页预览：
    店主和管理员照常打开，其它人按顾客处理。
    """
    uid = str(session.get('id') or '')
    if not uid:
        return False
    if uid == str(merchant.get('id') or ''):
        return True
    # 与项目其它权限判断一致：只看当前生效身份 session['roles'] 里的 admin
    roles = session.get('roles') or []
    return isinstance(roles, list) and 'admin' in roles

@choose_menu_bp.route('/menu/<merchant_id>')
def show_menu(merchant_id):
    """根据商家 id（Merchants.json 的 id == foods.json 的 id）渲染对应菜单"""
    mid = request.args.get('id', '')
    merchants = _load_json(MERCHANTS_FILE)
    foods = _load_json(FOODS_FILE)

    # 1. 找到该 id 对应的商家
    merchant = next(
        (m for m in merchants if str(m.get('id')) == str(merchant_id)),
        None
    )
    if not merchant:
        abort(404, description='商家不存在')

    # 「闲置物品」店铺没有可购买商品时，顾客直接访问菜单页也打不开
    # 店主本人和管理员不受限制，方便补货前预览自己的店铺
    if is_store_hidden(merchant) and not _is_owner_or_admin(merchant):
        abort(404, description='店铺暂无在售商品')

    # 2. 用同一 id 匹配该商家的菜品
    merchant_foods = [f for f in foods if str(f.get('id')) == str(merchant['id'])]

    # 3. 组装成需要的数据结构
    items = []
    for f in merchant_foods:
        img = f.get('foodimage', '').strip()
        if img:
            pic = img                    # 真实图片 URL
        else:
            pic = f.get('foodname', '')[:1]   # 占位：菜品第一个字
        items.append({
            'pic': pic,
            'name': f.get('foodname', ''),
            'price': float(f.get('price', 0)),
            'bg': '#00b894',
            'desc': f.get('description', ''),
            'not_alone': bool(f.get('not_alone')),
        })

    store_data = {
        'store_name': merchant.get('merchantname', ''),
        'merchant_id': merchant.get('id', ''),
        'foot': '关于商家…',
        'items': items,
    }

    return render_template(
        'Students/ChoosetheMenu.html',
        store=store_data,
        merchant_id=mid
    )

