"""订单评价 / 评分模块回归测试

覆盖：
- 只有订单本人可以评价
- 配送完成前 / 已取消订单不可评价
- 1～5 星校验、重复提交改为修改评价
- 商家评价汇总、匿名展示
- 商家评分回写 Merchants.json
- 配送员评分回写 Delivery.json
- 商家「我的评价」页面权限

测试会临时覆盖 data/Menus.json、data/SecondHandOrders.json、data/reviews.json、
data/Merchants.json、data/merchantrecommand.json、data/Delivery.json，
结束后恢复原样。
"""
import json
import sys
import unittest

from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import app  # noqa: E402

DATA_DIR = ROOT / 'data'
REVIEWS_FILE = DATA_DIR / 'reviews.json'
MENUS_FILE = DATA_DIR / 'Menus.json'
SECONDHAND_FILE = DATA_DIR / 'SecondHandOrders.json'
MERCHANTS_FILE = DATA_DIR / 'Merchants.json'
RECOMMAND_FILE = DATA_DIR / 'merchantrecommand.json'
DELIVERY_FILE = DATA_DIR / 'Delivery.json'

STUDENT = '2020312119038'
OTHER_STUDENT = '2020312119058'
RIDER = '2019602112506'
MERCHANT_ID = '3001'
MERCHANT_NAME = '老王川味馆'
ORDER_ID = 'OD20261226120000123'


def _read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return []


def _write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def _backup(path):
    return path.read_bytes() if path.exists() else b'[]'


class ReviewTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._backup = {
            'reviews': _backup(REVIEWS_FILE),
            'menus': _backup(MENUS_FILE),
            'secondhand': _backup(SECONDHAND_FILE),
            'merchants': _backup(MERCHANTS_FILE),
            'recommand': _backup(RECOMMAND_FILE),
            'delivery': _backup(DELIVERY_FILE),
        }
        app.config['TESTING'] = True

    @classmethod
    def tearDownClass(cls):
        REVIEWS_FILE.write_bytes(cls._backup['reviews'])
        MENUS_FILE.write_bytes(cls._backup['menus'])
        SECONDHAND_FILE.write_bytes(cls._backup['secondhand'])
        MERCHANTS_FILE.write_bytes(cls._backup['merchants'])
        RECOMMAND_FILE.write_bytes(cls._backup['recommand'])
        DELIVERY_FILE.write_bytes(cls._backup['delivery'])

    def setUp(self):
        _write(REVIEWS_FILE, [])
        _write(MENUS_FILE, [self._order()])
        _write(SECONDHAND_FILE, [])
        # 每个用例都从原始商家/配送员评分开始，避免用例之间互相影响
        MERCHANTS_FILE.write_bytes(self._backup['merchants'])
        RECOMMAND_FILE.write_bytes(self._backup['recommand'])
        DELIVERY_FILE.write_bytes(self._backup['delivery'])
        self.client = app.test_client()

    # ---------- 工具 ----------
    @staticmethod
    def _order(**overrides):
        order = {
            'id': STUDENT,
            'orderid': ORDER_ID,
            'merchantid': MERCHANT_ID,
            'merchantname': MERCHANT_NAME,
            'value': 24.0,
            'items': {'拌面': {'qty': 1, 'price': 24.0}},
            'status': '商家已接单',
            'addons': '',
            'deliveryStatus': 'delivered',
            'riderId': RIDER,
        }
        order.update(overrides)
        return order

    def login(self, uid, roles=('student',)):
        with self.client.session_transaction() as sess:
            sess['id'] = uid
            sess['roles'] = list(roles)
            sess['all_roles'] = list(roles)

    def get_review(self):
        return self.client.get(
            f'/api/reviews/order/{ORDER_ID}?merchantId={MERCHANT_ID}'
        )

    def post_review(self, **overrides):
        body = {
            'merchantId': MERCHANT_ID,
            'merchantRating': 5,
            'riderRating': 4,
            'content': '味道很好，配送也快',
            'tags': ['味道好', '配送快'],
            'anonymous': False,
        }
        body.update(overrides)
        return self.client.post(f'/api/reviews/order/{ORDER_ID}', json=body)

    # ---------- 用例 ----------
    def test_requires_login(self):
        self.assertEqual(self.client.get('/api/reviews/mine').status_code, 401)
        self.assertEqual(self.post_review().status_code, 401)

    def test_cannot_review_before_delivery(self):
        _write(MENUS_FILE, [self._order(deliveryStatus='accepted')])
        self.login(STUDENT)
        info = self.get_review().get_json()
        self.assertFalse(info['canReview'])
        self.assertIn('送达', info['reason'])
        self.assertEqual(self.post_review().status_code, 400)

    def test_cancelled_order_cannot_review(self):
        _write(MENUS_FILE, [self._order(status='已取消')])
        self.login(STUDENT)
        resp = self.post_review()
        self.assertEqual(resp.status_code, 400)
        self.assertIn('取消', resp.get_json()['msg'])

    def test_only_buyer_can_review(self):
        self.login(OTHER_STUDENT)
        self.assertEqual(self.get_review().status_code, 404)
        self.assertEqual(self.post_review().status_code, 404)

    def test_pending_reviews(self):
        self.login(STUDENT)
        pending = self.client.get('/api/reviews/pending').get_json()['data']
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]['orderId'], ORDER_ID)
        self.assertEqual(pending[0]['merchantId'], MERCHANT_ID)

        self.post_review()
        pending = self.client.get('/api/reviews/pending').get_json()['data']
        self.assertEqual(pending, [])

    def test_submit_review_and_update(self):
        self.login(STUDENT)
        self.assertTrue(self.get_review().get_json()['canReview'])

        resp = self.post_review()
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertEqual(resp.get_json()['review']['merchantRating'], 5)

        mine = self.client.get('/api/reviews/mine').get_json()
        self.assertEqual(len(mine['data']), 1)
        self.assertEqual(mine['data'][0]['key'], f'{ORDER_ID}::{MERCHANT_ID}')
        self.assertEqual(mine['data'][0]['user'], '202******8')
        self.assertTrue(mine['data'][0]['canEdit'])

        public = self.client.get(f'/api/reviews/merchant/{MERCHANT_ID}').get_json()
        self.assertEqual(public['reviews'][0]['user'], '202******8')

        # 重复提交是修改，不会产生第二条评价
        again = self.post_review(merchantRating=3, content='修改后的评价')
        self.assertEqual(again.status_code, 200)
        mine = self.client.get('/api/reviews/mine').get_json()
        self.assertEqual(len(mine['data']), 1)
        self.assertEqual(mine['data'][0]['merchantRating'], 3)
        self.assertEqual(mine['data'][0]['content'], '修改后的评价')
        self.assertEqual(mine['data'][0]['editCount'], 1)
        self.assertFalse(mine['data'][0]['canEdit'])
        self.assertEqual(mine['data'][0]['remainingEdits'], 0)

        # 每条评价只能修改一次，第三次提交必须被拒绝
        third = self.post_review(content='第二次修改')
        self.assertEqual(third.status_code, 403)
        self.assertIn('1 次', third.get_json()['msg'])
        mine = self.client.get('/api/reviews/mine').get_json()
        self.assertEqual(mine['data'][0]['content'], '修改后的评价')

    def test_invalid_rating_and_content(self):
        self.login(STUDENT)
        self.assertEqual(self.post_review(merchantRating=0).status_code, 400)
        self.assertEqual(self.post_review(merchantRating=6).status_code, 400)
        self.assertEqual(self.post_review(riderRating=6).status_code, 400)
        self.assertEqual(self.post_review(content='啊' * 201).status_code, 400)

    def test_content_limit_200(self):
        self.login(STUDENT)
        resp = self.post_review(content='啊' * 200)
        self.assertEqual(resp.status_code, 200)
        mine = self.client.get('/api/reviews/mine').get_json()
        self.assertEqual(len(mine['data'][0]['content']), 200)

    def test_cannot_edit_after_two_hours(self):
        old_time = (datetime.now() - timedelta(hours=3)).strftime('%Y-%m-%d %H:%M:%S')
        _write(REVIEWS_FILE, [{
            'id': 'RVOLD',
            'orderId': ORDER_ID,
            'merchantId': MERCHANT_ID,
            'merchantName': MERCHANT_NAME,
            'userId': STUDENT,
            'userName': '芙宁娜',
            'riderId': RIDER,
            'merchantRating': 4,
            'riderRating': 4,
            'content': '旧评价',
            'tags': [],
            'anonymous': False,
            'createTime': old_time,
            'updateTime': old_time,
        }])
        self.login(STUDENT)
        mine = self.client.get('/api/reviews/mine').get_json()
        self.assertFalse(mine['data'][0]['canEdit'])

        resp = self.post_review(content='尝试修改')
        self.assertEqual(resp.status_code, 403)
        self.assertIn('2 小时', resp.get_json()['msg'])

    def test_merchant_summary_and_rate(self):
        before = next(m for m in _read(MERCHANTS_FILE) if m.get('id') == MERCHANT_ID)
        base_rate = float(before.get('rate', 0) or 0)
        self.login(STUDENT)
        self.post_review(merchantRating=5, anonymous=True)

        summary = self.client.get(f'/api/reviews/merchant/{MERCHANT_ID}').get_json()
        self.assertEqual(summary['summary']['count'], 1)
        self.assertEqual(summary['summary']['average'], 5.0)
        self.assertEqual(summary['reviews'][0]['user'], '匿名用户')

        after = next(m for m in _read(MERCHANTS_FILE) if m.get('id') == MERCHANT_ID)
        expected = round((base_rate * 20 + 5) / 21, 2)
        self.assertAlmostEqual(after['rate'], expected, places=2)
        self.assertEqual(after['reviewCount'], 1)

    def test_new_merchant_first_review_sets_rate(self):
        _write(MENUS_FILE, [self._order(
            merchantid='3006', merchantname='星湖园家宴',
        )])
        self.login(STUDENT)
        resp = self.client.post(f'/api/reviews/order/{ORDER_ID}', json={
            'merchantId': '3006',
            'merchantRating': 5,
            'content': '新店很好吃',
        })
        self.assertEqual(resp.status_code, 200, resp.get_json())

        after = next(m for m in _read(MERCHANTS_FILE) if str(m.get('id')) == '3006')
        self.assertEqual(after['rate'], 5.0)
        self.assertEqual(after['reviewCount'], 1)

    def test_rider_rating_updated(self):
        before = next(r for r in _read(DELIVERY_FILE) if str(r.get('id')) == RIDER)
        base_rating = float(before.get('rating', 5) or 5)
        base_count = max(10, int(before.get('deliveredCount', 0) or 0))

        self.login(STUDENT)
        self.post_review(riderRating=4)

        rider = self.client.get(f'/api/reviews/rider/{RIDER}').get_json()
        self.assertEqual(rider['summary']['count'], 1)
        self.assertEqual(rider['summary']['average'], 4.0)

        after = next(r for r in _read(DELIVERY_FILE) if str(r.get('id')) == RIDER)
        expected = round((base_rating * base_count + 4) / (base_count + 1), 2)
        self.assertAlmostEqual(after['rating'], expected, places=2)

    def test_secondhand_completed_order_can_review(self):
        _write(MENUS_FILE, [])
        _write(SECONDHAND_FILE, [{
            'orderId': 'SH20261226120000123',
            'buyerId': STUDENT,
            'sellerId': RIDER,
            'sellerName': '闲置物品出售',
            'status': 'completed',
            'buyerConfirmed': True,
            'sellerConfirmed': True,
            'deliveryStatus': 'self_arranged',
        }])
        self.login(STUDENT)
        resp = self.client.post('/api/reviews/order/SH20261226120000123', json={
            'merchantId': RIDER,
            'merchantRating': 5,
            'riderRating': 0,
            'content': '交易顺利',
            'tags': ['会回购'],
        })
        self.assertEqual(resp.status_code, 200, resp.get_json())

    def test_reviews_page_permission(self):
        self.login(STUDENT)
        self.assertEqual(self.client.get('/MyReviews').status_code, 200)
        self.assertEqual(self.client.get('/MerchantReviews').status_code, 302)

        self.login('1001', roles=('merchant',))
        self.assertEqual(self.client.get('/MyReviews').status_code, 302)
        self.assertEqual(self.client.get('/MerchantReviews').status_code, 200)


if __name__ == '__main__':
    unittest.main()
