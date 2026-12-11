#coding=utf-8
"""EdgeWRT 的 OpenWrt 原生网络融合层。

数据来源全部来自 OpenWrt 自身：
- ubus network.device / network.interface：实时接口状态
- uci network / firewall：持久化配置与区域归属

目的：让 EdgeWRT 成为主管理界面后，网络页面显示的是 netifd/firewall 的真实
数据，而不是原项目自行扫描 /proc/net/dev 得到的粗糙视图。
"""
import os
import sys
import json
import re
import logging
import ipaddress
from bottle import request, route

from edgewrt_native import (NATIVE, _run, _UCI_BIN, ubus_call,
                            uci_parse_value, native_uci_show as _native_uci_show)
from SQL import readDb, writeDb

try:
    from Login import checkAccess
    from Functions import JSONEncoder, is_virtual_placeholder_iface
except Exception:                                  # 供命令行独立调用
    def checkAccess(fn):
        return fn
    JSONEncoder = json.JSONEncoder
    def is_virtual_placeholder_iface(name):
        return str(name or '').startswith(('lo', 'gre', 'gretap', 'erspan', 'teql', 'ifb'))

_SAFE_NAME = re.compile(r'^[A-Za-z0-9_.\-]+$')
_WEB_OPTIONS = {
    'proto', 'ifname', 'device', 'type', 'ipaddr', 'netmask', 'gateway',
    'dns', 'ip6assign', 'delegate', 'mtu', 'metric', 'broadcast', 'gateway',
    'username', 'password',
    # Legacy add/edit form fields kept editable in native mode.
    'defaultgw', 'extip', 'extip6', 'osize', 'promisc',
}
# UCI list options must be written with add_list; everything else stays scalar.
# UCI interface device must stay a scalar option; writing it with add_list
# leaves the interface DOWN even though the address is present. Bridge member
# ports and DNS remain real lists.
_LIST_OPTIONS = {'ifname', 'ports', 'dns'}


def _mask_to_prefix(mask):
    """把 255.255.255.0 或 24 统一转成 CIDR 前缀长度。"""
    mask = str(mask or '').strip()
    if not mask:
        return None
    if mask.isdigit():
        prefix = int(mask)
        return prefix if 0 <= prefix <= 32 else None
    try:
        return ipaddress.IPv4Network('0.0.0.0/' + mask).prefixlen
    except Exception:
        return None


def _parse_extra_ips(text, family=4):
    """解析扩展 IP 文本框，返回可写入 UCI list ipaddr/ip6addr 的 CIDR 列表。"""
    values = []
    for raw in (text or '').replace('\r\n', '\n').split('\n'):
        parts = [p.strip() for p in raw.strip().split('/') if p.strip()]
        if not parts:
            continue
        addr = parts[0]
        mask = parts[1] if len(parts) > 1 else ''
        try:
            if family == 4:
                ipaddress.IPv4Address(addr)
                prefix = _mask_to_prefix(mask) if mask else 32
                if prefix is None:
                    return None
                values.append('%s/%d' % (addr, prefix))
            else:
                ipaddress.IPv6Address(addr)
                if mask and not mask.isdigit():
                    return None
                values.append('%s/%s' % (addr, mask) if mask else addr)
        except Exception:
            return None
    return values


def _as_list(value):
    if value is None or value == '':
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _parse_uci_value(raw):
    """兼容旧调用名；解析逻辑统一在 edgewrt_native.uci_parse_value。"""
    return uci_parse_value(raw)



def uci_show(config):
    """解析 `uci show <config>` 为 {section: {option: value}}。

    同时暴露 .type 与 _type 两个键，兼容历史调用方对段类型的判断。
    """
    data = _native_uci_show(config, type_key='.type')
    for _vals in data.values():
        if '.type' in _vals:
            _vals['_type'] = _vals['.type']
    return data

def device_status():
    data, err = ubus_call('network.device', 'status', {})
    return (data if isinstance(data, dict) else {}), err


def interface_dump():
    data, err = ubus_call('network.interface', 'dump', {})
    if not isinstance(data, dict):
        return [], err
    return data.get('interface', []) or [], err


def _first_address(obj):
    for key in ('ipv4-address', 'ipaddr', 'ip6-address', 'ip6addr'):
        for item in obj.get(key, []) or []:
            if isinstance(item, dict) and item.get('address'):
                return item.get('address'), str(item.get('mask', ''))
    return '', ''


def _infer_type(name, device, logical):
    dtype = str(device.get('type', '') or '').lower()
    if name == 'lo' or 'virtual' in dtype:
        return 'Virtual'
    if 'bridge' in dtype or name.startswith('br-'):
        return 'Bridge'
    if name.startswith('ppp') or name.startswith('pppoe') or 'ppp' in dtype:
        return 'PPP'
    if name.startswith('bond') or 'bond' in dtype:
        return 'Bond'
    if name.startswith('vlan') or ('.' in name and name.split('.')[-1].isdigit()):
        return 'VLAN'
    if name.startswith(('tun', 'wg', 'tailscale', 'vpn')):
        return 'Virtual'
    if logical and logical.get('proto') == 'pppoe':
        return 'PPP'
    return 'Physical'


def _zone_membership(name, zones, logical_names=None):
    members = []
    for zone in zones.values():
        if zone.get('.type') != 'zone':
            continue
        network = zone.get('network')
        if isinstance(network, list):
            network_list = network
        else:
            network_list = [network] if network else []
        device = zone.get('device')
        if isinstance(device, list):
            device_list = device
        else:
            device_list = [device] if device else []
        logicals = logical_names or []
        if name in network_list or name in device_list or any(x in network_list for x in logicals):
            members.append(zone.get('name', zone.get('section', '')))
    return members


def network_snapshot():
    """返回 EdgeWRT 可直接展示的 OpenWrt 网络全景数据。"""
    devices, dev_err = device_status()
    logicals, if_err = interface_dump()
    network = uci_show('network')
    zones = uci_show('firewall')

    by_device = {}
    for logical in logicals:
        dev = logical.get('device') or logical.get('l3_device')
        if dev:
            by_device.setdefault(dev, []).append(logical)
        # PPPoE 会话的地址/路由实际承载在 l3_device (pppoe-<ifname>) 上，而 device
        # 只是底层物理口。把 PPPoE 逻辑接口同时登记到 PPP 虚拟接口，使该行显示
        # 真实拨号 IP/协议/区域；物理口行仍保留该逻辑接口，保证编辑入口不丢失。
        if (str(logical.get('proto', '')).lower() == 'pppoe'
                and logical.get('l3_device') and logical.get('l3_device') != dev):
            by_device.setdefault(logical.get('l3_device'), []).append(logical)

    # Bridge membership: The ports of br-lan determine which physical network interface cards it is bound to;
    # Reverse mapping is used to allow member ports such as eth0 to display the bridge to which they belong.
    bridge_members = {}
    for section, values in (network or {}).items():
        if str(values.get('type', '')).lower() != 'bridge':
            continue
        name = values.get('name') or section
        ports = values.get('ports') or []
        if not isinstance(ports, list):
            ports = [ports]
        bridge_members[name] = [str(p).strip() for p in ports if str(p).strip()]
    bridge_master = {}
    for master, ports in bridge_members.items():
        for port in ports:
            bridge_master.setdefault(port, []).append(master)

    rows = []
    names = sorted(set(devices) | set(by_device))
    for name in names:
        # Kernel placeholder/tunnel devices (lo, erspan0, gre0, ifb-*, ...) are
        # internal system devices and must not be displayed or bound.
        if is_virtual_placeholder_iface(name):
            continue
        device = devices.get(name, {}) or {}
        linked = by_device.get(name, [])
        logical = linked[0] if linked else {}
        # PPPoE 会话的 L3 地址在 l3_device(pppoe-eth2) 上；底层物理口(eth2)
        # 只是承载链路、没有独立三层。标记为 pppoe_physical，供策略路由/限速/
        # 流量统计等“选择 WAN 出口”的界面把物理口过滤掉，只保留 PPP 虚拟接口。
        pppoe_physical = any(
            str(l.get('proto', '')).lower() == 'pppoe'
            and l.get('device') == name
            and l.get('l3_device')
            and l.get('l3_device') != name
            for l in logicals
        )
        ip, mask = _first_address(device)
        if not ip and logical and not pppoe_physical:
            ip, mask = _first_address(logical)
        up = bool(device.get('up') or device.get('carrier') or logical.get('up'))
        direct_logicals = [item.get('interface') for item in linked if item.get('interface')]
        # The bridge member port (e.g. eth0) itself does not have a logical interface, but inherits the zone affiliation of its bridge (br-lan).
        zone_logicals = list(direct_logicals)
        for master in bridge_master.get(name, []):
            for item in by_device.get(master, []):
                if item.get('interface') and item.get('interface') not in zone_logicals:
                    zone_logicals.append(item.get('interface'))
        row = {
            'name': name,
            'type': _infer_type(name, device, logical),
            'status': 'UP' if up else 'DOWN',
            'ip': ip or '',
            'mask': mask or '',
            'mac': device.get('macaddr', '') or '',
            'mtu': str(device.get('mtu', '') or ''),
            'logical': direct_logicals,
            'proto': logical.get('proto', '') or '',
            'zones': _zone_membership(name, zones, zone_logicals),
            'bridge_port': name in bridge_master,
            'bridge_master': bridge_master.get(name, []),
            'bridge_members': bridge_members.get(name, []),
            'pppoe_physical': pppoe_physical,
            'native': True,
        }
        rows.append(row)

    return {
        'native': NATIVE,
        'devices': rows,
        'interfaces': logicals,
        'network': network,
        'firewall_zones': [z for z in zones.values() if z.get('.type') == 'zone'],
        'errors': [err for err in (dev_err, if_err) if err],
    }


def openwrt_iface_rows():
    """供现有网络接口页面使用；非原生模式或 ubus 不可用时返回 None。"""
    if not NATIVE:
        return None
    data = network_snapshot()
    if data['errors'] and not data['devices']:
        return None
    return data['devices']


def wan_zone_devices():
    """Return device rows that belong to a WAN firewall zone.

    Advanced policy routing must only offer real WAN egresses (WAN/WAN2,
    PPPoE, VLAN-on-WAN, ...). The old candidate list enumerated every
    physical port from netiface, so LAN bridge members such as eth0 were
    offered even though they have no IP/gateway and produced empty route
    tables. Firewall zones are the authoritative membership source on
    OpenWrt; bridge membership is already resolved by network_snapshot().
    """
    rows = openwrt_iface_rows() or []
    result = []
    for row in rows:
        # PPPoE 底层物理口（如 eth2）没有独立三层，仅承载 PPPoE 会话；
        # 真正的 WAN 出口是 PPP 虚拟接口（pppoe-eth2），物理口必须从
        # 策略路由/NAT/DDNS 等出口候选中剔除，否则会生成空路由表。
        if row.get('pppoe_physical'):
            continue
        zones = row.get('zones') or []
        if not isinstance(zones, (list, tuple)):
            zones = [zones]
        if any(str(zone).strip().lower().startswith('wan') for zone in zones):
            result.append(row)
    return result


_PHYSICAL_PORT = re.compile(r'^(eth|lan|wan|usb|wlan)\d+(?:\.\d+)?$', re.I)


def _uci_interface_names(network=None):
    network = network if network is not None else uci_show('network')
    return {section for section, values in network.items()
            if str(values.get('.type', '')).lower() == 'interface'}


def _is_bridge_port(name, network=None):
    network = network if network is not None else uci_show('network')
    for values in network.values():
        if str(values.get('.type', '')).lower() != 'device':
            continue
        ports = values.get('ports') or []
        if not isinstance(ports, list):
            ports = [ports]
        if name in [str(p).strip() for p in ports]:
            return True
    return False


def _logicals_for_device(name, network=None):
    network = network if network is not None else uci_show('network')
    result = []
    for section, values in network.items():
        if str(values.get('.type', '')).lower() != 'interface':
            continue
        dev = values.get('device') or values.get('ifname') or ''
        devs = dev if isinstance(dev, list) else [dev]
        if name in [str(d).strip() for d in devs]:
            result.append(section)
    return result


def interface_action(name, action):
    """对 OpenWrt 接口执行 up/down/restart。

    ubus network.interface 只接受逻辑接口名（wan3），不接受物理设备名（eth3）。
    因此当页面传入物理设备时，先查找其关联的 UCI 逻辑接口再操作。
    """
    if not _SAFE_NAME.match(name or ''):
        return {'ok': False, 'error': '非法的接口名'}
    if action not in ('up', 'down', 'restart'):
        return {'ok': False, 'error': '不支持的操作'}

    network = uci_show('network')
    if name in _uci_interface_names(network):
        targets = [name]
    else:
        targets = _logicals_for_device(name, network)
        if not targets:
            return {'ok': False, 'error': '设备 %s 没有关联的逻辑接口' % name}

    results, error = [], None
    for target in targets:
        if action in ('down', 'restart'):
            _, err = ubus_call('network.interface', 'down', {'interface': target})
            if err:
                error = err
                continue
        if action in ('up', 'restart'):
            result, err = ubus_call('network.interface', 'up', {'interface': target})
            if err:
                error = err
                continue
            results.append(result)
    return {'ok': error is None, 'targets': targets, 'result': results, 'error': error}


def _normalize_option_values(option, value):
    """Return UCI values for an option. DNS accepts whitespace-separated lists."""
    values = value if isinstance(value, (list, tuple)) else [value]
    items = []
    for item in values:
        item = str(item).strip()
        if not item:
            continue
        if option == 'dns':
            items.extend(part for part in item.split() if part)
        elif item not in items:
            items.append(item)
    return items


def _write_option(section, option, value):
    """Delete and rewrite one UCI option with the correct scalar/list type."""
    _run(['/sbin/uci', '-q', 'delete', '%s.%s' % (section, option)])
    items = _normalize_option_values(option, value)
    if not items:
        return 0, ''
    if option in _LIST_OPTIONS:
        for item in items:
            rc, _, err = _run(['/sbin/uci', '-q', 'add_list', '%s.%s=%s' % (section, option, item)])
            if rc != 0:
                return rc, err
        return 0, ''
    rc, _, err = _run(['/sbin/uci', '-q', 'set', '%s.%s=%s' % (section, option, items[0])])
    return rc, err


def set_bridge_ports(bridge_name, ports):
    """按网桥设备名更新其 ports 列表（UCI device section 用索引名寻址）。"""
    current = uci_show('network') or {}
    section = None
    for sec, values in current.items():
        if str(values.get('name', '')).strip() == str(bridge_name).strip():
            section = sec
            break
    if not section:
        return {'ok': False, 'error': '网桥不存在: %s' % bridge_name}
    rc, err = _write_option('network.%s' % section, 'ports', ports)
    if rc != 0:
        return {'ok': False, 'error': err or '更新网桥端口失败'}
    return {'ok': True, 'section': section}


def apply_network_changes(name, changes, reload_network=True):
    """通过 uci 修改接口配置。changes 为 dict，仅允许白名单选项。"""
    if not _SAFE_NAME.match(name or ''):
        return {'ok': False, 'error': '非法的接口名'}
    if not isinstance(changes, dict) or not changes:
        return {'ok': False, 'error': '没有可提交的变更'}
    changes = dict(changes)

    current = uci_show('network') or {}
    if name not in current:
        return {'ok': False, 'error': '接口不存在: %s' % name}
    section = current.get(name) or {}

    # br-lan 这类接口的 device 是网桥；表单里的“物理网卡”实际是网桥成员端口。
    # 保持逻辑接口继续绑定网桥，只把用户选择的物理口写回网桥 ports。
    raw_device = section.get('device') or section.get('ifname') or ''
    current_devices = [str(d).strip() for d in _as_list(raw_device) if str(d).strip()]
    bridge_section = None
    bridge_name = None
    for dev in current_devices:
        for sec, values in current.items():
            if str(values.get('name', '')).strip() != dev:
                continue
            if values.get('ports') or str(values.get('type', '')).lower() == 'bridge':
                bridge_name, bridge_section = dev, sec
                break
        if bridge_section:
            break
    if bridge_section and 'device' in changes:
        ports = changes.pop('device')
        if isinstance(ports, str):
            ports = [p.strip() for p in ports.split(',') if p.strip()]
        rc, err = _write_option('network.%s' % bridge_section, 'ports', ports)
        if rc != 0:
            return {'ok': False, 'error': err or '更新网桥端口失败'}

    # 清理旧的扩展地址：既清 UCI extip 记录，也清历史上写入的额外 ipaddr。
    for option, list_option in (('extip', 'ipaddr'), ('extip6', 'ip6addr')):
        stale = _as_list(section.get(option))
        if option == 'extip' and 'ipaddr' not in changes:
            addrs = _as_list(section.get('ipaddr'))
            stale.extend(addrs[1:])
        elif option == 'extip6' and 'ip6addr' not in changes:
            addrs = _as_list(section.get('ip6addr'))
            stale.extend(addrs[1:])
        for item in stale:
            _run(['/sbin/uci', '-q', 'del_list',
                  'network.%s.%s=%s' % (name, list_option, item)])

    for option, value in changes.items():
        option = option.strip()
        if option not in _WEB_OPTIONS:
            return {'ok': False, 'error': '不允许修改选项: %s' % option}
        rc, err = _write_option('network.%s' % name, option, value)
        if rc != 0:
            return {'ok': False, 'error': err or 'uci 写入失败'}

    # 扩展 IP 必须写进 netifd 认识的 ipaddr/ip6addr 列表才会真正生成地址。
    ext4 = _parse_extra_ips(changes.get('extip', section.get('extip', '')), 4)
    ext6 = _parse_extra_ips(changes.get('extip6', section.get('extip6', '')), 6)
    if ext4 is None:
        return {'ok': False, 'error': '扩展 IPv4 地址格式不合法，请按 IP/掩码[/网关] 填写'}
    if ext6 is None:
        return {'ok': False, 'error': '扩展 IPv6 地址格式不合法，请按 IP/前缀长度填写'}
    for item in ext4:
        rc, _, err = _run(['/sbin/uci', '-q', 'add_list',
                           'network.%s.ipaddr=%s' % (name, item)])
        if rc != 0:
            return {'ok': False, 'error': err or '写入扩展 IPv4 失败'}
    for item in ext6:
        rc, _, err = _run(['/sbin/uci', '-q', 'add_list',
                           'network.%s.ip6addr=%s' % (name, item)])
        if rc != 0:
            return {'ok': False, 'error': err or '写入扩展 IPv6 失败'}

    rc, _, err = _run(['/sbin/uci', 'commit', 'network'])
    if rc != 0:
        return {'ok': False, 'error': err or 'uci commit 失败'}
    if reload_network:
        _run(['/etc/init.d/network', 'reload'], timeout=30)
    return {'ok': True, 'interface': name, 'changes': changes}


def create_interface(name, changes):
    """基于已有物理设备新建一个 OpenWrt 逻辑接口（UCI interface section）。

    原生模式下，eth0 等物理设备没有关联的逻辑接口，旧的逻辑只允许编辑
    UCI 中已存在的 section，导致这些设备无法配置。这里提供新建能力。
    """
    if not _SAFE_NAME.match(name or ''):
        return {'ok': False, 'error': '非法的接口名'}
    current = uci_show('network')
    if name in current:
        return {'ok': False, 'error': '接口 %s 已存在' % name}
    rc, _, err = _run(['/sbin/uci', '-q', 'set', 'network.%s=interface' % name])
    if rc != 0:
        return {'ok': False, 'error': err or '创建接口失败'}
    for option, value in (changes or {}).items():
        option = option.strip()
        if option not in _WEB_OPTIONS:
            continue
        rc, err = _write_option('network.%s' % name, option, value)
        if rc != 0:
            # If it fails, roll back the newly created section
            _run(['/sbin/uci', '-q', 'delete', 'network.%s' % name])
            _run(['/sbin/uci', 'commit', 'network'])
            return {'ok': False, 'error': err or '写入 %s 失败' % option}
    ext4 = _parse_extra_ips((changes or {}).get('extip', ''), 4)
    ext6 = _parse_extra_ips((changes or {}).get('extip6', ''), 6)
    if ext4 is None or ext6 is None:
        _run(['/sbin/uci', '-q', 'delete', 'network.%s' % name])
        _run(['/sbin/uci', 'commit', 'network'])
        return {'ok': False, 'error': '扩展 IP 地址格式不合法'}
    for item in ext4:
        _run(['/sbin/uci', '-q', 'add_list', 'network.%s.ipaddr=%s' % (name, item)])
    for item in ext6:
        _run(['/sbin/uci', '-q', 'add_list', 'network.%s.ip6addr=%s' % (name, item)])
    rc, _, err = _run(['/sbin/uci', 'commit', 'network'])
    if rc != 0:
        return {'ok': False, 'error': err or 'uci commit 失败'}
    _run(['/etc/init.d/network', 'reload'], timeout=30)
    return {'ok': True, 'interface': name, 'changes': changes}


def set_interface_zone(name, zone):
    """Move a logical interface to the requested firewall zone.

    'none' or an empty zone removes it from every zone. The edit dialog uses
    the same control as the create dialog, so zone changes must work too.
    """
    name = str(name or '').strip()
    if not _SAFE_NAME.match(name):
        return {'ok': False, 'error': '非法的接口名'}
    zone = str(zone or '').strip()
    target = None
    firewall = uci_show('firewall')
    for section, values in firewall.items():
        if str(values.get('.type', '')).lower() != 'zone':
            continue
        zone_name = str(values.get('name', '')).strip()
        if zone and zone != 'none' and zone_name == zone:
            target = section
        networks = values.get('network') or []
        if not isinstance(networks, list):
            networks = [networks]
        networks = [str(n).strip() for n in networks if str(n).strip()]
        if name in networks:
            remaining = [n for n in networks if n != name]
            _run(['/sbin/uci', '-q', 'delete', 'firewall.%s.network' % section])
            for item in remaining:
                _run(['/sbin/uci', '-q', 'add_list', 'firewall.%s.network=%s' % (section, item)])
    if zone and zone != 'none':
        if not target:
            return {'ok': False, 'error': '防火墙区域不存在: %s' % zone}
        _run(['/sbin/uci', '-q', 'add_list', 'firewall.%s.network=%s' % (target, name)])
    rc, _, err = _run(['/sbin/uci', 'commit', 'firewall'])
    if rc != 0:
        return {'ok': False, 'error': err or 'firewall commit 失败'}
    # fw3/fw4 已移除：不再 reload /etc/init.d/firewall，改为重下自研 nft 策略，
    # 让 WAN 口変化（如新接口加入 wan zone）后的默认 masquerade / 拦截即时生效。
    try:
        import nft_firewall
        nft_firewall.apply_policy_rules({})
    except Exception:
        pass
    return {'ok': True, 'interface': name, 'zone': zone or 'none'}


def bind_interface_to_zone(name, zone):
    """Add a newly created logical interface to an existing firewall zone."""
    if not _SAFE_NAME.match(name or '') or not _SAFE_NAME.match(zone or ''):
        return {'ok': False, 'error': '非法的接口名或区域名'}
    firewall = uci_show('firewall')
    target = None
    for section, values in firewall.items():
        if (str(values.get('.type', '')).lower() == 'zone'
                and str(values.get('name', '')).strip() == zone):
            target = section
            break
    if not target:
        return {'ok': False, 'error': '防火墙区域不存在: %s' % zone}
    networks = firewall[target].get('network') or []
    if not isinstance(networks, list):
        networks = [networks]
    if name not in [str(n).strip() for n in networks]:
        _run(['/sbin/uci', '-q', 'add_list', 'firewall.%s.network=%s' % (target, name)])
        _run(['/sbin/uci', 'commit', 'firewall'])
    return {'ok': True, 'zone': zone, 'interface': name}


# Interfaces that belong to the base system and must never be removable from the UI.
_SYSTEM_LOGICALS = {'lan', 'wan', 'wan6', 'loopback', 'lo'}


def delete_interface(name, device=None):
    """删除用户接口并释放其网络/IP 配置。

    系统保留的 lan/loopback/网桥成员不可删除；但独立物理口（eth1、eth2 等）
    即使在旁路模式下当前没有 WAN 逻辑接口，也允许从界面释放。删除逻辑接口时
    会同步清理防火墙区域绑定与 DHCP 服务，flush 设备 IP 并重载网络。
    """
    name = str(name or '').strip()
    if not _SAFE_NAME.match(name):
        return {'ok': False, 'error': '非法的接口名'}

    current = uci_show('network')
    section = current.get(name) or {}
    section_type = str(section.get('.type', '')).lower()
    dev = str(device or section.get('device') or section.get('ifname') or '').strip()
    if dev and not _SAFE_NAME.match(dev):
        return {'ok': False, 'error': '非法的设备名'}

    port = dev or name
    physical_port = bool(_PHYSICAL_PORT.match(port)) and not _is_bridge_port(port, current)
    reserved = name.lower() in _SYSTEM_LOGICALS
    if reserved:
        # wan/eth1 is deletable only when the caller explicitly targets that
        # standalone physical port; removing "wan" from any other device is blocked.
        same_device = section.get('device') in (port, [port]) or section.get('ifname') in (port, [port])
        if not (physical_port and same_device):
            return {'ok': False, 'error': '系统保留接口不允许删除'}

    if section_type != 'interface':
        # A bare physical port (e.g. eth1 in bypass mode, no logical interface):
        # remove its UCI device section if present, then flush and bring it down.
        if not physical_port or name.startswith('br-'):
            return {'ok': False, 'error': '接口不存在或不是可删除的物理接口: %s' % name}
        for section_name, values in current.items():
            if (str(values.get('.type', '')).lower() == 'device'
                    and str(values.get('name', '')).strip() == name):
                _run(['/sbin/uci', '-q', 'delete', 'network.%s' % section_name])
        _run(['/sbin/uci', 'commit', 'network'])
        _run(['/sbin/ip', 'addr', 'flush', 'dev', name])
        _run(['/sbin/ip', 'link', 'set', 'dev', name, 'down'])
        _run(['/etc/init.d/network', 'reload'], timeout=30)
        return {'ok': True, 'interface': name, 'device': name}

    # Take the logical interface down before removing its UCI section.
    interface_action(name, 'down')

    # Unbind the interface from all firewall zones.
    firewall = uci_show('firewall')
    for zone, values in firewall.items():
        nets = values.get('network')
        if not nets:
            continue
        nets = nets if isinstance(nets, list) else [nets]
        kept = [item for item in nets if item != name]
        if len(kept) == len(nets):
            continue
        _run(['/sbin/uci', '-q', 'delete', 'firewall.%s.network' % zone])
        for item in kept:
            _run(['/sbin/uci', '-q', 'add_list', 'firewall.%s.network=%s' % (zone, item)])

    # Remove DHCP sections that were serving this interface.
    dhcp = uci_show('dhcp')
    for section_name, values in dhcp.items():
        if values.get('interface') == name:
            _run(['/sbin/uci', '-q', 'delete', 'dhcp.%s' % section_name])

    # Delete the UCI interface section itself.
    _run(['/sbin/uci', '-q', 'delete', 'network.%s' % name])
    for config in ('network', 'firewall', 'dhcp'):
        rc, _, err = _run(['/sbin/uci', 'commit', config])
        if rc != 0:
            return {'ok': False, 'error': err or ('uci commit %s 失败' % config)}

    # Release the IP address on the underlying device (never touch bridges).
    if dev and not dev.startswith('br-'):
        _run(['/sbin/ip', 'addr', 'flush', 'dev', dev])
        _run(['/sbin/ip', 'link', 'set', 'dev', dev, 'down'])

    _run(['/etc/init.d/network', 'reload'], timeout=30)
    return {'ok': True, 'interface': name, 'device': dev}


@route('/api/openwrt/network', method=['GET', 'POST'])
@checkAccess
def api_openwrt_network():
    return json.dumps(network_snapshot(), ensure_ascii=False, cls=JSONEncoder)


@route('/api/openwrt/network/interface/<name>/<action>', method=['GET', 'POST'])
@checkAccess
def api_openwrt_interface_action(name, action):
    return json.dumps(interface_action(name, action), ensure_ascii=False)


def _request_changes():
    """从表单或 JSON 提取变更字段。"""
    changes = {}
    for key in request.forms:
        values = request.forms.getlist(key)
        changes[key] = values if len(values) > 1 else values[0]
    try:
        payload = request.json
    except Exception:
        payload = None
    if isinstance(payload, dict):
        changes.update(payload)
    # jQuery traditional serialization avoids device[], but keep the alias for
    # older cached pages that still post the array form.
    if 'device[]' in changes and 'device' not in changes:
        changes['device'] = changes.pop('device[]')
    return changes


def _request_changes_with_zone():
    changes = _request_changes()
    zone = changes.pop('zone', 'none')
    if isinstance(zone, (list, tuple)):
        zone = zone[0] if zone else 'none'
    return changes, str(zone or 'none').strip()


@route('/api/openwrt/network/interface/<name>', method='POST')
@checkAccess
def api_openwrt_network_apply(name):
    changes, zone = _request_changes_with_zone()
    # 路线 A：表里存在的用户接口写回统一层，保证表/conf/UCI 一致；
    # 系统接口（lan/wan）不在表里，仍走原生 apply_network_changes。
    try:
        managed = row_by_name(name)
        if managed:
            table_changes = changes_from_native(changes)
            if zone:
                table_changes['ifacezone'] = zone.upper() if zone.lower() in (
                    'lan', 'wan') else zone
            result = update(managed.get('id'), table_changes)
            return json.dumps(result, ensure_ascii=False)
    except Exception:
        pass
    result = apply_network_changes(name, changes)
    if result.get('ok') and zone:
        zone_result = set_interface_zone(name, zone)
        if not zone_result.get('ok'):
            return json.dumps({'ok': False, 'error': '接口已保存，但区域绑定失败：%s' % zone_result.get('error')}, ensure_ascii=False)
        result['zone'] = zone
    return json.dumps(result, ensure_ascii=False)


@route('/api/openwrt/network/interface', method='POST')
@checkAccess
def api_openwrt_network_create():
    """新建逻辑接口；请求需带 name 与 device。"""
    changes, zone = _request_changes_with_zone()
    name = str(changes.pop('name', '') or '').strip()
    devices = changes.pop('device', [])
    if not isinstance(devices, (list, tuple)):
        devices = [devices]
    devices = [str(d).strip() for d in devices if str(d).strip()]
    if not name:
        return json.dumps({'ok': False, 'error': '缺少接口名'}, ensure_ascii=False)
    if not devices or any(not _SAFE_NAME.match(d) for d in devices):
        return json.dumps({'ok': False, 'error': '非法的设备名'}, ensure_ascii=False)
    changes['device'] = devices if len(devices) > 1 else devices[0]
    # The default proto is static to avoid leaving an incomplete section
    changes.setdefault('proto', 'static')
    # 路线 A：新建物理口接口统一写入表/conf，再由统一层派生 UCI。
    try:
        row = changes_from_native(changes)
        row['name'] = name
        if zone:
            row['ifacezone'] = zone.upper() if zone.lower() in ('lan', 'wan') else zone
        result = create(row)
        return json.dumps(result, ensure_ascii=False)
    except Exception:
        pass
    result = create_interface(name, changes)
    if result.get('ok') and zone:
        zone_result = set_interface_zone(name, zone)
        if not zone_result.get('ok'):
            return json.dumps({'ok': False, 'error': '接口已创建，但区域绑定失败：%s' % zone_result.get('error')}, ensure_ascii=False)
        result['zone'] = zone
    return json.dumps(result, ensure_ascii=False)


@route('/api/openwrt/network/delete/<name>', method=['POST'])
@checkAccess
def api_openwrt_network_delete(name):
    """Delete a non-reserved logical interface and reload the network.

    路线 A：表里存在的用户接口（如 eth2）走统一层，表/conf/UCI/zone 一起
    清理，杜绝“界面删了、conf 还在”的应用不一致。系统接口不在表里，仍
    走原生 delete_interface。
    """
    changes = _request_changes()
    device = str(changes.get('device', '') or '').strip()
    try:
        target = device or name
        managed = row_by_name(target) or row_by_name(name)
        if managed:
            return json.dumps(delete(managed.get('id')), ensure_ascii=False)
    except Exception:
        pass
    return json.dumps(delete_interface(name, device), ensure_ascii=False)

# ===== 合并自 netiface_store.py：netiface 表 -> UCI 写入层 =====
SYSTEM_IFACES = {'br-lan'}


def is_system_iface(name):
    return str(name or '').strip() in SYSTEM_IFACES


_SELECT = ("select id,ifacename,ifacetype,ifacezone,ipaddr,netmask,gateway,"
           "defaultgw,extip,extip6,username,password,mtu,osize,promisc "
           "from netiface")

_ZONE_OF = {'LAN': 'lan', 'LANEXT': 'lan', 'WAN': 'wan'}
_PROTO_OF = {'STATIC': 'static', 'DHCP': 'dhcp', 'ADSL': 'pppoe'}


# ---------------------------------------------------------------- UCI 读取
def _uci_set(section, option, value):
    rc, _, err = _run([_UCI_BIN, '-q', 'set', '%s.%s=%s' % (section, option, value)])
    return rc == 0, err


def _uci_delete(section, option=None):
    target = '%s.%s' % (section, option) if option else section
    return _run([_UCI_BIN, '-q', 'delete', target])


def _uci_add_section(section, section_type):
    """创建命名 section：uci set network.<name>=<type>。"""
    return _run([_UCI_BIN, '-q', 'set', '%s=%s' % (section, section_type)])


def _uci_add_list(section, option, value):
    return _run([_UCI_BIN, '-q', 'add_list', '%s.%s=%s' % (section, option, value)])


def _store_write_option(section, option, values):
    """删除并重写一个 UCI option，list 值用 add_list。"""
    _uci_delete(section, option)
    if values is None or values == '':
        return True
    items = values if isinstance(values, (list, tuple)) else [values]
    for item in items:
        item = str(item).strip()
        if not item:
            continue
        if option in ('ipaddr', 'ip6addr', 'dns', 'ports', 'network'):
            rc, _, _ = _uci_add_list(section, option, item)
        else:
            rc, _ = _uci_set(section, option, item)
        if rc != 0:
            return False
    return True


# ---------------------------------------------------------------- 表 / conf
def rows():
    return readDb(_SELECT + ' order by id', ())


def row_by_id(iface_id):
    result = readDb(_SELECT + ' where id=%s', (iface_id,))
    return result[0] if result else None


def row_by_name(name):
    """原生界面编辑传的是设备名/逻辑名；按 ifacename 精确匹配表记录。

    多网卡桥界面传的是逻辑名 bond_<id>（表里 ifacename 存的是 'eth3,eth2'），
    需额外按 section_name 反查，否则删除时会漏掉表记录与桥设备造成界面残留。
    """
    name = str(name or '').strip()
    if not name:
        return None
    result = readDb(_SELECT + ' where ifacename=%s', (name,))
    if result:
        return result[0]
    # 逻辑名反查：bond_<id> -> 表主键
    m = re.match(r'^bond_(\d+)$', name)
    if m:
        by_id = row_by_id(int(m.group(1)))
        if by_id and ',' in (by_id.get('ifacename') or ''):
            return by_id
    # 兜底：逐行比对 section_name，覆盖历史命名差异
    for row in rows():
        if section_name(row) == name:
            return row
    return None


def changes_from_native(changes):
    """把 edgewrt_network 的 UCI 风格字段映射为 netiface 表字段。

    UCI: device / proto / ipaddr / netmask / gateway / username / password /
         mtu / extip / extip6 / defaultgw / osize / promisc
    表:  ifacename / ifacetype / ...（ifacetype 用 STATIC/DHCP/ADSL）
    """
    out = {}
    if 'device' in changes:
        dev = changes.get('device')
        if isinstance(dev, (list, tuple)):
            dev = ','.join(str(d) for d in dev if str(d).strip())
        out['ifacename'] = str(dev or '').strip()
    proto_map = {'static': 'STATIC', 'dhcp': 'DHCP', 'pppoe': 'ADSL', 'none': 'DHCP'}
    if 'proto' in changes:
        out['ifacetype'] = proto_map.get(str(changes.get('proto') or '').lower(), 'STATIC')
    for key in ('ipaddr', 'netmask', 'gateway', 'username', 'password', 'mtu',
                'extip', 'extip6', 'defaultgw', 'osize', 'promisc'):
        if key in changes:
            out[key] = changes[key]
    if 'ifacezone' in changes:
        out['ifacezone'] = changes['ifacezone']
    return out


def is_managed(name_or_id):
    """该接口是否在 netiface 表中（用户配置接口，需走统一层）。

    编辑表单的 id 可能是数字主键，也可能是设备/逻辑名，两者都识别。
    """
    key = str(name_or_id or '').strip()
    if not key:
        return False
    row = row_by_id(int(key)) if key.isdigit() else row_by_name(key)
    if not row:
        return False
    # 系统保留接口不归统一层托管：编辑必须走原生 network.lan 路径。
    if is_system_iface(row.get('ifacename')):
        return False
    return True


def _conf_line(row):
    iface_id = row.get('id')
    name = row.get('ifacename') or ''
    itype = (row.get('ifacetype') or '').upper()
    osize = row.get('osize') or 5
    promisc = row.get('promisc') or 0
    common = 'id=%s ifacename=%s' % (iface_id, name)
    if itype == 'STATIC':
        return ('netiface_%s=(%s ifacetype=STATIC ipaddr=%s netmask=%s gateway=%s '
                'defaultgw=%s extip=%s extip6=%s osize=%s promisc=%s)' % (
                    iface_id, common, row.get('ipaddr') or '', row.get('netmask') or '',
                    row.get('gateway') or '', row.get('defaultgw') or 0,
                    (row.get('extip') or '').replace('\n', ';'),
                    (row.get('extip6') or '').replace('\n', ';'), osize, promisc))
    if itype == 'DHCP':
        return 'netiface_%s=(%s ifacetype=DHCP osize=%s promisc=%s)' % (
            iface_id, common, osize, promisc)
    if itype == 'ADSL':
        return ('netiface_%s=(%s ifacetype=ADSL username=%s password=%s defaultgw=%s '
                'mtu=%s osize=%s promisc=%s)' % (
                    iface_id, common, row.get('username') or '', row.get('password') or '',
                    row.get('defaultgw') or 0, row.get('mtu') or 1500, osize, promisc))
    return ''


def regen_conf():
    """兼容旧调用名：不再生成 netiface.conf，UCI 已是唯一事实源。"""
    return True


# ---------------------------------------------------------------- UCI 派生
def section_name(row):
    """逻辑接口名：单网卡=物理口名，多网卡=bond_<id>（与旧脚本/界面约定一致）。"""
    name = row.get('ifacename') or ''
    return ('bond_%s' % row.get('id')) if ',' in name else name


def bridge_device_name(row):
    """多网卡记录的网桥设备名（bond_<id>），单网卡返回空。"""
    name = row.get('ifacename') or ''
    return ('bond_%s' % row.get('id')) if ',' in name else ''


def bridge_section(row):
    """网桥 device section 名（UCI 命名 section，便于幂等重建与清理）。"""
    bname = bridge_device_name(row)
    return ('%s_dev' % bname) if bname else ''


def bridge_macaddr(row):
    """为网桥生成独立的本地管理 MAC（LAA），避免与成员口 MAC 相同。

    Linux bridge 默认继承成员口中数值最小的 MAC 作为桥 MAC（eth3 的
    b4:19 < eth2 的 b4:2d，故 bond_13 的 MAC == eth3）。当 eth2/eth3 同在
    一个 ESXi portgroup 时，桥用 eth3 的 MAC 发送帧会被 vSwitch 判定为
    MAC 漂移/冲突。取成员口 OUI + 接口 id 派生一个 02 开头的 LAA，
    保证与任何成员口都不同，且重启后稳定不变。
    """
    ports = [p.strip() for p in (row.get('ifacename') or '').split(',') if p.strip()]
    if len(ports) < 2:
        return ''
    oui = ''
    for port in ports:
        try:
            with open('/sys/class/net/%s/address' % port) as fh:
                cand = fh.read().strip().lower()
            if re.match(r'^[0-9a-f]{2}(:[0-9a-f]{2}){5}$', cand):
                oui = cand[:8]
                break
        except Exception:
            continue
    if not oui:
        oui = '00:0c:29'
    suffix = int(row.get('id') or 0) & 0xFFFFFF
    return '02:%s:%02x:%02x:%02x' % (
        oui[3:], (suffix >> 16) & 0xFF, (suffix >> 8) & 0xFF, suffix & 0xFF)


def _extra_ipv4(text):
    values = []
    for raw in (text or '').replace('\n', ';').split(';'):
        raw = raw.strip()
        if not raw:
            continue
        parts = raw.split('/')
        if len(parts) >= 2:
            values.append('%s/%s' % (parts[0], parts[1]))
    return values


def _extra_ipv6(text):
    values = []
    for raw in (text or '').replace('\n', ';').split(';'):
        raw = raw.strip()
        if not raw:
            continue
        values.append(raw.split('/')[0])
    return values


def _set_zone(name, zone):
    """把逻辑接口 name 移到指定 firewall zone，并从其他 zone 移除。"""
    firewall = uci_show('firewall')
    target_sec = None
    for sec, values in firewall.items():
        if str(values.get('_type', '')).lower() != 'zone':
            continue
        zname = str(values.get('name', '')).strip().lower()
        if zname == zone:
            target_sec = sec
        nets = values.get('network')
        if not nets:
            continue
        nets = nets if isinstance(nets, list) else [nets]
        kept = [n for n in nets if str(n).strip() != name]
        if len(kept) != len(nets):
            _store_write_option('firewall.%s' % sec, 'network', kept)
    if target_sec:
        firewall = uci_show('firewall')
        nets = firewall[target_sec].get('network')
        nets = nets if isinstance(nets, list) else ([nets] if nets else [])
        if name not in [str(n).strip() for n in nets]:
            _uci_add_list('firewall.%s' % target_sec, 'network', name)
    return target_sec is not None


def sync_uci(reload_network=True):
    """以 netiface 表/conf 为准，单向生成 UCI 并绑定 firewall zone。

    仅校正带 edgewrt_id 标记的 section；系统段一律保留。
    """
    if not NATIVE:
        return {'ok': False, 'error': '非原生模式，跳过 UCI 派生'}
    desired = {}
    for row in rows():
        # 系统保留接口（br-lan）只做界面初始值，不派生 UCI、不绑 firewall zone。
        if is_system_iface(row.get('ifacename')):
            continue
        name = section_name(row)
        if not name or not re.match(r'^[A-Za-z0-9_.\-]+$', name):
            continue
        desired[name] = row

    network = uci_show('network')
    # 1. 清理：带 edgewrt_id 标记但表中已不存在的 section（含桥 device）
    for sec, values in network.items():
        if values.get('edgewrt_id') and sec not in desired \
                and sec not in [bridge_section(r) for r in desired.values()]:
            _uci_delete('network.%s' % sec)
            logging.info('netiface_store: removed stale UCI section %s', sec)

    # 1b. 多网卡记录：生成/更新 bridge device（ports=物理网卡列表），
    #     interface 的 device 必须指向桥名，绝不能写 'eth2,eth3' 这种非法值。
    for name, row in desired.items():
        br_name = bridge_device_name(row)
        if not br_name:
            continue
        dev_sec = bridge_section(row)
        if dev_sec not in network or str(network[dev_sec].get('_type', '')).lower() != 'device':
            _uci_add_section('network.%s' % dev_sec, 'device')
        _uci_set('network.%s' % dev_sec, 'edgewrt_id', str(row.get('id')))
        _uci_set('network.%s' % dev_sec, 'name', br_name)
        _uci_set('network.%s' % dev_sec, 'type', 'bridge')
        # 独立 LAA MAC：避免桥继承成员口 MAC 造成同 portgroup 的 MAC 冲突/漂移
        br_mac = bridge_macaddr(row)
        if br_mac:
            _uci_set('network.%s' % dev_sec, 'macaddr', br_mac)
        ports = [p.strip() for p in (row.get('ifacename') or '').split(',') if p.strip()]
        _store_write_option('network.%s' % dev_sec, 'ports', ports)

    # 2. 生成 / 更新
    for name, row in desired.items():
        section = 'network.%s' % name
        if name not in network or str(network[name].get('_type', '')).lower() != 'interface':
            _uci_add_section(section, 'interface')
        itype = (row.get('ifacetype') or '').upper()
        proto = _PROTO_OF.get(itype, 'static')
        device_value = bridge_device_name(row) or (row.get('ifacename') or '')
        _uci_set(section, 'edgewrt_id', str(row.get('id')))
        _uci_set(section, 'proto', proto)
        _uci_set(section, 'device', device_value)
        _uci_set(section, 'defaultgw', str(row.get('defaultgw') or 0))
        _uci_set(section, 'osize', str(row.get('osize') or 5))
        _uci_set(section, 'promisc', str(row.get('promisc') or 0))
        # 供 network-rule.sh 直接读取的扩展字段（原 netiface.conf 内容）。
        _uci_set(section, 'edgewrt_zone', (row.get('ifacezone') or '').upper())
        if bridge_device_name(row):
            _uci_set(section, 'edgewrt_ports',
                     ','.join(p.strip() for p in (row.get('ifacename') or '').split(',')
                              if p.strip()))
        else:
            _uci_delete(section, 'edgewrt_ports')
        _uci_set(section, 'edgewrt_extip', (row.get('extip') or '').replace('\n', ';'))
        _uci_set(section, 'edgewrt_extip6', (row.get('extip6') or '').replace('\n', ';'))
        if proto == 'static':
            _store_write_option(section, 'ipaddr', row.get('ipaddr') or '')
            _store_write_option(section, 'netmask', row.get('netmask') or '')
            if row.get('gateway'):
                _store_write_option(section, 'gateway', row.get('gateway'))
            else:
                _uci_delete(section, 'gateway')
            for opt, vals in (('ipaddr', _extra_ipv4(row.get('extip'))),
                              ('ip6addr', _extra_ipv6(row.get('extip6')))):
                for val in vals:
                    _uci_add_list(section, opt, val)
        elif proto == 'pppoe':
            _uci_set(section, 'username', row.get('username') or '')
            _uci_set(section, 'password', row.get('password') or '')
            _uci_set(section, 'mtu', str(row.get('mtu') or 1500))
        zone = _ZONE_OF.get((row.get('ifacezone') or '').upper(), 'wan')
        _set_zone(name, zone)

    _run([_UCI_BIN, 'commit', 'network'])
    _run([_UCI_BIN, 'commit', 'firewall'])
    if reload_network:
        _run(['/etc/init.d/network', 'reload'], timeout=30)
    # 派生完成后以 UCI 为准对账表，保证表字段与刚写入的 UCI 一致。
    try:
        reconcile_table_from_uci()
    except Exception as exc:
        logging.warning('post-sync reconcile failed: %s', exc)
    return {'ok': True, 'managed': len(desired)}


# ---------------------------------------------------------------- 写入 API
def create(row):
    iface = row.get('ifacename') or ''
    # 不允许新增接口占用系统保留名称，避免与 netifd 的 br-lan 冲突。
    if is_system_iface(iface):
        return {'ok': False, 'error': '%s 是系统保留接口，不能通过新增接口占用' % iface}
    writeDb("delete from netiface where ifacename=%s", (iface,))
    result = writeDb(
        "insert into netiface (ifacename,ifacetype,ifacezone,ipaddr,netmask,gateway,"
        "defaultgw,extip,extip6,username,password,mtu,osize,promisc) "
        "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (iface, row.get('ifacetype') or 'STATIC', row.get('ifacezone') or 'LAN',
         row.get('ipaddr') or '', row.get('netmask') or '', row.get('gateway') or '',
         row.get('defaultgw') or 0, row.get('extip') or '', row.get('extip6') or '',
         row.get('username') or '', row.get('password') or '', row.get('mtu') or 1500,
         row.get('osize') or 5, row.get('promisc') or 0))
    if not result:
        return {'ok': False, 'error': '写入接口表失败'}
    regen_conf()
    return sync_uci()


def update(iface_id, changes):
    current = row_by_id(iface_id)
    if not current:
        # 编辑表单可能传设备名而非主键
        named = row_by_name(iface_id)
        if named:
            iface_id = named.get('id')
            current = named
    if not current:
        return {'ok': False, 'error': '接口记录不存在: %s' % iface_id}
    if is_system_iface(current.get('ifacename')):
        return {'ok': False, 'error': '%s 是系统保留接口，请通过原生接口路径修改' % current.get('ifacename')}
    merged = dict(current)
    for key in ('ifacename', 'ifacetype', 'ifacezone', 'ipaddr', 'netmask', 'gateway',
                'defaultgw', 'extip', 'extip6', 'username', 'password', 'mtu',
                'osize', 'promisc'):
        if key in changes:
            merged[key] = changes[key]
    result = writeDb(
        "update netiface set ifacename=%s,ifacetype=%s,ifacezone=%s,ipaddr=%s,"
        "netmask=%s,gateway=%s,defaultgw=%s,extip=%s,extip6=%s,username=%s,"
        "password=%s,mtu=%s,osize=%s,promisc=%s where id=%s",
        (merged.get('ifacename'), merged.get('ifacetype'), merged.get('ifacezone'),
         merged.get('ipaddr') or '', merged.get('netmask') or '',
         merged.get('gateway') or '', merged.get('defaultgw') or 0,
         merged.get('extip') or '', merged.get('extip6') or '',
         merged.get('username') or '', merged.get('password') or '',
         merged.get('mtu') or 1500, merged.get('osize') or 5,
         merged.get('promisc') or 0, iface_id))
    if not result:
        return {'ok': False, 'error': '更新接口表失败'}
    regen_conf()
    return sync_uci()


def delete(iface_id):
    row = row_by_id(iface_id)
    if not row:
        named = row_by_name(iface_id)
        if named:
            iface_id = named.get('id')
            row = named
    if not row:
        return {'ok': False, 'error': '接口记录不存在: %s' % iface_id}
    if is_system_iface(row.get('ifacename')):
        return {'ok': False, 'error': '%s 是系统保留接口，不能删除' % row.get('ifacename')}
    name = section_name(row)
    dev_sec = bridge_section(row)
    result = writeDb("delete from netiface where id=%s", (iface_id,))
    if not result:
        return {'ok': False, 'error': '删除接口表记录失败'}
    regen_conf()
    # 删除 UCI section（带 edgewrt_id 标记），并解除 zone 绑定
    network = uci_show('network')
    if name in network:
        _uci_delete('network.%s' % name)
    # 多网卡桥：同时删除 bridge device section 和内核网桥
    br_name = bridge_device_name(row)
    if dev_sec and dev_sec in network:
        _uci_delete('network.%s' % dev_sec)
    if br_name:
        _run(['/sbin/ip', 'link', 'set', 'down', br_name])
        _run(['/sbin/ip', 'link', 'delete', br_name])
    firewall = uci_show('firewall')
    for sec, values in firewall.items():
        nets = values.get('network')
        if not nets:
            continue
        nets = nets if isinstance(nets, list) else [nets]
        kept = [n for n in nets if str(n).strip() != name]
        if len(kept) != len(nets):
            _store_write_option('firewall.%s' % sec, 'network', kept)
    _run([_UCI_BIN, 'commit', 'network'])
    _run([_UCI_BIN, 'commit', 'firewall'])
    _run(['/etc/init.d/network', 'reload'], timeout=30)
    return {'ok': True, 'interface': name}


def _zone_label_from_uci(logical_names, network_cfg, zones_cfg):
    """从 UCI firewall zone 判定 lan/wan 归属，返回 LAN/WAN/空串。

    netiface.ifacezone 不再是可信来源：区域归属以 OpenWrt firewall 的
    zone.network 绑定为准，与原生页面（_native_edit_iface_info）一致。
    """
    names = [str(n).strip() for n in (logical_names or []) if str(n).strip()]
    for zone in (zones_cfg or {}).values():
        if str(zone.get('.type', '')).lower() != 'zone':
            continue
        nets = zone.get('network') or []
        if not isinstance(nets, (list, tuple)):
            nets = [nets]
        nets = [str(n).strip() for n in nets if str(n).strip()]
        if not any(n in nets for n in names):
            continue
        zname = str(zone.get('name', '')).strip().lower()
        if 'wan' in zname:
            return 'WAN'
        if 'lan' in zname:
            return 'LAN'
    return ''


def zone_of_device(name):
    """以 UCI 为准判定某设备/逻辑接口属于 LAN 还是 WAN。

    返回 'LAN' / 'WAN' / ''（无法判定）。区域归属的唯一事实源是
    UCI firewall zone.network 绑定；netiface.ifacezone 仅作历史回退缓存。
    """
    name = str(name or '').strip()
    if not name:
        return ''
    try:
        snap = network_snapshot()
        network_cfg = snap.get('network') or {}
        zones_cfg = uci_show('firewall') or {}
        logicals = []
        for dev_row in (snap.get('devices') or []):
            if str(dev_row.get('name', '')) == name:
                logicals = [str(x).strip() for x in (dev_row.get('logical') or []) if str(x).strip()]
                break
        for sec, vals in network_cfg.items():
            if str(vals.get('.type', '')).lower() != 'interface':
                continue
            dev = vals.get('device') or vals.get('ifname') or ''
            devs = dev if isinstance(dev, (list, tuple)) else [dev]
            if name in [str(x).strip() for x in devs] or sec == name:
                if sec not in logicals:
                    logicals.append(sec)
        if not logicals:
            logicals = [name]
        return _zone_label_from_uci(logicals, network_cfg, zones_cfg)
    except Exception as exc:
        logging.debug('zone_of_device(%s) failed: %s', name, exc)
        return ''


def reconcile_table_from_uci():
    """以 UCI/ubus 真实状态对账 netiface 表，保证表是 UCI 的镜像。

    netiface 表保留作为「用户配置接口」的记录与回退缓存，但字段值一律以
    OpenWrt 自身数据为准：
      - IP/掩码/状态：ubus network.device 实时地址（最贴近系统）
      - 协议/网关：UCI network section
      - 区域(lan/wan)：UCI firewall zone
      - 逻辑接口名关联：ubus logical + UCI device 反查

    任何配置写入后、以及页面回退(读表)前都应调用，确保表与 UCI 一致。
    """
    if not NATIVE:
        return {'ok': False, 'skipped': 'non-native', 'updated': 0}
    snap = network_snapshot()
    devices = snap.get('devices') or []
    network_cfg = snap.get('network') or {}
    zones_cfg = uci_show('firewall') or {}
    # 物理设备 -> 实时行（ubus）
    by_device = {str(d.get('name', '')): d for d in devices}
    # UCI interface section -> 逻辑名映射（device/ifname 可能是 list）
    sec_by_device = {}
    for sec, values in network_cfg.items():
        if str(values.get('.type', '')).lower() != 'interface':
            continue
        dev = values.get('device') or values.get('ifname') or ''
        devs = dev if isinstance(dev, (list, tuple)) else [dev]
        for d in devs:
            d = str(d).strip()
            if d:
                sec_by_device.setdefault(d, []).append(sec)

    updated = 0
    for row in rows():
        raw = str(row.get('ifacename') or '')
        # 多网卡记录以逗号分隔；逐个设备匹配，取第一个命中 ubus 的作为字段来源。
        members = [m.strip() for m in raw.split(',') if m.strip()]
        dev_row = None
        for member in members:
            if member in by_device:
                dev_row = by_device[member]
                break
        if not dev_row:
            continue
        name = dev_row.get('name') or (members[0] if members else '')
        logicals = dev_row.get('logical') or []
        # 关联的逻辑接口名：ubus logical + UCI 里 device 指向该设备的 section。
        logical_names = [str(x).strip() for x in logicals if str(x).strip()]
        for member in members:
            for sec in sec_by_device.get(member, []):
                if sec not in logical_names:
                    logical_names.append(sec)

        changes = {}
        # 状态：ubus up/carrier 为准（UCI 无此字段，只能取实时）
        status = dev_row.get('status')
        if status in ('UP', 'DOWN'):
            changes['status'] = status

        # 关联的主 UCI interface section（配置字段的唯一来源）
        primary_sec = None
        for sec in logical_names:
            sec_vals = network_cfg.get(sec) or {}
            if sec_vals.get('proto') or str(sec_vals.get('.type', '')).lower() == 'interface':
                primary_sec = sec
                break

        # IP/掩码/网关：优先 UCI 静态配置（用户刚写入的意图，且不受 ubus 滞后影响）；
        # 只有 DHCP/动态接口（UCI 无 ipaddr）才回退 ubus 实时地址。
        uci_ip = ''
        uci_mask = ''
        gateway = ''
        if primary_sec:
            sv = network_cfg.get(primary_sec) or {}
            ipvals = sv.get('ipaddr')
            if isinstance(ipvals, (list, tuple)):
                ipvals = ipvals[0] if ipvals else ''
            uci_ip = str(ipvals or '').split('/')[0]
            uci_mask = str(sv.get('netmask') or '')
            gw = sv.get('gateway')
            if isinstance(gw, (list, tuple)):
                gw = gw[0] if gw else ''
            gateway = str(gw or '').strip()
        if uci_ip:
            changes['ipaddr'] = uci_ip
            if uci_mask:
                changes['netmask'] = uci_mask
        else:
            if dev_row.get('ip'):
                changes['ipaddr'] = dev_row['ip']
            if dev_row.get('mask'):
                changes['netmask'] = dev_row['mask']
        if gateway:
            changes['gateway'] = gateway

        # 协议类型：UCI proto 为准（STATIC/DHCP/ADSL）
        if primary_sec:
            proto = str((network_cfg.get(primary_sec) or {}).get('proto') or '').lower()
            proto_map = {'static': 'STATIC', 'dhcp': 'DHCP', 'dhcpv6': 'DHCP', 'pppoe': 'ADSL'}
            if proto in proto_map:
                changes['ifacetype'] = proto_map[proto]

        # 区域：UCI firewall zone 为准
        zone = _zone_label_from_uci(logical_names, network_cfg, zones_cfg)
        if zone:
            changes['ifacezone'] = zone

        if changes:
            sets = ','.join('%s=%%s' % key for key in changes)
            values = tuple(changes[key] for key in changes) + (row.get('id'),)
            try:
                writeDb('UPDATE netiface SET %s WHERE id=%%s' % sets, values)
                updated += 1
            except Exception as exc:
                logging.warning('reconcile netiface row %s failed: %s', row.get('id'), exc)
    return {'ok': True, 'updated': updated, 'rows': len(rows())}


def reconcile(reload_network=False):
    """启动校正：先以 UCI/ubus 对账表，再以表派生 UCI 补齐系统段。

    表是「用户配置接口」记录，但字段值与 UCI 的一致性由
    reconcile_table_from_uci() 保证；此处先对账再派生，避免把 stale 表值
    反向写回 UCI。
    """
    # 升级或历史空表场景：补齐默认 br-lan 界面初始值（不动已有配置）。
    try:
        from SQL import ensure_default_lan_iface
        ensure_default_lan_iface()
    except Exception as exc:
        logging.debug('ensure default br-lan skipped: %s', exc)
    # 以 UCI/ubus 真实状态校准表，保证表=UCI 镜像。
    try:
        reconcile_table_from_uci()
    except Exception as exc:
        logging.warning('reconcile_table_from_uci skipped: %s', exc)
    return sync_uci(reload_network=reload_network)


# ---------------------------------------------------------------- CLI 入口
if __name__ == '__main__':
    _action = sys.argv[1] if len(sys.argv) > 1 else 'reconcile'
    if _action == 'reconcile':
        print(reconcile(reload_network=False))
    elif _action == 'show':
        for _r in rows():
            print(section_name(_r), _r.get('ifacetype'), _r.get('ipaddr'), _r.get('ifacezone'))
    else:
        print('usage: edgewrt_network.py {reconcile|show}')
