"""sing-box 1.12.12 lifecycle, Windows integration and latency probes."""
import re
import http.client
import ssl
import ctypes
import ipaddress
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from urllib.parse import urlsplit
from pathlib import Path

from database import DATA
from parser import fingerprint, normalize_outbound

if os.name == 'nt':
    import winreg
else:
    winreg = None

RES = Path(getattr(sys, '_MEIPASS', Path(__file__).parent))
NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
INET = r'Software\Microsoft\Windows\CurrentVersion\Internet Settings'
PORT, API = 20808, 20909
TUN_NAME = 'GazyavaVPN'
RULE = 'GazyavaVPN 2.3 emergency outbound lock'
PROXY_BACKUP = DATA / 'proxy-backup.json'
CONFIG = DATA / 'config.json'
LOG = DATA / 'core.log'
PROBE_URL = 'https://www.gstatic.com/generate_204'
PROBE_URLS = (PROBE_URL, 'https://cp.cloudflare.com/generate_204', 'https://connectivitycheck.gstatic.com/generate_204')
DNS_OPTIONS = ('Cloudflare UDP', 'Google UDP', 'Quad9 UDP', 'Cloudflare DoH', 'Google DoH')
WAIT = threading.Event()


def executable():
    path = RES / 'sing-box.exe'
    if not path.is_file():
        raise RuntimeError('Не найден sing-box.exe. Запустите build.bat.')
    return str(path)


def run(*cmd, timeout=20):
    return subprocess.run(cmd, creationflags=NOWIN, capture_output=True, timeout=timeout)


def powershell(script, timeout=15):
    return run('powershell.exe', '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', script, timeout=timeout)


def clean_output(text):
    # CSI/OSC escapes and visible escape placeholders from Windows capture.
    text = re.sub(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)', '', text)
    text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text)
    text = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', text)
    return text.strip()


def result_text(r):
    return clean_output(((r.stdout or b'') + b'\n' + (r.stderr or b'')).decode('utf-8', 'replace'))


def fail_if(r, message):
    if r.returncode:
        raise RuntimeError(message + '\n' + result_text(r)[-700:])


def domain_list(items):
    result = []
    for item in items:
        s = str(item).strip().lower().removeprefix('*.').lstrip('.').rstrip('.')
        if not s:
            continue
        try:
            s = s.encode('idna').decode('ascii')
            if any(not x or len(x) > 63 or not all(c.isalnum() or c == '-' for c in x) for x in s.split('.')):
                raise ValueError()
        except (ValueError, UnicodeError):
            raise ValueError('Домены без VPN: указывайте только доменное имя, без URL и пути') from None
        result.append(s)
    return list(dict.fromkeys(result))


def outbound(srv, tag):
    if srv.get('error'):
        raise ValueError(srv['error'])
    out = normalize_outbound(srv['out'])
    if out['type'] in ('xhttp','openvpn'):
        raise ValueError('External backend required: '+out['type'])
    out.update(tag=tag)
    # Imported resolver tags refer to the foreign config; use the local bootstrap.
    out.pop('domain_resolver', None)
    return out


def add_out(cfg, out):
    if out['type'] == 'wireguard':
        cfg.setdefault('endpoints', []).append(out)
    else:
        cfg['outbounds'].append(out)


def build_config(srv, tun, bypass_ru, secret, ads=False, direct=(), dns_choice='Cloudflare UDP', force_doh=False):
    out = outbound(srv, 'proxy')
    rules = [{'action': 'sniff'}, {'protocol': 'dns', 'action': 'hijack-dns'}]
    suffix = domain_list(direct)
    if bypass_ru:
        suffix += ['ru', 'su', 'xn--p1ai']
    suffix = list(dict.fromkeys(suffix))
    # DNS to the chosen upstream traverses the VPN, including when a TUN is active.
    address = {'Cloudflare UDP': '1.1.1.1', 'Google UDP': '8.8.8.8', 'Quad9 UDP': '9.9.9.9',
               'Cloudflare DoH': '1.1.1.1', 'Google DoH': '8.8.8.8'}.get(dns_choice, '1.1.1.1')
    doh = dns_choice.endswith('DoH') or force_doh
    remote = {'type': 'https' if doh else 'udp', 'tag': 'remote', 'server': address, 'detour': 'proxy'}
    # Explicit TCP-only outbounds cannot carry UDP DNS. DoH is the safe fallback.
    if out.get('network') == 'tcp' or out['type'] in ('http', 'ssh') or (out['type'] == 'socks' and out.get('version') in ('4', '4a')):
        remote['type'] = 'https'
    if remote['type'] == 'https':
        remote['tls'] = {'enabled': True, 'server_name': {'1.1.1.1':'cloudflare-dns.com','8.8.8.8':'dns.google','9.9.9.9':'dns.quad9.net'}[address]}
        remote['path'] = '/dns-query'
    dns = {'servers': [remote, {'type': 'local', 'tag': 'local'}], 'final': 'remote', 'strategy': 'prefer_ipv4'}
    if ads:
        rules.append({'rule_set': 'ads', 'action': 'reject'})
    rules.append({'ip_is_private': True, 'outbound': 'direct'})
    if suffix:
        rules.append({'domain_suffix': suffix, 'outbound': 'direct'})
        dns['rules'] = [{'domain_suffix': suffix, 'server': 'local'}]
    inbounds = [{'type': 'mixed', 'listen': '127.0.0.1', 'listen_port': PORT}]
    if tun:
        inbounds.append({'type': 'tun', 'interface_name': TUN_NAME,
                         'address': ['172.19.0.1/30', 'fdfe:dcba:9876::1/126'],
                         'auto_route': True, 'strict_route': True, 'stack': 'mixed'})
    cfg = {'log': {'level': 'info'}, 'dns': dns, 'inbounds': inbounds,
           'outbounds': [{'type': 'direct', 'tag': 'direct'}],
           'route': {'rules': rules, 'final': 'proxy', 'auto_detect_interface': True, 'default_domain_resolver': 'local'},
           'experimental': {'clash_api': {'external_controller': f'127.0.0.1:{API}', 'secret': secret}}}
    add_out(cfg, out)
    if ads:
        cfg['route']['rule_set'] = [{'type': 'remote', 'tag': 'ads', 'format': 'binary', 'download_detour': 'proxy',
                    'url': 'https://raw.githubusercontent.com/SagerNet/sing-geosite/rule-set/geosite-category-ads-all.srs'}]
        cfg['experimental']['cache_file'] = {'enabled': True, 'path': str(DATA / 'cache.db')}
    return cfg


def write_json(path, data):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)


def check_config(path, directory=DATA, cancel=None):
    args = (executable(), 'check', '-c', str(path), '-D', str(directory))
    if cancel is None:
        r = run(*args, timeout=30)
    else:
        if cancel.is_set(): raise RuntimeError('Подключение отменено')
        proc = subprocess.Popen(args, creationflags=NOWIN, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 30
        try:
            while True:
                if cancel.is_set(): raise RuntimeError('Подключение отменено')
                if time.monotonic() >= deadline: raise subprocess.TimeoutExpired(args, 30)
                try:
                    stdout, stderr = proc.communicate(timeout=.15)
                    r = subprocess.CompletedProcess(args, proc.returncode, stdout, stderr)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            try: stop_process(proc)
            finally:
                for pipe in (proc.stdout, proc.stderr):
                    if pipe is not None: pipe.close()
    if r.returncode:
        raise RuntimeError('sing-box check: ' + result_text(r)[-1800:])


def notify_wininet():
    for option in (39, 37):
        ctypes.windll.wininet.InternetSetOptionW(0, option, 0, 0)


def proxy_values():
    vals = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INET, 0, winreg.KEY_READ) as k:
        for name in ('ProxyEnable', 'ProxyServer', 'ProxyOverride'):
            try:
                vals[name] = list(winreg.QueryValueEx(k, name))
            except FileNotFoundError:
                vals[name] = None
    return vals


def owns_proxy():
    v = proxy_values().get('ProxyServer')
    return bool(v and v[0] == f'127.0.0.1:{PORT}')


def system_proxy(on, legacy=False):
    if winreg is None:
        raise RuntimeError('Системный прокси доступен только на Windows')
    if on:
        if not PROXY_BACKUP.exists():
            write_json(PROXY_BACKUP, proxy_values())
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INET, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, 'ProxyServer', 0, winreg.REG_SZ, f'127.0.0.1:{PORT}')
            winreg.SetValueEx(k, 'ProxyOverride', 0, winreg.REG_SZ, 'localhost;127.*;10.*;192.168.*;<local>')
            winreg.SetValueEx(k, 'ProxyEnable', 0, winreg.REG_DWORD, 1)
    elif PROXY_BACKUP.exists():
        old = json.loads(PROXY_BACKUP.read_text('utf-8'))
        # Do not undo a proxy the user set independently while Gazyava was running.
        if owns_proxy():
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INET, 0, winreg.KEY_SET_VALUE) as k:
                for name, value in old.items():
                    if value is None:
                        try:
                            winreg.DeleteValue(k, name)
                        except FileNotFoundError:
                            pass
                    else:
                        winreg.SetValueEx(k, name, 0, value[1], value[0])
        PROXY_BACKUP.unlink(missing_ok=True)
    elif legacy and owns_proxy():
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INET, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, 'ProxyEnable', 0, winreg.REG_DWORD, 0)
    notify_wininet()


def firewall(block):
    # A dedicated emergency rule, not a change to the user's global firewall policy.
    # Explicit block takes precedence over allow rules. This is post-failure protection.
    script = "$ErrorActionPreference='Stop'; $r=Get-NetFirewallRule -DisplayName '" + RULE + "' -ErrorAction SilentlyContinue; "
    if block:
        script += "if($r){$r | Enable-NetFirewallRule}else{New-NetFirewallRule -DisplayName '" + RULE + "' -Direction Outbound -Action Block -Profile Any | Out-Null}"
    else:
        script += 'if($r){$r | Remove-NetFirewallRule}'
    try:
        result = powershell(script)
    except (OSError, subprocess.SubprocessError):
        if block:
            raise
        return
    if block:
        fail_if(result, 'Не удалось изменить аварийную блокировку Windows Firewall')


def autostart(on):
    if not on:
        r = run('schtasks', '/delete', '/tn', 'GazyavaVPN', '/f')
        if r.returncode and run('schtasks', '/query', '/tn', 'GazyavaVPN').returncode == 0:
            fail_if(r, 'Не удалось отключить автозапуск')
        return
    cmd = f'"{sys.executable}"' + ('' if getattr(sys, 'frozen', False) else f' "{RES / "main.py"}"')
    fail_if(run('schtasks', '/create', '/tn', 'GazyavaVPN', '/tr', cmd, '/sc', 'onlogon', '/rl', 'highest', '/f'), 'Не удалось включить автозапуск')


def cleanup_orphans():
    """Stop only core instances using this app-owned config paths."""
    base = str(DATA).replace("'", "''")
    script = r"""
$ErrorActionPreference='Stop'
$base='BASE_PATH'
$main=Join-Path $base 'config.json'
$probe=Join-Path $base 'probe-'
Get-CimInstance Win32_Process -Filter "Name='sing-box.exe'" | ForEach-Object {
 $cmd=$_.CommandLine
 if($cmd -and $cmd -match '(?i)(?:^|\s)run(?:\s|$)' -and ($cmd.IndexOf($main,[StringComparison]::OrdinalIgnoreCase) -ge 0 -or $cmd.IndexOf($probe,[StringComparison]::OrdinalIgnoreCase) -ge 0)) {
   $id=$_.ProcessId
   Stop-Process -Id $id -Force -ErrorAction Stop
   Wait-Process -Id $id -Timeout 8 -ErrorAction SilentlyContinue
   if(Get-Process -Id $id -ErrorAction SilentlyContinue){throw 'Owned sing-box process still running'}
 }
}
# External backends use unique folders under our app data directory.
foreach($engine in @('xray.exe','openvpn.exe')) {
 $owned=if($engine -eq 'xray.exe'){Join-Path $base 'xray-session-'}else{Join-Path $base 'ovpn-session-'}
 Get-CimInstance Win32_Process -Filter "Name='$engine'" | ForEach-Object {
   $cmd=$_.CommandLine
   if($cmd -and $cmd.IndexOf($owned,[StringComparison]::OrdinalIgnoreCase) -ge 0 -and $cmd -match '(?i)(?:--?config)(?:\s|$)') {
     $id=$_.ProcessId
     Stop-Process -Id $id -Force -ErrorAction Stop
     Wait-Process -Id $id -Timeout 8 -ErrorAction SilentlyContinue
     if(Get-Process -Id $id -ErrorAction SilentlyContinue){throw 'Owned external core still running'}
   }
 }
}
""".replace('BASE_PATH', base)
    fail_if(powershell(script, timeout=25), 'Не удалось завершить предыдущий процесс GazyavaVPN')


def tcp_ready(p):
    try:
        with socket.create_connection(('127.0.0.1', p), timeout=.15):
            return True
    except OSError:
        return False


def tun_ready():
    r = powershell("$a=Get-NetIPAddress -InterfaceAlias 'GazyavaVPN' -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object IPAddress -eq '172.19.0.1'; if($a){exit 0}else{exit 1}", timeout=5)
    return r.returncode == 0


def stop_process(proc):
    if proc is None:
        return
    if proc.poll() is None:
        try:
            proc.terminate()
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    else:
        proc.wait()


def await_ports(proc, ports, log, timeout=12, cancel=None, tun=False):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cancel is not None and cancel.is_set():
            raise RuntimeError('Подключение отменено')
        if proc.poll() is not None:
            raise RuntimeError('Ядро завершилось: ' + clean_output(log.read_text('utf-8', 'replace'))[-1600:])
        if all(tcp_ready(p) for p in ports) and (not tun or tun_ready()):
            return
        # Interruptible polling, not a fixed startup delay.
        (cancel or WAIT).wait(.08)
    raise RuntimeError('Ядро не открыло порты или TUN-адаптер: ' + clean_output(log.read_text('utf-8', 'replace'))[-900:])


@contextmanager
def proxy_request(port, url, timeout):
    # Explicit HTTP CONNECT, independent of NO_PROXY and WinINET bypass lists.
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname:
        raise ValueError('Only HTTPS probes are supported')
    connection = http.client.HTTPSConnection('127.0.0.1', port, timeout=timeout, context=ssl.create_default_context())
    connection.set_tunnel(parsed.hostname, parsed.port or 443)
    target = parsed.path or '/'
    if parsed.query:
        target += '?' + parsed.query
    try:
        connection.request('GET', target, headers={'Host': parsed.netloc, 'User-Agent': 'GAZYAVA-VPN/2.4.0', 'Connection': 'close'})
        response = connection.getresponse()
        try:
            if response.status >= 400:
                raise OSError('HTTP %s' % response.status)
            yield response
        finally:
            response.close()
    finally:
        connection.close()


def probe_port(p, timeout=1.5, fallback=False, cancel=None):
    urls = PROBE_URLS if fallback else (PROBE_URL,)
    for url in urls:
        if cancel is not None and cancel.is_set(): return -1
        try:
            t = time.perf_counter()
            with proxy_request(p, url, timeout) as r:
                if r.status != 204:
                    continue
            return max(0, round((time.perf_counter() - t) * 1000))
        except (OSError, ValueError, http.client.HTTPException):
            continue
    return -1


def probe_config(servers, ports):
    cfg = {'log': {'level': 'warn'}, 'dns': {'servers': [{'type': 'local', 'tag': 'local'}], 'final': 'local'},
           'inbounds': [], 'outbounds': [{'type': 'direct', 'tag': 'direct'}],
           'route': {'rules': [], 'final': 'direct', 'auto_detect_interface': True, 'default_domain_resolver': 'local'}}
    for i, (srv, p) in enumerate(zip(servers, ports)):
        inbound, tag = 'probe-in-' + str(i), 'probe-out-' + str(i)
        cfg['inbounds'].append({'type': 'mixed', 'tag': inbound, 'listen': '127.0.0.1', 'listen_port': p})
        add_out(cfg, outbound(srv, tag))
        cfg['route']['rules'].append({'inbound': [inbound], 'outbound': tag})
    return cfg


def free_ports(n):
    sockets = []
    try:
        for _ in range(n):
            s = socket.socket(); s.bind(('127.0.0.1', 0)); sockets.append(s)
        return [s.getsockname()[1] for s in sockets]
    finally:
        for s in sockets:
            s.close()


def ping_all(servers, cancel=None, with_errors=False):
    """Parallel actual HTTPS delay for TCP and UDP protocols, using temporary core(s)."""
    if cancel is not None and cancel.is_set(): return ({},{}) if with_errors else {}
    external = {fingerprint(s):s for s in servers if not s.get('error') and s.get('out',{}).get('type') in ('xhttp','openvpn')}
    unique = {fingerprint(s): s for s in servers if not s.get('error') and fingerprint(s) not in external}
    if external and not unique:
        result={k:-1 for k in external}; errors={k:'Отдельное ядро: массовая проверка пока не поддерживается, подключитесь вручную' for k in external}
        return (result,errors) if with_errors else result
    if not unique:
        return ({}, {}) if with_errors else {}
    executable()
    errors = {}
    def batch(items):
        if not items or (cancel and cancel.is_set()):
            return {}
        proc = None
        failed = None
        with tempfile.TemporaryDirectory(prefix='probe-', dir=DATA) as d:
            folder = Path(d); path = folder / 'probe.json'; log = folder / 'probe.log'
            try:
                ports = free_ports(len(items))
                write_json(path, probe_config(items, ports))
                check_config(path, folder, cancel=cancel)
                if cancel is not None and cancel.is_set(): return {}
                with log.open('wb') as f:
                    proc = subprocess.Popen([executable(), 'run', '-c', str(path), '-D', str(folder)], stdout=f, stderr=f, creationflags=NOWIN)
                await_ports(proc, ports, log, timeout=8, cancel=cancel)
                with ThreadPoolExecutor(max_workers=min(24, len(items))) as pool:
                    futures = [pool.submit(probe_port, p, timeout=1.5, fallback=True, cancel=cancel) for p in ports]
                    pending = set(futures)
                    while pending:
                        if cancel is not None and cancel.is_set():
                            # Closing our own probe core breaks its in-flight proxy sockets.
                            # Never leave temporary sing-box processes running after exit.
                            stop_process(proc); proc = None
                            for f in pending: f.cancel()
                            return {}
                        _, pending = wait(pending, timeout=.1)
                    return {fingerprint(s): f.result() for s, f in zip(items, futures)}
            except Exception as e:
                failed = str(e)
            finally:
                stop_process(proc)
        if cancel and cancel.is_set():
            return {}
        if len(items) == 1:
            errors[fingerprint(items[0])] = failed or 'Ошибка ядра при проверке'
            return {fingerprint(items[0]): -1}
        mid = len(items)//2
        return {**batch(items[:mid]), **batch(items[mid:])}
    result = {}
    items = list(unique.values())
    with ThreadPoolExecutor(max_workers=2) as pool:
        for part in pool.map(batch, [items[i:i+24] for i in range(0, len(items), 24)]):
            result.update(part)
    if cancel is not None and cancel.is_set(): return ({},{}) if with_errors else {}
    for k in external: result[k]=-1; errors[k]='Отдельное ядро: массовая проверка пока не поддерживается, подключитесь вручную'
    return (result, errors) if with_errors else result


def ping(srv):
    return ping_all([srv]).get(fingerprint(srv), -1)


class Core:
    def __init__(self):
        self.proc = None
        self.xray_proc = None
        self.native_vpn = None
        self.xray_dir = None
        self.secret = ''
        self.lock = threading.RLock()
        self.proxy_owned = False
        self.cancel = threading.Event()
        self.generation = 0

    def alive(self):
        if self.native_vpn is not None: return self.native_vpn.alive()
        p = self.proc
        return p is not None and p.poll() is None and (self.xray_proc is None or self.xray_proc.poll() is None)

    def start(self, srv, tun, bypass_ru, ads=False, direct=(), dns_choice='Cloudflare UDP'):
        with self.lock:
            self._stop()
            if self.cancel.is_set():
                raise RuntimeError('Подключение отменено')
            if srv.get('out',{}).get('type')=='openvpn':
                if not tun: raise RuntimeError('OpenVPN: переключите режим на TUN')
                if bypass_ru or ads or direct: raise RuntimeError('OpenVPN: отключите обход доменов и блокировку рекламы; маршрутизацией управляет OpenVPN')
                from openvpn_backend import Session
                self.native_vpn=Session(DATA,LOG,NOWIN)
                try:
                    self.native_vpn.start(srv['out'],self.cancel,srv.get('_ovpn_credentials'))
                    self.generation+=1; return self.generation
                except Exception:
                    self._stop(); raise
            if tcp_ready(PORT) or tcp_ready(API):
                raise RuntimeError('Локальный порт занят (20808/20909). Закройте другой клиент.')
            self.secret = secrets.token_hex(24)
            if srv.get('out',{}).get('type')=='xhttp':
                if tun: raise RuntimeError('XHTTP: пока поддерживается только системный прокси; переключите режим в настройках.')
                try:
                    srv = self.start_xray(srv)
                    return self.start_bridge(srv, bypass_ru, ads, direct, dns_choice)
                except Exception:
                    self._stop(); raise
            cfg = build_config(srv, tun, bypass_ru, self.secret, ads, direct, dns_choice)
            # Retry a failed UDP-DNS session with encrypted TCP DNS, never with direct DNS.
            # Keep protocol credentials, TLS verification, route rules and user-selected provider.
            attempts = [cfg]
            if cfg['dns']['servers'][0]['type'] == 'udp':
                attempts.append(build_config(srv, tun, bypass_ru, self.secret, ads, direct, dns_choice, force_doh=True))
            failures = []
            for i, cfg in enumerate(attempts):
                if self.cancel.is_set():
                    raise RuntimeError('Подключение отменено')
                write_json(CONFIG, cfg)
                check_config(CONFIG, cancel=self.cancel)  # malformed configs must never start
                if self.cancel.is_set():
                    raise RuntimeError('Подключение отменено')
                try:
                    with LOG.open('wb') as f:
                        self.proc = subprocess.Popen([executable(), 'run', '-c', str(CONFIG), '-D', str(DATA)], stdout=f, stderr=f, creationflags=NOWIN)
                    await_ports(self.proc, [PORT, API], LOG, timeout=20, cancel=self.cancel, tun=tun)
                    with self.api('/version', timeout=3) as response:
                        response.read(4096)
                    if probe_port(PORT, timeout=5, fallback=True, cancel=self.cancel) < 0:
                        raise RuntimeError('Сервер не отвечает на контрольный HTTPS-запрос')
                    if self.cancel.is_set():
                        raise RuntimeError('Подключение отменено')
                    if not tun:
                        self.proxy_owned = True
                        system_proxy(True)
                    self.generation += 1
                    return self.generation
                except Exception as e:
                    tail = ''
                    try:
                        tail = clean_output(LOG.read_text('utf-8', 'replace'))
                        # Last error lines, rather than routine request logs.
                        lines = [line for line in tail.splitlines() if re.search(r'(?i)\b(error|fatal|warn)\b', line)]
                        tail = '\n'.join(lines[-5:])[-1000:]
                    except OSError:
                        pass
                    failures.append(cfg['dns']['servers'][0]['type'].upper() + ': ' + str(e) + ('\n' + tail if tail else ''))
                    self._stop()
                    if self.cancel.is_set():
                        raise RuntimeError('Подключение отменено') from None
                    # Only retry a connectivity/startup problem; do not repeat system proxy failures.
                    if not i and 'контрольный HTTPS-запрос' in str(e) and len(attempts) > 1:
                        continue
                    raise RuntimeError('\n\n'.join(failures)) from None
            raise RuntimeError('\n\n'.join(failures))

    def start_xray(self,srv):
        from xray_backend import config
        exe=RES/'xray.exe'
        if not exe.is_file(): raise RuntimeError('Xray: установите xray.exe рядом с исходниками или пересоберите приложение с ним.')
        self.xray_dir=tempfile.TemporaryDirectory(prefix='xray-session-',dir=DATA)
        folder=Path(self.xray_dir.name); path=folder/'config.json'; log=folder/'xray.log'
        port=free_ports(1)[0]; user=secrets.token_hex(12); password=secrets.token_hex(24)
        write_json(path,config(srv['out'],port,user,password))
        result=run(str(exe),'run','-test','-config',str(path),timeout=15)
        fail_if(result,'Xray: конфигурация не прошла проверку')
        if self.cancel.is_set(): raise RuntimeError('Подключение отменено')
        with log.open('wb') as f: self.xray_proc=subprocess.Popen([str(exe),'run','-config',str(path)],stdout=f,stderr=f,creationflags=NOWIN)
        await_ports(self.xray_proc,[port],log,cancel=self.cancel)
        return {'name':srv['name'],'out':{'type':'socks','server':'127.0.0.1','server_port':port,'version':'5','username':user,'password':password}}

    def start_bridge(self,srv,bypass_ru,ads,direct,dns_choice):
        cfg=build_config(srv,False,bypass_ru,self.secret,ads,direct,dns_choice,force_doh=True)
        write_json(CONFIG,cfg); check_config(CONFIG,cancel=self.cancel)
        if self.cancel.is_set(): raise RuntimeError('Подключение отменено')
        with LOG.open('wb') as f: self.proc=subprocess.Popen([executable(),'run','-c',str(CONFIG),'-D',str(DATA)],stdout=f,stderr=f,creationflags=NOWIN)
        await_ports(self.proc,[PORT,API],LOG,cancel=self.cancel)
        if probe_port(PORT,timeout=5,fallback=True,cancel=self.cancel)<0: raise RuntimeError('XHTTP: сервер не прошёл контрольный HTTPS-запрос')
        if self.cancel.is_set(): raise RuntimeError('Подключение отменено')
        self.proxy_owned=True; system_proxy(True); self.generation+=1; return self.generation

    def api(self, path, secret=None, timeout=10):
        req = urllib.request.Request(f'http://127.0.0.1:{API}{path}', headers={'Authorization': 'Bearer ' + (secret or self.secret)})
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout)

    def healthy(self):
        if self.native_vpn is not None: return self.native_vpn.alive()
        return self.alive() and probe_port(PORT, timeout=4, fallback=True) >= 0

    def traffic(self, callback, generation=None):
        generation = self.generation if generation is None else generation
        native=self.native_vpn
        if native is not None:
            seq,last=native.management.snapshot()
            while native.alive() and generation==self.generation:
                WAIT.wait(.2); n,counts=native.management.snapshot()
                if n!=seq and generation==self.generation:
                    callback(max(0,counts[0]-last[0]),max(0,counts[1]-last[1])); seq,last=n,counts
            return
        secret = self.secret
        try:
            while self.alive() and generation == self.generation:
                try:
                    with self.api('/traffic', secret=secret, timeout=5) as response:
                        for line in response:
                            if generation != self.generation:
                                return
                            d = json.loads(line)
                            callback(max(0, int(d['down'])), max(0, int(d['up'])))
                except (OSError, ValueError, KeyError):
                    if generation != self.generation:
                        return
                    callback(0, 0)
                    WAIT.wait(.5)
        except Exception:
            if generation == self.generation:
                callback(0, 0)

    def _stop(self):
        self.generation += 1
        if self.native_vpn is not None:
            self.native_vpn.stop(); self.native_vpn=None
        # Keep the handle and owned proxy if Windows could not terminate the core.
        stop_process(self.proc)
        self.proc = None
        stop_process(self.xray_proc); self.xray_proc=None
        if self.xray_dir is not None:
            self.xray_dir.cleanup(); self.xray_dir=None
        if self.proxy_owned or PROXY_BACKUP.exists():
            system_proxy(False)
            self.proxy_owned = False

    def stop(self):
        self.cancel.set()
        with self.lock:
            self._stop()
