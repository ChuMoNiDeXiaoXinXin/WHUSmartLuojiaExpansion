"""首页推荐商家过滤规则测试：只有 4 位数字 id 可以进入推荐。"""
import json
import sys
import tempfile
import unittest

from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from DataProcess import recommandation  # noqa: E402


class RecommendationTestCase(unittest.TestCase):
    def test_recommendable_id(self):
        self.assertTrue(recommandation._is_recommendable({'id': '3001'}))
        self.assertTrue(recommandation._is_recommendable({'id': 1201}))
        self.assertFalse(recommandation._is_recommendable({'id': '2019602112506'}))
        self.assertFalse(recommandation._is_recommendable({'id': '30011'}))
        self.assertFalse(recommandation._is_recommendable({'id': '300'}))
        self.assertFalse(recommandation._is_recommendable({'id': '30a1'}))
        self.assertFalse(recommandation._is_recommendable(None))

    def test_read_recommendations_filters_non_4_digit_ids(self):
        origin = recommandation.NEW_RECOMMAND
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'merchantrecommand.json'
            path.write_text(json.dumps([
                {'id': '3001', 'merchantname': '正常商家'},
                {'id': '2019602112506', 'merchantname': '闲置商家'},
                {'id': '3101', 'merchantname': '另一个商家'},
            ], ensure_ascii=False), encoding='utf-8')
            recommandation.NEW_RECOMMAND = str(path)
            try:
                data = recommandation._read_recommendations(
                    datetime(2026, 12, 27, 12, 0))
            finally:
                recommandation.NEW_RECOMMAND = origin

        self.assertEqual([item['id'] for item in data], ['3001', '3101'])


if __name__ == '__main__':
    unittest.main()
