# static/js

前端公共脚本。

## 文件

- `auth.js`：登录状态、用户信息、角色同步。
- `message-badge.js`：消息未读角标。
- `send-message.js`：订单消息页面共用逻辑。

## 运行方式

页面通过：

```html
<script src="/static/js/auth.js"></script>
<script src="/static/js/message-badge.js"></script>
<script src="/static/js/send-message.js"></script>
```

加载。

## 说明

- `auth.js` 会调用 `/api/current_user` 同步当前用户。
- `message-badge.js` 会轮询未读消息数。
- `send-message.js` 依赖页面中的 `SEND_MESSAGE_CONFIG` 配置角色。
