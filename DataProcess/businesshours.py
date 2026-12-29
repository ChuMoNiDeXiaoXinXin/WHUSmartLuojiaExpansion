# -*- coding: utf-8 -*-
"""商家营业时间模块

商家营业时间保存在 data/Merchants.json：
    {
      "id": "3001",
      "businessStart": "07:00",
      "businessEnd": "22:30"
    }

- 首页推荐只展示当前处于营业时间内的商家；
- 学生购买非营业时间商家的商品时，需要选择预约时间；
- 全部使用本地时间，不依赖数据库。
"""
import json
import re

from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
MERCHANTS_FILE = DATA_DIR / 'Merchants.json'

# 未设置营业时间时的默认值（按时段覆盖常见校园业态）
DEFAULT_HOURS = {
    '美食': ('07:00', '22:30'),
    '甜点饮品': ('09:00', '23:00'),
    '超市便利': ('07:30', '23:30'),
    '生鲜果蔬': ('08:00', '22:00'),
    '闲置物品': ('00:00', '23:59'),
}
FALLBACK_HOURS = ('07:00', '22:30')

TIME_PATTERN = re.compile(r'^([01]?\d|2[0-3]):([0-5]\d)$')


def _load_merchants():
    try:
        with open(MERCHANTS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def normalize_hhmm(value, default):
    text = str(value or '').strip()
    if not TIME_PATTERN.fullmatch(text):
        return default
    hour, minute = text.split(':')
    return '%02d:%s' % (int(hour), minute)


def _minutes(hhmm):
    hour, minute = hhmm.split(':')
    return int(hour) * 60 + int(minute)


def default_hours(category=''):
    return DEFAULT_HOURS.get(str(category or ''), FALLBACK_HOURS)


def get_hours(merchant):
    """返回 (start, end)。"""
    merchant = merchant if isinstance(merchant, dict) else {}
    start_default, end_default = default_hours(merchant.get('category'))
    start = normalize_hhmm(merchant.get('businessStart'), start_default)
    end = normalize_hhmm(merchant.get('businessEnd'), end_default)
    if _minutes(start) == _minutes(end):
        # 相同时间视为全天营业
        return '00:00', '23:59'
    return start, end


def is_open(merchant, now=None):
    start, end = get_hours(merchant)
    now = now or datetime.now()
    current = now.hour * 60 + now.minute
    s, e = _minutes(start), _minutes(end)
    if s < e:
        return s <= current < e
    # 跨夜营业，如 20:00-02:00
    return current >= s or current < e


def hours_text(merchant):
    start, end = get_hours(merchant)
    return '%s-%s' % (start, end)


def next_open_at(merchant, now=None):
    """返回下一次开始营业的时间（datetime）。"""
    start, end = get_hours(merchant)
    now = now or datetime.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    candidate = today_start + timedelta(minutes=_minutes(start))
    if is_open(merchant, now):
        return now
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def reservation_slots(merchant, now=None, count=8):
    """生成可选预约时间点（营业开始后每 30 分钟一个，至少包含营业开始）。"""
    start, end = get_hours(merchant)
    now = now or datetime.now()
    base = next_open_at(merchant, now)
    slots = []
    cursor = base
    step = timedelta(minutes=30)
    for _ in range(max(1, count)):
        if is_open(merchant, cursor) or cursor == base:
            slots.append(cursor.strftime('%Y-%m-%d %H:%M'))
        cursor += step
    return slots


def validate_reservation(merchant, reservation_time, now=None):
    """校验预约时间是否在营业时间内的未来时间。返回 (ok, message, parsed)。"""
    text = str(reservation_time or '').strip()
    if not text:
        return False, '请选择预约时间', None
    parsed = None
    for fmt in ('%Y-%m-%d %H:%M', '%Y-%m-%d %H:%M:%S', '%H:%M'):
        try:
            parsed = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        return False, '预约时间格式不正确', None
    if parsed.year == 1900:
        today = now or datetime.now()
        parsed = today.replace(hour=parsed.hour, minute=parsed.minute,
                               second=0, microsecond=0)
        if parsed <= today:
            parsed += timedelta(days=1)
    if not is_open(merchant, parsed):
        start, end = get_hours(merchant)
        return False, '预约时间需在营业时间 %s-%s 内' % (start, end), None
    return True, '', parsed


def enrich_merchant(merchant, now=None):
    """把营业状态写入商家对象，供接口直接返回。"""
    if not isinstance(merchant, dict):
        return merchant
    start, end = get_hours(merchant)
    merchant = dict(merchant)
    merchant['businessStart'] = start
    merchant['businessEnd'] = end
    merchant['businessHours'] = '%s-%s' % (start, end)
    merchant['isOpen'] = is_open(merchant, now)
    return merchant


def filter_open(merchants, now=None):
    return [m for m in (merchants or []) if is_open(m, now)]


def merchant_hours_map():
    return {str(m.get('id')): m for m in _load_merchants()}
