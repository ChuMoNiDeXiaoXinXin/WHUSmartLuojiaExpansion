# -*- coding: utf-8 -*-
"""订单状态机与隐私脱敏工具

完整流程（三种情况）
--------------------
1. 待结算 → 等待商家接单 → 商家制作中 → 等待配送员接单 → 运输中 → 已完成
2. 待结算 → 等待商家接单 → 商家已拒绝
3. 待结算 → 等待商家接单 → 商家制作中 → 等待配送员接单 → 运输中 → 配送失败
   （配送失败进入申诉流程）

说明：待结算属于购物车阶段，不写入 Menus.json。
"""
import re

STATUS_PENDING = '待结算'
STATUS_WAITING = '等待商家接单'
STATUS_PREPARING = '商家制作中'
STATUS_WAITING_RIDER = '等待配送员接单'
STATUS_DELIVERING = '运输中'
STATUS_DONE = '已完成'
STATUS_REJECTED = '商家已拒绝'
STATUS_FAILED = '配送失败'
STATUS_CANCELLED = '已取消'

# 兼容历史数据
LEGACY_ACCEPTED = '商家已接单'
LEGACY_DEFAULT = '待确认'

MERCHANT_PENDING = {STATUS_WAITING, LEGACY_DEFAULT}
MERCHANT_PREPARING = {STATUS_PREPARING, LEGACY_ACCEPTED, STATUS_WAITING_RIDER}
DELIVERING = {STATUS_DELIVERING, '配送中'}
FINISHED = {STATUS_DONE, STATUS_REJECTED, STATUS_FAILED, STATUS_CANCELLED,
            '已完成交易'}
CANCELLED = {STATUS_REJECTED, STATUS_CANCELLED}

# 订单允许的状态流转（服务端校验）
TRANSITIONS = {
    STATUS_PENDING: {STATUS_WAITING},
    STATUS_WAITING: {STATUS_PREPARING, STATUS_REJECTED, STATUS_CANCELLED},
    LEGACY_DEFAULT: {STATUS_WAITING, STATUS_PREPARING, STATUS_REJECTED},
    STATUS_PREPARING: {STATUS_WAITING_RIDER, STATUS_DELIVERING},
    LEGACY_ACCEPTED: {STATUS_WAITING_RIDER, STATUS_DELIVERING},
    STATUS_WAITING_RIDER: {STATUS_DELIVERING, STATUS_FAILED},
    STATUS_DELIVERING: {STATUS_DONE, STATUS_FAILED},
    STATUS_FAILED: set(),
    STATUS_DONE: set(),
    STATUS_REJECTED: set(),
    STATUS_CANCELLED: set(),
}


def can_transition(old, new):
    return new in TRANSITIONS.get(old, set()) or old == new


def is_merchant_pending(status):
    return status in MERCHANT_PENDING


def is_preparing(status):
    return status in MERCHANT_PREPARING


def is_delivering(status):
    return status in DELIVERING


def is_finished(status):
    return status in FINISHED


def normalize_status(record):
    """按 deliveryStatus / 配送员字段补全旧订单状态。"""
    if not isinstance(record, dict):
        return STATUS_WAITING
    status = str(record.get('status') or LEGACY_DEFAULT)
    delivery = str(record.get('deliveryStatus') or '')
    if delivery == 'delivered' or status == '已送达':
        return STATUS_DONE
    if delivery == 'failed' or status == STATUS_FAILED:
        return STATUS_FAILED
    if delivery in ('accepted', 'delivering') and status in (
            LEGACY_ACCEPTED, STATUS_PREPARING, STATUS_WAITING_RIDER):
        return STATUS_DELIVERING
    if status == LEGACY_ACCEPTED:
        if record.get('riderId'):
            return STATUS_DELIVERING
        return STATUS_PREPARING
    return status


def merchant_view(status):
    """商家端状态 key。"""
    if status in MERCHANT_PENDING:
        return 'new'
    if status in MERCHANT_PREPARING or status in DELIVERING:
        return 'preparing'
    if status == STATUS_DONE:
        return 'done'
    if status in CANCELLED:
        return 'cancelled'
    return 'new'


# ============ 脱敏 ============
def mask_name(name):
    """王茜 → 王*茜；王茜茜 → 王*茜；单字 → 王*。"""
    text = str(name or '').strip()
    if not text:
        return '同学'
    if len(text) == 1:
        return text + '*'
    if len(text) == 2:
        return text[0] + '*'
    return text[0] + '*' * (len(text) - 2) + text[-1]


def mask_phone(phone):
    """13512344673 → 135****4673。"""
    text = str(phone or '').strip()
    if not text:
        return ''
    digits = re.sub(r'\D', '', text)
    if len(digits) < 7:
        return text
    return digits[:3] + '****' + digits[-4:]


def mask_record(record):
    """返回订单展示所需的脱敏字段。"""
    return {
        'receiverNameMasked': mask_name(record.get('receiverName')
                                        or record.get('customerName')
                                        or record.get('username')),
        'phoneMasked': mask_phone(record.get('phone')),
    }
