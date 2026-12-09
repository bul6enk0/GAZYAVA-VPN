"""XHTTP VLESS adapter for Xray. The main sing-box core remains the local proxy.
Only system-proxy mode is enabled until Windows TUN route exclusion is verified.
"""
import copy
import json
import uuid
from pathlib import Path

MODES = ('auto', 'packet-up', 'stream-up', 'stream-one')


def normalize(raw):
    out = copy.deepcopy(raw)
    if not isinstance(out.get('server'), str) or not out['server'].strip():
        raise ValueError('XHTTP: отсутствует сервер')
    out['server_port'] = int(out.get('server_port') or 443)
    if not 1 <= out['server_port'] <= 65535: raise ValueError('XHTTP: неверный порт')
    out['uuid'] = str(uuid.UUID(str(out['uuid'])))
    stream = out.get('stream') or {}
    if stream.get('network') != 'xhttp': raise ValueError('XHTTP: неверный транспорт')
    if stream.get('security') not in ('none','tls','reality'): raise ValueError('XHTTP: неверный security')
    xh = stream.get('xhttpSettings') or {}
    if xh.get('mode','auto') not in MODES: raise ValueError('XHTTP: неверный mode')
    if not isinstance(xh.get('path','/'),str): raise ValueError('XHTTP: неверный path')
    if stream['security']=='reality' and not (stream.get('realitySettings') or {}).get('publicKey'): raise ValueError('Reality: отсутствует pbk')
    # Explicitly disallow arbitrary native Xray stream socket/dialer overrides.
    stream = {k:v for k,v in stream.items() if k in ('network','security','xhttpSettings','tlsSettings','realitySettings')}
    out['stream']=stream
    return {k:v for k,v in out.items() if k in ('type','server','server_port','uuid','stream','encryption','flow')}


def from_link(host, port, user, q, normalize_fp):
    security=str(q.get('security') or 'none').lower(); xh={'path':q.get('path') or '/', 'mode':q.get('mode') or 'auto'}
    if q.get('host'): xh['host']=q['host']
    if q.get('extra'):
        extra=json.loads(q['extra'])
        if not isinstance(extra,dict): raise ValueError('XHTTP extra должен быть объектом JSON')
        xh['extra']=extra
    stream={'network':'xhttp','security':security,'xhttpSettings':xh}
    if security in ('tls','reality'):
        tls={'serverName':q.get('sni') or q.get('host') or host,'fingerprint':normalize_fp(q.get('fp') or 'chrome')}
        if security=='reality':
            tls.update(publicKey=q.get('pbk') or '',shortId=q.get('sid') or '',spiderX=q.get('spx') or '/')
        else:
            if q.get('alpn'): tls['alpn']=q['alpn'].split(',')
            if str(q.get('insecure') or q.get('allowInsecure') or '').lower() in ('1','true'): tls['allowInsecure']=True
        stream[security+'Settings']=tls
    return normalize({'type':'xhttp','server':host,'server_port':port,'uuid':user,'encryption':q.get('encryption') or 'none','flow':q.get('flow') or '', 'stream':stream})


def config(out, port, username, password):
    o=normalize(out); u={'id':o['uuid'],'encryption':o.get('encryption') or 'none'}
    if o.get('flow'): u['flow']=o['flow']
    return {'log':{'loglevel':'warning'},'inbounds':[{'listen':'127.0.0.1','port':port,'protocol':'socks','settings':{'auth':'password','accounts':[{'user':username,'pass':password}],'udp':True}}], 'outbounds':[{'protocol':'vless','settings':{'vnext':[{'address':o['server'],'port':o['server_port'],'users':[u]}]},'streamSettings':o['stream']} ]}
