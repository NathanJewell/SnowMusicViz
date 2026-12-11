// SnowCore — the music analysis and LED effects of the Snowfall ESP32 LED controller.
//
// Plain C++ with no Arduino or ESP-IDF dependencies, so the same code runs on the device (src/main.cpp),
// in the host tests (test/) and — through its line-for-line JS port, sim/snowcore.js — in the 📟 ESP32
// controller scene of index.html. It is a lean port of index.html's audio engine and 💡 LED strip scene,
// sized for an ESP32:
//   • 22.05 kHz mono, 512-point FFT every 256 samples (86 analysis frames/s, 11.6 ms apart)
//   • every buffer is fixed-size and owned by the objects: no heap allocation after construction
//   • running statistics (EMAs, streaming quantiles) instead of the browser's sorted histories
//   • `real` is float on the device (the ESP32 FPU is single precision; doubles are software-emulated),
//     and double in the host parity build, which must match the double-precision JS port exactly.
#pragma once
#include <stdint.h>
#include <cmath>

#ifndef SNOW_REAL
#define SNOW_REAL float
#endif
#ifndef SNOW_MAX_LEDS
#define SNOW_MAX_LEDS 1024
#endif

namespace snow {
typedef SNOW_REAL real;

constexpr int SR = 22050;                 // sample rate (Hz) — what the I2S mic is clocked at
constexpr int FFT_N = 512;
constexpr int HOP = 256;                  // new samples per analysis frame
constexpr int NBIN = FFT_N / 2;
constexpr int MAX_BANDS = 32;             // log-spaced bands 40 Hz – 10 kHz (merged where < 1 bin wide)
constexpr int ONSET_N = 512;              // onset envelope kept for tempo estimation (≈ 5.9 s)
constexpr int HIT_HIST = 16;              // recent hit times kept per event
constexpr int MAX_LEDS = SNOW_MAX_LEDS;
constexpr int MAX_SPARKS = 48;
constexpr int MAX_FLAKES = 160;
constexpr int MAX_COLS = 64;

// ---------------------------------------------------------------- analysis
enum Ev : uint8_t { EV_BEAT, EV_KICK, EV_BASSHIT, EV_SNARE, EV_HAT, EV_BAR, EV_DROP, EV_N };
enum Lv : uint8_t { LV_BASS, LV_MID, LV_TREBLE, LV_LOUD, LV_TONE, LV_BUILD, LV_N };

// What the effects see — the only thing that crosses from the audio core to the LED core.
struct Features {
  real env[EV_N];          // hit envelopes 0..1: jump up on a hit, decay at a rate that follows the hit spacing
  uint32_t count[EV_N];    // running hit counters (effects diff them to find new hits)
  real lv[LV_N];           // levels 0..1, auto-levelled
  real bpm;                // 0 while no tempo is established
  uint8_t live;            // sound above the gate
};

struct Agc { real sm, ref, lo; };
struct Det { real mean, var, med, q95, scale, p1, p2, last, refr, max, thr; int n; };
struct HitLog { real t[HIT_HIST]; int head, n; real ioi; };

class Analyzer {
public:
  Analyzer();
  void reset();
  void process(const real* hop);     // exactly HOP new samples in -1..1; runs one analysis frame
  Features F;
  // settings
  real gainDb = 0;                   // sensitivity: shifts the levels (not the hit detection)
  real gateDb = -66;                 // squelch: below this (dBFS, whole band) the input counts as silence
  real onsetSens = 0.5;              // hit sensitivity 0..1
  // readouts
  real now = 0;                      // seconds of audio analysed (rebased every 1000 s to keep float precision)
  real dbAll = -120;                 // band power 35 Hz – 10 kHz, dBFS
  int bands() const { return nb_; }

private:
  void fft();
  real level(Agc& a, real db, real rel);
  bool detect(int ev, Det& d, real flux, int kind);
  void fire(int ev, real strength);
  real recentIoi(int ev) const;
  real lowRelease() const;
  int hitsSince(int ev, real t) const;
  void onBeat(real strength, bool silent);
  void estimateTempo();
  real acAt(const real* e, int n, real Lf) const;
  void rebase(real by);

  // signal path
  real buf_[FFT_N], re_[FFT_N], im_[FFT_N], win_[FFT_N], cos_[NBIN], sin_[NBIN], pw_[NBIN];
  uint16_t rev_[FFT_N];
  real dcX_ = 0, dcY_ = 0;
  // bands
  int nb_ = 0; uint8_t bLo_[MAX_BANDS], bHi_[MAX_BANDS], bRegion_[MAX_BANDS];
  real bDb_[MAX_BANDS], prevF_[MAX_BANDS], prevB_[MAX_BANDS], sf_[3][MAX_BANDS];
  int sfN_ = 0;
  // levels
  Agc agc_[4];
  real centroid_ = 0, loudPk_ = -120, loudS_ = -120, loudL_ = -120, lsm_ = -120, riseMax_ = 3;
  real loudHist_[16]; int lhN_ = 0; real lastHistT_ = -1;
  real audioSince_ = -1;
  // hit classification
  real fr_[4], fref_[4], fh_[9][4], jump_[4], gref_ = -140;
  int fhN_ = 0;
  real kickJ_ = 12, spillS_ = -10, spillH_ = -10, lastKickGap_ = 0;
  real kcT_[24], kcV_[24]; int kcN_ = 0;     // recent kick candidates (time, feature) for the kick / bass-note split
  bool kickSplit(real feat);
  Det det_[4];                      // kick, bassHit, snare, hat
  HitLog hits_[EV_N];
  // tempo / beat
  real oe_[ONSET_N]; int oeHead_ = 0, oeN_ = 0;
  real ohMean_ = 0, ohVar_ = 0, oMax_ = 1, tp1_ = 0, tp2_ = 0;
  real tempo_ = 0, period_ = 0, conf_ = 0, next_ = 0, acc_ = 0.6, lastEst_ = 0, lastGridHit_ = -99, lastBeat_ = -9;
  real pHist_[8]; int pHN_ = 0;
  real alt_[3]; int altN_ = 0;
  real vote_ = 0, gridFit_ = 0.5;
  bool rhythmic_ = false, beatPresent_ = false;
  real barAcc_[4]; int beatIdx_ = 0, downIdx_ = 0;
  real lastDrop_ = -99;
  real lin_[ONSET_N], ac_[100];
};

// ---------------------------------------------------------------- effects
enum Pattern : uint8_t { PAT_DRIFT, PAT_SPARKLE, PAT_METER, PAT_GLOW };
enum Mode : uint8_t { MODE_FALL, MODE_CEILING, MODE_VORTEX };
enum Layout : uint8_t { LAY_STRIP, LAY_RING, LAY_MATRIX };
// routing sources: 0 = off, then the events, then the levels
enum Src : uint8_t { S_NONE = 0, S_EV = 1, S_LV = 1 + EV_N, S_N = 1 + EV_N + LV_N };
// effects that audio can drive (the 💡 LED strip scene's routable effects, minus the on-screen-only ones)
enum Target : uint8_t { T_SPEED, T_PUSH, T_SIZE, T_SPAWN, T_DENSITY, T_BRIGHT, T_TWINKLE, T_HUE, T_FLASH, T_TURB, T_WIND, T_TRAILS, T_N };

struct Route { uint8_t src; real amt; };

struct Look {
  const char* name;
  uint8_t pattern, mode;
  uint32_t colA, colB;               // sRGB 0xRRGGBB
  real bright, hueSpread, hueCycle, sat, speed, wind, turb, trails, size, density;
};
extern const Look LOOKS[];
extern const int NUM_LOOKS;
extern const Route ROUTING[T_N];     // "Tuned for music" (the EDM / House layering from index.html)

class Effects {
public:
  Effects();
  void begin(int n, int layout, int cols);    // the physical LEDs, in wiring order
  void setLook(int i);
  int look() const { return look_; }
  // one frame: dt seconds since the last one; writes n × RGB bytes (linear PWM values, power-limit not applied)
  void render(const Features& f, real dt, uint8_t* rgb);
  real master = 0.6f;                         // overall brightness 0..1
  real cycleMin = 0;                          // move to the next look every N minutes (0 = off)
  int n() const { return n_; }

private:
  struct Norm { real pk, lo, hi, v; uint8_t init; };
  struct Spark { uint32_t t0; real x, y, vx, vy, life, s, sp; };
  real srcRaw(const Features& f, int src) const;
  void updateNorm(const Features& f, real dt);
  real amt(const Features& f, int t) const;
  real sv(int t) const;
  real rv(const Features& f, int t) const { return amt(f, t) * sv(t); }
  bool isEv(int t) const;
  int newEvents(const Features& f, int t);
  void colAt(real s, real dh, real* out) const;
  void add(int i, const real* c, real a);
  void splat(real x, real y, real w, const real* c, real a);
  void spark(int i, const real* c, real a);
  void spawn(real n);
  real tOf(int i) const;
  real distOf(int i) const;
  real rnd();

  int n_ = 0, layout_ = LAY_STRIP, cols_ = 1, rows_ = 1, look_ = 0;
  int16_t grid_[MAX_LEDS + MAX_COLS];
  uint16_t gx_[MAX_LEDS], gy_[MAX_LEDS];
  real acc_[MAX_LEDS * 3], cur_[MAX_LEDS * 3], spk_[MAX_LEDS], spkCol_[MAX_LEDS * 3];
  real seeds_[MAX_FLAKES * 4], bars_[MAX_COLS];
  Spark sparks_[MAX_SPARKS]; int nSparks_ = 0;
  real A_[3], B_[3];
  Norm norm_[S_N];
  uint32_t seen_[T_N]; uint8_t seenOk_[T_N];
  uint32_t rng_ = 0x9e3779b9u;
  uint32_t ms_ = 0; real msFrac_ = 0;         // effect clock (integer ms, so it never loses precision)
  real dtime_ = 0, cycleT_ = 0;
  // visual state (index.html's V)
  real phase_ = 0, wind_ = 0, hue_ = 0, hueKick_ = 0, hueKickT_ = 0, spawnAcc_ = 0, spkAcc_ = 0, lvl_ = 0, pk_ = 0;
  // this frame's visuals (index.html's vis)
  real brightMul_ = 1, pulse_ = 1, density_ = 1, twinkle_ = 0, flash_ = 0, push_ = 0, hueNow_ = 0, turbMul_ = 1, trails_ = 0;
};

// Current limit: scales the frame down so the LEDs stay under maxMa (WS2812B ≈ 20 mA per channel at full drive,
// ≈ 1 mA per LED idle). Integer maths, applied after render() on the device and in the simulator alike.
// Returns the scale applied, in 1/256 (256 = no limit needed).
int limitPower(uint8_t* rgb, int n, int maxMa);

// helpers shared with the tests
uint32_t hash32(uint32_t x);
real hash01(uint32_t x);
real gauss(real d2);                          // exp(-d2) for d2 >= 0, from a table (0 beyond 6.25)
}  // namespace snow
