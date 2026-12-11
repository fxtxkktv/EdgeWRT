# 原生化改造清单

原项目约 1.3 万行 Python + 大量 shell，直接重写成本过高。本工程采取"保留业务逻辑、系统性替换系统交互层"的策略：构建时由 `compat/patches/apply.py` 对源码副本做幂等改造，并注入原生化 API 模块。

## 1. 自动完成的改造（AUTO）

在 `make config` 时自动应用到 `package/edgewrt/files/app/`：

| 文件 | 改造内容 | 原因 |
|---|---|---|
| `libs/Functions.py` | `/usr/bin/cp` → `cp`；`/usr/bin/mkdir` → `mkdir` | Debian 绝对路径在 OpenWrt 不存在 |
| `libs/Functions.py` | `passwd admin --stdin <<< %s` → `printf ... \| chpasswd` | busybox passwd 不支持 `--stdin` |
| `tools/System.py` | `/bin/rm` → `rm`；`/usr/bin/unzip` → `unzip` | 同上 |
| `sbin/network-rule.sh` | `grep -Po '(?<=\()...')` → `grep -oE ... \| sed` | busybox grep 不支持 PCRE `-P` |

同时注入 `libs/edgewrt_native.py`，业务代码可直接 import。

## 2. 需人工确认的改造（MANUAL）

以下项**不会被自动修改**，因为语义发生变化，需要结合业务判断。发布固件前应逐项处理：

### 2.1 DHCP 客户端

原代码：`/sbin/dhclient -1/-6 -lf /var/lib/dhclient/...`

OpenWrt 使用 netifd + udhcpc。建议改为：

```sh
uci set network.<if>.proto=dhcp
uci commit network
ifup <if>
```

租约信息从 `ubus call network.interface dump` 读取，不再依赖 `/var/lib/dhclient/*.lease`。

### 2.2 PPPoE

原代码：`/sbin/pppoe-connect`、`/sbin/pppoe-status`、`/etc/ppp/ip-up`

建议改为 uci 配置：

```sh
uci set network.wan.proto=pppoe
uci set network.wan.username='...'
uci set network.wan.password='...'
uci commit network
ifup wan
```

钩子脚本放 `/etc/ppp/ip-up.d/edgewrt`，不要 `sed -i` 修改 `/etc/ppp/ip-up`。

### 2.3 conntrack 辅助模块

原代码 modprobe 列表包含 `nf_nat_ftp`、`nf_conntrack_h323` 等。OpenWrt 由 `kmod-nf-nathelper-extra` 提供，且部分模块名随内核版本变化。构建后核对：

```sh
find /lib/modules -name '*nf_nat*' -o -name '*nf_conntrack*'
```

### 2.4 整机升级逻辑

原代码 `runDaemonTask.SysUpgradeRun` 会备份/恢复 `/opt/EdgeWRT`。OpenWrt 必须改走 sysupgrade：

- 上传镜像到 `/tmp`
- 调用 `sysupgrade -v <镜像>`
- 数据保留依赖 `/lib/upgrade/keep.d/edgewrt`

### 2.5 shell 语法审计

`cmdhandle` 以 `shell=True, executable='/bin/bash'` 执行命令。本工程已安装 bash 包，因此默认可用。若要完全去掉 bash，需逐条审计命令串中的 `[[ ]]`、`<<<` 等 bash 专有语法。

## 3. 原生化 API 使用示例

注入后的模块位于 `/usr/share/edgewrt/libs/edgewrt_native.py`：

```python
from edgewrt_native import uci_get, uci_set, interfaces, notify, nft_apply, is_native

# 读取配置（替代读 config.ini）
port = uci_get('port', section='server', default='80')

# 获取接口信息（替代 netifaces / /proc/net/dev）
for name, info in interfaces().items():
    print(name, info['addresses'], info['up'])

# 通知其他组件
notify('policy-changed', policy_id=1001)

# 写入独立 nft table，避免与 firewall4 冲突
if is_native():
    nft_apply('edgewrt', [
        'chain prerouting { type filter hook prerouting priority -150; }',
        'add chain inet edgewrt prerouting',
    ])
```

网络页面还应使用 `/usr/share/edgewrt/libs/edgewrt_network.py`：

```python
from edgewrt_network import network_snapshot, interface_action, apply_network_changes

snapshot = network_snapshot()       # 设备/逻辑接口/uci/firewall 全景
interface_action('lan', 'restart')  # 由 netifd 执行
apply_network_changes('lan', {'ipaddr': '192.168.2.1'})  # 白名单 uci 修改
```

## 4. 添加新的改造规则

编辑 `compat/patches/apply.py`：

- `AUTO_RULES`：语义等价的替换，加入后会自动应用。
- `MANUAL_RULES`：只报告不修改，用于提醒。

规则类型：

- `('replace', (old, new))`：精确字符串替换（统计命中次数）。
- `('line_drop', needle)`：删除包含指定子串的行。

每条规则需附简短说明，便于后续维护。

## 5. 验证改造结果

```bash
# 构建后查看改造报告
make config TARGET=x86_64

# 核对关键改造是否生效
grep -n 'chpasswd' package/edgewrt/files/app/libs/Functions.py
grep -n 'grep -oE' package/edgewrt/files/app/sbin/network-rule.sh
test -f package/edgewrt/files/app/libs/edgewrt_native.py && echo 'native API 已注入'
```

## 6. 构建实测修复记录（2026-12-01）

首次完整构建 x86_64 镜像时排查并修复了以下问题，均已固化到工程中：

1. **主包 Makefile 权限命令**：`$(chmod)` 是未定义变量，展开为空导致
   `0755: command not found`。已改为直接 `chmod 0755`。
2. **glibc 二进制导致 opkg 依赖失败**：`app/sbin/` 下自带的
   `busybox-x86_64` / `busybox-armv8l`
   是宿主机 glibc 二进制，携带 `libc.so.6` / `libpcap.so.0.8` 依赖，
   OpenWrt 的 musl 系统无法运行也无法满足依赖。已通过补丁规则
   `REMOVE_FILES` 删除，改由官方包 `busybox` 提供。
   流量统计已改由 EAF 的 ubus 接口提供。
3. **venv 改造不完整**：初版部分 shell 脚本仍引用
   `venv/bin/activate` 和 `venv/bin/python`。现有 shell 脚本已全部改用系统
   `python3`；已被原生 init/nft 取代的脚本不再保留。
4. **busybox 软链接删除引发语法错误**：初版用 `line_drop` 删除
   `Functions.py` 的 `ln -fs ...busybox` 行，留下空的 `if/elif/else`
   块导致 `IndentationError`。已改为整块 `replace` 成注释行。

验证口径（改造副本应全部为 0）：

```bash
grep -rl 'venv/bin' package/edgewrt/files/app/sbin/*.sh | wc -l   # 期望 0
find package/edgewrt/files/app/sbin -name '*x86_64' -o -name '*aarch64' | wc -l  # 期望 0
python3 -m py_compile package/edgewrt/files/app/libs/Functions.py  # 无 IndentationError
```

## 7. 运行时可用性修复（首次刷机前验证发现）

镜像编译成功后，对 squashfs 镜像做解包核验，又发现并修复了 3 个会导致
**刷机后服务起不来**的问题：

1. **应用路径不一致**：procd init / `edgewrt-native` / uci-defaults 等 7 处
   统一引用 `APPDIR=/usr/share/edgewrt`，但 Makefile 把 `app/` 装到了根目录
   `/app`。已修 Makefile：业务代码安装到 `/usr/share/edgewrt/`，并删除根
   `/app` 副本。
2. **squashfs 只读分区写入**：原 `edgewrt-native prepare` 在 APPDIR 内建
   data/logs/run 软链接、`cmd_sync_config` 写 `$APPDIR/config/config.ini`，
   均落在只读 squashfs 上会失败。已改造：
   - `main.py` 用 `EDGEWRT_DATADIR` 环境变量把 confdir/certdir/datadir/
     logdir/rundir 重定向到 overlay；
   - `edgewrt-native` 只在 `/overlay/edgewrt` 建目录，config.ini 写 overlay。
3. **纯 Python 依赖缺失**：官方源没有 `beaker` / `bs4` / `netaddr`，而
   `main.py` 和 `Functions.py` 顶层直接 import。已 vendor 到
   `app/libs/vendor/`（Beaker 1.13.0 / netaddr 1.3.0 / beautifulsoup4
   4.12.3 / soupsieve 2.5），init 脚本的 PYTHONPATH 已包含该目录。

验证口径（对最终 squashfs-rootfs 镜像解包检查）：

```bash
unsquashfs -d /tmp/chk rootfs.img.gz 解包后
test -f usr/share/edgewrt/main.py && echo OK          # 路径一致
test -f usr/share/edgewrt/libs/vendor/beaker/__init__.py && echo OK  # vendor 齐全
grep EDGEWRT_DATADIR usr/share/edgewrt/main.py         # overlay 重定向
grep -E '24.10.0|x86/64' etc/openwrt_release         # sysupgrade 元数据
```
