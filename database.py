"""SQLite storage compatible with the original GazyavaVPN data.db."""
import json
import os
import sqlite3
import threading
from pathlib import Path

from parser import fingerprint, legacy_fingerprint, normalize_outbound, safe_reason

DATA = Path(os.getenv('APPDATA', str(Path.home()))) / 'GazyavaVPN'
DATA.mkdir(parents=True, exist_ok=True)


class DB:
    def __init__(self, path=None):
        self.lock = threading.RLock()
        self.c = sqlite3.connect(path or DATA / 'data.db', check_same_thread=False, timeout=10)
        self.c.executescript('''
        CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS subs(url TEXT PRIMARY KEY, title TEXT, info TEXT, servers TEXT);
        ''')
        self.c.commit()
        self.migrate_protocol_ids()

    def migrate_protocol_ids(self):
        """Keep selected server/favourites across canonicalization; leave subscription payloads untouched."""
        fav = self.get('fav', [])
        if not isinstance(fav, list):
            fav = []
        old = self.get('server')
        selected = self.get('server_id')
        mapping = {}
        for (payload,) in self.q('SELECT servers FROM subs'):
            try:
                rows = json.loads(payload)
                if not isinstance(rows, list):
                    continue
                for row in rows:
                    if isinstance(row, dict) and isinstance(row.get('out'), dict):
                        mapping[legacy_fingerprint(row)] = fingerprint(row)
            except (ValueError, TypeError, AttributeError, RecursionError):
                continue
        if isinstance(old, dict) and isinstance(old.get('out'), dict):
            mapping[legacy_fingerprint(old)] = fingerprint(old)
        new_fav = list(dict.fromkeys(mapping.get(f, f) for f in fav if isinstance(f, str)))
        if new_fav != fav:
            self.set('fav', new_fav)
        if isinstance(selected, str) and selected in mapping and mapping[selected] != selected:
            self.set('server_id', mapping[selected])

    def q(self, sql, *args):
        with self.lock:
            rows = self.c.execute(sql, args).fetchall()
            self.c.commit()
            return rows

    def get(self, k, default=None):
        r = self.q('SELECT v FROM kv WHERE k=?', k)
        try:
            return json.loads(r[0][0]) if r else default
        except (ValueError, TypeError):
            return default

    def set(self, k, v):
        self.q('REPLACE INTO kv VALUES(?,?)', k, json.dumps(v, ensure_ascii=False))

    def save_sub(self, url, title, info, servers):
        self.q('REPLACE INTO subs VALUES(?,?,?,?)', url, title, info, json.dumps(servers, ensure_ascii=False))

    def records(self):
        for url, title, info, payload in self.q('SELECT url,title,info,servers FROM subs'):
            try:
                servers = json.loads(payload)
                if isinstance(servers, list):
                    for s in servers:
                        if isinstance(s, dict) and 'out' in s:
                            if not s.get('error'):
                                try:
                                    s = dict(s, out=normalize_outbound(s['out']))
                                except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError) as e:
                                    s = dict(s, error=safe_reason(e))
                            yield url, title, info, s
            except (ValueError, TypeError):
                continue

    def servers(self):
        return [s for _, _, _, s in self.records()]

    def delete_sub(self, url):
        self.q('DELETE FROM subs WHERE url=?', url)
