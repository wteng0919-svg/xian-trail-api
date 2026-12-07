#!/usr/bin/env bash
# 启动脚本：自动找到"装了依赖的那个 Python"，再起 uvicorn。
#
# 为什么需要它：
#   机器上同时有系统 python3.14、conda base、conda fastapi-env，
#   但只有 fastapi-env 装了 fastapi/uvicorn。以前要在终端里手动
#   `conda activate fastapi-env`，一旦忘了就会报 "uvicorn: command not found"。
#   现在不用记了，直接 ./run.sh。
#
# 用法：
#   ./run.sh                # 127.0.0.1:8000
#   PORT=8080 ./run.sh      # 换端口
#   HOST=0.0.0.0 ./run.sh   # 允许局域网访问

set -euo pipefail
cd "$(dirname "$0")"

PORT="${PORT:-8000}"
HOST="${HOST:-127.0.0.1}"

find_python() {
  # 1) 项目自带虚拟环境（最推荐，和别的项目隔离）
  if [ -x ".venv/bin/python" ] && .venv/bin/python -c "import fastapi, uvicorn" 2>/dev/null; then
    echo ".venv/bin/python"
    return
  fi
  # 2) 本机现成的 conda 环境
  local conda_py="$HOME/miniconda3/envs/fastapi-env/bin/python"
  if [ -x "$conda_py" ] && "$conda_py" -c "import fastapi, uvicorn" 2>/dev/null; then
    echo "$conda_py"
    return
  fi
  # 3) 当前 shell 里的 python3
  if command -v python3 >/dev/null 2>&1 && python3 -c "import fastapi, uvicorn" 2>/dev/null; then
    echo "python3"
    return
  fi
  echo ""
}

PY="$(find_python)"
if [ -z "$PY" ]; then
  cat >&2 <<'EOF'
找不到装好依赖的 Python 环境。任选一种：

  A. 用 conda（本机已有）：
     conda create -n fastapi-env python=3.11 -y
     conda activate fastapi-env
     pip install -r requirements.txt

  B. 用 venv（推荐，和项目绑定）：
     python3 -m venv .venv
     .venv/bin/pip install -r requirements.txt

装完再执行 ./run.sh
EOF
  exit 1
fi

if [ ! -f ".env" ]; then
  echo "缺少 .env：先 cp .env.example .env 再填 DATABASE_URL" >&2
  exit 1
fi

echo "使用解释器: $PY"
echo "接口文档  : http://$HOST:$PORT/docs"
echo

exec "$PY" -m uvicorn app.main:app --reload --host "$HOST" --port "$PORT"
