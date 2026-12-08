import hashlib, json, os, subprocess, sys, urllib.request
from pathlib import Path

VERSION = "2.1.0"   # увеличивайте перед каждой новой сборкой
REPO = "bul6enk0/GAZYAVA-VPN"           # ваш публичный репозиторий: "ник/название"

def num(v): return tuple(int(x) for x in v.lstrip("v").split("."))

def check():
    if not REPO or not getattr(sys, "frozen", False): return None
    with urllib.request.urlopen(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=15) as r:
        j = json.load(r)
    if num(j["tag_name"]) <= num(VERSION): return None
    a = next(a for a in j["assets"] if a["name"] == "GAZYAVA_VPN.exe")
    return j["tag_name"], a["browser_download_url"], a.get("digest"), j.get("body") or ""

def download(url, digest):
    with urllib.request.urlopen(url, timeout=300) as r: data = r.read()
    if digest != "sha256:" + hashlib.sha256(data).hexdigest():
        raise ValueError("Контрольная сумма не совпала, обновление отменено")
    new = Path(sys.executable).with_suffix(".new")
    new.write_bytes(data)
    return new

def cleanup():
    try: Path(sys.executable).with_suffix(".old").unlink(missing_ok=True)
    except OSError: pass

def apply(new):
    exe = Path(sys.executable)
    cleanup()
    exe.rename(exe.with_suffix(".old"))
    new.rename(exe)
    subprocess.Popen([str(exe)], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
