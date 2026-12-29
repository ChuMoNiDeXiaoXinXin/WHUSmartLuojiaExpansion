# -*- coding: utf-8 -*-
"""订单状态机与打印脱敏测试。"""
import sys
import unittest

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from DataProcess import orderstatus  # noqa: E402


class OrderStatusTestCase(unittest.TestCase):
    def test_mask_name(self):
        self.assertEqual(orderstatus.mask_name('王茜'), '王*')
        self.assertEqual(orderstatus.mask_name('王宝强'), '王*强')
        self.assertEqual(orderstatus.mask_name('王茜茜'), '王*茜')
        self.assertEqual(orderstatus.mask_name(''), '同学')

    def test_mask_phone(self):
        self.assertEqual(orderstatus.mask_phone('13512344673'), '135****4673')
        self.assertEqual(orderstatus.mask_phone('135-1234-4673'),
                         '135****4673')
        self.assertEqual(orderstatus.mask_phone(''), '')

    def test_full_flow_transitions(self):
        flow = [
            orderstatus.STATUS_WAITING,
            orderstatus.STATUS_PREPARING,
            orderstatus.STATUS_WAITING_RIDER,
            orderstatus.STATUS_DELIVERING,
            orderstatus.STATUS_DONE,
        ]
        for old, new in zip(flow, flow[1:]):
            self.assertTrue(orderstatus.can_transition(old, new),
                            '%s -> %s' % (old, new))
        self.assertTrue(orderstatus.can_transition(
            orderstatus.STATUS_WAITING, orderstatus.STATUS_REJECTED))
        self.assertTrue(orderstatus.can_transition(
            orderstatus.STATUS_DELIVERING, orderstatus.STATUS_FAILED))
        self.assertFalse(orderstatus.can_transition(
            orderstatus.STATUS_DONE, orderstatus.STATUS_DELIVERING))

    def test_normalize_legacy_statuses(self):
        self.assertEqual(orderstatus.normalize_status(
            {'status': '商家已接单', 'riderId': ''}),
            orderstatus.STATUS_PREPARING)
        self.assertEqual(orderstatus.normalize_status(
            {'status': '商家已接单', 'riderId': 'R1'}),
            orderstatus.STATUS_DELIVERING)
        self.assertEqual(orderstatus.normalize_status(
            {'status': '商家制作中', 'deliveryStatus': 'delivered'}),
            orderstatus.STATUS_DONE)
        self.assertEqual(orderstatus.normalize_status(
            {'status': '运输中', 'deliveryStatus': 'failed'}),
            orderstatus.STATUS_FAILED)

    def test_merchant_view(self):
        self.assertEqual(orderstatus.merchant_view(
            orderstatus.STATUS_WAITING), 'new')
        self.assertEqual(orderstatus.merchant_view(
            orderstatus.STATUS_DELIVERING), 'preparing')
        self.assertEqual(orderstatus.merchant_view(
            orderstatus.STATUS_REJECTED), 'cancelled')


if __name__ == '__main__':
    unittest.main()
