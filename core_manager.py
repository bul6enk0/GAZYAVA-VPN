import ctypes, json, secrets, socket, subprocess, sys, time, urllib.request, winreg
from pathlib import Path
from database import DATA

RES = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
NOWIN = subprocess.CREATE_NO_WINDOW
INET = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
PORT, API = 20808, 20909

def run(*cmd):
    return subprocess.run(cmd, creationflags=NOWIN, capture_output=True).returncode

def build_config(srv, tun, bypass_ru, secret, ads=False, direct=()):
    out = {**srv["out"], "tag": "proxy"}
    out.pop("domain_resolver", None); out.pop("detour", None)
    rules = [{"action": "sniff"}, {"protocol": "dns", "action": "hijack-dns"},
             {"ip_is_private": True, "outbound": "direct"}]
    dns = {"servers": [{"type": "https", "tag": "remote", "server": "1.1.1.1", "detour": "proxy"},
                       {"type": "local", "tag": "local"}], "final": "remote", "strategy": "ipv4_only"}
    if bypass_ru:
        ru = [".ru", ".su", ".xn--p1ai"]
        rules.append({"domain_suffix": ru, "outbound": "direct"})
        dns["rules"] = [{"domain_suffix": ru, "server": "local"}]
    if direct: rules.append({"domain_suffix": list(direct), "outbound": "direct"})
    if ads: rules.append({"rule_set": "ads", "action": "reject"})
    inbounds = [{"type": "mixed", "listen": "127.0.0.1", "listen_port": PORT}]
    if tun:
        inbounds.append({"type": "tun", "address": ["172.19.0.1/30", "fdfe:dcba:9876::1/126"],
                         "auto_route": True, "strict_route": True, "stack": "mixed"})
    cfg = {"log": {"level": "warn"}, "dns": dns, "inbounds": inbounds,
           "outbounds": [{"type": "direct", "tag": "direct"}],
           "route": {"rules": rules, "final": "proxy", "auto_detect_interface": True,
                     "default_domain_resolver": "local"},
           "experimental": {"clash_api": {"external_controller": f"127.0.0.1:{API}", "secret": secret}}}
    if ads: cfg["route"]["rule_set"] = [{"type": "remote", "tag": "ads", "format": "binary", "download_detour": "proxy",
        "url": "https://raw.githubusercontent.com/SagerNet/sing-geosite/rule-set/geosite-category-ads-all.srs"}]
    if out["type"] == "wireguard": cfg["endpoints"] = [out]
    else: cfg["outbounds"].insert(0, out)
    return cfg

def system_proxy(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INET, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "ProxyEnable", 0, winreg.REG_DWORD, int(on))
        if on:
            winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, f"127.0.0.1:{PORT}")
            winreg.SetValueEx(k, "ProxyOverride", 0, winreg.REG_SZ, "localhost;127.*;10.*;192.168.*;<local>")
    for option in (39, 37):  # сообщить Windows об изменении
        ctypes.windll.wininet.InternetSetOptionW(0, option, 0, 0)

def firewall(block):
    run("netsh", "advfirewall", "set", "allprofiles", "firewallpolicy",
        "blockinbound," + ("blockoutbound" if block else "allowoutbound"))

def autostart(on):
    if not on: return run("schtasks", "/delete", "/tn", "GazyavaVPN", "/f")
    exe = f'"{sys.executable}"' + ("" if getattr(sys, "frozen", False) else f' "{RES / "main.py"}"')
    return run("schtasks", "/create", "/tn", "GazyavaVPN", "/tr", exe, "/sc", "onlogon", "/rl", "highest", "/f")

def ping(srv):
    o = srv["out"]
    if o["type"] in ("hysteria2", "tuic", "wireguard"): return None  # UDP: TCP-пинг неприменим
    try:
        t = time.perf_counter()
        socket.create_connection((o["server"], o["server_port"]), 3).close()
        return int((time.perf_counter() - t) * 1000)
    except OSError:
        return -1

class Core:
    proc = None

    def start(self, srv, tun, bypass_ru, ads=False, direct=()):
        self.stop()
        self.secret = secrets.token_hex(16)
        path = DATA / "config.json"
        path.write_text(json.dumps(build_config(srv, tun, bypass_ru, self.secret)), "utf-8")
        log = DATA / "core.log"
        with open(log, "wb") as f:
            self.proc = subprocess.Popen([str(RES / "sing-box.exe"), "run", "-c", str(path), "-D", str(DATA)],
                                         stdout=f, stderr=f, creationflags=NOWIN)
        time.sleep(2)
        if not self.alive():
            self.proc = None
            raise RuntimeError(log.read_text("utf-8", "replace")[-600:])
        try:  # реальная проверка: URL-запрос через выбранный сервер
            self.api("/proxies/proxy/delay?timeout=6000&url=https://www.gstatic.com/generate_204").read()
        except Exception:
            self.stop()
            raise RuntimeError("Сервер не отвечает. Выберите другой.")
        if not tun: system_proxy(True)

    def api(self, path):
        req = urllib.request.Request(f"http://127.0.0.1:{API}{path}", headers={"Authorization": "Bearer " + self.secret})
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10)

    def traffic(self, callback):
        try:
            for line in self.api("/traffic"):
                d = json.loads(line)
                callback(d["down"], d["up"])
        except Exception:
            pass  # поток закрывается при отключении

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self, keep_proxy=False):
        if self.proc:
            self.proc.terminate()
            self.proc = None
            if not keep_proxy: system_proxy(False)
