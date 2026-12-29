# -*- coding: utf-8 -*-
"""注册与加入商家 / 配送员流程测试。"""
import io
import json
import sys
import tempfile
import unittest
import uuid

from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flask import Flask  # noqa: E402

from DataProcess import DeliveryData  # noqa: E402
from DataProcess import register  # noqa: E402


PNG_BYTES = (b'\x89PNG\r\n\x1a\n' + b'0' * 64)


class RegistrationTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old = {
            'users': register.USERS_FILE,
            'merchants': register.MERCHANTS_FILE,
            'd_users': DeliveryData.USERS_FILE,
            'd_file': DeliveryData.DELIVERY_FILE,
        }
        register.USERS_FILE = self.root / 'users.json'
        register.MERCHANTS_FILE = self.root / 'Merchants.json'
        DeliveryData.USERS_FILE = register.USERS_FILE
        DeliveryData.DELIVERY_FILE = self.root / 'Delivery.json'
        register.USERS_FILE.write_text('[]', encoding='utf-8')
        register.MERCHANTS_FILE.write_text('[]', encoding='utf-8')

        self.app = Flask(__name__)
        self.app.secret_key = 'test'
        self.app.register_blueprint(register.register_bp)
        self.client = self.app.test_client()
        self.created_images = []

    def tearDown(self):
        register.USERS_FILE = self.old['users']
        register.MERCHANTS_FILE = self.old['merchants']
        DeliveryData.USERS_FILE = self.old['d_users']
        DeliveryData.DELIVERY_FILE = self.old['d_file']
        for path in self.created_images:
            try:
                Path(path).unlink()
            except OSError:
                pass
        self.tmp.cleanup()

    def _image(self, name):
        path = Path('static/Images') / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(PNG_BYTES)
        self.created_images.append(path)
        return io.BytesIO(PNG_BYTES)

    def test_register_merchant_and_delivery(self):
        name = 'testreg_%s' % uuid.uuid4().hex[:8]
        response = self.client.post('/register', data={
            'roles': 'merchant',
            'area': '1',
            'addressexpend': '3舍',
            'merchantname': '测试商家',
            'category': '0',
            'password': '123456',
            'phone': '13500001111',
            'merchantlogo': (self._image(name + '_logo.png'), 'logo.png'),
            'merchantimage': (self._image(name + '_big.png'), 'big.png'),
        }, content_type='multipart/form-data')
        body = response.get_json()
        self.assertTrue(body.get('success'), body)
        self.assertRegex(str(body['user_id']), r'^\d{4}$')

        response = self.client.post('/register', data={
            'roles': 'delivery',
            'deliveryname': '测试配送员',
            'deliveryInfo': json.dumps({'area': '1', 'vehicle': '电动车'}),
            'password': '123456',
            'phone': '13500002222',
            'avatar_emoji': '🙂',
        })
        body = response.get_json()
        self.assertTrue(body.get('success'), body)
        self.assertRegex(str(body['user_id']), r'^\d{6}$')

        users = json.loads(register.USERS_FILE.read_text(encoding='utf-8'))
        self.assertEqual(len(users), 2)
        self.assertEqual(users[0]['roles'], ['merchant'])
        self.assertEqual(users[1]['roles'], ['delivery'])

        # 上传的图片必须落在 static/Images 下，且路径分隔符跨平台一致（Linux 上反斜杠不是分隔符）
        logo_path = users[0]['merchantlogo']
        self.assertTrue(logo_path.startswith('static/Images/'), logo_path)
        self.assertNotIn('\\', logo_path)
        self.created_images.append(Path(logo_path))
        self.assertTrue(Path(logo_path).is_file(), logo_path)

        image_path = users[0]['merchantimage']
        self.assertTrue(image_path.startswith('static/Images/'), image_path)
        self.assertNotIn('\\', image_path)
        self.created_images.append(Path(image_path))
        self.assertTrue(Path(image_path).is_file(), image_path)

    def test_join_merchant_and_delivery_adds_roles_without_new_id(self):
        users = [{
            'id': '2020312119038', 'username': '测试学生',
            'password': 'abcdef', 'roles': ['student'],
            'address': '文理学部3舍', 'phone': '13500003333',
        }]
        register.USERS_FILE.write_text(
            json.dumps(users, ensure_ascii=False), encoding='utf-8')
        with self.client.session_transaction() as sess:
            sess['id'] = '2020312119038'
            sess['roles'] = ['student']

        with patch.object(register, '_save_join_image',
                          return_value='static/Images/fake.png'):
            response = self.client.post('/api/join_merchant', data={
                'merchantname': '学生闲置小店',
            }, content_type='multipart/form-data')
        self.assertTrue(response.get_json().get('success'), response.get_json())

        with self.client.session_transaction() as sess:
            sess['id'] = '2020312119038'
            sess['roles'] = ['student', 'merchant']
        response = self.client.post('/api/join_delivery', data={
            'area': '文理学部', 'vehicle': '电动车',
        })
        self.assertTrue(response.get_json().get('success'), response.get_json())

        saved = json.loads(register.USERS_FILE.read_text(encoding='utf-8'))[0]
        self.assertEqual(saved['id'], '2020312119038')
        self.assertIn('student', saved['roles'])
        self.assertIn('merchant', saved['roles'])
        self.assertIn('delivery', saved['roles'])
        self.assertEqual(len([u for u in json.loads(
            register.USERS_FILE.read_text(encoding='utf-8'))
            if u['id'] == '2020312119038']), 1)

        merchants = json.loads(register.MERCHANTS_FILE.read_text(encoding='utf-8'))
        self.assertTrue(any(str(m.get('id')) == '2020312119038'
                            for m in merchants))

    def test_duplicate_join_is_rejected(self):
        register.USERS_FILE.write_text(json.dumps([{
            'id': '2020312119038', 'username': '测试学生',
            'password': 'abcdef', 'roles': ['student', 'merchant'],
        }], ensure_ascii=False), encoding='utf-8')
        with self.client.session_transaction() as sess:
            sess['id'] = '2020312119038'
            sess['roles'] = ['student']
        response = self.client.post('/api/join_merchant', data={
            'merchantname': '重复商家',
        })
        self.assertEqual(response.status_code, 400)


if __name__ == '__main__':
    unittest.main()
