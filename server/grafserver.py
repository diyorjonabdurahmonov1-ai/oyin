#!/usr/bin/env python3
"""Qirol Shahar graffiti server: keeps every spray dot and tag for the whole city.

No dependencies (Python 3.8+). Listens on 127.0.0.1:8787; Caddy puts HTTPS in front of it.

  GET  /cell?i=I&j=J        -> {"d":[x,y,z,f,hex,s100, ...], "t":[[text,hex,x,y,z,f,sc,yaw], ...]}
  GET  /changes?since=SEQ   -> {"seq":N,"boot":B,"d":[...],"t":[...]}  (everything newer than SEQ)
  POST /add  {"d":[...6-number dots],"t":[{t,c,x,y,z,f,b,r}, ...]}

Coordinates in dots are centimetres; a dot's s is size*100. Storage: one JSON file per 64 m cell in ./data.
"""
import json, os, re, threading, time, random
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

HOST, PORT = os.environ.get('HOST', '127.0.0.1'), int(os.environ.get('PORT', '8787'))
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
CELL = 64.0          # metres, same as the game
CELL_DOTS = 6000     # per cell; a full cell paints over its own oldest dots only
TAG_CELL = 40.0      # tags: at most TAG_PER per 40 m spot
TAG_PER = 40
GQ = 0.028           # one dot per 2.8 cm spot (re-spraying repaints it)
LOG_MAX = 40000      # recent changes kept for /changes
RATE_DOTS = 6000     # per IP per minute
TOTAL_DOTS = int(os.environ.get('TOTAL_DOTS', '700000'))  # whole city; keeps memory well under the service limit
RATE_TAGS = 30
BOOT = random.randint(1, 1 << 30)

os.makedirs(DATA, exist_ok=True)
lock = threading.Lock()
cells = {}           # "i,j" -> {"dots": {spotkey: [x,y,z,f,hex,s]}, "order": [spotkey...], "dirty": bool}
tags = {}            # "a,b" (40 m spot) -> list of [text,hex,x,y,z,f,sc,yaw]
tags_dirty = False
log = []             # (seq, kind, payload)
seq = 0
rate = {}            # ip -> [window_start, dots, tags]
total = 0


def ok_pos(x, y, z):
    return -720 < x < 3620 and -720 < z < 720 and -1 < y < 200


def cell_key(x, z):
    return '%d,%d' % (int(x // CELL), int(z // CELL))


def load():
    global tags
    for fn in os.listdir(DATA):
        p = os.path.join(DATA, fn)
        try:
            with open(p) as fh:
                o = json.load(fh)
        except Exception:
            continue
        if fn == 'tags.json':
            tags = {k: v for k, v in o.items() if isinstance(v, list)}
        elif fn.startswith('c_') and fn.endswith('.json'):
            k = fn[2:-5].replace('_', ',')
            c = {'dots': {}, 'order': [], 'dirty': False}
            for r in o:
                sk = spot_key(r)
                if sk not in c['dots']:
                    c['order'].append(sk)
                c['dots'][sk] = tuple(r)
            cells[k] = c


def spot_key(r):
    return '%d:%d,%d,%d' % (r[3], round(r[0] / 100 / GQ), round(r[1] / 100 / GQ), round(r[2] / 100 / GQ))


def save():
    global tags_dirty
    with lock:
        todo = [(k, [c['dots'][sk] for sk in c['order'] if sk in c['dots']]) for k, c in cells.items() if c['dirty']]
        for k, _ in todo:
            cells[k]['dirty'] = False
        tg = json.dumps(tags) if tags_dirty else None
        tags_dirty = False
    for k, recs in todo:
        p = os.path.join(DATA, 'c_' + k.replace(',', '_') + '.json')
        with open(p + '.tmp', 'w') as fh:
            json.dump(recs, fh, separators=(',', ':'))
        os.replace(p + '.tmp', p)
    if tg is not None:
        p = os.path.join(DATA, 'tags.json')
        with open(p + '.tmp', 'w') as fh:
            fh.write(tg)
        os.replace(p + '.tmp', p)


def saver():
    while True:
        time.sleep(10)
        try:
            save()
        except Exception as e:
            print('save error', e, flush=True)


def push_log(kind, payload):
    global seq
    seq += 1
    log.append((seq, kind, payload))
    if len(log) > LOG_MAX:
        del log[:LOG_MAX // 4]


def evict():
    """city full: drop the oldest dot of the most crowded cell (busy spots give way, quiet ones are kept)"""
    global total
    c = max(cells.values(), key=lambda c: len(c['order']))
    old = c['order'].pop(0)
    c['dots'].pop(old, None)
    c['dirty'] = True
    total -= 1


def add_dot(r):
    global total
    r = tuple(r)
    k = cell_key(r[0] / 100, r[2] / 100)
    c = cells.get(k)
    if c is None:
        c = cells[k] = {'dots': {}, 'order': [], 'dirty': False}
    sk = spot_key(r)
    if sk in c['dots']:
        if c['dots'][sk][4] == r[4]:
            return False
        c['dots'][sk] = r
    else:
        c['dots'][sk] = r
        c['order'].append(sk)
        total += 1
        if len(c['order']) > CELL_DOTS:
            old = c['order'].pop(0)
            c['dots'].pop(old, None)
            total -= 1
        while total > TOTAL_DOTS:
            evict()
    c['dirty'] = True
    return True


def add_tag(t):
    global tags_dirty
    k = '%d,%d' % (int(t[2] // TAG_CELL), int(t[4] // TAG_CELL))
    L = tags.setdefault(k, [])
    for o in L:
        if o[0] == t[0] and abs(o[2] - t[2]) < .1 and abs(o[3] - t[3]) < .1 and abs(o[4] - t[4]) < .1:
            return False
    L.append(t)
    if len(L) > TAG_PER:
        L.pop(0)
    tags_dirty = True
    return True


def clean_text(s):
    return re.sub(r'[\x00-\x1f\x7f]', '', str(s))[:24]


class H(BaseHTTPRequestHandler):
    server_version = 'qirolgraf/1'

    def log_message(self, *a):
        pass

    def send_json(self, o, code=200):
        b = json.dumps(o, separators=(',', ':')).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Access-Control-Max-Age', '86400')
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == '/health':
            return self.send_json({'ok': True, 'cells': len(cells), 'dots': total, 'seq': seq})
        if u.path == '/cell':
            try:
                i, j = int(q['i'][0]), int(q['j'][0])
            except Exception:
                return self.send_json({'err': 'bad'}, 400)
            k = '%d,%d' % (i, j)
            with lock:
                c = cells.get(k)
                d = []
                if c:
                    for sk in c['order']:
                        r = c['dots'].get(sk)
                        if r:
                            d.extend(r)
                x0, z0 = i * CELL, j * CELL
                t = [o for L in tags.values() for o in L if x0 <= o[2] < x0 + CELL and z0 <= o[4] < z0 + CELL] if tags else []
            return self.send_json({'d': d, 't': t})
        if u.path == '/changes':
            try:
                since = int(q.get('since', ['-1'])[0])
            except Exception:
                since = -1
            with lock:
                if since < 0 or since > seq or (log and since < log[0][0] - 1):
                    return self.send_json({'seq': seq, 'boot': BOOT, 'd': [], 't': [], 'reset': since >= 0})
                d, t = [], []
                for s_, kind, p in log:
                    if s_ <= since:
                        continue
                    if kind == 'd':
                        d.extend(p)
                    else:
                        t.append(p)
                    if len(d) > 60000:
                        break
                return self.send_json({'seq': seq, 'boot': BOOT, 'd': d, 't': t})
        self.send_json({'err': 'not found'}, 404)

    def do_POST(self):
        if urlparse(self.path).path != '/add':
            return self.send_json({'err': 'not found'}, 404)
        n = int(self.headers.get('Content-Length') or 0)
        if n <= 0 or n > 400000:
            return self.send_json({'err': 'size'}, 413)
        try:
            o = json.loads(self.rfile.read(n))
        except Exception:
            return self.send_json({'err': 'json'}, 400)
        ip = self.headers.get('X-Forwarded-For', self.client_address[0]).split(',')[0].strip()
        now = time.time()
        added_d, added_t = 0, 0
        with lock:
            r = rate.get(ip)
            if not r or now - r[0] > 60:
                r = rate[ip] = [now, 0, 0]
            d = o.get('d') if isinstance(o, dict) else None
            if isinstance(d, list):
                out = []
                for k in range(0, min(len(d), 12000) - 5, 6):
                    if r[1] >= RATE_DOTS:
                        break
                    v = d[k:k + 6]
                    if not all(isinstance(a, (int, float)) for a in v):
                        continue
                    x, y, z, f, c, s = int(v[0]), int(v[1]), int(v[2]), int(v[3]), int(v[4]), int(v[5])
                    if not (0 <= f <= 4 and 16 <= c <= 0xffffff and 2 <= s <= 60 and ok_pos(x / 100, y / 100, z / 100)):
                        continue
                    rec = [x, y, z, f, c, s]
                    if add_dot(rec):
                        out.extend(rec)
                        r[1] += 1
                if out:
                    push_log('d', out)
                    added_d = len(out) // 6
            ts = o.get('t') if isinstance(o, dict) else None
            if isinstance(ts, list):
                for t in ts[:20]:
                    if r[2] >= RATE_TAGS or not isinstance(t, dict):
                        break
                    try:
                        text = clean_text(t.get('t', ''))
                        c = int(t.get('c', 0))
                        x, y, z = float(t['x']) / 100, float(t['y']) / 100, float(t['z']) / 100
                        f = int(t.get('f', 0))
                        sc = max(.5, min(2.2, float(t.get('b', 1))))
                        yaw = float(t.get('r', 0))
                    except Exception:
                        continue
                    if not text or not (0 <= f <= 4 and 0 <= c <= 0xffffff and ok_pos(x, y, z)) or yaw != yaw:
                        continue
                    rec = [text, c, round(x, 2), round(y, 2), round(z, 2), f, round(sc, 2), round(yaw, 3)]
                    if add_tag(rec):
                        push_log('t', rec)
                        r[2] += 1
                        added_t += 1
        self.send_json({'ok': True, 'd': added_d, 't': added_t, 'seq': seq})


if __name__ == '__main__':
    load()
    total = sum(len(c['order']) for c in cells.values())
    threading.Thread(target=saver, daemon=True).start()
    print('qirolgraf on %s:%d, %d cells' % (HOST, PORT, len(cells)), flush=True)
    srv = ThreadingHTTPServer((HOST, PORT), H)
    try:
        srv.serve_forever()
    finally:
        save()
