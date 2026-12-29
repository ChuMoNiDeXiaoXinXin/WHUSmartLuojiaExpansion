"""在临时目录里运行单元测试，避免污染仓库中的 data/ 与 static/Images。

用法：
    python tests/run.py                    # 等价于 discover -s tests -q
    python tests/run.py discover -s tests -v
    python tests/run.py tests.testregistration -v

做法：把项目最小运行集（app.py / DataProcess / data / static / templates / tests）
复制到一个系统临时目录，在副本里执行 unittest。
测试写入的都是副本，仓库文件不会被改动；测试全部通过时临时目录自动删除，
失败时保留并打印路径，方便进去看残留数据。
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 需要复制到临时目录的内容（其余一律不带）
COPY_ITEMS = ("app.py", "DataProcess", "data", "static", "templates", "tests", "requirements.txt")

# 体积大、且测试用不到 / 已 gitignore 的目录
SKIP_DIRS = {
    ".git", ".idea", ".vscode", ".venv", "venv", "__pycache__", "node_modules",
    ".markmira", "whu-campus-map-next", "chunks", "media", "BuYy1kkGSCJ2cXawcMn_e",
}
SKIP_SUFFIXES = (".pyc", ".pyo", ".log", ".bak", ".tmp")


def _ignore(dirpath, names):
    ignored = []
    for name in names:
        if name in SKIP_DIRS or name.endswith(SKIP_SUFFIXES):
            ignored.append(name)
    return ignored


def main(argv):
    extra = argv[1:]

    tmp_root = Path(tempfile.mkdtemp(prefix="whu-tests-"))
    sandbox = tmp_root / ROOT.name
    sandbox.mkdir(parents=True)

    for item in COPY_ITEMS:
        src = ROOT / item
        if not src.exists():
            continue
        if src.is_dir():
            shutil.copytree(src, sandbox / item, ignore=_ignore)
        else:
            shutil.copy2(src, sandbox / item)

    cmd = [sys.executable, "-m", "unittest"] + (extra or ["discover", "-s", "tests", "-q"])
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")

    print(f"[tests] sandbox: {sandbox}", flush=True)
    code = subprocess.call(cmd, cwd=str(sandbox), env=env)

    if code == 0:
        shutil.rmtree(tmp_root, ignore_errors=True)
    else:
        print(f"[tests] FAILED - sandbox kept for inspection: {sandbox}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
