"""「闲置物品」分类店铺的可见性：没有在售商品时不在列表 / 分类页 / 搜索结果中出现。

规则（SecondHandMerchant.filter_visible_stores）：
- 只作用于 category == '闲置物品' 的店铺，其它分类不受影响；
- 只需存在一条 已上架(on_sale) 且 库存 > 0 的商品，店铺就重新可见。
"""
import json
import sys
import tempfile
import unittest

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import app  # noqa: E402
from DataProcess import ChoosetheMerchant, SecondHandMerchant, search  # noqa: E402

FOOD_STORE = '3001'
IDLE_STORE_EMPTY = '2019602112506'
IDLE_STORE_WITH_PRODUCT = '2025301631525'


def _merchants_from_page(html):
    """从页面里取出 `const rawMerchants = ...;` 这段 JSON"""
    marker = 'const rawMerchants = '
    start = html.index(marker) + len(marker)
    end = html.index(';', start)
    return json.loads(html[start:end])


class IdleStoreVisibilityTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.merchants_file = root / 'Merchants.json'
        self.products_file = root / 'SecondHandProducts.json'

        self.merchants_file.write_text(json.dumps([
            {'id': FOOD_STORE, 'merchantname': '老王川味馆', 'category': '美食',
             'address': '信息学部三食堂'},
            {'id': IDLE_STORE_EMPTY, 'merchantname': '闲置物品出售', 'category': '闲置物品',
             'address': '医学部3舍'},
            {'id': IDLE_STORE_WITH_PRODUCT, 'merchantname': '闲置物品出售', 'category': '闲置物品',
             'address': '工学部3舍'},
        ], ensure_ascii=False), encoding='utf-8')
        self.products_file.write_text('[]', encoding='utf-8')

        self._original = (
            ChoosetheMerchant.MERCHANTS_JSON,
            SecondHandMerchant.PRODUCTS_FILE,
            search.MERCHANTS_FILE,
        )
        ChoosetheMerchant.MERCHANTS_JSON = str(self.merchants_file)
        SecondHandMerchant.PRODUCTS_FILE = self.products_file
        search.MERCHANTS_FILE = str(self.merchants_file)

        app.config['TESTING'] = True
        self.client = app.test_client()

    def tearDown(self):
        (ChoosetheMerchant.MERCHANTS_JSON,
         SecondHandMerchant.PRODUCTS_FILE,
         search.MERCHANTS_FILE) = self._original
        self.tmp.cleanup()

    def _write_products(self, products):
        self.products_file.write_text(json.dumps(products, ensure_ascii=False), encoding='utf-8')

    def test_idle_store_without_products_is_hidden(self):
        html = self.client.get('/allmerchants').get_data(as_text=True)
        ids = [m['id'] for m in _merchants_from_page(html)]
        self.assertIn(FOOD_STORE, ids)
        self.assertNotIn(IDLE_STORE_EMPTY, ids)
        self.assertNotIn(IDLE_STORE_WITH_PRODUCT, ids)

    def test_idle_store_with_on_sale_product_is_visible(self):
        self._write_products([{
            'id': 'P1', 'merchantId': IDLE_STORE_WITH_PRODUCT, 'name': '自行车',
            'price': 120, 'stock': 1, 'status': 'on_sale',
        }])
        html = self.client.get('/allmerchants').get_data(as_text=True)
        ids = [m['id'] for m in _merchants_from_page(html)]
        self.assertIn(IDLE_STORE_WITH_PRODUCT, ids)
        self.assertNotIn(IDLE_STORE_EMPTY, ids)

    def test_off_shelf_or_out_of_stock_does_not_count(self):
        self._write_products([
            {'id': 'P1', 'merchantId': IDLE_STORE_EMPTY, 'name': '台灯',
             'price': 30, 'stock': 5, 'status': 'off_shelf'},
            {'id': 'P2', 'merchantId': IDLE_STORE_WITH_PRODUCT, 'name': '课本',
             'price': 10, 'stock': 0, 'status': 'on_sale'},
        ])
        html = self.client.get('/allmerchants').get_data(as_text=True)
        ids = [m['id'] for m in _merchants_from_page(html)]
        self.assertNotIn(IDLE_STORE_EMPTY, ids)
        self.assertNotIn(IDLE_STORE_WITH_PRODUCT, ids)

    def test_category_page_uses_same_rule(self):
        html = self.client.get('/ChoosetheMerchant?cat=闲置物品').get_data(as_text=True)
        self.assertEqual(_merchants_from_page(html), [])

        self._write_products([{
            'id': 'P1', 'merchantId': IDLE_STORE_EMPTY, 'name': '自行车',
            'price': 120, 'stock': 2, 'status': 'on_sale',
        }])
        html = self.client.get('/ChoosetheMerchant?cat=闲置物品').get_data(as_text=True)
        ids = [m['id'] for m in _merchants_from_page(html)]
        self.assertEqual(ids, [IDLE_STORE_EMPTY])

    def test_search_does_not_list_hidden_idle_store(self):
        names = [m['name'] for m in search._get_merchants()]
        self.assertIn('老王川味馆', names)
        self.assertNotIn('闲置物品出售', names)

        self._write_products([{
            'id': 'P1', 'merchantId': IDLE_STORE_EMPTY, 'name': '自行车',
            'price': 120, 'stock': 1, 'status': 'on_sale',
        }])
        self.assertEqual(
            sorted(m['id'] for m in search._get_merchants()),
            sorted([FOOD_STORE, IDLE_STORE_EMPTY]),
        )


if __name__ == '__main__':
    unittest.main()
