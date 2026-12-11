// Music analysis: a lean port of index.html's audio engine (processSpectrum / detect / estimateTempo / onBeat).
// Every line here has a twin in sim/snowcore.js; keep them in step (test/parity.sh checks it).
//
// Per frame (86/s): one 512-point FFT, ~30 log10 calls, a few hundred multiply-adds. Every 0.33 s a tempo
// estimate (autocorrelation of 5.9 s of onset envelope over 62 lags ≈ 30k multiply-adds).
#include "snowcore.h"

namespace snow {

namespace {
constexpr real DT = real(HOP) / real(SR);
constexpr real BIN_HZ = real(SR) / real(FFT_N);
const real DECAY[EV_N] = { 6, 8, 9, 7, 16, 3, real(1.1) };   // base envelope decay (1/s)
enum { K_KICK, K_BASS, K_SNARE, K_HAT };                     // detectors
enum { F_SUB, F_LOWB, F_SN, F_HI };                          // hit-classification bands
inline real mn(real a, real b) { return a < b ? a : b; }
inline real mx(real a, real b) { return a > b ? a : b; }
inline real clamp01(real v) { return v < 0 ? 0 : v > 1 ? 1 : v; }
inline real fab(real v) { return v < 0 ? -v : v; }
inline real kRate(real rate) { return 1 - std::exp(-DT * rate); }          // one-pole step toward a target, rate in 1/s
inline real ease(real cur, real tgt, real up, real down) { return cur + (tgt - cur) * kRate(tgt > cur ? up : down); }
inline real dB(real p) { return 10 * std::log10(p + real(1e-12)); }
inline real wrapP(real x, real P) { return std::fmod(std::fmod(x, P) + real(1.5) * P, P) - real(0.5) * P; }   // nearest grid offset
inline int bin(real hz) { return (int)std::floor(hz / BIN_HZ + real(0.5)); }
}  // namespace

Analyzer::Analyzer() {
  for (int i = 0; i < FFT_N; i++) win_[i] = real(0.5) - real(0.5) * std::cos(real(6.283185307179586) * i / FFT_N);
  for (int i = 0; i < NBIN; i++) { cos_[i] = std::cos(real(6.283185307179586) * i / FFT_N); sin_[i] = std::sin(real(6.283185307179586) * i / FFT_N); }
  for (int i = 0; i < FFT_N; i++) { int r = 0; for (int b = 1, j = i; b < FFT_N; b <<= 1, j >>= 1) r = (r << 1) | (j & 1); rev_[i] = (uint16_t)r; }
  // log-spaced bands 40 Hz – 10 kHz; neighbours that would share a bin are merged
  nb_ = 0;
  for (int k = 0; k < MAX_BANDS; k++) {
    const real f0 = real(40) * std::pow(real(250), real(k) / MAX_BANDS), f1 = real(40) * std::pow(real(250), real(k + 1) / MAX_BANDS);
    int b0 = bin(f0); if (b0 < 1) b0 = 1;
    int b1 = bin(f1) - 1; if (b1 < b0) b1 = b0;
    if (nb_ && b0 <= bHi_[nb_ - 1]) { if (b1 > bHi_[nb_ - 1]) bHi_[nb_ - 1] = (uint8_t)b1; continue; }
    bLo_[nb_] = (uint8_t)b0; bHi_[nb_] = (uint8_t)b1; nb_++;
  }
  for (int k = 0; k < nb_; k++) {
    const int c = (bLo_[k] + bHi_[k]) / 2;          // regions follow index.html: kick 35–110 Hz, snare 1–5 kHz, hat 7 kHz+
    bRegion_[k] = c <= 3 ? 1 : (c >= 23 && c <= 116) ? 2 : c >= 163 ? 3 : 0;
  }
  reset();
}

void Analyzer::reset() {
  for (int i = 0; i < EV_N; i++) { F.env[i] = 0; F.count[i] = 0; hits_[i].head = 0; hits_[i].n = 0; hits_[i].ioi = 0; }
  for (int i = 0; i < LV_N; i++) F.lv[i] = 0;
  F.bpm = 0; F.live = 0;
  now = 0; dbAll = -120; dcX_ = dcY_ = 0;
  for (int i = 0; i < FFT_N; i++) buf_[i] = 0;
  for (int i = 0; i < 4; i++) { agc_[i].sm = -120; agc_[i].ref = -120; agc_[i].lo = -120; fref_[i] = -110; jump_[i] = 0; fr_[i] = -120; }
  for (int j = 0; j < 9; j++) for (int i = 0; i < 4; i++) fh_[j][i] = -110;
  fhN_ = 0; gref_ = -140;
  for (int k = 0; k < MAX_BANDS; k++) { prevF_[k] = -110; prevB_[k] = -110; bDb_[k] = -120; sf_[0][k] = sf_[1][k] = sf_[2][k] = -120; }
  sfN_ = 0;
  centroid_ = 0; loudPk_ = -120; loudS_ = loudL_ = lsm_ = -120; riseMax_ = 3; lhN_ = 0; lastHistT_ = -1; audioSince_ = -1;
  kickJ_ = 12; spillS_ = -10; spillH_ = -10; lastKickGap_ = 0; kcN_ = 0;
  const real refr[4] = { real(0.11), real(0.07), real(0.1), real(0.06) };
  for (int i = 0; i < 4; i++) { Det& d = det_[i]; d.mean = d.var = d.med = d.q95 = d.p1 = d.p2 = d.thr = 0; d.scale = 1; d.last = -9; d.refr = refr[i]; d.max = 1; d.n = 0; }
  for (int i = 0; i < ONSET_N; i++) oe_[i] = 0;
  oeHead_ = oeN_ = 0; ohMean_ = ohVar_ = 0; oMax_ = 1; tp1_ = tp2_ = 0;
  tempo_ = period_ = conf_ = next_ = 0; acc_ = real(0.6); lastEst_ = 0; lastGridHit_ = -99; lastBeat_ = -9;
  pHN_ = 0; altN_ = 0; vote_ = 0; gridFit_ = real(0.5); rhythmic_ = beatPresent_ = false;
  for (int i = 0; i < 4; i++) barAcc_[i] = 0;
  beatIdx_ = downIdx_ = 0; lastDrop_ = -99;
}

// Keep `now` small: float has ~7 digits, so after a day of seconds a 10 ms beat offset would be lost.
void Analyzer::rebase(real by) {
  now -= by;
  for (int e = 0; e < EV_N; e++) for (int i = 0; i < hits_[e].n; i++) hits_[e].t[(hits_[e].head - 1 - i + HIT_HIST) % HIT_HIST] -= by;
  for (int i = 0; i < 4; i++) det_[i].last -= by;
  for (int i = 0; i < kcN_; i++) kcT_[i] -= by;
  if (next_ != 0) next_ -= by;
  lastEst_ -= by; lastGridHit_ -= by; lastBeat_ -= by; lastDrop_ -= by; lastHistT_ -= by;
  if (audioSince_ >= 0) audioSince_ = mx(0, audioSince_ - by);
}

void Analyzer::fft() {
  for (int i = 0; i < FFT_N; i++) { const int j = rev_[i]; if (j > i) { real t = re_[i]; re_[i] = re_[j]; re_[j] = t; t = im_[i]; im_[i] = im_[j]; im_[j] = t; } }
  for (int len = 2; len <= FFT_N; len <<= 1) {
    const int half = len >> 1, step = FFT_N / len;
    for (int i = 0; i < FFT_N; i += len)
      for (int j = 0; j < half; j++) {
        const real wr = cos_[j * step], wi = -sin_[j * step];
        const int a = i + j, b = a + half;
        const real xr = re_[b] * wr - im_[b] * wi, xi = re_[b] * wi + im_[b] * wr;
        re_[b] = re_[a] - xr; im_[b] = im_[a] - xi; re_[a] += xr; im_[a] += xi;
      }
  }
}

// Auto level. index.html takes the 95th / 10th percentile of the last N seconds; here a peak follower and a
// valley follower (fast toward new extremes, ~6 s back) do the same job without keeping a history.
real Analyzer::level(Agc& a, real db, real rel) {
  a.sm += (db - a.sm) * kRate(db > a.sm ? 50 : rel);
  const real x = a.sm + gainDb;
  a.ref += (x - a.ref) * (x > a.ref ? kRate(2) : kRate(real(0.17)));
  a.lo += (x - a.lo) * (x < a.lo ? kRate(2) : kRate(real(0.17)));
  if (!F.live) return 0;
  // the band's recent quiet level → 0.1, its recent loud level → 0.85 (span at least 6 dB, at most 24 dB)
  const real span = mn(24, mx(6, a.ref - a.lo));
  return clamp01(real(0.1) + real(0.75) * (x - (a.ref - span)) / span);
}

real Analyzer::recentIoi(int ev) const {
  const HitLog& h = hits_[ev];
  const real p = ev == EV_BEAT ? tempo_ : h.ioi;
  if (!(p > 0) || !h.n) return 0;
  return now - h.t[(h.head - 1 + HIT_HIST) % HIT_HIST] < 4 * p + real(0.5) ? p : 0;
}
real Analyzer::lowRelease() const {
  real a = recentIoi(EV_BASSHIT), b = recentIoi(EV_KICK);
  const real p = mn(a > 0 ? a : 9, b > 0 ? b : 9);
  return p < 9 ? mx(9, mn(35, real(2.3) / p)) : 9;
}
int Analyzer::hitsSince(int ev, real t) const {
  const HitLog& h = hits_[ev]; int c = 0;
  for (int i = 0; i < h.n; i++) if (h.t[(h.head - 1 - i + HIT_HIST) % HIT_HIST] > t) c++;
  return c;
}

void Analyzer::fire(int ev, real s) {
  s = clamp01(s);
  // beat presence: a kick / snare / hat near the grid (beat, off-beat or 16th) keeps the beat alive
  if ((ev == EV_KICK || ev == EV_SNARE || ev == EV_HAT) && period_ > 0 && next_ != 0 && s > real(0.12)) {
    const real q = period_ / 4, dq = wrapP(now - next_, q);
    if (fab(dq) < mn(real(0.09), q * real(0.4))) lastGridHit_ = now;
  }
  // rhythm check (do real hits land on the tempo grid?) and the half-beat phase vote
  if ((ev == EV_KICK || ev == EV_SNARE) && period_ > 0 && next_ != 0) {
    const real P = period_, dd = wrapP(now - next_, P), half = wrapP(now - next_ - P / 2, P);
    const bool onGrid = fab(dd) < real(0.07) || fab(half) < real(0.05);
    gridFit_ += ((onGrid ? 1 : 0) - gridFit_) * real(0.12);
    if (onGrid && s > real(0.3)) lastGridHit_ = now;
    if (tempo_ > 0) {
      const real w = (ev == EV_SNARE ? real(1.5) : 1) * s;
      vote_ = vote_ * real(0.85) + (fab(dd) < real(0.08) ? w : fab(half) < real(0.08) ? -w : 0);
      if (vote_ < real(-1.8)) { next_ += P / 2; vote_ = 0; }
    }
  }
  F.env[ev] = mx(F.env[ev], s);
  // downbeat: the beat slot that collects the most kick and least snare
  if ((ev == EV_KICK || ev == EV_SNARE) && tempo_ > 0) {
    int sl = -1;
    if (now - lastBeat_ < real(0.12)) sl = (beatIdx_ - 1 + 4) % 4; else if (next_ - now < real(0.12)) sl = beatIdx_ % 4;
    if (sl >= 0) barAcc_[sl] += ev == EV_KICK ? real(0.15) * s : real(-0.1) * s;
  }
  F.count[ev]++;
  HitLog& h = hits_[ev];
  h.t[h.head] = now; h.head = (h.head + 1) % HIT_HIST; if (h.n < HIT_HIST) h.n++;
  // typical spacing of recent hits (median of up to 7 gaps within 4 s) → envelope time-to-live
  real g[7]; int ng = 0;
  for (int i = 0; i + 1 < h.n && ng < 7; i++) {
    const real t1 = h.t[(h.head - 1 - i + HIT_HIST) % HIT_HIST], t0 = h.t[(h.head - 2 - i + 2 * HIT_HIST) % HIT_HIST];
    if (!(t0 > now - 4)) break;
    real v = t1 - t0; int j = ng++;
    while (j > 0 && g[j - 1] > v) { g[j] = g[j - 1]; j--; }
    g[j] = v;
  }
  if (ng >= 2) h.ioi = g[ng >> 1];
}

// adaptive onset detector with peak picking: mean + k·sd of the last ~1.5 s, or (robust) median + k·(p95 − median),
// both as running estimates. Fires on the frame after a local maximum that clears the threshold.
bool Analyzer::detect(int ev, Det& d, real flux, int kind) {
  const real K = kRate(real(1) / real(1.5));
  if (d.n == 0) { d.mean = flux; d.med = flux; d.q95 = flux; d.scale = fab(flux) + real(0.1); }
  d.mean += K * (flux - d.mean);
  d.var += K * ((flux - d.mean) * (flux - d.mean) - d.var);
  d.scale += K * (fab(flux - d.med) - d.scale);
  const real eta = real(0.05) * (d.scale + real(0.05));
  d.med += eta * (flux > d.med ? real(0.5) : real(-0.5));
  d.q95 += eta * (flux > d.q95 ? real(0.95) : real(-0.05));
  const real p = d.p1;
  const bool isPeak = p > flux && p >= d.p2;
  d.p2 = d.p1; d.p1 = flux;
  d.max = mx(d.max * real(0.998501124), mx(p, real(0.5)));
  const real sd = std::sqrt(mx(0, d.var));
  if (kind == K_BASS) d.thr = d.med + mx(real(0.8), (real(0.85) - real(0.6) * onsetSens) * (d.q95 - d.med)) + real(0.3);
  else d.thr = d.mean + (real(3.2) - real(2.4) * onsetSens) * sd + real(0.6);
  d.n++;
  if (!(d.n > 30 && F.live && isPeak && p > d.thr && now - d.last > d.refr)) return false;
  const real* J = jump_;
  bool ok;
  if (kind == K_KICK)        // a low-end onset about as big as a typical kick (bass-note onsets are much smaller)
    ok = J[F_SUB] >= mx(8, real(0.45) * kickJ_) && J[F_SUB] >= J[F_SN] - 20 && fr_[F_SUB] >= gref_ - 25 && fr_[F_SUB] >= fref_[F_SUB] - 18
         && kickSplit(J[F_SUB] + (fr_[F_SUB] - fref_[F_SUB]));
  else if (kind == K_BASS)   // any low-end onset: kicks, bass notes, 808s
    ok = mx(fr_[F_SUB] - fref_[F_SUB], fr_[F_LOWB] - fref_[F_LOWB]) > -30 && mx(fr_[F_SUB], fr_[F_LOWB]) >= gref_ - 30;
  else if (kind == K_SNARE)  // a clear jump in 1–5 kHz that beats this song's kick spill-over
    ok = J[F_SN] >= 6 && (J[F_SUB] < 6 || J[F_SN] - J[F_SUB] > spillS_ + 6);
  else                       // hat: the jump sits in the top band, not spread evenly like a kick click
    ok = J[F_HI] >= 4 && (J[F_SUB] < 8 || J[F_HI] - J[F_SUB] > spillH_ + 6);
  if (!ok) return false;
  d.last = now;
  fire(ev, real(0.35) + real(0.65) * mn(1, p / d.max));
  return true;
}

// Low-end candidates often come in two groups: kicks and (weaker) bass-note onsets. If the candidates of the last
// 4 s split into two clear clusters, only the upper one counts as kicks. Feature = jump + closeness to the band's
// recent peak. Runs only on candidates (a few per second), over at most 24 values.
bool Analyzer::kickSplit(real feat) {
  int keep = 0;
  for (int i = 0; i < kcN_; i++) if (kcT_[i] >= now - 4 && i >= kcN_ - 23) { kcT_[keep] = kcT_[i]; kcV_[keep] = kcV_[i]; keep++; }
  kcN_ = keep; kcT_[kcN_] = now; kcV_[kcN_] = feat; kcN_++;
  const int n = kcN_;
  if (n < 8) return true;
  real v[24];
  for (int i = 0; i < n; i++) { const real x = kcV_[i]; int j = i; while (j > 0 && v[j - 1] > x) { v[j] = v[j - 1]; j--; } v[j] = x; }
  real tot = 0; for (int i = 0; i < n; i++) tot += v[i];
  real best = 0, pre = v[0] + v[1]; int split = 0;
  for (int i = 2; i <= n - 2; i++) {        // 1-D two-cluster split (max between-class variance)
    const real ml = pre / i, mh = (tot - pre) / (n - i), sc = real(i) * (n - i) * (mh - ml) * (mh - ml);
    if (sc > best) { best = sc; split = i; }
    pre += v[i];
  }
  if (!split) return true;
  real sl = 0; for (int i = 0; i < split; i++) sl += v[i];
  const real ml = sl / split, mh = (tot - sl) / (n - split);
  real ss = 0; for (int i = 0; i < n; i++) { const real d = v[i] - (i < split ? ml : mh); ss += d * d; }
  const real sd = std::sqrt(ss / n) + real(0.5);
  const bool two = mh - ml > real(2.5) * sd && mh - ml > 6 && (split < n - split ? split : n - split) >= n * real(0.25);
  return !two || feat >= (ml + mh) / 2;
}

real Analyzer::acAt(const real* e, int n, real Lf) const {
  const int L = (int)std::floor(Lf + real(0.5));
  if (L < 2 || L >= n - 50) return 0;
  real m = 0;
  for (int dL = -1; dL <= 1; dL++) {
    real s = 0; const int l = L + dL;
    for (int i = l; i < n; i++) s += e[i] * e[i - l];
    m = mx(m, s / (n - l));
  }
  return m;
}

void Analyzer::estimateTempo() {
  const int n = oeN_;
  if (n < (tempo_ > 0 ? 258 : 344)) return;                    // 3 s (4 s before the first tempo) of envelope
  real* e = lin_;
  for (int i = 0; i < n; i++) e[i] = oe_[(oeHead_ - n + i + 2 * ONSET_N) % ONSET_N];
  real ac0 = 0; for (int i = 0; i < n; i++) ac0 += e[i] * e[i]; ac0 /= n;
  if (ac0 < real(1e-6)) { conf_ = 0; return; }
  const int Lmin = 26, Lmax = n - 100 < 87 ? n - 100 : 87;       // 0.3 s … 1.0 s (200 … 60 BPM)
  for (int L = Lmin - 1; L <= Lmax + 1; L++) { real s = 0; for (int i = L; i < n; i++) s += e[i] * e[i - L]; ac_[L] = s / (n - L); }
  real best = -1; int bL = 0;
  for (int L = Lmin; L <= Lmax; L++) {
    if (!(ac_[L] >= ac_[L - 1] && ac_[L] >= ac_[L + 1])) continue;
    const real bpm = 60 / (L * DT), z = std::log2(bpm / 120) / real(0.8), w = std::exp(real(-0.5) * z * z);
    if (ac_[L] * w > best) { best = ac_[L] * w; bL = L; }
  }
  if (!bL) { conf_ = 0; return; }
  const real a = ac_[bL - 1], b = ac_[bL], c = ac_[bL + 1], dd = a - 2 * b + c;
  const real Praw = (bL + (dd != 0 ? real(0.5) * (a - c) / dd : 0)) * DT;
  conf_ = b / ac0;
  if (conf_ < real(0.12)) return;                               // no usable periodicity in this window
  real P = Praw;
  if (tempo_ > 0) { while (P > tempo_ * real(1.4)) P /= 2; while (P < tempo_ * real(0.7)) P *= 2; }   // half/double time = same tempo
  if (!(tempo_ > 0)) {
    // identification: 5 of the last 8 estimates agree (and real hits sit on that grid)
    if (pHN_) { const real ref = pHist_[pHN_ - 1]; while (P > ref * real(1.4)) P /= 2; while (P < ref * real(0.7)) P *= 2; }
    while (P < real(0.3)) P *= 2;
    while (P > real(1.25)) P /= 2;
    if (pHN_ == 8) { for (int i = 1; i < 8; i++) pHist_[i - 1] = pHist_[i]; pHN_ = 7; }
    pHist_[pHN_++] = P;
    real s[8]; for (int i = 0; i < pHN_; i++) { real v = pHist_[i]; int j = i; while (j > 0 && s[j - 1] > v) { s[j] = s[j - 1]; j--; } s[j] = v; }
    const real med = s[pHN_ >> 1];
    real sum = 0; int inl = 0;
    for (int i = 0; i < pHN_; i++) if (fab(pHist_[i] - med) / med < real(0.04)) { sum += pHist_[i]; inl++; }
    period_ = sum / inl;
    if (inl >= 5 && rhythmic_) { tempo_ = period_; altN_ = 0; lastGridHit_ = now; }
  } else {
    // established: a very sticky average; a clearly better-explaining tempo that 3 estimates in a row agree on takes over
    if (fab(P - tempo_) / tempo_ < real(0.04)) { tempo_ += (P - tempo_) * real(0.08); altN_ = 0; }
    else if (conf_ > real(0.25)) {
      const real Lc = tempo_ / DT, cur = mx(acAt(e, n, Lc), mx(acAt(e, n, Lc * 2), acAt(e, n, Lc / 2)));
      if (b > real(1.25) * cur) { if (altN_ == 3) { alt_[0] = alt_[1]; alt_[1] = alt_[2]; altN_ = 2; } alt_[altN_++] = P; }
      else altN_ = 0;
      if (altN_ == 3) {
        const real lo = mn(alt_[0], mn(alt_[1], alt_[2])), hi = mx(alt_[0], mx(alt_[1], alt_[2]));
        if ((hi - lo) / lo < real(0.03)) { tempo_ = (alt_[0] + alt_[1] + alt_[2]) / 3; altN_ = 0; next_ = 0; }
      }
    }
    period_ = tempo_;
  }
  // phase: the offset whose comb (8 beats back) collects the most onset energy
  const real PP = period_;
  real bestS = -1, bestPh = 0;
  for (int st = 0; st * DT < PP; st++) {
    const real ph = st * DT; real sc = 0;
    for (int kk = 0; kk < 8; kk++) {
      const int i = (n - 1) - (int)std::floor((ph + kk * PP) / DT + real(0.5));
      if (i < 1) break;
      sc += mx(e[i - 1], mx(e[i], i + 1 < n ? e[i + 1] : 0));
    }
    if (sc > bestS) { bestS = sc; bestPh = ph; }
  }
  real nx = now - bestPh + PP; while (nx < now - real(0.05)) nx += PP;
  if (next_ == 0 || next_ < now - PP) next_ = nx;
  else if (!(tempo_ > 0)) next_ += wrapP(nx - next_, PP) * real(0.35);   // phase from the comb only until the tempo is set
}

void Analyzer::onBeat(real strength, bool silent) {
  if (silent) { beatIdx_++; return; }                // drums out: keep counting, emit nothing
  fire(EV_BEAT, strength);
  lastBeat_ = now;
  const int slot = beatIdx_ % 4;
  for (int i = 0; i < 4; i++) barAcc_[i] *= real(0.97);
  int m = 0; for (int i = 1; i < 4; i++) if (barAcc_[i] > barAcc_[m]) m = i;
  if (barAcc_[m] > barAcc_[downIdx_] + real(0.08)) downIdx_ = m;
  if (slot == downIdx_) fire(EV_BAR, mx(real(0.6), strength));
  beatIdx_++;
}

void Analyzer::process(const real* hop) {
  const real dt = DT;
  now += dt;
  if (now > 1000) rebase(900);

  // --- input: DC blocker, slide the window, FFT → power per bin (a full-scale sine ≈ 0 dB)
  for (int i = 0; i < HOP; i++) buf_[i] = buf_[i + HOP];
  for (int i = 0; i < HOP; i++) { const real x = hop[i], y = x - dcX_ + real(0.995) * dcY_; dcX_ = x; dcY_ = y; buf_[HOP + i] = y; }
  for (int i = 0; i < FFT_N; i++) { re_[i] = buf_[i] * win_[i]; im_[i] = 0; }
  fft();
  const real norm = real(16) / (real(FFT_N) * real(FFT_N));
  real cw = 0, cf = 0;
  pw_[0] = 0;
  for (int k = 1; k < NBIN; k++) {
    const real p = (re_[k] * re_[k] + im_[k] * im_[k]) * norm;
    pw_[k] = p;
    if (!(k & 1) && k <= 232) { cw += p; cf += p * k * BIN_HZ; }
  }
  auto sum = [&](int a, int b) { real s = 0; for (int i = a; i <= b; i++) s += pw_[i]; return s; };
  auto meanDb = [&](int a, int b) { return dB(sum(a, b) / (b - a + 1)); };

  // --- envelopes decay at their base rate, faster when hits come quickly (down to ~15 % when the next is due)
  for (int e = 0; e < EV_N; e++) {
    const real p = recentIoi(e);
    F.env[e] *= std::exp(-dt * (p > 0 ? mx(DECAY[e], mn(30, real(1.9) / p)) : DECAY[e]));
  }

  // --- loudness, gate
  const real dbLow = dB(sum(1, 8)), dbMid = dB(sum(8, 58)), dbHigh = dB(sum(58, 232));
  dbAll = dB(sum(1, 232));
  loudPk_ = mx(dbAll, loudPk_ - dt * 6);
  F.live = loudPk_ > gateDb;
  const bool live = F.live;
  if (audioSince_ < 0 && live) { audioSince_ = now; loudS_ = loudL_ = dbAll; }
  loudS_ += (dbAll - loudS_) * kRate(1 / real(0.4));
  loudL_ += (dbAll - loudL_) * kRate(1 / real(6));
  const bool warm = audioSince_ >= 0 && now - audioSince_ > 6;

  // --- levels (the low end lets go faster when low hits come quickly)
  const real relLow = lowRelease(), smLow = relLow > 9 ? mn(60, 3 * relLow) : 14;
  F.lv[LV_BASS] = ease(F.lv[LV_BASS], level(agc_[0], dbLow, smLow), 40, relLow);
  F.lv[LV_MID] = ease(F.lv[LV_MID], level(agc_[1], dbMid, 14), 30, 8);
  F.lv[LV_TREBLE] = ease(F.lv[LV_TREBLE], level(agc_[2], dbHigh, 14), 45, 12);
  F.lv[LV_LOUD] = ease(F.lv[LV_LOUD], level(agc_[3], dbAll, 14), 12, 3);
  // tone brightness: spectral centroid, 200 Hz → 0, 6 kHz → 1
  centroid_ += ((cw > 0 ? cf / cw : 0) - centroid_) * kRate(6);
  F.lv[LV_TONE] = clamp01(std::log2(mx(centroid_, 1) / 200) / std::log2(real(30)));
  // energy rising: loudness (≈0.7 s) gained over the last 1.5 s, scaled to this song's typical rises
  lsm_ += (dbAll - lsm_) * kRate(1 / real(0.7));
  if (now - lastHistT_ >= real(0.1)) {
    lastHistT_ = now;
    if (lhN_ == 16) { for (int i = 1; i < 16; i++) loudHist_[i - 1] = loudHist_[i]; lhN_ = 15; }
    loudHist_[lhN_++] = lsm_;
  }
  if (lhN_ == 16) {
    const real rise = mx(0, loudHist_[15] - loudHist_[0]);
    riseMax_ = mx(rise, mx(riseMax_ * std::exp(-dt / 20), 2));
    const bool settled = audioSince_ >= 0 && now - audioSince_ > 3;
    F.lv[LV_BUILD] = ease(F.lv[LV_BUILD], live && settled ? clamp01(rise / riseMax_) : 0, 6, 2);
  }

  // --- hit-classification bands, each floored 35 dB under its own recent peak (and under the loudest band)
  fr_[F_SUB] = meanDb(1, 3); fr_[F_LOWB] = meanDb(3, 9); fr_[F_SN] = meanDb(23, 116); fr_[F_HI] = meanDb(163, 244);
  gref_ = -140;
  for (int k = 0; k < 4; k++) { fref_[k] = mx(fr_[k], mx(fref_[k] - dt, -110)); gref_ = mx(gref_, fref_[k]); }
  real Fv[4];
  for (int k = 0; k < 4; k++) Fv[k] = mx(fr_[k], mx(fref_[k] - 35, k == F_HI ? gref_ - 70 : gref_ - 45));
  if (fhN_ == 9) { for (int j = 1; j < 9; j++) for (int k = 0; k < 4; k++) fh_[j - 1][k] = fh_[j][k]; fhN_ = 8; }
  for (int k = 0; k < 4; k++) fh_[fhN_][k] = Fv[k];
  fhN_++;
  const int nH = fhN_ - 1;
  for (int k = 0; k < 4; k++) {     // jump: rise above the lowest of the previous 7 frames (this frame or the last)
    real j0 = 0, j1 = 0;
    if (nH > 0) { real m = 999; for (int i = nH - 7 < 0 ? 0 : nH - 7; i < nH; i++) m = mn(m, fh_[i][k]); j0 = fh_[nH][k] - m; }
    if (nH > 1) { real m = 999; for (int i = nH - 8 < 0 ? 0 : nH - 8; i < nH - 1; i++) m = mn(m, fh_[i][k]); j1 = fh_[nH - 1][k] - m; }
    jump_[k] = mx(j0, j1);
  }

  // --- spectral flux per region (dB, so volume-independent) and the SuperFlux onset strength for tempo
  const real flK = mx(fref_[F_SUB] - 35, gref_ - 45), flS = mx(fref_[F_SN] - 35, gref_ - 45), flH = mx(fref_[F_HI] - 35, gref_ - 70);
  const real flB = mx(mx(fref_[F_SUB], fref_[F_LOWB]) - 30, gref_ - 40);
  real fmax = -200;
  for (int k = 0; k < nb_; k++) { bDb_[k] = meanDb(bLo_[k], bHi_[k]); fmax = mx(fmax, bDb_[k]); }
  real fk = 0, fs = 0, fh = 0, fb = 0; int nk = 0, ns = 0, nh = 0, nbb = 0;
  for (int k = 0; k < nb_; k++) {
    const int c = (bLo_[k] + bHi_[k]) / 2;
    const real fl = c <= 3 ? flK : c < 163 ? flS : flH, v = mx(bDb_[k], fl), d = v - prevF_[k];
    prevF_[k] = v;
    const int r = bRegion_[k];
    if (r == 1) { nk++; if (d > 0) fk += d; } else if (r == 2) { ns++; if (d > 0) fs += d; } else if (r == 3) { nh++; if (d > 0) fh += d; }
    if (c <= 6) { const real vb = mx(bDb_[k], flB), db2 = vb - prevB_[k]; prevB_[k] = vb; nbb++; if (db2 > 0) fb += db2; }
  }
  fk /= nk ? nk : 1; fs /= ns ? ns : 1; fh /= nh ? nh : 1; fb /= nbb ? nbb : 1;
  for (int k = 0; k < nb_; k++) { sf_[0][k] = sf_[1][k]; sf_[1][k] = sf_[2][k]; sf_[2][k] = mx(bDb_[k], fmax - 70); }
  if (sfN_ < 3) sfN_++;
  real tf = 0;
  if (sfN_ == 3) {          // vs. 2 frames (23 ms) earlier, after a ±1-band max filter (ignores vibrato and slides)
    for (int k = 0; k < nb_; k++) {
      real pm = sf_[0][k];
      if (k > 0) pm = mx(pm, sf_[0][k - 1]);
      if (k < nb_ - 1) pm = mx(pm, sf_[0][k + 1]);
      tf += mx(0, sf_[2][k] - pm);
    }
    tf /= nb_;
  }

  // --- hits
  const bool kickHit = detect(EV_KICK, det_[K_KICK], fk, K_KICK);
  detect(EV_BASSHIT, det_[K_BASS], fb, K_BASS);
  if (kickHit) {
    const HitLog& h = hits_[EV_KICK];
    lastKickGap_ = h.n > 1 ? now - h.t[(h.head - 2 + HIT_HIST) % HIT_HIST] : 99;
    kickJ_ += (jump_[F_SUB] - kickJ_) * real(0.2);
    // how much a kick alone spills into the snare / hat bands (biased low, like index.html's 30th percentile)
    const real ls = jump_[F_SN] - jump_[F_SUB], lh = jump_[F_HI] - jump_[F_SUB];
    spillS_ += (ls - spillS_) * (ls < spillS_ ? real(0.3) : real(0.1));
    spillH_ += (lh - spillH_) * (lh < spillH_ ? real(0.3) : real(0.1));
  }
  detect(EV_SNARE, det_[K_SNARE], fs, K_SNARE);
  detect(EV_HAT, det_[K_HAT], fh, K_HAT);

  // --- tempo → beat clock → bar
  const real K10 = kRate(1);
  ohMean_ += K10 * (tf - ohMean_);
  ohVar_ += K10 * ((tf - ohMean_) * (tf - ohMean_) - ohVar_);
  const real sd = std::sqrt(mx(0, ohVar_));
  oMax_ = mx(oMax_ * std::exp(-dt * real(0.1)), mx(tf, 1));
  oe_[oeHead_] = mx(0, tf - ohMean_); oeHead_ = (oeHead_ + 1) % ONSET_N; if (oeN_ < ONSET_N) oeN_++;
  if (now - lastEst_ > real(0.33)) { lastEst_ = now; estimateTempo(); }
  const real po = tp1_; const bool isPeak = po > tf && po >= tp2_; const real pt = now - dt;
  tp2_ = tp1_; tp1_ = tf;
  const real strength = clamp01(real(0.35) + real(0.65) * po / oMax_);
  const bool strong = isPeak && po > ohMean_ + sd + real(0.4) && po > real(0.25) * oMax_;
  const int hitsRecent = hitsSince(EV_KICK, now - 6) + hitsSince(EV_SNARE, now - 6);
  rhythmic_ = hitsRecent >= 4 && gridFit_ > real(0.55);
  if (tempo_ > 0) {
    // the clock ticks evenly at the tempo; strong onsets nudge its phase (20 % of their error)
    const real P = tempo_;
    if (next_ == 0 || next_ < now - P) next_ = now + real(0.02);
    if (strong) {
      const real e = wrapP(pt - next_, P);
      if (fab(e) < real(0.12)) { next_ += real(0.2) * e; acc_ += (strength - acc_) * real(0.25); lastGridHit_ = now; }
    }
    // beats pause after 2 bars without drums near the grid; tempo and phase are kept
    beatPresent_ = live && now - lastGridHit_ < mx(4 * P * 2, real(2.5));
    if (now >= next_) {
      onBeat(clamp01(real(0.55) + real(0.45) * acc_), !beatPresent_);
      next_ += P; if (next_ < now) next_ = now + P;
    }
  } else {
    beatPresent_ = false;
    if (oeN_ > 20 && live && rhythmic_ && strong && po > ohMean_ + real(1.75) * sd + real(0.4) && po > real(0.45) * oMax_ && now - lastBeat_ > real(0.25))
      onBeat(strength, false);
  }

  // --- drops: the kick returning after a break while it's loud, or a sudden loudness jump with kicks
  if (live && warm && now - lastDrop_ > 6 &&
      ((kickHit && lastKickGap_ > 3 && lastKickGap_ < 60 && loudS_ > loudL_ - 12) || (loudS_ - loudL_ > 8 && hitsSince(EV_KICK, now - 2) >= 2))) {
    lastDrop_ = now; fire(EV_DROP, 1);
  }
  F.bpm = tempo_ > 0 ? 60 / tempo_ : 0;
}

}  // namespace snow
