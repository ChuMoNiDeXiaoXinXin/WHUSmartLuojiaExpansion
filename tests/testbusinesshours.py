# -*- coding: utf-8 -*-
"""营业时间、预约时间与首页推荐过滤测试。"""
import json
import sys
import tempfile
import unittest

from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from DataProcess import businesshours  # noqa: E402
from DataProcess import recommandation  # noqa: E402


class BusinessHoursTestCase(unittest.TestCase):
    def test_default_hours_by_category(self):
        self.assertEqual(businesshours.get_hours({'category': '美食'}),
                         ('07:00', '22:30'))
        self.assertEqual(businesshours.get_hours({'category': '甜点饮品'}),
                         ('09:00', '23:00'))

    def test_is_open_normal_and_overnight(self):
        shop = {'businessStart': '07:00', 'businessEnd': '22:30'}
        self.assertTrue(businesshours.is_open(
            shop, datetime(2026, 12, 27, 12, 0)))
        self.assertFalse(businesshours.is_open(
            shop, datetime(2026, 12, 27, 23, 0)))
        overnight = {'businessStart': '20:00', 'businessEnd': '02:00'}
        self.assertTrue(businesshours.is_open(
            overnight, datetime(2026, 12, 27, 23, 0)))
        self.assertTrue(businesshours.is_open(
            overnight, datetime(2026, 12, 28, 1, 0)))
        self.assertFalse(businesshours.is_open(
            overnight, datetime(2026, 12, 28, 12, 0)))

    def test_validate_reservation(self):
        shop = {'businessStart': '07:00', 'businessEnd': '22:30'}
        ok, message, parsed = businesshours.validate_reservation(
            shop, '2026-12-28 12:00')
        self.assertTrue(ok, message)
        self.assertEqual(parsed.hour, 12)
        ok, message, _ = businesshours.validate_reservation(
            shop, '2026-12-28 23:30')
        self.assertFalse(ok)
        self.assertIn('营业时间', message)

    def test_reservation_slots_are_inside_hours(self):
        shop = {'businessStart': '09:00', 'businessEnd': '22:00'}
        slots = businesshours.reservation_slots(
            shop, datetime(2026, 12, 27, 8, 0), count=4)
        self.assertTrue(slots)
        for slot in slots:
            parsed = datetime.strptime(slot, '%Y-%m-%d %H:%M')
            self.assertTrue(businesshours.is_open(shop, parsed))

    def test_recommendation_only_returns_open_merchants(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'merchantrecommand.json'
            path.write_text(json.dumps([
                {'id': '3001', 'merchantname': '全天店',
                 'category': '美食', 'businessStart': '07:00',
                 'businessEnd': '22:30'},
                {'id': '3002', 'merchantname': '上午店',
                 'category': '美食', 'businessStart': '07:00',
                 'businessEnd': '10:00'},
            ], ensure_ascii=False), encoding='utf-8')
            origin = recommandation.NEW_RECOMMAND
            recommandation.NEW_RECOMMAND = str(path)
            try:
                noon = recommandation._read_recommendations(
                    datetime(2026, 12, 27, 12, 0))
                morning = recommandation._read_recommendations(
                    datetime(2026, 12, 27, 8, 0))
            finally:
                recommandation.NEW_RECOMMAND = origin
        self.assertEqual([m['id'] for m in noon], ['3001'])
        self.assertEqual([m['id'] for m in morning], ['3001', '3002'])
        self.assertTrue(noon[0]['isOpen'])
        self.assertIn('businessHours', noon[0])


if __name__ == '__main__':
    unittest.main()
