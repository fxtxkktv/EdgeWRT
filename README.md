# EdgeWRT — 下一代智能边界网关系统

<p align="center">
  <img src="images/02-home.png" alt="EdgeWRT 主界面" width="900"/>
</p>

<p align="center">
  <strong>一套基于 OpenWrt 的原生化智能路由 / VPN / 安全网关系统</strong><br/>
  统一 Web 管理 · 应用识别 · 入侵防御 · SSL VPN · 防火墙 · 流量治理 · 在线增值服务
</p>

<p align="center">
  <a href="#-功能全景">功能全景</a> ·
  <a href="#-功能模块详解">模块详解</a> ·
  <a href="#-系统架构">系统架构</a> ·
  <a href="#-授权体系">授权体系</a> ·
  <a href="#-快速开始">快速开始</a>
</p>

---

## 目录

- [项目简介](#项目简介)
- [核心亮点](#核心亮点)
- [功能全景](#-功能全景)
- [功能模块详解](#-功能模块详解)
  - [1. 系统配置](#1-系统配置)
  - [2. 网络配置](#2-网络配置)
  - [3. 上网行为管理](#3-上网行为管理)
  - [4. 防火墙](#4-防火墙)
  - [5. 入侵防护](#5-入侵防护)
  - [6. VPN 配置](#6-vpn-配置)
  - [7. 流量统计](#7-流量统计)
  - [8. 日志审计](#8-日志审计)
  - [9. 增值服务](#9-增值服务)
- [系统架构](#-系统架构)
- [授权体系](#-授权体系)
- [技术特性](#-技术特性)
- [快速开始](#-快速开始)
- [目录结构](#-目录结构)
- [截图索引](#-截图索引)

---

## 项目简介

**EdgeWRT** 是一套面向企业、分支机构和家庭办公场景的**智能边界网关系统**。它以官方 OpenWrt 24.10 为底座，将一套成熟的 Linux 路由 / VPN / 安全网关能力原生化到 OpenWrt 平台上，彻底替代 LuCI，提供**唯一的统一 Web 管理入口**。

系统把过去需要在多台设备上分别完成的工作——**路由 / 交换、DNS / DHCP、VPN 互联、应用识别管控、入侵防御、防火墙策略、流量治理、日志审计**——整合到一个一致的 Web 控制台中，管理员只需一个界面即可完成全部配置。

> 目标形态：可从官方 OpenWrt 24.10 直接 `sysupgrade` 升级的原生固件，保留网络配置与业务数据，兼容 x86_64 与 ARM64 架构。

---

## 核心亮点

| 亮点 | 说明 |
|---|---|
| 🖥️ **统一 Web 管理** | 独立控制台接管 HTTP 80 / HTTPS 443，移除 LuCI/uhttpd，深浅双主题、响应式布局 |
| 🧭 **原生网络融合** | 接口数据直接来自 netifd / ubus / UCI，真实反映 OpenWrt 网络状态；支持 IPv4/IPv6、VLAN、WiFi |
| 🔍 **内核级应用识别** | 自研 EAF 内核模块，支持 100+ 应用特征、IP/IP 段匹配、按时长/流量管控 |
| 🛡️ **多层安全防护** | nftables 自研防火墙 + Suricata IPS + 网络对象联动，规则即时下发 |
| 🔐 **企业级 SSL VPN** | 基于 ocserv，支持用户/证书/策略组/动态地址组，与防火墙策略联动 |
| ⚡ **转发加速** | nftables flowtable + DPI 门控，为已识别应用开快速通道，降低 CPU 负载 |
| 📊 **全维度可视化** | 系统资源、网络 IO、连接状态、流量图表、在线用户实时监控 |
| 🧩 **在线增值组件** | S-Box 代理、IPS、DDNS-go 等按需启用，wrapper 化在线分发 |
| 🔑 **双版本授权** | 免费版基础功能不限期，高级版解锁 S-Box 与 IPS，本地验签离线可用 |

---

## 📦 功能全景

```
EdgeWRT 控制台
├── 欢迎主页          场景概览 / 系统特点 / 快速入口
├── 系统配置
│   ├── 系统信息      运行状态、资源图表、版本信息
│   ├── 基础访问      访问方式、主题、SSL 证书
│   ├── 管理员        账号与权限
│   └── 数据备份      配置导入导出
├── 网络配置
│   ├── 网络配置      接口管理、LAN/WAN、VLAN、WiFi、IPv6
│   ├── 路由管理      策略路由、静态路由
│   ├── DNS 服务      上游 DNS、DNS 缓存、DNS6
│   ├── DHCP 服务     地址池、租约、IPv6 SLAAC/RA
│   ├── 运维工具      连通性诊断
│   ├── 转发加速      nftables flowtable 加速
│   └── S-Box 代理    sing-box 多协议代理（高级版）
├── 上网行为
│   ├── 行为分析      应用/终端实时行为
│   ├── 策略管理      基于应用/分类/时段/对象的管控策略
│   ├── 特征库        应用特征库在线更新与 Key 订阅
│   ├── 终端管理      终端识别、备注、在线状态
│   └── 网络对象      IP/网段/地址组，供策略与防火墙引用
├── 防火墙
│   ├── 规则定义      UTM 规则
│   ├── 转发规则      NAT / SNAT / DNAT
│   └── 映射规则      端口映射
├── 入侵防护
│   ├── 连接状态      实时连接跟踪
│   ├── 安全防护      会话超时、防护参数
│   └── IPS 防御      Suricata 规则、模式、日志级别（高级版）
├── VPN 配置
│   ├── 服务管理      ocserv 服务状态与在线用户
│   ├── 节点管理      接入节点
│   ├── 证书管理      CA / 服务端 / 客户端证书
│   ├── 用户管理      VPN 账号
│   └── 策略管理      ProfileXML、策略组、路由推送
├── 流量统计
│   ├── 流量图表      主机流量趋势
│   └── 主机限速      基于主机的带宽限速
└── 日志审计
    ├── 隧道日志      VPN 连接日志
    ├── 操作日志      管理操作审计
    ├── 地址分配      DHCP 租约
    └── 防御日志      IPS 事件
```

<p align="right"><a href="#目录">↑ 返回目录</a></p>

---

## 📸 功能模块详解

以下截图均来自真实运行设备（深色主题，1440×900）。

### 1. 系统配置

#### 欢迎主页
登录后首先进入欢迎主页，以图形化方式呈现三种典型应用场景（代理上网、异地互联、远程办公）和系统特点，帮助管理员快速理解系统能力。

<p align="center">
  <img src="images/02-home.png" alt="欢迎主页" width="900"/>
</p>

#### 系统信息
集中展示设备运行状态与资源占用：CPU、内存、网络 IO 实时曲线，系统版本、内核、运行时间、在线 VPN 用户等关键信息一屏掌握。

<p align="center">
  <img src="images/03-systeminfo.png" alt="系统信息" width="900"/>
</p>

#### 登录与安全
登录页支持品牌化 Logo 展示，深浅主题自动适配；提供修改密码、诊断日志下载、SSL 证书配置等安全运维入口。

<p align="center">
  <img src="images/01-login.png" alt="登录页" width="900"/>
</p>

<p align="right"><a href="#目录">↑ 返回目录</a></p>

### 2. 网络配置

#### 接口管理
网络配置页面直接读取 OpenWrt 原生网络状态（netifd/ubus/UCI），列表展示接口名称、接入方式、所属区域、绑定设备、MAC、IP 地址、收发流量与网卡状态。支持添加接口、在线接口操作、WiFi 管理，以及 LAN/WAN 区域的 IPv6 自动获取（内核 SLAAC）。

<p align="center">
  <img src="images/04-networkconf.png" alt="网络配置" width="900"/>
</p>

#### 路由管理
管理策略路由与静态路由，支持多线路选路、基于源地址的路由策略，并与防火墙 mark / 加速规则协同。

<p align="center">
  <img src="images/05-routeconf.png" alt="路由管理" width="900"/>
</p>

#### DNS 服务
配置上游 DNS 服务器、缓存策略与 DNS6，支持按接口下发，保障内网名称解析高效可靠。

<p align="center">
  <img src="images/06-dnsservconf.png" alt="DNS 服务" width="900"/>
</p>

#### DHCP 服务
管理地址池、租约时间与网关/DNS 下发；支持 IPv6 SLAAC / RA 配置（ULA 自动地址、阿里 DNS6），地址分配结果可在「日志审计 → 地址分配」中查看。

<p align="center">
  <img src="images/07-dhcpservconf.png" alt="DHCP 服务" width="900"/>
</p>

#### 转发加速
基于 nftables flowtable 的 NAT 转发加速，为已确认安全的连接建立快速通道，降低 CPU 负载。默认关闭，支持 DPI 门控（仅对已识别应用加速）、协议选择与多 WAN 绑定，保存即生效、开机自动下发。

<p align="center">
  <img src="images/08-flowaccel.png" alt="转发加速" width="900"/>
</p>

#### S-Box 代理（高级版）
集成 sing-box，提供入站配置、出站配置、路由规则、用户管理、运行日志五个维度管理。支持服务状态控制与配置热加载。

<p align="center">
  <img src="images/09-singbox.png" alt="S-Box 代理" width="900"/>
</p>

<p align="right"><a href="#目录">↑ 返回目录</a></p>

### 3. 上网行为管理

#### 行为分析
基于内核 EAF 模块实时分析内网终端的应用使用情况，按应用、分类、终端多维度展示，支持流量与时长统计。

<p align="center">
  <img src="images/10-appfilter-behavior.png" alt="行为分析" width="900"/>
</p>

#### 策略管理
以策略组为单位配置应用管控，支持按应用 / 应用分类 / 时间时段 / 网络对象 / 终端组合匹配，动作包含允许与阻断。网络对象增删改后即时联动下发内核规则。

<p align="center">
  <img src="images/11-appfilter-policy.png" alt="行为策略管理" width="900"/>
</p>

#### 特征库
内置应用识别特征库，支持在线订阅 Key、版本核对与手动上传更新。系统每 8 小时自动核对一次订阅版本，日志不记录 Key 明文。

<p align="center">
  <img src="images/12-appfilter-feature.png" alt="应用特征库" width="900"/>
</p>

#### 终端管理
展示内网终端的识别结果、在线状态与备注名称，支持按终端维度配置策略与限速。

<p align="center">
  <img src="images/13-macfilter.png" alt="终端管理" width="900"/>
</p>

#### 网络对象
统一管理 IP、IP 段与地址组对象，作为上网行为策略、防火墙规则、VPN 策略的公共引用单元，减少重复配置。

<p align="center">
  <img src="images/14-netobj.png" alt="网络对象" width="900"/>
</p>

<p align="right"><a href="#目录">↑ 返回目录</a></p>

### 4. 防火墙

基于自研 nftables（`inet edgewrt` 表）实现，与官方 firewall4 隔离共存。支持 UTM 规则、NAT 转发规则、端口映射，规则变更即时重下发。

#### 规则定义
<p align="center">
  <img src="images/15-utmrule.png" alt="规则定义" width="900"/>
</p>

#### 转发规则
<p align="center">
  <img src="images/16-natrule.png" alt="转发规则" width="900"/>
</p>

#### 映射规则
<p align="center">
  <img src="images/17-maprule.png" alt="映射规则" width="900"/>
</p>

<p align="right"><a href="#目录">↑ 返回目录</a></p>

### 5. 入侵防护

#### 连接状态
实时查看当前网络连接跟踪状态，便于定位异常连接与排查策略命中情况。

<p align="center">
  <img src="images/18-connstat.png" alt="连接状态" width="900"/>
</p>

#### 安全防护
配置会话超时等防护参数，与 IPS 引擎协同工作。

<p align="center">
  <img src="images/19-safeconfig.png" alt="安全防护" width="900"/>
</p>

#### IPS 防御（高级版）
基于 Suricata 的入侵防御系统，支持规则集管理、防护 / 检测模式切换、日志级别设置，以及 IPS 事件审计。通过 NFQUEUE 与防火墙联动，对命中规则流量执行阻断。

<p align="center">
  <img src="images/20-ips.png" alt="IPS 防御" width="900"/>
</p>

<p align="right"><a href="#目录">↑ 返回目录</a></p>

### 6. VPN 配置

基于 ocserv 的企业级 SSL VPN 方案，提供完整的服务、节点、证书、用户、策略管理闭环。

#### 服务管理
查看 VPN 服务运行状态与在线用户列表（用户、来源、代理、主机名、连接时长等），支持服务启停。

<p align="center">
  <img src="images/21-vpnservconf.png" alt="VPN 服务管理" width="900"/>
</p>

#### 节点管理 / 证书管理
管理接入节点与 CA / 服务端 / 客户端证书。

<p align="center">
  <img src="images/22-vnodemgr.png" alt="VPN 节点管理" width="900"/>
</p>

<p align="center">
  <img src="images/23-certmgr.png" alt="VPN 证书管理" width="900"/>
</p>

#### 用户管理
管理 VPN 账号，支持按用户或策略组下发访问权限。

<p align="center">
  <img src="images/24-user.png" alt="VPN 用户管理" width="900"/>
</p>

#### 策略管理
以 ProfileXML 方式配置客户端策略，支持策略组、路由推送、DNS 下发。VPN 拨入客户端 IP 会自动加入动态地址组，与防火墙策略联动。

<p align="center">
  <img src="images/25-policyconf.png" alt="VPN 策略管理" width="900"/>
</p>

<p align="right"><a href="#目录">↑ 返回目录</a></p>

### 7. 流量统计

#### 流量图表
按主机维度展示流量趋势，服务端滚动采样历史数据，不依赖外部数据库。

<p align="center">
  <img src="images/26-traffic.png" alt="流量图表" width="900"/>
</p>

#### 主机限速
对指定主机进行带宽限速，满足带宽分配与公平使用需求。

<p align="center">
  <img src="images/27-traffic-rate.png" alt="主机限速" width="900"/>
</p>

<p align="right"><a href="#目录">↑ 返回目录</a></p>

### 8. 日志审计

完整记录 VPN 隧道、管理操作、地址分配与 IPS 防御事件，满足运维追溯与合规审计需求。

<p align="center">
  <img src="images/28-vpnlog.png" alt="隧道日志" width="900"/>
</p>

<p align="center">
  <img src="images/29-applog.png" alt="操作日志" width="900"/>
</p>

<p align="center">
  <img src="images/30-dhcpleases.png" alt="地址分配" width="900"/>
</p>

<p align="center">
  <img src="images/31-ipsevents.png" alt="防御日志" width="900"/>
</p>

<p align="right"><a href="#目录">↑ 返回目录</a></p>

### 9. 增值服务

#### 授权信息
顶部工具栏「授权信息」弹窗展示当前版本、授权码、有效期、机器码与激活状态，并提供高级版授权码获取指引。

<p align="center">
  <img src="images/32-license.png" alt="授权信息" width="900"/>
</p>

> 高级版授权码获取请登录：<https://edgewrt.conn.im>

<p align="right"><a href="#目录">↑ 返回目录</a></p>

---

## 🏗️ 系统架构

### 启动链路

```
官方 OpenWrt 24.10 sysupgrade
        │
        ▼
/etc/init.d/edgewrt （唯一开机钩子，刻意不用 procd）
        │  edgewrt-native prepare / sync-config
        │  ensure_ubusd（按需拉起）
        ▼
edgewrt-service （自管服务唯一入口）
        │  edgewrt / dnsmasq / sing-box / suricata /
        │  flowaccel / appfilter / eafd / ddns-go /
        │  ocserv / networks / vpnconn / firewall
        ▼
Python Web 控制台  http(s)://<设备 IP>/
```

> 设计要点：全系统仅一个开机钩子，所有 EdgeWRT 自管服务统一由 `edgewrt-service` 管理，避免 procd/ubus 覆盖状态查询导致 Web 卡死。

### 配置与数据

| 类型 | 事实源 |
|---|---|
| 接口 / 路由持久化 | UCI（`network`、`edgewrtroute`、`network-rule`） |
| 服务开关与运行配置 | DB `service_autostart` / `sysattr` / 插件目录配置 |
| 业务数据 | `/overlay/edgewrt`（sysupgrade 保留） |
| 运行时日志 | `/tmp/log` |
| Web 配置 | UCI `edgewrt` → 生成运行时 `config.ini` |

### 关键技术栈

- **底座**：OpenWrt 24.10，Linux 6.6.x
- **Web**：Python 3 + Bottle + gevent，深浅双主题
- **网络**：netifd / ubus / hotplug / UCI
- **防火墙**：nftables（自研 `inet edgewrt` 表）
- **应用识别**：自研 EAF 内核模块 + 特征库
- **IPS**：Suricata + NFQUEUE
- **VPN**：ocserv（SSL VPN）
- **代理**：sing-box
- **DNS/DHCP**：dnsmasq（支持 SLAAC / RA）

<p align="right"><a href="#目录">↑ 返回目录</a></p>

---

## 🔑 授权体系

EdgeWRT 采用**免费版 + 高级版**双版本模式：

| 版本 | 能力 |
|---|---|
| **免费版** | 基础功能不限期使用：系统管理、网络、DHCP/DNS、防火墙、上网行为、VPN、流量统计、日志审计等 |
| **高级版** | 在免费版基础上解锁 **S-Box 代理（sing-box）** 与 **IPS 防御（Suricata）**，并支持在线订阅更新 |

- 授权码绑定首次激活的机器，激活后本地验签、离线可用；机器码与授权状态保存在 overlay。
- 无效或缺失授权一律安全降级为免费版，基础功能不受影响。
- 高级功能受「插件开关 + 授权状态」双层控制。
- 高级版授权码获取请登录：<https://edgewrt.conn.im>

<p align="center">
  <img src="images/32-license.png" alt="授权信息" width="700"/>
</p>

<p align="right"><a href="#目录">↑ 返回目录</a></p>

---

## ✨ 技术特性

### 原生化改造

- 服务管理走统一 `edgewrt-service`，不依赖 systemd / RHEL 路径
- UCI 为接口 / 路由持久化事实源，配置自动生成运行时 `config.ini`
- 网络事件走 netifd hotplug + ubus；接口页面直接读取 OpenWrt 真实网络状态
- 与官方 firewall4 隔离，使用独立 nftables 表
- 移除 LuCI / uhttpd，EdgeWRT 独占 Web 入口；SSH / 串口为救援通道

### 差异化能力

- **IP/IP 段匹配**：EAF 内核模块支持按 IP / 网段匹配策略（哈希上限 1024 段）
- **时长 / 流量上限修复**：统一 MAC 大小写与边界判断，策略执行更准确
- **数据持久化**：行为记录写入 `/overlay/edgewrt/eaf`，重启不丢
- **VPN 动态地址组**：拨入客户端 IP 自动加入网络对象，与防火墙 / 路由规则联动
- **IPS 兼容**：Suricata 采用 `mode: accept` 规避策略路由 mark 冲突

### 在线组件

S-Box、IPS、DDNS-go 等组件采用 wrapper 化按需分发：启用开关只写配置，不立即下载；服务真正启动时由 wrapper 依次检查本地 ipk → 持久缓存 → 在线下载 → 解压到 `/tmp` 执行，减少固件体积。

<p align="right"><a href="#目录">↑ 返回目录</a></p>

---

## 🚀 快速开始

### 构建固件

```bash
make sync                        # 同步业务代码
make check                       # 检查工具链与官方包
make prepare                     # 拉取 OpenWrt 24.10 并初始化 feeds
make config TARGET=x86_64        # 生成配置并执行原生化改造
make build TARGET=x86_64         # 编译，产物在 output/x86_64/
```

构建前请设置干净 PATH：

```bash
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
```

### 刷机与升级

- 支持从官方 OpenWrt 24.10 直接 `sysupgrade` 升级，保留网络配置与业务数据。
- 刷机后浏览器访问设备 IP，使用默认管理员账号登录。
- 在「授权信息」中录入授权码激活高级功能；未激活可正常使用免费版功能。

> 具体升级与回退流程见仓库 `docs/SYSUPGRADE.md`。

<p align="right"><a href="#目录">↑ 返回目录</a></p>

---

## 📁 目录结构

```
EdgeWRT-OS/
├── Makefile                     构建入口（help/sync/check/prepare/config/build）
├── feeds.conf.default           官方 feeds + 本工程 src-link
├── configs/                     通用 / x86_64 / arm64 构建配置
├── package/
│   ├── edgewrt/                 主程序包（Web / 脚本 / 模板 / hotplug）
│   ├── EdgeAppFilter/           EAF 应用识别内核模块与特征库
│   ├── edgewrt-deps/            全功能依赖元包
│   └── suricata/                IPS 包
├── compat/                      uci/ubus/nft 原生适配层与改造规则
├── scripts/                     sync / prepare / build / check
├── docs/                        BUILD / SYSUPGRADE / PORTING / ARCHITECTURE
└── output/                      固件产物
```

<p align="right"><a href="#目录">↑ 返回目录</a></p>

---

## 🖼️ 截图索引

| 序号 | 功能 | 图片 |
|---|---|---|
| 01 | 登录页 | `images/01-login.png` |
| 02 | 欢迎主页 | `images/02-home.png` |
| 03 | 系统信息 | `images/03-systeminfo.png` |
| 04 | 网络配置 | `images/04-networkconf.png` |
| 05 | 路由管理 | `images/05-routeconf.png` |
| 06 | DNS 服务 | `images/06-dnsservconf.png` |
| 07 | DHCP 服务 | `images/07-dhcpservconf.png` |
| 08 | 转发加速 | `images/08-flowaccel.png` |
| 09 | S-Box 代理 | `images/09-singbox.png` |
| 10 | 行为分析 | `images/10-appfilter-behavior.png` |
| 11 | 行为策略管理 | `images/11-appfilter-policy.png` |
| 12 | 应用特征库 | `images/12-appfilter-feature.png` |
| 13 | 终端管理 | `images/13-macfilter.png` |
| 14 | 网络对象 | `images/14-netobj.png` |
| 15 | 防火墙规则定义 | `images/15-utmrule.png` |
| 16 | 转发规则 | `images/16-natrule.png` |
| 17 | 映射规则 | `images/17-maprule.png` |
| 18 | 连接状态 | `images/18-connstat.png` |
| 19 | 安全防护 | `images/19-safeconfig.png` |
| 20 | IPS 防御 | `images/20-ips.png` |
| 21 | VPN 服务管理 | `images/21-vpnservconf.png` |
| 22 | VPN 节点管理 | `images/22-vnodemgr.png` |
| 23 | VPN 证书管理 | `images/23-certmgr.png` |
| 24 | VPN 用户管理 | `images/24-user.png` |
| 25 | VPN 策略管理 | `images/25-policyconf.png` |
| 26 | 流量图表 | `images/26-traffic.png` |
| 27 | 主机限速 | `images/27-traffic-rate.png` |
| 28 | 隧道日志 | `images/28-vpnlog.png` |
| 29 | 操作日志 | `images/29-applog.png` |
| 30 | 地址分配 | `images/30-dhcpleases.png` |
| 31 | 防御日志 | `images/31-ipsevents.png` |
| 32 | 授权信息 | `images/32-license.png` |

<p align="right"><a href="#目录">↑ 返回目录</a></p>

---

<div align="center">
  <sub>EdgeWRT — 让网络边界更智能、更安全</sub>
</div>
