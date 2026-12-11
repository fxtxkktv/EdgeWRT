# 构建指南

## 1. 构建环境

官方 OpenWrt 24.10 构建需要 Linux 环境（物理机或虚拟机均可）：

- 磁盘：至少 30 GB 可用空间（建议 50 GB）
- 内存：至少 4 GB（建议 8 GB）
- 系统：Ubuntu 22.04 / Debian 12 或同类发行版
- 网络：可访问 `git.openwrt.org` 与 `downloads.openwrt.org`

安装基础依赖：

```bash
sudo apt update
sudo apt install -y build-essential clang flex bison g++ gawk \
  gcc-multilib gettext git libncurses5-dev libssl-dev \
  python3 python3-pip python3-setuptools rsync swig unzip zlib1g-dev \
  file wget curl
```

## 2. 同步业务代码

在开发机（能 ssh 到 192.168.1.4 的机器）执行：

```bash
cd edgewrt-openwrt
make sync
```

该步骤会：

- 从 `root@192.168.1.4:/opt/EdgeWRT` 同步源码，排除 `data/`、`logs/`、大体积日志与规则、`__pycache__`、私钥。
- 下载纯 Python 依赖（beaker / beautifulsoup4 / netaddr / soupsieve）到 `app/libs/vendor/`。
- 把裁剪后的代码复制到 `package/edgewrt/files/app/`，供构建直接使用。

如需指定其他源：

```bash
EDGEWRT_HOST=root@192.168.1.10 EDGEWRT_SRC=/opt/EdgeWRT make sync
```

## 3. 检查依赖

```bash
make check
```

确认所有官方包可用。若某项显示 MISS，不要强行构建，先检查 feeds 是否完整更新。

## 4. 拉取 OpenWrt 源码

```bash
make prepare
```

该步骤 clone 官方 v24.10.0 源码，并用本工程的 `feeds.conf.default` 覆盖（其中 `src-link` 指向本工程 `package/`）。

## 5. 生成配置

```bash
make config TARGET=x86_64
# 或 ARM64
make config TARGET=arm64
```

该步骤会：

1. 合并 `configs/common.config` 与对应目标配置，写入 `.config`。
2. **执行原生化改造**：运行 `compat/patches/apply.py`，对 `files/app/` 做幂等替换并注入 `edgewrt_native.py`。
3. `make defconfig` 展开依赖。

如需微调，可进入构建目录手工 `make menuconfig`：

```bash
make shell
cd .build/openwrt && make menuconfig
```

## 6. 编译

```bash
make build TARGET=x86_64
# 或
JOBS=8 make build TARGET=arm64
```

产物收集到 `output/<target>/`，包括 sysupgrade 镜像与 manifest。

## 7. 产物说明

| 文件 | 用途 |
|---|---|
| `*sysupgrade*.bin` / `*.img.gz` | 从官方 OpenWrt 升级使用 |
| `*.manifest` | 包清单，用于核对依赖是否齐全 |
| `*.img` | 部分平台用于编程器烧录 |

## 8. 常见问题

**Q: 编译时提示某个包不存在。**
A: 执行 `cd .build/openwrt && ./scripts/feeds update -a && ./scripts/feeds install -a` 后重试。

**Q: suricata 编译失败。**
A: 官方 24.10 源没有 suricata，本工程自建。首次构建需在 `package/suricata/Makefile` 填入正确的 `PKG_HASH`，并核对 `DEPENDS` 中的依赖包名是否匹配目标架构。若暂不需要 IPS，可在 `configs/common.config` 中关闭 `CONFIG_PACKAGE_suricata=y` 与 `edgewrt-deps` 中的 `+suricata`。

**Q: 原生化改造会修改我的源码吗？**
A: 只修改 `package/edgewrt/files/app/` 下的副本，不触碰 `app/` 与开发机原始代码。每次 `make config` 都是幂等的。

## 9. 国内网络构建注意事项（已内置修复）

以下坑在实际构建中遇到过，工程脚本已内置处理，**重新 clone 后直接走标准流程即可**：

| 问题 | 现象 | 修复位置 |
|---|---|---|
| Go 模块下载卡死 | sing-box 编译停在 `go: downloading ...`，`proxy.golang.org` 不可达 | `scripts/build.sh` 固化 `GOPROXY=https://goproxy.cn,direct` + `GOSUMDB=off` |
| u-boot 下载卡死 | `tools/mkimage` 停在 `download.pl u-boot-2024.07.tar.bz2`，denx/cyberbits 源不可达 | `scripts/prepare.sh` 从 GitHub tag 拉取并重打包 tar.bz2，自动改写 `PKG_HASH` |
| root 编译 tar 失败 | `tools/tar` configure 报 "refusing to configure as root" | `scripts/build.sh` 的 `FORCE_UNSAFE_CONFIGURE=1` |
| Suricata 需要 Rust + musl std | Suricata 7 强制 Rust；OpenWrt 目标用 musl，glibc 版 Rust std 链接时报 `lseek64/stat64` 符号缺失 | 开发机装 rustup 并加 musl target：`curl -sSf https://sh.rustup.rs \| sh -s -- -y --profile minimal --default-toolchain 1.84.1` 然后 `rustup target add x86_64-unknown-linux-musl`。`package/suricata/Makefile` 的 `Build/Configure` 自动把 Rust target 从 OpenWrt triplet 改为 `x86_64-unknown-linux-musl` 并切到 rustup 的 cargo/rustc |
| Suricata 依赖库 | ipk 打包报 `missing dependencies: libpcre2-8.so.0` | 依赖用 `+libpcre2`（OpenWrt 的 8 位 pcre2 在主包，无 `libpcre2-8` 包名） |

**发行版依赖差异**：Ubuntu/Debian 用 `apt install flex bison gawk libncurses5-dev zlib1g-dev libssl-dev libelf-dev ...`；Rocky/RHEL 用 `dnf install ncurses-devel zlib-devel openssl-devel elfutils-libelf-devel ccache libtool autoconf automake pkgconfig ...`（注意包名是 `elfutils-libelf-devel` 而非 `libelf-devel`）。
