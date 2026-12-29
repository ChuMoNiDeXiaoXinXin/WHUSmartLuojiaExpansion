# -*- coding: utf-8 -*-
"""页面路由巡检脚本。

逐个登录学生 / 商家 / 配送员 / 管理员账号，访问各端主要页面，
打印 HTTP 状态码，便于发现页面跳转或模板渲染问题。

用法（在任意目录执行均可）：

    python DataProcess/sweep.py
"""
import os
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 巡检不访问外部天气接口，避免网络抖动影响结果
os.environ.setdefault('WEATHER_DISABLE_NETWORK', '1')

import app as app_module  # noqa: E402


ACCOUNTS = {
    'student': ('2020312119038', 'abcdef'),
    'merchant': ('3003', '123456'),
    'delivery': ('000001', '123456'),
    'admin': ('2019602112506', '123456'),
}

PAGES = {
    'student': [
        '/smartcanteenIndex', '/Student', '/MyAddress', '/MyMenu',
        '/ShoppingCar', '/MyReviews', '/allmerchants', '/AllIdleItems',
        '/search', '/ChoosetheMerchant', '/menu/3001', '/LuoJiaTime',
        '/Topup', '/CardAccount', '/ModifyNickname', '/ModifyPassword',
        '/MyBill', '/MyAppeals', '/JointoMerchant', '/JointoDelivery',
        '/Messages',
    ],
    'merchant': [
        '/merchantIndex', '/Merchant', '/MerchantSettings', '/Makeorders',
        '/TakeOrders', '/Merchantdata', '/MerchantBill',
        '/WithdrawFundsforMerchant', '/MerchantReviews', '/MerchantMessage',
        '/Messages',
        # 闲置物品商家端
        '/MerchantIndex2', '/Merchant2', '/ProductManagement2',
        '/TakeOrders2', '/MakeOrders2', '/Messege2', '/Appeal2',
    ],
    'delivery': [
        '/deliveryIndex', '/Delivery', '/Revenue', '/DeliveryMessage',
        '/Changes', '/Messages', '/MyAppeals', '/ModifyPassword',
    ],
    'admin': [
        '/adminIndex', '/Admin/AppealDesk', '/Admin/AppealEffects',
        '/Admin/DeliveryWeather', '/ModifyPassword',
    ],
}


def sweep(client=None):
    """访问各端页面，返回 [(角色, 路径, 状态码), ...]。"""
    client = client or app_module.app.test_client()
    results = []
    for role, (uid, password) in ACCOUNTS.items():
        client.get('/logout')
        response = client.post('/login_submit',
                               json={'id': uid, 'password': password})
        results.append((role, '/login_submit', response.status_code))
        if role == 'admin':
            switched = client.post('/api/switch_role', json={'role': 'admin'})
            results.append((role, '/api/switch_role', switched.status_code))
        page_list = PAGES[role]
        for path in page_list:
            results.append((role, path, client.get(path).status_code))
    return results


def main():
    results = sweep()
    failed = 0
    for role, path, status in results:
        mark = ''
        if status >= 500:
            mark = '  <<< 服务端错误'
            failed += 1
        print('%-11s %-30s %s%s' % (role, path, status, mark))
    print('total %d, server errors %d' % (len(results), failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
