"""多单合并配送调度算法

在原有配送算法（DeliveryAlgorithm / mapprocess）基础上实现：
- 订单空间聚合；
- 先取后送、容量、时间窗约束；
- 贪心最近邻初始路线；
- 禁忌搜索路线优化；
- 新订单动态插入；
- 时间、距离、顺路度、负载、服务质量综合评分；
- 高峰期自适应权重；
- 高峰基础加时：每单 +30 分钟；
- 为降低超时，平峰单批次最多 2 单、高峰单批次最多 1 单。

本模块只生成调度建议，不直接修改 Menus.json / SecondHandOrders.json。
"""
import json
import math
import random

from datetime import datetime, time as time_cls, timedelta
from pathlib import Path

from flask import Blueprint, jsonify, request, session

from DataProcess import DeliveryAlgorithm as delivery_algorithm
from DataProcess import DeliveryData
from DataProcess import mapprocess
from DataProcess import orderstatus

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
USERS_FILE = DATA_DIR / 'users.json'
MENUS_FILE = DATA_DIR / 'Menus.json'
SECONDHAND_ORDERS_FILE = DATA_DIR / 'SecondHandOrders.json'
MERCHANTS_FILE = DATA_DIR / 'Merchants.json'

dispatch_bp = Blueprint('dispatch', __name__)

# 为控制超时，普通时段最多 2 单，高峰时段最多 1 单
MAX_BATCH_ORDERS = 2
PEAK_MAX_BATCH_ORDERS = 1
CLUSTER_RADIUS_METERS = 700
PICKUP_SERVICE_MINUTES = 2
DROP_SERVICE_MINUTES = 2
DEFAULT_DELIVERY_WINDOW_MINUTES = 90
MAX_LATENESS_MINUTES = 30

DEFAULT_WEIGHTS = {
    'time': 0.35,
    'distance': 0.25,
    'match': 0.15,
    'load': 0.15,
    'quality': 0.10,
}
PEAK_WEIGHTS = {
    'time': 0.45,
    'distance': 0.20,
    'match': 0.15,
    'load': 0.10,
    'quality': 0.10,
}
OFFPEAK_WEIGHTS = {
    'time': 0.30,
    'distance': 0.35,
    'match': 0.15,
    'load': 0.10,
    'quality': 0.10,
}

# 高峰时段与高峰加时
PEAK_WINDOWS = (
    (time_cls(11, 35), time_cls(12, 40)),
    (time_cls(17, 0), time_cls(18, 0)),
)
# 高峰基础加时：高峰时段每单 +30 分钟
PEAK_ORDER_EXTRA_MINUTES = 30


def _load_json(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, type(default)) else default
    except (OSError, json.JSONDecodeError):
        return default


def _now():
    return datetime.now()


def _fmt(dt):
    return dt.strftime('%Y-%m-%d %H:%M:%S')


def _parse_time(value):
    if isinstance(value, datetime):
        return value
    text = str(value or '').strip()
    if not text:
        return None
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%dT%H:%M'):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def _time_from_orderid(orderid):
    text = str(orderid or '')
    if text.startswith('OD') and len(text) >= 16 and text[2:16].isdigit():
        s = text[2:16]
        try:
            return datetime.strptime(s, '%Y%m%d%H%M%S')
        except ValueError:
            return None
    return None


def _find_user(users, uid):
    return next((u for u in users if str(u.get('id')) == str(uid)), None)


def _shop_address(merchant_id, merchant_name=''):
    merchants = _load_json(MERCHANTS_FILE, [])
    for m in merchants:
        if str(m.get('id')) == str(merchant_id):
            return str(m.get('address') or '')
    if merchant_name:
        for m in merchants:
            if m.get('merchantname') == merchant_name:
                return str(m.get('address') or '')
    user = _find_user(_load_json(USERS_FILE, []), merchant_id) or {}
    return str(user.get('address') or '')


def _deadline_for(order_time, source='menu'):
    base = order_time or _now()
    # 高峰每单 +30 分钟同时体现在承诺送达时间上，避免把合理高峰加时误判为超时
    extra = PEAK_ORDER_EXTRA_MINUTES if is_peak_time(base) else 0
    return base + timedelta(minutes=DEFAULT_DELIVERY_WINDOW_MINUTES + extra)


def _make_order(raw, source, order_id, pickup_address, drop_address,
                create_time, buyer_id='', merchant_id='', merchant_name=''):
    pickup = mapprocess.address_coordinates(pickup_address)
    drop = mapprocess.address_coordinates(drop_address)
    if not pickup or not drop:
        return None
    now = create_time or _now()
    return {
        'id': f'{source}:{order_id}:{merchant_id}',
        'orderId': str(order_id),
        'source': source,
        'buyerId': str(buyer_id or ''),
        'merchantId': str(merchant_id or ''),
        'merchantName': merchant_name,
        'pickupAddress': pickup_address,
        'dropAddress': drop_address,
        'pickup': pickup,
        'drop': drop,
        'createTime': _fmt(now),
        'deadline': _fmt(_deadline_for(now, source)),
        'volume': 1,
    }


def load_pending_orders():
    """读取当前可派的普通订单与闲置订单。"""
    users = _load_json(USERS_FILE, [])
    orders = []

    for record in _load_json(MENUS_FILE, []):
        if not orderstatus.is_preparing(record.get('status')) or record.get('riderId'):
            continue
        order_id = str(record.get('orderid', ''))
        buyer = _find_user(users, record.get('id')) or {}
        pickup = _shop_address(record.get('merchantid'), record.get('merchantname', ''))
        drop = record.get('address') or buyer.get('address', '')
        item = _make_order(
            record, 'menu', order_id, pickup, drop,
            _time_from_orderid(order_id),
            buyer_id=record.get('id', ''),
            merchant_id=record.get('merchantid', ''),
            merchant_name=record.get('merchantname', ''),
        )
        if item:
            orders.append(item)

    for record in _load_json(SECONDHAND_ORDERS_FILE, []):
        if record.get('deliveryStatus') != 'awaiting_rider' or record.get('riderId'):
            continue
        order_id = str(record.get('orderId', ''))
        seller = _find_user(users, record.get('sellerId')) or {}
        pickup = seller.get('address', '')
        drop = record.get('address', '')
        item = _make_order(
            record, 'secondhand', order_id, pickup, drop,
            _parse_time(record.get('createTime')),
            buyer_id=record.get('buyerId', ''),
            merchant_id=record.get('sellerId', ''),
            merchant_name=record.get('sellerName', ''),
        )
        if item:
            orders.append(item)
    return orders


def load_ongoing_orders():
    users = _load_json(USERS_FILE, [])
    result = []
    for record in _load_json(MENUS_FILE, []):
        if not record.get('riderId'):
            continue
        if str(record.get('deliveryStatus') or '') in ('delivered', 'cancelled', 'failed'):
            continue
        if str(record.get('status') or '') in (
                orderstatus.STATUS_DONE, orderstatus.STATUS_CANCELLED,
                orderstatus.STATUS_REJECTED, orderstatus.STATUS_FAILED):
            continue
        order_id = str(record.get('orderid', ''))
        buyer = _find_user(users, record.get('id')) or {}
        item = _make_order(
            record, 'menu', order_id,
            _shop_address(record.get('merchantid'), record.get('merchantname', '')),
            record.get('address') or buyer.get('address', ''),
            _time_from_orderid(order_id),
            buyer_id=record.get('id', ''),
            merchant_id=record.get('merchantid', ''),
            merchant_name=record.get('merchantname', ''),
        )
        if item:
            item['riderId'] = str(record.get('riderId'))
            result.append(item)

    for record in _load_json(SECONDHAND_ORDERS_FILE, []):
        if not record.get('riderId'):
            continue
        if record.get('deliveryStatus') in ('delivered',):
            continue
        if record.get('status') == 'cancelled':
            continue
        order_id = str(record.get('orderId', ''))
        seller = _find_user(users, record.get('sellerId')) or {}
        item = _make_order(
            record, 'secondhand', order_id,
            seller.get('address', ''),
            record.get('address', ''),
            _parse_time(record.get('createTime')),
            buyer_id=record.get('buyerId', ''),
            merchant_id=record.get('sellerId', ''),
            merchant_name=record.get('sellerName', ''),
        )
        if item:
            item['riderId'] = str(record.get('riderId'))
            result.append(item)
    return result


def load_riders():
    riders = DeliveryData.sync_riders()
    result = []
    for rider in riders:
        area = rider.get('area') or ''
        center = mapprocess.AREA_CENTERS.get(area) or (114.3535, 30.5340)
        resting = DeliveryData.in_rest_window()
        result.append({
            'id': str(rider.get('id', '')),
            'name': rider.get('deliveryname') or '配送员',
            'vehicle': rider.get('vehicle') or '电动车',
            'area': area,
            'online': bool(rider.get('online')) and not resting,
            'status': '休息中' if resting else (rider.get('status') or '空闲'),
            'maxOrders': DeliveryData.normalize_max_orders(rider.get('maxOrders')),
            'rating': float(rider.get('rating', 5.0) or 0),
            'onTimeRate': float(rider.get('onTimeRate', 100.0) or 0),
            'position': center,
            'dispatchWeight': DeliveryData.dispatch_weight_factor(rider),
            'activePenalties': len(DeliveryData.active_penalties(rider)),
        })
    return result


# ============ 路径基础能力 ============
def _pickup_node(order):
    return {
        'type': 'pickup', 'orderId': order['id'], 'order': order,
        'lon': order['pickup'][0], 'lat': order['pickup'][1],
    }


def _drop_node(order):
    return {
        'type': 'dropoff', 'orderId': order['id'], 'order': order,
        'lon': order['drop'][0], 'lat': order['drop'][1],
    }


def _travel_minutes(a, b, vehicle):
    distance = mapprocess.route_distance_meters(a[0], a[1], b[0], b[1])
    mode = 'walk' if vehicle == '步行' else 'ride'
    minutes, _, _ = delivery_algorithm.distance_minutes(distance, mode)
    return minutes, distance


def _route_valid(route, max_orders):
    picked = set()
    delivered = set()
    order_ids = set()
    for node in route:
        oid = node['orderId']
        order_ids.add(oid)
        if len(order_ids) > max_orders:
            return False
        if node['type'] == 'pickup':
            if oid in picked or oid in delivered:
                return False
            picked.add(oid)
        else:
            if oid not in picked or oid in delivered:
                return False
            delivered.add(oid)
    return picked == delivered


def is_peak_time(dt=None):
    dt = dt or _now()
    current = dt.time()
    return any(start <= current < end for start, end in PEAK_WINDOWS)


def peak_extra_minutes(order_count):
    """高峰时段基础加时：每单 +30 分钟。"""
    count = max(0, int(order_count or 0))
    return count * PEAK_ORDER_EXTRA_MINUTES


def simulate_route(route, start_position, vehicle, now=None, weather=None, max_orders=5):
    """模拟一条取送路线，返回距离、耗时、预计送达与超时情况。"""
    if not _route_valid(route, max_orders):
        return None
    start = start_position or (114.3535, 30.5340)
    current = start
    time = now or _now()
    weather = weather if isinstance(weather, dict) else delivery_algorithm.get_effective_weather()
    total_distance = 0.0
    late_minutes = 0.0
    details = []
    for node in route:
        travel, distance = _travel_minutes(current, (node['lon'], node['lat']), vehicle)
        total_distance += distance
        service = PICKUP_SERVICE_MINUTES if node['type'] == 'pickup' else DROP_SERVICE_MINUTES
        time += timedelta(minutes=travel + service)
        late = 0.0
        deadline = None
        if node['type'] == 'dropoff':
            try:
                time += timedelta(minutes=float(weather.get('extraMinutes', 0) or 0))
            except (TypeError, ValueError):
                pass
            deadline = _parse_time(node['order'].get('deadline'))
            if deadline:
                late = max(0.0, (time - deadline).total_seconds() / 60.0)
        details.append({
            'type': node['type'],
            'orderId': node['order']['orderId'],
            'eta': _fmt(time),
            'lateMinutes': round(late, 1),
            'deadline': _fmt(deadline) if deadline else '',
        })
        current = (node['lon'], node['lat'])

    order_count = len(route_orders(route))
    peak_extra = peak_extra_minutes(order_count) if is_peak_time(now) else 0
    # 同目的地规则已取消
    merge_reduction = 0
    adjustment = peak_extra - merge_reduction
    if adjustment:
        for detail in details:
            eta = _parse_time(detail.get('eta'))
            if eta:
                eta += timedelta(minutes=adjustment)
                detail['eta'] = _fmt(eta)
                deadline = _parse_time(detail.get('deadline'))
                if deadline:
                    detail['lateMinutes'] = round(
                        max(0.0, (eta - deadline).total_seconds() / 60.0), 1
                    )
        time += timedelta(minutes=adjustment)

    late_minutes = sum(float(d.get('lateMinutes', 0) or 0)
                       for d in details if d.get('type') == 'dropoff')
    return {
        'distanceMeters': round(total_distance, 1),
        'finishAt': _fmt(time),
        'lateMinutes': round(late_minutes, 1),
        'details': details,
        'orderCount': order_count,
        'peak': bool(is_peak_time(now)),
        'peakExtraMinutes': peak_extra,
        'sameDestinationReduction': merge_reduction,
        'adjustmentMinutes': adjustment,
    }


def _greedy_route(orders, start_position, vehicle):
    """先取后送约束下的贪心最近邻初始路线。"""
    unpicked = list(orders)
    picked = {}
    route = []
    current = start_position
    while unpicked or picked:
        candidates = []
        for order in unpicked:
            pickup = order['pickup']
            distance = mapprocess.route_distance_meters(current[0], current[1], pickup[0], pickup[1])
            candidates.append((distance, order, 'pickup'))
        for order in picked.values():
            drop = order['drop']
            distance = mapprocess.route_distance_meters(current[0], current[1], drop[0], drop[1])
            candidates.append((distance, order, 'dropoff'))
        if not candidates:
            break
        distance, order, kind = min(candidates, key=lambda x: x[0])
        if kind == 'pickup':
            node = _pickup_node(order)
            picked[order['id']] = order
            unpicked = [o for o in unpicked if o['id'] != order['id']]
        else:
            node = _drop_node(order)
            picked.pop(order['id'], None)
        route.append(node)
        current = (node['lon'], node['lat'])
    return route


def route_orders(route):
    return list({node['order']['id']: node['order'] for node in route}.values())


# ============ 评分与插入 ============
def adaptive_weights(at=None, supply_demand_ratio=0.5):
    """按准确的午/晚高峰窗口切换权重，而不是整天按小时放大。"""
    if isinstance(at, datetime):
        moment = at
    else:
        moment = _now()
        if at is not None:
            moment = moment.replace(hour=int(at), minute=0, second=0, microsecond=0)
    if is_peak_time(moment) or supply_demand_ratio > 0.8:
        return dict(PEAK_WEIGHTS)
    if supply_demand_ratio < 0.3:
        return dict(OFFPEAK_WEIGHTS)
    return dict(DEFAULT_WEIGHTS)


def _route_center(route):
    if not route:
        return None
    return (
        sum(n['lon'] for n in route) / len(route),
        sum(n['lat'] for n in route) / len(route),
    )


def _match_score(order, route):
    if not route:
        return 0.5
    center = _route_center(route)
    pickup_distance = mapprocess.route_distance_meters(
        order['pickup'][0], order['pickup'][1], center[0], center[1]
    )
    drop_distance = mapprocess.route_distance_meters(
        order['drop'][0], order['drop'][1], center[0], center[1]
    )
    average = (pickup_distance + drop_distance) / 2.0
    return max(0.0, 1.0 - min(average, 1500.0) / 1500.0)


def _quality_score(rider):
    ontime = max(0.0, min(100.0, float(rider.get('onTimeRate', 100.0)))) / 100.0
    rating = max(0.0, min(5.0, float(rider.get('rating', 5.0)))) / 5.0
    base = (ontime + rating) / 2.0
    try:
        weight = float(rider.get('dispatchWeight', 1.0) or 1.0)
    except (TypeError, ValueError):
        weight = 1.0
    return base * max(0.0, min(1.0, weight))


def _insert_candidates(route, order, max_orders):
    """生成所有合法的取货/送达插入位置。"""
    if len(route_orders(route)) >= max_orders:
        return []
    candidates = []
    pickup = _pickup_node(order)
    drop = _drop_node(order)
    length = len(route)
    for pickup_index in range(length + 1):
        for drop_index in range(pickup_index + 1, length + 2):
            candidate = list(route)
            candidate.insert(pickup_index, pickup)
            candidate.insert(drop_index, drop)
            if _route_valid(candidate, max_orders):
                candidates.append(candidate)
    return candidates


def score_insertion(rider, route, order, weights=None, now=None, weather=None):
    # 单批次上限同时受配送员 maxOrders 与时段批次上限约束
    max_orders = int(rider.get('maxOrders', 5) or 5)
    limit = PEAK_MAX_BATCH_ORDERS if is_peak_time(now) else MAX_BATCH_ORDERS
    max_orders = min(max_orders, limit)
    current = simulate_route(route, rider.get('position'), rider.get('vehicle', '电动车'),
                             now=now, weather=weather, max_orders=max_orders)
    if current is None:
        return None
    best = None
    for candidate in _insert_candidates(route, order, max_orders):
        result = simulate_route(candidate, rider.get('position'), rider.get('vehicle', '电动车'),
                                now=now, weather=weather, max_orders=max_orders)
        if result is None:
            continue
        detour = max(0.0, result['distanceMeters'] - current['distanceMeters'])
        time_score = max(0.0, 1.0 - min(result['lateMinutes'], MAX_LATENESS_MINUTES) / MAX_LATENESS_MINUTES)
        distance_score = max(0.0, 1.0 - min(detour, 2000.0) / 2000.0)
        match_score = _match_score(order, route)
        load_score = max(0.0, 1.0 - len(route_orders(route)) / max(1, max_orders))
        quality_score = _quality_score(rider)
        w = weights or DEFAULT_WEIGHTS
        score = (
            w.get('time', 0.35) * time_score
            + w.get('distance', 0.25) * distance_score
            + w.get('match', 0.15) * match_score
            + w.get('load', 0.15) * load_score
            + w.get('quality', 0.10) * quality_score
        )
        candidate_data = {
            'route': candidate,
            'score': round(score, 4),
            'detourMeters': round(detour, 1),
            'lateMinutes': result['lateMinutes'],
            'finishAt': result['finishAt'],
            'distanceMeters': result['distanceMeters'],
        }
        if best is None or candidate_data['score'] > best['score']:
            best = candidate_data
    return best


def find_best_insertion(order, riders, routes, weights=None, now=None, weather=None):
    weights = weights or adaptive_weights()
    best = None
    for rider in riders:
        if not rider.get('online'):
            continue
        if str(rider.get('id')) in (str(order.get('buyerId') or ''),
                                     str(order.get('merchantId') or '')):
            continue
        route = routes.get(rider['id']) or []
        candidate = score_insertion(rider, route, order, weights, now, weather)
        if candidate is None:
            continue
        candidate['riderId'] = rider['id']
        candidate['riderName'] = rider.get('name', '')
        if best is None or candidate['score'] > best['score']:
            best = candidate
    return best


def insert_with_local_reschedule(order, riders, routes, weights=None, now=None, weather=None):
    """先尝试直接插入；失败时对附近配送员做局部禁忌搜索重排后再插入。"""
    weights = weights or adaptive_weights()
    now = now or _now()
    weather = weather if isinstance(weather, dict) else delivery_algorithm.get_effective_weather()
    best = find_best_insertion(order, riders, routes, weights, now, weather)
    if best is not None:
        return best

    for rider in riders:
        if not rider.get('online'):
            continue
        position = rider.get('position') or (114.3535, 30.5340)
        near = mapprocess.route_distance_meters(
            position[0], position[1], order['pickup'][0], order['pickup'][1]
        )
        if near > 2500:
            continue
        route = routes.get(rider['id']) or []
        optimized, _ = tabu_search(route, rider, now=now, weather=weather,
                                   max_iter=60, no_improve_limit=20)
        candidate = score_insertion(rider, optimized, order, weights, now, weather)
        if candidate is None:
            continue
        candidate['riderId'] = rider['id']
        candidate['riderName'] = rider.get('name', '')
        candidate['locallyRescheduled'] = True
        if best is None or candidate['score'] > best['score']:
            best = candidate
    return best


def cluster_orders(orders, radius_meters=CLUSTER_RADIUS_METERS, max_batch=MAX_BATCH_ORDERS):
    """按取餐点/送达点距离做简单空间聚类。"""
    clusters = []
    for order in orders:
        best_cluster = None
        best_distance = None
        for cluster in clusters:
            if len(cluster) >= max_batch:
                continue
            anchor = cluster[0]
            pickup_distance = mapprocess.route_distance_meters(
                order['pickup'][0], order['pickup'][1],
                anchor['pickup'][0], anchor['pickup'][1]
            )
            drop_distance = mapprocess.route_distance_meters(
                order['drop'][0], order['drop'][1],
                anchor['drop'][0], anchor['drop'][1]
            )
            distance = min(pickup_distance, drop_distance)
            if best_distance is None or distance < best_distance:
                best_distance = distance
                best_cluster = cluster
        if best_cluster is not None and best_distance is not None and best_distance <= radius_meters:
            best_cluster.append(order)
        else:
            clusters.append([order])
    return clusters


# ============ 禁忌搜索 ============
def _route_cost(route, start_position, vehicle, now, weather, max_orders):
    result = simulate_route(route, start_position, vehicle, now, weather, max_orders)
    if result is None:
        return float('inf'), None
    # 时间优先，距离次之，超时重罚
    cost = result['distanceMeters'] / 100.0 + result['lateMinutes'] * 20.0
    return cost, result


def _tabu_signature(route):
    return tuple((n['type'], n['orderId']) for n in route)


def tabu_search(route, rider, now=None, weather=None, max_iter=120, no_improve_limit=40):
    """对一条取送路线做禁忌搜索，邻域：交换、插入、2-opt。"""
    if not route:
        return route, None
    now = now or _now()
    weather = weather if isinstance(weather, dict) else delivery_algorithm.get_effective_weather()
    max_orders = int(rider.get('maxOrders', 5) or 5)
    current = list(route)
    current_cost, current_result = _route_cost(
        current, rider.get('position'), rider.get('vehicle', '电动车'), now, weather, max_orders
    )
    best = list(current)
    best_cost = current_cost
    best_result = current_result
    tabu = {}
    non_improve = 0
    rng = random.Random(42)

    for iteration in range(max_iter):
        candidates = []
        n = len(current)
        moves = []
        if n >= 2:
            for _ in range(24):
                i = rng.randrange(n)
                j = rng.randrange(n)
                if i == j:
                    continue
                # 交换
                candidate = list(current)
                candidate[i], candidate[j] = candidate[j], candidate[i]
                if _route_valid(candidate, max_orders):
                    moves.append(('swap', i, j, candidate))
                # 插入
                candidate = list(current)
                node = candidate.pop(i)
                candidate.insert(j, node)
                if _route_valid(candidate, max_orders):
                    moves.append(('insert', i, j, candidate))
                # 2-opt
                if i < j:
                    candidate = list(current)
                    candidate[i:j + 1] = reversed(candidate[i:j + 1])
                    if _route_valid(candidate, max_orders):
                        moves.append(('2opt', i, j, candidate))
        elif n == 1:
            moves.append(('keep', 0, 0, list(current)))

        for move_type, i, j, candidate in moves:
            cost, result = _route_cost(
                candidate, rider.get('position'), rider.get('vehicle', '电动车'), now, weather, max_orders
            )
            candidates.append((cost, move_type, i, j, candidate, result))

        if not candidates:
            break
        candidates.sort(key=lambda x: x[0])
        chosen = None
        for cost, move_type, i, j, candidate, result in candidates:
            key = (move_type, i, j)
            if key in tabu and cost >= best_cost:
                continue
            chosen = (cost, move_type, i, j, candidate, result)
            break
        if chosen is None:
            chosen = candidates[0]

        cost, move_type, i, j, candidate, result = chosen
        current = candidate
        current_cost = cost
        current_result = result
        tabu[(move_type, i, j)] = iteration + rng.randint(3, 6)
        tabu = {k: v for k, v in tabu.items() if v >= iteration}

        if cost < best_cost:
            best = list(candidate)
            best_cost = cost
            best_result = result
            non_improve = 0
        else:
            non_improve += 1
        if non_improve >= no_improve_limit:
            break

    return best, best_result


# ============ 调度计划 ============
def build_rider_routes(riders=None, now=None, optimize=True):
    riders = riders or load_riders()
    ongoing = load_ongoing_orders()
    routes = {}
    for rider in riders:
        orders = [o for o in ongoing if str(o.get('riderId')) == rider['id']]
        route = _greedy_route(orders, rider.get('position'), rider.get('vehicle', '电动车'))
        if optimize and route:
            route, _ = tabu_search(route, rider, now=now)
        routes[rider['id']] = route
    return routes


def plan_dispatch(now=None, optimize=True):
    """生成当前待派订单的多单合并调度建议。"""
    now = now or _now()
    riders = load_riders()
    routes = build_rider_routes(riders, now=now, optimize=optimize)
    pending = load_pending_orders()
    pending.sort(key=lambda o: o.get('deadline') or '')
    weights = adaptive_weights(now)
    weather = delivery_algorithm.get_effective_weather()
    assignments = []
    unassigned = []

    for order in pending:
        best = insert_with_local_reschedule(order, riders, routes, weights, now, weather)
        if best is None:
            unassigned.append(order['orderId'])
            continue
        routes[best['riderId']] = best['route']
        assignments.append({
            'orderId': order['orderId'],
            'source': order['source'],
            'riderId': best['riderId'],
            'riderName': best['riderName'],
            'score': best['score'],
            'detourMeters': best['detourMeters'],
            'lateMinutes': best['lateMinutes'],
            'locallyRescheduled': bool(best.get('locallyRescheduled')),
            'pickupAddress': order['pickupAddress'],
            'dropAddress': order['dropAddress'],
        })

    route_payload = {}
    for rider in riders:
        route = routes.get(rider['id']) or []
        result = simulate_route(route, rider.get('position'), rider.get('vehicle', '电动车'),
                                now=now, weather=weather,
                                max_orders=int(rider.get('maxOrders', 5) or 5))
        route_payload[rider['id']] = {
            'riderId': rider['id'],
            'riderName': rider.get('name', ''),
            'orders': [o.get('orderId') for o in route_orders(route)],
            'stopCount': len(route),
            'distanceMeters': result['distanceMeters'] if result else 0,
            'finishAt': result['finishAt'] if result else '',
            'lateMinutes': result['lateMinutes'] if result else 0,
            'peak': bool(result.get('peak')) if result else False,
            'peakExtraMinutes': result.get('peakExtraMinutes', 0) if result else 0,
            'sameDestinationReduction': result.get('sameDestinationReduction', 0) if result else 0,
            'stops': [
                {
                    'type': node['type'],
                    'orderId': node['order']['orderId'],
                    'name': node['order'].get('merchantName') if node['type'] == 'pickup'
                    else node['order'].get('dropAddress'),
                }
                for node in route
            ],
        }

    return {
        'generatedAt': _fmt(now),
        'peak': is_peak_time(now),
        'peakWindows': ['11:35-12:40', '17:00-18:00'],
        'peakAdaptation': {
            'enabled': True,
            'windows': ['11:35-12:40', '17:00-18:00'],
            'weights': weights,
            'pendingPeakExtraMinutes': peak_extra_minutes(len(pending)),
            'batchLimits': {
                'normal': MAX_BATCH_ORDERS,
                'peak': PEAK_MAX_BATCH_ORDERS,
            },
        },
        'weights': weights,
        'assignments': assignments,
        'unassigned': unassigned,
        'routes': route_payload,
        'clusters': [
            [o['orderId'] for o in cluster]
            for cluster in cluster_orders(pending)
        ],
    }


@dispatch_bp.route('/api/dispatch/plan', methods=['GET'])
@dispatch_bp.route('/api/delivery/dispatch/plan', methods=['GET'])
def dispatch_plan_api():
    if not session.get('id'):
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    optimize = request.args.get('optimize', '1') not in ('0', 'false', 'False')
    return jsonify({'code': 200, 'data': plan_dispatch(optimize=optimize)})


@dispatch_bp.route('/api/dispatch/suggest', methods=['GET'])
@dispatch_bp.route('/api/delivery/dispatch/suggest', methods=['GET'])
def dispatch_suggest_api():
    if not session.get('id'):
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    order_id = str(request.args.get('orderId') or '')
    if not order_id:
        return jsonify({'code': 400, 'msg': '缺少订单号'}), 400
    pending = load_pending_orders()
    order = next((o for o in pending if str(o['orderId']) == order_id), None)
    if order is None:
        return jsonify({'code': 404, 'msg': '待派订单不存在'}), 404

    now = _now()
    riders = load_riders()
    routes = build_rider_routes(riders, now=now, optimize=True)
    weights = adaptive_weights(now)
    weather = delivery_algorithm.get_effective_weather()
    candidates = []
    for rider in riders:
        if not rider.get('online'):
            continue
        if str(rider.get('id')) in (str(order.get('buyerId') or ''),
                                     str(order.get('merchantId') or '')):
            continue
        candidate = score_insertion(
            rider, routes.get(rider['id']) or [], order, weights, now, weather
        )
        if candidate is not None:
            candidate['riderId'] = rider['id']
            candidate['riderName'] = rider.get('name', '')
            candidates.append(candidate)
    candidates.sort(key=lambda c: c['score'], reverse=True)
    best = candidates[0] if candidates else None
    return jsonify({
        'code': 200,
        'orderId': order_id,
        'weights': weights,
        'best': {
            'riderId': best['riderId'],
            'riderName': best['riderName'],
            'score': best['score'],
            'detourMeters': best['detourMeters'],
            'lateMinutes': best['lateMinutes'],
        } if best else None,
        'candidates': [
            {k: c.get(k) for k in ('riderId', 'riderName', 'score', 'detourMeters', 'lateMinutes')}
            for c in candidates
        ],
    })
