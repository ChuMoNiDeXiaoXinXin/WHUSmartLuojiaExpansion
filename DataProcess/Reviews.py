"""订单评价 / 评分模块（Flask 蓝图）

学生收到订单后，可以对每笔「订单 + 商家」进行评价：

- 商家评分 1～5 星（必填）
- 配送员评分 1～5 星（订单有配送员时填写）
- 评价标签（味道好 / 配送快等）
- 文字评价，最多 200 字
- 可匿名
- 评价完成 2 小时内可修改，且每条评价只能修改 1 次

数据文件
--------
data/reviews.json        评价记录
data/Menus.json          普通订单（读取订单归属与配送状态）
data/SecondHandOrders.json 闲置订单
data/Merchants.json      商家评分回写
data/merchantrecommand.json 首页推荐商家评分同步
data/Delivery.json       配送员评分回写

接口
----
GET  /api/reviews/order/<order_id>?merchantId=...  查询是否可评价、已有评价
POST /api/reviews/order/<order_id>                 新建或修改评价
GET  /api/reviews/pending                          当前学生待评价订单
GET  /api/reviews/mine                             当前学生的全部评价
GET  /api/reviews/merchant/<merchant_id>           商家评价汇总与列表
GET  /api/reviews/rider/<rider_id>                 配送员评价汇总
GET  /MyReviews                                    学生「我的评价」页面
GET  /MerchantReviews                              商家「我的评价」页面
"""
import json
import random

from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

review_bp = Blueprint('reviews', __name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
REVIEWS_FILE = DATA_DIR / 'reviews.json'
MENUS_FILE = DATA_DIR / 'Menus.json'
SECONDHAND_ORDERS_FILE = DATA_DIR / 'SecondHandOrders.json'
MERCHANTS_FILE = DATA_DIR / 'Merchants.json'
RECOMMAND_FILE = DATA_DIR / 'merchantrecommand.json'
DELIVERY_FILE = DATA_DIR / 'Delivery.json'
USERS_FILE = DATA_DIR / 'users.json'

STATUS_CANCELLED = '已取消'
MAX_CONTENT = 200
MAX_TAGS = 8
MAX_TAG_LENGTH = 12
REVIEW_EDIT_HOURS = 2
MAX_EDIT_COUNT = 1
MASK_TEXT = '******'

# 老商家/配送员已有展示评分但没有评价明细，用少量「历史权重」避免第一条评价把分数拉得过猛
MERCHANT_SEED_COUNT = 20
RIDER_SEED_COUNT = 10

RATING_TAGS = (
    '味道好', '分量足', '包装好', '出餐快', '配送快',
    '服务热情', '性价比高', '会回购', '温度合适', '送餐礼貌',
)


# ============ 通用读写 ============
def _load_list(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save_list(path, data):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _load_reviews():
    return _load_list(REVIEWS_FILE)


def _save_reviews(reviews):
    _save_list(REVIEWS_FILE, reviews)


def _current_uid():
    return str(session.get('id') or '')


def _find_user(uid):
    for user in _load_list(USERS_FILE):
        if str(user.get('id')) == str(uid):
            return user
    return {}


def _display_name(uid):
    user = _find_user(uid)
    return (user.get('username') or user.get('merchantname')
            or user.get('deliveryname') or '珞珈用户')


def _review_key(order_id, merchant_id):
    return f'{order_id}::{merchant_id}'


def _mask_user(review):
    """公开评价只展示匿名化账号：前 3 位 + 固定 ****** + 最后 1 位。"""
    if review.get('anonymous'):
        return '匿名用户'
    uid = str(review.get('userId') or '').strip()
    if len(uid) >= 4:
        return uid[:3] + MASK_TEXT + uid[-1]
    if uid:
        return uid[:1] + MASK_TEXT
    return '珞珈用户'


def _parse_time(value):
    try:
        return datetime.strptime(str(value or ''), '%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError):
        return None


def _edit_deadline(review):
    """评价创建后 2 小时内可修改。"""
    created = _parse_time(review.get('createTime'))
    if created is None:
        created = _parse_time(review.get('updateTime'))
    if created is None:
        return None
    return created + timedelta(hours=REVIEW_EDIT_HOURS)


def _edit_block_reason(review, now=None):
    """返回不可修改的原因；空字符串表示可以修改。"""
    deadline = _edit_deadline(review)
    if deadline is None:
        return '评价时间异常，暂时无法修改'
    if (now or datetime.now()) > deadline:
        return f'评价完成超过 {REVIEW_EDIT_HOURS} 小时，不能再修改'
    if int(review.get('editCount', 0) or 0) >= MAX_EDIT_COUNT:
        return f'每条评价只能修改 {MAX_EDIT_COUNT} 次，已经修改过'
    return ''


def _can_edit_review(review, now=None):
    return not _edit_block_reason(review, now)


def _public_review(review):
    deadline = _edit_deadline(review)
    now = datetime.now()
    remaining = 0
    if deadline is not None:
        remaining = max(0, int((deadline - now).total_seconds()))
    return {
        'key': _review_key(review.get('orderId'), review.get('merchantId')),
        'orderId': review.get('orderId', ''),
        'orderNo': str(review.get('orderId') or '')[-6:],
        'merchantId': review.get('merchantId', ''),
        'merchantName': review.get('merchantName', ''),
        'riderId': review.get('riderId', ''),
        'merchantRating': int(review.get('merchantRating', 0) or 0),
        'riderRating': int(review.get('riderRating', 0) or 0),
        'content': review.get('content', ''),
        'tags': review.get('tags') or [],
        'anonymous': bool(review.get('anonymous')),
        'user': _mask_user(review),
        'createTime': review.get('createTime', ''),
        'updateTime': review.get('updateTime', ''),
        'editableUntil': deadline.strftime('%Y-%m-%d %H:%M:%S') if deadline else '',
        'canEdit': _can_edit_review(review, now),
        'editCount': int(review.get('editCount', 0) or 0),
        'remainingEdits': max(0, MAX_EDIT_COUNT - int(review.get('editCount', 0) or 0)),
        'remainingSeconds': remaining,
    }


# ============ 订单定位 ============
def _order_records(uid):
    records = []

    for order in _load_list(MENUS_FILE):
        if str(order.get('id')) != str(uid):
            continue
        records.append({
            'type': 'regular',
            'orderId': order.get('orderid', ''),
            'merchantId': str(order.get('merchantid', '')),
            'merchantName': order.get('merchantname', ''),
            'riderId': str(order.get('riderId') or ''),
            'status': order.get('status', ''),
            'deliveryStatus': order.get('deliveryStatus', ''),
            'buyerConfirmed': False,
            'sellerConfirmed': False,
        })

    for order in _load_list(SECONDHAND_ORDERS_FILE):
        if str(order.get('buyerId')) != str(uid):
            continue
        records.append({
            'type': 'secondhand',
            'orderId': order.get('orderId', ''),
            'merchantId': str(order.get('sellerId', '')),
            'merchantName': order.get('sellerName', ''),
            'riderId': str(order.get('riderId') or ''),
            'status': order.get('status', ''),
            'deliveryStatus': order.get('deliveryStatus', ''),
            'buyerConfirmed': bool(order.get('buyerConfirmed')),
            'sellerConfirmed': bool(order.get('sellerConfirmed')),
        })

    return records


def _find_order(uid, order_id, merchant_id=''):
    for record in _order_records(uid):
        if str(record.get('orderId')) != str(order_id):
            continue
        if merchant_id and str(record.get('merchantId')) != str(merchant_id):
            continue
        return record
    return None


def _can_review(record):
    """只有真正完成的订单才能评价。

    普通订单：配送状态为 delivered。
    闲置订单：买卖双方均确认（status == completed）。
    取消订单永远不可评价。
    """
    if not record:
        return False, '订单不存在'
    if record.get('status') == STATUS_CANCELLED:
        return False, '已取消的订单不能评价'
    if record.get('type') == 'regular':
        if record.get('deliveryStatus') == 'delivered':
            return True, ''
        return False, '订单送达后才可以评价'
    if record.get('status') == 'completed':
        return True, ''
    if record.get('buyerConfirmed') and record.get('sellerConfirmed'):
        return True, ''
    return False, '交易完成后才可以评价'


def _find_review(reviews, uid, order_id, merchant_id):
    return next(
        (r for r in reviews
         if str(r.get('userId')) == str(uid)
         and str(r.get('orderId')) == str(order_id)
         and str(r.get('merchantId')) == str(merchant_id)),
        None
    )


def _parse_rating(value, required=False):
    if value is None or str(value).strip() == '':
        return None if not required else False
    try:
        number = int(value)
    except (TypeError, ValueError):
        return False
    if number == 0 and not required:
        return None
    if number < 1 or number > 5:
        return False
    return number


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or '').strip().lower() in ('1', 'true', 'yes', 'y', '是', 'on')


# ============ 评分回写 ============
def _merchant_reviews(merchant_id):
    result = []
    for review in _load_reviews():
        if str(review.get('merchantId')) != str(merchant_id):
            continue
        rating = int(review.get('merchantRating', 0) or 0)
        if 1 <= rating <= 5:
            result.append(review)
    return result


def _refresh_merchant_rate(merchant_id):
    """把评价平均分写回 Merchants.json（保留历史评分权重）。"""
    reviews = _merchant_reviews(merchant_id)
    if not reviews:
        return
    ratings = [int(r.get('merchantRating', 0) or 0) for r in reviews]

    merchants = _load_list(MERCHANTS_FILE)
    target = next((m for m in merchants if str(m.get('id')) == str(merchant_id)), None)
    if target is None:
        name = reviews[-1].get('merchantName', '')
        target = next((m for m in merchants
                       if name and m.get('merchantname') == name), None)
    if target is None:
        return

    if 'reviewBaseRate' not in target:
        base_rate = float(target.get('rate', 0) or 0)
        target['reviewBaseRate'] = base_rate
        # 新店初始评分为 0，不套用历史权重，第一条评价直接成为当前评分
        target['reviewBaseCount'] = MERCHANT_SEED_COUNT if base_rate > 0 else 0

    base_rate = float(target.get('reviewBaseRate', 0) or 0)
    base_count = max(0, int(target.get('reviewBaseCount', MERCHANT_SEED_COUNT) or 0))
    total = base_rate * base_count + sum(ratings)
    count = base_count + len(ratings)

    target['rate'] = round(total / count, 2) if count else 0
    target['reviewCount'] = len(ratings)
    target['reviewSum'] = round(sum(ratings), 2)
    _save_list(MERCHANTS_FILE, merchants)

    # 首页推荐商家使用 merchantrecommand.json，同步评分避免展示不一致
    recommand = _load_list(RECOMMAND_FILE)
    changed = False
    for item in recommand:
        if (str(item.get('id')) == str(target.get('id'))
                or (target.get('merchantname')
                    and item.get('merchantname') == target.get('merchantname'))):
            item['rate'] = target['rate']
            item['reviewCount'] = target['reviewCount']
            item['reviewSum'] = target['reviewSum']
            changed = True
    if changed:
        _save_list(RECOMMAND_FILE, recommand)


def _rider_reviews(rider_id):
    result = []
    for review in _load_reviews():
        if str(review.get('riderId')) != str(rider_id):
            continue
        rating = int(review.get('riderRating', 0) or 0)
        if 1 <= rating <= 5:
            result.append(review)
    return result


def _refresh_rider_rating(rider_id):
    """把配送评分写回 Delivery.json，配送端「我的」会直接展示新评分。"""
    if not rider_id:
        return
    reviews = _rider_reviews(rider_id)
    if not reviews:
        return
    ratings = [int(r.get('riderRating', 0) or 0) for r in reviews]

    riders = _load_list(DELIVERY_FILE)
    rider = next((r for r in riders if str(r.get('id')) == str(rider_id)), None)
    if rider is None:
        return

    if 'reviewBaseRating' not in rider:
        rider['reviewBaseRating'] = float(rider.get('rating', 5.0) or 5.0)
        rider['reviewBaseCount'] = max(
            RIDER_SEED_COUNT,
            int(rider.get('deliveredCount', 0) or 0),
        )

    base_rating = float(rider.get('reviewBaseRating', 5.0) or 5.0)
    base_count = max(0, int(rider.get('reviewBaseCount', RIDER_SEED_COUNT) or 0))
    total = base_rating * base_count + sum(ratings)
    count = base_count + len(ratings)

    rider['rating'] = round(total / count, 2) if count else base_rating
    rider['reviewCount'] = len(ratings)
    rider['reviewSum'] = round(sum(ratings), 2)
    rider['updateTime'] = _now()
    _save_list(DELIVERY_FILE, riders)


# ============ 评价接口 ============
@review_bp.route('/api/reviews/order/<order_id>', methods=['GET'])
def review_for_order(order_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    merchant_id = str(request.args.get('merchantId') or '')
    record = _find_order(uid, order_id, merchant_id)
    if record is None:
        return jsonify({'code': 404, 'msg': '订单不存在或不属于当前用户'}), 404

    can_review, reason = _can_review(record)
    review = _find_review(_load_reviews(), uid, order_id, record['merchantId'])
    return jsonify({
        'code': 200,
        'canReview': can_review,
        'reason': reason,
        'order': {
            'orderId': record['orderId'],
            'merchantId': record['merchantId'],
            'merchantName': record['merchantName'],
            'riderId': record['riderId'],
            'type': record['type'],
        },
        'review': _public_review(review) if review else None,
    })


@review_bp.route('/api/reviews/order/<order_id>', methods=['POST'])
def submit_review(order_id):
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    data = request.get_json(silent=True) or request.form or {}
    merchant_id = str(data.get('merchantId') or '')
    record = _find_order(uid, order_id, merchant_id)
    if record is None:
        return jsonify({'code': 404, 'msg': '订单不存在或不属于当前用户'}), 404

    can_review, reason = _can_review(record)
    if not can_review:
        return jsonify({'code': 400, 'msg': reason}), 400

    reviews = _load_reviews()
    existing = _find_review(reviews, uid, order_id, record['merchantId'])
    is_edit = existing is not None
    if is_edit:
        block_reason = _edit_block_reason(existing)
        if block_reason:
            return jsonify({'code': 403, 'msg': block_reason}), 403

    merchant_rating = _parse_rating(data.get('merchantRating'), required=True)
    if merchant_rating is False:
        return jsonify({'code': 400, 'msg': '商家评分必须为 1～5 星'}), 400

    rider_rating = _parse_rating(data.get('riderRating'))
    if rider_rating is False:
        return jsonify({'code': 400, 'msg': '配送评分必须为 1～5 星'}), 400
    if record.get('riderId') and rider_rating is None:
        rider_rating = 5

    content = str(data.get('content') or '').strip()
    if len(content) > MAX_CONTENT:
        return jsonify({'code': 400, 'msg': f'评价内容不能超过 {MAX_CONTENT} 字'}), 400

    raw_tags = data.get('tags') or []
    if isinstance(raw_tags, str):
        raw_tags = [raw_tags]
    tags = []
    for tag in raw_tags:
        text = str(tag or '').strip()
        if text and len(text) <= MAX_TAG_LENGTH and text not in tags:
            tags.append(text)
    tags = tags[:MAX_TAGS]

    anonymous = _as_bool(data.get('anonymous'))
    now = _now()

    if existing is None:
        existing = {
            'id': 'RV' + datetime.now().strftime('%Y%m%d%H%M%S') + str(random.randint(100, 999)),
            'orderId': record['orderId'],
            'merchantId': record['merchantId'],
            'merchantName': record['merchantName'],
            'userId': uid,
            'userName': _display_name(uid),
            'riderId': record.get('riderId', ''),
            'riderName': _display_name(record.get('riderId')) if record.get('riderId') else '',
            'editCount': 0,
            'createTime': now,
        }
        reviews.append(existing)

    if is_edit:
        existing['editCount'] = int(existing.get('editCount', 0) or 0) + 1

    existing.update({
        'riderId': record.get('riderId', ''),
        'riderName': _display_name(record.get('riderId')) if record.get('riderId') else '',
        'merchantRating': merchant_rating,
        'riderRating': rider_rating or 0,
        'content': content,
        'tags': tags,
        'anonymous': anonymous,
        'updateTime': now,
    })
    _save_reviews(reviews)

    _refresh_merchant_rate(record['merchantId'])
    _refresh_rider_rating(record.get('riderId'))

    return jsonify({
        'code': 200,
        'msg': '评价已保存',
        'review': _public_review(existing),
    })


@review_bp.route('/api/reviews/pending', methods=['GET'])
def pending_reviews():
    """当前学生已完成、但还没有评价的订单。"""
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录', 'data': []}), 401

    reviews = _load_reviews()
    reviewed = {
        (str(r.get('orderId')), str(r.get('merchantId')))
        for r in reviews if str(r.get('userId')) == uid
    }

    data = []
    seen = set()
    for record in _order_records(uid):
        key = (str(record.get('orderId')), str(record.get('merchantId')))
        if key in reviewed or key in seen:
            continue
        seen.add(key)
        can_review, _ = _can_review(record)
        if not can_review:
            continue
        data.append({
            'key': _review_key(record.get('orderId'), record.get('merchantId')),
            'orderId': record.get('orderId', ''),
            'orderNo': str(record.get('orderId') or '')[-6:],
            'merchantId': record.get('merchantId', ''),
            'merchantName': record.get('merchantName', ''),
            'riderId': record.get('riderId', ''),
            'type': record.get('type', ''),
        })

    data.sort(key=lambda x: str(x.get('orderId') or ''), reverse=True)
    return jsonify({'code': 200, 'data': data})


@review_bp.route('/api/reviews/mine', methods=['GET'])
def my_reviews():
    uid = _current_uid()
    if not uid:
        return jsonify({'code': 401, 'msg': '未登录', 'data': []}), 401

    reviews = [r for r in _load_reviews() if str(r.get('userId')) == uid]
    reviews.sort(key=lambda r: str(r.get('updateTime') or r.get('createTime') or ''),
                 reverse=True)
    return jsonify({
        'code': 200,
        'data': [_public_review(r) for r in reviews],
    })


@review_bp.route('/api/reviews/merchant/<merchant_id>', methods=['GET'])
def merchant_reviews(merchant_id):
    reviews = _merchant_reviews(merchant_id)
    reviews.sort(key=lambda r: str(r.get('updateTime') or r.get('createTime') or ''),
                 reverse=True)

    ratings = [int(r.get('merchantRating', 0) or 0) for r in reviews]
    distribution = {str(i): ratings.count(i) for i in range(1, 6)}
    avg = round(sum(ratings) / len(ratings), 2) if ratings else 0

    merchant = next((m for m in _load_list(MERCHANTS_FILE)
                     if str(m.get('id')) == str(merchant_id)), None) or {}
    return jsonify({
        'code': 200,
        'merchant': {
            'id': merchant_id,
            'name': merchant.get('merchantname') or (
                reviews[0].get('merchantName', '') if reviews else ''),
            'rate': merchant.get('rate', avg),
            'reviewCount': len(reviews),
        },
        'summary': {
            'average': avg,
            'count': len(reviews),
            'distribution': distribution,
        },
        'reviews': [_public_review(r) for r in reviews[:50]],
    })


@review_bp.route('/api/reviews/rider/<rider_id>', methods=['GET'])
def rider_reviews(rider_id):
    reviews = _rider_reviews(rider_id)
    reviews.sort(key=lambda r: str(r.get('updateTime') or r.get('createTime') or ''),
                 reverse=True)
    ratings = [int(r.get('riderRating', 0) or 0) for r in reviews]
    avg = round(sum(ratings) / len(ratings), 2) if ratings else 0

    rider = next((r for r in _load_list(DELIVERY_FILE)
                  if str(r.get('id')) == str(rider_id)), None) or {}
    return jsonify({
        'code': 200,
        'rider': {
            'id': rider_id,
            'name': rider.get('deliveryname', ''),
            'rating': rider.get('rating', avg),
            'reviewCount': len(reviews),
        },
        'summary': {'average': avg, 'count': len(reviews)},
        'reviews': [_public_review(r) for r in reviews[:50]],
    })


@review_bp.route('/MyReviews')
def my_reviews_page():
    """学生「我的评价」页面：查看评价，2 小时内可修改。"""
    if not session.get('id') or 'student' not in (session.get('roles') or []):
        return redirect(url_for('login'))
    return render_template(
        'Students/MyReviews.html',
        canteen_roles=session.get('roles') or [],
        user_id=session.get('id'),
    )


@review_bp.route('/MerchantReviews')
def merchant_reviews_page():
    """商家「我的评价」页面。"""
    if 'merchant' not in (session.get('roles') or []):
        return redirect(url_for('login'))

    from DataProcess.UsersforMerchants import _current_merchant
    user, shop, shop_id = _current_merchant()
    if user is None:
        return redirect(url_for('login'))

    return render_template(
        'Merchants/MerchantReviews.html',
        canteen_roles=session.get('roles') or [],
        shop_name=user.get('merchantname') or (shop or {}).get('merchantname', ''),
        shop_id=shop_id,
        user_id=session.get('id'),
    )
