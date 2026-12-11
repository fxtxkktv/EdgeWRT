#!/bin/sh
# 构建前检查：本地工具链 + OpenWrt 24.10 官方源包可用性
set -e

ROOT=$(cd "$(dirname "$0")/.." && pwd)
IDX="/tmp/edgewrt-owrt-packages.gz"
BASE="https://downloads.openwrt.org/releases/packages-24.10/x86_64/packages"

echo "[check] 检查本地工具 ..."
for cmd in git make rsync ssh curl tar unzip; do
    if command -v "$cmd" >/dev/null 2>&1; then
        echo "[check]   OK  $cmd"
    else
        echo "[check]   MISS $cmd"
    fi
done

echo "[check] 检查 OpenWrt 24.10 官方包可用性 ..."
if curl -fsSL --connect-timeout 15 --max-time 90 "$BASE/Packages.gz" -o "$IDX"; then
    for p in python3 python3-bottle python3-gevent python3-greenlet python3-psutil \
             python3-netifaces python3-cryptodomex python3-requests python3-sqlite3 \
             python3-speedtest-cli python3-zope-interface python3-zope-event \
             bash ocserv openconnect vpnc sing-box dnsmasq curl ca-certificates; do
        if gzip -dc "$IDX" | grep -q "^Package: $p$"; then
            printf '[check]   OK  %s\n' "$p"
        else
            printf '[check]   MISS %s\n' "$p"
        fi
    done
else
    echo "[check] 无法下载官方包索引，跳过在线检查"
fi

echo "[check] 说明: beaker / beautifulsoup4 / netaddr / suricata 官方源缺失，"
echo "[check]        前三者由 sync-app.sh vendor，suricata 由本工程 package/suricata 提供。"
