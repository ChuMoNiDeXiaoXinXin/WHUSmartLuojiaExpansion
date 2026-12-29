"""学生地址簿

地址保存在 data/address.json：
[
  {
    "userId": "学号",
    "selectedId": "ADDR...",
    "addresses": [
      {
        "id": "ADDR...",
        "label": "默认地址",
        "address": "文理学部3舍",
        "isDefault": true,
        "createTime": "...",
        "updateTime": "..."
      }
    ]
  }
]

data/users.json 中的 address 作为默认地址，默认地址不可删除。
"""
import json
import uuid

from datetime import datetime
from pathlib import Path

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
ADDRESS_FILE = DATA_DIR / 'address.json'
USERS_FILE = DATA_DIR / 'users.json'

address_bp = Blueprint('address', __name__)


def _now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _new_id():
    return 'ADDR' + uuid.uuid4().hex[:10].upper()


def _validate_contact(name, phone):
    name = str(name or '').strip()
    phone = str(phone or '').strip()
    if len(name) > 20:
        return None, None, '姓名不能超过20个字符'
    if len(phone) > 20:
        return None, None, '联系方式不能超过20个字符'
    if phone and not (phone.isdigit() or all(ch.isdigit() or ch in '+- ' for ch in phone)):
        return None, None, '联系方式格式不正确'
    return name, phone, ''


def _load_json(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, type(default)) else default
    except (OSError, json.JSONDecodeError):
        return default


def _save_json(path, data):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_users():
    return _load_json(USERS_FILE, [])


def save_users(users):
    _save_json(USERS_FILE, users)


def load_records():
    return _load_json(ADDRESS_FILE, [])


def save_records(records):
    _save_json(ADDRESS_FILE, records)


def _find_user(users, uid):
    return next((u for u in users if str(u.get('id')) == str(uid)), None)


def _find_record(records, uid):
    return next((r for r in records if str(r.get('userId')) == str(uid)), None)


def _default_text(user):
    return str((user or {}).get('address') or '').strip()


def _make_default(user):
    now = _now()
    return {
        'id': _new_id(),
        'label': '默认地址',
        'address': _default_text(user),
        'name': str((user or {}).get('username') or (user or {}).get('deliveryname') or ''),
        'phone': str((user or {}).get('phone') or ''),
        'isDefault': True,
        'createTime': now,
        'updateTime': now,
    }


def ensure_user(uid):
    """确保用户在地址簿中有记录，并返回该记录。"""
    uid = str(uid or '')
    if not uid:
        return None
    users = load_users()
    user = _find_user(users, uid)
    if user is None:
        return None

    records = load_records()
    record = _find_record(records, uid)
    changed = False
    if record is None:
        record = {'userId': uid, 'selectedId': '', 'addresses': []}
        records.append(record)
        changed = True

    addresses = record.get('addresses')
    if not isinstance(addresses, list):
        addresses = []
        record['addresses'] = addresses
        changed = True

    default = next((a for a in addresses if a.get('isDefault')), None)
    if default is None:
        default = _make_default(user)
        addresses.insert(0, default)
        changed = True
    else:
        # 默认地址来自账户资料，姓名 / 联系方式不可修改，仅补齐缺失字段
        if not str(default.get('address') or '').strip():
            default['address'] = _default_text(user)
            changed = True
        if not default.get('name') and (user.get('username') or user.get('deliveryname')):
            default['name'] = user.get('username') or user.get('deliveryname')
            changed = True
        if not default.get('phone') and user.get('phone'):
            default['phone'] = user.get('phone')
            changed = True
        default['isDefault'] = True

    # 清理异常数据并确保默认地址存在
    normalized = []
    for item in addresses:
        if not isinstance(item, dict) or not item.get('id'):
            changed = True
            continue
        if not item.get('label'):
            item['label'] = '地址'
        if not item.get('address'):
            changed = True
            continue
        if not item.get('name'):
            item['name'] = default.get('name') or ''
            changed = True
        if not item.get('phone'):
            item['phone'] = default.get('phone') or ''
            changed = True
        item['isDefault'] = bool(item.get('isDefault'))
        normalized.append(item)
    if len(normalized) != len(addresses):
        record['addresses'] = normalized
        addresses = normalized
        changed = True

    if not addresses:
        default = _make_default(user)
        addresses.append(default)
        record['addresses'] = addresses
        changed = True

    selected_id = str(record.get('selectedId') or '')
    selected = next((a for a in addresses if str(a.get('id')) == selected_id), None)
    if selected is None:
        record['selectedId'] = str(default.get('id'))
        changed = True

    if changed:
        save_records(records)
    return record


def get_selected_address(uid):
    record = ensure_user(uid)
    if not record:
        return None
    addresses = record.get('addresses') or []
    selected_id = str(record.get('selectedId') or '')
    selected = next((a for a in addresses if str(a.get('id')) == selected_id), None)
    if selected is None:
        selected = next((a for a in addresses if a.get('isDefault')), None)
    return selected


def get_selected_address_text(uid):
    selected = get_selected_address(uid)
    if selected:
        return str(selected.get('address') or '')
    user = _find_user(load_users(), uid) or {}
    return str(user.get('address') or '')


def get_selected_contact(uid):
    """返回当前选中地址的 (姓名, 电话)，缺失时回退账户资料。"""
    selected = get_selected_address(uid) or {}
    user = _find_user(load_users(), uid) or {}
    name = selected.get('name') or user.get('username') or user.get('deliveryname') or ''
    phone = selected.get('phone') or user.get('phone') or ''
    return str(name), str(phone)


def _update_default_user_address(uid, address):
    users = load_users()
    changed = False
    for user in users:
        if str(user.get('id')) == str(uid):
            user['address'] = address
            changed = True
    if changed:
        save_users(users)


def _payload(record):
    addresses = record.get('addresses') or []
    selected_id = str(record.get('selectedId') or '')
    default = next((a for a in addresses if a.get('isDefault')), None)
    return {
        'addresses': addresses,
        'selectedId': selected_id,
        'defaultId': str(default.get('id')) if default else '',
        'defaultName': (default or {}).get('name', ''),
        'defaultPhone': (default or {}).get('phone', ''),
    }


@address_bp.route('/MyAddress')
def my_address_page():
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template(
        'Students/MyAddress.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        user_id=session.get('id'),
    )


@address_bp.route('/api/addresses', methods=['GET'])
def addresses_api():
    uid = session.get('id')
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    record = ensure_user(uid)
    if record is None:
        return jsonify({'code': 404, 'msg': '用户不存在'}), 404
    payload = _payload(record)
    payload['code'] = 200
    return jsonify(payload)


@address_bp.route('/api/addresses', methods=['POST'])
def address_add_api():
    uid = session.get('id')
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    data = request.get_json(silent=True) or request.form
    label = str(data.get('label') or '').strip()
    address = str(data.get('address') or '').strip()
    name, phone, contact_error = _validate_contact(
        data.get('name'), data.get('phone'))
    if contact_error:
        return jsonify({'code': 400, 'msg': contact_error}), 400
    if not address:
        return jsonify({'code': 400, 'msg': '请输入地址'}), 400
    if len(address) > 100:
        return jsonify({'code': 400, 'msg': '地址不能超过100个字符'}), 400
    if len(label) > 20:
        return jsonify({'code': 400, 'msg': '地址名称不能超过20个字符'}), 400

    record = ensure_user(uid)
    if record is None:
        return jsonify({'code': 404, 'msg': '用户不存在'}), 404
    if len(record.get('addresses') or []) >= 20:
        return jsonify({'code': 400, 'msg': '最多保存20个地址'}), 400

    default = next((a for a in record.get('addresses') or [] if a.get('isDefault')), {})
    now = _now()
    item = {
        'id': _new_id(),
        'label': label or '地址',
        'address': address,
        'name': name or default.get('name', ''),
        'phone': phone or default.get('phone', ''),
        'isDefault': False,
        'createTime': now,
        'updateTime': now,
    }
    record.setdefault('addresses', []).append(item)
    records = load_records()
    target = _find_record(records, uid)
    if target is None:
        records.append(record)
    else:
        target.update(record)
    save_records(records)
    payload = _payload(record)
    payload.update({'code': 200, 'msg': '地址已添加'})
    return jsonify(payload)


@address_bp.route('/api/addresses/<address_id>', methods=['PUT', 'POST'])
def address_update_api(address_id):
    uid = session.get('id')
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    data = request.get_json(silent=True) or request.form
    label = data.get('label')
    address = data.get('address')
    name = data.get('name')
    phone = data.get('phone')

    record = ensure_user(uid)
    if record is None:
        return jsonify({'code': 404, 'msg': '用户不存在'}), 404
    target = next(
        (a for a in (record.get('addresses') or []) if str(a.get('id')) == str(address_id)),
        None
    )
    if target is None:
        return jsonify({'code': 404, 'msg': '地址不存在'}), 404
    if target.get('isDefault'):
        return jsonify({'code': 400, 'msg': '默认地址、姓名和联系方式不可修改'}), 400

    contact_name, contact_phone, contact_error = _validate_contact(
        name if name is not None else target.get('name'),
        phone if phone is not None else target.get('phone'))
    if contact_error:
        return jsonify({'code': 400, 'msg': contact_error}), 400

    if label is not None:
        label = str(label).strip()
        if len(label) > 20:
            return jsonify({'code': 400, 'msg': '地址名称不能超过20个字符'}), 400
        target['label'] = label or '地址'
    if address is not None:
        address = str(address).strip()
        if not address:
            return jsonify({'code': 400, 'msg': '请输入地址'}), 400
        if len(address) > 100:
            return jsonify({'code': 400, 'msg': '地址不能超过100个字符'}), 400
        target['address'] = address
    if name is not None or phone is not None:
        target['name'] = contact_name
        target['phone'] = contact_phone
    target['updateTime'] = _now()

    records = load_records()
    stored = _find_record(records, uid)
    if stored is None:
        records.append(record)
    else:
        stored.update(record)
    save_records(records)
    payload = _payload(record)
    payload.update({'code': 200, 'msg': '地址已更新'})
    return jsonify(payload)


@address_bp.route('/api/addresses/<address_id>', methods=['DELETE'])
def address_delete_api(address_id):
    uid = session.get('id')
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    record = ensure_user(uid)
    if record is None:
        return jsonify({'code': 404, 'msg': '用户不存在'}), 404
    target = next(
        (a for a in (record.get('addresses') or []) if str(a.get('id')) == str(address_id)),
        None
    )
    if target is None:
        return jsonify({'code': 404, 'msg': '地址不存在'}), 404
    if target.get('isDefault'):
        return jsonify({'code': 400, 'msg': '默认地址不可删除'}), 400

    record['addresses'] = [
        a for a in record.get('addresses') or []
        if str(a.get('id')) != str(address_id)
    ]
    if str(record.get('selectedId')) == str(address_id):
        default = next((a for a in record['addresses'] if a.get('isDefault')), None)
        if default is None and record['addresses']:
            default = record['addresses'][0]
        record['selectedId'] = str(default.get('id')) if default else ''

    records = load_records()
    stored = _find_record(records, uid)
    if stored is None:
        records.append(record)
    else:
        stored.update(record)
    save_records(records)
    payload = _payload(record)
    payload.update({'code': 200, 'msg': '地址已删除'})
    return jsonify(payload)


@address_bp.route('/api/addresses/<address_id>/select', methods=['POST'])
def address_select_api(address_id):
    uid = session.get('id')
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    record = ensure_user(uid)
    if record is None:
        return jsonify({'code': 404, 'msg': '用户不存在'}), 404
    target = next(
        (a for a in (record.get('addresses') or []) if str(a.get('id')) == str(address_id)),
        None
    )
    if target is None:
        return jsonify({'code': 404, 'msg': '地址不存在'}), 404

    record['selectedId'] = str(target.get('id'))
    records = load_records()
    stored = _find_record(records, uid)
    if stored is None:
        records.append(record)
    else:
        stored.update(record)
    save_records(records)
    payload = _payload(record)
    payload.update({'code': 200, 'msg': '已设为当前地址'})
    return jsonify(payload)
