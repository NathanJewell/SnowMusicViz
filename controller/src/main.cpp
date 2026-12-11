// Snowfall LED controller — firmware for the DOMRAEM ESP32 WLED controller (Mic Sync).
//
// The built-in I2S mic is analysed on core 0 (an audio task: 256 samples in → one analysis frame, 86 per second);
// the LEDs are rendered and sent on core 1 (Arduino's loop), so neither waits for the other. The two share one
// small Features struct under a spinlock. Wi-Fi and Bluetooth are never started: no radio noise in the mic, all of
// both cores for the music. The music analysis and the effects are lib/SnowCore — the very code that the
// 📟 ESP32 controller scene of index.html runs (through snowfall_server.py), so what you see there is what the
// strip shows.
//
// Controls: button short press → next look · hold 1 s → next brightness step · hold 4 s → auto-cycle looks on/off.
// Serial (115200): `help` lists the commands (LED count, layout, look, brightness, power budget, gain …).
#include <Arduino.h>
#include <Preferences.h>
#include <driver/i2s.h>
#include <driver/rmt.h>
#include "config.h"
#include "snowcore.h"

using namespace snow;

// ---------------------------------------------------------------- settings (kept in flash)
struct Settings { int leds, layout, cols, look, bright, cycle, gain, gate, maxMa; };
static Settings cfg = { DEFAULT_LEDS, DEFAULT_LAYOUT, DEFAULT_COLS, DEFAULT_LOOK, DEFAULT_BRIGHT, DEFAULT_CYCLE, DEFAULT_GAIN, DEFAULT_GATE, DEFAULT_MAX_MA };
static Preferences prefs;
static uint32_t dirtyAt = 0;            // save a few seconds after the last change (spares the flash)

static void loadSettings() {
  prefs.begin("snowled", true);
  cfg.leds = prefs.getInt("leds", cfg.leds);    cfg.layout = prefs.getInt("layout", cfg.layout);
  cfg.cols = prefs.getInt("cols", cfg.cols);    cfg.look = prefs.getInt("look", cfg.look);
  cfg.bright = prefs.getInt("bright", cfg.bright); cfg.cycle = prefs.getInt("cycle", cfg.cycle);
  cfg.gain = prefs.getInt("gain", cfg.gain);    cfg.gate = prefs.getInt("gate", cfg.gate);
  cfg.maxMa = prefs.getInt("maxma", cfg.maxMa);
  prefs.end();
}
static void saveSettings() {
  prefs.begin("snowled", false);
  prefs.putInt("leds", cfg.leds); prefs.putInt("layout", cfg.layout); prefs.putInt("cols", cfg.cols);
  prefs.putInt("look", cfg.look); prefs.putInt("bright", cfg.bright); prefs.putInt("cycle", cfg.cycle);
  prefs.putInt("gain", cfg.gain); prefs.putInt("gate", cfg.gate); prefs.putInt("maxma", cfg.maxMa);
  prefs.end();
  dirtyAt = 0;
}

// ---------------------------------------------------------------- shared between the cores
static Analyzer analyzer;               // core 0 only
static Effects effects;                 // core 1 only
static Features shared;                 // latest analysis, handed over under the spinlock
static portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
static volatile uint32_t anSum = 0, anMax = 0, anFrames = 0;
static volatile int micSlot = 0;        // 0 = first I2S slot, 1 = second
static volatile float gainDb = DEFAULT_GAIN, gateDb = DEFAULT_GATE;
static volatile float dbAllNow = -120;

// ---------------------------------------------------------------- microphone (I2S, legacy driver)
static void micBegin() {
  i2s_config_t c = {};
  c.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX);
  c.sample_rate = SR;
  c.bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT;
  c.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;      // both slots: the mic answers in one, decided by its L/R strap
  c.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  c.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  c.dma_buf_count = 4;
  c.dma_buf_len = HOP;                                 // 4 × 11.6 ms of slack before samples would be lost
  c.use_apll = false;
  i2s_pin_config_t p = {};
  p.mck_io_num = I2S_PIN_NO_CHANGE;
  p.bck_io_num = MIC_SCK_PIN;
  p.ws_io_num = MIC_WS_PIN;
  p.data_out_num = I2S_PIN_NO_CHANGE;
  p.data_in_num = MIC_SD_PIN;
  i2s_driver_install(I2S_NUM_0, &c, 0, nullptr);
  i2s_set_pin(I2S_NUM_0, &p);
  i2s_zero_dma_buffer(I2S_NUM_0);
}

static void audioTask(void*) {
  static int32_t raw[HOP * 2];
  static real hop[HOP];
  float acE[2] = { 0, 0 };
  int32_t last[2] = { 0, 0 };
  int slot = MIC_CHANNEL == MIC_RIGHT ? 1 : 0;
  for (;;) {
    size_t got = 0;
    i2s_read(I2S_NUM_0, raw, sizeof(raw), &got, portMAX_DELAY);
    if (got < sizeof(raw)) continue;
    if (MIC_CHANNEL == MIC_AUTO) {
      // follow the slot with the most sample-to-sample change: an idle slot reads a constant (or nothing)
      float e[2] = { 0, 0 };
      for (int i = 0; i < HOP; i++)
        for (int s = 0; s < 2; s++) { const int32_t v = raw[2 * i + s] >> 8; const float d = (float)(v - last[s]); e[s] += d * d; last[s] = v; }
      for (int s = 0; s < 2; s++) acE[s] += (e[s] - acE[s]) * 0.05f;
      if (acE[1 - slot] > 4.0f * acE[slot] + 1.0f) slot = 1 - slot;
      micSlot = slot;
    }
    for (int i = 0; i < HOP; i++) hop[i] = (real)(raw[2 * i + slot] >> 8) * (real)(1.0 / 8388608.0);   // 24-bit → ±1
    analyzer.gainDb = gainDb; analyzer.gateDb = gateDb;
    const uint32_t t0 = micros();
    analyzer.process(hop);
    const uint32_t us = micros() - t0;
    portENTER_CRITICAL(&mux);
    shared = analyzer.F;
    anSum += us; if (us > anMax) anMax = us; anFrames++;
    portEXIT_CRITICAL(&mux);
    dbAllNow = analyzer.dbAll;
  }
}

// ---------------------------------------------------------------- LEDs (RMT, WS2812 timing)
static const rmt_channel_t RMT_CH = RMT_CHANNEL_0;
static DRAM_ATTR rmt_item32_t BIT0, BIT1;
static uint8_t rgb[MAX_LEDS * 3];               // what Effects renders (R, G, B per LED)
static uint8_t wire[2][MAX_LEDS * 3];           // in the strip's byte order; one is on the wire while the other fills
static int wireIdx = 0;
static uint32_t txStart = 0, txUs = 0;

// bytes → RMT symbols, 8 per byte, MSB first; runs from the RMT interrupt as the hardware drains its memory
static void IRAM_ATTR ws2812Translate(const void* src, rmt_item32_t* dest, size_t srcSize, size_t wanted, size_t* translated, size_t* items) {
  if (!src || !dest) { *translated = 0; *items = 0; return; }
  const uint8_t* p = (const uint8_t*)src;
  size_t size = 0, num = 0;
  while (size < srcSize && num + 8 <= wanted) {
    const uint8_t b = p[size];
    for (int i = 7; i >= 0; i--) dest[num++].val = (b >> i) & 1 ? BIT1.val : BIT0.val;
    size++;
  }
  *translated = size; *items = num;
}

static void ledsBegin() {
  rmt_config_t c = RMT_DEFAULT_CONFIG_TX((gpio_num_t)LED_PIN, RMT_CH);
  c.clk_div = 2;                                // 40 MHz: 25 ns per tick
  c.mem_block_num = 2;                          // more buffer between refills (channel 1's memory is unused)
  rmt_config(&c);
  rmt_driver_install(RMT_CH, 0, 0);
  // WS2812B: 0 = 0.40 µs high + 0.85 µs low, 1 = 0.80 µs high + 0.45 µs low
  BIT0.level0 = 1; BIT0.duration0 = 16; BIT0.level1 = 0; BIT0.duration1 = 34;
  BIT1.level0 = 1; BIT1.duration0 = 32; BIT1.level1 = 0; BIT1.duration1 = 18;
  rmt_translator_init(RMT_CH, ws2812Translate);
}

static void ledsShow(int n) {
  uint8_t* w = wire[wireIdx];
  for (int i = 0; i < n; i++) {
    const uint8_t r = rgb[i * 3], g = rgb[i * 3 + 1], b = rgb[i * 3 + 2];
    uint8_t* o = w + i * 3;
    if (COLOR_ORDER == ORDER_GRB) { o[0] = g; o[1] = r; o[2] = b; }
    else if (COLOR_ORDER == ORDER_BRG) { o[0] = b; o[1] = r; o[2] = g; }
    else { o[0] = r; o[1] = g; o[2] = b; }
  }
  rmt_wait_tx_done(RMT_CH, portMAX_DELAY);      // the previous frame (in the other buffer) is out…
  const int32_t gap = (int32_t)(txStart + txUs + 300 - micros());
  if (gap > 0) delayMicroseconds(gap);          // …and the line has been low ≥ 300 µs, so the strip latched it
  txStart = micros(); txUs = (uint32_t)n * 30;
  rmt_write_sample(RMT_CH, w, (size_t)n * 3, false);   // returns at once; the hardware sends while we render the next
  wireIdx ^= 1;
}

// ---------------------------------------------------------------- buttons
struct Button { int pin; bool down; uint32_t t0; };
static Button buttons[2] = { { BUTTON_PIN, false, 0 }, { BUTTON2_PIN, false, 0 } };
static const int BRIGHT_STEPS[] = { 10, 25, 40, 60, 80, 100 };
static uint32_t blinkUntil = 0; static uint8_t blinkCol[3];

static void applySettings(bool geometry) {
  if (geometry) effects.begin(cfg.leds, cfg.layout, cfg.cols);
  effects.setLook(cfg.look);
  effects.master = cfg.bright / 100.0f;
  effects.cycleMin = (float)cfg.cycle;
  gainDb = (float)cfg.gain; gateDb = (float)cfg.gate;
}
static void changed() { dirtyAt = millis() | 1; }

static void onPress(uint32_t ms) {
  if (ms < 600) { cfg.look = (effects.look() + 1) % NUM_LOOKS; effects.setLook(cfg.look); Serial.printf("look %d: %s\n", cfg.look, LOOKS[cfg.look].name); }
  else if (ms < 3000) {
    int i = 0; while (i < 6 && BRIGHT_STEPS[i] <= cfg.bright) i++;
    cfg.bright = BRIGHT_STEPS[i % 6]; effects.master = cfg.bright / 100.0f; Serial.printf("brightness %d%%\n", cfg.bright);
  } else {
    cfg.cycle = cfg.cycle ? 0 : 5; effects.cycleMin = (float)cfg.cycle;
    blinkUntil = millis() + 500; blinkCol[0] = cfg.cycle ? 0 : 60; blinkCol[1] = cfg.cycle ? 60 : 0; blinkCol[2] = 0;   // green on / red off
    Serial.printf("auto-cycle %s\n", cfg.cycle ? "every 5 min" : "off");
  }
  changed();
}
static void pollButtons() {
  for (Button& b : buttons) {
    if (b.pin < 0) continue;
    const bool d = digitalRead(b.pin) == LOW;
    if (d && !b.down) { b.down = true; b.t0 = millis(); }
    else if (!d && b.down) { b.down = false; const uint32_t ms = millis() - b.t0; if (ms > 30) onPress(ms); }
  }
}

// ---------------------------------------------------------------- serial commands
static bool statsOn = true;
static const char* LAYOUTS[] = { "strip", "ring", "matrix" };

static void printStatus() {
  Serial.printf("%d LEDs, %s%s, look %d (%s), brightness %d%%, auto-cycle %s, gain %+d dB, gate %d dBFS, power budget %d mA\n",
    cfg.leds, LAYOUTS[cfg.layout], cfg.layout == LAY_MATRIX ? (String(" ") + cfg.cols + " wide").c_str() : "", cfg.look, LOOKS[cfg.look].name,
    cfg.bright, cfg.cycle ? (String(cfg.cycle) + " min").c_str() : "off", cfg.gain, cfg.gate, cfg.maxMa);
}
static void command(char* line) {
  char* cmd = strtok(line, " \t"); if (!cmd) return;
  char* a1 = strtok(nullptr, " \t"); char* a2 = strtok(nullptr, " \t");
  const int v = a1 ? atoi(a1) : 0;
  bool geo = false;
  if (!strcmp(cmd, "help")) {
    Serial.println("leds <n> · layout strip|ring|matrix [width] · look <0-7> · looks · bright <1-100> · cycle <minutes, 0 off>");
    Serial.println("gain <dB> · gate <dBFS> · power <mA> · status · stats on|off · reset (factory defaults)");
    return;
  }
  if (!strcmp(cmd, "looks")) { for (int i = 0; i < NUM_LOOKS; i++) Serial.printf("  %d %s\n", i, LOOKS[i].name); return; }
  if (!strcmp(cmd, "status")) { printStatus(); return; }
  if (!strcmp(cmd, "stats")) { statsOn = !(a1 && !strcmp(a1, "off")); return; }
  if (!strcmp(cmd, "leds") && v > 0) { cfg.leds = v > MAX_LEDS ? MAX_LEDS : v; geo = true; }
  else if (!strcmp(cmd, "layout") && a1) {
    for (int i = 0; i < 3; i++) if (!strcmp(a1, LAYOUTS[i])) cfg.layout = i;
    if (a2) cfg.cols = atoi(a2) > 0 ? atoi(a2) : cfg.cols;
    geo = true;
  }
  else if (!strcmp(cmd, "look") && a1) cfg.look = ((v % NUM_LOOKS) + NUM_LOOKS) % NUM_LOOKS;
  else if (!strcmp(cmd, "bright") && v > 0) cfg.bright = v > 100 ? 100 : v;
  else if (!strcmp(cmd, "cycle") && a1) cfg.cycle = v < 0 ? 0 : v;
  else if (!strcmp(cmd, "gain") && a1) cfg.gain = v;
  else if (!strcmp(cmd, "gate") && a1) cfg.gate = v;
  else if (!strcmp(cmd, "power") && v > 0) cfg.maxMa = v;
  else if (!strcmp(cmd, "reset")) { cfg = { DEFAULT_LEDS, DEFAULT_LAYOUT, DEFAULT_COLS, DEFAULT_LOOK, DEFAULT_BRIGHT, DEFAULT_CYCLE, DEFAULT_GAIN, DEFAULT_GATE, DEFAULT_MAX_MA }; geo = true; }
  else { Serial.printf("? %s  (try `help`)\n", cmd); return; }
  applySettings(geo); changed(); printStatus();
}
static void pollSerial() {
  static char buf[64]; static int len = 0;
  while (Serial.available()) {
    const char ch = (char)Serial.read();
    if (ch == '\n' || ch == '\r') { if (len) { buf[len] = 0; command(buf); len = 0; } }
    else if (len < (int)sizeof(buf) - 1) buf[len++] = ch;
  }
}

// ---------------------------------------------------------------- main
void setup() {
  Serial.begin(115200);
  loadSettings();
  for (Button& b : buttons) if (b.pin >= 0) pinMode(b.pin, INPUT_PULLUP);
  ledsBegin();
  applySettings(true);
  micBegin();
  xTaskCreatePinnedToCore(audioTask, "audio", 6144, nullptr, 3, nullptr, 0);   // core 0; the loop runs on core 1
  Serial.println("\nSnowfall LED controller — `help` for commands");
  printStatus();
}

void loop() {
  static uint32_t last = micros(), statT = millis(), frames = 0, fxSum = 0, fxMax = 0, showSum = 0;
  static int lastScale = 256;
  pollButtons();
  pollSerial();
  if (dirtyAt && millis() - dirtyAt > 3000) saveSettings();

  // pace: FPS_MAX, or as fast as the strip can take frames (30 µs per LED + the latch gap)
  const int n = effects.n();
  uint32_t frameUs = 1000000u / FPS_MAX;
  if ((uint32_t)n * 30u + 400u > frameUs) frameUs = (uint32_t)n * 30u + 400u;
  const uint32_t now = micros(), el = now - last;
  if (el < frameUs) { if (frameUs - el > 1500) vTaskDelay(1); return; }
  float dt = el / 1e6f; if (dt > 0.1f) dt = 0.1f;
  last = now;

  Features f;
  portENTER_CRITICAL(&mux); f = shared; portEXIT_CRITICAL(&mux);
  const uint32_t t0 = micros();
  effects.render(f, dt, rgb);
  if ((int32_t)(blinkUntil - millis()) > 0) for (int i = 0; i < n; i++) memcpy(rgb + i * 3, blinkCol, 3);
  lastScale = limitPower(rgb, n, cfg.maxMa);
  const uint32_t t1 = micros();
  ledsShow(n);
  const uint32_t t2 = micros();
  fxSum += t1 - t0; if (t1 - t0 > fxMax) fxMax = t1 - t0; showSum += t2 - t1; frames++;

  if (statsOn && millis() - statT >= STATS_EVERY_MS) {
    const float secs = (millis() - statT) / 1000.0f; statT = millis();
    uint32_t aS, aM, aN;
    portENTER_CRITICAL(&mux); aS = anSum; aM = anMax; aN = anFrames; anSum = anMax = anFrames = 0; portEXIT_CRITICAL(&mux);
    // budget per analysis frame: 11610 µs (HOP / SR). Analysis frames/s below 86 means the audio task fell behind.
    Serial.printf("%.1f fps · analysis %.1f frames/s, %u µs avg, %u max (budget 11610) · effects %u µs avg, %u max · send %u µs · "
                  "power ×%.2f · %.1f BPM · %s %.0f dBFS · mic slot %d · free heap %u\n",
      (double)(frames / secs), (double)(aN / secs), aN ? aS / aN : 0, aM, frames ? fxSum / frames : 0, fxMax, frames ? showSum / frames : 0,
      (double)(lastScale / 256.0f), (double)f.bpm, f.live ? "live" : "quiet", (double)dbAllNow, micSlot, ESP.getFreeHeap());
    frames = fxSum = fxMax = showSum = 0;
  }
}
