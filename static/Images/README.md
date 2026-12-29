# static/Images

项目图片资源目录。

## 内容

- 商家 logo、商家封面
- 菜品图片
- 校园卡图片
- 用户上传头像
- `foodimages/`：菜品图片子目录

## 运行方式

Flask 静态资源路径：

```text
/static/Images/文件名
```

头像上传会通过 `DataProcess/Change.py` 写入该目录。

## 注意

- 图片文件名建议使用英文、数字或已有中文文件名，避免特殊字符。
- 前端通过 `/static/Images/...` 或后端返回的图片 URL 访问。
