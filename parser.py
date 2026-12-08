import base64, hashlib, uuid, json, time, urllib.request
from urllib.parse import urlsplit, parse_qs, unquote

def b64(s):
    s = "".join(s.split()).replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4)).decode("utf-8", "replace")

def server(name, out):
    return {"name": name or out.get("server", "WireGuard"), "out": out}

def tls(q, host, force=False):
    sec = q.get("security", "tls" if force else "none")
    if sec not in ("tls", "reality"): return None
    t = {"enabled": True, "server_name": q.get("sni") or q.get("peer") or q.get("host") or host}
    if q.get("insecure", q.get("allowInsecure")) in ("1", "true"): t["insecure"] = True
    if q.get("alpn"): t["alpn"] = q["alpn"].split(",")
    if q.get("fp") or sec == "reality":
        t["utls"] = {"enabled": True, "fingerprint": q.get("fp") or "chrome"}
    if sec == "reality":
        t["reality"] = {"enabled": True, "public_key": q.get("pbk", ""), "short_id": q.get("sid", "")}
    return t

def transport(o, q):
    kind, host, path = q.get("type", "tcp"), q.get("host"), q.get("path") or "/"
    if kind == "ws":
        o["transport"] = {"type": "ws", "path": path, "headers": {"Host": host} if host else {}}
    elif kind == "grpc":
        o["transport"] = {"type": "grpc", "service_name": q.get("serviceName", "")}
    elif kind == "httpupgrade":
        o["transport"] = {"type": kind, "path": path, "host": host or ""}
    elif kind in ("http", "h2"):
        o["transport"] = {"type": "http", "path": path, "host": [host] if host else []}
    elif kind != "tcp":
        raise ValueError("транспорт не поддерживается: " + kind)

def wireguard(host, port, key, pub, addr, psk=None, reserved=None, mtu=1408, name=""):
    peer = {"address": host, "port": int(port), "public_key": pub, "allowed_ips": ["0.0.0.0/0", "::/0"],
            "persistent_keepalive_interval": 25}
    if psk: peer["pre_shared_key"] = psk
    if reserved: peer["reserved"] = [int(x) for x in reserved.split(",")]
    addr = [a.strip() if "/" in a else a.strip() + "/32" for a in addr.split(",")]
    s = server(name or host, {"type": "wireguard", "address": addr, "private_key": key,
                              "mtu": int(mtu), "peers": [peer]})
    return s

def parse_link(link):
    link = link.strip()
    scheme, rest = link.split("://", 1)
    scheme = scheme.lower()
    if scheme == "vmess":
        j = json.loads(b64(rest))
        o = {"type": "vmess", "server": j["add"], "server_port": int(j["port"]), "uuid": j["id"],
             "alter_id": int(j.get("aid") or 0), "security": j.get("scy") or "auto"}
        q = {"type": j.get("net") or "tcp", "host": j.get("host"), "path": j.get("path"),
             "serviceName": j.get("path", ""), "sni": j.get("sni"), "fp": j.get("fp"),
             "alpn": j.get("alpn"), "security": j.get("tls") or "none"}
        transport(o, q)
        if t := tls(q, j["add"]): o["tls"] = t
        return server(j.get("ps"), o)
    name = ""
    if "#" in rest:
        rest, name = rest.split("#", 1)
        name = unquote(name)
    if scheme == "ss":
        main, _, query = rest.partition("?")
        main = main.rstrip("/")
        if "plugin=" in query: raise ValueError("SS-плагины не поддерживаются")
        if "@" not in main: main = b64(main)
        cred, addr = main.rsplit("@", 1)
        cred = unquote(cred)
        method, password = (cred if ":" in cred else b64(cred)).split(":", 1)
        u = urlsplit("//" + addr)
        return server(name, {"type": "shadowsocks", "server": u.hostname, "server_port": u.port,
                             "method": method, "password": password})
    u = urlsplit(scheme + "://" + rest)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    user, host = unquote(u.username or ""), u.hostname
    if scheme in ("wireguard", "wg"):
        return wireguard(host, u.port, user, q.get("publickey"), q.get("address", "10.0.0.2/32"),
                         q.get("presharedkey"), q.get("reserved"), q.get("mtu", 1408), name)
    o = {"server": host, "server_port": u.port or 443}
    if scheme == "vless":
        o.update(type="vless", uuid=user)
        if q.get("flow"): o["flow"] = q["flow"].replace("-udp443", "")
        transport(o, q)
        t = tls(q, host)
    elif scheme == "trojan":
        o.update(type="trojan", password=user)
        transport(o, q)
        t = tls(q, host, True)
    elif scheme in ("hy2", "hysteria2"):
        pw = user + (":" + unquote(u.password) if u.password else "")
        o.update(type="hysteria2", password=pw)
        if q.get("obfs"): o["obfs"] = {"type": q["obfs"], "password": q.get("obfs-password", "")}
        t = tls({**q, "security": "tls", "fp": None}, host)
    elif scheme == "tuic":
        o.update(type="tuic", uuid=user, password=unquote(u.password or ""),
                 congestion_control=q.get("congestion_control", "cubic"),
                 udp_relay_mode=q.get("udp_relay_mode", "native"))
        t = tls({**q, "security": "tls", "fp": None, "insecure": q.get("allow_insecure", q.get("insecure"))}, host)
    else:
        raise ValueError("неизвестный протокол " + scheme)
    if t: o["tls"] = t
    return server(name, o)

skipped = set()

def from_xray(cfg):
    o = next(x for x in cfg["outbounds"] if x.get("protocol") in ("vless", "vmess", "trojan", "shadowsocks"))
    s = o["settings"]
    n = (s.get("vnext") or s.get("servers") or [s])[0]
    u = (n.get("users") or [n])[0]
    st = o.get("streamSettings", {})
    sec = st.get("security", "none")
    t = st.get(sec + "Settings", {})
    kind = st.get("network", "tcp").replace("raw", "tcp")
    tr = st.get(kind + "Settings", {})
    q = {"security": sec, "sni": t.get("serverName"), "fp": t.get("fingerprint"), "pbk": t.get("publicKey") or t.get("password"),
         "sid": t.get("shortId"), "alpn": ",".join(t.get("alpn", [])), "type": kind, "path": tr.get("path"),
         "host": tr.get("host") or tr.get("headers", {}).get("Host"), "serviceName": tr.get("serviceName", "")}
    out = {"type": o["protocol"], "server": n["address"], "server_port": int(n["port"])}
    if o["protocol"] in ("vless", "vmess"): out["uuid"] = u["id"]
    else: out["password"] = u["password"]
    if o["protocol"] == "shadowsocks": out["method"] = u["method"]
    if u.get("flow"): out["flow"] = u["flow"].replace("-udp443", "")
    transport(out, q)
    if x := tls(q, n["address"]): out["tls"] = x
    return server(cfg.get("remarks"), out)

def parse_text(text):
    text = text.strip().lstrip("\ufeff")
    if text.startswith("[Interface]"):
        d = {k.strip().lower(): v.strip() for k, v in
             (l.split("=", 1) for l in text.splitlines() if "=" in l and not l.startswith("#"))}
        host, port = d["endpoint"].rsplit(":", 1)
        return [wireguard(host.strip("[]"), port, d["privatekey"], d["publickey"], d["address"],
                          d.get("presharedkey"), d.get("reserved"), d.get("mtu", 1408))]
    if text[:1] in "{[":
        j = json.loads(text)
        items = j if isinstance(j, list) else j.get("outbounds", []) + j.get("endpoints", []) or [j]
        if any("protocol" in o for c in items for o in c.get("outbounds", [c])):
            result = []
            for c in (j if isinstance(j, list) else [j]):
                try: result.append(from_xray(c))
                except Exception as e: skipped.add(str(e))
            return result
        skip = ("direct", "block", "dns", "selector", "urltest", None)
        return [server(o.get("tag"), o) for o in items if o.get("type") not in skip]
    if "://" not in text:
        text = b64(text)
    result = []
    for line in text.splitlines():
        try: result.append(parse_link(line))
        except Exception as e: skipped.add(str(e))
    return result

def unwrap(url):
    url = url.strip()
    if url.startswith("happ://crypt"): raise ValueError("зашифрованная ссылка Happ: попросите у провайдера обычную https-ссылку")
    if url.startswith("http"): return url
    if "url=" in url: return unquote(url.split("url=", 1)[1].split("&")[0].split("#")[0])
    if "://import/" in url or "://add/" in url: return unquote(url.split("/", 3)[3])
    raise ValueError("это не ссылка на подписку")

def fetch_sub(url):
    hwid = hashlib.sha256(str(uuid.getnode()).encode()).hexdigest()[:32]
    error = "пустой ответ"
    for agent in ("Happ/3.0", "v2rayN/7.0", "sing-box/1.12.12"):
        for opener in (urllib.request.build_opener(urllib.request.ProxyHandler({})), urllib.request.build_opener()):
            try:
                skipped.clear()
                req = urllib.request.Request(url, headers={"User-Agent": agent, "x-hwid": hwid, "x-device-os": "Windows"})
                with opener.open(req, timeout=15) as r:
                    body, h = r.read().decode("utf-8", "replace"), r.headers
                servers = parse_text(body)
                if not servers: raise ValueError("нет поддерживаемых серверов " + "; ".join(list(skipped)[:3]))
            except Exception as e:
                error = str(e)
                continue
            title = h.get("profile-title") or urlsplit(url).hostname
            if title.startswith("base64:"): title = b64(title[7:])
            d = dict(x.strip().split("=", 1) for x in h.get("subscription-userinfo", "").split(";") if "=" in x)
            info = []
            if int(d.get("total") or 0):
                info.append(f"остаток {max(int(d['total']) - int(d.get('upload') or 0) - int(d.get('download') or 0), 0) / 2**30:.1f} ГБ")
            if int(d.get("expire") or 0): info.append("до " + time.strftime("%d.%m.%Y", time.localtime(int(d["expire"]))))
            return title, ", ".join(info), servers
    raise ValueError(error)
