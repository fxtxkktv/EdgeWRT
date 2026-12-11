# 固件架构

## 1. 启动链路

```
官方 OpenWrt 24.10 sysupgrade
        |
        v
sysupgrade 保留 /etc/config/* 与 keep.d 指定路径
        |
        v
首次启动 -> /etc/uci-defaults/99-edgewrt
        |    - 创建 /overlay/edgewrt/{data,logs,run}
        |    - 迁移旧 /opt/EdgeWRT/data（若存在）
        |    - 追加 sysctl 参数（不覆盖官方配置）
        |    - 迁移旧 888 配置到主入口 80（仅一次）
        |    - 生成运行时 config.ini
        |    - enable 服务（不重启网络）
        v
procd -> /etc/init.d/edgewrt
        |    - edgewrt-native prepare：架构桥接、目录映射
        |    - edgewrt-native takeover-web：停用残留 uhttpd，EdgeWRT 独占 80
        |    - edgewrt-native sync-config：uci -> config.ini
        |    - python3 /usr/share/edgewrt/main.py
        v
EdgeWRT Web 面板 http://<IP>/  （唯一 Web 管理入口）
救援通道：SSH / 串口、firstboot、sysupgrade -F
```

## 2. 配置体系

```
/etc/config/edgewrt (uci, 唯一配置源)
        |
        | edgewrt-native sync-config
        v
/usr/share/edgewrt/config/config.ini (运行时生成)
        |
        v
原 Python 业务代码（AppServer.getConfValue 读取）
```

不再允许手工编辑 `config.ini`；`edgewrt-ctl reset-config` 可从 uci 重新生成。

## 3. Web 主入口接管

`/etc/config/edgewrt` 的 `web.primary=1` 表示 EdgeWRT 独占 HTTP 80 / HTTPS 443；
构建配置中已移除 `luci` / `uhttpd`，因此不再存在 LuCI Web 入口。

从旧镜像或旧配置升级时，`edgewrt-native takeover-web` 会停用残留的 `uhttpd`
服务，清理历史 `luci_fallback` / `luci_port` 字段。救援通道只保留 SSH / 串口、
`firstboot` 与 `sysupgrade -F`，不再提供 Web 回退。

## 4. 网络接口融合

EdgeWRT 不再把 `/proc/net/dev` 或 `netifaces` 扫描结果当作唯一数据源。
`libs/edgewrt_network.py` 提供 OpenWrt 原生视图：

- `ubus call network.device status`：设备级 UP/DOWN、MAC、MTU、IPv4/IPv6 地址。
- `ubus call network.interface dump`：逻辑接口的 proto、device、up 状态。
- `uci show network` / `uci show firewall`：持久化配置与防火墙区域归属。

现有“网络接口列表”页面和 `/api/getallfaces` 优先使用上述数据；非 OpenWrt
环境或 ubus 不可用时自动回退到原逻辑。新增 API：

- `GET /api/openwrt/network`：完整网络快照。
- `POST /api/openwrt/network/interface/<name>/<up|down|restart>`：通过 netifd 操作接口。
- `POST /api/openwrt/network/interface/<name>`：白名单 uci 修改并提交（自动 reload network）。

## 5. 授权模式（Ofeng-License-Server）

`/etc/config/edgewrt` 的 `license` 段控制授权行为：

| 选项 | 默认值 | 含义 |
|---|---|---|
| `license.enabled` | `1` | 是否加载授权客户端 |
| `license.require` | `1` | 是否强制授权；为 0 时跳过校验 |
| `license.server_url` | `https://lic.conn.im` | 激活/复核服务器，可改成本地 Flask 服务 |
| `license.tool_feature` | `EDGEWRT` | 工具特征，固定为 EDGEWRT |
| `license.verify_ssl` | `1` | 本地自签服务可设为 0 |
| `license.grace_days` | `30` | 未激活时的试用天数，0 表示必须激活 |
| `license.timeout` | `8` | 激活请求超时秒数 |

`/license` 页面和 `/api/license/status` 不再对外显示工具特征与授权服务器；这两个值只用于激活请求和凭证验签。

流程：

1. 首次生成机器码并保存到 `/overlay/edgewrt/license/license_state.json`。
2. 在 `/license` 页面输入授权码，POST 到 `/api/license/activate` 或表单接口。
3. 客户端以 `tool=EDGEWRT` 调用 `/api/license/activate`，领取服务端 RSA 签名凭证。
4. 本地用内置公钥验签，并核对机器码、工具特征、授权码、授权密钥与有效期。
5. 激活成功后日常访问不再联网；撤销/换机需重新联网激活。
6. 未激活且 `grace_days>0` 时进入试用期；过期或验签失败会跳转 `/license`。

运维命令：`edgewrt-ctl license`、`edgewrt-ctl license-activate <码>`、`edgewrt-ctl license-verify`、`edgewrt-ctl license-reset`。

## 6. 数据与持久化

| 路径 | 用途 | sysupgrade 保留 |
|---|---|---|
| `/usr/share/edgewrt` | 只读程序与模板 | 否（随固件更新） |
| `/overlay/edgewrt/data` | SQLite 数据库、IP 库 | 是 |
| `/overlay/edgewrt/logs` | 业务日志 | 是 |
| `/overlay/edgewrt/run` | PID、事件标记 | 是 |
| `/overlay/edgewrt/license/license_state.json` | 机器码、授权码与签名凭证 | 是 |
| `/tmp/edgewrt/logs` | Suricata/会话日志 | 否（tmpfs） |
| `/etc/config/edgewrt` | uci 配置 | 是 |

`main.py` 通过 `EDGEWRT_DATADIR=/overlay/edgewrt` 把 data/logs/run/config/certs 全部重定向到 overlay；squashfs 中的程序目录保持只读，无需创建符号链接。

## 7. 架构适配

`main.py` 直接加载 `libs/` 下的纯 Python 源码，不再按 `platform.machine()` 区分架构目录。

真正与架构相关的 ELF 文件（busybox）不再随包分发，改由 OpenWrt 官方包按目标架构提供。

## 8. 防火墙隔离

原项目通过 `iptables-restore` 全量加载规则，并尝试关闭系统防火墙。OpenWrt 上这会破坏官方 firewall4 的规则。

本工程的处理：

- 业务生成的规则通过 `edgewrt_native.nft_apply()` 写入独立 nft table `inet edgewrt`，与官方 firewall 共存。
- 旧版关闭系统防火墙、修改 SELinux、覆盖 sysctl 的逻辑已移除，官方 firewall4 保持独立。
- 策略路由仍使用 `ip rule fwmark` + 多路由表，这是业务核心，保留。

## 9. 组件联动

```
netifd/hotplug (iface ifup/ifdown)
        |
        v
/etc/hotplug.d/iface/99-edgewrt
        |
        v
edgewrt-native on-net-change -> /overlay/edgewrt/run/netchange + ubus notify
        |
        v
业务守护任务 runDaemonTask 读取标记，刷新策略路由/接口状态
```

Suricata / sing-box 由 `edgewrt-native start-components` 根据 uci feature 开关启停，各自有独立 procd init 脚本。

## 10. 支持矩阵

| 目标 | target | 状态 | 备注 |
|---|---|---|---|
| x86_64 | x86/64 | 首要验证 | 分区布局与官方 24.10 一致 |
| ARM64 | armsr/armv8 | 支持 | 需核对官方包覆盖 |
| 其他 ARM/MIPS/RISC-V/LoongArch | 对应 target | 理论支持 | 纯 Python 共用，ELF 由官方包解析 |
