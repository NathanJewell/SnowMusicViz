#!/usr/bin/env python3
"""
Ceiling Snowfall — local visualisation node: serves the pages and links every open page live.

    python3 snowfall_server.py            (port 8000)
    python3 snowfall_server.py 8080       (another port)

Put this file next to index.html. Then open:
  • Source   http://localhost:8000/#source   on THIS computer: listens to the mic / line-in, analyses the
                                              music and streams it to every display (the mic needs localhost)
  • Display  http://<this computer's IP>:8000/            any number, any device; each renders one scene
             …/#scene=leds&name=Porch                     optional: start on a scene and give it a name
  • Control  http://<this computer's IP>:8000/#remote     phone / tablet: edit each scene's settings and
                                                          choose which scene each display shows

The server keeps one settings set per scene, the source's analysis settings and the list of displays
(with their scene and projector settings) in snowfall_state.json, so everything survives a restart.
Pages talk to it over a WebSocket on /ws. Only Python's standard library is used. Stop with Ctrl+C.

It also runs the 📟 ESP32 controller simulator: the LED controller firmware's own C++ (controller/), compiled
here with g++ / clang++ on first start, fed by the source tab's audio (see controller/sim/ctlsim.py).
"""
import http.server, socketserver, json, queue, threading, socket, sys, os, base64, hashlib, struct, secrets
import shutil, subprocess
from urllib.parse import urlparse, parse_qs

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(ROOT, "snowfall_state.json")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
DROPPABLE = {"feat", "tele", "hb", "tl", "lping", "lpong", "ctlstat"}     # high-rate / transient: skipped for a slow client

lock = threading.RLock()
conns = set()
STATE = {"cfg": {}, "src": {}, "displays": {}, "tl": None}
srv_seq = 0


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))          # no packet is sent; just picks the outgoing interface
        ips.add(s.getsockname()[0]); s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except Exception:
        pass
    return sorted(i for i in ips if not i.startswith("127."))


# ---------------------------------------------------------------- system audio loopback (Linux: PulseAudio / PipeWire)
# Browsers can't capture system output on Linux (getDisplayMedia's systemAudio is Windows/ChromeOS
# only), so the server records the default output's monitor and streams raw mono float32 PCM to
# the source page at /audio/stream ("🔊 System audio"). Only one capture runs at a time.
audio_proc = {"p": None}
audio_lock = threading.Lock()


def loopback_cmd(rate):
    rate = str(max(8000, min(192000, rate)))
    if shutil.which("parec"):          # PulseAudio, and PipeWire via pipewire-pulse
        return ["parec", "--device=@DEFAULT_MONITOR@", "--format=float32le", "--channels=1",
                "--rate=" + rate, "--latency-msec=10", "--raw"]
    if shutil.which("pw-record"):      # plain PipeWire
        return ["pw-record", "--format", "f32", "--rate", rate, "--channels", "1",
                "--latency", "10ms", "-P", "{ stream.capture.sink = true }", "-"]
    return None


def loopback_info():
    cmd = loopback_cmd(48000)
    if not cmd:
        return {"loopback": False}
    name = "default output"
    try:
        sink = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True, timeout=2).stdout.strip()
        desc = subprocess.run(["pactl", "list", "sinks"], capture_output=True, text=True, timeout=2).stdout
        cur = None
        for line in desc.splitlines():
            line = line.strip()
            if line.startswith("Name:"):
                cur = line[5:].strip()
            elif line.startswith("Description:") and cur == sink:
                name = line[12:].strip(); break
    except Exception:
        pass
    return {"loopback": True, "tool": cmd[0], "device": name}


def stop_loopback():
    with audio_lock:
        p, audio_proc["p"] = audio_proc["p"], None
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(1)
        except Exception:
            p.kill()


# ---------------------------------------------------------------- persistence
def load_state():
    try:
        with open(STATE_FILE) as f:
            st = json.load(f)
        for k in ("cfg", "src", "displays"):
            if isinstance(st.get(k), dict):
                STATE[k] = st[k]
        for d in STATE["displays"].values():
            d["online"] = False
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"  ⚠ could not read {os.path.basename(STATE_FILE)} ({e}); starting fresh")


_save_timer = None


def save_state_soon():
    global _save_timer
    with lock:
        if _save_timer:
            return
        _save_timer = threading.Timer(1.5, _save_now)
        _save_timer.daemon = True
        _save_timer.start()


def _save_now():
    global _save_timer
    with lock:
        _save_timer = None
        data = {"cfg": STATE["cfg"], "src": STATE["src"],
                "displays": {k: {kk: vv for kk, vv in d.items() if kk != "online"} for k, d in STATE["displays"].items()}}
        text = json.dumps(data, indent=1)
    try:
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, STATE_FILE)
    except Exception as e:
        print(f"  ⚠ could not save state: {e}")


# ---------------------------------------------------------------- websocket plumbing
def ws_frame(text, op=0x1):
    b = text.encode() if isinstance(text, str) else text
    n = len(b)
    if n < 126:
        head = bytes([0x80 | op, n])
    elif n < 65536:
        head = bytes([0x80 | op, 126]) + struct.pack(">H", n)
    else:
        head = bytes([0x80 | op, 127]) + struct.pack(">Q", n)
    return head + b


def ws_unmask(data, mask):
    n = len(data)
    if not n:
        return data
    key = (mask * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(key, "big")).to_bytes(n, "big")


class Conn:
    def __init__(self, handler):
        self.h = handler
        self.q = queue.Queue(maxsize=600)
        self.alive = True
        self.role = None          # "display" | "control" | "source"
        self.cid = None           # the page's own id (changes on reload)
        self.did = None           # display id (kept across reloads)
        self.name = ""
        self.addr = handler.client_address[0]

    def send(self, msg, droppable=False):
        """msg: str (text frame) or bytes (an already-built frame)."""
        if not self.alive:
            return
        try:
            self.q.put_nowait(msg)
        except queue.Full:
            if not droppable:      # can't even keep up with settings changes: drop the client, it will reconnect
                self.close()

    def writer(self):
        try:
            while self.alive:
                msg = self.q.get()
                if msg is None:
                    break
                self.h.wfile.write(msg if isinstance(msg, bytes) else ws_frame(msg))
        except Exception:
            pass
        self.alive = False
        try:
            self.h.connection.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass

    def close(self):
        self.alive = False
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass
        try:
            self.q.put_nowait(None)
        except queue.Full:
            pass


def server_msg(obj):
    global srv_seq
    srv_seq += 1
    obj["from"] = "srv"
    obj["n"] = srv_seq
    return json.dumps(obj)


# ---------------------------------------------------------------- 📟 ESP32 controller simulator
# Runs the controller firmware's own C++ (controller/lib/SnowCore) here, fed by the source tab's audio, and streams
# its LED frames to the displays showing the 📟 scene. See controller/sim/ctlsim.py.
CTL = None


def ctl_watchers():
    with lock:
        return [c for c in conns if c.role == "display" and c.alive and c.did
                and (STATE["displays"].get(c.did) or {}).get("scene") == "ctrl"]


def ctl_start():
    global CTL
    try:
        sys.path.insert(0, os.path.join(ROOT, "controller", "sim"))
        import ctlsim
    except Exception as e:
        print(f"  ⚠ ESP32 controller simulator unavailable: {e}")
        return
    def send_frame(payload):
        frame = ws_frame(payload, 0x2)
        for c in ctl_watchers():
            c.send(frame, droppable=True)
    CTL = ctlsim.ControllerSim(send_frame, lambda text: broadcast(text, droppable=True),
                               lambda: dict(STATE["cfg"].get("ctrl") or {}), lambda: bool(ctl_watchers()))


def handle_binary(conn, data):
    if CTL and data[:4] == b"PCM1" and conn.role in ("source", "display"):
        CTL.pcm(data[4:], conn)


def broadcast(text, skip=None, droppable=False):
    with lock:
        targets = [c for c in conns if c is not skip and c.role]
    for c in targets:
        c.send(text, droppable)


def display_online(did, skip=None):
    return any(c.did == did and c.alive and c is not skip for c in conns)


def handle(conn, raw):
    try:
        m = json.loads(raw)
    except Exception:
        return
    if not isinstance(m, dict):
        return
    t = m.get("t")
    with lock:
        if t == "hello":
            on_hello(conn, m)
            return
        if conn.role is None:      # must say hello first
            return
        if t == "cfg" and isinstance(m.get("set"), dict) and isinstance(m.get("scene"), str):
            STATE["cfg"].setdefault(m["scene"], {}).update(m["set"]); save_state_soon()
        elif t == "src" and isinstance(m.get("set"), dict):
            STATE["src"].update(m["set"]); save_state_soon()
        elif t == "disp" and isinstance(m.get("set"), dict):
            rec = STATE["displays"].get(m.get("id"))
            if rec is None:
                return
            for k, v in m["set"].items():
                if k == "disp" and isinstance(v, dict):
                    rec.setdefault("disp", {}).update(v)
                elif k in ("name", "scene"):
                    rec[k] = v
            for c in conns:
                if c.did == rec["id"]:
                    c.name = rec.get("name", "")
            save_state_soon()
        elif t == "dispdel":
            did = m.get("id")
            if did in STATE["displays"] and not display_online(did):
                del STATE["displays"][did]; save_state_soon()
            else:
                return
        elif t == "tl":
            STATE["tl"] = {k: m.get(k) for k in ("tt", "playing", "dir")}
    broadcast(raw, skip=conn, droppable=t in DROPPABLE)


def on_hello(conn, m):
    conn.role = m.get("role") if m.get("role") in ("display", "control", "source") else "control"
    conn.cid = m.get("from")
    seed = m.get("seed") if isinstance(m.get("seed"), dict) else {}
    # the first page to connect seeds any scene the server doesn't know yet (keeps existing browser settings)
    for sc, c in (seed.get("cfg") or {}).items():
        if isinstance(c, dict) and sc not in STATE["cfg"]:
            STATE["cfg"][sc] = c
    if not STATE["src"] and isinstance(seed.get("src"), dict):
        STATE["src"] = seed["src"]
    you = None
    if conn.role == "display":
        did = str(m.get("id") or "")[:40] or secrets.token_hex(4)
        if display_online(did, skip=conn):            # same browser, second tab: give it its own identity
            did = secrets.token_hex(4)
        conn.did = you = did
        rec = STATE["displays"].get(did)
        if rec is None:
            rec = STATE["displays"][did] = {"id": did, "name": m.get("name") or ("Display " + did[:4]),
                                            "scene": m.get("scene") or "snow",
                                            "disp": m.get("disp") if isinstance(m.get("disp"), dict) else {}}
        else:
            if m.get("forceScene") and m.get("scene"):
                rec["scene"] = m["scene"]
            if m.get("forceName") and m.get("name"):
                rec["name"] = m["name"]
        rec["online"] = True
        rec["addr"] = conn.addr
        conn.name = rec["name"]
        save_state_soon()
    conn.send(server_msg({"t": "state", "cfg": STATE["cfg"], "src": STATE["src"], "displays": STATE["displays"],
                          "tl": STATE["tl"], "you": you}))
    if you:
        broadcast(server_msg({"t": "disp", "id": you, "set": STATE["displays"][you], "full": True}), skip=conn)
    label = {"display": "🖥  display", "control": "📱 control", "source": "🎤 source"}[conn.role]
    print(f"  + {label} {('“' + conn.name + '” ') if conn.name else ''}from {conn.addr}", flush=True)


def on_close(conn):
    msg = None
    with lock:
        conns.discard(conn)
        if conn.did and conn.did in STATE["displays"] and not display_online(conn.did):
            STATE["displays"][conn.did]["online"] = False
            msg = server_msg({"t": "disp", "id": conn.did, "set": {"online": False}})
    if msg:
        broadcast(msg)
    if conn.role:
        print(f"  − {conn.role} {('“' + conn.name + '” ') if conn.name else ''}from {conn.addr}", flush=True)


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self, limit=200_000):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return self.rfile.read(min(n, limit)).decode("utf-8", "replace")

    def do_GET(self):
        path = self.path.split("?")[0].split("#")[0]
        if path == "/ws":
            return self.websocket()
        if path == "/rc/info":
            return self._json({"relay": True, "ws": True, "port": PORT, "ctlsim": CTL.info() if CTL else {"ok": False, "msg": "not started"},
                               "lan": [f"http://{ip}:{PORT}/" for ip in lan_ips()], "local": f"http://localhost:{PORT}/"})
        if path == "/audio/info":
            return self._json(loopback_info())
        if path == "/audio/stream":
            return self._audio_stream()
        if path in ("/", ""):
            self.path = "/index.html"
        if os.path.basename(path).startswith("snowfall_state"):
            return self.send_error(404)
        return super().do_GET()

    def _audio_stream(self):
        q = parse_qs(urlparse(self.path).query)
        try:
            rate = int(q.get("rate", ["48000"])[0])
        except ValueError:
            rate = 48000
        cmd = loopback_cmd(rate)
        if not cmd:
            return self.send_error(501, "No parec / pw-record on this computer")
        stop_loopback()                                   # a reload or second source takes over
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        with audio_lock:
            audio_proc["p"] = p
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("X-Sample-Rate", str(rate))
        self.end_headers()
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        print(f"  🔊 system audio loopback started ({cmd[0]}, {rate} Hz)", flush=True)
        try:
            while True:
                chunk = p.stdout.read(4096)               # ~21 ms at 48 kHz; returns early with what's there
                if not chunk:
                    break
                self.wfile.write(chunk); self.wfile.flush()
        except Exception:
            pass                                          # page closed / stopped the stream
        finally:
            with audio_lock:
                if audio_proc["p"] is p:
                    audio_proc["p"] = None
            if p.poll() is None:
                p.terminate()
            print("  🔊 system audio loopback stopped", flush=True)
        self.close_connection = True

    def websocket(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if not key or "websocket" not in (self.headers.get("Upgrade") or "").lower():
            return self.send_error(400, "WebSocket upgrade expected")
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        self.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        self.close_connection = True
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        self.connection.settimeout(45)               # every page sends a heartbeat every 2 s
        conn = Conn(self)
        with lock:
            conns.add(conn)
        threading.Thread(target=conn.writer, daemon=True).start()
        rf, parts, mop = self.rfile, [], 1
        try:
            while conn.alive:
                h = rf.read(2)
                if len(h) < 2:
                    break
                fin, op, n = h[0] & 0x80, h[0] & 0x0F, h[1] & 0x7F
                if n == 126:
                    n = struct.unpack(">H", rf.read(2))[0]
                elif n == 127:
                    n = struct.unpack(">Q", rf.read(8))[0]
                if n > 8_000_000:
                    break
                mask = rf.read(4) if h[1] & 0x80 else b""
                data = rf.read(n) if n else b""
                if len(data) < n:
                    break
                if mask:
                    data = ws_unmask(data, mask)
                if op == 8:                              # close
                    conn.send(ws_frame(b"", 0x8))
                    break
                if op == 9:                              # ping → pong
                    conn.send(ws_frame(data[:125], 0xA))
                    continue
                if op == 10:
                    continue
                if op in (1, 2):                         # first fragment: text or binary
                    mop = op
                parts.append(data)
                if fin:
                    if mop == 2:
                        handle_binary(conn, b"".join(parts))
                    else:
                        handle(conn, b"".join(parts).decode("utf-8", "replace"))
                    parts = []
        except Exception:
            pass
        finally:
            conn.close()
            on_close(conn)

    def do_POST(self):
        if self.path.startswith("/rc/latency"):
            # latency-test results from a remote: keep them in latency_log.jsonl and print a summary
            body = self._body()
            try:
                res = json.loads(body)
                res["client"] = self.client_address[0]
                with open(os.path.join(ROOT, "latency_log.jsonl"), "a") as f:
                    f.write(json.dumps(res) + "\n")
                print(f"  ⏱ latency from {res['client']}: {res.get('summary', '?')}", flush=True)
            except Exception:
                pass
            return self._json({"ok": True})
        if self.path.startswith("/rc/log"):
            # script errors from pages (handy for displays nobody is looking at)
            print(f"  ⚠ page error from {self.client_address[0]}: {self._body(4000)[:600]}", flush=True)
            return self._json({"ok": True})
        self.send_error(404)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    if not os.path.exists(os.path.join(ROOT, "index.html")):
        print("⚠  index.html not found next to this script — put them in the same folder.")
    load_state()
    srv = Server(("0.0.0.0", PORT), Handler)
    print("\n  ❄ Ceiling Snowfall node running\n")
    print(f"  Source  (this computer — listens to the mic):  http://localhost:{PORT}/#source")
    print(f"  Display (this computer):                       http://localhost:{PORT}/")
    for ip in lan_ips():
        print(f"  Display (other devices, same Wi-Fi):           http://{ip}:{PORT}/    e.g. …/#scene=leds&name=Porch")
        print(f"  Control (phone / tablet):                      http://{ip}:{PORT}/#remote")
    li = loopback_info()
    ctl_start()
    print(f"  📟 ESP32 controller simulator:                  " + ("its own C++ (controller/lib/SnowCore), " + CTL.msg if CTL and CTL.ok else "off — " + (CTL.msg if CTL else "see above")))
    print(f"  System audio loopback:                         " + (f"yes, {li['device']} via {li['tool']}" if li["loopback"] else "not available (needs parec or pw-record)"))
    if STATE["displays"]:
        print("\n  Known displays: " + ", ".join(f"{d.get('name')} ({d.get('scene')})" for d in STATE["displays"].values()))
    print("\n  If other devices can't connect, allow Python through the computer's firewall.  Ctrl+C to stop.\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        stop_loopback()
        _save_now()
        print("\n  stopped")
