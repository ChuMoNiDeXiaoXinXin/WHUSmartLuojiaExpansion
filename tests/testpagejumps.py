# -*- coding: utf-8 -*-
"""页面跳转与角色入口检查。

使用 Flask 测试客户端逐页访问学生端、商家端、配送端、管理员端和闲置商家端
主要页面，确保没有 500，并验证身份切换后的实际跳转目标。
"""
import os
import sys
import tempfile
import unittest

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault('WEATHER_DISABLE_NETWORK', '1')

import app as app_module  # noqa: E402
from DataProcess import weather  # noqa: E402


class PageJumpTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app_module.app.config['TESTING'] = True
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old_weather_file = weather.WEATHER_FILE
        cls.old_network = weather.NETWORK_DISABLED
        weather.WEATHER_FILE = Path(cls.tmp.name) / 'DeliveryWeather.json'
        weather.NETWORK_DISABLED = True

    @classmethod
    def tearDownClass(cls):
        weather.WEATHER_FILE = cls.old_weather_file
        weather.NETWORK_DISABLED = cls.old_network
        cls.tmp.cleanup()

    def setUp(self):
        self.client = app_module.app.test_client()

    def login(self, uid, password):
        return self.client.post('/login_submit', json={
            'id': uid, 'password': password})

    def assert_pages(self, paths):
        for path in paths:
            response = self.client.get(path)
            self.assertNotEqual(response.status_code, 500,
                                '%s 返回 500' % path)
            self.assertIn(response.status_code, (200, 302, 308),
                          '%s 返回 %s' % (path, response.status_code))

    def test_public_pages(self):
        self.assertIn(self.client.get('/login').status_code, (200, 302))
        self.assertIn(self.client.get('/register').status_code, (200, 302))
        self.assertIn(self.client.get('/get-agreements/merchant').status_code, (200, 302))
        self.assertIn(self.client.get('/get-join-agreements/delivery').status_code, (200, 302))

    def test_student_pages(self):
        self.assertEqual(self.login('2020312119038', 'abcdef').status_code, 200)
        self.assert_pages([
            '/smartcanteenIndex', '/Student', '/MyAddress', '/MyMenu',
            '/ShoppingCar', '/MyReviews', '/allmerchants', '/AllIdleItems',
            '/search', '/ChoosetheMerchant', '/menu/3001', '/LuoJiaTime',
            '/Topup', '/CardAccount', '/ModifyNickname', '/ModifyPassword',
            '/MyBill', '/MyAppeals', '/JointoMerchant', '/JointoDelivery',
            '/Messages', '/api/student/merchants', '/api/weather/summary',
        ])

    def test_merchant_pages(self):
        self.assertEqual(self.login('3003', '123456').status_code, 200)
        self.assert_pages([
            '/merchantIndex', '/Merchant', '/MerchantSettings', '/Makeorders',
            '/TakeOrders', '/Merchantdata', '/MerchantBill',
            '/WithdrawFundsforMerchant', '/MerchantReviews', '/MerchantMessage',
            '/Messages', '/api/merchant/shop', '/api/merchant/orders',
            '/MerchantIndex2', '/Merchant2', '/ProductManagement2',
            '/TakeOrders2', '/MakeOrders2', '/Messege2', '/Appeal2',
        ])

    def test_delivery_pages(self):
        self.assertEqual(self.login('000001', '123456').status_code, 200)
        self.assert_pages([
            '/deliveryIndex', '/Delivery', '/Revenue', '/DeliveryMessage',
            '/Changes', '/Messages', '/MyAppeals', '/ModifyPassword',
            '/api/delivery/status', '/api/delivery/available',
            '/api/delivery/ongoing', '/api/delivery/orders',
        ])

    def test_admin_pages(self):
        self.assertEqual(self.login('2019602112506', '123456').status_code, 200)
        switched = self.client.post('/api/switch_role', json={'role': 'admin'})
        self.assertEqual(switched.status_code, 200)
        self.assertEqual(switched.get_json()['redirect'], '/adminIndex')
        self.assert_pages([
            '/adminIndex', '/Admin/AppealDesk', '/Admin/AppealEffects',
            '/Admin/DeliveryWeather', '/api/admin/stats', '/api/admin/riders',
            '/api/admin/orders', '/api/admin/dispatch',
        ])

    def test_role_switch_targets(self):
        self.login('2019602112506', '123456')
        expected = {
            'student': '/smartcanteenIndex',
            'merchant': '/MerchantIndex2',
            'delivery': '/deliveryIndex',
            'admin': '/adminIndex',
        }
        for role, target in expected.items():
            response = self.client.post('/api/switch_role', json={'role': role})
            self.assertEqual(response.status_code, 200, role)
            self.assertEqual(response.get_json()['redirect'], target)
            self.assertNotEqual(self.client.get(target).status_code, 500)


if __name__ == '__main__':
    unittest.main()
