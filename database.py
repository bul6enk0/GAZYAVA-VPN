import json, os, sqlite3, threading
from pathlib import Path

DATA = Path(os.getenv("APPDATA", str(Path.home()))) / "GazyavaVPN"
DATA.mkdir(parents=True, exist_ok=True)

class DB:
    def __init__(self):
        self.lock = threading.Lock()
        self.c = sqlite3.connect(DATA / "data.db", check_same_thread=False)
        self.c.executescript("""
        CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS subs(url TEXT PRIMARY KEY, title TEXT, info TEXT, servers TEXT);""")
        self.c.commit()

    def q(self, sql, *a):
        with self.lock:
            rows = self.c.execute(sql, a).fetchall()
            self.c.commit()
            return rows

    def get(self, k, default=None):
        r = self.q("SELECT v FROM kv WHERE k=?", k)
        return json.loads(r[0][0]) if r else default

    def set(self, k, v):
        self.q("REPLACE INTO kv VALUES(?,?)", k, json.dumps(v))

    def save_sub(self, url, title, info, servers):
        self.q("REPLACE INTO subs VALUES(?,?,?,?)", url, title, info, json.dumps(servers))

    def servers(self):
        return [s for r in self.q("SELECT servers FROM subs") for s in json.loads(r[0])]
