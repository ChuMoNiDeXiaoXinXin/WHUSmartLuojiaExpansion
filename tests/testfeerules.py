# -*- coding: utf-8 -*-
"""配送费分摊规则测试。

学生支付：货款 + 跨学部费 + 天气补贴
商家收入：货款 − 配送费
配送员收入：配送费 + 跨学部费 + 天气补贴
"""
import sys
import tempfile
import unittest

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from DataProcess import MoneyForDelivery  # noqa: E402
from DataProcess import MoneyForMerchant  # noqa: E402


class DeliveryFeeRuleTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_money = MoneyForMerchant.MONEY_FILE
        self.old_bill = MoneyForMerchant.BILL_FILE
        MoneyForMerchant.MONEY_FILE = Path(self.tmp.name) / 'MoneyforMerchant.json'
        MoneyForMerchant.BILL_FILE = Path(self.tmp.name) / 'BillforMerchant.json'

    def tearDown(self):
        MoneyForMerchant.MONEY_FILE = self.old_money
        MoneyForMerchant.BILL_FILE = self.old_bill
        self.tmp.cleanup()

    def test_merchant_income_deducts_delivery_fee(self):
        net, fee, balance = MoneyForMerchant.add_order_income('M1', 100)
        self.assertEqual(fee, 15.0)
        self.assertEqual(net, 85.0)
        self.assertEqual(balance, 85.0)

    def test_rider_income_includes_delivery_fee(self):
        income = MoneyForDelivery.order_income({
            'total': 100,
            'deliveryFee': 15,
            'crossAreaFee': 2,
            'weatherSubsidy': 1,
        })
        self.assertEqual(income, 18.0)

    def test_student_payable_excludes_delivery_fee(self):
        goods = 100.0
        cross = 2.0
        weather = 1.0
        student_pay = goods + cross + weather
        self.assertEqual(student_pay, 103.0)
        fee = MoneyForMerchant.delivery_fee(goods)
        self.assertEqual(fee, 15.0)
        self.assertEqual(student_pay - goods, 3.0)


if __name__ == '__main__':
    unittest.main()
