"""Download the pinned official Windows Xray binary, validating its release digest."""
import hashlib
import json
import re
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = '26.10.21'
ROOT = Path(__file__).resolve().parent
ASSET = 'Xray-windows-64.zip'


def fetch(url, limit):
    req = urllib.request.Request(url, headers={'User-Agent':'GAZYAVA-build/2.4.0'})
    with urllib.request.urlopen(req, timeout=90) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Xray release asset exceeds size limit')
    return data


def install():
    info = json.loads(fetch(f'https://api.github.com/repos/XTLS/Xray-core/releases/tags/v{VERSION}', 4*1024*1024))
    assets = {x['name']: x for x in info['assets']}
    asset = assets[ASSET]
    digest = asset.get('digest') or ''
    if not re.fullmatch(r'sha256:[a-fA-F0-9]{64}', digest):
        content = fetch(assets[ASSET+'.dgst']['browser_download_url'], 65536).decode('ascii')
        lines = [line for line in content.splitlines() if 'SHA256' in line.upper() or 'SHA-256' in line.upper()]
        match = re.search(r'\b[a-fA-F0-9]{64}\b', '\n'.join(lines))
        if not match:
            raise ValueError('Xray SHA256 unavailable; refusing unverified download')
        digest = 'sha256:'+match[0]
    data = fetch(asset['browser_download_url'], 100*1024*1024)
    if 'sha256:'+hashlib.sha256(data).hexdigest() != digest.lower():
        raise ValueError('Xray SHA256 mismatch')
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        archive = Path(folder)/'xray.zip'; archive.write_bytes(data)
        with zipfile.ZipFile(archive) as z:
            name = next(n for n in z.namelist() if n.lower()=='xray.exe')
            if z.getinfo(name).file_size > 150*1024*1024:
                raise ValueError('Xray executable exceeds size limit')
            with z.open(name) as source, open(Path(folder)/'xray.exe','wb') as target:
                shutil.copyfileobj(source,target)
            for n in z.namelist():
                if n.lower() in ('license','license.txt','notice','notice.txt'):
                    (ROOT/('XRAY-'+n.upper()+('.txt' if '.' not in n else ''))).write_bytes(z.read(n))
        (Path(folder)/'xray.exe').replace(ROOT/'xray.exe')
    print('Verified Xray', VERSION)


if __name__ == '__main__':
    install()
