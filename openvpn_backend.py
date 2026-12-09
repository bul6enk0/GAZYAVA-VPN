"""Restricted OpenVPN client profiles and password-protected management lifecycle.
The official Windows OpenVPN installer must already be installed with a TUN driver.
Never pass imported profile directives to an elevated process without validation.
"""
import os
import re
import secrets
import shlex
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

# Explicit allowlist, not a blacklist of known scripting directives.
FLAGS = {'client','tls-client','pull','nobind','persist-key','persist-tun','remote-random',
         'remote-random-hostname','auth-nocache','float','auth-user-pass','fast-io','mute-replay-warnings'}
ARGS = {'proto':(1,1),'remote':(1,3),'port':(1,1),'rport':(1,1),'resolv-retry':(1,1),
        'connect-retry':(1,2),'connect-retry-max':(1,1),'connect-timeout':(1,1),
        'auth':(1,1),'cipher':(1,1),'data-ciphers':(1,1),'data-ciphers-fallback':(1,1),
        'tls-version-min':(1,2),'tls-cipher':(1,1),'tls-ciphersuites':(1,1),
        'key-direction':(1,1),'verb':(1,1),'mute':(1,1),'reneg-sec':(1,1),
        'explicit-exit-notify':(0,1),'tun-mtu':(1,1),'mssfix':(0,2),'fragment':(1,2),
        'sndbuf':(1,1),'rcvbuf':(1,1),'verify-x509-name':(1,2),'peer-fingerprint':(1,1),
        'ping':(1,1),'ping-restart':(1,1),'ping-exit':(1,1),'keepalive':(2,2),
        'topology':(1,1),'auth-retry':(1,1),'route-delay':(1,2),'allow-compression':(1,1),
        'dhcp-option':(2,2)}
INLINE = {'ca','cert','key','tls-auth','tls-crypt','tls-crypt-v2','extra-certs','peer-fingerprint','auth-user-pass'}


def quoted(value):
    value=str(value)
    if any(ord(c)<32 or ord(c)==127 for c in value): raise ValueError('OpenVPN: недопустимый символ')
    return '"'+value.replace('\\','\\\\').replace('"','\\"')+'"'


def normalize(text):
    if not isinstance(text,str) or len(text)>2*1024*1024: raise ValueError('OpenVPN: слишком большой профиль')
    result=[]; blocks=set(); current=None; payload=[]; remotes=[]; auth_prompt=False; has_auth=False
    for raw in text.lstrip('\ufeff').splitlines():
        line=raw.strip()
        if any(ord(c)<32 and c!='\t' for c in raw) or '\x7f' in raw: raise ValueError('OpenVPN: недопустимый символ в профиле')
        if current:
            if line==f'</{current}>':
                if not payload: raise ValueError('OpenVPN: пустой блок '+current)
                if current=='key' and any('ENCRYPTED' in p.upper() for p in payload): raise ValueError('OpenVPN: зашифрованный приватный ключ пока не поддерживается')
                if current=='auth-user-pass':
                    if len(payload)!=2 or not all(payload): raise ValueError('OpenVPN: встроенная авторизация требует две строки')
                    has_auth=True
                result.extend([f'<{current}>',*payload,f'</{current}>']); blocks.add(current); current=None; payload=[]
            elif line.startswith('<') or '\x00' in line: raise ValueError('OpenVPN: вложенные блоки не поддерживаются')
            else: payload.append(raw.strip())
            continue
        if not line or line.startswith(('#',';')): continue
        if line.startswith('<'):
            match=re.fullmatch(r'<([a-z-]+)>',line)
            if not match or match[1] not in INLINE or match[1] in blocks: raise ValueError('OpenVPN: неподдерживаемый inline-блок')
            current=match[1]; payload=[]; continue
        if line.endswith('\\'): raise ValueError('OpenVPN: переносы директив не поддерживаются')
        try: tokens=shlex.split(line,comments=True,posix=True)
        except ValueError: raise ValueError('OpenVPN: некорректная строка профиля') from None
        if not tokens: continue
        key=tokens[0].removeprefix('--').lower(); args=tokens[1:]
        if key in ('dev','dev-type'):
            if args!=['tun']: raise ValueError('OpenVPN: поддерживается только TUN')
            continue
        if key=='remote-cert-tls':
            if args!=['server']: raise ValueError('OpenVPN: требуется проверка сертификата сервера')
            continue
        # All routes, IPv6 policy and DNS protection are owned by this application.
        if key in ('redirect-gateway','redirect-private'):
            if any(a not in ('def1','ipv6','!ipv4') for a in args): raise ValueError('OpenVPN: нестандартная маршрутизация пока не поддерживается')
            continue
        if key=='block-outside-dns':
            if args: raise ValueError('OpenVPN: неверный block-outside-dns')
            continue
        if key in FLAGS:
            if args: raise ValueError('OpenVPN: внешние файлы/аргументы не поддерживаются для '+key)
            if key=='auth-user-pass': auth_prompt=True
            if key in ('client','tls-client','pull'): continue
        elif key in ARGS:
            low,high=ARGS[key]
            if not low<=len(args)<=high: raise ValueError('OpenVPN: неверные аргументы '+key)
            if key=='remote':
                if not re.fullmatch(r'[A-Za-z0-9._:\-]+',args[0]): raise ValueError('OpenVPN: неверный адрес remote')
                if len(args)>1 and (not args[1].isdigit() or not 1<=int(args[1])<=65535): raise ValueError('OpenVPN: неверный порт')
                remotes.append(args[0])
            if key=='proto' and args[0] not in ('udp','udp4','udp6','tcp','tcp-client','tcp4-client','tcp6-client'): raise ValueError('OpenVPN: неверный клиентский proto')
            if key=='allow-compression' and args!=['no']: raise ValueError('OpenVPN: небезопасное сжатие запрещено')
            if key=='dhcp-option':
                if args[0] not in ('DNS','DNS6'): raise ValueError('OpenVPN: поддерживаются только DNS dhcp-option')
                import ipaddress
                ipaddress.ip_address(args[1])
        else:
            raise ValueError('OpenVPN: неподдерживаемая директива '+re.sub(r'[^a-z0-9-]','?',key)[:40])
        result.append(' '.join([key,*map(quoted,args)]))
    if current: raise ValueError('OpenVPN: незакрытый блок '+current)
    if not remotes: raise ValueError('OpenVPN: отсутствует remote')
    if 'ca' not in blocks and 'peer-fingerprint' not in blocks and not any(x.startswith('peer-fingerprint ') for x in result):
        raise ValueError('OpenVPN: требуется встроенный CA или peer-fingerprint')
    if auth_prompt and has_auth: raise ValueError('OpenVPN: дублирующаяся авторизация')
    return {'type':'openvpn','server':remotes[0],'profile':'\n'.join(result)+'\n','requires_auth':auth_prompt}


def find_executable():
    # Never resolve an elevated OpenVPN executable from PATH or arbitrary profiles.
    candidates=[]
    for key in ('ProgramW6432','ProgramFiles'):
        if os.environ.get(key): candidates.append(Path(os.environ[key])/'OpenVPN'/'bin'/'openvpn.exe')
    for p in candidates:
        if p.is_file(): return p
    raise RuntimeError('OpenVPN: установите официальный OpenVPN Community Edition (Windows) с драйвером TUN.')


class Management:
    def __init__(self):
        self.state='CONNECTING'; self.error=''; self.count=(0,0); self.seq=0; self.ready=threading.Event(); self.closed=threading.Event(); self.lock=threading.Lock()
    def line(self,line):
        if line.startswith('>STATE:'):
            parts=line[7:].split(','); self.state=parts[1] if len(parts)>1 else 'UNKNOWN'
            if self.state=='CONNECTED': self.ready.set()
            if self.state=='EXITING': self.closed.set()
        elif line.startswith('>BYTECOUNT:'):
            try:
                a,b=map(int,line[11:].split(',')[:2])
                with self.lock: self.count=(max(0,a),max(0,b)); self.seq+=1
            except (ValueError,TypeError): pass
        elif line.startswith('>FATAL:') or line.startswith('>PASSWORD:Verification Failed'):
            self.error='OpenVPN: ошибка авторизации или запуска'; self.ready.set()
    def snapshot(self):
        with self.lock: return self.seq,self.count


class Session:
    def __init__(self,data,log,nowin=0):
        self.data=Path(data); self.log=Path(log); self.nowin=nowin; self.proc=None; self.sock=None; self.folder=None; self.reader=None
        self.management=Management(); self.write_lock=threading.Lock(); self.credentials=None
    def send(self,*commands):
        with self.write_lock:
            if self.sock is None: raise OSError('OpenVPN management disconnected')
            self.sock.sendall(('\n'.join(commands)+'\n').encode('utf-8'))
    def start(self,out,cancel,credentials=None):
        if os.name!='nt': raise RuntimeError('OpenVPN: только Windows')
        profile=normalize(out['profile']); exe=find_executable(); self.credentials=credentials
        if profile['requires_auth'] and not credentials: raise RuntimeError('OpenVPN: необходимы логин и пароль')
        self.folder=tempfile.TemporaryDirectory(prefix='ovpn-session-',dir=self.data); folder=Path(self.folder.name)
        conf=folder/'client.ovpn'; conf.write_text(profile['profile'],encoding='utf-8'); password=secrets.token_urlsafe(32); pw=folder/'management.txt'; pw.write_text(password+'\n',encoding='ascii')
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1',0)); port=reserve.getsockname()[1]
        args=[str(exe),'--config',str(conf),'--client','--dev','tun','--remote-cert-tls','server','--script-security','1',
              '--management','127.0.0.1',str(port),str(pw),'--management-hold','--management-query-passwords','--management-signal','--remap-usr1','SIGTERM',
              '--redirect-gateway','def1','ipv6','--ifconfig-ipv6','fd15:53b6:dead::2/64','fd15:53b6:dead::1','--block-ipv6','--disable-dco','--block-outside-dns',
              '--pull-filter','ignore','redirect-gateway','--pull-filter','ignore','ifconfig-ipv6','--pull-filter','ignore','route-ipv6','--allow-compression','no','--verb','3']
        with self.log.open('wb') as f: self.proc=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=f,stderr=f,creationflags=self.nowin,cwd=str(folder))
        deadline=time.monotonic()+12
        while time.monotonic()<deadline and self.proc.poll() is None and not cancel.is_set():
            try: self.sock=socket.create_connection(('127.0.0.1',port),timeout=.5); break
            except OSError: cancel.wait(.15)
        if not self.sock: raise RuntimeError('OpenVPN: management не запустился. Проверьте драйвер и лог ядра.')
        self.sock.settimeout(.5); initial=b''; deadline=time.monotonic()+5
        while b'ENTER PASSWORD:' not in initial and time.monotonic()<deadline and not cancel.is_set():
            try:
                chunk=self.sock.recv(4096)
                if not chunk: break
                initial+=chunk
                if len(initial)>65536: break
            except socket.timeout: pass
        if b'ENTER PASSWORD:' not in initial: raise RuntimeError('OpenVPN: management не запросил пароль')
        self.send(password); self.send('state on','bytecount 1','hold off','hold release')
        self.reader=threading.Thread(target=self.read_loop,daemon=True); self.reader.start()
        deadline=time.monotonic()+35
        while time.monotonic()<deadline and not cancel.is_set() and self.proc.poll() is None:
            if self.management.error: raise RuntimeError(self.management.error)
            if self.management.state=='CONNECTED': return
            if self.management.closed.is_set(): break
            cancel.wait(.1)
        if cancel.is_set(): raise RuntimeError('Подключение отменено')
        raise RuntimeError('OpenVPN: соединение не установлено. Проверьте сертификаты, пароль и лог.')
    def read_loop(self):
        buf=b''
        try:
            while self.sock is not None:
                try: part=self.sock.recv(8192)
                except socket.timeout: continue
                if not part: break
                buf+=part
                if len(buf)>256*1024: break
                while b'\n' in buf:
                    raw,buf=buf.split(b'\n',1); line=raw.decode('utf-8','replace').strip()
                    if line.startswith('>PASSWORD:Need'):
                        if "'Auth'" in line and self.credentials:
                            user,password=self.credentials
                            self.send('username "Auth" '+quoted(user),'password "Auth" '+quoted(password))
                        else: self.management.error='OpenVPN: требуется неподдерживаемый пароль ключа или дополнительная авторизация'; self.management.ready.set()
                    self.management.line(line)
        except (OSError,ValueError,AttributeError): pass
        finally: self.management.closed.set()
    def alive(self):
        return self.proc is not None and self.proc.poll() is None and not self.management.closed.is_set() and self.management.state=='CONNECTED'
    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            try: self.send('signal SIGTERM')
            except OSError: pass
            try: self.proc.wait(timeout=7)
            except subprocess.TimeoutExpired:
                if self.sock is not None:
                    try: self.sock.shutdown(socket.SHUT_RDWR)
                    except OSError: pass
                    self.sock.close(); self.sock=None
                try: self.proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    self.proc.terminate(); self.proc.wait(timeout=5)
                    # No claim of route cleanup after forced termination.
                    raise RuntimeError('OpenVPN завершён принудительно; проверьте сетевые маршруты Windows.')
        if self.sock is not None:
            self.sock.close(); self.sock=None
        if self.reader is not None: self.reader.join(timeout=1); self.reader=None
        if self.folder is not None: self.folder.cleanup(); self.folder=None
        self.credentials=None; self.proc=None; self.management.closed.set()
