# templates

存放 Flask / Jinja2 的 HTML 页面模板。

## 目录

| 目录 / 文件 | 内容 |
|---|---|
| `login.html` | 登录页 |
| `register.html` | 注册页 |
| `Students/` | 学生端页面 |
| `Merchants/` | 普通商家端页面 |
| `SecondHandMerchant/` | 闲置商家端页面 |
| `Deliveries/` | 配送员端页面 |
| `Admin/` | 管理员页面 |

## 运行方式

页面由 Flask 路由 `render_template()` 渲染。

多数页面是移动端网页，使用原生 HTML/CSS/JavaScript，并通过 `fetch` 调用后端 API。

页面中出现的 `{{ canteen_roles }}`、`{{ user_id }}` 等为 Jinja2 注入变量。

## 注意

- 页面中的 Jinja2 表达式在编辑器里可能被误报为 JavaScript 语法错误，实际运行时由 Flask 替换。
- 静态资源统一从 `/static/...` 加载。
