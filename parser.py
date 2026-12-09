"""Subscription parsing. Invalid records remain visible; no global parser state."""
import base64
import binascii
import copy
import hashlib
import ipaddress
import json
import re
import time
import urllib.request
import uuid
from urllib.parse import parse_qs, quote, unquote, urlsplit

CORE_VERSION = '1.12.12'
SUPPORTED = {'vless', 'vmess', 'trojan', 'shadowsocks', 'hysteria2', 'tuic', 'wireguard', 'anytls', 'hysteria', 'socks', 'http', 'ssh'}
IGNORED = {'direct', 'block', 'dns', 'selector', 'urltest', 'freedom', 'blackhole', 'loopback'}
SS_METHODS = {'none', 'aes-128-gcm', 'aes-192-gcm', 'aes-256-gcm', 'chacha20-ietf-poly1305',
              'xchacha20-ietf-poly1305', '2022-blake3-aes-128-gcm', '2022-blake3-aes-256-gcm',
              '2022-blake3-chacha20-poly1305', 'aes-128-ctr', 'aes-192-ctr', 'aes-256-ctr',
              'aes-128-cfb', 'aes-192-cfb', 'aes-256-cfb', 'rc4-md5', 'chacha20-ietf', 'xchacha20'}
MAX_BODY = 12 * 1024 * 1024


def b64(value):
    value = ''.join(str(value).split()).rstrip('=')
    try:
        return base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True).decode('utf-8-sig')
    except (ValueError, UnicodeError, binascii.Error):
        raise ValueError('Некорректный Base64') from None


def as_list(value):
    if not value:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [x.strip() for x in str(value).split(',') if x.strip()]


def truth(value):
    return str(value).lower() in ('1', 'true', 'yes', 'on')


def legacy_fingerprint(s):
    if s.get('id'):
        return s['id']
    out = dict(s.get('out') or {})
    out.pop('tag', None)
    if out.get('type') in ('vless', 'vmess'):
        out.setdefault('packet_encoding', 'xudp')
    return hashlib.sha256(json.dumps(out, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def fingerprint(s):
    if s.get('id'):
        return s['id']
    try:
        return legacy_fingerprint({'out': normalize_outbound(s['out'])})
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError):
        return legacy_fingerprint(s)


def invalid(name, protocol, reason, raw=''):
    digest = hashlib.sha256(str(raw or (name, protocol, reason)).encode()).hexdigest()
    return {'name': name or 'Неизвестный ключ', 'out': {'type': protocol or 'unknown'},
            'error': str(reason), 'id': 'invalid:' + digest}


def protocol_name(text):
    return str(text).split('://', 1)[0].lower() if '://' in str(text) else 'unknown'


def clean_name(text, fallback):
    text = str(text or '').replace('\x00', '').strip()
    return text[:200] or fallback


UTLS_NAMES = {'chrome', 'firefox', 'edge', 'safari', '360', 'qq', 'ios',
              'android', 'random', 'randomized'}


def normalize_utls(value):
    """Map known aliases to the enum in sing-box v1.12.12, not an arbitrary Chrome fallback."""
    fp = str(value or 'chrome').strip().lower().replace('-', '_')
    if fp in UTLS_NAMES:
        return fp
    fp = fp.removeprefix('hello').lstrip('_')
    if fp in ('randomizedalpn', 'randomizednoalpn', 'randomized_alpn', 'randomized_noalpn'):
        return 'randomized'
    for family in UTLS_NAMES - {'random', 'randomized'}:
        if fp == family or re.fullmatch(re.escape(family) + r'_(?:auto|\d+(?:_[a-z0-9]+)*)', fp):
            return family
    if fp in ('chrome_psk', 'chrome_psk_shuffle', 'chrome_padding_psk_shuffle', 'chrome_pq', 'chrome_pq_psk', 'android_11_okhttp'):
        return 'android' if fp.startswith('android') else 'chrome'
    raise ValueError('uTLS: неизвестный fingerprint; выберите chrome, firefox, edge, safari, ios, android или random')


def normalize_outbound(raw):
    """Same normalization for imported and already persisted server objects."""
    if raw.get('type') == 'openvpn':
        from openvpn_backend import normalize
        return normalize(raw['profile'])
    if raw.get('type') == 'xhttp':
        from xray_backend import normalize
        return normalize(raw)
    out = normalize_native(copy.deepcopy(raw))
    out.pop('tag', None)
    kind = out.get('type')
    for key in ('remarks', 'ps', 'id'):
        out.pop(key, None)
    if kind != 'wireguard':
        out.pop('name', None)
    if kind not in SUPPORTED:
        raise ValueError('Протокол не поддерживается клиентом с ядром 1.12.12')
    if out.get('detour'):
        raise ValueError('Цепочка прокси detour не поддерживается при импорте одного сервера')
    if kind == 'wireguard':
        if not out.get('private_key') or not out.get('address') or not out.get('peers'):
            raise ValueError('WireGuard: нужны PrivateKey, Address и Peer')
        out['private_key'] = validate_key(out['private_key'], 32, 'WireGuard PrivateKey')
        out['address'] = prefixes(out['address'])
        for p in out['peers']:
            if not p.get('public_key') or not p.get('allowed_ips'):
                raise ValueError('WireGuard: нужны PublicKey и AllowedIPs')
            p['public_key'] = validate_key(p['public_key'], 32, 'WireGuard PublicKey')
            if p.get('pre_shared_key'):
                p['pre_shared_key'] = validate_key(p['pre_shared_key'], 32, 'WireGuard PresharedKey')
            p['allowed_ips'] = [str(ipaddress.ip_network(x, strict=False)) for x in as_list(p['allowed_ips'])]
            if p.get('address'):
                p['address'] = str(p['address']).strip('[]')
                p['port'] = port(p.get('port'))
            if 'persistent_keepalive_interval' in p:
                p['persistent_keepalive_interval'] = int(p['persistent_keepalive_interval'])
            if 'reserved' in p:
                v = p['reserved']
                if not isinstance(v, list) or len(v) != 3 or any(type(x) is not int or not 0 <= x <= 255 for x in v):
                    raise ValueError('WireGuard reserved: нужны три байта')
        return out
    if not out.get('server') or any(c.isspace() for c in str(out['server'])):
        raise ValueError('Не указан или неверен адрес сервера')
    out['server'] = str(out['server']).strip('[]')
    if kind in ('hysteria2', 'hysteria') and out.get('server_ports'):
        out['server_ports'] = port_ranges(out['server_ports'])
        out.pop('server_port', None)
    else:
        out['server_port'] = port(out.get('server_port'))
    if kind in ('vless', 'vmess', 'tuic'):
        try:
            out['uuid'] = str(uuid.UUID(str(out.get('uuid', ''))))
        except (ValueError, AttributeError):
            raise ValueError('Некорректный UUID') from None
    if kind in ('trojan', 'shadowsocks', 'hysteria2', 'tuic', 'anytls') and not out.get('password') and not (kind == 'shadowsocks' and out.get('method') == 'none'):
        raise ValueError('Не указан пароль')
    if kind == 'shadowsocks':
        if out.get('plugin') or out.get('plugin_opts'):
            raise ValueError('Плагины Shadowsocks не поддерживаются клиентом')
        out['method'] = str(out.get('method') or '').lower()
        if out['method'] not in SS_METHODS:
            raise ValueError('Неподдерживаемый метод Shadowsocks')
        if out['method'].startswith('2022-'):
            length = 16 if 'aes-128' in out['method'] else 32
            out['password'] = ':'.join(validate_key(key, length, 'Shadowsocks 2022') for key in out['password'].split(':'))
    if kind in ('vmess', 'vless'):
        encoding(out, out)
    if kind == 'vmess':
        out['alter_id'] = int(out.get('alter_id') or 0)
        out['security'] = str(out.get('security') or 'auto').lower()
        if out['security'] not in ('auto', 'none', 'zero', 'aes-128-gcm', 'chacha20-poly1305', 'aes-128-ctr'):
            raise ValueError('VMess: неподдерживаемое шифрование')
    if kind == 'vless':
        if out.get('encryption') not in (None, '', 'none'):
            raise ValueError('VLESS encryption не поддерживается ядром 1.12.12')
        out.pop('encryption', None)
        if out.get('flow'):
            out['flow'] = str(out['flow']).removesuffix('-udp443')
        if out.get('flow', '') not in ('', 'xtls-rprx-vision'):
            raise ValueError('Неподдерживаемый VLESS flow')
    tr = out.get('transport') or {}
    if tr:
        if kind not in ('vless', 'vmess', 'trojan'):
            raise ValueError('V2Ray transport не поддерживается для этого протокола')
        if tr.get('type') in ('tcp', 'raw'):
            out.pop('transport', None)
        elif tr.get('type') not in ('ws', 'grpc', 'http', 'httpupgrade', 'quic'):
            raise ValueError('Транспорт не поддерживается: ' + str(tr.get('type'))[:32])
    elif 'transport' in out:
        out.pop('transport')
    t = out.get('tls') or {}
    if (t.get('reality') or {}).get('enabled') and not t.get('enabled'):
        raise ValueError('Reality требует включенного TLS')
    if kind in ('hysteria', 'hysteria2', 'tuic', 'anytls') and not t.get('enabled'):
        raise ValueError('Для этого протокола требуется TLS')
    if t.get('enabled'):
        if 'alpn' in t:
            t['alpn'] = as_list(t['alpn'])
        reality = t.get('reality') or {}
        quic = kind in ('hysteria', 'hysteria2', 'tuic') or tr.get('type') == 'quic'
        if quic:
            if reality.get('enabled'):
                raise ValueError('Reality поверх QUIC не поддерживается')
            t.pop('utls', None)  # QUIC uses its own TLS implementation
        elif reality.get('enabled') or (t.get('utls') or {}).get('enabled'):
            u = t.get('utls') or {}
            t['utls'] = {'enabled': True, 'fingerprint': normalize_utls(u.get('fingerprint'))}
        if reality.get('enabled'):
            if not reality.get('public_key'):
                raise ValueError('Reality: отсутствует публичный ключ')
            reality['public_key'] = validate_key(reality['public_key'], 32, 'Reality public key').replace('+','-').replace('/','_').rstrip('=')
            sid = str(reality.get('short_id') or '')
            if not re.fullmatch(r'(?:[0-9a-fA-F]{2}){0,8}', sid):
                raise ValueError('Reality: sid должен содержать до 8 шестнадцатеричных байтов')
            reality['short_id'] = sid
    if kind == 'ssh':
        if not out.get('user') or not out.get('host_key'):
            raise ValueError('SSH: нужны имя пользователя и проверенный host_key')
    if kind == 'socks':
        out['version'] = str(out.get('version') or '5')
        if out['version'] not in ('4', '4a', '5'):
            raise ValueError('SOCKS: неподдерживаемая версия')
    if kind == 'tuic':
        if out.get('congestion_control', 'cubic') not in ('cubic', 'new_reno', 'bbr'):
            raise ValueError('TUIC: неизвестный congestion_control')
        if out.get('udp_relay_mode', 'native') not in ('native', 'quic'):
            raise ValueError('TUIC: неизвестный udp_relay_mode')
        if out.get('udp_over_stream'):
            if out.get('udp_relay_mode') not in (None, '', 'native'):
                raise ValueError('TUIC: udp_over_stream конфликтует с udp_relay_mode')
            out.pop('udp_relay_mode', None)
    return out


def server(name, out):
    out = normalize_outbound(out)
    return {'name': clean_name(name, out.get('server') or 'WireGuard'), 'out': out}


def validate_key(key, length, label):
    try:
        key = str(key).strip().rstrip('=')
        data = base64.b64decode(key + '=' * (-len(key) % 4), altchars=b'-_', validate=True)
        if len(data) != length:
            raise ValueError()
        return base64.b64encode(data).decode('ascii')
    except (ValueError, binascii.Error):
        raise ValueError(label + ': неверная длина или кодировка ключа') from None


def port(value):
    try:
        p = int(value)
        if 1 <= p <= 65535:
            return p
    except (TypeError, ValueError):
        pass
    raise ValueError('Некорректный порт')


def port_ranges(value):
    result = []
    for item in as_list(value):
        parts = re.split('[:-]', str(item))
        if len(parts) == 1:
            p = port(parts[0]); result.append(f'{p}:{p}')
        elif len(parts) == 2:
            a,b = port(parts[0]),port(parts[1])
            if a > b: raise ValueError('Неверный диапазон портов Hysteria2')
            result.append(f'{a}:{b}')
        else: raise ValueError('Неверный диапазон портов Hysteria2')
    return result


def tls(q, host, force=False, quic=False):
    if q.get('pinSHA256') or q.get('pin_sha256'):
        raise ValueError('TLS: pinSHA256 не поддерживается этим ядром; нужен нативный доверенный сертификат')
    sec = str(q.get('security') or ('tls' if force else 'none')).lower()
    if sec in ('none', '') and not force:
        return None
    if sec not in ('tls', 'reality'):
        raise ValueError('Неподдерживаемый тип TLS/security')
    hostname = q.get('sni') or q.get('peer') or q.get('serverName') or q.get('servername') or q.get('server_name') or next(iter(as_list(q.get('host'))), '') or host
    t = {'enabled': True, 'server_name': hostname}
    if any(truth(q.get(k)) for k in ('insecure', 'allowInsecure', 'allow_insecure', 'skip-cert-verify', 'skipCertVerify')):
        t['insecure'] = True
    if q.get('alpn'):
        t['alpn'] = as_list(q['alpn'])
    fp = q.get('fp') or q.get('fingerprint') or q.get('client-fingerprint')
    if not quic and (fp or sec == 'reality'):
        if str(fp).lower() not in ('none', 'disabled', 'false') or sec == 'reality':
            t['utls'] = {'enabled': True, 'fingerprint': normalize_utls(fp if str(fp).lower() not in ('none', 'disabled', 'false') else 'chrome')}
    if sec == 'reality':
        if not (q.get('pbk') or q.get('publicKey') or q.get('public_key')):
            raise ValueError('Reality: отсутствует pbk')
        t['reality'] = {'enabled': True, 'public_key': q.get('pbk') or q.get('publicKey') or q.get('public_key'), 'short_id': q.get('sid') or q.get('shortId') or q.get('short_id') or ''}
    return t


def transport(o, q):
    kind = str(q.get('type') or q.get('network') or 'tcp').lower()
    kind = {'raw': 'tcp', 'websocket': 'ws', 'h2': 'http', 'http-upgrade': 'httpupgrade'}.get(kind, kind)
    hosts = as_list(q.get('host'))
    host = hosts[0] if hosts else ''
    path = q.get('path') or '/'
    if kind == 'ws':
        headers = dict(q.get('headers') or {})
        if host:
            headers = {k:v for k,v in headers.items() if k.lower() != 'host'}
            headers['Host'] = host
        ws = {'type': 'ws', 'path': path, 'headers': headers}
        parsed = urlsplit(path)
        early = q.get('ed') or q.get('maxEarlyData') or parse_qs(parsed.query).get('ed', [None])[0]
        if early:
            ws['max_early_data'] = int(early)
            ws['early_data_header_name'] = q.get('eh') or q.get('earlyDataHeaderName') or 'Sec-WebSocket-Protocol'
            if 'ed' in parse_qs(parsed.query):
                parts = [part for part in parsed.query.split('&') if part.split('=', 1)[0] != 'ed']
                ws['path'] = (parsed.path or '/') + ('?' + '&'.join(parts) if parts else '')
        o['transport'] = ws
    elif kind == 'grpc':
        if q.get('mode') in ('multi', 'multiMode') or truth(q.get('multiMode')):
            raise ValueError('gRPC multi mode не поддерживается')
        o['transport'] = {'type': 'grpc', 'service_name': q.get('serviceName') or q.get('service_name') or ''}
    elif kind == 'httpupgrade':
        o['transport'] = {'type': kind, 'path': path, 'host': host}
        if q.get('headers'):
            o['transport']['headers'] = {k:v for k,v in q['headers'].items() if k.lower() != 'host'}
    elif kind == 'http':
        o['transport'] = {'type': kind, 'path': path, 'host': hosts}
        if q.get('method'): o['transport']['method'] = q['method']
        if q.get('headers'):
            o['transport']['headers'] = {k:v for k,v in q['headers'].items() if k.lower() != 'host'}
    elif kind == 'quic':
        if q.get('quicSecurity') not in (None, '', 'none') or q.get('key'):
            raise ValueError('QUIC с дополнительным шифрованием не поддерживается')
        o['transport'] = {'type': 'quic'}
    elif kind != 'tcp':
        raise ValueError('Транспорт не поддерживается: ' + kind[:40])
    elif q.get('headerType') not in (None, '', 'none'):
        raise ValueError('TCP header obfuscation не поддерживается')


def encoding(o, q):
    value = q.get('packetEncoding', q.get('packet_encoding', 'xudp'))
    if 'packetEncoding' not in q and 'packet_encoding' not in q and 'xudp' in q:
        value = 'xudp' if truth(q.get('xudp')) else ''
    value = {'none': '', 'disabled': '', 'false': '', '0': '', 'packet': 'packetaddr', 'packetaddr': 'packetaddr', 'xudp': 'xudp', 'true': 'xudp', '1': 'xudp', '': ''}.get(str(value).lower(), value)
    if value is None:
        value = 'xudp'
    if value not in ('', 'xudp', 'packetaddr'):
        raise ValueError('Неподдерживаемый packetEncoding')
    o['packet_encoding'] = value


def prefixes(value):
    result = []
    for a in as_list(value):
        a = str(a).strip()
        if '/' not in a:
            a += '/128' if ':' in a else '/32'
        result.append(str(ipaddress.ip_interface(a)))
    return result


def peer(host, p, public, psk=None, reserved=None, allowed=None, keepalive=25):
    if not host or not public:
        raise ValueError('WireGuard: отсутствуют Endpoint или PublicKey')
    d = {'address': host, 'port': port(p), 'public_key': public,
         'allowed_ips': as_list(allowed) or ['0.0.0.0/0', '::/0'], 'persistent_keepalive_interval': int(keepalive or 0)}
    if psk:
        d['pre_shared_key'] = psk
    if reserved:
        try:
            nums = [int(x) for x in as_list(reserved)]
        except ValueError:
            nums = list(base64.b64decode(str(reserved) + '=' * (-len(str(reserved)) % 4), altchars=b'-_'))
        if len(nums) != 3 or any(not 0 <= x <= 255 for x in nums):
            raise ValueError('WireGuard reserved: нужны три байта')
        d['reserved'] = nums
    return d


def wireguard(host, p, key, pub, addr, psk=None, reserved=None, mtu=1408, name='', allowed=None, keepalive=25):
    return server(name or host, {'type': 'wireguard', 'address': prefixes(addr), 'private_key': key,
                                 'mtu': int(mtu or 1408), 'peers': [peer(host, p, pub, psk, reserved, allowed, keepalive)]})


def parse_link(link):
    link = link.strip()
    if '://' not in link:
        raise ValueError('Ожидалась ссылка протокола')
    scheme, rest = link.split('://', 1)
    scheme = scheme.lower()
    rest, _, name = rest.partition('#')
    name = unquote(name)
    if scheme == 'happ' and rest.lower().startswith('crypt'):
        raise ValueError('Зашифрованный Happ: нужна обычная HTTPS-подписка')
    if scheme == 'openvpn':
        raise ValueError('OpenVPN: импортируйте обычный файл .ovpn или его текст')
    if scheme == 'vmess' and '@' not in rest:
        j = json.loads(b64(unquote(rest)))
        o = {'type': 'vmess', 'server': j.get('add'), 'server_port': j.get('port'), 'uuid': j.get('id'),
             'alter_id': int(j.get('aid') or 0), 'security': j.get('scy') or j.get('cipher') or 'auto'}
        q = dict(j, type=j.get('net') or 'tcp', serviceName=j.get('serviceName') or j.get('path'),
                 security=j.get('tls') or 'none', headerType=j.get('type'))
        transport(o, q)
        encoding(o, q)
        if t := tls(q, o['server'], quic=o.get('transport', {}).get('type') == 'quic'):
            o['tls'] = t
        return server(name or j.get('ps'), o)
    if scheme in ('ss', 'shadowsocks'):
        main, _, query = rest.partition('?')
        q = parse_qs(query, keep_blank_values=True)
        if 'plugin' in q:
            raise ValueError('Плагины Shadowsocks не поддерживаются')
        if '@' not in main:
            main = b64(unquote(main.rstrip('/')))
        cred, addr = main.rsplit('@', 1)
        cred = unquote(cred)
        if ':' not in cred:
            cred = b64(cred)
        method, password = cred.split(':', 1)
        u = urlsplit('//' + addr)
        return server(name, {'type': 'shadowsocks', 'server': u.hostname, 'server_port': u.port,
                             'method': method.lower(), 'password': password})
    # Hysteria2 URIs can place a list/range in the authority rather than a single port.
    hopping = None
    if scheme in ('hy2','hysteria2','hysteria','hy'):
        auth,sep,tail = rest.partition('?')
        match = re.search(r':([0-9]+(?:[-,:][0-9]+)+)/?$',auth)
        if match:
            hopping = match.group(1)
            auth = auth[:match.start()] + ':443'
            rest = auth + (sep+tail if sep else '')
    if scheme in ('wireguard', 'wg'):
        authority, sep, query = rest.partition('?')
        if '@' in authority:
            private, endpoint = authority.rsplit('@', 1)
            rest = quote(unquote(private), safe='') + '@' + endpoint + (sep + query if sep else '')
    u = urlsplit(scheme + '://' + rest)
    q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
    for k in q:
        if k.lower() in ('pbk', 'publickey', 'public_key', 'privatekey', 'private_key', 'presharedkey', 'pre_shared_key', 'reserved'):
            q[k] = q[k].replace(' ', '+')
    user, host = unquote(u.username or ''), u.hostname
    # Preserve a literal colon in passwords when the URI used user:password.
    password = user + (':' + unquote(u.password) if u.password is not None else '')
    if scheme in ('wireguard', 'wg'):
        lower = {k.lower(): v for k, v in q.items()}
        return wireguard(host, u.port or 51820, user or lower.get('privatekey') or lower.get('private_key'), lower.get('publickey') or lower.get('public_key'),
                         lower.get('address') or lower.get('localaddress') or lower.get('local_address'), lower.get('presharedkey') or lower.get('pre_shared_key'), lower.get('reserved'),
                         lower.get('mtu'), name, lower.get('allowedips') or lower.get('allowed_ips'), lower.get('persistentkeepalive', lower.get('persistent_keepalive_interval',25)))
    o = {'server': host, 'server_port': u.port or 443}
    if scheme in ('hy2', 'hysteria2', 'hysteria', 'hy', 'tuic') and str(q.get('security') or 'tls').lower() != 'tls':
        raise ValueError('QUIC-протокол требует TLS; Reality не поддерживается')
    if scheme == 'vless' and str(q.get('type','')).lower() in ('xhttp','splithttp'):
        from xray_backend import from_link
        return server(name,from_link(host,u.port or 443,user,q,normalize_utls))
    if scheme in ('vless', 'vmess'):
        o.update(type=scheme, uuid=user)
        if scheme == 'vless' and q.get('encryption') not in (None, '', 'none'):
            raise ValueError('VLESS encryption не поддерживается ядром 1.12.12')
        if scheme == 'vless' and q.get('flow'):
            o['flow'] = q['flow'].removesuffix('-udp443')
        if scheme == 'vmess':
            o.update(security=q.get('encryption') or q.get('scy') or 'auto', alter_id=int(q.get('aid') or 0))
        transport(o, q)
        encoding(o, q)
        t = tls(q, host, quic=o.get('transport', {}).get('type') == 'quic')
    elif scheme == 'trojan':
        o.update(type='trojan', password=password)
        transport(o, q)
        t = tls(q, host, q.get('security', '').lower() != 'none', o.get('transport', {}).get('type') == 'quic')
    elif scheme in ('hy2', 'hysteria2'):
        o.update(type='hysteria2', password=password)
        if hopping or q.get('mport') or q.get('ports'):
            o['server_ports'] = port_ranges(hopping or q.get('mport') or q.get('ports'))
            o.pop('server_port',None)
            if q.get('hopInterval') or q.get('hop_interval'):
                interval = str(q.get('hopInterval') or q.get('hop_interval'))
                o['hop_interval'] = interval + 's' if interval.isdecimal() else interval
        for k, alias in (('up_mbps', 'upmbps'), ('down_mbps', 'downmbps')):
            if q.get(k) or q.get(alias): o[k] = int(q.get(k) or q.get(alias))
        if q.get('obfs'):
            if q['obfs'] != 'salamander':
                raise ValueError('Hysteria2: неизвестный obfs')
            o['obfs'] = {'type': q['obfs'], 'password': q.get('obfs-password') or q.get('obfsPassword') or ''}
        t = tls(dict(q, security='tls'), host, True, True)
    elif scheme == 'tuic':
        o.update(type='tuic', uuid=user, password=unquote(u.password or ''),
                 congestion_control=q.get('congestion_control') or q.get('congestionControl') or q.get('congestion-controller') or 'cubic',
                 udp_relay_mode=q.get('udp_relay_mode') or q.get('udpRelayMode') or q.get('udp-relay-mode') or 'native')
        if any(k in q for k in ('reduce_rtt','zero_rtt_handshake','reduce-rtt')):
            o['zero_rtt_handshake'] = truth(q.get('reduce_rtt') or q.get('zero_rtt_handshake') or q.get('reduce-rtt'))
        if truth(q.get('udp_over_stream') or q.get('udpOverStream')):
            o['udp_over_stream'] = True
        if q.get('heartbeat'): o['heartbeat'] = q['heartbeat']
        t = tls(dict(q, security='tls'), host, True, True)
    elif scheme in ('anytls',):
        o.update(type='anytls', password=password)
        t = tls(q, host, True)
    elif scheme in ('hysteria', 'hy'):
        if q.get('protocol', 'udp') != 'udp':
            raise ValueError('Hysteria 1: поддерживается только UDP transport')
        o.update(type='hysteria', auth_str=q.get('auth') or q.get('auth_str') or password,
                 up_mbps=int(q.get('upmbps') or q.get('up_mbps') or 100),
                 down_mbps=int(q.get('downmbps') or q.get('down_mbps') or 100))
        if q.get('obfs') or q.get('obfsParam'):
            o['obfs'] = q.get('obfsParam') or q.get('obfs')
        if hopping or q.get('mport') or q.get('ports'):
            o['server_ports'] = port_ranges(hopping or q.get('mport') or q.get('ports'))
            o.pop('server_port', None)
        t = tls(dict(q, security='tls'), host, True, True)
    elif scheme in ('socks', 'socks4', 'socks4a', 'socks5', 'socks5h'):
        o.update(type='socks', server_port=u.port or 1080,
                 version={'socks4':'4','socks4a':'4a'}.get(scheme, '5'))
        if user: o['username'] = user
        if u.password is not None: o['password'] = unquote(u.password)
        t = None
    elif scheme in ('http', 'https', 'http-proxy', 'https-proxy'):
        secure = scheme in ('https', 'https-proxy')
        o.update(type='http', server_port=u.port or (443 if secure else 80))
        if u.path and u.path != '/': o['path'] = u.path
        if user: o['username'] = user
        if u.password is not None: o['password'] = unquote(u.password)
        t = tls(dict(q, security='tls'), host, True) if secure else None
    elif scheme == 'ssh':
        o.update(type='ssh', server_port=u.port or 22, user=user)
        if u.password is not None: o['password'] = unquote(u.password)
        if not user: raise ValueError('SSH: отсутствует имя пользователя')
        # Do not silently disable host-key authentication on URI imports.
        if not q.get('host_key'): raise ValueError('SSH: нужен проверенный host_key (или JSON с host_key)')
        o['host_key'] = as_list(q['host_key'])
        t = None
    else:
        raise ValueError('Не поддерживается: ' + scheme[:30])
    if t:
        o['tls'] = t
    return server(name, o)


def wireguard_conf(text):
    sections = []
    current = None
    for raw in text.splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line or line.startswith(';'):
            continue
        if line.startswith('[') and line.endswith(']'):
            current = (line[1:-1].lower(), {})
            sections.append(current)
        elif current and '=' in line:
            k, v = line.split('=', 1)
            k = k.strip().lower()
            current[1][k] = (current[1][k] + ',' if k in ('address', 'allowedips') and k in current[1] else '') + v.strip()
    d = next((v for k, v in sections if k == 'interface'), {})
    if any(re.fullmatch(r'(?:jc|jmin|jmax|s[1-4]|h[1-4]|i[1-5])', k) for k in d):
        raise ValueError('AmneziaWG: модифицированный WireGuard не поддерживается ядром 1.12.12')
    peers = []
    for kind, v in sections:
        if kind == 'peer':
            endpoint = urlsplit('//' + v.get('endpoint', ''))
            peers.append(peer(endpoint.hostname, endpoint.port, v.get('publickey'), v.get('presharedkey'),
                              v.get('reserved'), v.get('allowedips'), v.get('persistentkeepalive', 0)))
    return server('WireGuard ' + (peers[0]['address'] if peers else ''), {'type': 'wireguard', 'private_key': d.get('privatekey'),
                  'address': prefixes(d.get('address')), 'mtu': int(d.get('mtu') or 1408), 'peers': peers})


def xray_records(o, remarks=''):
    kind = o.get('protocol', '').lower()
    if kind in IGNORED:
        return []
    if kind not in ('vless', 'vmess', 'trojan', 'shadowsocks', 'wireguard'):
        return [invalid(remarks or o.get('tag'), kind, 'Xray: протокол не поддерживается', o)]
    settings = o.get('settings') or {}
    if kind == 'wireguard':
        try:
            ps = []
            for v in settings.get('peers', []):
                u = urlsplit('//' + v['endpoint'])
                ps.append(peer(u.hostname, u.port, v.get('publicKey'), v.get('preSharedKey'), v.get('reserved') or settings.get('reserved'), v.get('allowedIPs'), v.get('keepAlive', 25)))
            return [server(remarks or o.get('tag'), {'type': kind, 'private_key': settings.get('secretKey'),
                     'address': prefixes(settings.get('address')), 'mtu': int(settings.get('mtu') or 1408), 'peers': ps})]
        except Exception as e:
            return [invalid(remarks, kind, safe_reason(e), o)]
    st = o.get('streamSettings') or {}
    sec = st.get('security') or 'none'
    t = st.get(sec + 'Settings') or {}
    network = st.get('network') or 'tcp'
    if kind=='vless' and network in ('xhttp','splithttp'):
        from xray_backend import normalize
        result=[]
        stream=dict(st,network='xhttp',xhttpSettings=st.get('xhttpSettings') or st.get('splithttpSettings') or {})
        if sec=='reality':
            reality=dict(stream.get('realitySettings') or {}); reality['publicKey']=reality.get('publicKey') or reality.get('password'); reality.pop('password',None); stream['realitySettings']=reality
        for n in settings.get('vnext') or []:
            for u in n.get('users') or []:
                try: result.append(server(remarks or o.get('tag'),normalize({'type':'xhttp','server':n.get('address'),'server_port':n.get('port'),'uuid':u.get('id'),'encryption':u.get('encryption','none'),'flow':u.get('flow',''),'stream':stream})))
                except Exception as e: result.append(invalid(remarks,'xhttp',safe_reason(e),o))
        return result
    tr = st.get(network + 'Settings') or st.get('tcpSettings') or {} if network in ('tcp', 'raw') else st.get(network + 'Settings') or {}
    headers = tr.get('headers') or {}
    header_host = next((v for k,v in headers.items() if k.lower() == 'host'), None)
    q = {'security': sec, 'sni': t.get('serverName'), 'fp': t.get('fingerprint'), 'pbk': t.get('publicKey') or t.get('password'),
         'sid': t.get('shortId'), 'alpn': t.get('alpn'), 'insecure': t.get('allowInsecure'), 'type': network,
         'path': tr.get('path'), 'host': tr.get('host') or header_host,
         'headers': tr.get('headers'), 'serviceName': tr.get('serviceName'), 'multiMode': tr.get('multiMode'),
         'headerType': (tr.get('header') or {}).get('type'), 'method': tr.get('method'), 'maxEarlyData': tr.get('maxEarlyData'),
         'earlyDataHeaderName': tr.get('earlyDataHeaderName')}
    result = []
    for n in settings.get('vnext') or settings.get('servers') or [settings]:
        for u in n.get('users') or [n]:
            try:
                out = {'type': kind, 'server': n.get('address'), 'server_port': n.get('port')}
                if kind in ('vless', 'vmess'):
                    out['uuid'] = u.get('id')
                    encoding(out, {'packetEncoding': u.get('packetEncoding', settings.get('packetEncoding', 'xudp'))})
                if kind == 'vmess':
                    out.update(alter_id=int(u.get('alterId') or 0), security=u.get('security') or 'auto')
                if kind == 'vless' and u.get('encryption') not in (None, '', 'none'):
                    raise ValueError('VLESS encryption не поддерживается ядром 1.12.12')
                if kind == 'vless' and u.get('flow'):
                    out['flow'] = u['flow'].removesuffix('-udp443')
                if kind in ('trojan', 'shadowsocks'):
                    out['password'] = u.get('password')
                if kind == 'shadowsocks':
                    out.update(method=u.get('method'), plugin=u.get('plugin') or n.get('plugin'))
                    if not out['plugin']:
                        out.pop('plugin')
                if kind == 'shadowsocks':
                    if sec != 'none' or network not in ('raw', 'tcp'):
                        raise ValueError('Shadowsocks: внешний TLS/transport Xray не поддерживается')
                else:
                    transport(out, q)
                    if x := tls(q, n.get('address'), kind == 'trojan' and sec != 'none', out.get('transport', {}).get('type') == 'quic'):
                        out['tls'] = x
                result.append(server(remarks or o.get('tag'), out))
            except Exception as e:
                result.append(invalid(remarks or o.get('tag'), kind, safe_reason(e), [o, n, u]))
    return result


def safe_reason(e):
    # Never echo credential-bearing URI or raw JSON in error text.
    if isinstance(e, json.JSONDecodeError):
        return 'Некорректный JSON (строка %d)' % e.lineno
    if isinstance(e, KeyError):
        return 'Отсутствует обязательное поле'
    if isinstance(e, (TypeError, AttributeError, IndexError, UnicodeError, binascii.Error)):
        return 'Неверная структура или кодировка конфигурации'
    s = str(e)
    if isinstance(e, ValueError) and (re.search('[А-Яа-я]', s) and '://' not in s and len(s) < 180):
        return s
    return 'Некорректное значение в конфигурации'


def normalize_native(o):
    o = dict(o)
    if o.get('type') == 'wireguard' and ('local_address' in o or 'peer_public_key' in o):
        peers = o.get('peers') or [dict(server=o.get('server'), server_port=o.get('server_port'), public_key=o.get('peer_public_key'),
                                       pre_shared_key=o.get('pre_shared_key'), reserved=o.get('reserved'))]
        result = {'type': 'wireguard', 'private_key': o.get('private_key'), 'address': prefixes(o.get('local_address') or o.get('address')),
                  'mtu': o.get('mtu', 1408), 'peers': [peer(p.get('server') or p.get('address'), p.get('server_port') or p.get('port'), p.get('public_key'),
                    p.get('pre_shared_key'), p.get('reserved'), p.get('allowed_ips'), p.get('persistent_keepalive_interval', 0)) for p in peers]}
        if o.get('detour'): result['detour'] = o['detour']
        return result
    return o


def json_records(j, remarks=''):
    if isinstance(j, list):
        result = []
        for item in j:
            try:
                result.extend(json_records(item, remarks))
            except Exception as e:
                result.append(invalid(remarks, 'json', safe_reason(e), item))
        return result
    if isinstance(j, str):
        return parse_text(j)
    if not isinstance(j, dict):
        return [invalid(remarks, 'json', 'Неизвестная структура JSON', j)]
    name = j.get('remarks') or j.get('name') or j.get('ps') or remarks
    if 'outbounds' in j or 'endpoints' in j:
        result = []
        for item in (j.get('outbounds') or []) + (j.get('endpoints') or []):
            try:
                result.extend(json_records(item, name))
            except Exception as e:
                result.append(invalid(name, 'json', safe_reason(e), item))
        return result
    if 'protocol' in j:
        try:
            return xray_records(j, name)
        except Exception as e:
            return [invalid(name or j.get('tag'), j.get('protocol'), safe_reason(e), j)]
    if 'out' in j:
        if j.get('error'):
            return [j]
        return json_records(j['out'], name)
    if 'method' in j and 'server' in j and 'server_port' in j and 'type' not in j:
        j = dict(j, type='shadowsocks')
        if j.get('plugin') or j.get('plugin_opts'):
            return [invalid(name, 'shadowsocks', 'Плагины Shadowsocks не поддерживаются клиентом', j)]
        j = {k:v for k,v in j.items() if k in ('type','server','server_port','method','password','plugin','plugin_opts')}
    if 'type' in j:
        kind = j.get('type')
        if kind in IGNORED:
            return []
        try:
            return [server(name or j.get('tag'), j)]
        except Exception as e:
            return [invalid(name or j.get('tag'), kind, safe_reason(e), j)]
    for key in ('configs', 'servers', 'profiles', 'data', 'config'):
        if key in j and isinstance(j[key], (list, dict, str)):
            return json_records(j[key], name)
    return [invalid(name, 'json', 'Неизвестный формат JSON', j)]


def parse_text(text, depth=0):
    text = str(text).strip().lstrip('\ufeff').strip()
    if not text:
        return []
    if depth > 3:
        return [invalid('Base64', 'unknown', 'Слишком много вложенных кодировок', text)]
    if re.search(r'^\s*\[interface\]', text, re.I | re.M):
        try:
            return [wireguard_conf(text)]
        except Exception as e:
            return [invalid('WireGuard', 'wireguard', safe_reason(e), text)]
    if re.search(r'(?im)^\s*(?:client\s*$|dev\s+tun\s*$|remote\s+|<ca>)', text) and not re.search(r'(?im)^\s*[a-z][\w+.-]*://',text):
        try:
            from openvpn_backend import normalize
            out=normalize(text); return [server('OpenVPN • '+out['server'],out)]
        except Exception as e: return [invalid('OpenVPN','openvpn',safe_reason(e),text)]
    if text.startswith(('{', '[')):
        try:
            return json_records(json.loads(text))
        except Exception as e:
            return [invalid('JSON', 'json', safe_reason(e), text)]
    if '://' not in text:
        try:
            decoded = b64(text)
            if decoded and decoded != text:
                return parse_text(decoded, depth+1)
        except ValueError:
            pass
        return [invalid('Некорректный ключ', 'unknown', 'Не удалось распознать формат', text)]
    result = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(('#', ';')):
            continue
        parts = re.split(r'\s+(?=[a-zA-Z][\w+.-]*://)', line)
        for item in parts:
            try:
                result.append(parse_link(item))
            except Exception as e:
                name = unquote(item.partition('#')[2])
                result.append(invalid(clean_name(name, 'Некорректный ' + protocol_name(item)), protocol_name(item), safe_reason(e), item))
    return result


def unwrap(url):
    url = url.strip()
    if url.lower().startswith('happ://crypt'):
        raise ValueError('Зашифрованный Happ: нужна обычная HTTPS-подписка')
    if urlsplit(url).scheme.lower() in ('http', 'https') and urlsplit(url).hostname:
        return url
    if 'url=' in url:
        return unwrap(unquote(url.split('url=', 1)[1].split('&')[0].split('#')[0]))
    if '://import/' in url or '://add/' in url:
        return unwrap(unquote(url.split('/', 3)[3]))
    raise ValueError('Это не ссылка на подписку')


def fetch_sub(url):
    url = unwrap(url)
    hwid = hashlib.sha256(str(uuid.getnode()).encode()).hexdigest()[:32]
    error = 'Пустой ответ'
    fallback = None
    for agent in ('Happ/3.0', 'v2rayN/7.0', 'sing-box/' + CORE_VERSION):
        for opener in (urllib.request.build_opener(urllib.request.ProxyHandler({})), urllib.request.build_opener()):
            try:
                req = urllib.request.Request(url, headers={'User-Agent': agent, 'x-hwid': hwid, 'x-device-os': 'Windows'})
                with opener.open(req, timeout=15) as r:
                    body, h = r.read(MAX_BODY+1), r.headers
                if len(body) > MAX_BODY:
                    raise ValueError('Подписка слишком большая')
                decoded = body.decode('utf-8-sig', 'replace')
                if re.match(r'\s*<(?:!doctype|html|head|body)', decoded, re.I):
                    raise ValueError('Провайдер вернул HTML вместо подписки')
                servers = parse_text(decoded)
                if not servers:
                    raise ValueError('Подписка пуста')
                title = h.get('profile-title') or urlsplit(url).hostname or 'Подписка'
                if title.lower().startswith('base64:'):
                    try:
                        title = b64(title[7:])
                    except ValueError:
                        title = urlsplit(url).hostname or 'Подписка'
                title = clean_name(title, 'Подписка')
                d = dict(x.strip().split('=', 1) for x in h.get('subscription-userinfo', '').split(';') if '=' in x)
                def number(key):
                    try:
                        return max(0, int(d.get(key, 0)))
                    except (TypeError, ValueError):
                        return 0
                info = []
                if number('total'):
                    info.append('остаток %.1f ГБ' % (max(number('total')-number('upload')-number('download'), 0)/2**30))
                if number('expire'):
                    try:
                        info.append('до ' + time.strftime('%d.%m.%Y', time.localtime(number('expire'))))
                    except (ValueError, OverflowError, OSError):
                        pass
                response = (title, ', '.join(info), servers)
                if any(not s.get('error') for s in servers):
                    return response
                if fallback is None or len(servers) > len(fallback[2]):
                    fallback = response
                # Explicit protocol errors are meaningful; an HTML denial is not.
            except Exception as e:
                error = 'HTTP %s' % e.code if hasattr(e, 'code') else safe_reason(e)
    if fallback:
        return fallback
    raise ValueError(error)
