"""「闲置物品」分类店铺的可见性规则。

规则（SecondHandMerchant）：
- 只作用于 category == '闲置物品' 的店铺，其它分类不受影响；
- 店铺必须存在「可购买」商品才算可见：已上架(on_sale) + 库存 > 0 + 未被未完成订单占用；
- 隐藏的店铺不进入列表 / 分类页 / 搜索结果，直接访问 /menu/<id> 返回 404。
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
from DataProcess import ChoosetheMenu, ChoosetheMerchant, SecondHandMerchant, search  # noqa: E402

FOOD_STORE = '3001'
IDLE_STORE_EMPTY = '2019602112506'
IDLE_STORE_WITH_PRODUCT = '2025301631525'
ADMIN_ID = '2020312119038'
STUDENT_ID = '2020315119038'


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
        self.orders_file = root / 'SecondHandOrders.json'
        self.foods_file = root / 'foods.json'

        self.merchants_file.write_text(json.dumps([
            {'id': FOOD_STORE, 'merchantname': '老王川味馆', 'category': '美食',
             'address': '信息学部三食堂'},
            {'id': IDLE_STORE_EMPTY, 'merchantname': '闲置物品出售', 'category': '闲置物品',
             'address': '医学部3舍'},
            {'id': IDLE_STORE_WITH_PRODUCT, 'merchantname': '闲置物品出售', 'category': '闲置物品',
             'address': '工学部3舍'},
        ], ensure_ascii=False), encoding='utf-8')
        self.foods_file.write_text(json.dumps([
            {'foodId': '3001001', 'id': FOOD_STORE, 'foodname': '酸辣里脊', 'price': 38.0,
             'stock': 50, 'description': '酸辣里脊', 'category': '美食',
             'foodimage': '', 'status': 'on_sale'},
        ], ensure_ascii=False), encoding='utf-8')
        self.products_file.write_text('[]', encoding='utf-8')
        self.orders_file.write_text('[]', encoding='utf-8')

        self._original = (
            ChoosetheMerchant.MERCHANTS_JSON,
            ChoosetheMenu.MERCHANTS_FILE,
            ChoosetheMenu.FOODS_FILE,
            SecondHandMerchant.PRODUCTS_FILE,
            SecondHandMerchant.ORDERS_FILE,
            search.MERCHANTS_FILE,
        )
        ChoosetheMerchant.MERCHANTS_JSON = str(self.merchants_file)
        ChoosetheMenu.MERCHANTS_FILE = self.merchants_file
        ChoosetheMenu.FOODS_FILE = self.foods_file
        SecondHandMerchant.PRODUCTS_FILE = self.products_file
        SecondHandMerchant.ORDERS_FILE = self.orders_file
        search.MERCHANTS_FILE = str(self.merchants_file)

        app.config['TESTING'] = True
        self.client = app.test_client()

    def tearDown(self):
        (ChoosetheMerchant.MERCHANTS_JSON,
         ChoosetheMenu.MERCHANTS_FILE,
         ChoosetheMenu.FOODS_FILE,
         SecondHandMerchant.PRODUCTS_FILE,
         SecondHandMerchant.ORDERS_FILE,
         search.MERCHANTS_FILE) = self._original
        self.tmp.cleanup()

    def _write(self, path, data):
        path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')

    def _product(self, pid='P1', merchant_id=IDLE_STORE_WITH_PRODUCT, status='on_sale', stock=1):
        return {'id': pid, 'merchantId': merchant_id, 'name': '自行车',
                'price': 120, 'stock': stock, 'status': status}

    def _listed_ids(self):
        html = self.client.get('/allmerchants').get_data(as_text=True)
        return [m['id'] for m in _merchants_from_page(html)]

    # ---------- 列表 / 分类页 / 搜索 ----------
    def test_idle_store_without_products_is_hidden(self):
        ids = self._listed_ids()
        self.assertIn(FOOD_STORE, ids)
        self.assertNotIn(IDLE_STORE_EMPTY, ids)
        self.assertNotIn(IDLE_STORE_WITH_PRODUCT, ids)

    def test_idle_store_with_on_sale_product_is_visible(self):
        self._write(self.products_file, [self._product()])
        ids = self._listed_ids()
        self.assertIn(IDLE_STORE_WITH_PRODUCT, ids)
        self.assertNotIn(IDLE_STORE_EMPTY, ids)

    def test_off_shelf_or_out_of_stock_does_not_count(self):
        self._write(self.products_file, [
            self._product('P1', IDLE_STORE_EMPTY, 'off_shelf', 5),
            self._product('P2', IDLE_STORE_WITH_PRODUCT, 'on_sale', 0),
        ])
        ids = self._listed_ids()
        self.assertNotIn(IDLE_STORE_EMPTY, ids)
        self.assertNotIn(IDLE_STORE_WITH_PRODUCT, ids)

    def test_product_locked_by_unfinished_order_counts_as_empty(self):
        """唯一商品被未完成订单占住 -> 无货可买 -> 隐藏"""
        self._write(self.products_file, [self._product('P1')])
        self._write(self.orders_file, [{
            'id': 'O1', 'status': 'pending', 'items': [{'productId': 'P1'}],
        }])
        self.assertTrue(SecondHandMerchant.is_store_hidden(
            {'id': IDLE_STORE_WITH_PRODUCT, 'category': '闲置物品'}))
        self.assertNotIn(IDLE_STORE_WITH_PRODUCT, self._listed_ids())

    def test_order_finished_restores_visibility(self):
        """订单取消 / 完成后商品重新可购买 -> 店铺恢复展示"""
        self._write(self.products_file, [self._product('P1')])
        self._write(self.orders_file, [{
            'id': 'O1', 'status': 'cancelled', 'items': [{'productId': 'P1'}],
        }])
        self.assertIn(IDLE_STORE_WITH_PRODUCT, self._listed_ids())

    def test_category_page_uses_same_rule(self):
        html = self.client.get('/ChoosetheMerchant?cat=闲置物品').get_data(as_text=True)
        self.assertEqual(_merchants_from_page(html), [])

        self._write(self.products_file, [self._product('P1', IDLE_STORE_EMPTY)])
        html = self.client.get('/ChoosetheMerchant?cat=闲置物品').get_data(as_text=True)
        self.assertEqual([m['id'] for m in _merchants_from_page(html)], [IDLE_STORE_EMPTY])

    def test_search_does_not_list_hidden_idle_store(self):
        names = [m['name'] for m in search._get_merchants()]
        self.assertIn('老王川味馆', names)
        self.assertNotIn('闲置物品出售', names)

        self._write(self.products_file, [self._product('P1', IDLE_STORE_EMPTY)])
        self.assertEqual(
            sorted(m['id'] for m in search._get_merchants()),
            sorted([FOOD_STORE, IDLE_STORE_EMPTY]),
        )

    # ---------- 直接访问菜单页 ----------
    def test_hidden_idle_store_menu_returns_404(self):
        self.assertEqual(self.client.get(f'/menu/{IDLE_STORE_EMPTY}').status_code, 404)

    def test_visible_stores_menu_still_works(self):
        self._write(self.products_file, [self._product('P1', IDLE_STORE_WITH_PRODUCT)])
        self.assertEqual(self.client.get(f'/menu/{FOOD_STORE}').status_code, 200)
        self.assertEqual(self.client.get(f'/menu/{IDLE_STORE_WITH_PRODUCT}').status_code, 200)

    def test_idle_store_menu_recovers_after_adding_product(self):
        self.assertEqual(self.client.get(f'/menu/{IDLE_STORE_WITH_PRODUCT}').status_code, 404)
        self._write(self.products_file, [self._product('P1', IDLE_STORE_WITH_PRODUCT)])
        self.assertEqual(self.client.get(f'/menu/{IDLE_STORE_WITH_PRODUCT}').status_code, 200)

    # ---------- 店主 / 管理员白名单 ----------
    def test_owner_can_preview_own_hidden_store(self):
        with self.client.session_transaction() as sess:
            sess['id'] = IDLE_STORE_EMPTY
            sess['roles'] = ['merchant']
        self.assertEqual(self.client.get(f'/menu/{IDLE_STORE_EMPTY}').status_code, 200)

    def test_admin_can_preview_hidden_store(self):
        with self.client.session_transaction() as sess:
            sess['id'] = ADMIN_ID
            sess['roles'] = ['student', 'admin']
        self.assertEqual(self.client.get(f'/menu/{IDLE_STORE_EMPTY}').status_code, 200)

    def test_active_identity_governs_whitelist(self):
        """与项目其它权限判断一致：只看当前生效身份，all_roles 里挂着 admin 但当前是学生时仍拦截"""
        with self.client.session_transaction() as sess:
            sess['id'] = ADMIN_ID
            sess['roles'] = ['student']
            sess['all_roles'] = ['student', 'admin']
        self.assertEqual(self.client.get(f'/menu/{IDLE_STORE_EMPTY}').status_code, 404)

    def test_student_still_blocked(self):
        with self.client.session_transaction() as sess:
            sess['id'] = STUDENT_ID
            sess['roles'] = ['student']
        self.assertEqual(self.client.get(f'/menu/{IDLE_STORE_EMPTY}').status_code, 404)

    def test_other_store_owner_still_blocked(self):
        with self.client.session_transaction() as sess:
            sess['id'] = FOOD_STORE
            sess['roles'] = ['merchant']
        self.assertEqual(self.client.get(f'/menu/{IDLE_STORE_EMPTY}').status_code, 404)

    def test_owner_whitelist_does_not_expose_store_in_lists(self):
        """白名单只作用于菜单页，列表/搜索里依然是隐藏的"""
        with self.client.session_transaction() as sess:
            sess['id'] = IDLE_STORE_EMPTY
            sess['roles'] = ['merchant']
        html = self.client.get('/allmerchants').get_data(as_text=True)
        ids = [m['id'] for m in _merchants_from_page(html)]
        self.assertNotIn(IDLE_STORE_EMPTY, ids)


if __name__ == '__main__':
    unittest.main()
