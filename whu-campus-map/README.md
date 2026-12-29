# whu-campus-map

原武汉大学校园地图项目目录。

经过重构，当前项目不再直接运行 Next.js，地图、时间轴和 3D 建筑体量功能已经迁移到 Flask：

```text
DataProcess/LuoJiaTime.py
DataProcess/mapprocess.py
templates/Students/LuoJiaTime.html
```

## 当前目录

| 路径 | 内容 |
|---|---|
| `data/` | 真实地图数据：POI、建筑、时间轴、路网 |
| `page.tsx` | 原 Next.js 首页源码（已上移到根目录） |
| `layout.tsx` | 原 Next.js 布局源码 |
| `map/` | 原 Next.js 平面地图页面源码 |
| `timeline/` | 原 Next.js 时间轴页面源码 |
| `3d/` | 原 Next.js 3D 页面源码 |
| `buildings/` | 原 Next.js 建筑详情源码 |
| `globals.css` | 原 Next.js 全局样式 |
| `icon.svg` | 原项目图标 |
| `AGENTS.md` | 原项目代理说明 |
| `使用说明.md` | 原项目使用说明 |
| `README-original.md` | 原 README 备份 |
| `LICENSE` | 原项目许可证 |

## 运行方式

当前 Flask 版本运行时不启动 Next.js。

`whu-campus-map/data` 中的文件会被以下模块读取：

- `DataProcess/mapprocess.py`
- `DataProcess/LuoJiaTime.py`
- `DataProcess/DeliveryAlgorithm.py`
- `DataProcess/Dispatch.py`

访问入口：

```text
http://127.0.0.1:5000/LuoJiaTime
```

Flask 页面负责：

- 读取 `poi.ts` 中的 POI
- 读取 `buildings.ts` 中的经典建筑
- 读取 `timeline.ts` 中的历史事件
- 读取 `geo.ts` 中的校园路网
- 在 Leaflet 地图上叠加建筑体量
- 提供地点搜索、分类筛选和时间轴

## 数据文件

```text
data/poi.ts        POI 点位、分类、坐标、备注
data/buildings.ts  经典建筑、年代、简介、坐标
data/timeline.ts   珞珈时光轴关键事件
data/geo.ts        道路、湖岸、区域边界
```

坐标采用 WGS84。

## 注意

- 原 Next.js 的 `node_modules` 已移动到项目根目录 `node_modules/`。
- 原 `.next` 构建产物已分开存放：
  - `.next/static` → 根目录 `static/`
  - `.next` 其余文件 → `data/whu-campus-map-next/`
- 原 `components/`、`lib/` 等 Next 运行依赖已删除。
- 当前地图点位的展示和读取以 Flask 的 `LuoJiaTime` 为准。
- 3D 建筑体量不再作为独立「3D 校园」页面，而是叠加在校园地图底图上。
