"""Configuration boundaries for OpenVPN Community and Xray XHTTP."""

# Accept self-contained client profiles. Never pass an arbitrary elevated config to OpenVPN.
INLINE = {'ca', 'cert', 'key', 'tls-auth', 'tls-crypt', 'tls-crypt-v2', 'auth-user-pass'}
OPTIONS = set("""client dev proto remote port remote-random resolv-retry nobind
persist-key persist-tun remote-cert-tls verify-x509-name auth cipher data-ciphers
data-ciphers-fallback tls-version-min tls-cipher tls-ciphersuites key-direction
auth-nocache auth-user-pass verb mute explicit-exit-notify keepalive ping ping-restart
tun-mtu mssfix rcvbuf sndbuf fast-io pull reneg-sec topology redirect-gateway
block-outside-dns auth-retry connect-retry connect-timeout remote-random-hostname
protocol-flags allow-compression""".split())


def ovpn_profile(text):
    if not isinstance(text, str) or len(text) > 1024 * 1024:
        raise ValueError('OpenVPN: неверный размер профиля')
    lines = []
    section = None
    remote = None
    certificates = set()
    for raw in text.splitlines():
        line = raw.strip()
        if section:
            if line == f'</{section}>':
                section = None
            elif '<' in line or '>' in line or '\x00' in line:
                raise ValueError('OpenVPN: неверный встроенный блок')
            lines.append(line)
            continue
        if not line or line.startswith(('#', ';')):
            continue
        if line.startswith('<') and line.endswith('>') and line[1:-1] in INLINE:
            section = line[1:-1]
            certificates.add(section)
        else:
            words = line.split()
            opt = words[0]
            if opt not in OPTIONS or any(ord(c) < 32 or c in '\\' for c in line):
                raise ValueError('OpenVPN: внешние файлы, скрипты или неизвестная директива в профиле')
            if opt == 'auth-user-pass' and len(words) != 1:
                raise ValueError('OpenVPN: используйте встроенный блок auth-user-pass или ввод при подключении')
            if opt == 'dev' and words[1:] != ['tun']:
                raise ValueError('OpenVPN: требуется dev tun')
            if opt == 'remote':
                if len(words) < 2:
                    raise ValueError('OpenVPN: пустой remote')
                remote = remote or words[1]
        lines.append(line)
    if section or not remote or 'ca' not in certificates:
        raise ValueError('OpenVPN: нужны remote и встроенный блок <ca>, проверьте закрытие блоков')
    return {'type': 'openvpn', 'server': remote, 'profile': '\n'.join(lines) + '\n'}


def xhttp_settings(settings):
    allowed = {'path', 'host', 'mode', 'headers', 'noGRPCHeader', 'noSSEHeader',
               'xPaddingBytes', 'scMaxEachPostBytes', 'scMinPostsIntervalMs', 'scStreamUpServerSecs'}
    if not isinstance(settings, dict) or set(settings) - allowed:
        raise ValueError('XHTTP: неподдерживаемые параметры транспорта')
    if settings.get('mode', 'auto') not in ('auto', 'packet-up', 'stream-up', 'stream-one'):
        raise ValueError('XHTTP: неизвестный режим')
    return dict(settings)


def xray_config(out, port, interface=None):
    kind = out['type']
    if kind == 'trojan':
        servers = {'servers': [{'address': out['server'], 'port': out['server_port'], 'password': out['password']}]}
    else:
        user = {'id': out['uuid']}
        if kind == 'vmess':
            user.update(security=out.get('security', 'auto'), alterId=out.get('alter_id', 0))
        else:
            user['encryption'] = 'none'
            if out.get('flow'):
                user['flow'] = out['flow']
        servers = {'vnext': [{'address': out['server'], 'port': out['server_port'], 'users': [user]}]}
    stream = {'network': 'xhttp', 'xhttpSettings': xhttp_settings(out['transport']['settings'])}
    if interface:
        stream['sockopt'] = {'interface': interface}
    tls = out.get('tls', {})
    if tls.get('enabled'):
        opts = {'serverName': tls.get('server_name', out['server'])}
        fp = tls.get('utls', {}).get('fingerprint')
        if fp:
            opts['fingerprint'] = fp
        reality = tls.get('reality', {})
        if reality.get('enabled'):
            opts.update(publicKey=reality['public_key'], shortId=reality['short_id'])
            stream.update(security='reality', realitySettings=opts)
        else:
            if tls.get('alpn'):
                opts['alpn'] = tls['alpn']
            if tls.get('insecure'):
                raise ValueError('XHTTP: нужен действительный сертификат TLS')
            stream.update(security='tls', tlsSettings=opts)
    return {'log': {'loglevel': 'none'}, 'inbounds': [{'listen': '127.0.0.1', 'port': port,
            'protocol': 'socks', 'settings': {'udp': True}}], 'outbounds': [
            {'protocol': kind, 'settings': servers, 'streamSettings': stream}]}
