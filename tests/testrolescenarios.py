# -*- coding: utf-8 -*-
"""11 种角色组合的分角色流程测试。

8 种学生组合（学生分别叠加商家、配送员、管理员的所有组合）
+ 仅商家 + 仅配送员 + 仅管理员，共 11 种情况。
每种情况验证登录落点、各端首页、我的页面与核心接口。
"""
import json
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
from DataProcess import DeliveryData  # noqa: E402
from DataProcess import UsersforMerchants  # noqa: E402
from DataProcess import UsersforDelivery  # noqa: E402


COMBOS = [
    (['student'], '学生'),
    (['student', 'merchant'], '学生+商家'),
    (['student', 'delivery'], '学生+配送员'),
    (['student', 'admin'], '学生+管理员'),
    (['student', 'merchant', 'delivery'], '学生+商家+配送员'),
    (['student', 'merchant', 'admin'], '学生+商家+管理员'),
    (['student', 'delivery', 'admin'], '学生+配送员+管理员'),
    (['student', 'merchant', 'delivery', 'admin'], '学生+商家+配送员+管理员'),
    (['merchant'], '仅商家'),
    (['delivery'], '仅配送员'),
    (['admin'], '仅管理员'),
]


class RoleScenarioTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.old = {
            'app_users': app_module.USERS_FILE,
            'um_users': UsersforMerchants.USERS_FILE,
            'um_merchants': UsersforMerchants.MERCHANTS_FILE,
            'd_users': DeliveryData.USERS_FILE,
            'd_file': DeliveryData.DELIVERY_FILE,
            'ud_users': UsersforDelivery.USERS_FILE,
        }
        app_module.USERS_FILE = root / 'users.json'
        UsersforMerchants.USERS_FILE = root / 'users.json'
        UsersforMerchants.MERCHANTS_FILE = root / 'Merchants.json'
        UsersforDelivery.USERS_FILE = root / 'users.json'
        DeliveryData.USERS_FILE = root / 'users.json'
        DeliveryData.DELIVERY_FILE = root / 'Delivery.json'

        self.users = []
        self.merchants = []
        for index, (roles, label) in enumerate(COMBOS):
            if 'student' in roles:
                uid = '20260000%05d' % index
            elif roles == ['merchant']:
                uid = '3001'
            elif roles == ['delivery']:
                uid = '000001'
            else:
                uid = '20260001%03d' % index
            user = {
                'id': uid,
                'username': label,
                'deliveryname': label + '配送',
                'merchantname': label + '小店',
                'password': '123456',
                'roles': list(roles),
                'address': '文理学部3舍',
                'phone': '1350000%04d' % index,
                'deliveryInfo': {'area': '文理学部', 'vehicle': '电动车'},
            }
            self.users.append(user)
            if 'merchant' in roles:
                self.merchants.append({
                    'id': uid, 'merchantname': user['merchantname'],
                    'address': '文理学部3舍', 'category': '美食',
                    'rate': 4.5, 'sales': '10', 'businessStart': '00:00',
                    'businessEnd': '23:59',
                })
        app_module.USERS_FILE.write_text(
            json.dumps(self.users, ensure_ascii=False), encoding='utf-8')
        UsersforMerchants.MERCHANTS_FILE.write_text(
            json.dumps(self.merchants, ensure_ascii=False), encoding='utf-8')
        DeliveryData.DELIVERY_FILE.write_text('[]', encoding='utf-8')
        app_module.app.config['TESTING'] = True

    def tearDown(self):
        app_module.USERS_FILE = self.old['app_users']
        UsersforMerchants.USERS_FILE = self.old['um_users']
        UsersforMerchants.MERCHANTS_FILE = self.old['um_merchants']
        UsersforDelivery.USERS_FILE = self.old['ud_users']
        DeliveryData.USERS_FILE = self.old['d_users']
        DeliveryData.DELIVERY_FILE = self.old['d_file']
        self.tmp.cleanup()

    def test_all_eleven_role_combinations(self):
        self.assertEqual(len(COMBOS), 11)
        for user, (roles, label) in zip(self.users, COMBOS):
            client = app_module.app.test_client()
            with self.subTest(roles=roles):
                response = client.post('/login_submit', json={
                    'id': user['id'], 'password': '123456'})
                self.assertEqual(response.status_code, 200, label)
                body = response.get_json()
                self.assertTrue(body.get('success'))
                expected = '/smartcanteenIndex' if 'student' in roles else {
                    'merchant': '/merchantIndex',
                    'delivery': '/deliveryIndex',
                    'admin': '/adminIndex',
                }[roles[0]]
                self.assertEqual(body['redirect'], expected)

                # 当前角色首页与「我的」页面
                self.assertNotEqual(client.get(expected).status_code, 500)
                profile = '/Student' if 'student' in roles else {
                    'merchant': '/Merchant',
                    'delivery': '/Delivery',
                    'admin': '/adminIndex',
                }[roles[0]]
                self.assertEqual(client.get(profile).status_code, 200)

                # 学生账号可切换到其余身份，并进入对应端
                if 'student' in roles:
                    for role in roles:
                        if role == 'student':
                            continue
                        switch = client.post('/api/switch_role',
                                             json={'role': role})
                        self.assertEqual(switch.status_code, 200,
                                         '%s 切换到 %s' % (label, role))
                        target = switch.get_json()['redirect']
                        self.assertNotEqual(client.get(target).status_code, 500)
                        self.assertEqual(client.get({
                            'merchant': '/Merchant',
                            'delivery': '/Delivery',
                            'admin': '/adminIndex',
                        }[role]).status_code, 200)

                # 核心接口按角色可用
                checks = []
                if 'student' in roles:
                    checks.append(('/api/student/merchants', 200))
                if 'merchant' in roles:
                    checks.append(('/api/merchant/shop', 200))
                if 'delivery' in roles:
                    checks.append(('/api/delivery/status', 200))
                if 'admin' in roles:
                    checks.append(('/api/admin/stats', 200))
                for path, status in checks:
                    # 组合账号当前角色可能已切换，先切回目标角色
                    if 'student' in roles and path.startswith('/api/merchant'):
                        client.post('/api/switch_role', json={'role': 'merchant'})
                    elif 'student' in roles and path.startswith('/api/delivery'):
                        client.post('/api/switch_role', json={'role': 'delivery'})
                    elif 'student' in roles and path.startswith('/api/admin'):
                        client.post('/api/switch_role', json={'role': 'admin'})
                    self.assertEqual(client.get(path).status_code, status,
                                     '%s %s' % (label, path))


if __name__ == '__main__':
    unittest.main()
