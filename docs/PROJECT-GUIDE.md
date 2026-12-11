# EdgeWRT OpenWrt 固件工程手册

> 本文说明两件事:**怎么编译固件**,以及 **EdgeWRT 源码各模块在工程里的位置与职责**。
> 内容以当前工程实际脚本与目录为准,可与 `README.md`、`BUILD.md`、`ARCHITECTURE.md`、`PORTING.md`、`SYSUPGRADE.md` 交叉阅读。

## 1. 工程定位

把原 `192.168.1.4:/opt/EdgeWRT` 上的 Linux x86 路由/VPN 系统,改造成基于官方 OpenWrt 24.10 的原生固件:

- 业务逻辑保留 Python,系统交互层(服务、配置、网络、防火墙、升级)改用 OpenWrt 原生机制:procd(进程管理)、uci(配置)、ubus(内部总线)、netifd(网络守护)、firewall4/nftables(防火墙)、dnsmasq(DHCP/DNS)、sysupgrade(升级)。
- EdgeWRT 是**唯一** Web 管理入口,接管 HTTP 80 / HTTPS 443,不再有 8081 回退端口。SSH 保留为救援通道。
- 注意:manifest 核对显示当前产物仍打包了 `luci` / `uhttpd` 等包,`configs/common.config` 中 `CONFIG_PACKAGE_luci=y` 仍开启。EdgeWRT 通过 `takeover-web` 在运行时停用 uhttpd 并独占 80,Web 入口唯一性成立;但"从镜像中彻底移除 LuCI/uhttpd 包"尚未做到。如需严格移除,关闭相关 CONFIG 并重编。
- 授权接入 Ofeng-License-Server(`https://lic.conn.im`),工具特征固定为 `EDGEWRT`,界面不显示工具特征与服务器地址。
- 配置由 uci 作为唯一事实源;可写数据放 overlay,sysupgrade 升级保留。

当前状态:**x86_64 已完整编译并出包**(产物见 `output/x86_64/`,edgewrt- 前缀命名);**arm64 配置已实测可生成**(defconfig 通过,关键包齐全),尚未产出整机镜像。

---

## 2. 工程目录总览

```
edgewrt-openwrt/
├── Makefile                    顶层命令入口:help / sync / check / prepare / config / build / shell / clean
├── feeds.conf.default          官方 feeds + src-link 指向本工程 package/
├── configs/                    编译配置(通用 + 目标架构)
│   ├── common.config           全功能包配置(edgewrt/依赖/Python/网络栈)
│   ├── x86_64.config           x86/64 目标
│   └── arm64.config            armsr/armv8 目标
├── scripts/                    构建脚本
│   ├── sync-app.sh             从开发机同步业务代码
│   ├── check-deps.sh           检查构建依赖与官方包
│   ├── prepare.sh              拉取 OpenWrt 24.10、初始化 feeds、预置 u-boot
│   └── build.sh                生成 .config 并编译、收集镜像（edgewrt- 前缀）
├── app/                        裁剪后的 EdgeWRT 业务源码(同步副本,不直接安装)
├── package/                    OpenWrt 包定义
│   ├── edgewrt/                 主程序包(procd/uci/hotplug/数据保留 + files/app)
│   ├── edgewrt-deps/            依赖元包
│   ├── suricata/               IPS 包(官方 24.10 源缺失,自建)
│   └── pcre/                   配套依赖
├── compat/                     原生化适配层(源码级改造规则 + 注入模块)
│   ├── patches/apply.py        构建时对源码副本做幂等替换并注入模块
│   └── python/                 注入到固件的适配模块
├── patches/                    预留目录(当前为空)
├── output/<target>/            编译产物(按架构分目录)
├── firmware/                   最终交付镜像与验证截图
└── docs/                       本文档及 BUILD / SYSUPGRADE / PORTING / ARCHITECTURE
```

---

## 3. 编译方法

### 3.1 环境要求

Linux 环境(物理机或虚拟机),Ubuntu 22.04 / Debian 12 或同类发行版:

- 磁盘:至少 30 GB 可用(建议 50 GB)
- 内存:至少 4 GB(建议 8 GB)
- 网络:可访问 `git.openwrt.org`、`downloads.openwrt.org`
- IPS 需要 Rust + musl target(Suricata 7 强制 Rust,详见 3.6)

基础依赖:

```bash
sudo apt update
sudo apt install -y build-essential clang flex bison g++ gawk \
  gcc-multilib gettext git libncurses5-dev libssl-dev \
  python3 python3-pip python3-setuptools rsync swig unzip zlib1g-dev \
  file wget curl
```

### 3.2 标准流程

在工程根目录依次执行:

```bash
make sync                        # ① 同步业务代码(app/)
make check                       # ② 检查依赖与官方包是否齐全
make prepare                     # ③ 拉取 OpenWrt v24.10.0、初始化 feeds
make config TARGET=x86_64        # ④ 生成配置 + 原生化改造(也支持 arm64)
make build  TARGET=x86_64        # ⑤ 编译并收集镜像
```

各步骤的内部动作:

| 命令 | 实际执行 | 说明 |
|---|---|---|
| `make sync` | `scripts/sync-app.sh` | rsync 从 `root@192.168.1.4:/opt/EdgeWRT` 同步,剔除 `data/`、`logs/`、`__pycache__`、私钥等;下载纯 Python 依赖到 `app/libs/vendor/`;复制到 `package/edgewrt/files/app/` |
| `make check` | `scripts/check-deps.sh` | 检查命令与 OpenWrt 包可用性,缺项显示 MISS |
| `make prepare` | `scripts/prepare.sh 24.10.0` | clone 官方源码到 `.build/openwrt`,写入本项目 `feeds.conf.default`(`src-link` 指向 `package/`),预置 u-boot 并改写 `PKG_HASH`,`feeds update -a && install -a` |
| `make config` | `scripts/build.sh config <target>` | 合并 `common.config` + 目标配置写入 `.config`;运行 `compat/patches/apply.py` 做原生化改造;`make defconfig` 展开依赖 |
| `make build` | `scripts/build.sh build <target>` | 带 `FORCE_UNSAFE_CONFIGURE=1`、Go 代理环境变量执行 `make -j$JOBS`;从目标目录收集镜像到 `output/<target>/` |
| `make shell` | 进入 `.build/openwrt` | 手工 `make menuconfig` 微调配置 |
| `make clean` | 删除 `.build` | 保留 `app/` 与 `output/` |

指定其他同步源:

```bash
EDGEWRT_HOST=root@192.168.1.10 EDGEWRT_SRC=/opt/EdgeWRT make sync
```

调整并行度:

```bash
JOBS=8 make build TARGET=x86_64
```

### 3.3 目标架构与产物位置

`scripts/build.sh` 中目标与镜像目录的对应关系:

| TARGET | 配置文件 | OpenWrt target | 镜像来源目录 | 产物目录 |
|---|---|---|---|---|
| `x86_64` | `configs/x86_64.config` | `x86/64`(generic) | `bin/targets/x86/64` | `output/x86_64/` |
| `arm64` | `configs/arm64.config` | `armsr/armv8`(Arm SystemReady 通用 ARM64) | `bin/targets/armsr/armv8` | `output/arm64/` |

两个配置的差异主要在 rootfs 分区大小:x86_64 为 512 MB(业务代码实测约 167 MB,官方默认 104 MB 不够),arm64 为 1024 MB。

收集的文件类型:`*sysupgrade*`、`*.img.gz`、`*.bin`、`*.manifest`。

> 架构说明:`arm64` 这一目标是**通用 ARM64**(适用于 QEMU virt、UEFI 启动的 ARM64 服务器/开发板),不等于任意路由器固件。国内常见路由器 SoC 需要各自的 target:MT7981/MT7986 走 `mediatek/filogic`,RK3568/RK3588 走 `rockchip/armv8`,BCM2711 走 `bcm27xx/bcm2711`,全志走 `sunxi`;MT7621 是 MIPS(`ramips/mt7621`),不属于 ARM。换 target 时改 `configs/<target>.config` 并同步修改 `scripts/build.sh` 的 `IMG_DIR` 即可,通用包配置不变。

### 3.4 配置生成细节

`configs/common.config` 中已选中的关键包:

- 应用:`edgewrt`、`edgewrt-deps`、`suricata`
- Python 运行时与依赖:`python3`、`python3-light`、`python3-sqlite3`、`python3-bottle`、`python3-gevent`、`python3-greenlet`、`python3-psutil`、`python3-netifaces`、`python3-cryptodomex`、`python3-requests`、`python3-certifi`、`python3-charset-normalizer`、`python3-idna`、`python3-urllib3`、`python3-typing-extensions`、`python3-zope-event`、`python3-zope-interface`、`python3-speedtest-cli`、`python3-dns`
- 纯 Python 依赖(beaker / beautifulsoup4 / netaddr / soupsieve)由 `sync-app.sh` vendor 到 `app/libs/vendor/`,跨架构复用,不依赖 opkg 包名

原生化改造(`compat/patches/apply.py`)在 `make config` 时对 `package/edgewrt/files/app/` 副本执行,幂等;**不修改** `app/` 与开发机原始代码。主要替换 Debian 绝对路径(busybox 无此路径)、systemd/SysV/SELinux 相关逻辑、PCRE grep 等,并注入四个适配模块(见 5.2)。

### 3.5 国内网络构建注意事项(已内置)

| 问题 | 现象 | 处理位置 |
|---|---|---|
| Go 模块下载卡死 | sing-box 停在 `go: downloading ...` | `scripts/build.sh` 固化 `GOPROXY=https://goproxy.cn,direct`、`GOSUMDB=sum.golang.google.cn` |
| u-boot 下载卡死 | `tools/mkimage` 停在 denx/cyberbits 源 | `scripts/prepare.sh` 从 GitHub tag 拉取并重打包,自动改写 `PKG_HASH` |
| root 编译 tar 失败 | configure 报 "refusing to configure as root" | `scripts/build.sh` 的 `FORCE_UNSAFE_CONFIGURE=1` |
| Suricata 交叉链接失败 | musl 目标下 `lseek64/stat64` 符号缺失 | 开发机装 rustup 并加 musl target:`rustup target add x86_64-unknown-linux-musl`;`package/suricata/Makefile` 自动切换 Rust target 与 cargo/rustc |
| Suricata 依赖缺库 | 打包报 `missing dependencies: libpcre2-8.so.0` | 依赖用 `+libpcre2`(8 位 pcre2 在主包,无 `libpcre2-8` 包名) |

编译日志中出现 `libgpg-error` 是包名、Kconfig 递归依赖告警是无害提示,均非编译失败。

### 3.6 升级与验证

- 从官方 OpenWrt 24.10 用 `sysupgrade` 升级到本固件,配置由 `/lib/upgrade/keep.d/edgewrt` 保留。
- 保留项:`/overlay/edgewrt`、`/etc/config/edgewrt`、`/usr/share/edgewrt/certs`。
- 本地验证:在测试机 192.168.1.200 上确认 EdgeWRT 监听 80、无 8081 回退、页面与 API 正常。

---

## 4. EdgeWRT 源码各模块目录

### 4.1 `app/` 顶层

| 路径 | 说明 |
|---|---|
| `app/main.py` | 程序入口。91 行:gevent 补丁(**必须在 import bottle 之前**,否则并发请求间响应串扰)、sys.path 装配、日志初始化、全局目录变量、Beaker session 中间件、按 `runSSL` 选择 HTTP/HTTPS、gevent server 启动 |
| `app/libs/` | 基础库与原生化适配层(见 4.3) |
| `app/tools/` | 业务模块,每个文件对应一组 Web 路由(见 4.2) |
| `app/views/` | Bottle 模板(`.tpl`),按功能分目录(见 4.4) |
| `app/assets/` | 前端静态资源:CSS(含 `css/theme-mode.css` 深浅主题)、JS(含 `js/lnm-echarts-theme.js`、bootbox 兼容层、全局弹窗)、fonts、img、kindeditor、bootstrap-select、各图表插件 |
| `app/plugins/` | 各子组件配置模板(见 4.5) |
| `app/sbin/` | shell 启停脚本(见 4.6) |
| `app/config/` | `config.ini`(由 uci 运行时生成)；日志轮转由 `sbin/edgewrt_crontab.sh` 用 busybox shell 原地裁剪,不依赖 logrotate |
| `app/certs/` | 证书目录,`SSL/` 下证书由 `edgewrt-native prepare` 首次启动自签生成到 overlay |
| `app/dashboard/` | sing-box 的 YACD 前端静态站点(index.html + assets) |
| `app/template/` | 数据库升级脚本模板 |
| `app/readme/` | 原项目说明资料 |

### 4.2 `app/tools/` 业务模块与路由规模

路由通过 Bottle 的 `@route()` 装饰器在各模块内注册,`main.py` 导入模块即完成注册。按路由数量排序:

| 文件 | 行数 | 路由数 | 职责 |
|---|---:|---:|---|
| `System.py` | 3204 | 134 | 系统总览、系统信息四图与 API、路由/策略路由、DNS、服务工具、在线测速、资源配置、安全配置、授权页与授权 API、升级与上传等 |
| `Network.py` | 2866 | 44 | 网络接口/配置、限速、DHCP/DNS、静态路由、Web 监控日志、接口状态 API;原生化后直接读 ubus/uci 的真实网络数据 |
| `Singbox.py` | 1090 | 23 | sing-box 出站、路由规则、配置更新与启停 API |
| `IPS.py` | 1296 | 22 | IPS 规则增删改查、事件查询与详情、IPS 启停 API |
| `User.py` | 344 | 11 | 用户与管理员管理、改密、客户端下载 |
| `Login.py` | 135 | 7 | 登录/登出、欢迎页 `/project`、会话校验 |
| `EAPAuth.py` | 148 | 5 | 802.1X 认证 |
| `Resources.py` | 57 | 2 | 静态资源与文件下载 |
| `API.py` | 113 | 0 | 通用 API 辅助函数 |
| `IPS_loganalysis.py` | 462 | 0 | IPS 日志分析 |
| `test_ips_rules.py` | 194 | 0 | IPS 规则测试 |

授权相关路由集中在 `System.py` 顶部:`/license`、`/licenseupdate`、`/api/license/status`、`/api/license/activate`;弹窗片段由 `views/base/_frag_license.tpl`、`_frag_licenseupdate.tpl` 提供。

### 4.3 `app/libs/` 基础库

| 文件 | 说明 |
|---|---|
| `Functions.py` | 位于 `libs/`。`AppServer`(读配置)、`runDaemonTask`(后台任务入口)等通用函数 |
| `Global.py` | 位于 `libs/`。全局变量容器,保存 main.py 设置的目录路径 |
| `SQL.py` | 位于 `libs/`。SQLite 访问封装;监控/配置落库改为 UPSERT,避免 `sysattr` 缺行导致保存失败 |
| `log_config.py` | 日志系统初始化 |
| `edgewrt_native.py` | 注入的原生化适配层:uci/ubus/nft 调用封装 |
| `edgewrt_network.py` | 注入的网络融合层:`ubus network.device/interface` + `uci network/firewall` 驱动的接口数据 |
| `ofeng_license.py` | 注入的授权客户端:RSA 公钥内置、本地验签、离线可用、状态存 overlay |

> `libs/` 集中存放平台无关 pure Python 模块（原 `libs/x86_64/` 已合并），固件内随包打入，不再按架构复制。

### 4.4 `app/views/` 模板目录

| 目录 | 主要页面 |
|---|---|
| `base/` | `base.tpl`、`login.tpl`、`top.tpl`、`menu.tpl`、`index.tpl`(欢迎主页)、`error.tpl`、`filedown.tpl`、`lnm_modal_frame.tpl` / `lnm_modal_form.tpl`(全局 iframe 弹窗),以及 `_frag_*.tpl` 系列弹窗片段(改密、授权、授权更新、系统检查、升级、上传、离线数据上传) |
| `system/` | `systeminfo.tpl`、`license.tpl`、`resconfig.tpl`、`safeconfig.tpl`、`backupset.tpl`、`sysupgrade.tpl`、`sysupgradelog.tpl`、`uploadfile.tpl`、`systemcheck.tpl`、`showlog.tpl` |
| `networks/` | `networkconf.tpl`、`showallfaces.tpl`、`routeconf.tpl`、`staticroute.tpl`、`advroute*.tpl`、`dnsservconf.tpl`、`editdhcpserv.tpl`、`servtools.tpl`、`speedtest.tpl`、限速与日志页 |
| `ips/` | `ips.tpl`、`ips_events.tpl`、`connstatus.tpl`、`safeconfig.tpl` |
| `singbox/` | `singbox.tpl` |
| `trafficserv/` | `traffic*.tpl`、`trafficconf.tpl`、`traffic_realtime.tpl` |
| `vpnserv/` | `vpnservconf.tpl`、`policyconf.tpl`、`certmgr.tpl`、`conncerts.tpl`、`vnodemgr.tpl`、`applog.tpl`、`vpnlog.tpl`、`wsapp.html` |
| `user/` | `user.tpl`、`admin.tpl`、`changepasswd.tpl`、`changeuser.tpl`、`clientdownload.tpl` |
| `802x/` | `802x_auth.tpl` |

弹窗统一机制:`base.tpl` 维护可弹窗白名单(含 `/license`、`/changepasswd`、`/syscheck`、`/sysupgrade`、`/uploadfile` 等),子页面通过 postMessage 上报 iframe 高度,避免高度反馈循环。

### 4.5 `app/plugins/` 配置模板

`dnsmasq/`(dnsmasq.conf)、`ips/`(suricata.yaml、classification/reference/threshold.config)、`ocserv/`(服务端/客户端/认证配置)、`sing-box/`(config.json、cf_singbox.conf)、`backupset/`。防火墙策略由 nftables 直接下发，不再生成 iptables/ipset 文件。

### 4.6 `app/sbin/` shell 脚本

`network-rule.sh`、`edgewrt_crontab.sh`、`ocservconn.sh`、`vpnc-script`。DNS/DHCP、VPN 客户端（vpnconn）、网络连接规则（networks）以及 Web/Suricata/Sing-box/ocserv 的服务启停统一由 `edgewrt-service` 控制，原 `startdns.sh`/`startvpnconn.sh`/`startnetworks.sh` 已移除；DDNS keepalive 与时间同步（busybox ntpd）均直接写在 `/etc/crontabs/root`；防火墙策略由 nftables 下发，不再保留 iptables/ipset 兼容脚本。

**ddns-go 引擎**不随固件内置：制作成标准 OpenWrt ipk（`package/edgewrt/files/usr/share/edgewrt/packages/ddns-go_6.18.0-r1_x86_64.ipk`），由插件管理「动态域名 (DDNS-GO)」通过 `opkg` 安装。安装优先走 opkg 源（可指向自建文件服务器，`opkg download` 取包），源里没有时回退随固件本地 ipk。因二进制 11MB 而 x86 overlay 仅 30MB，沿用 sing-box 的 RAM 安装机制：二进制解到 `/tmp/edgewrt-ram-pkgs/ddns-go/`，`/usr/bin/ddns-go` 是包装脚本，重启后按标记自动从 ipk 恢复。插件页只管安装/卸载，服务启停由 DDNS 配置页的「服务状态」控制。

---

## 5. OpenWrt 包与原生化层

### 5.1 `package/edgewrt/` 安装到固件的文件

`Makefile` 定义 `PKG_NAME:=edgewrt`、`PKG_VERSION:=3.0.1`,依赖 Python 运行时、网络组件(vpnc/ocserv/openconnect/sing-box/dnsmasq/ipset/iptables-nft)、系统工具等;`Package/edgewrt/install` 把 `files/` 全量复制,并把 `files/app/` 安装到 **`/usr/share/edgewrt`**(业务代码与 init 脚本 / `edgewrt-native` 中的 APPDIR 保持一致),删除根目录 `app` 避免重复占用空间。

| 源文件 | 固件位置 | 作用 |
|---|---|---|
| `files/etc/init.d/edgewrt` | `/etc/init.d/edgewrt` | procd 服务(`USE_PROCD=1`,START=95/STOP=05)。调用 `edgewrt-native prepare/takeover-web/sync-config/start-components`,以 env 注入 APPDIR、DATADIR、授权参数,respawn 3600/5/10;UCI 变更触发 reload |
| `files/etc/uci-defaults/99-edgewrt` | `/etc/uci-defaults/99-edgewrt` | 首次启动/sysupgrade 后增量迁移:建 overlay 目录、迁移旧库、只追加 sysctl、默认接管 80、删除 LuCI 回退字段、补授权默认值、启用服务。只做加法,不覆盖官方配置 |
| `files/etc/config/edgewrt` | `/etc/config/edgewrt` | uci 配置:`web`(primary=1)、`server`(port=80/ssl=0/session_timeout)、`keys`、`license`(server_url/tool_feature/require/grace_days)、`system`、`feature`(firewall/ips/singbox) |
| `files/etc/hotplug.d/iface/99-edgewrt` | `/etc/hotplug.d/iface/99-edgewrt` | ifup/ifdown 事件调用 `edgewrt-native on-net-change`,替代轮询 `/proc/net/dev` |
| `files/lib/upgrade/keep.d/edgewrt` | `/lib/upgrade/keep.d/edgewrt` | sysupgrade 保留列表 |
| `files/usr/sbin/edgewrt-native` | `/usr/sbin/edgewrt-native` | 原生化适配 shell 入口(197 行):`prepare`(建目录、生成自签证书、Crypto 兼容链接)、`takeover-web`(接管 80/停 uhttpd)、`sync-config`(uci→config.ini)、`start-components`、`on-net-change` 等 |
| `files/usr/bin/edgewrt-ctl` | `/usr/bin/edgewrt-ctl` | 运维控制命令 |

### 5.2 `compat/` 原生化适配层

| 文件 | 说明 |
|---|---|
| `compat/patches/apply.py` | 构建期源码改造器。按规则替换绝对路径与不兼容语法,并把下面四个模块复制到 `package/edgewrt/files/app/libs/` |
| `compat/python/edgewrt_native.py` | uci/ubus/nft 调用封装,业务代码调用原生能力的统一入口 |
| `compat/python/edgewrt_network.py` | 网络融合:ubus 实时状态 + uci 持久化配置,让网络页面显示 OpenWrt 真实数据 |
| `compat/python/ofeng_license.py` | 授权客户端:内置 RSA 公钥,激活后本地验签,凭证绑定授权码/机器码/工具特征 EDGEWRT;状态存 `/overlay/edgewrt/license/license_state.json` |

---

## 6. 固件运行时目录与关键点

| 路径 | 内容 |
|---|---|
| `/usr/share/edgewrt` | 业务代码(只读 squashfs) |
| `/overlay/edgewrt` | 可写数据根:`data/`、`logs/`、`run/`、`config/`、`certs/`、`license/`,sysupgrade 保留 |
| `/etc/config/edgewrt` | uci 配置(唯一事实源) |
| `/etc/init.d/edgewrt` | procd 服务 |
| `/usr/sbin/edgewrt-native` | 原生化适配入口 |
| `/tmp/EdgeWRTGVsessions` | Beaker 会话(tmpfs,减少 flash 写入) |
| HTTP 80 / HTTPS 443 | EdgeWRT 独占,uhttpd 已被运行时停用,无 8081 回退;镜像内仍含 luci/uhttpd 包 |

启动链:`procd` → `/etc/init.d/edgewrt` → `edgewrt-native prepare/takeover-web/sync-config` → `python3 /usr/share/edgewrt/main.py`(gevent)。

---

## 7. 常见操作速查

```bash
# 查看可用命令
make help

# 换目标架构重新编译
make clean
make config TARGET=arm64
make build  TARGET=arm64

# 手工微调配置
make shell
make menuconfig

# 仅刷新业务代码并重新打包(无需重拉 OpenWrt 源码)
make sync && make config TARGET=x86_64 && make build TARGET=x86_64
```

常见问题:

- 编译报某个包不存在:`cd .build/openwrt && ./scripts/feeds update -a && ./scripts/feeds install -a` 后重试。
- 不需要 IPS:在 `configs/common.config` 关闭 `CONFIG_PACKAGE_suricata=y`,并去掉 `edgewrt-deps` 中的 `+suricata`。
- 原生化改造不会污染源码:只改 `package/edgewrt/files/app/` 副本,每次 `make config` 幂等。
