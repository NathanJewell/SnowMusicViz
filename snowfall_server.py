#!/usr/bin/env python3
"""
Ceiling Snowfall / Yule Log — local server + phone remote control.

    python3 snowfall_server.py            (port 8000)
    python3 snowfall_server.py 8080       (another port)

Put this file next to index.html. Then:
  • On this computer open   http://localhost:8000          (the display — use this one for the mic)
  • On your phone open the  http://<this computer's IP>:8000/#remote  link printed below
    (or click 📱 Remote on the display for a QR code). Phone and computer must be on the same Wi-Fi.

Only Python's standard library is used. Stop with Ctrl+C.
"""
import http.server, socketserver, json, queue, threading, socket, sys, os, shutil, subprocess
from urllib.parse import urlparse, parse_qs

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
ROOT = os.path.dirname(os.path.abspath(__file__))
clients = {"display": [], "remote": []}
lock = threading.Lock()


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


# ---- system audio loopback (Linux: PulseAudio / PipeWire) -------------------------------------
# Browsers can't capture system output on Linux (getDisplayMedia's systemAudio is Windows/ChromeOS
# only), so the server records the default output's monitor and streams raw mono float32 PCM to
# the display page at /audio/stream. Only one capture runs at a time.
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


def relay(role, msg):
    with lock:
        for q in list(clients[role]):
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass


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

    def do_GET(self):
        if self.path.startswith("/rc/info"):
            return self._json({"relay": True, "lan": [f"http://{ip}:{PORT}/#remote" for ip in lan_ips()],
                               "local": f"http://localhost:{PORT}/"})
        if self.path.startswith("/audio/info"):
            return self._json(loopback_info())
        if self.path.startswith("/audio/stream"):
            return self._audio_stream()
        if self.path.startswith("/rc/events"):
            role = "remote" if "role=remote" in self.path else "display"
            q = queue.Queue(maxsize=300)
            with lock:
                clients[role].append(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            try:
                self.wfile.write(b": connected\n\n"); self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=15)
                        self.wfile.write(b"data: " + msg.encode() + b"\n\n")
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except Exception:
                pass
            finally:
                with lock:
                    if q in clients[role]:
                        clients[role].remove(q)
            return
        if self.path.split("?")[0].split("#")[0] in ("/", ""):
            self.path = "/index.html"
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
        stop_loopback()                                   # a reload or second display takes over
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

    def do_POST(self):
        if self.path.startswith("/rc/send"):
            to = "remote" if "to=remote" in self.path else "display"
            n = int(self.headers.get("Content-Length", 0))
            relay(to, self.rfile.read(n).decode("utf-8", "replace"))
            return self._json({"ok": True})
        if self.path.startswith("/rc/latency"):
            # latency-test results from a remote: keep them in latency_log.jsonl and print a summary
            n = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(min(n, 200_000)).decode("utf-8", "replace")
            try:
                res = json.loads(body)
                res["client"] = self.client_address[0]
                with open(os.path.join(ROOT, "latency_log.jsonl"), "a") as f:
                    f.write(json.dumps(res) + "\n")
                print(f"  ⏱ latency from {res['client']}: {res.get('summary', '?')}", flush=True)
            except Exception:
                pass
            return self._json({"ok": True})
        self.send_error(404)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    if not os.path.exists(os.path.join(ROOT, "index.html")):
        print("⚠  index.html not found next to this script — put them in the same folder.")
    srv = Server(("0.0.0.0", PORT), Handler)
    print("\n  ❄ Ceiling Snowfall server running\n")
    print(f"  Display (this computer, use for the mic):  http://localhost:{PORT}")
    li = loopback_info()
    print(f"  System audio loopback:                    " + (f"yes, {li['device']} via {li['tool']}" if li["loopback"] else "not available (needs parec or pw-record)"))
    for ip in lan_ips():
        print(f"  Phone remote (same Wi-Fi):                http://{ip}:{PORT}/#remote")
    print("\n  If the phone can't connect, allow Python through the computer's firewall.  Ctrl+C to stop.\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        stop_loopback()
        print("\n  stopped")
