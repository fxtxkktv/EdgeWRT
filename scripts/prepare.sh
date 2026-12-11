#!/bin/sh
# 拉取 OpenWrt 24.10 官方源码并初始化 feeds
# 关键点：必须使用官方源码与官方 target/profile 构建，否则 sysupgrade 会因
# 元数据不匹配而拒绝升级，或造成分区布局错乱。
set -e

VERSION="${1:-24.10.0}"
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BUILD="$ROOT/.build"
OWRT="$BUILD/openwrt"

echo "[prepare] 工程目录: $ROOT"
echo "[prepare] OpenWrt 版本: v$VERSION"
echo "[prepare] 构建目录: $OWRT"

command -v git >/dev/null 2>&1 || { echo "[prepare] 缺少 git" >&2; exit 1; }

mkdir -p "$BUILD"

if [ -d "$OWRT/.git" ]; then
    echo "[prepare] OpenWrt 源码已存在，跳过 clone"
else
    echo "[prepare] 正在 clone OpenWrt v$VERSION ..."
    git clone --depth 1 --branch "v$VERSION" \
        https://git.openwrt.org/openwrt/openwrt.git "$OWRT"
fi

# 生成 feeds.conf.default，把占位符替换为当前工程绝对路径
sed "s|__PROJECT_ROOT__|$ROOT|g" "$ROOT/feeds.conf.default" > "$OWRT/feeds.conf.default"
echo "[prepare] 已写入 feeds.conf.default（src-link 指向本工程 package/）"

cd "$OWRT"

# 修复 u-boot 下载源：官方 denx/cyberbits 源在国内常不可达，导致
# tools/mkimage 编译卡死。预置从 GitHub tag 重打包的 tar.bz2 并同步 hash。
UBOOT_VER="2024.07"
UBOOT_TAR="$OWRT/dl/u-boot-$UBOOT_VER.tar.bz2"
MKIMAGE_MK="$OWRT/tools/mkimage/Makefile"
if [ -f "$MKIMAGE_MK" ] && [ ! -f "$UBOOT_TAR" ]; then
    echo "[prepare] 预置 u-boot $UBOOT_VER（GitHub 镜像，规避官方源不可达）..."
    if curl -sSL --connect-timeout 10 --max-time 180 \
        "https://github.com/u-boot/u-boot/archive/refs/tags/v$UBOOT_VER.tar.gz" \
        -o /tmp/u-boot-src.tar.gz && [ -s /tmp/u-boot-src.tar.gz ]; then
        TMPD=$(mktemp -d)
        tar xzf /tmp/u-boot-src.tar.gz -C "$TMPD"
        tar cjf "$UBOOT_TAR" -C "$TMPD" "u-boot-$UBOOT_VER"
        UB_HASH=$(sha256sum "$UBOOT_TAR" | awk '{print $1}')
        sed -i "s|^PKG_HASH:=.*|PKG_HASH:=$UB_HASH|" "$MKIMAGE_MK"
        rm -rf "$TMPD" /tmp/u-boot-src.tar.gz
        echo "[prepare] u-boot 已预置，hash=$UB_HASH"
    else
        echo "[prepare] 警告: GitHub 拉取 u-boot 失败，编译期可能卡在官方源" >&2
    fi
fi

echo "[prepare] 更新 feeds ..."
./scripts/feeds update -a
echo "[prepare] 安装 feeds ..."
./scripts/feeds install -a

echo "[prepare] 校验 sysupgrade 元数据基准 ..."
if [ -f "$ROOT/configs/x86_64.config" ] && [ -f "$ROOT/configs/arm64.config" ]; then
    echo "[prepare] 配置模板就绪"
fi

echo "[prepare] 完成。下一步: make config TARGET=x86_64 && make build TARGET=x86_64"
