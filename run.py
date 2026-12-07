"""本地开发启动入口：python run.py 后访问 http://127.0.0.1:8000

若项目根目录存在 .pydeps（离线/受限环境用 pip --target 或拷贝依赖生成），
会自动加入 sys.path；常规安装了 requirements.txt 的环境不受影响。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_VENDOR = os.path.join(_HERE, ".pydeps")
if os.path.isdir(_VENDOR) and _VENDOR not in sys.path:
    sys.path.insert(0, _VENDOR)

from app import create_app  # noqa: E402

app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=False)
