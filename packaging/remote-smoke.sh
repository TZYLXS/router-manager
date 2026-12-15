#!/bin/bash
# 不经过 fnOS 安装，直接用 NAS 系统 Python 对 FPK 内代码做启动冒烟（临时数据目录，测完即停）。
set -uo pipefail

# 可用 RM_DEVPACK_BASE 或 RM_SERVER_DIR 覆盖实际代码目录。
BASE="${RM_DEVPACK_BASE:-/vol1/@appdata/devpack}"
APP="${RM_SERVER_DIR:-$BASE/router-manager/src/router-manager/app/server}"
V="/tmp/rm-smoke"
rm -rf "${V}"
mkdir -p "${V}/logs"

cd "${APP}"
RM_DATA_DIR="${V}" RM_LOG_DIR="${V}/logs" RM_HOST=127.0.0.1 RM_PORT=8890 \
  /usr/bin/python3 -m app.main >"${V}/out.log" 2>&1 &
PID=$!

sleep 2.5

echo "== /api/health =="
curl -s --noproxy '*' --max-time 5 http://127.0.0.1:8890/api/health || echo "curl health failed"
echo
echo "== /api/devices =="
curl -s --noproxy '*' --max-time 5 http://127.0.0.1:8890/api/devices | head -c 500 || echo "curl devices failed"
echo
echo "== / (index head) =="
curl -s --noproxy '*' --max-time 5 http://127.0.0.1:8890/ | head -c 120 || echo "curl index failed"
echo

kill "${PID}" 2>/dev/null || true
wait "${PID}" 2>/dev/null || true

echo "== server output tail =="
tail -n 20 "${V}/out.log" 2>/dev/null
