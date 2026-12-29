# whu-campus-map/data

武汉大学校园地图的真实地图数据目录。

Flask 运行时通过 `DataProcess/mapprocess.py` 和 `DataProcess/LuoJiaTime.py` 读取这些文件。

## 文件

| 文件 | 内容 |
|---|---|
| `poi.ts` | 校园 POI：名称、分类、经纬度、备注 |
| `buildings.ts` | 经典建筑：名称、年代、风格、简介、经纬度、标签 |
| `timeline.ts` | 珞珈时光轴历史事件 |
| `geo.ts` | 校园路网、湖岸线和区域范围 |

## 坐标与地图

- 所有坐标采用 WGS84。
- 在高德地图上展示时会转换为 GCJ-02。
- `WHUmap.pdf` 只保留边界线参考，真实地图以本目录数据为准。
- 扩展地图：
  - 口腔医学院：`data/KouQiangYiXueYuan.png`
  - 弘博：`data/HongBo.png`
  - 三环：`data/SanHuan.png`

## 读取逻辑

主要函数：

```text
mapprocess.load_map_pois()
mapprocess.load_buildings()
mapprocess.load_timeline_events()
mapprocess.load_campus_roads()
mapprocess.find_map_place()
mapprocess.route_distance_meters()
```

## 注意

- `poi.ts` 中对象必须保持 JSON 兼容结构。
- `buildings.ts` 是 TypeScript 对象写法，由正则解析。
- 修改点位后可通过 `/api/luojiatime/data` 检查是否加载成功。
