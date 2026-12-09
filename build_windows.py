"""Prepare pinned Windows cores and package the AMD64 desktop client."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / 'build' / 'vendor'
PACKAGES = (
    ('sing-box', 'https://github.com/SagerNet/sing-box/releases/download/v1.12.12/sing-box-1.12.12-windows-amd64.zip',
     '352c69526b76cd199539c0e02b4042d1acc109cde3a0a671a40af4e24290faa4'),
    ('xray', 'https://github.com/XTLS/Xray-core/releases/download/v26.11.9/Xray-windows-64.zip',
     '1262522266337b824f07beb8e1375786b437683b3890105469088f8e17e0a69d'),
)


def prepare_core(package):
    name, url, digest = package
    folder = CACHE / name
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / 'release.zip'
    if not archive.exists() or hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        with urllib.request.urlopen(url, timeout=90) as response, archive.open('wb') as target:
            shutil.copyfileobj(response, target)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError(f'Неверная контрольная сумма архива {name}')
    with zipfile.ZipFile(archive) as source:
        for member in source.namelist():
            filename = Path(member).name
            if filename.lower() in (name+'.exe', 'wintun.dll', 'license', 'license.txt'):
                (folder / filename.lower()).write_bytes(source.read(member))
    if not (folder / (name+'.exe')).is_file():
        raise FileNotFoundError(name+'.exe')


def flag(country):
    file = CACHE / 'flags' / (country+'.png')
    if not file.exists():
        try:
            with urllib.request.urlopen('https://flagcdn.com/w80/'+country+'.png', timeout=10) as response:
                file.write_bytes(response.read())
        except OSError:
            pass  # The UI also renders its own flag fallback.


def prepare():
    from PIL import Image
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(prepare_core, PACKAGES))
    (CACHE / 'flags').mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(flag, 'de nl fi se us gb fr pl tr kz ru ch at lv lt ee jp sg hk ae ca es it cz am ge vn kg'.split()))
    (CACHE / 'flags' / 'README.txt').write_text('Flag images from flagcdn.com', encoding='utf-8')
    Image.open(ROOT / 'logo.png').convert('RGBA').save(CACHE / 'logo.ico',
            sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])


def build():
    if sys.platform != 'win32':
        raise RuntimeError('Для сборки требуется Windows Python x64.')
    cmd = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--noconsole',
           '--uac-admin', '--name', 'GAZYAVA_VPN', '--icon', str(CACHE / 'logo.ico'),
           '--add-data', 'logo.png;.', '--add-data', 'assets;assets',
           '--add-data', str(CACHE / 'flags')+';flags']
    for name, _, _ in PACKAGES:
        for file in sorted((CACHE / name).iterdir()):
            if file.suffix in ('.exe','.dll'):
                cmd.extend(['--add-binary', str(file)+';.'])
            elif file.name.startswith('license'):
                cmd.extend(['--add-data', str(file)+';licenses/'+name])
    subprocess.run(cmd + ['main.py'], cwd=ROOT, check=True)


if __name__ == '__main__':
    if '--prepared' not in sys.argv:
        prepare()
    if '--prepare-only' not in sys.argv:
        build()
