# -*- coding: utf-8 -*-
"""天气中心规则测试：多站一致率、冻雨、大风、管理员 4 人确认与冷却。"""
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

from flask import Flask, session  # noqa: E402

from DataProcess import Messages  # noqa: E402
from DataProcess import weather  # noqa: E402


def sample(source, rain='', freezing=False, wind=0, temp=20, feels=20):
    return {
        'source': source,
        'rainLevel': rain,
        'freezingRain': freezing,
        'windLevel': wind,
        'temperature': temp,
        'apparentTemperature': feels,
        'precipitation': 0,
        'condition': rain or ('冻雨' if freezing else '多云'),
        'observedAt': '2026-12-27T12:00',
    }


class WeatherRuleTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.old_weather_file = weather.WEATHER_FILE
        self.old_users_file = weather.USERS_FILE
        self.old_messages_file = Messages.MESSAGES_FILE
        weather.WEATHER_FILE = root / 'DeliveryWeather.json'
        weather.USERS_FILE = root / 'users.json'
        self.old_network = weather.NETWORK_DISABLED
        weather.NETWORK_DISABLED = True
        Messages.MESSAGES_FILE = root / 'Messages.json'
        weather.USERS_FILE.write_text(json.dumps([
            {'id': 'a1', 'roles': ['admin']},
            {'id': 'a2', 'roles': ['admin']},
            {'id': 'a3', 'roles': ['admin']},
            {'id': 'a4', 'roles': ['admin']},
            {'id': 'stu', 'roles': ['student']},
        ], ensure_ascii=False), encoding='utf-8')
        Messages._ensure_messages_file()

        self.app = Flask(__name__)
        self.app.secret_key = 'test'
        self.ctx = self.app.test_request_context('/')
        self.ctx.push()
        session['roles'] = ['admin']

    def tearDown(self):
        self.ctx.pop()
        weather.WEATHER_FILE = self.old_weather_file
        weather.USERS_FILE = self.old_users_file
        weather.NETWORK_DISABLED = self.old_network
        Messages.MESSAGES_FILE = self.old_messages_file
        self.tmp.cleanup()

    def test_three_sources_required(self):
        self.assertEqual(len(weather.FETCHERS), 3)
        self.assertEqual(set(weather.FETCHERS), set(weather.WEATHER_SOURCES))

    def test_consensus_60_percent_rain(self):
        consensus = weather._consensus([
            sample('open-meteo', rain='中雨'),
            sample('wttr.in', rain='中雨'),
            sample('met.no', rain=''),
        ])
        self.assertTrue(consensus['adopted'])
        self.assertEqual(consensus['rainLevel'], '中雨')
        self.assertAlmostEqual(consensus['ratio'], 0.667, places=3)

    def test_consensus_below_60_percent(self):
        consensus = weather._consensus([
            sample('open-meteo', rain='大雨'),
            sample('wttr.in', rain=''),
            sample('met.no', rain=''),
        ])
        self.assertEqual(consensus['rainLevel'], '')
        self.assertEqual(consensus['category'], '普通')

    def test_freezing_rain_effects(self):
        consensus = weather._consensus([
            sample('a', freezing=True),
            sample('b', freezing=True),
            sample('c', freezing=True),
        ])
        self.assertTrue(consensus['freezingRain'])
        proposal = weather.build_proposal(consensus)
        self.assertEqual(proposal['rainLevel'], '冻雨')
        self.assertEqual(proposal['rainExtraMinutes'], 10)
        self.assertEqual(proposal['rainSubsidy'], 4.0)

    def test_wind_levels_and_extreme(self):
        consensus = weather._consensus([
            sample('a', wind=4), sample('b', wind=4), sample('c', wind=4),
        ])
        auto = weather._auto_payload(consensus)
        self.assertEqual(auto['windLevel'], 4)
        self.assertEqual(auto['windExtraMinutes'], 3)
        self.assertEqual(auto['windSubsidy'], 1.0)
        self.assertFalse(auto['blockOrders'])

        consensus = weather._consensus([
            sample('a', wind=7), sample('b', wind=7), sample('c', wind=7),
        ])
        auto = weather._auto_payload(consensus)
        self.assertEqual(auto['windExtraMinutes'], 5)
        self.assertEqual(auto['windSubsidy'], 3.0)

        consensus = weather._consensus([
            sample('a', wind=9), sample('b', wind=9), sample('c', wind=9),
        ])
        auto = weather._auto_payload(consensus)
        self.assertTrue(auto['blockOrders'])

    def test_heat_is_automatic(self):
        consensus = weather._consensus([
            sample('a', temp=38, feels=38),
            sample('b', temp=38, feels=38),
            sample('c', temp=38, feels=38),
        ])
        auto = weather._auto_payload(consensus)
        self.assertEqual(auto['heatLevel'], '37～39度')
        self.assertEqual(auto['heatExtraMinutes'], 20)

    def _seed_proposal(self, rain='中雨'):
        state = weather.load_weather_state()
        state['proposal'] = {
            'condition': rain or '晴',
            'rainLevel': rain,
            'freezingRain': False,
            'rainExtraMinutes': weather.RAIN_EXTRA_MINUTES.get(rain, 0),
            'rainSubsidy': weather.RAIN_SUBSIDY.get(rain, 0),
            'windLevel': 3,
            'apparentTemperature': 20,
            'temperature': 20,
            'precipitation': 0,
            'ratio': 0.667,
            'judgeable': bool(rain),
        }
        state['proposalSignature'] = weather._signature(state['proposal'])
        state['consensus'] = {
            'condition': rain or '晴', 'rainLevel': rain, 'freezingRain': False,
            'windLevel': 3, 'temperature': 20, 'apparentTemperature': 20,
            'precipitation': 0, 'ratio': 0.667, 'adopted': True,
        }
        state['auto'] = weather._auto_payload(state['consensus'])
        weather.save_weather_state(state)

    def test_four_admins_required_and_cooldown(self):
        self._seed_proposal('大雨')
        for index, admin in enumerate(('a1', 'a2', 'a3'), start=1):
            result = weather.confirm_weather(admin)
            self.assertFalse(result['activated'])
            self.assertEqual(len(result['confirmations']), index)

        result = weather.confirm_weather('a4')
        self.assertTrue(result['activated'])
        self.assertEqual(result['required'], 4)
        self.assertEqual(len(result['active']['confirmedBy']), 4)

        cooling, until = weather.admin_cooldown_active('a1')
        self.assertTrue(cooling)
        self.assertTrue(until)

    def test_rain_messages_sent_to_admins(self):
        state = weather.load_weather_state()
        state['proposal'] = {
            'condition': '小雨', 'rainLevel': '小雨', 'freezingRain': False,
            'rainExtraMinutes': 3, 'rainSubsidy': 1.0, 'windLevel': 2,
            'ratio': 0.667, 'judgeable': True,
        }
        state['proposalSignature'] = weather._signature(state['proposal'])
        state['lastProposalNotified'] = ''
        weather.save_weather_state(state)
        weather._notify_admins(
            '天气确认提醒', '可能为小雨，请确认',
            {'category': 'weather'}
        )
        messages = Messages._load_messages()
        admin_messages = [m for m in messages if m.get('role') == 'admin']
        self.assertEqual(len(admin_messages), 4)


if __name__ == '__main__':
    unittest.main()
