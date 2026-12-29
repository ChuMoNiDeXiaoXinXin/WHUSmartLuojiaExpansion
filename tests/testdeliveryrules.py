# -*- coding: utf-8 -*-
"""配送距离与加时规则测试。

- 步行最远 1 公里，取消学部限制；
- 骑行跨学部 1.6 公里；
- 同部门骑行超过 1.6 公里加时 5 分钟；
- 同一目的地多单的加时只加一次，取中位数并向上取整。
"""
import sys
import unittest

from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from DataProcess import DeliveryAlgorithm as algorithm  # noqa: E402
from DataProcess import mapprocess  # noqa: E402


class DeliveryDistanceTestCase(unittest.TestCase):
    def order(self, shop, dest, order_id='OD1'):
        return {'orderId': order_id, 'shopAddr': shop, 'address': dest}

    def test_base_delivery_time_is_twelve_minutes(self):
        for mode in ('walk', 'ride'):
            minutes, units, capped = algorithm.distance_minutes(100, mode)
            self.assertEqual(units, 1)
            self.assertEqual(minutes, 12)
            self.assertEqual(capped, 100)
        # 其余规则继续生效：200 米以上骑行 +1、步行 +3
        self.assertEqual(algorithm.distance_minutes(400, 'ride')[0], 13)
        self.assertEqual(algorithm.distance_minutes(400, 'walk')[0], 15)

    def test_walking_over_one_km_rejected(self):
        rider = {'vehicle': '步行'}
        order = self.order('文理学部桂园食堂', '文理学部枫园3舍')
        with patch.object(mapprocess, 'route_distance_between_addresses',
                          return_value=1100):
            with self.assertRaises(algorithm.DeliveryAlgorithmError):
                algorithm._order_minutes_detail(order, rider, strict=True)

    def test_walking_under_one_km_cross_area_allowed(self):
        rider = {'vehicle': '步行'}
        order = self.order('文理学部桂园食堂', '工学部3舍')
        with patch.object(mapprocess, 'route_distance_between_addresses',
                          return_value=900):
            detail = algorithm._order_minutes_detail(order, rider, strict=True)
        self.assertFalse(detail['walkingRestricted'])
        self.assertEqual(detail['crossAreaMinutes'], 0)

    def test_riding_same_area_over_1_6_km_adds_five_minutes(self):
        rider = {'vehicle': '电动车'}
        order = self.order('文理学部桂园食堂', '文理学部枫园3舍')
        with patch.object(mapprocess, 'route_distance_between_addresses',
                          return_value=1800):
            detail = algorithm._order_minutes_detail(order, rider)
        self.assertEqual(detail['sameAreaOversizeMinutes'], 5)
        self.assertEqual(detail['distanceCappedMeters'], 1600)

    def test_riding_cross_area_uses_cross_minutes(self):
        rider = {'vehicle': '电动车'}
        order = self.order('文理学部桂园食堂', '工学部3舍')
        with patch.object(mapprocess, 'route_distance_between_addresses',
                          return_value=1800):
            detail = algorithm._order_minutes_detail(order, rider)
        self.assertGreater(detail['crossAreaMinutes'], 0)
        self.assertEqual(detail['sameAreaOversizeMinutes'], 0)
        self.assertGreaterEqual(detail['minutes'], detail['crossAreaMinutes'])

    def test_same_destination_rule_is_disabled(self):
        rider = {'vehicle': '电动车'}
        orders = [
            self.order('文理学部桂园食堂', '文理学部枫园3舍', 'OD1'),
            self.order('工学部田园食堂', '文理学部枫园3舍', 'OD2'),
        ]
        with patch.object(mapprocess, 'route_distance_between_addresses',
                          return_value=1800):
            result = algorithm.estimate_batch(
                orders, rider, weather={'extraMinutes': 0})
        # 不再合并同目的地：每单一条汇总，且没有同目的地减时
        self.assertEqual(len(result['groups']), 2)
        for group in result['groups']:
            self.assertEqual(group['count'], 1)
            self.assertEqual(group['sameDestinationReduction'], 0)
        self.assertEqual(
            round(sum(g['groupMinutes'] for g in result['groups']), 1),
            result['totalMinutes'])

    def test_peak_base_extra_is_30_per_order(self):
        rider = {'vehicle': '电动车'}
        order = self.order('文理学部桂园食堂', '文理学部枫园3舍')
        with patch.object(mapprocess, 'route_distance_between_addresses',
                          return_value=400):
            normal = algorithm.estimate_batch(
                [order], rider, weather={'extraMinutes': 0},
                start_time=datetime(2026, 12, 28, 15, 0))
            peak = algorithm.estimate_batch(
                [order], rider, weather={'extraMinutes': 0},
                start_time=datetime(2026, 12, 28, 12, 0))
        self.assertEqual(normal['groups'][0]['peakExtraMinutes'], 0)
        self.assertEqual(peak['groups'][0]['peakExtraMinutes'], 30)
        self.assertGreater(peak['totalMinutes'], normal['totalMinutes'])

    def test_walk_accept_check_does_not_block_cross_area(self):
        rider = {'vehicle': '步行', 'maxOrders': 5}
        order = {'shopAddr': '文理学部桂园食堂', 'address': '工学部3舍',
                 'merchantId': '3001'}
        with patch.object(mapprocess, 'route_distance_between_addresses',
                          return_value=800):
            plan = algorithm.check_accept_order(rider, order, ongoing_orders=[])
        self.assertIn('batch', plan)
        self.assertEqual(plan['crossArea'], True)


if __name__ == '__main__':
    unittest.main()
