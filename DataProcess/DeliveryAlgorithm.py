"""配送算法模块

实现武汉大学校园配送的时长估算、跨学部限制、
天气加时、步行/骑车分开计算与配送员最大接单量。天气抓取、判定与
管理员确认统一在 DataProcess/weather.py。

基础配送时间按实际/调度路程计算：
- 基础 12 分钟（步行 / 骑行相同）；
- 200 米以上每增加 200 米，骑行 +1 分钟、步行 +3 分钟；
- 步行最远 1 公里，取消学部限制；
- 骑行跨学部距离按 1.6 公里计算；
- 同一学部骑行超过 1.6 公里加时 5 分钟；
- 同一目的地多单的加时只加一次，取中位数向上取整。

地图基准：
- data/WHUmap.pdf 仅保留校园边界线作用：文理学部与工学部之间的
  不同风格黑色分界线、信息学部的黑色边界线均作为边界；
- 珞珈创意园、赛博数码广场、南极电脑广场、珞珈电脑城不属于武汉大学
  校园地图区域；
- 真正地图以 whu-campus-map/data 下的 POI / 建筑 / 路网数据为准；
- 地图中的“校园x路”按实际名称统一记为“松园x路”；
- 扩展地图：data/KouQiangYiXueYuan.png（口腔医学院）、
  data/HongBo.png（弘博，按文理学部）、data/SanHuan.png（三环，按文理学部）。

费用：
- 配送费由商家收入承担，从商家入账中扣除，送达后转给配送员；
- 跨学部配送费向学生收取，送达后转给配送员；
- 天气补贴按自动判定的体感温度 / 大风和管理员确认的雨天 / 冻雨计算。
"""
import json
import math
import re

from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, jsonify, request, session, render_template, redirect, url_for

from DataProcess import DeliveryData
from DataProcess import mapprocess
from DataProcess import weather as weather_center

# 地图相关能力统一由 mapprocess 提供（兼容旧调用）
normalize_address = mapprocess.normalize_address
detect_area = mapprocess.detect_area
detect_subarea = mapprocess.detect_subarea
is_excluded_map_address = mapprocess.is_excluded_map_address
validate_campus_address = mapprocess.validate_campus_address
map_place_info = mapprocess.map_place_info
find_map_place = mapprocess.find_map_place
load_campus_map_places = mapprocess.load_campus_map_places
CAMPUS_AREAS = mapprocess.CAMPUS_AREAS
SUBAREA_EXTRA_MINUTES = mapprocess.SUBAREA_EXTRA_MINUTES
SUBAREA_WALKING_BLOCKED = mapprocess.SUBAREA_WALKING_BLOCKED

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
USERS_FILE = DATA_DIR / 'users.json'
APPEAL_CONFIG_FILE = DATA_DIR / 'appeal_config.json'
WEATHER_FILE = DATA_DIR / 'DeliveryWeather.json'
delivery_algorithm_bp = Blueprint('delivery_algorithm', __name__)

# ============ 校园区域 ============
# 跨学部基础加时（分钟），双向生效
CROSS_AREA_PAIRS = [
    ('医学部', '工学部', 10),
    ('医学部', '文理学部', 15),
    ('医学部', '信息学部', 20),
    ('医学部', '口腔医学院', 45),
    ('工学部', '文理学部', 10),
    ('工学部', '信息学部', 15),
    ('工学部', '口腔医学院', 30),
    ('文理学部', '信息学部', 15),
    ('文理学部', '口腔医学院', 25),
    ('信息学部', '口腔医学院', 15),
]
CROSS_AREA_MINUTES = {}
for _a, _b, _minutes in CROSS_AREA_PAIRS:
    CROSS_AREA_MINUTES[(_a, _b)] = _minutes
    CROSS_AREA_MINUTES[(_b, _a)] = _minutes

# 跨学部配送费（向学生收取，双向生效）
CROSS_AREA_FEE_PAIRS = [
    ('医学部', '工学部', 4.0),
    ('医学部', '文理学部', 5.5),
    ('医学部', '信息学部', 7.0),
    ('医学部', '口腔医学院', 10.0),
    ('工学部', '文理学部', 2.5),
    ('工学部', '信息学部', 4.0),
    ('工学部', '口腔医学院', 7.0),
    ('文理学部', '信息学部', 3.0),
    ('文理学部', '口腔医学院', 5.0),
    ('信息学部', '口腔医学院', 2.5),
]
CROSS_AREA_FEES = {}
for _a, _b, _fee in CROSS_AREA_FEE_PAIRS:
    CROSS_AREA_FEES[(_a, _b)] = _fee
    CROSS_AREA_FEES[(_b, _a)] = _fee

# 扩展地图区域：弘博、三环按文理学部处理
# 基础配送算法：按实际/调度路程计算
# 基础配送时间为 12 分钟；之后按原有规则每 200 米递增
WALK_INITIAL_MINUTES = 12
RIDE_INITIAL_MINUTES = 12
# 200 米以上每增加 200 米：骑行 +1 分钟，步行 +3 分钟
DISTANCE_STEP_METERS = 200
WALK_STEP_MINUTES = 3
RIDE_STEP_MINUTES = 1
# 距离加时上限：步行 1km，骑行跨学部 1.6km；同部门骑行超过 1.6km 加时 5 分钟
WALK_MAX_METERS = 1000
RIDE_CROSS_AREA_METERS = 1600
DISTANCE_CAP_METERS = RIDE_CROSS_AREA_METERS
SAME_AREA_OVERSIZE_MINUTES = 5
ORDER_RESERVE_MINUTES = 0
# 已取消同目的地合并规则
MAX_ORDERS_MIN = 1
MAX_ORDERS_MAX = 10
DEFAULT_MAX_ORDERS = 5

# ============ 天气 ============
# 全部天气常量与判定逻辑集中在 DataProcess/weather.py，此处仅保留兼容别名。
WEATHER_URL = 'https://api.open-meteo.com/v1/forecast'
REQUIRED_ADMIN_CONFIRMATIONS = weather_center.REQUIRED_ADMIN_CONFIRMATIONS
WEATHER_REFRESH_MINUTES = weather_center.WEATHER_REFRESH_MINUTES
HEAT_THRESHOLDS = weather_center.HEAT_THRESHOLDS
RAIN_EXTRA_MINUTES = weather_center.RAIN_EXTRA_MINUTES
RAIN_SUBSIDY = weather_center.RAIN_SUBSIDY
RAIN_COOLDOWN_MINUTES = weather_center.RAIN_COOLDOWN_MINUTES
WALK_BLOCK_RAIN = weather_center.WALK_BLOCK_RAIN
RAIN_LEVEL_ORDER = weather_center.RAIN_LEVEL_ORDER
WMO_TEXT = weather_center.WMO_TEXT


class DeliveryAlgorithmError(ValueError):
    """配送算法中的业务错误。"""


class WeatherError(RuntimeError):
    """天气抓取失败。"""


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


def _load_json(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def _save_json(path, data):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def travel_mode(vehicle):
    """配送方式归为步行 / 骑车两类。"""
    text = str(vehicle or '').strip()
    if text == '步行':
        return 'walk'
    return 'ride'


def distance_minutes(distance_meters, mode):
    """按实际/调度路程计算基础配送时间。

    规则：
    - 基础 12 分钟；
    - 200 米以上每 200 米：步行 +3 分钟，骑行 +1 分钟；
    - 步行最远 1 公里，骑行跨学部按 1.6 公里封顶；
    - 不足 200 米按 200 米计。
    """
    try:
        distance = float(distance_meters or 0)
    except (TypeError, ValueError):
        distance = 0.0
    cap = WALK_MAX_METERS if mode == 'walk' else RIDE_CROSS_AREA_METERS
    capped = min(max(distance, 0.0), float(cap))
    units = max(1, int(math.ceil(capped / DISTANCE_STEP_METERS)))
    if mode == 'walk':
        minutes = WALK_INITIAL_MINUTES + (units - 1) * WALK_STEP_MINUTES
    else:
        minutes = RIDE_INITIAL_MINUTES + (units - 1) * RIDE_STEP_MINUTES
    return minutes, units, capped


def cross_area_minutes(origin_area, dest_area):
    if not origin_area or not dest_area or origin_area == dest_area:
        return 0
    return CROSS_AREA_MINUTES.get((origin_area, dest_area), 0)


def is_cross_area(origin_area, dest_area):
    return bool(origin_area and dest_area and origin_area != dest_area)


def cross_area_fee(origin_area, dest_area):
    """跨学部配送费（向学生收取）。"""
    if not is_cross_area(origin_area, dest_area):
        return 0.0
    return float(CROSS_AREA_FEES.get((origin_area, dest_area), 0.0))


def weather_subsidy(weather=None):
    """按当前生效天气计算向学生收取、转给配送员的天气补贴。"""
    weather = weather if isinstance(weather, dict) else get_effective_weather()
    return weather_center.weather_subsidy(weather)


def order_fees(order, weather=None):
    """返回单笔订单的跨学部配送费与天气补贴明细。"""
    origin, dest = _order_areas(order)
    weather = weather if isinstance(weather, dict) else get_effective_weather()
    cross = round(cross_area_fee(origin, dest), 2)
    subsidy = weather_subsidy(weather)
    return {
        'originArea': origin,
        'destArea': dest,
        'crossArea': is_cross_area(origin, dest),
        'crossAreaFee': cross,
        'weatherSubsidy': subsidy,
        'extraFee': round(cross + subsidy, 2),
        'heatLevel': weather.get('heatLevel', ''),
        'rainLevel': weather.get('rainLevel', ''),
        'windLevel': weather.get('windLevel', 0),
        'freezingRain': bool(weather.get('freezingRain')),
        'blockOrders': bool(weather.get('blockOrders')),
        'blockWalking': bool(weather.get('blockWalking')),
    }


# ============ 订单时长估算 ============
def _order_areas(order):
    origin = detect_area(
        order.get('shopAddr') or order.get('merchantAddress')
        or order.get('sellerAddress') or '',
    )
    dest = detect_area(order.get('address') or order.get('deliveryAddress') or '')
    return origin, dest


def _rider_vehicle(rider):
    if isinstance(rider, dict):
        return rider.get('vehicle') or '电动车'
    return '电动车'


def _max_orders(rider):
    try:
        value = int((rider or {}).get('maxOrders', DEFAULT_MAX_ORDERS))
    except (TypeError, ValueError):
        value = DEFAULT_MAX_ORDERS
    return max(MAX_ORDERS_MIN, min(MAX_ORDERS_MAX, value))


def _destination_key(order):
    return normalize_address(
        order.get('address') or order.get('deliveryAddress') or ''
    ) or str(order.get('orderId') or order.get('key') or '')


def _order_subareas(order):
    names = set()
    for key in ('shopAddr', 'merchantAddress', 'sellerAddress',
                'address', 'deliveryAddress'):
        name = detect_subarea(order.get(key) or '')
        if name:
            names.add(name)
    return sorted(names)


def _order_minutes_detail(order, rider, strict=False):
    mode = travel_mode(_rider_vehicle(rider))
    origin, dest = _order_areas(order)
    origin_text = order.get('shopAddr') or order.get('merchantAddress') \
        or order.get('sellerAddress') or ''
    dest_text = order.get('address') or order.get('deliveryAddress') or ''
    out_of_map = (is_excluded_map_address(origin_text)
                  or is_excluded_map_address(dest_text))
    if out_of_map and strict:
        raise DeliveryAlgorithmError('该地址不在武汉大学校园地图范围内，暂不配送')

    cross = cross_area_minutes(origin, dest)
    cross_flag = is_cross_area(origin, dest)
    subareas = _order_subareas(order)
    subarea_extra = sum(SUBAREA_EXTRA_MINUTES.get(name, 0) for name in subareas)
    distance = mapprocess.route_distance_between_addresses(origin_text, dest_text) or 0.0
    distance_time, distance_units, capped_distance = distance_minutes(distance, mode)

    # 步行：最远 1 公里，取消学部限制；弘博 / 三环等特殊区域仍限制步行
    walking_too_far = mode == 'walk' and distance > WALK_MAX_METERS
    walking_subarea = mode == 'walk' and bool(
        set(subareas) & SUBAREA_WALKING_BLOCKED
    )
    walking_restricted = walking_too_far or walking_subarea
    if walking_restricted and strict:
        if walking_too_far:
            raise DeliveryAlgorithmError('步行配送距离不能超过 1 公里，请更换为骑车或电动车')
        raise DeliveryAlgorithmError(
            '弘博、三环区域不能使用步行配送，请更换为骑车或电动车'
        )

    same_area_oversize = 0
    # 特殊情况：同部门骑行配送距离超过 1.6 公里，加时 5 分钟
    if mode != 'walk' and not cross_flag and distance > RIDE_CROSS_AREA_METERS:
        same_area_oversize = SAME_AREA_OVERSIZE_MINUTES

    # 骑行跨学部：1.6 公里以上按跨学部时间作为下限
    if mode != 'walk' and cross_flag and distance > RIDE_CROSS_AREA_METERS:
        minutes = max(distance_time, cross) + subarea_extra + same_area_oversize
    else:
        minutes = distance_time + subarea_extra + same_area_oversize

    restriction = ''
    if walking_too_far:
        restriction = '步行配送距离不能超过 1 公里'
    elif walking_subarea:
        restriction = '弘博、三环区域不能使用步行配送'
    return {
        'mode': mode,
        'modeText': '步行' if mode == 'walk' else '骑车',
        'originArea': origin,
        'destArea': dest,
        'distanceMeters': round(float(distance), 1),
        'distanceCappedMeters': round(float(capped_distance), 1),
        'distanceUnits': distance_units,
        'distanceMinutes': distance_time,
        'crossArea': cross_flag,
        'crossAreaMinutes': cross if (cross_flag and distance > RIDE_CROSS_AREA_METERS) else 0,
        'sameAreaOversizeMinutes': same_area_oversize,
        'subareas': subareas,
        'subareaExtraMinutes': subarea_extra,
        'baseMinutes': distance_time,
        'reserveMinutes': 0,
        'minutes': minutes,
        'walkingCrossError': False,
        'walkingRestricted': walking_restricted,
        'walkingRestriction': restriction,
        'outOfMap': out_of_map,
        'mapSource': 'whu-campus-map',
    }


def estimate_batch(orders, rider, weather=None, start_time=None, strict=False):
    """估算一批订单的配送时长。

    规则：
    - 基础配送时间为 12 分钟；
    - 200 米以上每 200 米骑行 +1 分钟、步行 +3 分钟；
    - 步行最远 1 公里，骑行跨学部按 1.6 公里；
    - 已取消同目的地合并规则，每单独立计算；
    - 高峰时段每单基础加时 30 分钟。
    """
    orders = [o for o in (orders or []) if isinstance(o, dict)]
    weather = weather if isinstance(weather, dict) else get_effective_weather()
    start = _parse_time(start_time) or _now()
    try:
        from DataProcess import Dispatch
        peak_extra_each = (Dispatch.PEAK_ORDER_EXTRA_MINUTES
                           if Dispatch.is_peak_time(start) else 0)
    except Exception:
        peak_extra_each = 0

    details = []

    for index, order in enumerate(orders):
        detail = _order_minutes_detail(order, rider, strict=strict)
        detail['order'] = order
        detail['index'] = index
        if detail.get('outOfMap'):
            detail['minutes'] = None
            detail['groupMinutes'] = None
            detail['etaMinutes'] = None
            detail['etaAt'] = ''
            detail['error'] = '该地址不在武汉大学校园地图范围内，暂不配送'
        elif detail.get('walkingRestricted'):
            detail['minutes'] = None
            detail['groupMinutes'] = None
            detail['etaMinutes'] = None
            detail['etaAt'] = ''
            detail['error'] = detail.get('walkingRestriction') or '该订单不能使用步行配送'
        details.append(detail)

    cumulative = 0.0
    weather_extra = float(weather.get('extraMinutes', 0) or 0)
    group_summaries = []

    # 已取消同目的地合并规则：每单独立计算，不再合并、减少或用中位数加时
    for detail in details:
        order = detail.get('order') or {}
        if detail.get('minutes') is None:
            detail.setdefault('error', '该订单无法配送')
            continue
        peak_extra = int(peak_extra_each)
        order_minutes = max(
            ORDER_RESERVE_MINUTES,
            float(detail.get('minutes', 0) or 0) + weather_extra + peak_extra)
        cumulative += order_minutes
        detail['groupSize'] = 1
        detail['groupMinutes'] = round(order_minutes, 1)
        detail['sameDestinationReduction'] = 0
        detail['groupExtraMinutes'] = round(weather_extra, 1)
        detail['peakExtraMinutes'] = peak_extra
        detail['weatherExtraMinutes'] = round(weather_extra, 1)
        detail['etaMinutes'] = round(cumulative, 1)
        detail['etaAt'] = _fmt(start + timedelta(minutes=cumulative))
        group_summaries.append({
            'destination': _destination_key(order),
            'count': 1,
            'groupMinutes': round(order_minutes, 1),
            'sameDestinationReduction': 0,
            'groupExtraMinutes': round(weather_extra, 1),
            'peakExtraMinutes': peak_extra,
            'weatherExtraMinutes': round(weather_extra, 1),
            'etaMinutes': round(cumulative, 1),
        })

    results = []
    for detail in details:
        order = detail.pop('order')
        result = dict(detail)
        result['orderId'] = order.get('orderId') or order.get('key') or ''
        result['destination'] = _destination_key(order)
        results.append(result)

    return {
        'startAt': _fmt(start),
        'totalMinutes': round(cumulative, 1),
        'etaAt': _fmt(start + timedelta(minutes=cumulative)),
        'orders': results,
        'groups': group_summaries,
        'weather': weather,
        'maxOrders': _max_orders(rider),
        'ridersOrders': len(orders),
    }


def annotate_available_orders(orders, rider, weather=None):
    """给待接单列表补充预计配送时间。"""
    weather = weather if isinstance(weather, dict) else get_effective_weather()
    for order in orders:
        try:
            result = estimate_batch([order], rider, weather)
            detail = result['orders'][0]
        except DeliveryAlgorithmError as exc:
            order['deliveryError'] = str(exc)
            order['etaMinutes'] = None
            order['etaAt'] = ''
            continue
        _apply_detail(order, detail, result)
    return orders


def annotate_ongoing_orders(orders, rider, weather=None, start_time=None):
    """给配送中的订单补充整批路线预计时间。"""
    weather = weather if isinstance(weather, dict) else get_effective_weather()
    if not orders:
        return orders
    start = start_time
    if not start:
        times = [_parse_time(o.get('pickupConfirmedAt') or o.get('deliveryStartAt'))
                 for o in orders]
        times = [t for t in times if t]
        start = min(times) if times else _now()
    result = estimate_batch(orders, rider, weather, start_time=start)
    by_index = result['orders']
    for order, detail in zip(orders, by_index):
        _apply_detail(order, detail, result)
    return orders


def _apply_detail(order, detail, batch):
    order['deliveryMode'] = detail.get('modeText', '')
    order['originArea'] = detail.get('originArea', '')
    order['destArea'] = detail.get('destArea', '')
    order['crossAreaMinutes'] = detail.get('crossAreaMinutes', 0)
    order['distanceMeters'] = detail.get('distanceMeters', 0)
    order['distanceCappedMeters'] = detail.get('distanceCappedMeters', 0)
    order['distanceUnits'] = detail.get('distanceUnits', 0)
    order['distanceMinutes'] = detail.get('distanceMinutes', 0)
    order['subareas'] = detail.get('subareas') or []
    order['subareaExtraMinutes'] = detail.get('subareaExtraMinutes', 0)
    order['outOfMap'] = bool(detail.get('outOfMap'))
    order['mapSource'] = detail.get('mapSource', 'whu-campus-map')
    order['reserveMinutes'] = detail.get('reserveMinutes', ORDER_RESERVE_MINUTES)
    order['weatherExtraMinutes'] = detail.get('weatherExtraMinutes', 0)
    order['groupExtraMinutes'] = detail.get('groupExtraMinutes', 0)
    order['peakExtraMinutes'] = detail.get('peakExtraMinutes', 0)
    order['sameAreaOversizeMinutes'] = detail.get('sameAreaOversizeMinutes', 0)
    order['sameDestinationReduction'] = detail.get('sameDestinationReduction', 0)
    order['groupSize'] = detail.get('groupSize', 1)
    order['groupMinutes'] = detail.get('groupMinutes')
    order['etaMinutes'] = detail.get('etaMinutes')
    order['etaAt'] = detail.get('etaAt', '')
    order['deliveryStartAt'] = batch.get('startAt', '')
    order['algorithmNote'] = _algorithm_note(detail, order)


def _algorithm_note(detail, order):
    if detail.get('error'):
        return detail['error']
    parts = []
    if detail.get('distanceMeters'):
        parts.append('路程 %s 米' % int(round(float(detail['distanceMeters']))))
    if detail.get('subareaExtraMinutes'):
        names = '、'.join(detail.get('subareas') or [])
        parts.append('%s +%s 分钟' % (names, detail.get('subareaExtraMinutes')))
    if detail.get('crossArea') and float(detail.get('distanceMeters', 0) or 0) > RIDE_CROSS_AREA_METERS:
        parts.append('跨学部骑行 +%s 分钟' % detail.get('crossAreaMinutes', 0))
    if detail.get('sameAreaOversizeMinutes'):
        parts.append('同部门超过1.6公里 +%s 分钟' % detail['sameAreaOversizeMinutes'])
    if detail.get('weatherExtraMinutes'):
        parts.append('天气 +%s 分钟' % detail['weatherExtraMinutes'])
    if detail.get('peakExtraMinutes'):
        parts.append('高峰每单 +30 分钟')
    if not parts:
        parts.append('校内 %s 分钟' % detail.get('minutes', ''))
    return '；'.join(parts)


def estimate_order(order, rider, weather=None, start_time=None, strict=False):
    result = estimate_batch([order], rider, weather, start_time=start_time,
                            strict=strict)
    return result['orders'][0], result


def check_accept_order(rider, order, ongoing_orders=None, weather=None):
    """接单前校验：最大接单量、步行跨学部、暴雨步行限制。

    返回包含新订单的整批配送计划。
    """
    ongoing = [o for o in (ongoing_orders or []) if isinstance(o, dict)]
    rider = rider or {}
    weather = weather if isinstance(weather, dict) else get_effective_weather()

    max_orders = _max_orders(rider)
    if len(ongoing) >= max_orders:
        raise DeliveryAlgorithmError(
            '已达到最大接单量（%d 单），请先完成配送' % max_orders
        )

    detail = _order_minutes_detail(order, rider, strict=True)

    if travel_mode(_rider_vehicle(rider)) == 'walk' and weather.get('blockWalking'):
        level = weather.get('rainLevel') or weather.get('condition') or '暴雨'
        raise DeliveryAlgorithmError(
            '当前为%s，步行配送员不能接单' % level
        )

    batch_orders = ongoing + [order]
    result = estimate_batch(batch_orders, rider, weather,
                            start_time=_now(), strict=True)
    new_detail = result['orders'][-1]
    return {
        'detail': new_detail,
        'batch': result,
        'crossArea': detail['crossArea'],
        'maxOrders': max_orders,
        'ongoingCount': len(ongoing),
    }


def accept_plan_fields(plan):
    """把接单计划转换成可写入订单记录的字段。"""
    detail = (plan or {}).get('detail') or {}
    batch = (plan or {}).get('batch') or {}
    return {
        'pickupConfirmedAt': batch.get('startAt', ''),
        'deliveryStartAt': batch.get('startAt', ''),
        'estimatedMinutes': detail.get('etaMinutes'),
        'estimatedArrivalAt': detail.get('etaAt', ''),
        'deliveryMode': detail.get('modeText', ''),
        'deliveryOriginArea': detail.get('originArea', ''),
        'deliveryDestArea': detail.get('destArea', ''),
        'deliveryCrossAreaMinutes': detail.get('crossAreaMinutes', 0),
        'deliveryDistanceMeters': detail.get('distanceMeters', 0),
        'deliveryDistanceMinutes': detail.get('distanceMinutes', 0),
        'deliverySubareaExtraMinutes': detail.get('subareaExtraMinutes', 0),
        'deliveryWeatherExtraMinutes': detail.get('weatherExtraMinutes', 0),
        'deliveryPeakExtraMinutes': detail.get('peakExtraMinutes', 0),
        'deliverySameDestinationReduction': detail.get('sameDestinationReduction', 0),
        'deliveryAlgorithmNote': _algorithm_note(detail, {}),
    }


# ============ 天气数据 ============
def _default_weather_state():
    return weather_center._default_state()


def load_weather_state():
    return weather_center.load_weather_state()


def save_weather_state(state):
    weather_center.save_weather_state(state)


def build_weather_proposal(observation):
    """兼容旧调用：按观测样本生成管理员可判定的天气提案。"""
    observation = observation or {}
    consensus = {
        'condition': observation.get('condition'),
        'rainLevel': observation.get('rainLevel') or '',
        'freezingRain': bool(observation.get('freezingRain')),
        'windLevel': observation.get('windLevel') or 0,
        'temperature': observation.get('temperature'),
        'apparentTemperature': observation.get('apparentTemperature'),
        'precipitation': observation.get('precipitation'),
        'observedAt': observation.get('observedAt'),
        'ratio': 1.0,
    }
    return weather_center.build_proposal(consensus)


def fetch_weather_observation():
    """抓取 3 个天气网站并返回代表样本（兼容旧调用）。"""
    samples, errors = weather_center.fetch_all_sources()
    if not samples:
        raise WeatherError('天气抓取失败：' + '；'.join(errors))
    return samples[0]


def _proposal_signature(proposal):
    return weather_center._signature(proposal or {})


def refresh_weather():
    """抓取天气并更新提案；提案变化时清空旧的管理员确认。"""
    return weather_center.refresh_weather()


def maybe_refresh_weather(max_age_minutes=WEATHER_REFRESH_MINUTES):
    """天气超过缓存时间时自动重新抓取；抓取失败时沿用旧数据。"""
    return weather_center.maybe_refresh_weather(max_age_minutes)


def get_effective_weather(now=None):
    """返回综合生效天气（自动判定 + 管理员确认的雨天/冻雨）。"""
    return weather_center.get_effective_weather(now)


def _is_admin(uid):
    # 管理员身份统一取当前 session 的 admin 角色
    return 'admin' in (session.get('roles') or [])


def confirm_weather(admin_id):
    """管理员确认天气提案；4 位不同管理员确认后生效。"""
    try:
        return weather_center.confirm_weather(admin_id)
    except RuntimeError as exc:
        raise WeatherError(str(exc))
