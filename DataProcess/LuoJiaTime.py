"""珞珈时光

原 whu-campus-map 的在线地图、POI 分类、建筑与时间轴功能，
移植为 Flask 页面与接口。
"""
from flask import Blueprint, jsonify, redirect, render_template, session, url_for

from DataProcess import mapprocess

luojiatime_bp = Blueprint('luojiatime', __name__)


def _timeline_bounds(events, buildings):
    years = [e.get('year') for e in events if isinstance(e.get('year'), int)]
    years += [b.get('year') for b in buildings if isinstance(b.get('year'), int)]
    if not years:
        return 1893, 2026
    return min(years), max(years)


# 3D 示意模型：以 data/xx18.png、data/xx3.png、data/wl12.png 为样例
# 坐标仍使用 WGS84，前端转成场景坐标。
MODEL3D_BUILDINGS = [
    # ===== 信息学部18舍片区 =====
    {'id': 'm18', 'name': '18舍', 'area': 'info18', 'lon': 114.3545576, 'lat': 30.5317609,
     'w': 55, 'd': 16, 'h': 21, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'm5', 'name': '学生宿舍5舍', 'area': 'info18', 'lon': 114.3545358, 'lat': 30.5313875,
     'w': 55, 'd': 16, 'h': 19, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'm4', 'name': '信息学部4舍', 'area': 'info18', 'lon': 114.3545476, 'lat': 30.5310371,
     'w': 55, 'd': 15, 'h': 19, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'm3', 'name': '信息学部3舍', 'area': 'info18', 'lon': 114.3545469, 'lat': 30.5307205,
     'w': 50, 'd': 15, 'h': 19, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'm2', 'name': '信息学部2舍', 'area': 'info18', 'lon': 114.3545606, 'lat': 30.5302728,
     'w': 50, 'd': 15, 'h': 19, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'm14', 'name': '信息学部14舍', 'area': 'info18', 'lon': 114.3526476, 'lat': 30.5310111,
     'w': 42, 'd': 15, 'h': 18, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'm16', 'name': '信息学部16舍', 'area': 'info18', 'lon': 114.3519905, 'lat': 30.5308759,
     'w': 42, 'd': 15, 'h': 18, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'm17', 'name': '信息学部17舍', 'area': 'info18', 'lon': 114.3536181, 'lat': 30.5311194,
     'w': 40, 'd': 15, 'h': 18, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'm1', 'name': '1号楼', 'area': 'info18', 'lon': 114.3540, 'lat': 30.5320,
     'w': 40, 'd': 18, 'h': 17, 'color': '#bcc5d8', 'rot': 0, 'shape': 'box'},
    {'id': 'm3b', 'name': '3号楼', 'area': 'info18', 'lon': 114.3535, 'lat': 30.5320,
     'w': 40, 'd': 18, 'h': 17, 'color': '#bcc5d8', 'rot': 0, 'shape': 'box'},
    {'id': 'm13', 'name': '13栋', 'area': 'info18', 'lon': 114.3527, 'lat': 30.5325,
     'w': 32, 'd': 15, 'h': 16, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'myouth', 'name': '青年楼', 'area': 'info18', 'lon': 114.3564013, 'lat': 30.5323683,
     'w': 38, 'd': 15, 'h': 17, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'myouthd', 'name': '青年宿舍楼', 'area': 'info18', 'lon': 114.3512666, 'lat': 30.5323771,
     'w': 36, 'd': 15, 'h': 17, 'color': '#9db9ac', 'rot': 0, 'shape': 'box'},
    {'id': 'mstar', 'name': '星湖园餐厅', 'area': 'info18', 'lon': 114.3550221, 'lat': 30.5327278,
     'w': 34, 'd': 20, 'h': 14, 'color': '#e2c18a', 'rot': 0, 'shape': 'box'},
    {'id': 'mwuzhou', 'name': '五洲餐厅', 'area': 'info18', 'lon': 114.3527508, 'lat': 30.5325215,
     'w': 30, 'd': 18, 'h': 12, 'color': '#e2c18a', 'rot': 0, 'shape': 'box'},
    {'id': 'myulan', 'name': '玉兰亭', 'area': 'info18', 'lon': 114.3524972, 'lat': 30.5320907,
     'w': 12, 'd': 12, 'h': 8, 'color': '#d9a3a3', 'rot': 0, 'shape': 'box'},
    {'id': 'mpool', 'name': '信息学部游泳池', 'area': 'info18', 'lon': 114.3519864, 'lat': 30.5314771,
     'w': 42, 'd': 25, 'h': 1.2, 'color': '#5db7de', 'rot': 0, 'shape': 'flat'},
    {'id': 'msport', 'name': '18舍运动场', 'area': 'info18', 'lon': 114.3526, 'lat': 30.53155,
     'w': 55, 'd': 30, 'h': 0.6, 'color': '#7fcf9b', 'rot': 0, 'shape': 'flat'},
    {'id': 'mlib', 'name': '信息学部图书馆', 'area': 'info18', 'lon': 114.355063, 'lat': 30.531765,
     'w': 48, 'd': 30, 'h': 21, 'color': '#b7c2d8', 'rot': 0, 'shape': 'box'},
    # ===== 珞珈广场西侧 =====
    {'id': 'mzhuoer', 'name': '卓尔体育馆', 'area': 'wenli', 'lon': 114.3518505, 'lat': 30.5393004,
     'w': 100, 'd': 70, 'h': 24, 'color': '#cf9b9b', 'rot': 0, 'shape': 'oval'},
    {'id': 'mchem1', 'name': '化学与分子科学学院', 'area': 'wenli', 'lon': 114.3539431, 'lat': 30.5384200,
     'w': 82, 'd': 18, 'h': 22, 'color': '#b7c2d8', 'rot': 0, 'shape': 'box'},
    {'id': 'mchem2', 'name': '化学与分子科学学院', 'area': 'wenli', 'lon': 114.3542500, 'lat': 30.5387800,
     'w': 18, 'd': 60, 'h': 22, 'color': '#b7c2d8', 'rot': 0, 'shape': 'box'},
    {'id': 'mchem3', 'name': '化学与分子科学学院', 'area': 'wenli', 'lon': 114.3539431, 'lat': 30.5391200,
     'w': 82, 'd': 18, 'h': 22, 'color': '#b7c2d8', 'rot': 0, 'shape': 'box'},
    {'id': 'mleijun1', 'name': '雷军科技楼', 'area': 'wenli', 'lon': 114.3520, 'lat': 30.5374,
     'w': 52, 'd': 16, 'h': 28, 'color': '#c2c9d9', 'rot': 0, 'shape': 'box'},
    {'id': 'mleijun2', 'name': '雷军科技楼', 'area': 'wenli', 'lon': 114.35175, 'lat': 30.53765,
     'w': 16, 'd': 42, 'h': 28, 'color': '#c2c9d9', 'rot': 0, 'shape': 'box'},
    {'id': 'mzhenhua', 'name': '武汉大学振华楼', 'area': 'wenli', 'lon': 114.35357, 'lat': 30.5373,
     'w': 56, 'd': 26, 'h': 24, 'color': '#b7c2d8', 'rot': 0, 'shape': 'box'},
    {'id': 'mcont1', 'name': '武汉大学当代楼', 'area': 'wenli', 'lon': 114.353795, 'lat': 30.53517,
     'w': 86, 'd': 22, 'h': 22, 'color': '#c2c9d9', 'rot': 0, 'shape': 'box'},
    {'id': 'mcont2', 'name': '武汉大学当代楼', 'area': 'wenli', 'lon': 114.35420, 'lat': 30.53500,
     'w': 22, 'd': 50, 'h': 22, 'color': '#c2c9d9', 'rot': 0, 'shape': 'box'},
    {'id': 'melec', 'name': '电子信息学院', 'area': 'wenli', 'lon': 114.3565, 'lat': 30.5405,
     'w': 64, 'd': 20, 'h': 20, 'color': '#b7c2d8', 'rot': 0, 'shape': 'box'},
    {'id': 'mplaza', 'name': '珞珈广场', 'area': 'wenli', 'lon': 114.3555, 'lat': 30.5372,
     'w': 130, 'd': 85, 'h': 0.4, 'color': '#8ed39b', 'rot': 0, 'shape': 'flat'},
    {'id': 'mfield', 'name': '九一二操场', 'area': 'wenli', 'lon': 114.3608, 'lat': 30.5410,
     'w': 100, 'd': 65, 'h': 0.7, 'color': '#7fcf9b', 'rot': 0, 'shape': 'field'},
]



@luojiatime_bp.route('/LuoJiaTime')
def luojiatime_page():
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template(
        'Students/LuoJiaTime.html',
        canteen_roles=session.get('all_roles') or session.get('roles') or [],
        user_id=session.get('id'),
    )


@luojiatime_bp.route('/api/luojiatime/data', methods=['GET'])
def luojiatime_data_api():
    if not session.get('id'):
        return jsonify({'code': 401, 'msg': '未登录'}), 401

    pois = mapprocess.load_map_pois()
    buildings = mapprocess.load_buildings()
    events = mapprocess.load_timeline_events()
    timeline_min, timeline_max = _timeline_bounds(events, buildings)

    return jsonify({
        'code': 200,
        'pois': pois,
        'buildings': buildings,
        'events': events,
        'categories': mapprocess.MAP_CATEGORIES,
        'model3d': MODEL3D_BUILDINGS,
        'timelineMin': timeline_min,
        'timelineMax': timeline_max,
        'source': 'whu-campus-map/data',
    })
