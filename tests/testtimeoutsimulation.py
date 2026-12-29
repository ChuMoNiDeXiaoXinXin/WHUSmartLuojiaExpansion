# -*- coding: utf-8 -*-
"""超时机制模拟测试。

随机生成 300 个订单，其中包含：
- 多个相同路线订单；
- 随机集中在一段 20 分钟内的订单；
- 20～30 名配送员。

验证：
- 每天前 3 个“超时不超过 3 分钟”的订单免罚且不计入超时单；
- 超时超过 3 分钟的订单降低评分；
- 一天累计 4 单超时后，从次日起连续 7 天降低派单权重，可叠加。
"""
import json
import random
import sys
import tempfile
import unittest

from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from DataProcess import DeliveryData  # noqa: E402


class TimeoutSimulationTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.old_delivery = DeliveryData.DELIVERY_FILE
        self.old_users = DeliveryData.USERS_FILE
        DeliveryData.DELIVERY_FILE = root / 'Delivery.json'
        DeliveryData.USERS_FILE = root / 'users.json'
        DeliveryData.USERS_FILE.write_text('[]', encoding='utf-8')

        self.rider_count = random.Random(20261227).randint(20, 30)
        self.riders = []
        for index in range(self.rider_count):
            self.riders.append({
                'id': 'R%02d' % index,
                'deliveryname': '配送员%d' % index,
                'vehicle': '电动车',
                'area': '文理学部',
                'status': '空闲',
                'online': True,
                'onlineHours': 5.2,
                'onTimeRate': 100.0,
                'rating': 5.0,
                'maxOrders': 5,
                'deliveredCount': 0,
                'createTime': '2026-12-27 07:00:00',
                'updateTime': '2026-12-27 07:00:00',
            })
        DeliveryData.save_riders(self.riders)

    def tearDown(self):
        DeliveryData.DELIVERY_FILE = self.old_delivery
        DeliveryData.USERS_FILE = self.old_users
        self.tmp.cleanup()

    def _build_orders(self):
        rng = random.Random(20261227)
        day = datetime(2026, 12, 27, 7, 0, 0)
        routes = [
            ('文理学部桂园食堂', '文理学部枫园3舍'),
            ('工学部田园食堂', '工学部3舍'),
            ('信息学部三食堂', '信息学部2舍'),
            ('医学部21舍', '医学部3舍'),
            ('文理学部梅园食堂', '文理学部桂园3舍'),
            ('信息学部星湖园', '信息学部4舍'),
        ]
        hot_routes = routes[:4]
        peak_start = day + timedelta(minutes=rng.randint(60, 14 * 60))
        peak_end = peak_start + timedelta(minutes=20)

        orders = []
        for index in range(300):
            # 约 80 单集中在一个随机 20 分钟窗口
            if index < 80:
                create = peak_start + timedelta(
                    seconds=rng.randint(0, 20 * 60 - 1))
            else:
                create = day + timedelta(minutes=rng.randint(0, 15 * 60))
            # 约 60% 的订单落在少数热门路线，形成多单同路线
            if rng.random() < 0.6:
                route = rng.choice(hot_routes)
            else:
                route = rng.choice(routes)
            promised = rng.randint(15, 40)
            actual = promised + rng.randint(-10, 20)
            late = max(0, actual - promised)
            rider = rng.choice(self.riders)
            orders.append({
                'orderId': 'OD%03d' % index,
                'riderId': rider['id'],
                'route': route,
                'createTime': create.strftime('%Y-%m-%d %H:%M:%S'),
                'estimatedArrivalAt': (create + timedelta(minutes=promised)
                                       ).strftime('%Y-%m-%d %H:%M:%S'),
                'deliveredAt': (create + timedelta(minutes=actual)
                                ).strftime('%Y-%m-%d %H:%M:%S'),
                'lateMinutes': late,
            })
        return orders, peak_start, peak_end

    def test_300_random_orders_with_same_routes_and_20min_cluster(self):
        orders, peak_start, peak_end = self._build_orders()
        self.assertEqual(len(orders), 300)
        self.assertGreaterEqual(self.rider_count, 20)
        self.assertLessEqual(self.rider_count, 30)

        # 同一路线 / 同一目的地的订单确实存在多单
        route_counts = Counter(o['route'] for o in orders)
        self.assertGreater(max(route_counts.values()), 30)
        # 集中时间段内至少 80 单
        peak_orders = [
            o for o in orders
            if peak_start <= datetime.strptime(o['createTime'], '%Y-%m-%d %H:%M:%S') <= peak_end
        ]
        self.assertGreaterEqual(len(peak_orders), 80)

        results = []
        for order in orders:
            result = DeliveryData.record_timeout(
                order['riderId'], order['lateMinutes'], order['orderId'],
                datetime.strptime(order['deliveredAt'], '%Y-%m-%d %H:%M:%S'),
            )
            results.append((order, result))

        riders = {r['id']: r for r in DeliveryData.sync_riders()}
        exempted = Counter()
        over3 = Counter()
        counted = Counter()
        for order, result in results:
            rid = order['riderId']
            if result.get('exempted'):
                exempted[rid] += 1
            if order['lateMinutes'] > 3:
                over3[rid] += 1
            if result.get('counted'):
                counted[rid] += 1

        for rid, count in exempted.items():
            self.assertLessEqual(count, 3, '免罚订单不能超过每天 3 单')

        for rid, count in over3.items():
            stats = riders[rid]['timeoutHistory']['2026-12-27']
            self.assertEqual(stats['over3'], count)

        penalized = [rid for rid, count in counted.items() if count >= 4]
        self.assertTrue(penalized, '应至少有配送员当天累计 4 单超时')
        for rid in penalized:
            history = riders[rid]['timeoutHistory']['2026-12-27']
            self.assertGreaterEqual(history['counted'], 4)
            self.assertEqual(len(riders[rid].get('dispatchPenalties') or []), 1)
            weight = DeliveryData.dispatch_weight_factor(
                riders[rid], datetime(2026, 12, 28, 12, 0, 0))
            self.assertLess(weight, 1.0)
            self.assertLess(riders[rid]['rating'], 5.0)

        # 处罚叠加：同一配送员第二天再累计 4 单超时
        target = penalized[0]
        next_day = datetime(2026, 12, 28, 12, 0, 0)
        for index in range(4):
            DeliveryData.record_timeout(target, 8 + index, 'ODX%d' % index,
                                        next_day)
        updated = next(iter([r for r in DeliveryData.sync_riders()
                             if r['id'] == target]))
        self.assertEqual(len(updated.get('dispatchPenalties') or []), 2)
        weight_day3 = DeliveryData.dispatch_weight_factor(
            updated, datetime(2026, 12, 29, 12, 0, 0))
        weight_day1 = DeliveryData.dispatch_weight_factor(
            riders[target], datetime(2026, 12, 28, 12, 0, 0))
        self.assertLess(weight_day3, weight_day1)

    def test_three_exempt_orders_do_not_count(self):
        now = datetime(2026, 12, 27, 12, 0, 0)
        for index in range(3):
            result = DeliveryData.record_timeout(
                'R00', 2.5, 'OD%d' % index, now)
            self.assertTrue(result['exempted'])
            self.assertFalse(result['counted'])
        fourth = DeliveryData.record_timeout('R00', 2.5, 'OD3', now)
        self.assertTrue(fourth['counted'])
        rider = next(r for r in DeliveryData.sync_riders() if r['id'] == 'R00')
        self.assertEqual(rider['timeoutHistory']['2026-12-27']['exempted'], 3)
        self.assertEqual(rider['timeoutHistory']['2026-12-27']['counted'], 1)


if __name__ == '__main__':
    unittest.main()
