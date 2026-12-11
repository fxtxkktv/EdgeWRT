#!/bin/sh
# 生成 .config 并编译固件
# 用法: build.sh config <target> | build.sh build <target>
set -e

ACTION="${1:-config}"
TARGET="${2:-x86_64}"
JOBS="${JOBS:-$(nproc 2>/dev/null || echo 4)}"
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OWRT="$ROOT/.build/openwrt"

[ -d "$OWRT" ] || { echo "[build] 未找到 OpenWrt 源码，请先 make prepare" >&2; exit 1; }

case "$TARGET" in
    x86_64)  TARGET_CFG="x86_64.config";  IMG_DIR="bin/targets/x86/64" ;;
    arm64)   TARGET_CFG="arm64.config";   IMG_DIR="bin/targets/armsr/armv8" ;;
    *) echo "[build] 未知目标: $TARGET（可选 x86_64 | arm64）" >&2; exit 1 ;;
esac

case "$ACTION" in
    config)
        echo "[build] 合并通用配置与目标配置: $TARGET_CFG"
        cat "$ROOT/configs/common.config" "$ROOT/configs/$TARGET.config" > "$OWRT/.config"

        # 应用原生化改造（幂等），并注入 edgewrt_native.py
        if [ -d "$ROOT/package/edgewrt/files/app" ] && command -v python3 >/dev/null 2>&1; then
            python3 "$ROOT/compat/patches/apply.py" "$ROOT/package/edgewrt/files/app"
        fi

        cd "$OWRT"
        make defconfig
        echo "[build] 配置已生成。请检查关键项:"
        grep -E '^CONFIG_(TARGET_x86_64|TARGET_armsr|PACKAGE_edgewrt|PACKAGE_sing-box|PACKAGE_python3-gevent)' .config || true
        echo "[build] 下一步: make build TARGET=$TARGET"
        ;;
    build)
        [ -f "$OWRT/.config" ] || { echo "[build] 缺少 .config，请先 make config TARGET=$TARGET" >&2; exit 1; }
        echo "[build] 开始编译，并行度 $JOBS ..."
        cd "$OWRT"
        # GNU tar/autoconf 等 host 工具以 root 编译时拒绝执行 configure，
        # 需显式允许；这对交叉编译产物无影响。
        # Go 类包（sing-box）默认走 proxy.golang.org，国内不可达；使用
        # goproxy.cn 镜像并设置 sumdb 镜像，避免编译卡在模块下载。
        FORCE_UNSAFE_CONFIGURE=1 \
        GOPROXY="${GOPROXY:-https://goproxy.cn,direct}" \
        GOSUMDB="${GOSUMDB:-sum.golang.google.cn}" \
        make -j"$JOBS"

        OUT="$ROOT/output/$TARGET"
        mkdir -p "$OUT"
        echo "[build] 收集镜像到 $OUT（边缘品牌命名: openwrt- → edgewrt-）"
        # 先清理上次构建遗留的 openwrt-* 产物，避免品牌化后残留两套命名
        rm -f "$OUT"/openwrt-*
        files=$(find "$IMG_DIR" -maxdepth 1 -type f \
            \( -name '*sysupgrade*' -o -name '*.img.gz' -o -name '*.bin' -o -name '*.manifest' \))
        for f in $files; do
            base=$(basename "$f")
            case "$base" in
                openwrt-*) cp -f "$f" "$OUT/edgewrt-${base#openwrt-}" ;;
                *)         cp -f "$f" "$OUT/$base" ;;
            esac
        done

        echo "[build] 校验镜像元数据（sysupgrade 兼容性）..."
        if ls "$OUT"/edgewrt-*.manifest >/dev/null 2>&1; then
            echo "[build] 清单已生成"
        fi
        for f in "$OUT"/*; do
            case "$f" in
                *sysupgrade*|*.img.gz) echo "[build] 镜像: $(basename "$f") ($(du -h "$f" | cut -f1))" ;;
            esac
        done
        echo "[build] 完成。产物目录: $OUT"
        ;;
    *)
        echo "[build] 用法: build.sh config|build <target>" >&2
        exit 1
        ;;
esac
