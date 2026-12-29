# 武汉大学校园通 · WHU Campus Map

一个面向武汉大学的网页版校园导览项目：**真实在线地图 + 三维示意模型 + 时光轴 + 建筑详情**。
An open-source web campus guide for Wuhan University: real online basemaps, an interactive 3D campus model, a history timeline, and building detail pages.

## ✨ 功能

**真实在线地图（默认首页 `/`）**
- 4 种底图一键切换：矢量（高德·中文标注）/ 影像+路网 / OSM 标准 / Esri 影像
- 80+ 真实经纬度 POI：教学楼、宿舍园区、食堂、运动场馆、图书馆、医疗点、校门、公交与地铁
- 搜索定位、类别图层开关、点击弹窗（含建筑详情入口）
- 覆盖文理学部、工学部、信息学部、医学部及周边交通节点

**3D 校园模型（`/3d`）**
- Three.js / React Three Fiber 实时渲染：地形起伏、东湖水面、真实路网、建筑体量与历史建筑屋顶造型
- 四季 × 日夜光照（太阳/月亮、星空、雾）、轨道环绕、点击建筑、搜索后镜头自动飞行

**其他**
- `/map` 平面导览页：图例、热门打卡、出行贴士、珞珈时光轴（1893—2026 可拖动年份轴）、珞珈八景叙事
- `/timeline` 全屏时光轴；`/buildings/[id]` 8 座经典建筑详情页（SSG）

## 🧱 技术栈

Node.js 26（npm 11）· Next.js 16（App Router · Turbopack · React Compiler 未启用）· React 19 · TypeScript 5.9 · Tailwind CSS 4 · Leaflet（在线底图）· Three.js 0.188 + @react-three/fiber 9 + @react-three/drei 10（3D）· GSAP（时光轴拖动与首屏动画）· Framer Motion（卡片与叙事动画）

## 🚀 快速开始

需要 **Node.js ≥ 20.9**（本项目在 Node 26.13.1 + npm 11.20.0 上开发与验证；`.nvmrc` 已固定为 26）。

```bash
npm install
npm run dev          # 开发模式 http://localhost:3000
# 或
npm run build && npm run start -- -H 0.0.0.0 -p 3000
```

其他脚本：`npm run typecheck`（tsc 类型检查）、`npm run clean`（清除 `.next`）。

**实测环境**：Node.js 26.13.1 + npm 11.20.0（Windows），`npm install`、`npm run typecheck`、`npm run build`、`npm run start` 与 `npm run dev` 均已验证通过；`package.json` 中的 `engines` / `packageManager` 会把环境约束到 Node ≥ 20.9、npm ≥ 11。

> 在线底图需要浏览器联网；3D 场景需要支持 WebGL 的浏览器。

## 📁 目录结构

```
app/                    页面：/ 真实地图、/3d 三维模型、/map 平面导览、/timeline、/buildings/[id]
components/             CampusMap(在线地图壳)、OnlineMap、campus3d/(Scene, Experience)、Timeline 等
components/campus3d/    Scene.tsx 3D 场景 · Experience.tsx 3D 交互壳
data/                   poi.ts 全校 POI 台账 · buildings.ts 经典建筑 · geo.ts 路网与湖岸几何 · timeline.ts
lib/                    ThemeContext(四季/日夜) · world3d(经纬度→米、地形、体量规则) · 其他工具
docs/使用说明.md         使用与部署说明
```

## 🗺️ 数据来源与许可

- **点位 / 道路 / 湖岸几何**：OpenStreetMap 数据（© OpenStreetMap contributors，[ODbL](https://opendatacommons.org/licenses/odbl/)），经本书目整理为 `data/poi.ts`、`data/geo.ts`。
- **在线底图**：由第三方瓦片服务提供（高德地图 / OpenStreetMap / Esri）。本项目仅提供技术接入示例，**请在使用与二次分发前自行确认并遵守对应服务条款**。
- **建筑年代与文案**：参考公开资料整理，欢迎勘误。
- **本项目代码**：[MIT License](./LICENSE)。

## ⚠️ 免责声明

本项目为个人学习与展示用途，**非武汉大学官方产品**；地图为示意与整理结果，建筑尺寸、通行规则（门禁开放时间、樱花季预约、校车时刻等）请以学校官方发布为准。

## 🤝 贡献

- 新增/修正点位：编辑 `data/poi.ts`（一个对象一行：`id / name / cat / lon / lat / note`）
- 调整 3D 体量：`lib/world3d.ts` 的 `massFor()`；地形与湖岸判定同文件
- 样式：Tailwind CSS 4 无需配置文件，全局样式与主题变量在 `app/globals.css`
- 欢迎提交 Issue / PR 修正坐标、补充建筑与无障碍信息
