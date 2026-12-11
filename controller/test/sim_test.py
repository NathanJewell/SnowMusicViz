#!/usr/bin/env python3
"""Checks the simulator that snowfall_server.py runs: builds it the way the server does (sim/ctlsim.py, with the
firmware's flags from lib/SnowCore/library.json), drives it through the same C API with the host test's audio, and
checks every LED frame is byte-for-byte the one the natively built host test rendered. Then times it.

    python3 test/sim_test.py build/simtest      (after: build/host_test build/simtest)
"""
import ctypes, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sim"))
import ctlsim

d = sys.argv[1]
ok, msg = ctlsim.build(force=True)
print("simulator build:", "ok," if ok else "FAILED", msg)
if not ok:
    sys.exit(1)
L = ctypes.CDLL(ctlsim.LIB)
L.snowsim_new.restype = ctypes.c_void_p
L.snowsim_config.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_int]
L.snowsim_pcm.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
L.snowsim_render.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p]
L.snowsim_stats.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
L.snowsim_look_name.restype = ctypes.c_char_p
h = ctypes.c_void_p(L.snowsim_new())

pcm = open(os.path.join(d, "input.f32"), "rb").read()
ref = [ln.split()[1:] for ln in open(os.path.join(d, "cpp.txt")) if ln.startswith("S")]
HOP, SR = 256, 22050
nlooks = L.snowsim_num_looks()
rgb = (ctypes.c_uint8 * (1024 * 3))()
frames = len(pcm) // 4 // HOP
buf = ctypes.create_string_buffer(pcm, len(pcm))
dt = ctypes.c_float(2 * HOP / SR).value
mismatch, k = 0, 0
t0 = time.perf_counter()
for fi in range(frames):
    L.snowsim_pcm(h, ctypes.byref(buf, fi * HOP * 4), HOP)
    if fi % 2 == 1:
        look = (fi // 344) % nlooks
        L.snowsim_config(h, 60, 0, 16, look, 0.6, 0.0, 0.0, -66.0, 1_000_000)   # the host test's strip, no current limit
        n = L.snowsim_render(h, dt, rgb)
        got = [str(v) for v in rgb[:n * 3]]
        if got != ref[k]:
            mismatch += 1
            if mismatch <= 3:
                diff = [i for i in range(len(got)) if got[i] != ref[k][i]]
                print(f"  frame {k}: {len(diff)} bytes differ, first at {diff[:5]}")
        k += 1
el = time.perf_counter() - t0
stats = (ctypes.c_double * 12)()
L.snowsim_stats(h, stats)
print(f"LED frames compared: {k}, identical: {k - mismatch}")
print(f"the device's code on this CPU: analysis {stats[0]:.1f} µs avg / {stats[1]:.1f} max · LED frame (60 LEDs) {stats[3]:.1f} µs avg / {stats[4]:.1f} max")
print(f"({frames * HOP / SR:.0f} s of audio in {el:.2f} s through ctypes)")
print("looks:", ", ".join(L.snowsim_look_name(i).decode() for i in range(nlooks)))
sys.exit(1 if mismatch or k != len(ref) else 0)
