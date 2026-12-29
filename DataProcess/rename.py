# -*- coding: utf-8 -*-
"""术语迁移脚本：把项目中的旧称统一替换为“配送员”。

用法（在任意目录执行均可）：

    python DataProcess/rename.py

脚本只处理文本类文件，自动跳过依赖、构建产物和版本库目录。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SKIP_PARTS = (
    'node_modules', '.git', '.idea',
    'data/whu-campus-map-next', 'static/chunks', 'static/media',
    'DataProcess/rename.py',
)
TEXT_SUFFIXES = {'.py', '.html', '.md', '.js', '.json', '.css'}

OLD_TERM = '\u9a91\u624b'          # 旧称
NEW_TERM = '\u914d\u9001\u5458'    # 配送员


def rename_term(root=None):
    """执行替换，返回 [(文件路径, 替换次数), ...]。"""
    root = Path(root) if root else ROOT
    changed = []
    for path in root.rglob('*'):
        if not path.is_file():
            continue
        normalized = str(path).replace('\\', '/')
        if any(part in normalized for part in SKIP_PARTS):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        if OLD_TERM not in text:
            continue
        count = text.count(OLD_TERM)
        path.write_text(text.replace(OLD_TERM, NEW_TERM),
                        encoding='utf-8', newline='')
        changed.append((str(path), count))
    return changed


def main():
    changed = rename_term()
    for path, count in changed:
        print('%s: %d' % (path, count))
    print('files %d total %d' % (len(changed), sum(n for _, n in changed)))


if __name__ == '__main__':
    main()
