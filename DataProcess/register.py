import os
import json
import time

from pathlib import Path
from flask import Blueprint, request, jsonify, render_template, send_file, abort, url_for, send_from_directory, make_response, Response, session, redirect
from werkzeug.utils import secure_filename

from DataProcess import DeliveryData

# 创建蓝图
register_bp = Blueprint('register', __name__, url_prefix='')

USERS_FILE = Path(__file__).resolve().parent.parent / "data" / "users.json"
MERCHANTS_FILE = Path(__file__).resolve().parent.parent / "data" / "Merchants.json"

# ----------------------------
# 协议文件下载路由（从 /data 动态拉取）
# ----------------------------
AGREEMENT_FILES = {
    'user': {
        'merchant': Path(__file__).resolve().parent.parent / "data" / 'UserAgreementforMerchant.md',
        'delivery': Path(__file__).resolve().parent.parent / "data" / 'UserAgreementforDelivery.md'
    },
    'privacy': {
        'merchant': Path(__file__).resolve().parent.parent / "data" / 'PrivacyPolicyforMerchant.md',
        'delivery': Path(__file__).resolve().parent.parent / "data" / 'PrivacyPolicyforDelivery.md'
    }
}

# 「加入商家 / 加入配送员」使用的协议文件
JOIN_AGREEMENT_FILES = {
    'merchant': {
        'user': 'UserAgreementforSecondHand.md',
        'privacy': 'PrivacyPolicyforSecondHand.md',
    },
    'delivery': {
        'user': 'UserAgreementforDelivery.md',
        'privacy': 'PrivacyPolicyforDelivery.md',
    }
}

def load_users():
    """读取静态 JSON 用户数据。"""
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


def _save_join_image(file_storage, prefix):
    """保存加入商家时上传的图片，返回存储路径"""
    if file_storage is None or not getattr(file_storage, 'filename', ''):
        return ''
    original = secure_filename(file_storage.filename) or 'image'
    ext = os.path.splitext(original)[1].lower()
    if ext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp'):
        return ''
    image_dir = Path(__file__).resolve().parent.parent / 'static' / 'Images'
    image_dir.mkdir(parents=True, exist_ok=True)
    filename = f'{prefix}_{int(time.time() * 1000)}{ext}'
    file_storage.save(image_dir / filename)
    return 'static\\Images\\' + filename

@register_bp.route('/get-agreement/<role>/<doc_type>', methods=['GET'])
def get_agreement(role, doc_type):
    if role not in ('merchant', 'delivery') or doc_type not in ('user', 'privacy'):
        return jsonify({'success': False, 'message': '参数错误'}), 400
    filename = AGREEMENT_FILES[doc_type][role]
    file_path = Path(__file__).resolve().parent.parent / 'data' / filename
    if not os.path.exists(file_path):
        return jsonify({'success': False, 'message': '协议文件不存在'}), 404
    with open(file_path, 'r', encoding='utf-8') as f:
        text = f.read()
    resp = make_response(jsonify({'success': True, 'text': text}))
    # 浏览器缓存 1 小时，作用域限定于该用户角色+文档类型
    resp.headers['Cache-Control'] = 'public, max-age=3600'
    resp.headers['ETag'] = '"' + file_path.name + '-' + str(os.path.getmtime(file_path)) + '"'
    return resp

_AGREEMENT_CACHE = {}
def _load_agreement_cache():
    for dtype, rolemap in AGREEMENT_FILES.items():
        for role, fname in rolemap.items():
            p = Path(__file__).resolve().parent.parent / 'data' / fname
            _AGREEMENT_CACHE[(dtype, role)] = p.read_text(encoding='utf-8') if p.exists() else ''
# 应用启动时调用一次 _load_agreement_cache()，get_agreement 直接查缓存即可

@register_bp.route('/get-agreements/<role>', methods=['GET'])
def get_agreements(role):
    if role not in ('merchant', 'delivery'):
        return jsonify({'success': False, 'message': '参数错误'}), 400
    result = {}
    for dtype in ('user', 'privacy'):
        fname = AGREEMENT_FILES[dtype][role]
        p = Path(__file__).resolve().parent.parent / 'data' / fname
        result[dtype] = p.read_text(encoding='utf-8') if p.exists() else ''
    return jsonify({'success': True, 'agreements': result})


# ============ 加入商家 / 加入配送员 ============
@register_bp.route('/get-join-agreements/<role>', methods=['GET'])
def get_join_agreements(role):
    """加入身份时使用的两份协议"""
    if role not in JOIN_AGREEMENT_FILES:
        return jsonify({'success': False, 'message': '参数错误'}), 400

    agreements = {}
    files = {}
    for dtype in ('user', 'privacy'):
        fname = JOIN_AGREEMENT_FILES[role][dtype]
        path = Path(__file__).resolve().parent.parent / 'data' / fname
        agreements[dtype] = path.read_text(encoding='utf-8') if path.exists() else ''
        files[dtype] = fname

    return jsonify({'success': True, 'agreements': agreements, 'files': files})


@register_bp.route('/get-join-agreement/<role>/<doc_type>', methods=['GET'])
def get_join_agreement(role, doc_type):
    """下载指定协议"""
    if role not in JOIN_AGREEMENT_FILES or doc_type not in ('user', 'privacy'):
        return jsonify({'success': False, 'message': '参数错误'}), 400

    fname = JOIN_AGREEMENT_FILES[role][doc_type]
    path = Path(__file__).resolve().parent.parent / 'data' / fname
    if not path.exists():
        return jsonify({'success': False, 'message': '协议文件不存在'}), 404

    return jsonify({
        'success': True,
        'text': path.read_text(encoding='utf-8'),
        'filename': fname,
    })


@register_bp.route('/JointoMerchant')
def jointo_merchant_page():
    """学生加入商家"""
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template(
        'Students/JointoMerchant.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


@register_bp.route('/JointoDelivery')
def jointo_delivery_page():
    """学生加入配送员"""
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template(
        'Students/JointoDelivery.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


@register_bp.route('/api/join_merchant', methods=['POST'])
def join_merchant_api():
    """为当前账号增加商家身份（不生成新 id）"""
    uid = session.get('id')
    if not uid:
        return jsonify({'success': False, 'message': '未登录'}), 401

    users = load_users()
    user = next((u for u in users if str(u.get('id')) == str(uid)), None)
    if user is None:
        return jsonify({'success': False, 'message': '用户不存在'}), 404

    roles = user.get('roles') or []
    if not isinstance(roles, list):
        roles = []
    if 'merchant' in roles:
        return jsonify({'success': False, 'message': '当前账号已经是商家'}), 400

    name = str(request.form.get('merchantname', '') or '').strip()
    if not name:
        return jsonify({'success': False, 'message': '请填写商家名称'}), 400

    logo_path = _save_join_image(request.files.get('merchantlogo'), 'joinmerchantlogo_' + str(uid))
    image_path = _save_join_image(request.files.get('merchantimage'), 'joinmerchantimage_' + str(uid))
    if not logo_path:
        return jsonify({'success': False, 'message': '请上传商户LOGO'}), 400
    if not image_path:
        return jsonify({'success': False, 'message': '请上传商户形象图'}), 400

    roles.append('merchant')
    user['roles'] = roles
    user['merchantname'] = name
    user['merchantlogo'] = logo_path
    user['merchantimage'] = image_path
    save_users(users)

    # 同步到学生端可浏览的商家列表，使用当前账号 id，不生成新 id
    merchants = load_merchants()
    existing = next((m for m in merchants if str(m.get('id')) == str(uid)), None)
    if existing is None:
        merchants.append({
            'merchantname': name,
            'address': user.get('address', ''),
            'id': str(uid),
            'tags': ['闲置物品'],
            'category': '闲置物品',
            'rate': 0,
            'sales': '0',
            'time': '30分钟',
            'from': '¥0起送',
            'merchantlogo': logo_path,
            'merchantimage': image_path,
        })
    else:
        existing['merchantname'] = name
        existing['merchantlogo'] = logo_path
        existing['merchantimage'] = image_path
        existing['category'] = '闲置物品'
        tags = existing.get('tags') if isinstance(existing.get('tags'), list) else []
        if '闲置物品' not in tags:
            tags.append('闲置物品')
        existing['tags'] = tags
    save_merchants(merchants)

    session.clear()
    return jsonify({'success': True, 'message': '注册成功，请重新登录'})


@register_bp.route('/api/join_delivery', methods=['POST'])
def join_delivery_api():
    """为当前账号增加配送员身份（不生成新 id）"""
    uid = session.get('id')
    if not uid:
        return jsonify({'success': False, 'message': '未登录'}), 401

    users = load_users()
    user = next((u for u in users if str(u.get('id')) == str(uid)), None)
    if user is None:
        return jsonify({'success': False, 'message': '用户不存在'}), 404

    roles = user.get('roles') or []
    if not isinstance(roles, list):
        roles = []
    if 'delivery' in roles:
        return jsonify({'success': False, 'message': '当前账号已经是配送员'}), 400

    data = request.form if request.form else (request.get_json(silent=True) or {})
    area = str(data.get('area', '') or '').strip()
    vehicle = str(data.get('vehicle', '') or '').strip()
    if area not in ('文理学部', '工学部', '信息学部', '医学部', '口腔医学院'):
        return jsonify({'success': False, 'message': '请选择配送区域'}), 400
    if vehicle not in ('步行', '自行车', '电动车', '摩托车'):
        return jsonify({'success': False, 'message': '请选择配送交通方式'}), 400

    roles.append('delivery')
    user['roles'] = roles
    user['deliveryname'] = user.get('deliveryname') or user.get('username') or '配送员'
    info = user.get('deliveryInfo')
    if not isinstance(info, dict):
        info = {}
    info['area'] = area
    info['vehicle'] = vehicle
    info.pop('status', None)
    user['deliveryInfo'] = info
    save_users(users)
    DeliveryData.sync_riders()

    session.clear()
    return jsonify({'success': True, 'message': '注册成功，请重新登录'})

def generate_merchant_id(users, area, category):
    """
    生成商家ID（4位）：
    第一位：区域（1文理/2工学/3信息/4医学/5口腔）
    第二位：分类（0美食/1甜点饮品/2超市便利/3生鲜果蔬）
    第三、四位：编号 01~99 顺延
    """
    # 统一转成字符串，兼容整数和数字字符串
    area_code = str(area).strip()
    cat_code = str(category).strip()

    # 验证编号是否有效
    if area_code not in {'1', '2', '3', '4', '5'}:
        return None

    if cat_code not in {'0', '1', '2', '3'}:
        return None

    prefix = area_code + cat_code  # 前两位，如 "12"

    # 找出该前缀下已存在的编号，取最大值 + 1
    used_numbers = []
    for u in users:
        uid = str(u.get('id', '')).strip()

        # 只统计4位数字，且前两位匹配的商家ID
        if len(uid) == 4 and uid.isdigit() and uid.startswith(prefix):
            used_numbers.append(int(uid[2:]))

    next_num = max(used_numbers, default=0) + 1

    if next_num > 99:
        return None  # 编号用尽

    return f"{prefix}{next_num:02d}"

def generate_delivery_id(users):
    """
    生成配送员ID（6位）：
    前两位默认"00"，后四位生成（1~9999）
    当前两位编号用完后，前两位顺延（00->01->02...）
    """
    used_ids = set(u.get('id', '') for u in users)

    # 遍历前两位 00~99
    for prefix in range(0, 100):
        pre_str = f"{prefix:02d}"  # "00", "01", ...
        existing_numbers = set()
        for uid in used_ids:
            if len(uid) == 6 and uid.isdigit() and uid.startswith(pre_str):
                existing_numbers.add(int(uid[2:]))  # 后四位
        # 从1~9999中找未使用的
        for num in range(1, 10000):
            full_id = f"{pre_str}{num:04d}"
            if full_id not in used_ids:
                return full_id  # d 找到可用ID
    return None  # 全部用尽

@register_bp.route('/register', methods=['GET', 'POST'])
def register():
    area_map = {
                    '1': '文理学部',
                    '2': '工学部',
                    '3': '信息学部',
                    '4': '医学部',
                    '5': '口腔医学院',
                }

    if request.method == 'POST':
        users = load_users()
        role = request.form.get('roles')

        if role == 'merchant':
            # ===== 商家注册 =====
            # 从前端取数据
            area = request.form.get('area')
            merchantname = request.form.get('merchantname')
            addressexpend = request.form.get('addressexpend')
            category = request.form.get('category')
            password = request.form.get('password')
            phone = request.form.get('phone')

            # 地址解析
            area_name = area_map.get(str(area), '')

            # 生成商家ID
            user_id = generate_merchant_id(users, area, category)
            if user_id is None:
                return jsonify({'success': False, 'message': '该分类下编号已用尽'})

            # 处理上传的文件
            merchantlogo = request.files.get('merchantlogo')
            merchantimage = request.files.get('merchantimage')
            merchantlogo_path = ''
            merchantimage_path = ''
            if merchantlogo:
                merchantlogo_path = os.path.join('static\\Images', merchantlogo.filename)
                merchantlogo.save(merchantlogo_path)
            if merchantimage:
                merchantimage_path = os.path.join('static\\Images', merchantimage.filename)
                merchantimage.save(merchantimage_path)

            # 组装商家数据
            user_data = {
                "id": user_id,
                "merchantname": merchantname,
                "password": password,
                "roles": ["merchant"],
                "address": f"{area_name}{addressexpend}",
                "phone": phone,
                "merchantlogo": merchantlogo_path,
                "merchantimage": merchantimage_path
            }

            # 后续还要在Merchants.json加数据。
            users.append(user_data)

        elif role == 'delivery':
            # ===== 配送员注册 =====
            deliveryname = request.form.get('deliveryname')
            delivery_info_json = request.form.get('deliveryInfo')
            password = request.form.get('password')
            phone = request.form.get('phone')

            # 解析 deliveryInfo（包含 area 和 vehicle）
            try:
                dinfo = json.loads(delivery_info_json) if delivery_info_json else {}
            except json.JSONDecodeError:
                dinfo = {}
            vehicle = dinfo.get('vehicle', '')
            area = area_map.get(str(dinfo.get('area', '')), '')

            # 生成配送员ID
            user_id = generate_delivery_id(users)
            if user_id is None:
                return jsonify({'success': False, 'message': '配送员编号已用尽'})

            # 处理上传的头像（图片 或 Emoji）
            avatar_file = request.files.get('image')      # 上传的图片文件（可能为 None）
            avatar_emoji = request.form.get('avatar_emoji')  # 选中的 Emoji 字符串（可能为 None）
            avatar_path = ''

            # 情况一：有图片文件
            if avatar_file:
                avatar_path = os.path.join('static\\Images', avatar_file.filename)
                avatar_file.save(avatar_path)

            # 情况二：没图片文件，但有 Emoji
            elif avatar_emoji:
                avatar_path = avatar_emoji   # 直接把 Emoji 字符串存进去

            # 情况三：都没有，则可能是前端校验漏了（可选：给出错误）
            else:
                return jsonify({'success': False, 'message': '请选择头像（上传图片或选择 Emoji）'})

            # 组装配送员数据
            user_data = {
                "id": user_id,
                "deliveryname": deliveryname,
                "password": password,
                "roles": ["delivery"],
                "phone": phone,
                "image": avatar_path,
                "deliveryInfo": {
                    "area": f"{area}",
                    "vehicle": vehicle
                }
            }
            users.append(user_data)

        else:
            return jsonify({'success': False, 'message': '无效的角色'})

        # 保存到 users.json，并同步生成 Delivery.json 配送员资料
        save_users(users)
        DeliveryData.sync_riders()
        return jsonify({'success': True, 'user_id': user_id})
    else:
        # ===== GET 请求：返回注册页面 =====
        return render_template('register.html')