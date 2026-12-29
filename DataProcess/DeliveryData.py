"""配送员数据模块

配送端的配送员资料、在线状态、准时率、评分等数据统一保存在
data/Delivery.json 中，users.json 只保留登录与身份信息。
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
DELIVERY_FILE = DATA_DIR / 'Delivery.json'
USERS_FILE = DATA_DIR / 'users.json'

DEFAULT_STATUS = '空闲'
DEFAULT_ONLINE_HOURS = 5.2
DEFAULT_ON_TIME_RATE = 100.0
DEFAULT_RATING = 5.0
DEFAULT_MAX_ORDERS = 5
MIN_MAX_ORDERS = 1
MAX_MAX_ORDERS = 10
DELIVERY_STATUSES = ('空闲', '接单中', '休息中', '配送中')

# 强制休息窗口：22:30 ~ 次日 06:30
REST_START_MINUTES = 22 * 60 + 30
REST_END_MINUTES = 6 * 60 + 30


def now_str():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _load_list(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def load_users():
    return _load_list(USERS_FILE)


def load_riders():
    return _load_list(DELIVERY_FILE)


def save_riders(riders):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(DELIVERY_FILE, 'w', encoding='utf-8') as f:
        json.dump(riders if isinstance(riders, list) else [], f,
                  ensure_ascii=False, indent=2)


def find_rider(riders, uid):
    return next(
        (r for r in riders if str(r.get('id')) == str(uid)),
        None
    )


def _new_rider(user):
    """根据 users.json 中的配送员账号生成 Delivery.json 记录。"""
    info = user.get('deliveryInfo')
    if not isinstance(info, dict):
        info = {}
    now = now_str()
    return {
        'id': str(user.get('id', '')),
        'deliveryname': user.get('deliveryname') or user.get('username') or '配送员',
        'phone': user.get('phone', ''),
        'image': user.get('image', ''),
        'vehicle': info.get('vehicle') or '电动车',
        'area': info.get('area') or '',
        'status': DEFAULT_STATUS,
        'online': True,
        'onlineHours': DEFAULT_ONLINE_HOURS,
        'onTimeRate': DEFAULT_ON_TIME_RATE,
        'rating': DEFAULT_RATING,
        'maxOrders': DEFAULT_MAX_ORDERS,
        'deliveredCount': 0,
        'createTime': now,
        'updateTime': now,
    }


def _fill_defaults(rider):
    """补齐旧记录缺失字段，不覆盖已有的配送数据。"""
    defaults = {
        'deliveryname': '配送员',
        'phone': '',
        'image': '',
        'vehicle': '电动车',
        'area': '',
        'status': DEFAULT_STATUS,
        'online': True,
        'onlineHours': DEFAULT_ONLINE_HOURS,
        'onTimeRate': DEFAULT_ON_TIME_RATE,
        'rating': DEFAULT_RATING,
        'maxOrders': DEFAULT_MAX_ORDERS,
        'deliveredCount': 0,
        'createTime': now_str(),
        'updateTime': now_str(),
    }
    changed = False
    for key, value in defaults.items():
        if key not in rider:
            rider[key] = value
            changed = True
    return changed


def sync_riders():
    """把 users.json 中已有但 Delivery.json 缺失的配送员数据复制过来。"""
    users = load_users()
    riders = [r for r in load_riders() if isinstance(r, dict)]
    changed = False

    for user in users:
        if 'delivery' not in (user.get('roles') or []):
            continue
        uid = str(user.get('id', ''))
        rider = find_rider(riders, uid)
        if rider is None:
            riders.append(_new_rider(user))
            changed = True
        elif _fill_defaults(rider):
            changed = True

    if changed:
        save_riders(riders)
    return riders


def get_rider(uid):
    riders = sync_riders()
    return find_rider(riders, uid)


def update_rider(uid, **fields):
    """更新配送员数据，返回更新后的记录；不存在时返回 None。"""
    riders = sync_riders()
    rider = find_rider(riders, uid)
    if rider is None:
        return None
    rider.update(fields)
    rider['updateTime'] = now_str()
    save_riders(riders)
    return rider


def is_online(uid):
    rider = get_rider(uid)
    if not rider:
        return False
    if in_rest_window():
        return False
    return bool(rider.get('online'))


def in_rest_window(now=None):
    """是否处于 22:30 ~ 次日 06:30 的强制休息时间。"""
    now = now or datetime.now()
    current = now.hour * 60 + now.minute
    return current >= REST_START_MINUTES or current < REST_END_MINUTES


def enforce_rest_window(uid, now=None):
    """强制休息窗口内下线；06:30 后进入配送端自动上线。"""
    now = now or datetime.now()
    rider = get_rider(uid)
    if rider is None:
        return None
    in_rest = in_rest_window(now)
    changed = {}
    if in_rest:
        if rider.get('online') or rider.get('status') not in ('休息中', None):
            changed = {'online': False, 'status': '休息中',
                       'restForcedAt': now_str()}
    else:
        # 06:30 后访问配送端，自动上线
        if not rider.get('online') and rider.get('status') != '配送中':
            changed = {'online': True,
                       'status': rider.get('status') if rider.get('status') in ('接单中', '配送中') else '空闲',
                       'autoOnlineAt': now_str()}
    if changed:
        rider = update_rider(uid, **changed)
    return rider


def normalize_max_orders(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return DEFAULT_MAX_ORDERS
    return max(MIN_MAX_ORDERS, min(MAX_MAX_ORDERS, number))


# ============ 超时与派单权重 ============
TIMEOUT_GRACE_MINUTES = 3
DAILY_EXEMPT_COUNT = 3
TIMEOUT_TRIGGER_COUNT = 4
PENALTY_DAYS = 7
PENALTY_FACTOR = 0.15          # 每个生效惩罚降低 15% 派单权重，可叠加
PENALTY_FACTOR_FLOOR = 0.2


def today_key(now=None):
    return (now or datetime.now()).strftime('%Y-%m-%d')


def active_penalties(rider, now=None):
    """返回当前仍在生效的派单权重惩罚列表。"""
    now = now or datetime.now()
    result = []
    for item in (rider or {}).get('dispatchPenalties') or []:
        if not isinstance(item, dict):
            continue
        start = item.get('start') or ''
        end = item.get('end') or ''
        if start and end and start <= today_key(now) <= end:
            result.append(item)
    return result


def dispatch_weight_factor(rider, now=None):
    """派单权重系数：1.0 为正常，多个惩罚叠加递减。"""
    count = len(active_penalties(rider, now))
    if not count:
        return 1.0
    return max(PENALTY_FACTOR_FLOOR, 1.0 - PENALTY_FACTOR * count)


def record_timeout(rider_id, late_minutes, order_id='', now=None):
    """记录超时并更新评分 / 派单权重。

    返回 {counted, exempted, over3, penaltyAdded}。
    """
    now = now or datetime.now()
    try:
        late = float(late_minutes or 0)
    except (TypeError, ValueError):
        late = 0.0
    result = {
        'lateMinutes': round(late, 1),
        'counted': False,
        'exempted': False,
        'over3': late > TIMEOUT_GRACE_MINUTES,
        'penaltyAdded': False,
    }
    if late <= 0:
        return result

    riders = sync_riders()
    rider = find_rider(riders, rider_id)
    if rider is None:
        return result

    history = rider.get('timeoutHistory')
    if not isinstance(history, dict):
        history = {}
    day = today_key(now)
    stats = history.get(day)
    if not isinstance(stats, dict):
        stats = {'within3': 0, 'over3': 0, 'exempted': 0, 'counted': 0}
    for key in ('within3', 'over3', 'exempted', 'counted'):
        stats.setdefault(key, 0)

    if late > TIMEOUT_GRACE_MINUTES:
        stats['over3'] += 1
        stats['counted'] += 1
        result['counted'] = True
    elif stats['exempted'] < DAILY_EXEMPT_COUNT:
        stats['exempted'] += 1
        result['exempted'] = True
    else:
        stats['within3'] += 1
        stats['counted'] += 1
        result['counted'] = True

    # 评分：超时 3 分钟以上必然降低；其余被计入的超时也轻微降低
    try:
        rating = float(rider.get('rating', DEFAULT_RATING) or DEFAULT_RATING)
    except (TypeError, ValueError):
        rating = DEFAULT_RATING
    try:
        on_time = float(rider.get('onTimeRate', DEFAULT_ON_TIME_RATE) or 0)
    except (TypeError, ValueError):
        on_time = DEFAULT_ON_TIME_RATE
    if result['counted']:
        penalty = 0.15 if result['over3'] else 0.05
        rating = max(0.0, round(rating - penalty, 2))
        on_time = max(0.0, round(on_time - (3.0 if result['over3'] else 1.0), 2))
        rider['rating'] = rating
        rider['onTimeRate'] = on_time

    # 累计 4 单超时：从第二天起连续 7 天降低派单权重，可叠加
    if stats['counted'] >= TIMEOUT_TRIGGER_COUNT:
        penalties = rider.get('dispatchPenalties')
        if not isinstance(penalties, list):
            penalties = []
        start = (now + timedelta(days=1)).strftime('%Y-%m-%d')
        end = (now + timedelta(days=PENALTY_DAYS)).strftime('%Y-%m-%d')
        already = any(
            isinstance(p, dict) and p.get('reasonDate') == day
            and p.get('start') == start for p in penalties
        )
        if not already:
            penalties.append({
                'start': start,
                'end': end,
                'reason': '当日累计 %d 单超时' % stats['counted'],
                'reasonDate': day,
                'orderId': str(order_id or ''),
                'createdAt': now_str(),
            })
            result['penaltyAdded'] = True
        rider['dispatchPenalties'] = penalties

    history[day] = stats
    # 只保留最近 30 天
    for key in sorted(history.keys())[:-30]:
        history.pop(key, None)
    rider['timeoutHistory'] = history
    rider['lastTimeoutOrderId'] = str(order_id or '')
    rider['lastTimeoutAt'] = now_str()
    save_riders(riders)
    result['dailyCounted'] = stats['counted']
    result['dailyExempted'] = stats['exempted']
    result['dispatchWeight'] = dispatch_weight_factor(rider, now)
    return result
