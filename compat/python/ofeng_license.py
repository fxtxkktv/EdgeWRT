# -*- coding: utf-8 -*-
"""EdgeWRT 接入 Ofeng-License-Server 的客户端（工具特征 EDGEWRT）。

设计要点：
  - 只内置 RSA 公钥；激活时从服务端领取签名凭证，之后纯本地验签，离线可用。
  - 凭证绑定授权码、机器码、工具特征 EDGEWRT 和授权密钥，任一不符即拒绝。
  - 授权状态文件放在 overlay（EDGEWRT_DATADIR/license/license_state.json），
    sysupgrade 后仍可保留机器码和激活状态。
  - 默认连接 https://lic.conn.im，可由 UCI/环境变量改为本地授权服务器。
"""
import base64
import hashlib
import hmac
import json
import os
import platform
import ssl
import time
import urllib.error
import urllib.request

# Consistent with Ofeng-License-Server/license_public_key.json
PUBLIC_N = int('ba143a5506b1241ffef4b2751dbb769ce3d780f52c7f48b26b55c0de1efc65e7ddf3abe691c48993df073f5b28f3a379927d65c25d8dd0f33ec506389f87541d7ca52aadb9f567c3e4ac5548c9db03a17546ed1faaa2821f073443fd6c682ac0a4199022d5723416697cad96893c2056b5d318e3e88665a52fc02dd9f6ba05237698a9e7b5fe43fcddbed932068cad04ab784852307ce17eb55234cab5e402d6d3e1f30f31664598af7ffb3371135c2a403e95cdc894d7e45d4f7ac6d28eac75119703c539b239c7247c4f6d53fbd016ba8e4f1a22acbfedea0be6e2aa8edfcbe41c13614d00198cf91e5094490badd141478b036123adbdc8b57a0ee187d605', 16)
PUBLIC_E = 65537
_DIGEST_INFO = bytes.fromhex('3031300d060960864801650304020105000420')

TOOL_FEATURE = os.environ.get('EDGEWRT_LICENSE_TOOL', 'EDGEWRT').strip().upper() or 'EDGEWRT'
DEFAULT_SERVER = os.environ.get('EDGEWRT_LICENSE_SERVER') or 'https://lic.conn.im'
REQUEST_TIMEOUT = int(os.environ.get('EDGEWRT_LICENSE_TIMEOUT', '8') or 8)
VERIFY_SSL = os.environ.get('EDGEWRT_LICENSE_VERIFY_SSL', '1').lower() not in (
    '0', 'false', 'no')
REQUIRE_LICENSE = os.environ.get('EDGEWRT_LICENSE_REQUIRE', '1').lower() not in (
    '0', 'false', 'no')
try:
    GRACE_DAYS = int(os.environ.get('EDGEWRT_LICENSE_GRACE_DAYS', '30') or 0)
except (TypeError, ValueError):
    GRACE_DAYS = 30


def normalize_code(text):
    return ''.join(ch for ch in str(text or '').upper() if ch.isalnum())


def normalize_machine(text):
    value = normalize_code(text)
    if len(value) != 16:
        return str(text or '').upper()
    return '-'.join(value[i:i + 4] for i in range(0, 16, 4))


def _data_dir():
    return os.environ.get('EDGEWRT_DATADIR') or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')


def _state_path():
    directory = os.path.join(_data_dir(), 'license')
    if not os.path.isdir(directory):
        try:
            os.makedirs(directory, 0o700)
        except OSError:
            pass
    return os.path.join(directory, 'license_state.json')


def _read_state():
    path = _state_path()
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            state = json.load(fh)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(state):
    path = _state_path()
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except OSError:
        pass


def _machine_identity_parts():
    parts = []
    for path in ('/etc/machine-id', '/proc/sys/kernel/hostname'):
        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as fh:
                value = fh.read().strip()
            if value:
                parts.append('%s:%s' % (os.path.basename(path), value))
        except OSError:
            pass
    macs = []
    try:
        for name in sorted(os.listdir('/sys/class/net')):
            if name == 'lo':
                continue
            try:
                with open('/sys/class/net/%s/address' % name, 'r',
                          encoding='ascii') as fh:
                    mac = fh.read().strip().lower()
                if mac and mac != '00:00:00:00:00:00':
                    macs.append(mac)
            except OSError:
                pass
    except OSError:
        pass
    if macs:
        parts.append('mac:%s' % ','.join(sorted(set(macs))))
    parts.append('host:%s' % platform.node())
    parts.append('arch:%s' % platform.machine())
    return parts


def machine_code():
    """返回稳定的 16 位机器码，格式 XXXX-XXXX-XXXX-XXXX。"""
    state = _read_state()
    if state.get('machine_code'):
        return normalize_machine(state['machine_code'])
    raw = '|'.join(_machine_identity_parts())
    digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16].upper()
    code = '-'.join(digest[i:i + 4] for i in range(0, 16, 4))
    state['machine_code'] = code
    state.setdefault('first_seen', time.strftime('%Y-%m-%dT%H:%M:%S'))
    _write_state(state)
    return code


def _b64decode(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def verify_token(token, machine, tool=TOOL_FEATURE, code='', license_key=''):
    """纯标准库验签：RSASSA-PKCS1-v1_5 + SHA-256。"""
    if not token or not isinstance(token, str):
        return None, 'malformed'
    parts = token.split('.')
    if len(parts) != 2:
        return None, 'malformed'
    payload_b64, sig_b64 = parts
    try:
        claims = json.loads(_b64decode(payload_b64).decode('utf-8'))
        signature = _b64decode(sig_b64)
    except Exception:
        return None, 'malformed'
    if not isinstance(claims, dict) or claims.get('v') != 1:
        return None, 'malformed'

    size = (PUBLIC_N.bit_length() + 7) // 8
    if len(signature) != size:
        return None, 'bad_signature'
    value = int.from_bytes(signature, 'big')
    if value >= PUBLIC_N:
        return None, 'bad_signature'
    try:
        encoded = pow(value, PUBLIC_E, PUBLIC_N).to_bytes(size, 'big')
    except OverflowError:
        return None, 'bad_signature'

    digest = hashlib.sha256(payload_b64.encode('ascii')).digest()
    padding_len = size - len(digest) - len(_DIGEST_INFO) - 3
    if padding_len < 8:
        return None, 'bad_signature'
    expected = (b'\x00\x01' + b'\xff' * padding_len + b'\x00'
                + _DIGEST_INFO + digest)
    if not hmac.compare_digest(encoded, expected):
        return None, 'bad_signature'

    if normalize_machine(claims.get('m')) != normalize_machine(machine):
        return None, 'machine'
    claim_tool = str(claims.get('t') or '').upper()
    want_tool = str(tool or '').upper()
    if claim_tool != want_tool:
        return None, 'tool'
    if code and normalize_code(claims.get('c')) != normalize_code(code):
        return None, 'code'
    if 'k' in claims and normalize_code(claims.get('k')) != normalize_code(license_key):
        return None, 'key'
    expiry = claims.get('e')
    if expiry is not None:
        try:
            if time.time() > float(expiry):
                return None, 'expired'
        except (TypeError, ValueError):
            return None, 'malformed'
    return claims, 'ok'


def _expiry_text(expiry):
    try:
        value = float(expiry or 0)
    except (TypeError, ValueError):
        value = 0
    if value <= 0 or value in (4102444799, 4102444800):
        return '2099-12-31 23:59:59'
    return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(value))


def _post(path, payload, server_url=None):
    url = (server_url or DEFAULT_SERVER).rstrip('/') + path
    body = json.dumps(payload).encode('utf-8')
    context = None if VERIFY_SSL else ssl._create_unverified_context()
    # lic.conn.im is fronted by Cloudflare, which will reject the default UA of Python-urllib (Error 1010).
    # A standard browser request header is required to pass through the WAF.
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                       'AppleWebKit/537.36 (KHTML, like Gecko) '
                       'Chrome/120.0.0.0 Safari/537.36'),
        'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
    }
    request = urllib.request.Request(url, data=body, method='POST', headers=headers)
    try:
        with urllib.request.urlopen(
                request, timeout=REQUEST_TIMEOUT, context=context) as response:
            raw = response.read().decode('utf-8', errors='replace')
        data = json.loads(raw) if raw else {}
        return bool(data.get('ok')), data
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode('utf-8', errors='replace')
            data = json.loads(raw) if raw else {}
        except Exception:
            data = {}
        if not data:
            if exc.code in (403, 406, 429):
                data = {'status': 'access_denied',
                        'message': '授权服务器拒绝了本次请求（HTTP %s），请稍后重试' % exc.code}
            else:
                data = {'message': '服务端返回 HTTP %s' % exc.code}
        return False, data
    except Exception:
        return False, {'status': 'connection_error',
                       'message': '连接授权服务器失败，请检查网络或稍后重试'}


def activate(code, server_url=None):
    """向 Ofeng-License-Server 激活授权码，并保存已签名凭证。"""
    code = normalize_code(code)
    if not code:
        return False, '授权码不能为空'
    machine = machine_code()
    server = server_url or DEFAULT_SERVER
    ok, data = _post('/api/license/activate', {
        'code': code,
        'machine_code': machine,
        'tool': TOOL_FEATURE,
    }, server)
    if not ok:
        return False, str(data.get('message') or '激活失败')

    token = str(data.get('token') or '')
    key = str(data.get('license_key') or '')
    claims, reason = verify_token(token, machine, TOOL_FEATURE, code, key)
    if reason != 'ok':
        messages = {
            'expired': '服务端返回的凭证已过期，请联系服务商',
            'tool': '服务端返回的凭证工具特征不是 EDGEWRT',
        }
        return False, messages.get(reason, '服务端未返回有效授权凭证')

    state = _read_state()
    now = time.strftime('%Y-%m-%dT%H:%M:%S')
    state.update({
        'activated': True,
        'code': code,
        'machine_code': machine,
        'license_key': key,
        'token': token,
        'expires_at': _expiry_text(claims.get('e')),
        'activated_at': now,
        'last_check': now,
        'server': server,
        'tool': TOOL_FEATURE,
    })
    _write_state(state)
    return True, str(data.get('message') or '激活成功，已绑定本机')


def verify_online(server_url=None):
    """联网复核授权状态；仅用于手动排查，日常访问不联网。"""
    state = _read_state()
    code = normalize_code(state.get('code', ''))
    if not code:
        return False, {'message': '本机尚未激活'}
    machine = machine_code()
    server = server_url or state.get('server') or DEFAULT_SERVER
    ok, data = _post('/api/license/verify', {
        'code': code,
        'machine_code': machine,
        'tool': TOOL_FEATURE,
    }, server)
    if not ok:
        if data.get('status') in ('invalid', 'revoked', 'not_found'):
            state['activated'] = False
            state.pop('token', None)
            _write_state(state)
        return False, data

    token = str(data.get('token') or '')
    key = str(data.get('license_key') or state.get('license_key') or '')
    claims, reason = verify_token(token, machine, TOOL_FEATURE, code, key)
    if reason != 'ok':
        return False, {'status': reason, 'message': '服务端返回凭证无效'}
    state.update({
        'activated': True,
        'code': code,
        'machine_code': machine,
        'license_key': key,
        'token': token,
        'expires_at': _expiry_text(claims.get('e')),
        'last_check': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'server': server,
        'tool': TOOL_FEATURE,
    })
    _write_state(state)
    return True, data


def _days_since(stamp):
    try:
        parsed = time.mktime(time.strptime(stamp, '%Y-%m-%dT%H:%M:%S'))
        return max(0, int((time.time() - parsed) / 86400))
    except (TypeError, ValueError):
        return 0


def check_access():
    """返回本机授权状态。日常访问只做本地验签，不连接服务器。"""
    state = _read_state()
    current = machine_code()
    code = normalize_code(state.get('code', ''))
    key = state.get('license_key', '')
    base = {
        'machine_code': current,
        'code': code,
        'license_key': key,
        'expires_at': state.get('expires_at', ''),
        'activated_at': state.get('activated_at', ''),
        'last_check': state.get('last_check', ''),
    }

    if not REQUIRE_LICENSE:
        return dict(base, allowed=True, mode='disabled',
                    message='授权校验已关闭')

    token = state.get('token', '')
    claims, reason = verify_token(token, current, TOOL_FEATURE, code, key)
    if reason == 'ok':
        return dict(base, allowed=True, mode='active',
                    expires_at=_expiry_text(claims.get('e')),
                    message='已激活')
    if reason == 'expired':
        return dict(base, allowed=False, mode='expired',
                    message='授权已过期，需重新激活')

    # A configurable trial period is provided when not activated; once there is a credential but signature verification fails, no further trial period will be provided.
    if not token and GRACE_DAYS > 0:
        first = state.get('first_seen') or time.strftime('%Y-%m-%dT%H:%M:%S')
        used = _days_since(first)
        if used <= GRACE_DAYS:
            if not state.get('first_seen'):
                state['first_seen'] = first
                _write_state(state)
            return dict(base, allowed=True, mode='trial',
                        expires_at='剩余 %d 天' % (GRACE_DAYS - used),
                        message='试用中，请输入授权码完成激活')

    if not code:
        return dict(base, allowed=False, mode='inactive',
                    message='未激活，请输入授权码')
    return dict(base, allowed=False, mode='invalid',
                message='授权码无效，需重新激活')


def status_text(status):
    """把授权状态渲染成授权页面可直接显示的多行文本。"""
    mode = status.get('mode')
    lines = ['当前状态：%s' % status.get('message', '未知'),
             '机器码：%s' % status.get('machine_code', '')]
    if mode in ('active', 'trial') and status.get('expires_at'):
        lines.insert(1, '有效期：%s' % status.get('expires_at'))
    if status.get('code'):
        lines.insert(1, '授权码：%s' % status.get('code'))
    if mode == 'active' and status.get('activated_at'):
        lines.append('激活时间：%s' % status.get('activated_at'))
    if mode == 'invalid':
        lines.append('提示：激活需要联网一次；激活成功后可离线使用。')
    return '\n'.join(lines)


def reset():
    """清除本机授权状态（仅运维使用）。"""
    path = _state_path()
    try:
        os.remove(path)
    except OSError:
        pass
