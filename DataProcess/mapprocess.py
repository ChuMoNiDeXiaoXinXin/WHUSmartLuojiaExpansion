"""校园地图数据处理

本模块承接原 whu-campus-map 中的地图改造逻辑：
- 读取 whu-campus-map/data 下的真实 POI、建筑、时间轴数据；
- 地址标准化、学部识别、校园地图范围校验；
- 信息学部/医学部/文理学部等地图点位别名修正；
- WHUmap.pdf 仅保留边界线含义。

配送算法通过本模块判断地址所属学部和校园范围。
"""
import json
import math
import re
import heapq

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
WHU_MAP_DIR = BASE_DIR / 'whu-campus-map'
CAMPUS_MAP_DATA_DIR = WHU_MAP_DIR / 'data'
POI_FILE = CAMPUS_MAP_DATA_DIR / 'poi.ts'
BUILDINGS_FILE = CAMPUS_MAP_DATA_DIR / 'buildings.ts'
TIMELINE_FILE = CAMPUS_MAP_DATA_DIR / 'timeline.ts'
GEO_FILE = CAMPUS_MAP_DATA_DIR / 'geo.ts'

# WHUmap.pdf 仅保留边界线，不再作为真实地图
MAP_FILE = DATA_DIR / 'WHUmap.pdf'
BOUNDARY_MAP_FILE = MAP_FILE
BOUNDARY_LINES = {
    '文理学部-工学部': 'WHUmap.pdf 中不同于地图风格的黑色分界线',
    '信息学部': 'WHUmap.pdf 中不同于地图风格的黑色边界线',
}
MAP_EXTENSIONS = {
    '口腔医学院': DATA_DIR / 'KouQiangYiXueYuan.png',
    '弘博': DATA_DIR / 'HongBo.png',
    '三环': DATA_DIR / 'SanHuan.png',
}

# 校园地图外区域
EXCLUDED_MAP_PLACES = (
    '珞珈创意园',
    '赛博数码广场',
    '南极电脑广场',
    '珞珈电脑城',
    '中科开物大厦',
)
# 已从真实地图中删除的点位
REMOVED_MAP_POIS = {
    '中国移动动感地带',
    '中国联通',
    '圆通速递',
    '晨光文具',
    '金橘餐厅',
}

CAMPUS_AREAS = ('文理学部', '工学部', '信息学部', '医学部', '口腔医学院')
SUBAREA_EXTRA_MINUTES = {'弘博': 6, '三环': 8}
SUBAREA_WALKING_BLOCKED = {'弘博', '三环'}

# 旧名称 -> 真实地图点位名称
MAP_NAME_ALIASES = {
    '学生二食堂': '信息学部四食堂',
    '学生食堂': '信息学部三食堂',
    '江汉大学体育馆': '武汉大学体育馆',
    '武汉大学学生宿舍1幢': '信息学部19舍',
    '武汉大学学生宿舍2幢': '信息学部20舍',
    '学生宿舍4舍': '信息学部4舍',
    '武汉大学医院二门诊部': '信息学部17舍',
    '报刊亭': '珞珈山综合商店',
    '果咖': '信息学部7舍',
    '兴达印务': '信息学部10舍',
    '三利综合服务部': '富强印务',
    '武汉大学教育工会教职工活动中心': '武汉大学医院三门诊部',
    '申通快递': '菜鸟驿站',
    '炫彩形象工作室': '信息学部21舍',
    '星湖广场': '信息学部18舍',
    '信息学部C3舍': '信息学部19舍',
    '信息学部C4舍': '信息学部20舍',
    'C3舍': '信息学部19舍',
    'C4舍': '信息学部20舍',
    'C6舍': '信息学部22舍',
    'C7舍': '信息学部23舍',
    '武汉大学国际软件学院': '武汉大学国家网络安全学院',
    '笑笑餐厅': '武汉大学国家网络安全学院',
}

# 地图 UI 分类配色（与 whu-campus-map 的 CATS 对应）
MAP_CATEGORIES = {
    'scenic': {'label': '景点 · 老建筑', 'glyph': '🏛', 'color': '#D4537E'},
    'gate': {'label': '校门', 'glyph': '🚪', 'color': '#B48A3E'},
    'food': {'label': '食堂 · 美食', 'glyph': '🍜', 'color': '#E0932F'},
    'dorm': {'label': '宿舍园区', 'glyph': '🏠', 'color': '#2FA18A'},
    'edu': {'label': '教学 · 学院', 'glyph': '🏫', 'color': '#534AB7'},
    'library': {'label': '图书馆', 'glyph': '📚', 'color': '#6F4FBF'},
    'sport': {'label': '运动 · 场馆', 'glyph': '🏟', 'color': '#2E9E5B'},
    'medical': {'label': '医疗', 'glyph': '🏥', 'color': '#D95555'},
    'transit': {'label': '公交站点', 'glyph': '🚌', 'color': '#3F8AC2'},
    'metro': {'label': '地铁', 'glyph': '🚇', 'color': '#C22F4E'},
    'service': {'label': '生活服务', 'glyph': '🛎', 'color': '#8A8A93'},
}

_MAP_PLACES_CACHE = None


def normalize_address(address):
    """统一地址写法；地图中的“校园x路”实际名称为“松园x路”。"""
    text = re.sub(r'\s+', '', str(address or '').strip())
    if not text:
        return ''
    text = re.sub(
        r'校园([东南西北中0-9一二三四五六七八九十]*)路',
        lambda m: '松园' + (m.group(1) or '') + '路',
        text,
    )
    for old, new in MAP_NAME_ALIASES.items():
        if old in text:
            text = text.replace(old, new)
    return text


def _contains_any(text, words):
    return any(word and word in text for word in words)


def _read_text(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return f.read()
    except OSError:
        return ''


def _extract_js_array(text, marker):
    """提取 JSON 兼容的 JS 数组，例如 export const POIS = [...]。"""
    try:
        start = text.index(marker) + len(marker)
        end = text.index('];', start)
        return json.loads(text[start:end + 1])
    except (ValueError, json.JSONDecodeError):
        return []


def load_map_pois():
    """读取 whu-campus-map/data/poi.ts 的完整 POI 列表。"""
    text = _read_text(POI_FILE)
    data = _extract_js_array(text, 'export const POIS: Poi[] = ')
    return [p for p in data if isinstance(p, dict)]


def _extract_buildings():
    text = _read_text(BUILDINGS_FILE)
    pattern = re.compile(
        r'\{\s*id:\s*"([^"]+)".*?name:\s*"([^"]+)".*?year:\s*(\d+)'
        r'.*?style:\s*"([^"]*)".*?description:\s*"([^"]*)"'
        r'.*?lon:\s*([0-9.]+).*?lat:\s*([0-9.]+)'
        r'.*?tags:\s*\[([^\]]*)\]',
        re.S,
    )
    result = []
    for match in pattern.finditer(text):
        tags = re.findall(r'"([^"]+)"', match.group(8))
        result.append({
            'id': match.group(1),
            'name': match.group(2),
            'year': int(match.group(3)),
            'style': match.group(4),
            'description': match.group(5),
            'lon': float(match.group(6)),
            'lat': float(match.group(7)),
            'tags': tags,
        })
    return result


def load_buildings():
    """读取经典建筑数据。"""
    return _extract_buildings()


def load_timeline_events():
    """读取珞珈时光轴关键事件。"""
    text = _read_text(TIMELINE_FILE)
    events = []
    for year, label in re.findall(r'\{\s*year:\s*(\d+),\s*label:\s*"([^"]+)"\s*\}', text):
        events.append({'year': int(year), 'label': label})
    events.sort(key=lambda x: x['year'])
    return events


# ============ 校园路网与实际配送距离 ============
AREA_CENTERS = {
    '文理学部': (114.3575, 30.5390),
    '工学部': (114.3595, 30.5455),
    '信息学部': (114.3540, 30.5305),
    '医学部': (114.3510, 30.5560),
    '口腔医学院': (114.3606, 30.5245),
}
_ROAD_GRAPH_CACHE = None


def _haversine_meters(lon1, lat1, lon2, lat2):
    radius = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def address_coordinates(address):
    """把地址转换为 WGS84 坐标；优先真实地图点位，其次学部中心。"""
    if is_excluded_map_address(address):
        return None
    place = find_map_place(address)
    if place and place.get('lon') is not None and place.get('lat') is not None:
        try:
            return float(place['lon']), float(place['lat'])
        except (TypeError, ValueError):
            pass
    area = detect_area(address)
    return AREA_CENTERS.get(area)


def load_campus_roads():
    text = _read_text(GEO_FILE)
    data = _extract_js_array(text, 'export const ROADS: GeoLine[] = ')
    return [r for r in data if isinstance(r, dict) and isinstance(r.get('pts'), list)]


def _road_graph():
    global _ROAD_GRAPH_CACHE
    if _ROAD_GRAPH_CACHE is not None:
        return _ROAD_GRAPH_CACHE

    nodes = {}
    adjacency = {}
    for road in load_campus_roads():
        pts = road.get('pts') or []
        for i in range(len(pts) - 1):
            try:
                lon1, lat1 = float(pts[i][0]), float(pts[i][1])
                lon2, lat2 = float(pts[i + 1][0]), float(pts[i + 1][1])
            except (TypeError, ValueError, IndexError):
                continue
            key1 = (round(lon1, 6), round(lat1, 6))
            key2 = (round(lon2, 6), round(lat2, 6))
            nodes[key1] = (lon1, lat1)
            nodes[key2] = (lon2, lat2)
            weight = _haversine_meters(lon1, lat1, lon2, lat2)
            adjacency.setdefault(key1, []).append((key2, weight))
            adjacency.setdefault(key2, []).append((key1, weight))

    _ROAD_GRAPH_CACHE = (nodes, adjacency)
    return _ROAD_GRAPH_CACHE


def _nearest_road_node(lon, lat):
    nodes, _ = _road_graph()
    best_key = None
    best_distance = None
    for key, (nlon, nlat) in nodes.items():
        distance = _haversine_meters(lon, lat, nlon, nlat)
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best_key = key
    return best_key, best_distance


def route_distance_meters(lon1, lat1, lon2, lat2):
    """实际/调度路程估算：优先走 whu-campus-map 路网，缺失时按直线路程估算。"""
    straight = _haversine_meters(lon1, lat1, lon2, lat2)
    if straight <= 1:
        return 0.0

    node1, snap1 = _nearest_road_node(lon1, lat1)
    node2, snap2 = _nearest_road_node(lon2, lat2)
    if node1 is None or node2 is None or snap1 is None or snap2 is None:
        return straight * 1.25
    if snap1 > 350 or snap2 > 350:
        return straight * 1.25

    nodes, adjacency = _road_graph()
    distances = {node1: 0.0}
    queue = [(0.0, node1)]
    while queue:
        cost, current = heapq.heappop(queue)
        if current == node2:
            return round(snap1 + cost + snap2, 1)
        if cost > distances.get(current, float('inf')):
            continue
        for neighbor, weight in adjacency.get(current, []):
            new_cost = cost + weight
            if new_cost < distances.get(neighbor, float('inf')):
                distances[neighbor] = new_cost
                heapq.heappush(queue, (new_cost, neighbor))
    return straight * 1.25


def route_distance_between_addresses(origin_address, dest_address):
    origin = address_coordinates(origin_address)
    dest = address_coordinates(dest_address)
    if not origin or not dest:
        return None
    return route_distance_meters(origin[0], origin[1], dest[0], dest[1])


def _extract_map_places(path):
    text = _read_text(path)
    pattern = re.compile(
        r'\{\s*id:\s*"([^"]+)".*?name:\s*"([^"]+)".*?lon:\s*([0-9.]+).*?lat:\s*([0-9.]+)',
        re.S,
    )
    places = []
    for match in pattern.finditer(text):
        try:
            places.append({
                'id': match.group(1),
                'name': match.group(2),
                'lon': float(match.group(3)),
                'lat': float(match.group(4)),
            })
        except ValueError:
            continue
    return places


def load_campus_map_places():
    """真实地图点位（POI + 经典建筑），按名称长度降序。"""
    global _MAP_PLACES_CACHE
    if _MAP_PLACES_CACHE is None:
        places = []
        for poi in load_map_pois():
            places.append({
                'id': poi.get('id', ''),
                'name': poi.get('name', ''),
                'lon': poi.get('lon'),
                'lat': poi.get('lat'),
                'cat': poi.get('cat', ''),
                'note': poi.get('note', ''),
            })
        places.extend(_extract_map_places(BUILDINGS_FILE))
        deduped = {}
        for place in places:
            deduped[str(place.get('id') or place.get('name'))] = place
        places = sorted(
            deduped.values(),
            key=lambda p: len(normalize_address(p.get('name'))),
            reverse=True,
        )
        _MAP_PLACES_CACHE = places
    return _MAP_PLACES_CACHE


def find_map_place(address):
    text = normalize_address(address)
    if not text:
        return None
    for place in load_campus_map_places():
        name = normalize_address(place.get('name'))
        if name in REMOVED_MAP_POIS:
            continue
        if name and name in text:
            return place
    return None


def _area_from_map_name(name):
    text = normalize_address(name)
    if '口腔' in text or '广埠屯' in text:
        return '口腔医学院'
    if '信息' in text or '星湖' in text or '星园' in text:
        return '信息学部'
    if '工学部' in text or '工学' in text or '田园' in text:
        return '工学部'
    if '医学部' in text or '中南医院' in text:
        return '医学部'
    return '文理学部'


def _area_from_coordinates(lon, lat):
    try:
        lon = float(lon)
        lat = float(lat)
    except (TypeError, ValueError):
        return ''
    if lat <= 30.5265:
        return '口腔医学院'
    if lat >= 30.5525:
        return '医学部'
    if 30.5270 <= lat <= 30.5335 and 114.3480 <= lon <= 114.3595:
        return '信息学部'
    if 30.5435 <= lat <= 30.5490 and 114.3510 <= lon <= 114.3635:
        return '工学部'
    if 30.5335 <= lat <= 30.5520 and 114.3480 <= lon <= 114.3680:
        return '文理学部'
    return ''


def _area_from_place(place):
    area = _area_from_map_name(place.get('name'))
    if area == '文理学部':
        area = _area_from_coordinates(place.get('lon'), place.get('lat')) or area
    return area


def is_excluded_map_address(address):
    text = normalize_address(address)
    return any(name in text for name in EXCLUDED_MAP_PLACES)


def map_place_info(address):
    excluded = is_excluded_map_address(address)
    place = None if excluded else find_map_place(address)
    area = ''
    if place:
        area = _area_from_place(place)
    return {
        'source': 'whu-campus-map',
        'place': place,
        'area': area,
        'outOfCampus': excluded,
        'excludedPlaces': list(EXCLUDED_MAP_PLACES),
    }


def validate_campus_address(address):
    if is_excluded_map_address(address):
        return False, '该地址不在武汉大学校园地图范围内，暂不配送'
    return True, ''


def detect_area(address, fallback=''):
    text = normalize_address(address)
    fallback = fallback if fallback in CAMPUS_AREAS else ''
    if not text:
        return fallback
    if is_excluded_map_address(text):
        return ''
    if '弘博' in text or '三环' in text:
        return '文理学部'
    place = find_map_place(text)
    if place:
        return _area_from_place(place)
    if ('口腔' in text or '广埠屯' in text or '门诊大楼' in text
            or '发热门诊' in text or '老年病科' in text):
        return '口腔医学院'
    for area in ('文理学部', '工学部', '信息学部', '医学部'):
        if area in text:
            return area
    if _contains_any(text, ('松园', '田园', '工学部', '工学')):
        return '工学部'
    if re.search(r'工\s*\d+\s*舍', text):
        return '工学部'
    if _contains_any(text, ('桂园', '梅园', '枫园', '樱园', '湖滨',
                            '珞珈山', '宋卿', '老斋舍', '樱顶', '珞涵')):
        return '文理学部'
    if _contains_any(text, ('星湖', '星园', '国软', '星湖园', '信息学部',
                            '星湖园食堂', '信息学部CBD')):
        return '信息学部'
    if re.search(r'星\s*\d+\s*舍', text):
        return '信息学部'
    if _contains_any(text, ('医学部', '杏园', '杏林', '医学院')):
        return '医学部'
    if re.search(r'杏\s*\d+\s*舍', text):
        return '医学部'
    return fallback


def detect_subarea(address):
    text = normalize_address(address)
    if '弘博' in text:
        return '弘博'
    if '三环' in text:
        return '三环'
    return ''
