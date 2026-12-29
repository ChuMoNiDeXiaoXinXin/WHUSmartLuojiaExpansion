# static

Flask 静态资源目录。

## 目录

| 目录 | 作用 |
|---|---|
| `css/` | 自定义页面样式 |
| `js/` | 前端公共脚本 |
| `Images/` | 商家、菜品、头像等图片 |
| `chunks/` | 原 Next.js 构建产物（当前 Flask 运行不使用） |
| `media/` | 原 Next.js 媒体资源（当前 Flask 运行不使用） |
| `BuYy1kkGSCJ2cXawcMn_e/` | 原 Next.js 构建产物（当前 Flask 运行不使用） |

## 运行方式

Flask 会自动把该目录映射到：

```text
/static/...
```

页面通过：

```html
<link rel="stylesheet" href="/static/css/...">
<script src="/static/js/..."></script>
<img src="/static/Images/...">
```

加载资源。

`css/`、`js/`、`Images/` 是当前实际使用的目录。

`chunks/`、`media/` 和随机名称目录来自原 whu-campus-map 的 `.next/static`，仅保留作构建资料，不参与 Flask 页面运行。

## 注意

- 删除 `chunks/`、`media/` 等 Next 构建资源不会影响 Flask 功能。
- 头像和图片上传会写入 `static/Images/`。
