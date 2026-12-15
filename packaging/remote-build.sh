#!/bin/bash
# 在 NAS 上解包并使用 fnpack 1.3.4 构建已签名 FPK。
# 由本机通过 nas.py 调用：bash remote-build.sh <version>
set -euo pipefail

VER="${1:-1.0.0}"
# 构建机工作根目录（fnpack、证书、源码解包目录均在其下）。
# 默认值为通用示例路径；实际路径通过环境变量覆盖，避免写入个人目录与卷名：
#   RM_DEVPACK_BASE=/volX/@appdata/<your-devpack> bash remote-build.sh [version]
BASE="${RM_DEVPACK_BASE:-/vol1/@appdata/devpack}"
PKGROOT="${BASE}/router-manager"
TAR="${PKGROOT}/router-manager-${VER}-src.tar.gz"
FN="${BASE}/fnpack-1.3.4"
export HOME="${BASE}"

echo "== [1/6] 检查输入 =="
ls -l "${TAR}"
# 注意：pipefail 下 `cmd | head` 可能因 SIGPIPE(141) 终止脚本，整体 `|| true` 兜底。
("${FN}" version 2>/dev/null || "${FN}" --version 2>&1 || "${FN}" --help 2>&1 || true) | head -3 || true

echo "== [2/6] 解包 =="
cd "${PKGROOT}"
rm -rf src
mkdir -p src
tar xzf "${TAR}" -C src
APP="${PKGROOT}/src/router-manager"
[ -f "${APP}/manifest" ] || { echo "manifest 缺失: ${APP}"; exit 1; }
chmod +x "${APP}"/cmd/*

echo "== [3/6] NAS Python 语法检查 =="
/usr/bin/python3 -m py_compile \
  "${APP}/app/server/app/"*.py \
  "${APP}/app/server/app/adapters/"*.py
echo "py_compile OK"
# py_compile 会生成 __pycache__/*.pyc；发布包不携带字节码缓存，fnpack build 前清除。
find "${APP}" -type d -name __pycache__ -prune -exec rm -rf {} +
find "${APP}" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
echo "clean bytecode OK"

echo "== [4/6] 证书状态 =="
"${FN}" cert status | sed -n '1,20p'

echo "== [5/6] fnpack build =="
cd "${APP}"
rm -f ./*.fpk
"${FN}" build

echo "== [6/6] 产物 =="
ls -la "${APP}"/*.fpk
for f in "${APP}"/*.fpk; do
  [ -e "$f" ] || continue
  echo "--- META-INF in $(basename "$f") ---"
  tar tzf "$f" | grep -E 'META-INF/(checksums.json|developer.crt|signature.json)' || echo "WARN: 未找到签名元数据"
  sha256sum "$f"
done
