# -*- coding: utf-8 -*-
"""天气中心模块（所有与天气有关的内容都集中在这里）

规则概述
--------
1. 每天 00:10 起，每隔 20 分钟抓取一次天气；
2. 至少从 3 个天气网站抓取（Open-Meteo / wttr.in / MET Norway）；
3. 某一时刻某一类天气出现频率 >= 60% 时，视为当前天气；
4. 雨天、冻雨需要 4 位管理员确认后才生效；体感温度、大风、
   特大暴雨等由系统根据抓取结果自动判定，管理员不能修改；
5. 出现雨天或冻雨时，向管理员发送确认消息；
6. 管理员完成天气判定后 40 分钟内，拥有管理员身份的配送员不能接单；
7. 8 级以上大风或特大暴雨出现时，学生不可下单，配送员送完剩余订单后
   强制休息；
8. 冻雨 +10 分钟、+4 元配送费；
   大风 3~5 级 +3 分钟、+1 元；6~8 级 +5 分钟、+3 元。
"""
import json
import math
import os
import threading
import time

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, time as time_cls, timedelta
from pathlib import Path

import requests
from flask import Blueprint, jsonify, redirect, render_template, session, url_for

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
WEATHER_FILE = DATA_DIR / 'DeliveryWeather.json'
USERS_FILE = DATA_DIR / 'users.json'

weather_bp = Blueprint('weather', __name__)

WEATHER_LOCATION = '武汉市武昌区八一路（武汉大学）'
WEATHER_LATITUDE = 30.5385
WEATHER_LONGITUDE = 114.3615

REQUIRED_ADMIN_CONFIRMATIONS = 4
CRAWL_INTERVAL_MINUTES = 20
CRAWL_START_HOUR = 0
CRAWL_START_MINUTE = 10
ADMIN_COOLDOWN_MINUTES = 40
WEATHER_REFRESH_MINUTES = 20
NETWORK_DISABLED = os.environ.get('WEATHER_DISABLE_NETWORK', '0') == '1'

WEATHER_SOURCES = ('open-meteo', 'wttr.in', 'met.no')

# 体感温度加时与补贴（系统自动判定，管理员不可修改）
HEAT_THRESHOLDS = [
    (39, '大于39度', 30, 5.0),
    (37, '37～39度', 20, 3.0),
    (35, '35～37度', 10, 2.0),
]

# 降雨加时 / 补贴
RAIN_EXTRA_MINUTES = {
    '小雨': 3,
    '中雨': 5,
    '大雨': 10,
    '暴雨': 20,
    '大暴雨': 30,
    '特大暴雨': 30,
}
RAIN_SUBSIDY = {
    '小雨': 1.0,
    '中雨': 2.0,
    '大雨': 4.0,
    '暴雨': 5.0,
    '大暴雨': 7.0,
    '特大暴雨': 10.0,
}
RAIN_LEVEL_ORDER = ['小雨', '中雨', '大雨', '暴雨', '大暴雨', '特大暴雨']
WALK_BLOCK_RAIN = {'暴雨', '大暴雨', '特大暴雨'}
RAIN_COOLDOWN_MINUTES = {
    '大雨': 30,
    '暴雨': 40,
    '大暴雨': 50,
    '特大暴雨': 60,
}

# 冻雨
FREEZING_RAIN_EXTRA_MINUTES = 10
FREEZING_RAIN_SUBSIDY = 4.0

# 大风：等级 -> (加时分钟, 补贴元)
WIND_RULES = {
    3: (3, 1.0),
    4: (3, 1.0),
    5: (3, 1.0),
    6: (5, 3.0),
    7: (5, 3.0),
    8: (5, 3.0),
}
WIND_EXTREME_LEVEL = 8              # 8 级以上（不含 8 级）为极端大风
EXTREME_RAIN_LEVEL = '特大暴雨'

WMO_TEXT = {
    0: '晴', 1: '晴间多云', 2: '多云', 3: '阴',
    45: '雾', 48: '雾凇',
    51: '毛毛雨', 53: '小雨', 55: '中雨',
    56: '冻毛毛雨', 57: '冻雨',
    61: '小雨', 63: '中雨', 65: '大雨',
    66: '冻雨', 67: '强冻雨',
    71: '小雪', 73: '中雪', 75: '大雪', 77: '雪粒',
    80: '小阵雨', 81: '中阵雨', 82: '强阵雨',
    85: '小阵雪', 86: '大阵雪',
    95: '雷阵雨', 96: '雷阵雨伴冰雹', 99: '强雷阵雨伴冰雹',
}

FREEZING_CODES = {56, 57, 66, 67}


# ============ 基础工具 ============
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
    tmp = path.with_suffix('.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _median(values):
    values = sorted(float(v) for v in values if v is not None)
    if not values:
        return None
    mid = len(values) // 2
    if len(values) % 2:
        return values[mid]
    return (values[mid - 1] + values[mid]) / 2.0


def _ceil_or_zero(value):
    try:
        return int(math.ceil(float(value or 0)))
    except (TypeError, ValueError):
        return 0


# ============ 天气判定 ============
def rain_level_from_amount(amount):
    try:
        p = float(amount or 0)
    except (TypeError, ValueError):
        p = 0.0
    if p >= 64:
        return '特大暴雨'
    if p >= 32:
        return '大暴雨'
    if p >= 16:
        return '暴雨'
    if p >= 8:
        return '大雨'
    if p >= 2.5:
        return '中雨'
    if p > 0:
        return '小雨'
    return ''


def rain_level_from_code(code, precipitation=0):
    level = ''
    if code in (51, 53, 55, 56, 57, 61, 80, 66, 67):
        level = '小雨'
    elif code in (63, 81):
        level = '中雨'
    elif code in (65, 82):
        level = '大雨'
    elif code in (95,):
        level = '暴雨'
    elif code in (96, 99):
        level = '大暴雨'
    amount_level = rain_level_from_amount(precipitation)
    if amount_level:
        if not level:
            level = amount_level
        elif RAIN_LEVEL_ORDER.index(amount_level) > RAIN_LEVEL_ORDER.index(level):
            level = amount_level
    return level


def wind_level_from_kmh(speed_kmh):
    try:
        v = float(speed_kmh or 0)
    except (TypeError, ValueError):
        v = 0.0
    if v < 12:
        return 2
    if v < 20:
        return 3
    if v < 29:
        return 4
    if v < 39:
        return 5
    if v < 50:
        return 6
    if v < 62:
        return 7
    if v < 75:
        return 8
    return 9


def _heat_label(temp):
    try:
        value = float(temp)
    except (TypeError, ValueError):
        return '', 0, 0.0
    for threshold, label, minutes, subsidy in HEAT_THRESHOLDS:
        hit = value > threshold if label == '大于39度' else value >= threshold
        if hit:
            return label, minutes, subsidy
    return '', 0, 0.0


def _snow_from_text(text):
    text = str(text or '')
    return any(k in text for k in ('雪', 'snow', 'sleet'))


def _freezing_from_text(text):
    text = str(text or '')
    return any(k in text for k in ('冻雨', '冻毛毛雨', 'freezing', 'ice'))


# ============ 三个天气网站 ============
def _fetch_open_meteo():
    params = {
        'latitude': WEATHER_LATITUDE,
        'longitude': WEATHER_LONGITUDE,
        'current': ('temperature_2m,apparent_temperature,precipitation,rain,'
                    'weather_code,wind_speed_10m,wind_gusts_10m'),
        'timezone': 'Asia/Shanghai',
    }
    response = requests.get('https://api.open-meteo.com/v1/forecast',
                            params=params, timeout=10)
    response.raise_for_status()
    current = (response.json() or {}).get('current') or {}
    try:
        code = int(current.get('weather_code'))
    except (TypeError, ValueError):
        code = -1
    precipitation = current.get('precipitation', 0)
    speed = current.get('wind_speed_10m') or current.get('wind_gusts_10m') or 0
    return {
        'source': 'open-meteo',
        'temperature': current.get('temperature_2m'),
        'apparentTemperature': current.get('apparent_temperature'),
        'precipitation': precipitation,
        'weatherCode': code,
        'condition': WMO_TEXT.get(code, '未知'),
        'rainLevel': rain_level_from_code(code, precipitation),
        'freezingRain': code in FREEZING_CODES,
        'windSpeedKmh': speed,
        'windLevel': wind_level_from_kmh(speed),
        'observedAt': current.get('time') or _fmt(_now()),
    }


def _fetch_wttr():
    response = requests.get('https://wttr.in/Wuhan?format=j1',
                            timeout=12,
                            headers={'User-Agent': 'WHUSmartLuojia/1.0'})
    response.raise_for_status()
    payload = response.json() or {}
    current = (payload.get('current_condition') or [{}])[0]
    desc = ''
    try:
        desc = (current.get('weatherDesc') or [{}])[0].get('value', '')
    except (IndexError, AttributeError):
        desc = ''
    amount = current.get('precipMM', 0)
    rain = rain_level_from_amount(amount)
    if not rain:
        if any(k in desc for k in ('小雨', 'light rain', 'drizzle', 'patchy rain')):
            rain = '小雨'
        elif any(k in desc for k in ('中雨', 'moderate rain')):
            rain = '中雨'
        elif any(k in desc for k in ('大雨', 'heavy rain')):
            rain = '大雨'
        elif any(k in desc for k in ('暴雨', 'torrential')):
            rain = '暴雨'
    speed = current.get('windspeedKmph', 0)
    return {
        'source': 'wttr.in',
        'temperature': current.get('temp_C'),
        'apparentTemperature': current.get('FeelsLikeC'),
        'precipitation': amount,
        'weatherCode': current.get('weatherCode'),
        'condition': desc or '未知',
        'rainLevel': rain,
        'freezingRain': _freezing_from_text(desc),
        'windSpeedKmh': speed,
        'windLevel': wind_level_from_kmh(speed),
        'observedAt': current.get('observation_time') or _fmt(_now()),
    }


def _fetch_met_no():
    response = requests.get(
        'https://api.met.no/weatherapi/locationforecast/2.0/compact',
        params={'lat': WEATHER_LATITUDE, 'lon': WEATHER_LONGITUDE},
        timeout=12,
        headers={'User-Agent': 'WHUSmartLuojiaExpansion/1.0 (campus demo)'},
    )
    response.raise_for_status()
    payload = response.json() or {}
    series = (payload.get('properties') or {}).get('timeseries') or []
    first = series[0] if series else {}
    details = ((first.get('data') or {}).get('instant') or {}).get('details') or {}
    next_hour = ((first.get('data') or {}).get('next_1_hours') or {})
    summary = next_hour.get('summary') or {}
    symbol = str(summary.get('symbol_code') or '')
    amount = (next_hour.get('details') or {}).get('precipitation_amount', 0)
    rain = rain_level_from_amount(amount)
    if not rain:
        if 'heavyrain' in symbol:
            rain = '大雨'
        elif 'rain' in symbol or 'showers' in symbol:
            rain = '小雨'
        elif 'sleet' in symbol:
            rain = '中雨'
    temp = details.get('air_temperature')
    wind_ms = details.get('wind_speed', 0)
    try:
        wind_kmh = float(wind_ms or 0) * 3.6
    except (TypeError, ValueError):
        wind_kmh = 0
    condition_map = {
        'clearsky_day': '晴', 'clearsky_night': '晴',
        'fair_day': '晴间多云', 'fair_night': '晴间多云',
        'partlycloudy_day': '多云', 'partlycloudy_night': '多云',
        'cloudy': '阴', 'fog': '雾',
        'lightrain': '小雨', 'rain': '中雨', 'heavyrain': '大雨',
        'lightrainshowers_day': '小阵雨', 'rainshowers_day': '阵雨',
        'sleet': '冻雨', 'lightsnow': '小雪', 'snow': '中雪',
        'heavysnow': '大雪',
    }
    condition = condition_map.get(symbol) or symbol.replace('_', ' ') or '未知'
    return {
        'source': 'met.no',
        'temperature': temp,
        'apparentTemperature': temp,
        'precipitation': amount,
        'weatherCode': symbol,
        'condition': condition,
        'rainLevel': rain,
        'freezingRain': _freezing_from_text(symbol) or 'sleet' in symbol,
        'windSpeedKmh': round(wind_kmh, 1),
        'windLevel': wind_level_from_kmh(wind_kmh),
        'observedAt': first.get('time') or _fmt(_now()),
    }


FETCHERS = {
    'open-meteo': _fetch_open_meteo,
    'wttr.in': _fetch_wttr,
    'met.no': _fetch_met_no,
}


def fetch_all_sources():
    """并行抓取至少 3 个天气网站，返回成功样本列表与失败信息。"""
    samples = []
    errors = []
    if NETWORK_DISABLED:
        state = load_weather_state()
        cached = state.get('observations')
        if isinstance(cached, list) and cached:
            return cached, ['网络抓取已禁用，沿用最近一次抓取结果']
        return [], ['网络抓取已禁用']
    with ThreadPoolExecutor(max_workers=len(FETCHERS)) as pool:
        futures = {pool.submit(func): name for name, func in FETCHERS.items()}
        for future in as_completed(futures, timeout=25):
            name = futures[future]
            try:
                sample = future.result()
            except Exception as exc:  # 单站失败不影响其它站点
                errors.append('%s: %s' % (name, exc))
                continue
            if isinstance(sample, dict):
                samples.append(sample)
    order = {name: index for index, name in enumerate(WEATHER_SOURCES)}
    samples.sort(key=lambda item: order.get(item.get('source'), 99))
    return samples, errors


def _sample_category(sample):
    if sample.get('freezingRain'):
        return '冻雨'
    if sample.get('rainLevel'):
        return '雨天'
    level = int(sample.get('windLevel') or 0)
    if level >= 3:
        return '大风'
    if _snow_from_text(sample.get('condition')):
        return '降雪'
    return '普通'


def _consensus(samples):
    """频率 >=60% 的天气视为当前天气；至少需要 3 个网站成功。"""
    total = len(samples)
    if total < 3:
        return {}
    counts = {}
    for sample in samples:
        cat = _sample_category(sample)
        counts[cat] = counts.get(cat, 0) + 1
    best_cat, best_count = max(counts.items(), key=lambda item: item[1])
    ratio = round(best_count / float(total), 3)
    adopted = ratio >= 0.6

    temps = [s.get('temperature') for s in samples]
    feels = [s.get('apparentTemperature') for s in samples]
    winds = [s.get('windLevel') for s in samples]
    precip = [s.get('precipitation') for s in samples]
    condition = best_cat if adopted else '天气不一致'
    if best_cat == '普通':
        condition = samples[0].get('condition') or '多云'

    rain_level = ''
    freezing = False
    wind_level = int(round(_median(winds) or 0))
    if adopted:
        if best_cat == '冻雨':
            freezing = True
            rain_level = ''
            wind_level = max([int(s.get('windLevel') or 0) for s in samples] or [0])
        elif best_cat == '雨天':
            # 取样本中最高的降雨等级，避免低估
            reported = [s.get('rainLevel') for s in samples if s.get('rainLevel')]
            if reported:
                rain_level = max(reported, key=lambda level: RAIN_LEVEL_ORDER.index(level)
                                 if level in RAIN_LEVEL_ORDER else -1)
            if wind_level < 3:
                wind_level = 0
        elif best_cat == '大风':
            wind_level = max(3, int(round(_median(
                [int(s.get('windLevel') or 0) for s in samples
                 if int(s.get('windLevel') or 0) >= 3] or [0]))))
        else:
            wind_level = 0
    else:
        # 未达到 60% 时，只有全部样本都指向同一等级降水才算雨天
        levels = [s.get('rainLevel') for s in samples if s.get('rainLevel')]
        if len(levels) == total and len(set(levels)) == 1:
            rain_level = levels[0]
        freezing = all(bool(s.get('freezingRain')) for s in samples)
        wind_level = 0

    amount = _median(precip)
    if freezing:
        condition = '冻雨'
    elif rain_level:
        condition = rain_level
    return {
        'adopted': adopted,
        'category': best_cat,
        'ratio': ratio,
        'counts': counts,
        'condition': condition,
        'rainLevel': rain_level,
        'freezingRain': freezing,
        'windLevel': wind_level,
        'temperature': _median(temps),
        'apparentTemperature': _median(feels),
        'precipitation': amount,
        'sampleCount': total,
    }


# ============ 状态读写 ============
def _default_state():
    return {
        'location': WEATHER_LOCATION,
        'latitude': WEATHER_LATITUDE,
        'longitude': WEATHER_LONGITUDE,
        'source': 'Open-Meteo / wttr.in / MET Norway',
        'sources': list(WEATHER_SOURCES),
        'fetchedAt': '',
        'observations': [],
        'observation': {},
        'consensus': {},
        'proposal': {},
        'proposalSignature': '',
        'lastProposalNotified': '',
        'confirmations': [],
        'requiredConfirmations': REQUIRED_ADMIN_CONFIRMATIONS,
        'active': None,
        'auto': {},
        'lastCrawlAt': '',
        'nextCrawlAt': '',
        'lastJudgedAt': '',
        'adminCooldownUntil': '',
        'updatedAt': '',
        'note': '雨天 / 冻雨需 4 位管理员确认；体感温度、大风与极端天气由系统自动判定。',
    }


def load_weather_state():
    state = _load_json(WEATHER_FILE, None)
    if not isinstance(state, dict):
        state = _default_state()
    for key, value in _default_state().items():
        state.setdefault(key, value)
    state['requiredConfirmations'] = REQUIRED_ADMIN_CONFIRMATIONS
    state['note'] = _default_state()['note']

    # 兼容旧版天气文件：从 observation 推导 consensus / auto
    if not state.get('consensus') and isinstance(state.get('observation'), dict) \
            and state.get('observation'):
        observation = state['observation']
        state['consensus'] = {
            'condition': observation.get('condition'),
            'rainLevel': observation.get('rainLevel') or '',
            'freezingRain': bool(observation.get('freezingRain')),
            'windLevel': observation.get('windLevel') or 0,
            'temperature': observation.get('temperature'),
            'apparentTemperature': observation.get('apparentTemperature'),
            'precipitation': observation.get('precipitation'),
            'ratio': 1.0,
            'sampleCount': len(state.get('observations') or []),
            'observedAt': observation.get('observedAt'),
        }
    if not state.get('auto') and state.get('consensus'):
        state['auto'] = _auto_payload(state['consensus'])
    return state


def save_weather_state(state):
    state['updatedAt'] = _fmt(_now())
    _save_json(WEATHER_FILE, state)


def _auto_payload(consensus):
    heat_label, heat_minutes, heat_subsidy = _heat_label(
        consensus.get('apparentTemperature')
    )
    wind_level = int(consensus.get('windLevel') or 0)
    wind_minutes, wind_subsidy = WIND_RULES.get(wind_level, (0, 0.0))
    rain_level = consensus.get('rainLevel') or ''
    extreme_wind = wind_level > WIND_EXTREME_LEVEL
    extreme_rain = rain_level == EXTREME_RAIN_LEVEL
    return {
        'heatLevel': heat_label,
        'heatExtraMinutes': heat_minutes,
        'heatSubsidy': heat_subsidy,
        'windLevel': wind_level,
        'windExtraMinutes': wind_minutes,
        'windSubsidy': wind_subsidy,
        'extremeWind': extreme_wind,
        'extremeRain': extreme_rain,
        'blockOrders': bool(extreme_wind or extreme_rain),
        'autoExtraMinutes': heat_minutes + wind_minutes,
        'autoSubsidy': round(heat_subsidy + wind_subsidy, 2),
    }


def build_proposal(consensus):
    freezing = bool(consensus.get('freezingRain'))
    rain_level = consensus.get('rainLevel') or ''
    if freezing:
        rain_level = '冻雨'
    rain_minutes = FREEZING_RAIN_EXTRA_MINUTES if freezing \
        else RAIN_EXTRA_MINUTES.get(rain_level, 0)
    rain_subsidy = FREEZING_RAIN_SUBSIDY if freezing \
        else RAIN_SUBSIDY.get(rain_level, 0)
    return {
        'condition': consensus.get('condition') or '',
        'rainLevel': rain_level,
        'freezingRain': freezing,
        'rainExtraMinutes': rain_minutes,
        'rainSubsidy': rain_subsidy,
        'windLevel': int(consensus.get('windLevel') or 0),
        'apparentTemperature': consensus.get('apparentTemperature'),
        'temperature': consensus.get('temperature'),
        'precipitation': consensus.get('precipitation'),
        'ratio': consensus.get('ratio', 0),
        'adminScope': ['雨天', '冻雨'],
        'judgeable': bool(rain_level),
        'observedAt': consensus.get('observedAt') or _fmt(_now()),
    }


def _signature(proposal):
    keys = ('rainLevel', 'freezingRain', 'rainExtraMinutes', 'windLevel')
    return json.dumps({k: proposal.get(k) for k in keys},
                      ensure_ascii=False, sort_keys=True)


def _notify_admins(title, content, extra=None):
    """给所有管理员发送消息。"""
    try:
        from DataProcess import Messages as messages
    except Exception:
        return 0
    users = _load_json(USERS_FILE, [])
    count = 0
    for user in users:
        if 'admin' not in (user.get('roles') or []):
            continue
        try:
            messages.add_message(user.get('id'), title, content, 'admin', extra)
            count += 1
        except OSError:
            continue
    return count


def _notify_all(title, content, extra=None):
    """给所有账号发送天气判定消息。"""
    try:
        from DataProcess import Messages as messages
    except Exception:
        return 0
    count = 0
    for user in _load_json(USERS_FILE, []):
        roles = [r for r in (user.get('roles') or [])
                 if r in ('student', 'merchant', 'delivery', 'admin')]
        if not roles:
            continue
        try:
            messages.add_message(user.get('id'), title, content, roles[0], extra)
            count += 1
        except OSError:
            continue
    return count


def refresh_weather(notify=True):
    """抓取 3 个网站并更新天气提案。"""
    samples, errors = fetch_all_sources()
    consensus = _consensus(samples)
    if not consensus:
        raise RuntimeError('有效天气网站少于 3 个：' + '；'.join(errors))

    proposal = build_proposal(consensus)
    state = load_weather_state()
    signature = _signature(proposal)
    if signature != state.get('proposalSignature'):
        state['confirmations'] = []
    state['fetchedAt'] = _fmt(_now())
    state['lastCrawlAt'] = state['fetchedAt']
    state['nextCrawlAt'] = _fmt(next_crawl_time())
    state['observations'] = samples
    state['observation'] = {
        'temperature': consensus.get('temperature'),
        'apparentTemperature': consensus.get('apparentTemperature'),
        'precipitation': consensus.get('precipitation'),
        'condition': consensus.get('condition'),
        'rainLevel': consensus.get('rainLevel'),
        'freezingRain': consensus.get('freezingRain'),
        'windLevel': consensus.get('windLevel'),
        'observedAt': _fmt(_now()),
        'sources': [s.get('source') for s in samples],
        'errors': errors,
    }
    state['consensus'] = consensus
    state['proposal'] = proposal
    state['proposalSignature'] = signature
    state['auto'] = _auto_payload(consensus)
    state['requiredConfirmations'] = REQUIRED_ADMIN_CONFIRMATIONS

    if (notify and proposal.get('rainLevel')
            and signature != state.get('lastProposalNotified')):
        _notify_admins(
            '天气确认提醒',
            '天气抓取显示当前可能为%s（天气网站一致率 %d%%），请 4 位管理员确认。'
            % (proposal['rainLevel'], int(round(proposal.get('ratio', 0) * 100))),
            {'category': 'weather', 'weatherSignature': signature},
        )
        state['lastProposalNotified'] = signature

    save_weather_state(state)
    return state


def next_crawl_time(now=None):
    """每天 00:10 起，每 20 分钟一个抓取时刻。"""
    now = now or _now()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    minutes = now.hour * 60 + now.minute
    base = CRAWL_START_HOUR * 60 + CRAWL_START_MINUTE
    if minutes < base:
        slot = base
    else:
        steps = int((minutes - base) // CRAWL_INTERVAL_MINUTES) + 1
        slot = base + steps * CRAWL_INTERVAL_MINUTES
    if slot >= 24 * 60:
        return day_start + timedelta(days=1, minutes=base)
    return day_start + timedelta(minutes=slot)


def maybe_refresh_weather(max_age_minutes=WEATHER_REFRESH_MINUTES):
    """天气过期时自动刷新；失败时沿用旧数据，并做一次失败退避。"""
    state = load_weather_state()
    fetched = _parse_time(state.get('fetchedAt'))
    if fetched and _now() - fetched < timedelta(minutes=max_age_minutes):
        return state
    try:
        return refresh_weather()
    except Exception as exc:
        # 避免每次首页请求都阻塞在失败的外部接口上
        state['fetchedAt'] = _fmt(_now())
        state['lastError'] = str(exc)
        save_weather_state(state)
        return state


# ============ 生效天气 ============
def get_effective_weather(now=None):
    """返回综合生效天气：自动判定 + 管理员确认的雨天/冻雨。"""
    state = load_weather_state()
    current_time = _parse_time(now) or _now()
    auto = state.get('auto') if isinstance(state.get('auto'), dict) else {}
    active = state.get('active') if isinstance(state.get('active'), dict) else {}
    consensus = state.get('consensus') if isinstance(state.get('consensus'), dict) else {}

    heat_label = auto.get('heatLevel') or ''
    heat_extra = float(auto.get('heatExtraMinutes', 0) or 0)
    heat_subsidy = float(auto.get('heatSubsidy', 0) or 0)
    wind_level = int(auto.get('windLevel', 0) or 0)
    wind_extra = float(auto.get('windExtraMinutes', 0) or 0)
    wind_subsidy = float(auto.get('windSubsidy', 0) or 0)

    rain_level = active.get('rainLevel') or ''
    freezing = bool(active.get('freezingRain'))
    rain_extra = float(active.get('rainExtraMinutes', 0) or 0)
    rain_subsidy = float(active.get('rainSubsidy', 0) or 0)
    raining = bool(rain_level) and rain_level != '冻雨'

    cooldown_until = _parse_time(active.get('cooldownUntil'))
    cooldown_extra = 0.0
    if cooldown_until and current_time < cooldown_until:
        cooldown_extra = float(active.get('cooldownExtraMinutes', 0) or 0)

    block_orders = bool(auto.get('blockOrders'))
    extreme_reason = ''
    if auto.get('extremeWind'):
        extreme_reason = '%d 级以上大风' % (wind_level)
    elif auto.get('extremeRain'):
        extreme_reason = '特大暴雨'

    return {
        'confirmed': bool(active or auto or consensus),
        'condition': active.get('condition') or consensus.get('condition') or '未确认',
        'rainLevel': rain_level,
        'freezingRain': freezing,
        'raining': raining,
        'heatLevel': heat_label,
        'highTemp': bool(heat_extra),
        'windLevel': wind_level,
        'temperature': consensus.get('temperature'),
        'apparentTemperature': consensus.get('apparentTemperature'),
        'extraMinutes': round(heat_extra + rain_extra + wind_extra + cooldown_extra, 1),
        'heatExtraMinutes': round(heat_extra, 1),
        'rainExtraMinutes': round(rain_extra + cooldown_extra, 1),
        'windExtraMinutes': round(wind_extra, 1),
        'freezingRainExtraMinutes': round(
            FREEZING_RAIN_EXTRA_MINUTES if freezing else 0, 1),
        'subsidy': round(heat_subsidy + rain_subsidy + wind_subsidy, 2),
        'weatherSubsidy': round(heat_subsidy + rain_subsidy + wind_subsidy, 2),
        'blockWalking': bool(
            (raining and rain_level in WALK_BLOCK_RAIN) or freezing),
        'blockOrders': block_orders,
        'extreme': block_orders,
        'extremeReason': extreme_reason,
        'cooldownUntil': active.get('cooldownUntil', ''),
        'cooldownLevel': active.get('cooldownLevel', ''),
        'confirmedAt': active.get('confirmedAt', ''),
        'adminCooldownUntil': state.get('adminCooldownUntil', ''),
        'source': state.get('source', ''),
        'fetchedAt': state.get('fetchedAt', ''),
        'sources': state.get('sources') or [],
        'ratio': consensus.get('ratio', 0),
        'judgeable': bool((state.get('proposal') or {}).get('judgeable')),
    }


def weather_subsidy(weather=None):
    weather = weather if isinstance(weather, dict) else get_effective_weather()
    try:
        return round(float(weather.get('subsidy', 0) or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def admin_cooldown_active(uid, now=None):
    """管理员完成天气判定后的 40 分钟内不能接单。"""
    state = load_weather_state()
    until = _parse_time(state.get('adminCooldownUntil'))
    if not until:
        return False, ''
    current = _parse_time(now) or _now()
    if current >= until:
        return False, ''
    return True, _fmt(until)


# ============ 管理员确认 ============
def _is_admin(uid):
    return 'admin' in (session.get('roles') or [])


def confirm_weather(admin_id):
    """管理员确认雨天/冻雨；4 位不同管理员确认后生效。"""
    if not _is_admin(admin_id):
        raise PermissionError('仅管理员可以确认天气')
    state = load_weather_state()
    proposal = state.get('proposal')
    if not isinstance(proposal, dict) or not proposal:
        raise RuntimeError('当前没有待确认的天气，请先刷新天气')

    confirmations = state.get('confirmations') or []
    ids = [str(c.get('adminId')) for c in confirmations if isinstance(c, dict)]
    uid = str(admin_id)
    if uid not in ids:
        confirmations.append({'adminId': uid, 'time': _fmt(_now())})
    state['confirmations'] = confirmations
    ids = [str(c.get('adminId')) for c in confirmations if isinstance(c, dict)]

    activated = False
    if len(ids) >= REQUIRED_ADMIN_CONFIRMATIONS:
        previous = state.get('active') or {}
        now = _now()
        rain_level = proposal.get('rainLevel') or ''
        previous_raining = bool(previous.get('raining'))
        previous_rain = previous.get('rainLevel') or ''
        cooldown_level = ''
        cooldown_until = ''
        cooldown_extra = 0

        previous_cooldown_until = _parse_time(previous.get('cooldownUntil'))
        if (not rain_level and previous_cooldown_until
                and now < previous_cooldown_until):
            cooldown_level = previous.get('cooldownLevel') or ''
            cooldown_until = _fmt(previous_cooldown_until)
            try:
                cooldown_extra = int(previous.get('cooldownExtraMinutes') or 0)
            except (TypeError, ValueError):
                cooldown_extra = 0
        elif previous_raining and not rain_level and previous_rain in RAIN_COOLDOWN_MINUTES:
            cooldown_level = previous_rain
            cooldown_until = _fmt(
                now + timedelta(minutes=RAIN_COOLDOWN_MINUTES[previous_rain]))
            cooldown_extra = RAIN_EXTRA_MINUTES.get(previous_rain, 0)

        active = dict(proposal)
        active.update({
            'raining': bool(rain_level) and rain_level != '冻雨',
            'rainEndedAt': (_fmt(now) if previous_raining and not rain_level
                            else (previous.get('rainEndedAt', '') if cooldown_until else '')),
            'cooldownLevel': cooldown_level,
            'cooldownUntil': cooldown_until,
            'cooldownExtraMinutes': cooldown_extra,
            'confirmedAt': _fmt(now),
            'confirmedBy': ids,
        })
        state['active'] = active
        state['confirmations'] = []
        state['lastJudgedAt'] = _fmt(now)
        state['adminCooldownUntil'] = _fmt(now + timedelta(minutes=ADMIN_COOLDOWN_MINUTES))
        activated = True

    save_weather_state(state)

    if activated:
        weather = get_effective_weather()
        parts = ['当前天气：%s' % (weather.get('condition') or '天气变化')]
        if weather.get('rainLevel'):
            parts.append('降雨/冻雨：%s' % weather['rainLevel'])
        if weather.get('windLevel'):
            parts.append('风力：%d 级' % weather['windLevel'])
        if weather.get('extraMinutes'):
            parts.append('配送加时：%s 分钟' % weather['extraMinutes'])
        if weather.get('subsidy'):
            parts.append('天气补贴：¥%.2f' % weather['subsidy'])
        if weather.get('blockOrders'):
            parts.append('学生暂停下单，配送员送完剩余订单后强制休息')
        _notify_all('天气判定生效', '；'.join(parts),
                    {'category': 'weather'})

    return {
        'activated': activated,
        'confirmations': ids,
        'required': REQUIRED_ADMIN_CONFIRMATIONS,
        'active': state.get('active'),
        'weather': get_effective_weather(),
    }


def weather_summary():
    weather = get_effective_weather()
    return {
        'condition': weather.get('condition'),
        'rainLevel': weather.get('rainLevel'),
        'freezingRain': weather.get('freezingRain'),
        'heatLevel': weather.get('heatLevel'),
        'windLevel': weather.get('windLevel'),
        'temperature': weather.get('temperature'),
        'apparentTemperature': weather.get('apparentTemperature'),
        'extraMinutes': weather.get('extraMinutes'),
        'subsidy': weather.get('subsidy'),
        'blockOrders': weather.get('blockOrders'),
        'extremeReason': weather.get('extremeReason'),
        'blockWalking': weather.get('blockWalking'),
        'fetchedAt': weather.get('fetchedAt'),
        'ratio': weather.get('ratio'),
        'sources': weather.get('sources'),
    }


# ============ 调度器 ============
_scheduler_lock = threading.Lock()
_scheduler_started = False


def _scheduler_loop():
    # 启动时若天气数据已过期，后台立即补抓一次，不阻塞页面请求
    try:
        state = load_weather_state()
        fetched = _parse_time(state.get('fetchedAt'))
        if not fetched or _now() - fetched >= timedelta(minutes=CRAWL_INTERVAL_MINUTES):
            refresh_weather()
    except Exception as exc:
        print('[weather] 启动抓取失败：%s' % exc)
    while True:
        try:
            target = next_crawl_time()
            while True:
                remain = (target - _now()).total_seconds()
                if remain <= 0:
                    break
                time.sleep(min(remain, 60))
            try:
                refresh_weather()
            except Exception as exc:
                print('[weather] 定时抓取失败：%s' % exc)
        except Exception as exc:
            print('[weather] 调度器异常：%s' % exc)
            time.sleep(60)


def start_scheduler():
    """启动天气定时抓取线程（全进程只启动一次）。"""
    global _scheduler_started
    with _scheduler_lock:
        if _scheduler_started:
            return
        _scheduler_started = True
    thread = threading.Thread(target=_scheduler_loop, name='weather-crawler',
                              daemon=True)
    thread.start()


# ============ 接口 ============
def _current_uid():
    return session.get('id')


@weather_bp.route('/Admin/DeliveryWeather')
def admin_delivery_weather_page():
    """管理员天气确认页面。"""
    if not _is_admin(_current_uid()):
        return redirect(url_for('login'))
    return render_template('Admin/DeliveryWeather.html')


def _state_for_display():
    """页面读取天气时优先用缓存，只有从未抓取过才同步刷新一次。"""
    state = load_weather_state()
    if not state.get('fetchedAt'):
        return maybe_refresh_weather()
    return state


@weather_bp.route('/api/delivery/weather', methods=['GET'])
def delivery_weather_api():
    """配送端读取当前生效天气与待确认提案。"""
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    state = _state_for_display()
    return jsonify({
        'code': 200,
        'weather': get_effective_weather(),
        'proposal': state.get('proposal') or {},
        'fetchedAt': state.get('fetchedAt', ''),
        'confirmations': len(state.get('confirmations') or []),
        'required': REQUIRED_ADMIN_CONFIRMATIONS,
    })


@weather_bp.route('/api/delivery/weather/refresh', methods=['POST'])
def delivery_weather_refresh_api():
    """管理员抓取当前天气，生成待确认提案。"""
    uid = _current_uid()
    if not _is_admin(uid):
        return jsonify({'code': 403, 'msg': '仅管理员可以刷新天气'}), 403
    try:
        state = refresh_weather()
    except Exception as exc:
        return jsonify({'code': 502, 'msg': '天气抓取失败：%s' % exc}), 502
    return jsonify({
        'code': 200,
        'msg': '天气已抓取，等待 4 位管理员确认',
        'observation': state.get('observation') or {},
        'proposal': state.get('proposal') or {},
        'confirmations': 0,
        'required': REQUIRED_ADMIN_CONFIRMATIONS,
    })


@weather_bp.route('/api/delivery/weather/confirm', methods=['POST'])
def delivery_weather_confirm_api():
    """管理员确认天气提案。"""
    uid = _current_uid()
    try:
        result = confirm_weather(uid)
    except PermissionError as exc:
        return jsonify({'code': 403, 'msg': str(exc)}), 403
    except RuntimeError as exc:
        return jsonify({'code': 400, 'msg': str(exc)}), 400
    return jsonify({
        'code': 200,
        'msg': '确认成功' if result['activated'] else '已记录确认，等待其他管理员',
        **result,
    })


@weather_bp.route('/api/delivery/weather/admin', methods=['GET'])
def delivery_weather_admin_api():
    """管理员查看天气抓取与确认详情。"""
    uid = _current_uid()
    if not _is_admin(uid):
        return jsonify({'code': 403, 'msg': '仅管理员可以查看'}), 403
    state = load_weather_state()
    return jsonify({
        'code': 200,
        'observation': state.get('observation') or {},
        'proposal': state.get('proposal') or {},
        'confirmations': state.get('confirmations') or [],
        'required': REQUIRED_ADMIN_CONFIRMATIONS,
        'active': state.get('active'),
        'weather': get_effective_weather(),
        'fetchedAt': state.get('fetchedAt', ''),
        'nextCrawlAt': state.get('nextCrawlAt', ''),
        'sources': state.get('observations') or [],
    })


@weather_bp.route('/api/weather/summary', methods=['GET'])
def weather_summary_api():
    if not session.get('id'):
        return jsonify({'code': 401, 'msg': '未登录'}), 401
    state = _state_for_display()
    return jsonify({
        'code': 200,
        'data': weather_summary(),
        'proposal': state.get('proposal') or {},
        'confirmations': len(state.get('confirmations') or []),
        'required': REQUIRED_ADMIN_CONFIRMATIONS,
        'nextCrawlAt': state.get('nextCrawlAt', ''),
    })


@weather_bp.route('/api/admin/weather/messages', methods=['GET'])
def admin_weather_messages_api():
    if not _is_admin(session.get('id')):
        return jsonify({'code': 403, 'msg': '仅管理员可访问', 'data': []}), 403
    try:
        from DataProcess import Messages as messages
        rows = [
            m for m in messages._load_messages()
            if str(m.get('to')) == str(session.get('id'))
            and m.get('role') == 'admin'
            and (m.get('category') == 'weather'
                 or '天气' in str(m.get('title', '')))
        ]
    except Exception:
        rows = []
    return jsonify({'code': 200, 'data': rows[:20]})


# ============ DeliveryAlgorithm 天气兼容层维护 ============
# 天气中心的实现统一放在本模块，DeliveryAlgorithm.py 只保留一层兼容包装。
# 下面的函数把旧版的天气代码段替换成调用本模块的薄封装，可重复执行。
DELIVERY_ALGORITHM_FILE = Path(__file__).with_name('DeliveryAlgorithm.py')

DELIVERY_ALGORITHM_SHIM = '''def build_weather_proposal(observation):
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


'''


def sync_delivery_algorithm_weather_shim(path=None):
    """把 DeliveryAlgorithm.py 的天气实现替换为调用 weather 模块的兼容层。

    返回 True 表示已写入；若目标文件不存在或缺少标记则返回 False。
    """
    path = Path(path) if path else DELIVERY_ALGORITHM_FILE
    if not path.exists():
        return False
    text = path.read_text(encoding='utf-8')
    start_marker = 'def build_weather_proposal(observation):'
    end_marker = '# ============ 配送端天气接口 ============'
    if start_marker not in text:
        return False
    start = text.index(start_marker)
    end = text.find(end_marker)
    if end == -1 or end <= start:
        # 天气路由已迁移到 weather.py 时，兼容层一直写到文件末尾
        end = len(text)
    path.write_text(text[:start] + DELIVERY_ALGORITHM_SHIM + text[end:],
                    encoding='utf-8', newline='')
    return True


if __name__ == '__main__':
    if sync_delivery_algorithm_weather_shim():
        print('DeliveryAlgorithm.py weather shim updated')
    else:
        print('DeliveryAlgorithm.py weather markers not found')

