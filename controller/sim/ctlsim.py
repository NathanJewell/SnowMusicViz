"""
The 📟 ESP32 controller simulator, run by snowfall_server.py.

It compiles the controller's own C++ (lib/SnowCore + sim/snowsim.cpp) into a native library with the flags in
lib/SnowCore/library.json — the same sources and flags the firmware uses — and runs it the way the device does:
PCM in → an analysis frame every 256 samples; an LED frame every 1/60 s → current limit → out. The frames go to
every display showing the 📟 scene as binary WebSocket messages; the timings of that code go out twice a second.

Audio comes from the source tab (it uploads what it hears, resampled to 22.05 kHz, while someone watches). When
nothing arrives the simulator feeds silence, as a mic in a quiet room would.

Only the standard library (ctypes); needs a C++ compiler (g++ or clang++) the first time and after any change to
the controller's sources. Without one the scene says so and the rest of the node works as before.
"""
import ctypes, glob, json, os, shutil, struct, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
CTRL = os.path.dirname(HERE)
CORE = os.path.join(CTRL, "lib", "SnowCore")
SOURCES = sorted(glob.glob(os.path.join(CORE, "src", "*.cpp"))) + [os.path.join(HERE, "snowsim.cpp")]
HEADERS = sorted(glob.glob(os.path.join(CORE, "src", "*.h")))
EXT = ".dll" if sys.platform == "win32" else ".dylib" if sys.platform == "darwin" else ".so"
LIB = os.path.join(CTRL, "build", "libsnowsim" + EXT)
SR, FPS = 22050, 60
LAYOUTS = {"strip": 0, "column": 0, "ring": 1, "matrix": 2}


def core_flags():
    """The compile flags the firmware gives SnowCore (lib/SnowCore/library.json)."""
    with open(os.path.join(CORE, "library.json")) as f:
        b = json.load(f).get("build", {})
    fl = b.get("flags", [])
    return fl.split() if isinstance(fl, str) else list(fl)


def build(force=False):
    """(Re)build the library if a source is newer. Returns (ok, message)."""
    deps = SOURCES + HEADERS + [os.path.join(CORE, "library.json")]
    if not force and os.path.exists(LIB) and os.path.getmtime(LIB) >= max(os.path.getmtime(p) for p in deps):
        return True, "up to date"
    cxx = os.environ.get("CXX") or shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        return False, "no C++ compiler (g++ / clang++) found"
    os.makedirs(os.path.dirname(LIB), exist_ok=True)
    cmd = [cxx, "-std=gnu++17", "-shared", "-fPIC", *core_flags(), "-I", os.path.join(CORE, "src"), *SOURCES, "-o", LIB]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        return False, "build failed:\n" + r.stderr[-2000:]
    return True, "built with " + " ".join(core_flags())


class ControllerSim:
    def __init__(self, send_frame, send_text, get_cfg, watched):
        """send_frame(bytes): to displays (binary) · send_text(str): to everyone · get_cfg() → the 📟 scene's
        settings · watched() → is any display showing the 📟 scene."""
        self.send_frame, self.send_text, self.get_cfg, self.watched = send_frame, send_text, get_cfg, watched
        self.ok, self.msg = build()
        self.lib = self.h = None
        self.lock = threading.Lock()
        self.last_pcm = 0.0
        self.pcm_from = None
        if not self.ok:
            return
        L = self.lib = ctypes.CDLL(LIB)
        L.snowsim_new.restype = ctypes.c_void_p
        L.snowsim_config.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_int]
        L.snowsim_pcm.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
        L.snowsim_render.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p]
        L.snowsim_render.restype = ctypes.c_int
        L.snowsim_stats.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        L.snowsim_look_name.restype = ctypes.c_char_p
        self.h = ctypes.c_void_p(L.snowsim_new())
        self.max_leds = L.snowsim_max_leds()
        self.looks = [L.snowsim_look_name(i).decode() for i in range(L.snowsim_num_looks())]
        self.rgb = (ctypes.c_uint8 * (self.max_leds * 3))()
        self.stats = (ctypes.c_double * 12)()
        self.cfg_sig = None
        threading.Thread(target=self.run, daemon=True).start()

    def info(self):
        return {"ok": self.ok, "msg": self.msg, "looks": getattr(self, "looks", [])}

    def pcm(self, data, who=None):
        """Mono float32 little-endian PCM at 22.05 kHz from a page."""
        if not self.ok or len(data) < 4:
            return
        if who is not self.pcm_from and time.monotonic() - self.last_pcm < 0.5:
            return                                     # another page is already feeding it: one mic, like the device
        n = len(data) // 4
        buf = ctypes.create_string_buffer(data[:n * 4], n * 4)
        with self.lock:
            self.lib.snowsim_pcm(self.h, buf, n)
        self.last_pcm = time.monotonic()
        self.pcm_from = who

    def configure(self):
        c = self.get_cfg() or {}
        def num(k, d, lo, hi):
            try:
                return min(hi, max(lo, float(c.get(k, d))))
            except (TypeError, ValueError):
                return d
        sig = (int(num("ctlCount", 60, 1, self.max_leds)), LAYOUTS.get(c.get("ctlLayout"), 0), int(num("ctlCols", 16, 1, 64)),
               int(num("ctlLook", 0, 0, 99)), num("ctlBright", 60, 1, 100) / 100, num("ctlCycle", 0, 0, 600),
               num("ctlGain", 0, -24, 24), num("ctlGate", -66, -100, -20), int(num("ctlMaxMa", 2000, 100, 100000)))
        if sig != self.cfg_sig:
            self.cfg_sig = sig
            self.lib.snowsim_config(self.h, *sig)

    def run(self):
        silence = (ctypes.c_float * 256)()
        period, t_last, t_sil, t_stat = 1.0 / FPS, time.monotonic(), time.monotonic(), 0.0
        while True:
            if not self.watched():
                time.sleep(0.25); t_last = t_sil = time.monotonic(); continue
            now = time.monotonic()
            dt = min(0.1, max(0.0, now - t_last)); t_last = now
            with self.lock:
                self.configure()
                if now - self.last_pcm > 0.25:        # nobody is sending audio: the mic hears a quiet room
                    while t_sil + 256 / SR <= now:
                        self.lib.snowsim_pcm(self.h, silence, 256); t_sil += 256 / SR
                else:
                    t_sil = now
                n = self.lib.snowsim_render(self.h, dt, self.rgb)
            self.send_frame(b"LED1" + struct.pack("<H", n) + bytes(self.rgb[:n * 3]))
            if now - t_stat >= 0.5:
                t_stat = now
                with self.lock:
                    self.lib.snowsim_stats(self.h, self.stats)
                s = list(self.stats)
                self.send_text(json.dumps({"t": "ctlstat", "from": "srv", "n": int(now * 1000),
                    "an": [round(s[0], 1), round(s[1], 1), int(s[2])], "fx": [round(s[3], 1), round(s[4], 1), int(s[5])],
                    "bpm": round(s[6], 1), "live": bool(s[7]), "look": int(s[8]), "db": round(s[9], 1), "pw": round(s[10], 2),
                    "leds": int(s[11]), "audio": now - self.last_pcm < 0.5, "cpu": sys.platform}))
            time.sleep(max(0.0, period - (time.monotonic() - now)))
