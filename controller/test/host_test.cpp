// Host test for SnowCore: synthesises index.html's 124 BPM test beat, runs the analyzer and the effects on it,
// checks what was detected, times both, and (with a directory argument) writes the PCM and every LED frame, which
// test/sim_test.py replays through the simulator library to check it produces the very same bytes.
//
//   test/run_tests.sh      (or: g++ -O2 -std=gnu++17 -I lib/SnowCore/src test/host_test.cpp lib/SnowCore/src/*.cpp -o build/host_test)
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <chrono>
#include <vector>
#include <string>
#include "snowcore.h"

using namespace snow;

// ---- a small deterministic synth (the test beat of index.html's startTestBeat, at 22.05 kHz)
struct Rng { uint32_t s = 12345; float next() { s ^= s << 13; s ^= s >> 17; s ^= s << 5; return (s >> 8) * (1.0f / 16777216.0f) * 2 - 1; } };
struct Biquad {     // RBJ cookbook
  double b0 = 1, b1 = 0, b2 = 0, a1 = 0, a2 = 0, z1 = 0, z2 = 0;
  void set(int type, double f, double q) {
    const double w = 2 * M_PI * f / SR, cs = cos(w), al = sin(w) / (2 * q);
    double B0, B1, B2, A0 = 1 + al, A1 = -2 * cs, A2 = 1 - al;
    if (type == 0) { B0 = (1 - cs) / 2; B1 = 1 - cs; B2 = (1 - cs) / 2; }          // lowpass
    else if (type == 1) { B0 = (1 + cs) / 2; B1 = -(1 + cs); B2 = (1 + cs) / 2; }  // highpass
    else { B0 = al; B1 = 0; B2 = -al; }                                             // bandpass
    b0 = B0 / A0; b1 = B1 / A0; b2 = B2 / A0; a1 = A1 / A0; a2 = A2 / A0;
  }
  double run(double x) { const double y = b0 * x + z1; z1 = b1 * x - a1 * y + z2; z2 = b2 * x - a2 * y; return y; }
};

std::vector<float> synth(double seconds, double lead, int& kicks, int& snares, std::vector<double>& kickTimes) {
  const int N = (int)(seconds * SR);
  std::vector<double> out(N, 0.0);
  Rng rng;
  for (int i = 0; i < N; i++) out[i] = rng.next() * 3e-4;              // room noise ≈ -75 dBFS
  const double spb = 60.0 / 124;
  const double notes[4] = { 41.2, 41.2, 49.0, 36.7 };
  kicks = snares = 0;
  auto env = [](double t, double peak, double dur) { return t < 0 || t > dur ? 0.0 : peak * pow(0.001, t / dur); };
  for (int step = 0;; step++) {
    const double t0 = lead + step * spb / 4;
    if (t0 > seconds - 0.5) break;
    const int s16 = step % 16, bar = (step / 16) % 12; const bool drop = bar < 8;
    const int i0 = (int)(t0 * SR);
    if (drop && s16 % 4 == 0) {                         // kick: 160 → 45 Hz sweep
      kicks++; kickTimes.push_back(t0);
      double ph = 0;
      for (int i = 0; i < (int)(0.4 * SR) && i0 + i < N; i++) {
        const double t = (double)i / SR, f = t < 0.12 ? 160 * pow(45.0 / 160, t / 0.12) : 45;
        ph += 2 * M_PI * f / SR; out[i0 + i] += sin(ph) * env(t, 1, 0.35);
      }
    }
    auto noise = [&](double dur, double f, int type, double vol) {
      Biquad b; b.set(type, f, type == 2 ? 1.0 : 0.707);
      for (int i = 0; i < (int)((dur + 0.02) * SR) && i0 + i < N; i++) out[i0 + i] += b.run(rng.next()) * env((double)i / SR, vol, dur);
    };
    if (s16 == 4 || s16 == 12) { noise(0.18, 1800, 2, drop ? 0.7 : 0.35); snares++; }
    if (s16 % 2 == 0) noise(0.05, 8000, 1, drop ? 0.25 : 0.12);
    if (drop && (bar < 4 ? s16 % 4 == 2 : s16 % 4 != 0)) {   // off-beat bass, then a rolling 16th bassline
      const double f = notes[(step / 16) % 4] * 2, dur = bar < 4 ? spb * 0.45 : spb * 0.17;
      Biquad lp; lp.set(0, 380, 0.707); double ph = 0;
      for (int i = 0; i < (int)((dur + 0.02) * SR) && i0 + i < N; i++) {
        const double t = (double)i / SR; ph += f / SR; ph -= floor(ph);
        const double g = t < 0.01 ? 0.3 * t / 0.01 : 0.3 * pow(0.001 / 0.3, (t - 0.01) / (dur - 0.01));
        out[i0 + i] += lp.run(2 * ph - 1) * (t > dur ? 0 : g);
      }
    }
  }
  std::vector<float> pcm(N);
  for (int i = 0; i < N; i++) pcm[i] = (float)(out[i] * 0.6 * 0.25);   // ≈ -20 dBFS peaks: a mic near a speaker
  return pcm;
}

static int fails = 0;
#define CHECK(cond, ...) do { if (cond) { printf("  ok    "); } else { printf("  FAIL  "); fails++; } printf(__VA_ARGS__); printf("\n"); } while (0)

int main(int argc, char** argv) {
  const char* dumpDir = argc > 1 ? argv[1] : nullptr;
  const double lead = 2.0, seconds = 62;
  int kicks, snares; std::vector<double> kickTimes;
  std::vector<float> pcm = synth(seconds, lead, kicks, snares, kickTimes);
  const int frames = (int)pcm.size() / HOP;
  printf("SnowCore host test — real = %s, %d frames (%.1f s), %d kicks / %d snares synthesised\n",
         sizeof(real) == 4 ? "float" : "double", frames, frames * (double)HOP / SR, kicks, snares);

  static Analyzer an;
  static Effects fxS, fxR, fxM;
  fxS.begin(60, LAY_STRIP, 0); fxR.begin(24, LAY_RING, 0); fxM.begin(128, LAY_MATRIX, 16);
  static uint8_t rgbS[MAX_LEDS * 3], rgbR[MAX_LEDS * 3], rgbM[MAX_LEDS * 3];
  FILE* dump = nullptr;
  if (dumpDir) {
    std::string p = std::string(dumpDir) + "/input.f32";
    FILE* f = fopen(p.c_str(), "wb"); fwrite(pcm.data(), 4, pcm.size(), f); fclose(f);
    dump = fopen((std::string(dumpDir) + "/cpp.txt").c_str(), "w");
  }
  real hop[HOP];
  double tAn = 0, tAnMax = 0, tFx = 0, tFxMax = 0; int nFx = 0;
  double firstTempoAt = -1, bpmAt30 = 0, silentEvents = 0;
  uint32_t countAtLead[EV_N] = {};
  for (int fi = 0; fi < frames; fi++) {
    for (int i = 0; i < HOP; i++) hop[i] = pcm[fi * HOP + i];
    auto t0 = std::chrono::steady_clock::now();
    an.process(hop);
    const double us = std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - t0).count();
    tAn += us; if (fi > 10 && us > tAnMax) tAnMax = us;
    const double t = (fi + 1) * (double)HOP / SR;
    if (t <= lead) for (int e = 0; e < EV_N; e++) countAtLead[e] = an.F.count[e];
    if (an.F.bpm > 0 && firstTempoAt < 0) firstTempoAt = t;
    if (t >= 30 && bpmAt30 == 0) bpmAt30 = an.F.bpm;
    // effects at ~43 fps (every 2nd analysis frame), looks changing every 4 s so the dump covers all of them
    if (fi % 2 == 1) {
      const int lk = (fi / 344) % NUM_LOOKS;
      if (fxS.look() != lk) { fxS.setLook(lk); fxR.setLook(lk + 3); fxM.setLook(lk + 5); }
      const real dt = real(2 * HOP) / SR;
      auto t1 = std::chrono::steady_clock::now();
      fxS.render(an.F, dt, rgbS);
      const double fus = std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - t1).count();
      tFx += fus; if (fus > tFxMax) tFxMax = fus; nFx++;
      fxR.render(an.F, dt, rgbR); fxM.render(an.F, dt, rgbM);
      if (dump) {
        fprintf(dump, "F %d %.9g %d %.9g", fi, (double)an.now, an.F.live, (double)an.F.bpm);
        for (int e = 0; e < EV_N; e++) fprintf(dump, " %u %.9g", an.F.count[e], (double)an.F.env[e]);
        for (int l = 0; l < LV_N; l++) fprintf(dump, " %.9g", (double)an.F.lv[l]);
        fprintf(dump, "\nS"); for (int i = 0; i < fxS.n() * 3; i++) fprintf(dump, " %d", rgbS[i]);
        fprintf(dump, "\nR"); for (int i = 0; i < fxR.n() * 3; i++) fprintf(dump, " %d", rgbR[i]);
        fprintf(dump, "\nM"); for (int i = 0; i < fxM.n() * 3; i++) fprintf(dump, " %d", rgbM[i]);
        fprintf(dump, "\n");
      }
    }
  }
  if (dump) fclose(dump);
  for (int e = 0; e < EV_N; e++) silentEvents += countAtLead[e];

  const auto& C = an.F.count;
  printf("detected: beat %u  kick %u  bassHit %u  snare %u  hat %u  bar %u  drop %u  · tempo %.2f BPM (first at %.1f s)\n",
         C[EV_BEAT], C[EV_KICK], C[EV_BASSHIT], C[EV_SNARE], C[EV_HAT], C[EV_BAR], C[EV_DROP], (double)an.F.bpm, firstTempoAt);
  CHECK(silentEvents == 0, "no hits during the %.0f s of room noise before the music (%g)", lead, silentEvents);
  CHECK(firstTempoAt > 0 && firstTempoAt < 12, "tempo found within 10 s of the music starting (at %.1f s)", firstTempoAt);
  CHECK(fabs(bpmAt30 - 124) < 1.5, "tempo at 30 s is 124 BPM (%.2f)", bpmAt30);
  CHECK(fabs(an.F.bpm - 124) < 1.5, "tempo at the end is 124 BPM (%.2f)", (double)an.F.bpm);
  CHECK(C[EV_KICK] > 0.8 * kicks && C[EV_KICK] < 1.2 * kicks, "kicks: %u of %d (the off-beat bass reads as kicks for ~2 bars, until the kick / bass split has 8 candidates)", C[EV_KICK], kicks);
  CHECK(C[EV_SNARE] > 0.7 * snares && C[EV_SNARE] < 1.15 * snares, "snares: %u of %d", C[EV_SNARE], snares);
  const double beats = (seconds - lead) * 124 / 60;
  CHECK(C[EV_BEAT] > 0.6 * beats && C[EV_BEAT] <= 1.02 * beats, "beats: %u (%.0f in the track; they pause in breakdowns)", C[EV_BEAT], beats);
  CHECK(C[EV_BAR] > 0.6 * C[EV_BEAT] / 4 && C[EV_BAR] < 0.3 * C[EV_BEAT] + 2, "bars: %u (a quarter of the beats)", C[EV_BAR]);
  CHECK(C[EV_DROP] >= 1 && C[EV_DROP] <= 5, "drops when the kick comes back after each breakdown: %u", C[EV_DROP]);
  CHECK(C[EV_HAT] > 50, "hats: %u", C[EV_HAT]);
  printf("timing on this machine: analysis %.1f µs/frame (max %.1f), effects (60 LEDs) %.1f µs/frame (max %.1f)\n",
         tAn / frames, tAnMax, tFx / nFx, tFxMax);
  printf("%s\n", fails ? "FAILED" : "all checks passed");
  return fails ? 1 : 0;
}
