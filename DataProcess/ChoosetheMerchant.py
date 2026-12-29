import json
import os
from flask import Blueprint, render_template, request

from DataProcess.SecondHandMerchant import filter_visible_stores

choosethemerchant_blueprint = Blueprint('choosethemerchant', __name__)

# data/Merchants.json 的绝对路径（以项目根目录为基准）
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MERCHANTS_JSON = os.path.join(BASE_DIR, 'data', 'Merchants.json')

def _load_merchants():
    """读取 data/Merchants.json，返回商家列表，读取失败返回空列表"""
    try:
        with open(MERCHANTS_JSON, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return []

@choosethemerchant_blueprint.route('/ChoosetheMerchant')
def choose_the_merchant():
    # 从 URL 获取分类，默认"美食"
    cat = request.args.get('cat', '美食')

    # 按分类过滤商家（「闲置物品」分类中没有在售商品的店铺会被隐藏）
    merchants = filter_visible_stores(
        [m for m in _load_merchants() if m.get('category') == cat]
    )

    return render_template(
        'Students/ChoosetheMerchant.html',
        cat=cat,
        merchants=merchants,
        username=request.args.get('username', '')   # 可按需传入
    )


@choosethemerchant_blueprint.route('/allmerchants')
@choosethemerchant_blueprint.route('/allMerchants')
def all_merchants():
    """全部商家：按左侧分类筛选展示"""
    merchants = filter_visible_stores([m for m in _load_merchants() if m.get('id')])
    return render_template(
        'Students/allMerchants.html',
        merchants=merchants,
        username=request.args.get('username', '')
    )
