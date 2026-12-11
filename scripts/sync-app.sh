#!/bin/sh
# 同步 EdgeWRT 业务代码到唯一物理源码目录 package/edgewrt/files/app。
# app/ 是指向该目录的兼容软链接；运行时数据、日志、缓存和私钥不同步。
set -e

HOST="${EDGEWRT_HOST:-root@192.168.1.4}"
SRC="${EDGEWRT_SRC:-/opt/EdgeWRT}"
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PKG_APP="$ROOT/package/edgewrt/files/app"

APP="$ROOT/app"
if [ -L "$APP" ] && [ "$(readlink -f "$APP")" = "$PKG_APP" ]; then
    APP="$PKG_APP"
fi

echo "[sync] 源: $HOST:$SRC"
echo "[sync] 目标: $APP（唯一物理源码目录）"

command -v rsync >/dev/null 2>&1 || { echo "[sync] 缺少 rsync" >&2; exit 1; }

mkdir -p "$APP"

rsync -az --delete \
    --exclude 'data/' \
    --exclude 'logs/' \
    --exclude 'run/' \
    --exclude '__pycache__/' \
    --exclude '*.pyc' \
    --exclude '*.pyo' \
    --exclude 'venv/' \
    --exclude 'systemd/' \
    --exclude 'plugins/ips/log/' \
    --exclude 'plugins/ips/rules/' \
    --exclude 'plugins/sing-box/*.bak' \
    --exclude 'plugins/sing-box/config.json_*' \
    --exclude 'certs/SSL/server-key.pem' \
    --exclude 'certs/SSL/*.key' \
    --exclude '.license' \
    "$HOST:$SRC/" "$APP/"

# 固件运行所需的空目录（sysupgrade 后由 uci-defaults 重建）
mkdir -p "$APP/data" "$APP/logs" "$APP/run"

echo "[sync] 源码同步完成，大小: $(du -sh "$APP" | cut -f1)"

# vendor 纯 Python 依赖：官方源没有 beaker / beautifulsoup4 / netaddr
# 这些是纯 Python 包，直接放进 app/libs/vendor/ 即可跨架构使用。
VENDOR="$APP/libs/vendor"
mkdir -p "$VENDOR"
if command -v python3 >/dev/null 2>&1; then
    echo "[sync] 下载纯 Python 依赖到 libs/vendor ..."
    DL="$ROOT/.build/vendor"
    mkdir -p "$DL"
    python3 -m pip download --no-deps --disable-pip-version-check \
        -d "$DL" \
        "Beaker==1.13.0" "beautifulsoup4==4.14.2" "netaddr==1.3.0" "soupsieve==2.8" \
        || echo "[sync] 警告: pip download 失败，请手动放置 wheel 到 $DL"
    for whl in "$DL"/*.whl; do
        [ -e "$whl" ] || continue
        (cd "$VENDOR" && unzip -oq "$whl") || true
    done
    for tgz in "$DL"/*.tar.gz; do
        [ -e "$tgz" ] || continue
        tar -xzf "$tgz" -C "$VENDOR" || true
    done
    echo "[sync] vendor 目录: $(du -sh "$VENDOR" | cut -f1)"
else
    echo "[sync] 警告: 未找到 python3，跳过 vendor 依赖下载"
fi

if [ "$APP" != "$PKG_APP" ]; then
    mkdir -p "$PKG_APP"
    rsync -az --delete "$APP/" "$PKG_APP/"
    echo "[sync] 已复制到 package/edgewrt/files/app/"
else
    echo "[sync] app 与 files/app 已是同一物理目录，跳过二次复制"
fi

echo "[sync] 完成。唯一物理源码目录: package/edgewrt/files/app/"
