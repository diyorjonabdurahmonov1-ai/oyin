#!/usr/bin/env python3
"""Qirol Shahar graffiti server: keeps every spray dot and tag for the whole city.

No dependencies (Python 3.8+). Listens on 127.0.0.1:8787; Caddy puts HTTPS in front of it.

  GET  /cell?i=I&j=J        -> {"d":[x,y,z,f,hex,s100, ...], "t":[[text,hex,x,y,z,f,sc,yaw], ...]}
  GET  /changes?since=SEQ   -> {"seq":N,"boot":B,"d":[...],"t":[...]}  (everything newer than SEQ)
  POST /add  {"d":[...6-number dots],"t":[{t,c,x,y,z,f,b,r}, ...]}

Coordinates in dots are centimetres; a dot's s is size*100. Storage: one JSON file per 64 m cell in ./data.

It also runs the game's online meeting point (all in memory, nothing stored):
  GET  /boot?room=R          -> {"room":picked room, "total":players online, "token":T, "turn":{...}|null}
  POST /hb {"r","id","tk"}   -> {"n":players in my room, "total", "ids":[other players in my room]}   (every ~10 s)
  GET  /guests  POST /guest {"n":name}   the guest book banner by the spawn point (newest first)
  GET  /peerjs/id, WS /peerjs  PeerJS signalling (who wants to connect to whom); game traffic itself stays peer to peer
"""
import json, os, re, threading, time, random, hashlib, hmac, base64, struct, uuid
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

ROOM_CAP = 10
TURN_HOST = os.environ.get('TURN_HOST', '')
TURN_SECRET = ''
try:
    with open(os.environ.get('TURN_SECRET_FILE', '/nonexistent')) as fh:
        TURN_SECRET = fh.read().strip()
except Exception:
    pass
threading.stack_size(512 * 1024)   # one thread per connected player: keep each small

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
        global guests_dirty
        gs = json.dumps(guests) if guests_dirty else None
        guests_dirty = False
    for k, recs in todo:
        p = os.path.join(DATA, 'c_' + k.replace(',', '_') + '.json')
        with open(p + '.tmp', 'w') as fh:
            json.dump(recs, fh, separators=(',', ':'))
        os.replace(p + '.tmp', p)
    if gs is not None:
        p = os.path.join(DATA, 'guests.json')
        with open(p + '.tmp', 'w') as fh:
            fh.write(gs)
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


# ---------------- guest book ----------------
GUESTS_MAX = 500
guests = []          # newest first: [name, time]
guests_dirty = False
guest_rate = {}      # ip -> last signing time
BAD = re.compile(r'(https?:|www\.|\.com|\.uz|\.ru|@|t\.me|xxx|porn|sik|qotaq|jalab|gandon|blya|bly|suka|pizd|hui|xuy|huy|eba|yeba|fuck|shit|bitch|dick)', re.I)


def guest_clean(n):
    n = re.sub(r'[\x00-\x1f\x7f<>"\\]', '', str(n or '')).strip()
    n = re.sub(r'\s+', ' ', n)[:16]
    if len(n) < 2 or BAD.search(n.replace(' ', '')):
        return None
    return n


def guests_load():
    global guests
    try:
        with open(os.path.join(DATA, 'guests.json')) as fh:
            g = json.load(fh)
        guests = [x for x in g if isinstance(x, list) and len(x) == 2][:GUESTS_MAX]
    except Exception:
        guests = []


# ---------------- rooms (who is online where) ----------------
llock = threading.Lock()
lobby = {}           # room -> {peer id or "tk:token": last seen}


def norm_room(s):
    return re.sub(r'[^a-z0-9]', '', str(s or '').lower())[:20]


def lobby_prune(now):
    for rn in list(lobby):
        d = lobby[rn]
        for k in list(d):
            if now - d[k] > (20 if k.startswith('tk:') else 25):
                del d[k]
        if not d:
            del lobby[rn]


def pick_room(want):
    """the asked room if it has space, else the next number of it (umumiy -> umumiy2 -> ...)"""
    want = norm_room(want) or 'umumiy'
    m = re.match(r'^(.*?[a-z].*?)(\d+)$', want)
    base, shard = (m.group(1), max(1, min(999, int(m.group(2))))) if m else (want, 1)
    for n in range(shard, shard + 300):
        name = base + (str(n) if n > 1 else '')
        if len(lobby.get(name, ())) < ROOM_CAP:
            return name
    return want


def total_online():
    return sum(1 for d in lobby.values() for k in d if not k.startswith('tk:'))


def turn_creds():
    if not (TURN_SECRET and TURN_HOST):
        return None
    user = '%d:%s' % (int(time.time()) + 8 * 3600, uuid.uuid4().hex[:8])
    pw = base64.b64encode(hmac.new(TURN_SECRET.encode(), user.encode(), hashlib.sha1).digest()).decode()
    return {'urls': ['turn:%s:3478?transport=udp' % TURN_HOST, 'turn:%s:3478?transport=tcp' % TURN_HOST],
            'username': user, 'credential': pw, 'stun': 'stun:%s:3478' % TURN_HOST}


# ---------------- PeerJS signalling over WebSocket ----------------
WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
ID_RE = re.compile(r'^[A-Za-z0-9]+(?:[ _-][A-Za-z0-9]+)*$')
plock = threading.Lock()
peers = {}           # id -> WS


class WS:
    def __init__(self, sock, token):
        self.s, self.token, self.wl, self.alive = sock, token, threading.Lock(), True

    def send(self, obj):
        data = json.dumps(obj, separators=(',', ':')).encode()
        n = len(data)
        hdr = bytes([0x81, n]) if n < 126 else (bytes([0x81, 126]) + struct.pack('>H', n) if n < 65536 else bytes([0x81, 127]) + struct.pack('>Q', n))
        with self.wl:
            self.s.sendall(hdr + data)

    def _read(self, n):
        b = b''
        while len(b) < n:
            c = self.s.recv(n - len(b))
            if not c:
                raise ConnectionError('closed')
            b += c
        return b

    def recv(self):
        """next text message, or None when the player is gone"""
        buf = b''
        while True:
            b0, b1 = self._read(2)
            op, ln = b0 & 0x0f, b1 & 0x7f
            if ln == 126:
                ln = struct.unpack('>H', self._read(2))[0]
            elif ln == 127:
                ln = struct.unpack('>Q', self._read(8))[0]
            if ln > 65536 or len(buf) > 65536:
                return None
            mask = self._read(4) if b1 & 0x80 else None
            data = self._read(ln) if ln else b''
            if mask:
                data = bytes(c ^ mask[i & 3] for i, c in enumerate(data))
            if op == 0x8:
                return None
            if op == 0x9:
                with self.wl:
                    self.s.sendall(bytes([0x8A, len(data)]) + data if len(data) < 126 else b'')
                continue
            if op == 0xA:
                continue
            buf += data
            if b0 & 0x80:
                return buf.decode('utf-8', 'replace')

    def close(self):
        self.alive = False
        try:
            with self.wl:
                self.s.sendall(bytes([0x88, 0]))
        except Exception:
            pass
        try:
            self.s.close()
        except Exception:
            pass


class H(BaseHTTPRequestHandler):
    server_version = 'qirolgraf/1'
    protocol_version = 'HTTP/1.1'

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

    def peer_socket(self, q):
        pid, token = (q.get('id') or [''])[0], (q.get('token') or [''])[0]
        key = self.headers.get('Sec-WebSocket-Key', '')
        if not key or not ID_RE.match(pid) or len(pid) > 80 or not token or len(token) > 80:
            return self.send_json({'err': 'bad'}, 400)
        self.send_response(101, 'Switching Protocols')
        self.send_header('Upgrade', 'websocket')
        self.send_header('Connection', 'Upgrade')
        self.send_header('Sec-WebSocket-Accept', base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode())
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        self.connection.settimeout(25)   # the game sends a heartbeat every 5 s
        ws = WS(self.connection, token)
        with plock:
            old = peers.get(pid)
            taken = old is not None and old.alive and old.token != token
            if not taken:
                peers[pid] = ws
        if taken:
            try:
                ws.send({'type': 'ID-TAKEN', 'payload': {'msg': 'ID "%s" is taken' % pid}})
            except Exception:
                pass
            return ws.close()
        if old is not None and old is not ws:
            old.close()
        try:
            ws.send({'type': 'OPEN'})
            while True:
                raw = ws.recv()
                if raw is None:
                    break
                try:
                    m = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(m, dict):
                    continue
                typ, dst = m.get('type'), m.get('dst')
                if typ not in ('OFFER', 'ANSWER', 'CANDIDATE', 'LEAVE', 'EXPIRE') or not isinstance(dst, str):
                    continue
                with plock:
                    d = peers.get(dst)
                ok = False
                if d is not None and d.alive:
                    try:
                        d.send({'type': typ, 'src': pid, 'dst': dst, 'payload': m.get('payload')})
                        ok = True
                    except Exception:
                        d.close()
                        with plock:
                            if peers.get(dst) is d:
                                del peers[dst]
                if not ok and typ == 'OFFER':
                    ws.send({'type': 'EXPIRE', 'src': dst, 'dst': pid})
        except Exception:
            pass
        finally:
            with plock:
                if peers.get(pid) is ws:
                    del peers[pid]
            ws.close()

    def send_text(self, text):
        b = text.encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Content-Length', '0')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Access-Control-Max-Age', '86400')
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == '/health':
            return self.send_json({'ok': True, 'cells': len(cells), 'dots': total, 'seq': seq, 'online': total_online(), 'sockets': len(peers), 'turn': bool(TURN_SECRET and TURN_HOST)})
        if u.path == '/peerjs' and 'websocket' in (self.headers.get('Upgrade') or '').lower():
            return self.peer_socket(q)
        if u.path == '/peerjs/id':
            return self.send_text(uuid.uuid4().hex)
        if u.path == '/boot':
            now = time.time()
            tk = uuid.uuid4().hex[:12]
            with llock:
                lobby_prune(now)
                rn = pick_room((q.get('room') or [''])[0])
                lobby.setdefault(rn, {})['tk:' + tk] = now   # hold a seat while the game connects
                tot = total_online()
            return self.send_json({'room': rn, 'total': tot, 'token': tk, 'turn': turn_creds()})
        if u.path == '/guests':
            with lock:
                g = [x[0] for x in guests[:60]]
            return self.send_json({'g': g})
        if u.path == '/rooms':
            with llock:
                lobby_prune(time.time())
                rooms = {k: sum(1 for i in d if not i.startswith('tk:')) for k, d in lobby.items()}
            return self.send_json({'rooms': rooms, 'total': sum(rooms.values())})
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

    def heartbeat(self):
        n = int(self.headers.get('Content-Length') or 0)
        if n <= 0 or n > 2000:
            return self.send_json({'err': 'size'}, 413)
        try:
            o = json.loads(self.rfile.read(n))
            rn, pid, tk = norm_room(o.get('r')), str(o.get('id') or ''), str(o.get('tk') or '')[:20]
        except Exception:
            return self.send_json({'err': 'json'}, 400)
        if not rn or not ID_RE.match(pid) or len(pid) > 80:
            return self.send_json({'err': 'bad'}, 400)
        now = time.time()
        with llock:
            lobby_prune(now)
            for d in lobby.values():
                d.pop('tk:' + tk, None)
                if pid in d and d is not lobby.get(rn):
                    d.pop(pid, None)          # moved to another room
            if o.get('bye'):
                lobby.get(rn, {}).pop(pid, None)
            elif total_online() < 50000:
                lobby.setdefault(rn, {})[pid] = now
            d = lobby.get(rn, {})
            ids = [i for i in d if not i.startswith('tk:') and i != pid][:30]
            res = {'n': sum(1 for i in d if not i.startswith('tk:')), 'total': total_online(), 'ids': ids}
        return self.send_json(res)

    def guest(self):
        global guests_dirty
        n = int(self.headers.get('Content-Length') or 0)
        if n <= 0 or n > 500:
            return self.send_json({'err': 'size'}, 413)
        try:
            name = guest_clean(json.loads(self.rfile.read(n)).get('n'))
        except Exception:
            return self.send_json({'err': 'json'}, 400)
        if not name:
            return self.send_json({'ok': False, 'err': 'bad'})
        ip = self.headers.get('X-Forwarded-For', self.client_address[0]).split(',')[0].strip()
        now = time.time()
        with lock:
            if now - guest_rate.get(ip, 0) < 120:
                return self.send_json({'ok': False, 'err': 'wait'})
            guest_rate[ip] = now
            if len(guest_rate) > 20000:
                guest_rate.clear()
            low = name.lower()
            guests[:] = [x for x in guests if x[0].lower() != low]   # signing again moves the name to the top
            guests.insert(0, [name, int(now)])
            del guests[GUESTS_MAX:]
            guests_dirty = True
            g = [x[0] for x in guests[:60]]
        return self.send_json({'ok': True, 'g': g})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == '/hb':
            return self.heartbeat()
        if path == '/guest':
            return self.guest()
        if path != '/add':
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
    guests_load()
    total = sum(len(c['order']) for c in cells.values())
    threading.Thread(target=saver, daemon=True).start()
    print('qirolgraf on %s:%d, %d cells' % (HOST, PORT, len(cells)), flush=True)
    srv = ThreadingHTTPServer((HOST, PORT), H)
    try:
        srv.serve_forever()
    finally:
        save()
