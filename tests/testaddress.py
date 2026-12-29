# -*- coding: utf-8 -*-
"""地址簿姓名 / 联系方式与默认地址不可修改测试。"""
import json
import sys
import tempfile
import unittest

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flask import Flask  # noqa: E402

from DataProcess import AddressBook  # noqa: E402


class AddressBookTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.old_address = AddressBook.ADDRESS_FILE
        self.old_users = AddressBook.USERS_FILE
        AddressBook.ADDRESS_FILE = root / 'address.json'
        AddressBook.USERS_FILE = root / 'users.json'
        AddressBook.USERS_FILE.write_text(json.dumps([
            {'id': '2020312119038', 'username': '王茜',
             'address': '文理学部3舍', 'phone': '13512344673',
             'roles': ['student']}
        ], ensure_ascii=False), encoding='utf-8')

        self.app = Flask(__name__)
        self.app.secret_key = 'test'
        self.app.register_blueprint(AddressBook.address_bp)
        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess['id'] = '2020312119038'
            sess['roles'] = ['student']

    def tearDown(self):
        AddressBook.ADDRESS_FILE = self.old_address
        AddressBook.USERS_FILE = self.old_users
        self.tmp.cleanup()

    def test_default_address_has_name_and_phone_and_is_locked(self):
        data = self.client.get('/api/addresses').get_json()
        self.assertEqual(data['defaultName'], '王茜')
        self.assertEqual(data['defaultPhone'], '13512344673')
        default = data['addresses'][0]
        self.assertTrue(default['isDefault'])
        response = self.client.put('/api/addresses/' + default['id'], json={
            'address': '文理学部4舍', 'name': '别人', 'phone': '13000000000'
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn('不可修改', response.get_json()['msg'])

    def test_add_and_edit_address_contact(self):
        created = self.client.post('/api/addresses', json={
            'label': '宿舍', 'address': '工学部3舍',
            'name': '王茜茜', 'phone': '13500001111'
        }).get_json()
        self.assertEqual(created['code'], 200)
        item = next(a for a in created['addresses'] if a['address'] == '工学部3舍')
        self.assertEqual(item['name'], '王茜茜')
        self.assertEqual(item['phone'], '13500001111')

        updated = self.client.put('/api/addresses/' + item['id'], json={
            'name': '王小明', 'phone': '13600002222'
        }).get_json()
        self.assertEqual(updated['code'], 200)
        item = next(a for a in updated['addresses'] if a['id'] == item['id'])
        self.assertEqual(item['name'], '王小明')
        self.assertEqual(item['phone'], '13600002222')

        name, phone = AddressBook.get_selected_contact('2020312119038')
        self.assertEqual(name, '王茜')
        self.assertEqual(phone, '13512344673')


if __name__ == '__main__':
    unittest.main()
