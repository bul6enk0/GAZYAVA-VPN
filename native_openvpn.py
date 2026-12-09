"""An owned OpenVPN Community client with graceful Windows service-event shutdown."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.request
import uuid


class NativeOpenVPN:
    def __init__(self, data):
        self.data = data
        self.proc = None
        self.temp = None
        self.event = None

    def start(self, profile, auth, cancel):
        binary = Path(os.environ.get('ProgramW6432') or os.environ.get('ProgramFiles', 'C:/Program Files')) / 'OpenVPN/bin/openvpn.exe'
        if not binary.is_file():
            raise RuntimeError('Установите OpenVPN Community 2.6 или новее с сетевым драйвером для Windows.')
        self.temp = tempfile.TemporaryDirectory(prefix='openvpn-', dir=self.data)
        folder = Path(self.temp.name)
        cfg = folder / 'client.ovpn'
        self.status = folder / 'status.txt'
        if 'auth-user-pass' in profile.splitlines():
            if not auth or any(not v or any(c in v for c in '\x00\r\n') for v in auth):
                raise ValueError('OpenVPN: выберите профиль вручную и введите логин и пароль')
            credentials = folder / 'credentials.txt'
            credentials.write_text('\n'.join(auth) + '\n', encoding='utf-8')
            profile = '\n'.join('auth-user-pass credentials.txt' if line == 'auth-user-pass' else line
                                for line in profile.splitlines()) + '\n'
        cfg.write_text(profile, encoding='utf-8')
        name = 'GazyavaVPN' + uuid.uuid4().hex
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateEventW.restype = wintypes.HANDLE
        kernel.SetEvent.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel = kernel
        self.event = kernel.CreateEventW(None, True, False, name)
        if not self.event:
            raise ctypes.WinError(ctypes.get_last_error())
        log = folder / 'openvpn.log'
        args = [str(binary), '--config', str(cfg), '--service', name, '0', '--script-security', '1',
                '--remote-cert-tls', 'server', '--redirect-gateway', 'def1', 'ipv6', '--block-outside-dns',
                '--remap-usr1', 'SIGTERM', '--auth-retry', 'none', '--auth-nocache', '--verb', '3',
                '--status', str(self.status), '1', '--log', str(log)]
        self.proc = subprocess.Popen(args, cwd=folder, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
        deadline = time.monotonic() + 40
        offset = 0
        tail = b''
        while not cancel.wait(.15):
            if self.proc.poll() is not None:
                raise RuntimeError('OpenVPN завершился. Проверьте драйвер, сертификаты и данные входа.')
            if time.monotonic() >= deadline:
                raise RuntimeError('OpenVPN: превышено время установки туннеля')
            if log.exists():
                with log.open('rb') as stream:
                    stream.seek(offset)
                    tail += stream.read(65536)
                    offset = stream.tell()
                if b'Initialization Sequence Completed' in tail:
                    return self.proc
                tail = tail[-64:]
        raise RuntimeError('Подключение отменено')

    def healthy(self):
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open('https://www.gstatic.com/generate_204', timeout=4) as response:
                return response.status == 204
        except OSError:
            return False

    def traffic(self, callback, cancel):
        previous = None
        while self.proc and self.proc.poll() is None and not cancel.wait(1):
            try:
                values = dict(line.split(',', 1) for line in self.status.read_text('utf-8').splitlines() if ',' in line)
                current = (int(values['TUN/TAP write bytes']), int(values['TUN/TAP read bytes']))
            except (OSError, KeyError, ValueError):
                continue
            if previous:
                callback(*(max(0, a-b) for a,b in zip(current, previous)))
            previous = current

    def close(self):
        if self.event:
            self.kernel.SetEvent(self.event)
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                self.proc.wait(timeout=5)
        if self.event:
            self.kernel.CloseHandle(self.event)
            self.event = None
        if self.temp:
            self.temp.cleanup()
            self.temp = None
