"""
购物车处理模块（Flask 蓝图）
数据持久化到 data/shoppingcar.json，按用户 file.
"""
import json
import os
import time

from flask import Blueprint, request, jsonify, session, render_template

cart_bp = Blueprint('cart', __name__)

# ============ 配置 ============
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CART_FILE = os.path.join(BASE_DIR, 'data', 'shoppingcar.json')


def _ensure_file():
    if not os.path.exists(CART_FILE):
        os.makedirs(os.path.dirname(CART_FILE), exist_ok=True)
        with open(CART_FILE, 'w', encoding='utf-8') as f:
            json.dump([], f, ensure_ascii=False, indent=2)


def _load_carts():
    _ensure_file()
    try:
        with open(CART_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                return list(data.values())
    except (json.JSONDecodeError, FileNotFoundError):
        return []
    return []


def _save_carts(carts):
    _ensure_file()
    with open(CART_FILE, 'w', encoding='utf-8') as f:
        json.dump(carts, f, ensure_ascii=False, indent=2)


def _current_user_id():
    """用户 id 唯一来源：后端 session['id']（前端 localStorage.wuhanId 同步此值）"""
    return session.get('id')


def _recalc_value(items):
    """按 items 重算购物车总价 value = Σ(qty*price)"""
    return round(sum(i["qty"] * i["price"] for i in items.values()), 2)


def add_item(merchantid, merchantname, item_name, qty, price):
    """同一用户+同一商家合并一条记录；不同商家各自生成一条。
    记录： {"id":用户id, "merchantid", "merchantname", "value":总价,
           "items": {菜品名: {"qty","price"}}}"""
    carts = _load_carts()
    found = None
    user_id = _current_user_id()
    for c in carts:
        if c.get('id') == user_id and str(c.get('merchantid')) == str(merchantid):
            found = c
            break

    if found is None:
        found = {
            "id": user_id,
            "merchantid": merchantid,
            "merchantname": merchantname,
            "value": 0.0,
            "items": {},
        }
        carts.append(found)

    item = found["items"].setdefault(item_name, {"qty": 0, "price": price})
    item["qty"] += qty
    item["price"] = price
    found["value"] = _recalc_value(found["items"])

    _save_carts(carts)
    return found


def get_cart(merchantid=None):
    carts = _load_carts()
    user_id = _current_user_id()          # 统一来源
    if merchantid is not None:
        for c in carts:
            if c.get('id') == user_id and str(c.get('merchantid')) == str(merchantid):
                return c
        return {"merchantid": merchantid, "value": 0.0, "items": {}}
    return [c for c in carts if c.get('id') == user_id]


def get_cart_count(merchantid):
    c = get_cart(merchantid)              # 位置参数现在就是 merchantid
    return sum(i["qty"] for i in c.get("items", {}).values())


def set_qty(merchantid, item_name, qty):
    user_id = _current_user_id()
    carts = _load_carts()
    for c in carts:
        if c.get('id') == user_id and str(c.get('merchantid')) == str(merchantid):
            if qty <= 0:
                c["items"].pop(item_name, None)
            elif item_name in c["items"]:
                c["items"][item_name]["qty"] = qty
            c["value"] = _recalc_value(c["items"])
            _save_carts(carts)
            return c
    return None


def clear_cart(merchantid=None):
    """清空某用户的购物车（不传商家则清空该用户全部）"""
    user_id = _current_user_id()
    carts = _load_carts()
    if merchantid is not None:
        carts = [c for c in carts
                 if not (c.get('id') == user_id and str(c.get('merchantid')) == str(merchantid))]
    else:
        carts = [c for c in carts if c.get('id') != user_id]
    _save_carts(carts)
    return {"ok": True}


# ============ 蓝图路由 ============
@cart_bp.route('/cart')
def cart_page():
    """打开购物车页面"""
    user_carts = get_cart()
    total_count = sum(
        i["qty"] for c in user_carts for i in c.get("items", {}).values()
    )
    return render_template(
        'cart.html',
        carts=user_carts,
        total_count=total_count,
    )


@cart_bp.route('/cart/api/list', methods=['GET'])
def cart_list_api():
    """返回当前用户全部购物车记录（按商家拆分多条）"""
    user_carts = get_cart()
    return jsonify({"code": 200, "data": user_carts})


@cart_bp.route('/cart/api/add', methods=['POST'])
def cart_add_api():
    """加购：{merchantid, merchantname, item_name, qty, price}"""
    data = request.get_json(silent=True) or request.form
    try:
        merchantid = data.get('merchantid')
        merchantname = data.get('merchantname', '')
        item_name = data.get('item_name') or data.get('foodname')
        qty = int(data.get('qty', 1))
        price = float(data.get('price', 0) or data.get('price', 0))
        if not merchantid or not item_name:
            return jsonify({"code": 400, "msg": "参数不完整"}), 400
        c = add_item(merchantid, merchantname, item_name, qty, price)
        return jsonify({
            "code": 200,
            "msg": "添加成功",
            "count": get_cart_count(merchantid),
            "cart": c,
        })
    except (TypeError, ValueError):
        return jsonify({"code": 400, "msg": "参数格式错误"}), 400


@cart_bp.route('/cart/api/qty', methods=['POST'])
def cart_qty_api():
    """修改数量：{merchantid, item_name, qty}"""
    data = request.get_json(silent=True) or request.form
    merchantid = data.get('merchantid')
    item_name = data.get('item_name')
    try:
        qty = int(data.get('qty', 1))
    except ValueError:
        return jsonify({"code": 400, "msg": "数量格式错误"}), 400
    c = set_qty(merchantid, item_name, qty)
    if not c:
        return jsonify({"code": 404, "msg": "购物车不存在"}), 404
    return jsonify({"code": 200, "msg": "更新成功", "cart": c})


@cart_bp.route('/cart/api/clear', methods=['POST'])
def cart_clear_api():
    """清空购物车（可带 merchantid 只清空某商家）"""
    data = request.get_json(silent=True) or request.form
    merchantid = data.get('merchantid')
    clear_cart(merchantid)
    return jsonify({"code": 200, "msg": "已清空"})


@cart_bp.route('/cart/api/count', methods=['GET'])
def cart_count_api():
    """某商家购物车角标数：/cart/api/count?merchantid=1"""
    merchantid = request.args.get('merchantid')
    if not merchantid:
        # 返回该用户全部商家各自的件数
        result = {}
        for c in get_cart():
            result[str(c['merchantid'])] = sum(
                i["qty"] for i in c.get("items", {}).values())
        return jsonify({"code": 200, "data": result})
    return jsonify({"code": 200, "count": get_cart_count(merchantid)})