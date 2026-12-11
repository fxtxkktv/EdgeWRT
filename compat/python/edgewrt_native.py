# -*- coding: utf-8 -*-
"""EdgeWRT 唯一 OpenWrt 原生适配层（已合并原 openwrt_native.py）。

业务代码通过本模块调用 OpenWrt 原生能力（uci / ubus / netifd / nftables），
替代对发行版特定路径和命令的直接依赖。

部署位置：/usr/share/edgewrt/libs/edgewrt_native.py
由 compat/patches/apply.py 在构建时复制。
"""
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys

APPDIR = os.environ.get('EDGEWRT_APPDIR', '/usr/share/edgewrt')
DATADIR = os.environ.get('EDGEWRT_DATADIR', '/overlay/edgewrt')
NATIVE = os.environ.get('EDGEWRT_NATIVE', '0') == '1'

def _first_existing(*candidates):
    for path in candidates:
        if os.path.exists(path):
            return path
    return candidates[0]


# The busybox link locations differ across OpenWrt versions: on 24.10, ubus is located at /bin/ubus.
# Retain PATH fallback (direct command name) to avoid hard-coding failures on non-standard images.
_UCI_BIN = os.environ.get('EDGEWRT_UCI_BIN') or _first_existing('/sbin/uci', '/usr/bin/uci', 'uci')
_UBUS_BIN = _first_existing('/bin/ubus', '/usr/bin/ubus', '/sbin/ubus', 'ubus')
_NFT_BIN = _first_existing('/usr/sbin/nft', '/sbin/nft', 'nft')


def _run(argv, timeout=10):
    """安全执行原生命令，返回 (rc, stdout, stderr)。"""
    try:
        p = subprocess.run(
            argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, close_fds=True
        )
        return p.returncode, p.stdout.decode('utf-8', 'replace').strip(), \
            p.stderr.decode('utf-8', 'replace').strip()
    except Exception as exc:                       # pragma: no cover
        logging.debug('native cmd failed: %s', exc)
        return 1, '', str(exc)


def uci_get(option, section='server', config='edgewrt', default=None):
    """读取 uci 配置值。"""
    rc, out, _ = _run([_UCI_BIN, '-q', 'get', '%s.%s.%s' % (config, section, option)])
    return out if rc == 0 and out else default


def uci_set(option, value, section='server', config='edgewrt'):
    """写入 uci 配置值（立即 commit）。"""
    rc, _, err = _run([_UCI_BIN, 'set', '%s.%s.%s=%s' % (config, section, option, value)])
    if rc == 0:
        _run([_UCI_BIN, 'commit', config])
    return rc == 0, err


def ubus_call(obj, method, data=None):
    """调用 ubus 方法，data 为 dict。"""
    payload = json.dumps(data or {})
    rc, out, err = _run([_UBUS_BIN, 'call', obj, method, payload])
    if rc != 0:
        return None, err
    try:
        return json.loads(out), None
    except ValueError:
        return out, None


def interfaces():
    """通过 ubus network.interface dump 获取接口信息。

    替代对 netifaces / /proc/net/dev 的轮询。返回接口名到地址的映射。
    """
    data, err = ubus_call('network.interface', 'dump', {})
    if data is None:
        return {}
    result = {}
    for item in data.get('interface', []):
        name = item.get('interface')
        if not name:
            continue
        addrs = []
        for ip in item.get('ipaddr', []):
            addrs.append(ip.get('address'))
        for ip in item.get('ip6addr', []):
            addrs.append(ip.get('address'))
        result[name] = {
            'addresses': addrs,
            'up': item.get('up', False),
            'device': item.get('device'),
            'proto': item.get('proto'),
        }
    return result


def system_info():
    """获取系统信息，优先 ubus system，回退 /proc。"""
    data, _ = ubus_call('system', 'board', {})
    info = {}
    if isinstance(data, dict):
        info['model'] = data.get('model', '')
        info['board_name'] = data.get('board_name', '')
    try:
        with open('/proc/uptime', 'r') as fh:
            info['uptime'] = float(fh.read().split()[0])
    except Exception:
        info['uptime'] = 0
    return info


def notify(event, **kwargs):
    """通过 ubus 广播事件，供 hotplug / 其他组件订阅。"""
    payload = {'event': event}
    payload.update(kwargs)
    return ubus_call('edgewrt', 'notify', payload)


def nft_apply(table, rules):
    """把 EdgeWRT 生成的规则放入独立 nft table，避免与官方 firewall4 冲突。

    rules 为 nftables 规则字符串列表。会先删除同名 table 再重建，保证幂等。
    """
    if not NATIVE:
        return False, 'native mode disabled'
    rc, _, err = _run([_NFT_BIN, 'delete', 'table', 'inet', table])
    script = 'table inet %s {\n%s\n}\n' % (table, '\n'.join('  ' + r for r in rules))
    tmp = '/tmp/edgewrt-nft-%s.nft' % table
    try:
        with open(tmp, 'w') as fh:
            fh.write(script)
        rc2, _, err2 = _run([_NFT_BIN, '-f', tmp])
        return rc2 == 0, err2
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def firewall_reload():
    """重载防火墙：fw3/fw4 已移除，改为重下自研 nft 基础策略。"""
    try:
        import nft_firewall
        result = nft_firewall.apply_policy_rules({})
        return bool(result.get('ok')), result.get('error', '')
    except Exception as exc:
        return False, str(exc)


def is_native():
    return NATIVE


# --------------------------- 统一 UCI 解析 ---------------------------
def uci_parse_value(raw):
    """解析 `uci show` 的值：单值返回字符串，多值返回列表。

    edgewrt_network.py 与 netiface_store.py 原先各有一份实现，现统一在此。
    """
    raw = (raw or '').strip()
    if not raw:
        return ''
    tokens = re.findall(r"'([^']*)'|\"([^\"]*)\"|([^\s]+)", raw)
    values = [(a or b or c) for a, b, c in tokens]
    if not values:
        return ''
    return values[0] if len(values) == 1 else values


def native_uci_show(config, type_key='.type'):
    """解析 `uci show <config>` 为 {section: {option: value}}。

    type_key 兼容两个调用方历史使用的段类型键（'.type' / '_type'）。
    """
    rc, out, _ = _run([_UCI_BIN, '-q', 'show', config])
    result = {}
    if rc != 0 or not out:
        return result
    for line in out.splitlines():
        if '=' not in line:
            continue
        key, value = line.split('=', 1)
        parts = key.split('.')
        if len(parts) == 2:
            result.setdefault(parts[1], {'section': parts[1]})[type_key] = uci_parse_value(value)
        elif len(parts) >= 3:
            sec, opt = parts[1], '.'.join(parts[2:])
            result.setdefault(sec, {'section': sec})
            val = uci_parse_value(value)
            if opt in result[sec] and isinstance(result[sec][opt], list):
                result[sec][opt].append(val)
            else:
                result[sec][opt] = val
    return result


# --------------------------- 防火墙统一恢复 ---------------------------
def _firewall_db_path():
    candidates = []
    if os.environ.get('EDGEWRT_DATADIR'):
        candidates.append(os.path.join(os.environ['EDGEWRT_DATADIR'], 'edgewrt.db'))
    candidates.extend([os.path.join(DATADIR, 'edgewrt.db'),
                       os.path.join(APPDIR, 'data', 'edgewrt.db'),
                       '/usr/share/edgewrt/data/edgewrt.db'])
    for path in candidates:
        if os.path.isfile(path):
            return path
    return candidates[-1]


def firewall_restore_all():
    """一次性恢复全部 EdgeWRT 防火墙运行时规则。

    顺序：基础策略 -> 用户 UTM/NAT/端口映射 -> 限速。幂等，供
    edgewrt-service firewall start/reload/restart 调用；原
    firewall_restore.sh 与 ratelimit_restore.sh 的分块处理已合并到这里。
    """
    steps = {}
    try:
        import nft_firewall as f
        r = f.apply_policy_rules({})
        steps['policy'] = {'ok': bool(r.get('ok')), 'error': r.get('error', '')}
    except Exception as exc:
        steps['policy'] = {'ok': False, 'error': str(exc)}
    try:
        import nft_firewall as f
        con = sqlite3.connect(_firewall_db_path())
        con.row_factory = sqlite3.Row
        utm = [dict(x) for x in con.execute(
            "select id,rulename,pronum,actzone,netproto,srcaddr,sport,dstaddr,dport,runaction from ruleconfutm where status=1 order by pronum")]
        nat = [dict(x) for x in con.execute(
            "select id,rulename,pronum,srcaddr,dstaddr,runaction,runobject from ruleconfnat where status=1 order by pronum")]
        maps = [dict(x) for x in con.execute(
            "select id,rulename,pronum,wantype,wanaddr,wanport,intaddr,intport,proto from ruleconfmap where status=1 order by pronum")]
        objs = {str(x[0]): x[1] for x in con.execute(
            "select id,objtext from netobjgroup where status=1")}
        con.close()
        r = f.apply_filter_rules(utm, nat, maps, objs)
        steps['filter'] = {'ok': bool(r.get('ok')), 'error': r.get('error', '')}
    except Exception as exc:
        steps['filter'] = {'ok': False, 'error': str(exc)}
    try:
        if APPDIR not in sys.path:
            sys.path.insert(0, APPDIR)
        tools = os.path.join(APPDIR, 'tools')
        if tools not in sys.path:
            sys.path.insert(0, tools)
        from Network import apply_rate_limits
        r = apply_rate_limits()
        steps['ratelimit'] = {'ok': bool(r.get('ok')), 'error': r.get('error', '')}
    except Exception as exc:
        steps['ratelimit'] = {'ok': False, 'error': str(exc)}
    ok = all(v.get('ok') for v in steps.values())
    print('firewall restore:', 'OK' if ok else steps)
    return {'ok': ok, 'steps': steps}


def firewall_clear_all():
    """清空 EdgeWRT 自己生成的 nft 规则链，不触碰其他表。"""
    steps = {}
    try:
        import nft_firewall as f
        for key, fn in (('rate', 'clear_rate_rules'), ('policy', 'clear_policy_rules')):
            try:
                r = getattr(f, fn)()
                steps[key] = {'ok': bool(r.get('ok')) if isinstance(r, dict) else True}
            except Exception as exc:
                steps[key] = {'ok': False, 'error': str(exc)}
    except Exception as exc:
        return {'ok': False, 'error': str(exc)}
    return {'ok': all(v.get('ok') for v in steps.values()), 'steps': steps}

# --------------------------- 原 openwrt_native.py ---------------------------
def is_openwrt():
    return os.path.exists('/etc/openwrt_release')


def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def uci_show(config):
    """返回 {section: {option: value}}，保留匿名段名如 @rule[0]。"""
    rc, out, err = _run([_UCI_BIN, 'show', config])
    result = {}
    if rc != 0:
        return result
    for line in out.splitlines():
        if '=' not in line:
            continue
        key, value = line.split('=', 1)
        parts = key.split('.')
        if len(parts) < 3:
            continue
        result.setdefault(parts[1], {})[parts[2]] = _unquote(value)
    return result


def uci_snapshot(config):
    """导出当前配置，用于失败回滚。"""
    rc, out, _ = _run([_UCI_BIN, 'export', config])
    return out if rc == 0 else None


def uci_restore(config, snapshot):
    """把 uci export 的内容写回 /etc/config/<config>。"""
    if snapshot is None:
        return False
    target = '/etc/config/%s' % config
    if not os.path.isdir(os.path.dirname(target)):
        return False
    tmp = target + '.edgewrt-restore'
    try:
        with open(tmp, 'w') as fh:
            fh.write(snapshot)
        os.replace(tmp, target)
        _run([_UCI_BIN, 'commit', config])
        return True
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False


def uci_set_value(config, section, option, value):
    rc, _, err = _run([_UCI_BIN, 'set',
                       '%s.%s.%s=%s' % (config, section, option, value)])
    return rc == 0, err


def uci_add_section(config, section_type, name=None):
    """添加匿名段，返回 (ok, 段名)。

    BusyBox UCI 的 add 语法是 `uci add <config> <section-type>`，
    必须拆成两个参数；旧实现把它拼成 `ocserv.ocservusers` 单参数，
    任何调用都会直接打印 usage 并返回失败。
    """
    rc, out, err = _run([_UCI_BIN, 'add', config, section_type])
    if rc != 0:
        return False, err or out or 'uci add failed'
    section = (out or '').strip()
    if name:
        rc, _, err = _run([_UCI_BIN, 'rename',
                           '%s.%s=%s' % (config, section, name)])
        if rc != 0:
            return False, err or 'uci rename failed'
        section = name
    return True, section


def uci_delete(config, section, option=None):
    target = '%s.%s' % (config, section)
    if option:
        target += '.%s' % option
    rc, _, err = _run([_UCI_BIN, 'delete', target])
    return rc == 0, err


def uci_commit(config):
    rc, _, err = _run([_UCI_BIN, 'commit', config])
    return rc == 0, err


def apply_changes(changes, reload_services=None):
    """事务式应用配置。

    changes 格式：
        {'network': [('set', 'lan', 'ipaddr', '192.168.1.1'), ...], ...}
    任一步失败时回滚所有已修改的 config，并重载相关服务。
    """
    snapshots = {}
    try:
        for config, operations in changes.items():
            snapshots[config] = uci_snapshot(config)
            for op in operations:
                kind = op[0]
                if kind == 'set':
                    ok, err = uci_set_value(config, op[1], op[2], op[3])
                elif kind == 'add':
                    ok, err = uci_add_section(config, op[1],
                                              op[2] if len(op) > 2 else None)
                elif kind == 'delete':
                    ok, err = uci_delete(config, op[1],
                                         op[2] if len(op) > 2 else None)
                else:
                    raise ValueError('unknown uci operation: %s' % kind)
                if not ok:
                    raise RuntimeError(err or 'uci %s failed' % kind)
            ok, err = uci_commit(config)
            if not ok:
                raise RuntimeError(err or 'uci commit failed')
        for service in reload_services or []:
            service_action(service, 'reload')
        return True, None
    except Exception as exc:
        for config, snapshot in snapshots.items():
            uci_restore(config, snapshot)
        for service in reload_services or []:
            service_action(service, 'reload')
        return False, str(exc)


# EdgeWRT 自管服务统一由 edgewrt-service 控制，绝不再走 /etc/init.d。
# 原因：这些服务的 init.d 脚本是 USE_PROCD，rc.common 会覆盖其自定义
# running/status 并强制查 procd/ubus；而实例并非 procd 启动，查询会挂起，
# 在 gevent 下拖垮整个 Web。原生服务（network/cron 等）仍用 init.d。
_EDGEWRT_MANAGED_SERVICES = frozenset((
    'edgewrt', 'dnsmasq', 'sing-box', 'suricata', 'flowaccel',
    'appfilter', 'eafd', 'ddns-go', 'ocserv', 'networks', 'vpnconn',
    'firewall',
))


def _controller_bin():
    for path in ('/usr/sbin/edgewrt-service', '/usr/share/edgewrt/sbin/edgewrt-service'):
        if os.path.exists(path):
            return path
    return None


def is_managed_service(name):
    return name in _EDGEWRT_MANAGED_SERVICES


def service_action(name, action='reload'):
    """统一服务控制：自管服务走 edgewrt-service，原生服务走 init.d。

    controller 已兼容 start/stop/restart/status/reload/enable/disable；
    enable/disable 在 controller 内幂等落 UCI 开关，不再写 rc.d 链接。
    """
    ctl = _controller_bin()
    if name in _EDGEWRT_MANAGED_SERVICES and ctl:
        rc, out, err = _run([ctl, name, action])
        return rc == 0, err or out
    script = '/etc/init.d/%s' % name
    if os.path.exists(script):
        rc, _, err = _run([script, action])
        return rc == 0, err
    return False, 'service not found: %s' % name


def uci_ensure_section(config, section, section_type):
    """确保命名 UCI 段存在且类型正确。"""
    if section in (uci_show(config) or {}):
        return True, None
    rc, _, err = _run([_UCI_BIN, 'set', '%s.%s=%s' % (config, section, section_type)])
    return rc == 0, err


def _network_name_for_device(device):
    """把 Web 表单里的设备名映射为 UCI network 段名。"""
    if not device:
        return 'lan'
    for name, opts in (uci_show('network') or {}).items():
        if opts.get('device') == device or opts.get('ifname') == device:
            return name
    return device if device in ('lan', 'wan') else 'lan'


def apply_singbox_native(conffile=None, workdir=None, enabled=True):
    """仅同步 sing-box 的 enabled 启停开关到 UCI。

    配置文件固定为 plugins/sing-box/config.json，由 edgewrt-service 直接加载，
    不再把 conffile/workdir 写入 UCI（保留参数仅为兼容旧调用签名）。
    """
    ok, err = uci_ensure_section('sing-box', 'main', 'sing-box')
    if not ok:
        return False, err
    changes = {'sing-box': [
        ('set', 'main', 'enabled', '1' if enabled else '0'),
    ]}
    return apply_changes(changes)


def service_is_running(name, proc_names=None, ports=None):
    """判断服务是否真的在运行。

    EdgeWRT 自管服务（suricata/sing-box/dnsmasq/...）由 edgewrt-service 启动，
    状态只问 controller（rc=0 即运行），绝不调用 /etc/init.d/X status：
    那会经 rc.common 的 USE_PROCD 分支卡在 procd/ubus 查询，进而拖垮 gevent Web。
    原生服务仍走 init.d status。最后统一用进程名/监听端口兜底。
    返回 True/False。
    """
    ctl = _controller_bin()
    if name in _EDGEWRT_MANAGED_SERVICES and ctl:
        rc, out, _ = _run([ctl, name, 'status'])
        # controller: svc_status 运行 rc=0，停止 rc=3，未知服务 rc=1。
        if rc == 0:
            return True
        if rc == 1:  # controller 不认识该服务，退回下面的进程/端口探测
            pass
        else:
            return False
    else:
        script = '/etc/init.d/%s' % name
        if os.path.exists(script):
            rc, out, _ = _run([script, 'status'])
            text = (out or '').strip().lower()
            if (rc == 0 and 'no instances' not in text
                    and text not in ('', 'inactive', 'stopped', 'not running')):
                return True
            if rc == 0 and 'running' in text:
                return True
    # 进程名/监听端口兜底（controller 未识别服务时尤其重要）。
    for proc in (proc_names or []):
        rc, out, _ = _run(['pgrep', '-f', proc])
        if rc == 0 and (out or '').strip():
            return True
        rc, out, _ = _run(['ps'])
        if proc in (out or ''):
            return True
    for port in (ports or []):
        rc, out, _ = _run(['netstat', '-lntup'])
        if (':%s ' % port) in (out or '') or (':%s\t' % port) in (out or ''):
            return True
        rc, out, _ = _run(['ss', '-lntup'])
        if (':%s ' % port) in (out or '') or (':%s\t' % port) in (out or ''):
            return True
    return False


def network_dump():
    return ubus_call('network.interface', 'dump', {})


def device_dump():
    return ubus_call('network.device', 'status', {})


def firewall_dump():
    return ubus_call('firewall', 'ruleset', {})


def dhcp_config():
    return uci_show('dhcp')


def firewall_config():
    return uci_show('firewall')


def system_board():
    return ubus_call('system', 'board', {})


def firmware_version():
    """Return the local firmware version string for the system info page.

    Reads DISTRIB_DESCRIPTION from /etc/openwrt_release first, then falls
    back to ubus system board release.description / release.version, and
    finally to DISTRIB_RELEASE. The "OpenWrt" brand token is replaced with
    "EdgeWRT" so the page shows a consistent brand name.
    """
    value = ''
    try:
        with open('/etc/openwrt_release', 'r') as fp:
            for line in fp:
                line = line.strip()
                if line.startswith('DISTRIB_DESCRIPTION='):
                    value = _unquote(line.split('=', 1)[1])
                    break
    except Exception:
        value = ''
    if not value:
        try:
            board = system_board() or {}
            rel = board.get('release', {}) or {}
            value = rel.get('description') or rel.get('version') or ''
        except Exception:
            value = ''
    if not value:
        try:
            with open('/etc/openwrt_release', 'r') as fp:
                for line in fp:
                    line = line.strip()
                    if line.startswith('DISTRIB_RELEASE='):
                        value = _unquote(line.split('=', 1)[1])
                        break
        except Exception:
            value = ''
    value = str(value).replace('OpenWrt', 'EdgeWRT').strip()
    return value or 'Unknown'


def brand_name(default='EdgeWRT'):
    """品牌名优先 UCI，其次环境变量，最后回退 EdgeWRT。"""
    return (uci_get('site_name', 'server', 'edgewrt', default=None)
            or os.environ.get('EDGEWRT_SITE_NAME')
            or default)
