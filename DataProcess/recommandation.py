# -*- coding: utf-8 -*-
"""推荐商家 & 轮播图处理模块（Blueprint 蓝图版）"""
import json
import os
import re
import time
from flask import Blueprint, jsonify
from DataProcess import businesshours

# ---------- 数据路径 ----------
DATA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "Merchants.json"
)
NEW_RECOMMAND = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "merchantrecommand.json"
)
# 新店记录存储文件
NEW_STORE_RECORDS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "newmerchantlist.json"
)

RATE_WEIGHT = 0.64          # 评分权重
SALES_WEIGHT = 0.36         # 销量权重
NEW_STORE_DAYS = 7          # 新店展示期（天）
NEW_STORE_MS = NEW_STORE_DAYS * 24 * 60 * 60 * 1000  # 新店时长（毫秒）

# ================= 创建蓝图 =================
recommand_blueprint = Blueprint("recommand", __name__)

# 只有 4 位数字 id 的商家才能进入首页推荐（排除 13 位学生账号创建的闲置商家）
MERCHANT_ID_PATTERN = re.compile(r'^\d{4}$')


def _is_recommendable(store):
    return bool(
        isinstance(store, dict)
        and MERCHANT_ID_PATTERN.fullmatch(str(store.get('id') or ''))
    )


# ================= 数据读取 =================
def _load_data():
    """统一从 data/Merchants.json 读取商家数据（兼容纯数组格式）"""
    if not os.path.exists(DATA_PATH):
        raise FileNotFoundError(f"数据文件不存在: {DATA_PATH}")
    with open(DATA_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else data.get("merchants", [])

def _read_recommendations(now=None):
    """读取 merchantrecommand.json 中的推荐列表，仅保留营业时间内的商家。"""
    if not os.path.exists(NEW_RECOMMAND):
        return []
    with open(NEW_RECOMMAND, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
            items = data if isinstance(data, list) else data.get("merchants", [])
            result = []
            for item in items:
                if not _is_recommendable(item):
                    continue
                if not businesshours.is_open(item, now):
                    continue
                result.append(businesshours.enrich_merchant(item, now))
            return result
        except Exception:
            return []

# ================= 推荐结果保存 =================
def save_recommendation_result(result):
    """将最终推荐列表写入 data/merchantrecommand.json。
    数据格式与 data/Merchants.json 保持一致（数组内为完整商家对象）。"""
    parent_dir = os.path.dirname(NEW_RECOMMAND)
    if not os.path.exists(parent_dir):
        os.makedirs(parent_dir, exist_ok=True)
    result = [item for item in result if _is_recommendable(item)]
    with open(NEW_RECOMMAND, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

# ================= 新店数据读写 =================
def LoadNewRecommand():
    """读取 data/newmerchantlist.json，格式: [{"id": "", "merchantname": "", "days": ""}]"""
    if not os.path.exists(NEW_STORE_RECORDS):
        return []
    with open(NEW_STORE_RECORDS, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
            return data if isinstance(data, list) else []
        except Exception:
            return []

def SaveNewRecommand(records):
    """将新店记录写入 data/newmerchantlist.json（days 为该店已展示天数）。"""
    parent_dir = os.path.dirname(NEW_STORE_RECORDS)
    if not os.path.exists(parent_dir):
        os.makedirs(parent_dir, exist_ok=True)
    with open(NEW_STORE_RECORDS, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)

# ================= 排序辅助 =================
def _parse_sales(sales):
    """将销量转换为数字，支持 '3567'、'3,567' 格式。"""
    try:
        value = float(str(sales if sales is not None else "0").replace(",", ""))
        return value if value > 0 else 0
    except (ValueError, TypeError):
        return 0
    
def _is_new_store(store):
    """rate 和 sales 均为 0 时，视为新店。"""
    return float(store.get("rate", 0) or 0) == 0 and _parse_sales(store.get("sales")) == 0

def _get_max_sales(stores):
    """以全站最大销量作为归一化基准。"""
    values = [_parse_sales(s.get("sales")) for s in stores]
    return max([0] + values)

def _get_score(store, max_sales):
    """返回归一化到 0~1 的综合评分。"""
    raw_rate = float(store.get("rate", 0) or 0)
    rate = max(0.0, min(raw_rate, 5)) / 5
    sales = _parse_sales(store.get("sales")) / max_sales if max_sales > 0 else 0
    return rate * RATE_WEIGHT + sales * SALES_WEIGHT

# ================= 核心推荐逻辑 =================
def get_recommendations():
    """
    生成一次推荐结果并写入 data/merchantrecommand.json。
    前端只需读取该文件对应的接口即可。
    """
    data = _load_data()
    raw_merchants = data

    # 按分类分组
    categories = {}
    for store in raw_merchants or []:
        if not _is_recommendable(store):
            continue
        category = store.get("category", "未分类")
        categories.setdefault(category, []).append({
            **store,
            "merchantname": store.get("merchantname"),
            "loc": store.get("address"),
        })

    # 读取新店记录
    new_records = LoadNewRecommand()

    all_stores = []
    for category, stores in categories.items():
        for store in stores:
            if store.get("id"):
                all_stores.append(store)

    # 新店记录 key 使用商家id
    record_map = {}
    for rec in new_records:
        record_map[rec.get('id', '')] = rec

    active_new_keys = set()
    for store in all_stores:
        key = store.get("id", "")
        if _is_new_store(store):
            if key not in record_map:
                record_map[key] = {"merchantname": store.get("merchantname", ""), "id": key, "days": 0}
            days = int(record_map[key].get("days", 0))
            store["isNew"] = days < NEW_STORE_DAYS
            if store["isNew"]:
                active_new_keys.add(key)
        else:
            store["isNew"] = False
            record_map.pop(key, None)
    # 更新 days（每天递增），仅保留仍在数据中的新店
    for record in list(record_map.values()):
        if record["id"] in active_new_keys:
            record["days"] = int(record.get("days", 0)) + 1
        else:
            record_map.pop(record["id"], None)
    # 写回新店记录
    SaveNewRecommand(list(record_map.values()))

    max_sales = _get_max_sales(all_stores)
    for store in all_stores:
        store["score"] = round(_get_score(store, max_sales), 4)

    # 保留所有 7 天内新店；每个分类的非新店只保留综合分最高的一家
    new_stores = [s for s in all_stores if s["isNew"]]
    best_store_by_category = {}
    for store in all_stores:
        if store["isNew"]:
            continue
        current_best = best_store_by_category.get(store["category"])
        if current_best is None or store["score"] > current_best["score"]:
            best_store_by_category[store["category"]] = store

    result = new_stores + list(best_store_by_category.values())
    result.sort(key=lambda s: (not s["isNew"], -s["score"]))
    # 写入推荐结果
    save_recommendation_result(result)
    return result

# ================= 蓝图路由（推荐页面接口） =================
@recommand_blueprint.route('/api/student/merchants')
def home_merchants():
    """首页推荐商家接口，读取 merchantrecommand.json"""
    merchants = _read_recommendations()
    return jsonify({"code": 0, "data": merchants})

@recommand_blueprint.route('/api/student/banners')
def home_banners():
    """轮播图接口：取 merchantrecommand.json 中 merchantimage 非空的商家"""
    banners = [
        {"img": m.get("merchantimage", ""), "alt": m.get("id", "")}
        for m in _read_recommendations()
        if isinstance(m, dict) and m.get("merchantimage")
    ]
    return jsonify({"code": 0, "data": banners})
