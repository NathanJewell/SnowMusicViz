// LED effects: a port of index.html's 💡 LED strip scene (computeVisuals + ledCompute), with a fixed
// "Tuned for music" routing. Every line here has a twin in sim/snowcore.js; keep them in step.
//
// Per frame: a few exp/sin per flake (≤ 160 flakes, each a Gaussian dab a few LEDs wide, from a lookup table),
// one hue rotation per colour used, and O(LEDs) passes for trails and output. No allocation, no doubles.
//
// Long-running: the effect clock is an integer millisecond count, and the accumulating phases wrap (the flake
// phase every ~3 h, the wind every ~18 h); a wrap moves the flakes once, which reads as nothing in the motion.
#include "snowcore.h"

namespace snow {

namespace {
constexpr real TAU = real(6.283185307179586);
inline real mn(real a, real b) { return a < b ? a : b; }
inline real mx(real a, real b) { return a > b ? a : b; }
inline real clamp01(real v) { return v < 0 ? 0 : v > 1 ? 1 : v; }
inline real fract(real x) { return x - std::floor(x); }
inline real fab(real v) { return v < 0 ? -v : v; }
inline real sstep(real a, real b, real x) { const real t = clamp01((x - a) / (b - a)); return t * t * (3 - 2 * t); }
inline real softTop(real x) { return x <= 0 ? 0 : x < real(0.8) ? x : real(0.8) + real(0.2) * (1 - std::exp(-(x - real(0.8)) / real(0.2))); }
inline real wander(real x, real sd) { return real(0.5) * std::sin(x * real(0.71) + sd * real(12.9)) + real(0.3) * std::sin(x * real(1.37) + sd * real(4.1)) + real(0.2) * std::sin(x * real(2.93) + sd * real(7.7)); }
constexpr int GT_N = 256;
real GT[GT_N + 2];
bool gtReady = false;
const real BURST_SIZE = 400, BURST_LIFE = real(3.5), DRIFT = real(0.5), DRIFT_PERIOD = 90;   // the Snowfall defaults
}  // namespace

uint32_t hash32(uint32_t x) { x ^= x >> 16; x *= 0x7feb352du; x ^= x >> 15; x *= 0x846ca68bu; x ^= x >> 16; return x; }
real hash01(uint32_t x) { return real(hash32(x) >> 8) * real(1.0 / 16777216.0); }
real gauss(real d2) {
  if (!gtReady) { for (int i = 0; i <= GT_N + 1; i++) GT[i] = std::exp(-real(i) * real(6.25) / GT_N); gtReady = true; }
  if (!(d2 < real(6.25))) return 0;
  const real f = d2 * (GT_N / real(6.25)); const int i = (int)f;
  return GT[i] + (GT[i + 1] - GT[i]) * (f - i);
}

int limitPower(uint8_t* rgb, int n, int maxMa) {
  uint32_t sum = 0;
  for (int i = 0; i < n * 3; i++) sum += rgb[i];
  const uint32_t ma = (uint32_t)n + sum * 20u / 255u;
  if (maxMa <= 0 || ma <= (uint32_t)maxMa) return 256;
  const int32_t budget = maxMa - n;
  const uint32_t scale = budget <= 0 ? 0 : (uint32_t)((uint64_t)budget * 255u * 256u / (sum * 20u));
  for (int i = 0; i < n * 3; i++) rgb[i] = (uint8_t)((rgb[i] * scale) >> 8);
  return (int)scale;
}

// name, pattern, mode, colour A, colour B, brightness, hue spread, hue cycle, saturation, speed, wind, turbulence, trails, size, density
// (the 💡 LED looks of index.html, plus its ❄ Snowfall defaults and two snow presets)
const Look LOOKS[] = {
  { "Snowfall",        PAT_DRIFT,   MODE_CEILING, 0xbfe6ff, 0xffffff, real(0.8), 0,          0,           1,          1,          real(0.15), real(0.6), real(0.35), 1,          1 },
  { "Snow drift",      PAT_DRIFT,   MODE_FALL,    0xbfe6ff, 0xffffff, real(0.8), 0,          0,           1,          1,          real(0.15), real(0.6), real(0.35), 1,          1 },
  { "Sparkle on hits", PAT_SPARKLE, MODE_CEILING, 0xcfeaff, 0xffe9c4, real(0.9), real(0.1),  0,           1,          1,          real(0.15), real(0.6), real(0.35), 1,          1 },
  { "Level meter",     PAT_METER,   MODE_FALL,    0x5effc3, 0xff4a6a, real(0.7), real(0.3),  0,           1,          1,          real(0.15), real(0.6), real(0.35), 1,          1 },
  { "Soft wash",       PAT_GLOW,    MODE_FALL,    0xffcf8a, 0x8ab8ff, real(0.6), real(0.25), 0,           1,          real(0.6),  real(0.15), real(0.6), real(0.5),  1,          1 },
  { "Rainbow chase",   PAT_DRIFT,   MODE_VORTEX,  0xff3df2, 0x2de2ff, real(0.9), real(0.8),  real(0.35),  real(1.3),  real(1.4),  real(0.15), real(0.6), real(0.35), 1,          1 },
  { "Aurora",          PAT_DRIFT,   MODE_FALL,    0x5effc3, 0x7a6bff, real(0.8), real(0.35), real(0.12),  real(1.2),  real(0.5),  real(0.25), real(0.8), real(0.7),  real(1.2),  real(1.29) },
  { "Rave storm",      PAT_DRIFT,   MODE_VORTEX,  0xff3df2, 0x2de2ff, real(0.9), real(0.6),  real(0.35),  real(1.3),  real(1.6),  0,          real(0.8), real(0.6),  1,          real(3.14) },
};
const int NUM_LOOKS = sizeof(LOOKS) / sizeof(LOOKS[0]);

// "Tuned for music" — index.html's EDM / House layering: base pulse (speed ← beat clock, size ← bass hits),
// accents (shockwave ← kick, bursts ← snare), texture (twinkle ← hats), arc (turbulence ← build, brightness and
// density ← loudness, flash and hue jump ← drops). Measured there on 32 real songs.
const Route ROUTING[T_N] = {
  { S_EV + EV_BEAT, real(1.1) },     // T_SPEED
  { S_EV + EV_KICK, real(1.0) },     // T_PUSH   (shockwave)
  { S_EV + EV_BASSHIT, real(1.2) },  // T_SIZE   (flake width)
  { S_EV + EV_SNARE, real(1.0) },    // T_SPAWN  (sparkle burst)
  { S_LV + LV_LOUD, real(0.5) },     // T_DENSITY
  { S_LV + LV_LOUD, real(0.6) },     // T_BRIGHT
  { S_EV + EV_HAT, real(1.3) },      // T_TWINKLE
  { S_EV + EV_DROP, real(0.9) },     // T_HUE
  { S_EV + EV_DROP, real(0.8) },     // T_FLASH
  { S_LV + LV_BUILD, real(1.4) },    // T_TURB   (wobble)
  { S_NONE, 0 },                     // T_WIND   (drift gust)
  { S_NONE, 0 },                     // T_TRAILS
};

Effects::Effects() {
  for (int i = 0; i < MAX_FLAKES * 4; i++) seeds_[i] = rnd();
  for (int i = 0; i < S_N; i++) { norm_[i].pk = real(0.3); norm_[i].lo = norm_[i].hi = norm_[i].v = 0; norm_[i].init = 0; }
  for (int i = 0; i < T_N; i++) { seen_[i] = 0; seenOk_[i] = 0; }
  for (int i = 0; i < MAX_COLS; i++) bars_[i] = 0;
  begin(60, LAY_STRIP, 16);
  setLook(0);
}

real Effects::rnd() { uint32_t x = rng_; x ^= x << 13; x ^= x >> 17; x ^= x << 5; rng_ = x; return real(x >> 8) * real(1.0 / 16777216.0); }

// where each LED sits, in wiring order (pixel 0 is the first one on the data line); matrices are serpentine
void Effects::begin(int n, int layout, int cols) {
  n_ = n < 1 ? 1 : n > MAX_LEDS ? MAX_LEDS : n;
  layout_ = layout == LAY_RING || layout == LAY_MATRIX ? layout : LAY_STRIP;
  if (layout_ == LAY_MATRIX) {
    cols_ = cols < 1 ? 1 : cols > MAX_COLS ? MAX_COLS : cols; if (cols_ > n_) cols_ = n_;
    rows_ = (n_ + cols_ - 1) / cols_;
    for (int i = 0; i < cols_ * rows_; i++) grid_[i] = -1;
    for (int i = 0; i < n_; i++) {
      const int r = i / cols_, c0 = i % cols_, c = r % 2 ? cols_ - 1 - c0 : c0;
      gx_[i] = (uint16_t)c; gy_[i] = (uint16_t)r; grid_[r * cols_ + c] = (int16_t)i;
    }
  } else {
    cols_ = n_; rows_ = 1;
    for (int i = 0; i < n_; i++) { gx_[i] = (uint16_t)i; gy_[i] = 0; }
  }
  for (int i = 0; i < MAX_LEDS * 3; i++) { acc_[i] = 0; cur_[i] = 0; spkCol_[i] = 0; }
  for (int i = 0; i < MAX_LEDS; i++) spk_[i] = 0;
  nSparks_ = 0;
}

void Effects::setLook(int i) {
  look_ = ((i % NUM_LOOKS) + NUM_LOOKS) % NUM_LOOKS;
  const Look& L = LOOKS[look_];
  for (int c = 0; c < 3; c++) {
    A_[c] = std::pow(real((L.colA >> (16 - 8 * c)) & 255) / 255, real(2.2));
    B_[c] = std::pow(real((L.colB >> (16 - 8 * c)) & 255) / 255, real(2.2));
  }
  hue_ = hueKick_ = hueKickT_ = 0; cycleT_ = 0;
}

real Effects::srcRaw(const Features& f, int src) const {
  if (src >= S_LV) return f.lv[src - S_LV];
  if (src >= S_EV) return f.env[src - S_EV];
  return 0;
}
bool Effects::isEv(int t) const { const int s = ROUTING[t].src; return s >= S_EV && s < S_LV; }
real Effects::amt(const Features& f, int t) const {
  const int s = ROUTING[t].src;
  if (s == S_NONE) return 0;
  if (!f.live && s >= S_LV) return 0;          // level-driven effects rest at neutral without audio
  return ROUTING[t].amt;
}
real Effects::sv(int t) const { const int s = ROUTING[t].src; return s == S_NONE ? 0 : norm_[s].v; }

// Auto-scale: hits divided by the strongest recent hit; levels stretched between their running 5th and 95th
// percentiles (streaming quantile estimates instead of index.html's 10 s sorted history), soft knee on top.
void Effects::updateNorm(const Features& f, real dt) {
  for (int s = 1; s < S_N; s++) {
    bool used = false;
    for (int t = 0; t < T_N; t++) if (ROUTING[t].src == s) used = true;
    if (!used) continue;
    Norm& n = norm_[s];
    const real raw = srcRaw(f, s);
    if (s < S_LV) {
      n.pk = mx(raw, mx(n.pk * std::exp(-dt * real(0.08)), real(0.15)));
      n.v = clamp01(raw / n.pk);
    } else {
      if (!n.init) { n.lo = n.hi = raw; n.init = 1; }
      const real eta = dt * real(0.5);
      n.lo += eta * (raw > n.lo ? real(0.05) : real(-0.95));
      n.hi += eta * (raw > n.hi ? real(0.95) : real(-0.05));
      const real span = mx(n.hi - n.lo, s == S_LV + LV_TONE ? real(0.08) : real(0.2));
      n.v = softTop((raw - n.lo) / span);
    }
  }
}

int Effects::newEvents(const Features& f, int t) {
  const int s = ROUTING[t].src;
  if (!(s >= S_EV && s < S_LV)) return 0;
  const uint32_t c = f.count[s - S_EV];
  if (!seenOk_[t]) { seenOk_[t] = 1; seen_[t] = c; return 0; }
  const uint32_t d = c - seen_[t]; seen_[t] = c;
  return d > 4 ? 4 : (int)d;
}

// palette: mix A → B, rotate the hue around the grey axis, set the saturation
void Effects::colAt(real s, real dh, real* out) const {
  const Look& L = LOOKS[look_];
  const real r = A_[0] + (B_[0] - A_[0]) * s, g = A_[1] + (B_[1] - A_[1]) * s, b = A_[2] + (B_[2] - A_[2]) * s;
  const real a = (hueNow_ + L.hueSpread * (s - real(0.5)) + dh) * TAU, cs = std::cos(a), k = real(0.57735) * std::sin(a), m = (r + g + b) / 3 * (1 - cs);
  const real r2 = r * cs + k * (b - g) + m, g2 = g * cs + k * (r - b) + m, b2 = b * cs + k * (g - r) + m;
  const real y = real(0.2126) * r2 + real(0.7152) * g2 + real(0.0722) * b2;
  out[0] = mx(0, y + (r2 - y) * L.sat); out[1] = mx(0, y + (g2 - y) * L.sat); out[2] = mx(0, y + (b2 - y) * L.sat);
}

void Effects::add(int i, const real* c, real a) {
  if (i < 0 || i >= n_ || !(a > real(0.002))) return;
  real* o = acc_ + i * 3; o[0] += c[0] * a; o[1] += c[1] * a; o[2] += c[2] * a;
}

// a soft dot at chain position x (0..1, strips and rings) or grid point (x, y) (matrix); w = radius in LEDs
void Effects::splat(real x, real y, real w, const real* c, real a) {
  if (!(a > real(0.002))) return;
  w = mx(real(0.35), w);
  if (layout_ != LAY_MATRIX) {
    const bool ring = layout_ == LAY_RING;
    const real ctr = x * (ring ? n_ : (n_ - 1 > 1 ? n_ - 1 : 1));
    const int lo = (int)std::floor(ctr - real(2.5) * w), hi = (int)std::ceil(ctr + real(2.5) * w);
    for (int j = lo; j <= hi; j++) { const real d = (j - ctr) / w; add(ring ? ((j % n_) + n_) % n_ : j, c, a * gauss(d * d)); }
  } else {
    int y0 = (int)std::floor(y - real(2.5) * w), y1 = (int)std::ceil(y + real(2.5) * w), x0 = (int)std::floor(x - real(2.5) * w), x1 = (int)std::ceil(x + real(2.5) * w);
    if (y0 < 0) y0 = 0;
    if (y1 > rows_ - 1) y1 = rows_ - 1;
    if (x0 < 0) x0 = 0;
    if (x1 > cols_ - 1) x1 = cols_ - 1;
    for (int gy = y0; gy <= y1; gy++)
      for (int gx = x0; gx <= x1; gx++) {
        const int i = grid_[gy * cols_ + gx]; if (i < 0) continue;
        const real dx = (gx - x) / w, dy = (gy - y) / w; add(i, c, a * gauss(dx * dx + dy * dy));
      }
  }
}

void Effects::spark(int i, const real* c, real a) {
  if (i < 0 || i >= n_) return;
  if (a >= spk_[i]) { spk_[i] = a; spkCol_[i * 3] = c[0]; spkCol_[i * 3 + 1] = c[1]; spkCol_[i * 3 + 2] = c[2]; }
}

// a burst: a few sparks shooting out from one point of the strip
void Effects::spawn(real n) {
  int k = (int)std::floor(n / BURST_SIZE * 8 + real(0.5));
  if (k < 1) k = 1;
  if (k > 14) k = 14;
  const real ox = rnd(), oy = rnd();
  for (int j = 0; j < k; j++) {
    if (nSparks_ == MAX_SPARKS) { for (int q = 1; q < MAX_SPARKS; q++) sparks_[q - 1] = sparks_[q]; nSparks_--; }
    Spark& p = sparks_[nSparks_++];
    p.t0 = ms_; p.x = ox; p.y = oy;
    p.vx = rnd() * 2 - 1; p.vy = rnd() * 2 - 1;
    p.life = BURST_LIFE * (real(0.25) + real(0.2) * rnd());
    p.s = rnd(); p.sp = 1;
  }
  if (LOOKS[look_].pattern == PAT_SPARKLE) {
    const real white[3] = { 1, 1, 1 };
    for (int j = 0; j < k * 3; j++) spark((int)std::floor(rnd() * n_), white, 1);
  }
}

real Effects::tOf(int i) const { return layout_ == LAY_RING ? real(i) / n_ : n_ > 1 ? real(i) / (n_ - 1) : real(0.5); }
// how far an LED is from the middle (ring: from the top), 0..1 — for meters and shockwaves
real Effects::distOf(int i) const {
  if (layout_ == LAY_MATRIX) {
    const real dx = gx_[i] - (cols_ - 1) / real(2), dy = gy_[i] - (rows_ - 1) / real(2);
    const real den = real(0.5) * std::sqrt(real(cols_ * cols_ + rows_ * rows_));
    return mn(1, std::sqrt(dx * dx + dy * dy) / (den > 0 ? den : 1));
  }
  const real t = tOf(i);
  return layout_ == LAY_RING ? mn(t, 1 - t) * 2 : fab(t - real(0.5)) * 2;
}

void Effects::render(const Features& f, real dt, uint8_t* rgb) {
  // --- clocks
  msFrac_ += dt * 1000;
  const uint32_t whole = (uint32_t)std::floor(msFrac_);
  ms_ += whole; msFrac_ -= whole;
  const real now = real(ms_ % 1000000u) / 1000;
  dtime_ += dt; if (dtime_ > 36000) dtime_ -= 36000;
  if (cycleMin > 0) { cycleT_ += dt; if (cycleT_ >= cycleMin * 60) setLook(look_ + 1); }
  const Look& L = LOOKS[look_];
  const int n = n_; const bool M = layout_ == LAY_MATRIX, ring = layout_ == LAY_RING;
  const int cols = cols_, rows = rows_;

  // --- audio → visuals (computeVisuals)
  updateNorm(f, dt);
  const real dA = DRIFT, tt = dtime_ * TAU / DRIFT_PERIOD;
  const real speedB = L.speed * (1 + real(0.35) * dA * wander(tt, 1));
  const real windB = L.wind * (1 + real(0.5) * dA * wander(tt * real(0.8), 2)) + real(0.06) * dA * wander(tt * real(0.5), 9);
  {
    const real a = amt(f, T_SPEED), v = sv(T_SPEED);
    const real surge = isEv(T_SPEED) ? 1 + 6 * a * v : mx(real(0.05), 1 - a + a * (real(0.2) + real(1.6) * v));
    phase_ += dt * speedB * surge; if (phase_ > 10000) phase_ -= 10000;
  }
  push_ = rv(f, T_PUSH);
  pulse_ = 1 + real(0.9) * rv(f, T_SIZE);
  wind_ += dt * (windB * mx(real(0.25), speedB) + real(3.5) * rv(f, T_WIND) * (L.wind < 0 ? -1 : 1));
  if (wind_ > 50000) wind_ -= 50000; else if (wind_ < -50000) wind_ += 50000;
  density_ = clamp01(1 - mn(amt(f, T_DENSITY), real(1.15)) * (1 - sv(T_DENSITY)) * real(0.85));
  { const real ab = amt(f, T_BRIGHT); brightMul_ = (1 - real(0.6) * mn(ab, 1)) + real(1.1) * ab * sv(T_BRIGHT); }
  twinkle_ = real(1.6) * rv(f, T_TWINKLE);
  { const real r = rv(f, T_FLASH); flash_ = mn(real(1.2), real(0.8) * r * r); }
  if (isEv(T_HUE)) { const int ne = newEvents(f, T_HUE); if (ne > 0) hueKickT_ += real(0.12) * amt(f, T_HUE) * (ne > 1 ? ne : 1) * (real(0.5) + real(0.5) * sv(T_HUE)); }
  else hueKickT_ = real(0.25) * rv(f, T_HUE);
  hueKick_ += (hueKickT_ - hueKick_) * (1 - std::exp(-dt * 6));
  if (hueKickT_ > 1 && hueKick_ > 1) { hueKickT_ -= 1; hueKick_ -= 1; }
  hue_ = fract(hue_ + dt * L.hueCycle * real(0.08));
  hueNow_ = hue_ + hueKick_;
  turbMul_ = (1 + real(2.5) * rv(f, T_TURB)) * (1 + real(0.5) * dA * wander(tt * real(1.3), 3));
  trails_ = mn(real(0.97), L.trails + (real(0.97) - L.trails) * mn(1, real(0.8) * rv(f, T_TRAILS)));
  {
    real burst = 0;
    if (isEv(T_SPAWN)) { const int ne = newEvents(f, T_SPAWN); if (ne > 0) burst = BURST_SIZE * amt(f, T_SPAWN) * (real(0.4) + real(0.6) * sv(T_SPAWN)) * (ne < 2 ? ne : 2); }
    else { spawnAcc_ += dt * rv(f, T_SPAWN) * BURST_SIZE * real(1.5); if (spawnAcc_ >= BURST_SIZE * real(0.5)) { burst = spawnAcc_; spawnAcc_ = 0; } }
    if (burst >= 1) spawn(burst);
  }

  // --- the pattern (ledCompute)
  for (int i = 0; i < n * 3; i++) acc_[i] = 0;
  const real bright = brightMul_;
  real c[3];
  if (L.pattern == PAT_SPARKLE) {
    // glints: random LEDs flare up — more of them with the twinkle route (hi-hats) and density
    spkAcc_ += dt * n * (real(0.15) + real(1.4) * twinkle_ + real(0.35) * density_);
    while (spkAcc_ >= 1) {
      spkAcc_ -= 1;
      const int i = (int)std::floor(rnd() * n);
      colAt(rnd(), 0, c);
      const real a = real(0.5) + real(0.5) * rnd();
      spark(i, c, a);
    }
    const real k = std::exp(-dt * (real(2.2) + 5 * (1 - mn(real(0.97), trails_))));
    for (int i = 0; i < n; i++) {
      const real v = spk_[i]; if (!(v > real(0.003))) { spk_[i] = 0; continue; }
      real* o = acc_ + i * 3; const real* s = spkCol_ + i * 3;
      o[0] += s[0] * v * bright; o[1] += s[1] * v * bright; o[2] += s[2] * v * bright;
      spk_[i] = v * k;
    }
  } else if (L.pattern == PAT_METER) {
    auto stretch = [](real v) { return clamp01((v - real(0.12)) / real(0.74)); };
    const real hit = mx(f.env[EV_KICK], mx(real(0.8) * f.env[EV_BEAT], real(0.7) * f.env[EV_SNARE]));
    const real raw = f.live ? real(0.4) * stretch(real(0.65) * f.lv[LV_LOUD] + real(0.35) * f.lv[LV_BASS]) + real(0.6) * hit : real(0.2) + real(0.5) * f.env[EV_BEAT];
    const real lvl = clamp01(raw * (real(0.9) + real(0.25) * (pulse_ - 1)));
    lvl_ += (lvl - lvl_) * (lvl > lvl_ ? real(0.7) : 1 - std::exp(-dt * 5));
    pk_ = mx(lvl_, pk_ - dt * real(0.35));
    if (n == 1) { colAt(lvl_, 0, c); add(0, c, lvl_ * bright); }
    else if (M) {              // a little spectrum: bass on the left … treble on the right
      const real bv[5] = { f.lv[LV_BASS], (f.lv[LV_BASS] + f.lv[LV_MID]) / 2, f.lv[LV_MID], (f.lv[LV_MID] + f.lv[LV_TREBLE]) / 2, f.lv[LV_TREBLE] };
      const real ev[5] = { f.env[EV_KICK], f.env[EV_KICK], f.env[EV_SNARE], f.env[EV_HAT], f.env[EV_HAT] };
      for (int cc = 0; cc < cols; cc++) {
        const real fx = cols > 1 ? real(cc) / (cols - 1) * 4 : 0;
        int i0 = (int)std::floor(fx); if (i0 > 3) i0 = 3;
        const real fr = fx - i0;
        const real tgt = f.live ? real(0.35) * std::pow(stretch(bv[i0] + (bv[i0 + 1] - bv[i0]) * fr), real(1.4)) + real(0.65) * (ev[i0] + (ev[i0 + 1] - ev[i0]) * fr)
                                : real(0.15) + real(0.4) * f.env[EV_BEAT] * (real(0.6) + real(0.4) * hash01((uint32_t)cc));
        real& bar = bars_[cc];
        bar += (tgt - bar) * (tgt > bar ? real(0.7) : 1 - std::exp(-dt * 5));
        for (int r = 0; r < rows; r++) {
          const real h = (rows - r - real(0.5)) / rows;
          if (h <= bar) { colAt(h, 0, c); add(grid_[r * cols + cc], c, (real(0.35) + real(0.65) * h) * bright); }
        }
      }
    } else {
      real top[3]; colAt(1, 0, top);
      for (int i = 0; i < n; i++) {
        const real d = distOf(i);
        if (d <= lvl_) { colAt(d, 0, c); add(i, c, (real(0.3) + real(0.7) * d) * bright); }
        if (fab(d - pk_) < real(1.5) / n) add(i, top, bright);
      }
    }
  } else if (L.pattern == PAT_GLOW) {
    const real base = f.live ? real(0.25) + real(0.75) * clamp01(f.lv[LV_LOUD]) : real(0.5) + real(0.3) * f.env[EV_BEAT];
    const uint32_t tick = ms_ / 83u;                // ≈ 12 Hz shimmer
    const real gain = base * (real(0.85) + real(0.3) * (pulse_ - 1)) * bright * real(0.7);
    for (int i = 0; i < n; i++) {
      const real t = M ? (real(gx_[i]) / (cols > 2 ? cols - 1 : 1) + real(gy_[i]) / (rows > 2 ? rows - 1 : 1)) * real(0.5) : tOf(i);
      const real s = real(0.5) + real(0.5) * std::sin(TAU * (t + phase_ * real(0.02)));
      const real fl = mx(0, 1 + twinkle_ * (hash01((uint32_t)i * 0x9E3779B1u + tick * 0x85EBCA77u) - real(0.5)));
      colAt(s, 0, c); add(i, c, gain * fl);
    }
  } else {
    // snow drift: flakes travel the strip the way they move in the look's mode
    const real dens = std::sqrt(mx(real(200) / 7000, L.density));
    int K = (int)std::floor((M ? std::sqrt(real(n)) * real(1.3) : n * real(0.16)) * dens * (real(0.3) + real(0.7) * density_) + real(0.5));
    if (K < 1) K = 1;
    if (K > MAX_FLAKES) K = MAX_FLAKES;
    const real ph = phase_, sw = real(cols > rows ? cols : rows), turb = L.turb * turbMul_;
    const uint32_t tick = ms_ / 71u;                // ≈ 14 Hz twinkle
    for (int k = 0; k < K; k++) {
      const real s0 = seeds_[k * 4], sv1 = seeds_[k * 4 + 1], sc = seeds_[k * 4 + 2], sb = seeds_[k * 4 + 3];
      const real v = real(0.55) + real(0.9) * sv1;
      const real tw = mx(0, 1 + twinkle_ * (hash01((uint32_t)k * 0x9E3779B1u + tick * 0x85EBCA77u) - real(0.5)) * real(1.5));
      const real wob = std::sin(now * (real(0.6) + sv1) + s0 * 40) * real(0.5) * turb;   // a little sway, like flakes in turbulence
      real w = (M ? real(0.4) + real(0.5) * sb : real(0.55) + real(0.9) * sb) * L.size * pulse_, a = (real(0.45) + real(0.55) * sb) * tw, x, y = 0;
      if (L.mode == MODE_CEILING) {           // toward you: born in the middle, growing as they spread out
        const real d = fract(s0 + ph * v * real(0.035));
        a *= sstep(0, real(0.2), d) * (real(0.35) + real(0.9) * d); w *= real(0.45) + real(1.4) * d;
        if (M) { const real an = sc * TAU + real(0.2) * wob; x = (cols - 1) / real(2) + std::cos(an) * d * sw * real(0.75); y = (rows - 1) / real(2) + std::sin(an) * d * sw * real(0.75); }
        else x = ring ? fract(real(0.5) + (sc < real(0.5) ? real(-0.5) : real(0.5)) * d) : real(0.5) + (sc < real(0.5) ? real(-0.5) : real(0.5)) * d + wob / n;
      } else if (L.mode == MODE_VORTEX) {     // spiral: a quick chase round the strip / a whirl round the middle
        const real an = s0 + ph * v * real(0.09);
        if (M) { const real rad = (real(0.15) + real(0.85) * sc) * sw * real(0.5); x = (cols - 1) / real(2) + std::cos(an * TAU) * rad; y = (rows - 1) / real(2) + std::sin(an * TAU) * rad; }
        else x = fract(an);
        a *= real(0.7) + real(0.3) * std::sin(now * 3 + k);
      } else {                                // fall: along the strip (or down the matrix), pushed by the wind
        const real d = fract(s0 + ph * v * real(0.05));
        if (M) { y = d * (rows + 3) - real(1.5); x = std::fmod(std::fmod(sc * cols + wind_ * real(0.08) + wob, real(cols)) + cols, real(cols)); }
        else x = fract(d + wind_ * real(0.01) + wob / n);
      }
      colAt(sc, 0, c);
      splat(x, y, w, c, a * bright);
    }
  }
  // --- bursts: sparks shooting out from one point
  for (int j = nSparks_ - 1; j >= 0; j--) {
    const Spark& p = sparks_[j];
    const real fr = real(ms_ - p.t0) / 1000 / p.life;
    if (fr >= 1) { for (int q = j + 1; q < nSparks_; q++) sparks_[q - 1] = sparks_[q]; nSparks_--; continue; }
    const real go = (1 - (1 - fr) * (1 - fr)) * p.sp, a = (1 - fr) * (1 - fr) * real(1.2) * bright;
    colAt(p.s, 0, c);
    if (M) splat(p.x * (cols - 1) + p.vx * go * cols * real(0.4), p.y * (rows - 1) + p.vy * go * rows * real(0.4), real(0.8), c, a);
    else { const real x = p.x + p.vx * go * real(0.25); splat(ring ? fract(x) : x, 0, real(0.8), c, a); }
  }
  // --- shockwave: a band of light running out from the middle while the push envelope decays
  const real pa = mn(real(1.5), push_);
  if (pa > real(0.02)) {
    const real R = 1 - clamp01(sv(T_PUSH));
    colAt(1, real(0.04), c);
    for (int i = 0; i < n; i++) { const real d = (distOf(i) - R) / real(0.14); add(i, c, pa * real(0.9) * gauss(d * d) * bright); }
  }
  // --- flash (drops): the whole strip
  if (flash_ > real(0.01)) { colAt(0, 0, c); for (int i = 0; i < n; i++) add(i, c, flash_ * real(0.9)); }
  // --- trails: LEDs fade out instead of snapping off; then out to 8 bits (each channel saturates, like the chip)
  const real keep = trails_ > 0 ? std::pow(trails_, dt * 60) : 0, out = L.bright * master;
  for (int o = 0; o < n * 3; o++) {
    const real v = acc_[o], cv = cur_[o] * keep;
    cur_[o] = v > cv ? v : cv;
    const real b = cur_[o] * out;
    rgb[o] = b >= 1 ? 255 : (uint8_t)(b * 255 + real(0.5));
  }
}

}  // namespace snow
