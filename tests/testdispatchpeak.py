# -*- coding: utf-8 -*-
"""Dispatch 高峰期适配模拟测试。

场景：
- 500 个随机时间订单；
- 50 条路线，每条路线 10 单（满足“同一路线不超过 10 单”）；
- 246 单落在午高峰 11:35～12:40 / 晚高峰 17:00～18:00；
- 200 名配送员，随机上线 / 下线；
- 高峰时段每单 +30 分钟，并计入承诺送达时间；
- 高峰单批次最多 1 单，平峰单批次最多 2 单；
- 验证计入超时订单比例和触发降权配送员比例均不超过 1%。
"""
import random
import sys
import unittest

from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from DataProcess import Dispatch  # noqa: E402
from DataProcess import mapprocess  # noqa: E402


class DispatchPeakTestCase(unittest.TestCase):
    def _build(self, rider_count=200):
        route_rng = random.Random(20261228)
        day = datetime(2026, 12, 28, 7, 0, 0)
        centers = list(mapprocess.AREA_CENTERS.values())

        routes = []
        for index in range(50):
            center = centers[index % len(centers)]
            pickup = (center[0] + route_rng.uniform(-0.002, 0.002),
                      center[1] + route_rng.uniform(-0.002, 0.002))
            drop = (center[0] + route_rng.uniform(-0.002, 0.002),
                    center[1] + route_rng.uniform(-0.002, 0.002))
            routes.append((pickup, drop))

        # 订单单独使用固定随机种子，保证只改变配送员数量时订单不变化
        order_rng = random.Random(20261228)
        orders = []
        for route_index in range(50):
            if route_index < 20:
                peak_start = (day + timedelta(hours=4, minutes=35)
                              if route_index % 2 == 0
                              else day + timedelta(hours=10))
                cluster = peak_start + timedelta(
                    minutes=order_rng.randint(0, 45))
            else:
                cluster = day + timedelta(
                    minutes=order_rng.randint(0, 840))
            for index in range(10):
                create = cluster + timedelta(
                    seconds=order_rng.randint(0, 1199))
                pickup, drop = routes[route_index]
                orders.append({
                    'id': 'R%02d_%d' % (route_index, index),
                    'orderId': 'OD%04d' % (route_index * 10 + index),
                    'source': 'menu',
                    'buyerId': 'B%d' % (route_index * 10 + index),
                    'merchantId': 'M%d' % (route_index * 10 + index),
                    'pickupAddress': 'P',
                    'dropAddress': 'D',
                    'pickup': pickup,
                    'drop': drop,
                    'createTime': create.strftime('%Y-%m-%d %H:%M:%S'),
                    'deadline': (create + timedelta(
                        minutes=90 + (30 if Dispatch.is_peak_time(create) else 0))
                    ).strftime('%Y-%m-%d %H:%M:%S'),
                    'volume': 1,
                    'create': create,
                    'route': route_index,
                })

        rider_rng = random.Random(20261229)
        riders = []
        for index in range(rider_count):
            start = day + timedelta(minutes=rider_rng.randint(0, 600))
            end = min(day + timedelta(minutes=900),
                      start + timedelta(
                          minutes=rider_rng.randint(180, 480)))
            riders.append({
                'id': 'D%03d' % index,
                'name': '配送员%d' % index,
                'vehicle': '电动车',
                'area': '校园',
                'online': True,
                'status': '空闲',
                'maxOrders': 8,
                'rating': 5.0,
                'onTimeRate': 100.0,
                'position': centers[index % len(centers)],
                'window': (start, end),
                'trips': 0,
            })

        return orders, riders

    def test_peak_dispatch_with_500_orders_and_200_riders(self):
        orders, riders = self._build(200)
        self.assertEqual(len(orders), 500)
        self.assertEqual(len(riders), 200)

        groups = {}
        for order in orders:
            groups.setdefault(order['route'], []).append(order)
        self.assertEqual(len(groups), 50)
        self.assertLessEqual(max(len(rows) for rows in groups.values()), 10)
        self.assertEqual(sum(len(rows) for rows in groups.values()), 500)

        peak_orders = [o for o in orders if Dispatch.is_peak_time(o['create'])]
        self.assertGreater(len(peak_orders), 100)
        # 午高峰和晚高峰权重确实高于平峰
        self.assertEqual(
            Dispatch.adaptive_weights(datetime(2026, 12, 28, 12, 0)),
            Dispatch.PEAK_WEIGHTS)
        self.assertEqual(
            Dispatch.adaptive_weights(datetime(2026, 12, 28, 15, 0)),
            Dispatch.DEFAULT_WEIGHTS)
        self.assertEqual(Dispatch.peak_extra_minutes(1), 30)
        self.assertEqual(Dispatch.peak_extra_minutes(4), 120)
        self.assertEqual(Dispatch.MAX_BATCH_ORDERS, 2)
        self.assertEqual(Dispatch.PEAK_MAX_BATCH_ORDERS, 1)

        chunks = []
        for rows in groups.values():
            rows.sort(key=lambda o: o['create'])
            cap = (Dispatch.PEAK_MAX_BATCH_ORDERS
                   if Dispatch.is_peak_time(rows[0]['create'])
                   else Dispatch.MAX_BATCH_ORDERS)
            for index in range(0, len(rows), cap):
                chunks.append(rows[index:index + cap])
        chunks.sort(key=lambda chunk: chunk[0]['create'])

        assigned = 0
        unassigned = 0
        late_minutes = []
        peak_late_minutes = []
        peak_chunks = 0
        peak_extra_total = 0
        online_counts = []
        order_late = {}
        order_eta = {}

        for chunk in chunks:
            start = chunk[0]['create']
            online = [r for r in riders
                      if r['window'][0] <= start <= r['window'][1]]
            online_counts.append(len(online))
            candidates = [r for r in online if len(chunk) <= r['maxOrders']]
            if not candidates:
                unassigned += len(chunk)
                continue
            # 只评估最近的 20 名在线配送员，并按已接单量做均衡
            pickup = chunk[0]['pickup']
            candidates.sort(key=lambda r: (
                (r['position'][0] - pickup[0]) ** 2
                + (r['position'][1] - pickup[1]) ** 2))
            candidates = candidates[:20]

            weights = Dispatch.adaptive_weights(start)
            best = None
            for rider in candidates:
                route = Dispatch._greedy_route(
                    chunk, rider['position'], rider['vehicle'])
                result = Dispatch.simulate_route(
                    route, rider['position'], rider['vehicle'],
                    now=start, weather={'extraMinutes': 0},
                    max_orders=rider['maxOrders'])
                if result is None:
                    continue
                late = result['lateMinutes']
                distance = result['distanceMeters']
                load = len(chunk)
                time_score = max(0.0, 1 - min(late, 60) / 60.0)
                distance_score = max(0.0, 1 - min(distance, 20000) / 20000.0)
                load_score = max(0.0, 1 - load / rider['maxOrders'])
                score = (weights['time'] * time_score
                         + weights['distance'] * distance_score
                         + weights['load'] * load_score
                         + weights['quality'] * (rider['rating'] / 5.0)
                         - 0.02 * rider['trips'])
                if best is None or score > best[0]:
                    best = (score, rider, result)

            if best is None:
                unassigned += len(chunk)
                continue

            _, rider, result = best
            rider['trips'] += 1
            for order in chunk:
                order['riderId'] = rider['id']
            assigned += len(chunk)
            late_minutes.append(result['lateMinutes'])
            for detail in result.get('details') or []:
                if detail.get('type') != 'dropoff':
                    continue
                order_id = str(detail.get('orderId') or '')
                order_late[order_id] = float(detail.get('lateMinutes') or 0)
                order_eta[order_id] = detail.get('eta') or ''
            if Dispatch.is_peak_time(start):
                peak_chunks += 1
                peak_late_minutes.append(result['lateMinutes'])
                peak_extra_total += result.get('peakExtraMinutes', 0)

        self.assertEqual(assigned + unassigned, 500)
        self.assertGreater(assigned, 450)
        self.assertGreater(peak_chunks, 0)
        self.assertGreater(peak_extra_total, 0)
        self.assertGreater(len(online_counts), 0)
        self.assertLess(min(online_counts), max(online_counts))

        # 按每单实际 ETA 统计超时，套用“每天前 3 单超时不超过 3 分钟免罚”的规则
        rider_of = {o['orderId']: o['riderId'] for o in orders}
        events = sorted(order_late.items(),
                        key=lambda item: (order_eta.get(item[0], ''), item[0]))
        exempted_by_rider = {}
        counted_by_rider = {}
        on_time = within3 = over3 = exempted = 0
        for order_id, late in events:
            rider_id = rider_of.get(order_id, '')
            if late <= 0:
                on_time += 1
                continue
            if late <= 3:
                used = exempted_by_rider.get(rider_id, 0)
                if used < 3:
                    exempted_by_rider[rider_id] = used + 1
                    exempted += 1
                    continue
                within3 += 1
            else:
                over3 += 1
            counted_by_rider[rider_id] = counted_by_rider.get(rider_id, 0) + 1

        self.assertGreater(on_time, 0)
        self.assertTrue(all(count <= 3 for count in exempted_by_rider.values()))
        self.assertEqual(len(order_late), 500)
        counted_orders = sum(counted_by_rider.values())
        penalty_riders = sum(1 for count in counted_by_rider.values() if count >= 4)
        self.assertLessEqual(counted_orders / 500.0, 0.01,
                             '计入超时订单比例应 <= 1%')
        self.assertLessEqual(penalty_riders / 200.0, 0.01,
                             '触发降权配送员比例应 <= 1%')

        # 高峰权重和高峰加时均已实际参与模拟
        self.assertGreaterEqual(
            sum(peak_late_minutes) / max(1, len(peak_late_minutes)),
            sum(late_minutes) / max(1, len(late_minutes)))
        used_riders = sum(1 for r in riders if r['trips'] > 0)
        self.assertGreater(used_riders, 80)
        self.assertLessEqual(max(r['trips'] for r in riders), 10)


if __name__ == '__main__':
    unittest.main()
