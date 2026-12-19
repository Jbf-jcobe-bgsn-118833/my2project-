#!/usr/bin/env bash
# 搏击复盘本地工作台启动脚本（仅绑定本机回环）。
# 优先使用 Homebrew 安装的 Python 3.11；可通过环境变量 PYTHON / PORT 覆盖。
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  if [ -x /usr/local/bin/python3.11 ]; then PY=/usr/local/bin/python3.11
  elif command -v python3.11 >/dev/null 2>&1; then PY="$(command -v python3.11)"
  else PY="$(command -v python3)"; fi
fi
PORT="${PORT:-8765}"

echo "工作台启动中… 浏览器访问 http://127.0.0.1:${PORT}"
echo "解释器: $PY"
exec "$PY" workbench_server.py --host 127.0.0.1 --port "$PORT"
