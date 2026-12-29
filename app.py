import json
import os
import re

from pathlib import Path
from flask_cors import CORS

from flask import Flask, session, render_template, redirect, url_for, request, jsonify, make_response
from datetime import datetime

from DataProcess import DeliveryData
from DataProcess.DeliveryAlgorithm import delivery_algorithm_bp
from DataProcess.LuoJiaTime import luojiatime_bp
from DataProcess.AddressBook import address_bp, get_selected_address_text
from DataProcess.Dispatch import dispatch_bp
from DataProcess.Admin import admin_bp
from DataProcess.register import register_bp
from DataProcess.recommandation import recommand_blueprint, get_recommendations
from DataProcess.ChoosetheMerchant import choosethemerchant_blueprint
from DataProcess.ChoosetheMenu import choose_menu_bp
from DataProcess.search import search_bp
from DataProcess.shoppingcar import cart_bp
from DataProcess.CheckOrders import check_orders_bp
from DataProcess.UsersforStudents import student_bp
from DataProcess.UsersforMerchants import merchant_bp
from DataProcess.OrdersforMerchant import orders_merchant_bp
from DataProcess.DataforMerchant import data_merchant_bp
from DataProcess.MoneyForMerchant import money_merchant_bp
from DataProcess.MoneyForDelivery import money_delivery_bp
from DataProcess.SecondHandMerchant import secondhand_bp
from DataProcess.UsersforDelivery import delivery_bp
from DataProcess.Change import change_bp
from DataProcess.MoneyForStudent import money_bp
from DataProcess.Messages import messages_bp
from DataProcess.Appeals import appeal_bp
from DataProcess.Reviews import review_bp
from DataProcess import weather as weather_center


def _load_env_file(path):
    """读取项目根目录的可选 .env 文件；已存在的系统环境变量优先。"""
    if not path.exists():
        return
    try:
        for raw in path.read_text(encoding='utf-8').splitlines():
            line = raw.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        pass


_load_env_file(Path(__file__).with_name('.env'))

app = Flask(__name__)
app.secret_key = os.environ.get('FLASK_SECRET_KEY', 'dev-only-change-me')

# 蓝图
app.register_blueprint(register_bp)
app.register_blueprint(recommand_blueprint)
app.register_blueprint(choosethemerchant_blueprint)
app.register_blueprint(choose_menu_bp)
app.register_blueprint(search_bp)
app.register_blueprint(cart_bp)
app.register_blueprint(check_orders_bp)
app.register_blueprint(student_bp)
app.register_blueprint(merchant_bp)
app.register_blueprint(orders_merchant_bp)
app.register_blueprint(data_merchant_bp)
app.register_blueprint(money_merchant_bp)
app.register_blueprint(money_delivery_bp)
app.register_blueprint(secondhand_bp)
app.register_blueprint(delivery_bp)
app.register_blueprint(change_bp)
app.register_blueprint(money_bp)
app.register_blueprint(messages_bp)
app.register_blueprint(appeal_bp)
app.register_blueprint(review_bp)
app.register_blueprint(delivery_algorithm_bp)
app.register_blueprint(luojiatime_bp)
app.register_blueprint(address_bp)
app.register_blueprint(dispatch_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(weather_center.weather_bp)

weather_center.start_scheduler()

CORS(app)                           # 开启跨域，前端拿 API 时不会 CORS 报错
get_recommendations()               # 获取推荐商家列表，每次启动都会生成一次

USERS_FILE = Path(app.root_path) / 'data' / 'users.json'

def load_users():
    """读取静态 JSON 用户数据。"""
    """读取 users.json，若不存在则返回空列表"""
    if os.path.exists(USERS_FILE):
        with open(USERS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    return []

def pick_page(roles):
    """根据用户身份返回对应的 Flask 视图函数名称。"""
    if 'student' in roles:
        return 'students_page'
    if 'admin' in roles:
        return 'admin_index_page'
    if 'merchant' in roles:
        return 'merchant_page'
    if 'delivery' in roles:
        return 'delivery_page'
    return 'login'


def is_student_id(uid):
    """13 位数字账号视为学生账号，可切换多个已分配角色。"""
    return bool(re.fullmatch(r'[0-9]{13}', str(uid or '')))

@app.route('/')

@app.route('/login', methods=['GET'])
def login():
    return render_template('login.html')

@app.route('/login_submit', methods=['POST'])
def login_submit():
    # 兼容 JSON 和表单两种提交
    if request.is_json:
        data = request.get_json(silent=True) or {}
        id = str(data.get('id', '')).strip()
        password = str(data.get('password', ''))
    else:
        id = request.form.get('id', '').strip()
        password = request.form.get('password', '')

    if not re.fullmatch(r'[0-9]{4,13}', id or ''):
        return jsonify(success=False, message='账号必须为4～13位数字'), 400

    try:
        users = load_users()
    except (OSError, json.JSONDecodeError) as exc:
        app.logger.exception('读取 users.json 失败')
        return jsonify(success=False, message='用户数据读取失败，请检查 users.json 配置'), 500

    account = next(
        (item for item in users if str(item.get('id')) == id),
        None
    )

    if account is None:
        return jsonify(success=False, message='账号不存在，请检查后重试'), 401

    if account.get('password') != password:
        return jsonify(success=False, message='密码错误！请重试'), 401

    user = account

    roles = user.get('roles', [])
    if not isinstance(roles, list) or not roles:
        return jsonify(success=False, message='该账号身份配置有误'), 400

    # 同一浏览器只保留一个账号：先清掉旧会话，再写入当前身份
    session.clear()
    session['id'] = id
    session['roles'] = list(roles)
    session['all_roles'] = list(roles)   # 保留完整角色，供切换身份用
    session.permanent = False            # 会话 Cookie：关闭浏览器后自动失效

    # 根据身份决定页面
    route_map = {
        'admin': '/adminIndex',
        'student': '/smartcanteenIndex',
        'merchant': '/merchantIndex',
        'delivery': '/deliveryIndex',
    }
    # 学生 + 管理员同时存在时优先进学生端
    if 'student' in roles:
        target = '/smartcanteenIndex'
    elif 'admin' in roles:
        target = '/adminIndex'
    else:
        target = route_map.get(roles[0], '/login')

    # 按登录身份取显示名称：商家取 merchantname，配送员取 deliveryname，其余取 username
    if roles[0] == 'merchant':
        username = user.get('merchantname', '') or user.get('username', '')
    elif roles[0] == 'delivery':
        username = user.get('deliveryname', '') or user.get('username', '')
    else:
        username = user.get('username', '')

    return jsonify(
        success=True,
        id=id,
        username=username,
        roles=list(roles),
        redirect=target
    )

@app.route('/smartcanteenIndex')
def students_page():
    current_id = session.get('id')
    roles = session.get('roles') or []
    if 'student' not in roles:
        return redirect(url_for('login'))

    from DataProcess.recommandation import _read_recommendations
    recommand_list = _read_recommendations()

    return render_template(
        'Students/SmartCanteenIndex.html',
        canteen_roles=roles,
        all_roles=session.get('all_roles') or roles,
        user_id=current_id,
        selected_address=get_selected_address_text(current_id)
    )

# 商家端
@app.route('/merchantIndex')
def merchant_page():
    if 'merchant' not in (session.get('roles') or []):
        return redirect(url_for('login'))

    # 当前登录商户的 id（登录时已存入 session）
    current_id = session.get('id')

    merchantname = None   # 兜底默认值
    users_file = os.path.join(os.path.dirname(__file__), 'data', 'users.json')
    try:
        with open(users_file, 'r', encoding='utf-8') as f:
            users = json.load(f)
            for u in users:
                if str(u.get('id')) == str(current_id):   # 按 id 精准匹配
                    if u.get('merchantname'):
                        merchantname = u['merchantname']
                    break
    except Exception:
        merchantname = None

    return render_template(
        'Merchants/MerchantIndex.html',
        canteen_roles=session.get('roles') or [],
        all_roles=session.get('all_roles') or session.get('roles') or [],
        shop_name=merchantname,
        user_id=current_id          # 传给模板，供 JS 用
    )


# 配送端
@app.route('/deliveryIndex')
def delivery_page():
    if 'delivery' not in (session.get('roles') or []):
        return redirect(url_for('login'))

    current_id = session.get('id')
    DeliveryData.enforce_rest_window(current_id)
    rider = DeliveryData.get_rider(current_id) or {}
    deliveryname = rider.get('deliveryname')

    # 兜底：Delivery.json 中缺少资料时再从 users.json 读取
    if not deliveryname:
        users_file = os.path.join(os.path.dirname(__file__), 'data', 'users.json')
        try:
            with open(users_file, 'r', encoding='utf-8') as f:
                users = json.load(f)
                for u in users:
                    if str(u.get('id')) == str(current_id):
                        if u.get('deliveryname'):
                            deliveryname = u['deliveryname']
                        break
        except Exception:
            deliveryname = None

    return render_template(
        'Deliveries/DeliveryIndex.html',
        canteen_roles=session.get('roles') or [],
        all_roles=session.get('all_roles') or session.get('roles') or [],
        deliveryname=deliveryname,
        user_id=current_id          # 传给模板，供 JS 用
    )

@app.route('/api/current_user')
def current_user():
    """前端以 session 为唯一身份来源，用它同步 localStorage.wuhanId"""
    return jsonify({
        'user_id': session.get('id'),
        'roles': session.get('roles') or [],
        'all_roles': session.get('all_roles') or [],
    })


@app.route('/api/switch_role', methods=['POST'])
def switch_role():
    """在「我的」页切换身份，同步修改 session['roles']"""
    uid = session.get('id')
    if not uid:
        return jsonify({'success': False, 'message': '未登录'}), 401
    role = (request.get_json(silent=True) or {}).get('role')
    all_roles = session.get('all_roles')
    if not all_roles:
        user = next((u for u in load_users() if str(u.get('id')) == str(uid)), None)
        all_roles = (user or {}).get('roles', [])
    if role not in all_roles:
        return jsonify({'success': False, 'message': '没有该身份权限'}), 403
    current_role = (session.get('roles') or [None])[0]
    if not is_student_id(uid) and role != current_role:
        return jsonify({
            'success': False,
            'message': '非13位学生账号只能保持当前角色，不能切换身份'
        }), 403
    session['roles'] = [role]
    target = {
        'admin': '/adminIndex',
        'student': '/smartcanteenIndex',
        'merchant': '/MerchantIndex2',
        'delivery': '/deliveryIndex',
    }.get(role, '/smartcanteenIndex')
    return jsonify({'success': True, 'roles': session['roles'], 'redirect': target})


@app.route('/logout', methods=['GET', 'POST'])
def logout():
    """退出登录：清空服务端 session 与旧的 wuhanId Cookie"""
    session.clear()
    if request.method == 'GET' and not request.is_json:
        return redirect(url_for('login'))
    resp = make_response(jsonify({'success': True}))
    resp.delete_cookie('wuhanId')
    return resp

if __name__ == '__main__':
    app.run(
        host=os.environ.get('FLASK_HOST', '127.0.0.1'),
        port=int(os.environ.get('FLASK_PORT', '5000')),
        debug=os.environ.get('FLASK_DEBUG', '0') == '1',
    )
