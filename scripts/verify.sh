#!/usr/bin/env bash
# 交付前核对：字节码编译 + 全量端到端自测（Flask 测试客户端 + 临时 SQLite，
# 含 T1–T9 既有打印/词表/指定闭环与 T10 预习推荐：跨篇共用、异音分开、
# 勾选入库、改音重算、校音暂停、6 篇/36 种边界、求解器对拍）。
# 用法：bash scripts/verify.sh
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python3}"

# 受限环境下若依赖装在项目内 .pydeps，自动加入路径（正常 pip install 后无此目录也无妨）
if [ -d ".pydeps" ]; then
  export PYTHONPATH="$(pwd)/.pydeps:${PYTHONPATH:-}"
fi

echo "== 1/2 编译检查 =="
"$PYTHON" -m compileall -q app run.py tests scripts/demo_prep.py

echo "== 2/2 端到端自测 =="
"$PYTHON" tests/selftest.py
