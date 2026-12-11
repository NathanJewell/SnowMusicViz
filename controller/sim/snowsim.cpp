// snowsim — the ESP32 controller's own C++ (lib/SnowCore), wrapped in a C API so snowfall_server.py can run it
// on the computer (via ctypes) and show its output in the 📟 ESP32 controller scene.
//
// It mirrors what src/main.cpp does on the device, minus the hardware: PCM in → Analyzer::process() every HOP
// samples (the device's audio task) · Effects::render() + limitPower() each frame (the device's LED loop).
// The same source files, the same `float`, the same flags (sim/ctlsim.py takes them from platformio.ini) —
// so the frames are the device's frames, and the timings are those of the device's code on this CPU.
#include <chrono>
#include <cstdint>
#include "snowcore.h"

using namespace snow;

namespace {
struct Sim {
  Analyzer an;
  Effects fx;
  real pend[HOP]; int pn = 0;
  int n = -1, layout = -1, cols = -1, maxMa = 2000, scale = 256;
  double anUs = 0, anMax = 0, fxUs = 0, fxMax = 0; int anN = 0, fxN = 0;
};
inline double since(std::chrono::steady_clock::time_point t0) {
  return std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - t0).count();
}
}  // namespace

extern "C" {

void* snowsim_new() { return new Sim(); }
void snowsim_free(void* p) { delete static_cast<Sim*>(p); }
int snowsim_max_leds() { return MAX_LEDS; }
int snowsim_num_looks() { return NUM_LOOKS; }
const char* snowsim_look_name(int i) { return i >= 0 && i < NUM_LOOKS ? LOOKS[i].name : ""; }

// the same settings the device keeps in flash (and takes over serial)
void snowsim_config(void* p, int n, int layout, int cols, int look, float master, float cycleMin, float gainDb, float gateDb, int maxMa) {
  Sim& s = *static_cast<Sim*>(p);
  if (n != s.n || layout != s.layout || cols != s.cols) { s.fx.begin(n, layout, cols); s.n = n; s.layout = layout; s.cols = cols; }
  if (look != s.fx.look()) s.fx.setLook(look);
  s.fx.master = master; s.fx.cycleMin = cycleMin;
  s.an.gainDb = gainDb; s.an.gateDb = gateDb;
  s.maxMa = maxMa;
}

// mono float PCM at 22.05 kHz, any length: one analysis frame per HOP samples, as the device's audio task
void snowsim_pcm(void* p, const float* x, int count) {
  Sim& s = *static_cast<Sim*>(p);
  for (int i = 0; i < count; i++) {
    s.pend[s.pn++] = x[i];
    if (s.pn == HOP) {
      const auto t0 = std::chrono::steady_clock::now();
      s.an.process(s.pend);
      const double us = since(t0);
      s.anUs += us; if (us > s.anMax) s.anMax = us; s.anN++;
      s.pn = 0;
    }
  }
}

// one LED frame, as the device's loop: render, then the current limit. Returns the number of LEDs.
int snowsim_render(void* p, float dt, uint8_t* rgb) {
  Sim& s = *static_cast<Sim*>(p);
  const auto t0 = std::chrono::steady_clock::now();
  s.fx.render(s.an.F, (real)dt, rgb);
  s.scale = limitPower(rgb, s.fx.n(), s.maxMa);
  const double us = since(t0);
  s.fxUs += us; if (us > s.fxMax) s.fxMax = us; s.fxN++;
  return s.fx.n();
}

// out[0..11]: analysis µs avg, max, frames · render µs avg, max, frames · bpm, live, look, dBFS, power scale, LEDs
// (the accumulators restart after each call)
void snowsim_stats(void* p, double* out) {
  Sim& s = *static_cast<Sim*>(p);
  out[0] = s.anN ? s.anUs / s.anN : 0; out[1] = s.anMax; out[2] = s.anN;
  out[3] = s.fxN ? s.fxUs / s.fxN : 0; out[4] = s.fxMax; out[5] = s.fxN;
  out[6] = s.an.F.bpm; out[7] = s.an.F.live; out[8] = s.fx.look(); out[9] = s.an.dbAll; out[10] = s.scale / 256.0; out[11] = s.fx.n();
  s.anUs = s.anMax = s.fxUs = s.fxMax = 0; s.anN = s.fxN = 0;
}

}  // extern "C"
