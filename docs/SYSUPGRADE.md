# 从官方 OpenWrt 24.10 升级到本固件

这是本工程的核心交付路径。整个设计围绕"能被官方固件的 sysupgrade 接受"展开。

## 1. 兼容性如何保证

sysupgrade 拒绝镜像通常有两个原因：**元数据不匹配**或**分区布局不匹配**。本工程的处理：

| 风险点 | 处理方式 |
|---|---|
| 设备标识不匹配 | 使用官方 OpenWrt 24.10 源码与官方 target/profile 构建，不修改 `BOARD_NAME` / `COMPATIBLE` |
| 分区大小不匹配 | 官方 24.10 x86 默认 rootfs 分区为 104MB（`config/Config-images.in`），本项目 rootfs 约 167MB，故 `configs/x86_64.config` 设为 `CONFIG_TARGET_ROOTFS_PARTSIZE=512`。sysupgrade 会按新镜像重建分区，分区变大安全；不新增持久分区，不修改 kernel 分区 |
| 配置被覆盖 | sysupgrade 默认保留 `/etc/config/*`；本工程 uci-defaults 只做增量添加，不覆盖官方 network/firewall/system/wireless；Web 前端接管只调整 `uhttpd`，不动网络配置 |
| 业务数据丢失 | `/lib/upgrade/keep.d/edgewrt` 保留 `/overlay/edgewrt`、`/etc/config/edgewrt`、`/usr/share/edgewrt/certs` |
| 升级后断网 | uci-defaults 只 `/etc/init.d/edgewrt enable`，不重启 network/firewall |
| Web 入口冲突 | `edgewrt-native takeover-web` 停用残留 uhttpd，EdgeWRT 独占 HTTP 80；原 888 配置只在首次升级时迁移一次；新构建已移除 luci/uhttpd |
| 授权状态丢失 | `/overlay/edgewrt/license/license_state.json` 随 keep.d 保留；机器码、授权码和签名凭证不会因 sysupgrade 重置 |

## 2. 升级前检查

在**当前官方 OpenWrt 24.10 设备**上执行：

```bash
# 确认版本与架构
cat /etc/openwrt_release
uname -m

# 确认当前固件标识
cat /proc/device-tree/compatible 2>/dev/null || cat /etc/os-release

# 备份当前配置（回滚用）
sysupgrade -b /tmp/backup-official.tar.gz

# 查看当前 overlay 分区大小（官方默认约 104MB）
df -h /overlay
```

> 说明：本固件将 rootfs 分区扩大到 512MB。x86 的 sysupgrade 会按镜像中的
> 分区表重建 rootfs，分区变大不会导致升级被拒；`/etc/config/*` 与
> `/lib/upgrade/keep.d/edgewrt` 指定的业务数据会原样保留。仍建议按第 5 节
> 走备份—升级—验证流程。

在构建机上核对产物：

```bash
# 镜像应与官方同 target 同 profile
ls -lh output/x86_64/*sysupgrade*
```

## 3. 升级步骤

```bash
# 把镜像传到设备 /tmp
scp output/x86_64/*sysupgrade*.bin root@192.168.1.1:/tmp/

# 在设备上执行（不要加 -F，除非你明确接受强制刷入风险）
sysupgrade -v /tmp/<镜像文件名>
```

设备会自动重启。首次启动时间较长（解压 + uci-defaults + 服务初始化）。

### Web 页面升级

EdgeWRT 的“系统升级”页面与上面的命令行走同一条原生路径：

- 上传固件后先执行 `/sbin/sysupgrade -T -v` 校验镜像；
- 校验通过后执行 `/sbin/sysupgrade -v -k`（勾选“保留配置”；取消时使用 `-n`）；
- 勾选“强制刷写”才会追加 `-F`，默认不绕过校验；
- 升级输出写入 `/tmp/sysupgrade.log`，日志页每 2 秒自动刷新，不再整页跳转；
- 旧版“加密升级包解密后覆盖 `/opt/EdgeWRT`”的逻辑已移除。

## 4. 升级后验证

```bash
# 1. 系统正常启动
uptime
uname -a

# 2. 官方网络配置仍在
uci show network
uci show firewall

# 3. EdgeWRT 服务已启用并运行
/etc/init.d/edgewrt status
edgewrt-ctl status

# 4. 配置桥接正确
edgewrt-ctl config

# 5. 数据目录就位
ls -la /overlay/edgewrt/data

# 6. Web 面板可访问（EdgeWRT 已取代官方 LuCI 主入口）
# 浏览器打开 http://<设备IP>/  （即 HTTP 80）
# 不再有 LuCI Web 回退入口；救援通道为 SSH / 串口、firstboot、sysupgrade -F

# 7. 网络接口已由 OpenWrt 原生能力驱动
edgewrt-ctl net | head -40

# 8. 授权状态（工具特征 EDGEWRT）
edgewrt-ctl license
# 浏览器打开 http://<设备IP>/license 输入 LIC-... 授权码完成激活

# 9. 相关组件状态
/etc/init.d/sing-box status
/etc/init.d/suricata status
```

## 5. 回退

如果只想把 Web 管理入口退回官方 LuCI（不换固件）：

```bash
edgewrt-ctl web-restore
```

该命令会把 `edgewrt.web.primary` 设为 0、EdgeWRT 退回 888，并把 uhttpd 恢复为 80/443。
之后可再次执行 `edgewrt-ctl web-primary` 让 EdgeWRT 重新接管。

如果需要整体回退固件：

**方案 A：使用 sysupgrade 回退**
```bash
# 用事先下载的官方同版本固件
sysupgrade -v /tmp/openwrt-24.10.0-x86-64-generic-squashfs-sysupgrade.bin
```

**方案 B：保留配置回退**
```bash
sysupgrade -r /tmp/backup-official.tar.gz
sysupgrade -v /tmp/<官方固件>
```

**方案 C：编程器 / Recovery**
若设备已无法启动，需按厂商进入 failsafe 或 bootloader 恢复模式。

## 6. 已知风险与限制

1. **强制升级**：不要用 `sysupgrade -F` 绕过检查，除非已确认分区布局完全一致。
2. **配置冲突**：原项目会尝试修改 `/etc/sysctl.conf`、`/etc/ppp/*`、关闭系统防火墙。这些行为已被原生化改造移除或改为追加。若发现配置被改写，检查 `docs/PORTING.md` 中的 MANUAL 项是否已完成。
3. **Suricata**：自建包需在目标架构验证依赖与哈希；未验证前建议关闭 IPS 功能。
4. **overlay 空间**：`/overlay/edgewrt` 会随业务数据增长。若设备 flash 较小，建议把数据目录挂载到外接存储，并相应调整 `edgewrt-native` 中的 `DATADIR`。
5. **首次升级建议**：先在测试设备上完整走一遍升级与回退流程，确认无误后再批量部署。
