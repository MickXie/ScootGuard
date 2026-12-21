// 判斷邏輯：不依賴 Arduino，可以在電腦上測試（tests/logic_test.cpp）
#pragma once
#include <math.h>
#include <stdint.h>

// ---------- 搖晃：看 MPU6050 的加速度離「剛才的平均姿勢」多遠（單位 g）----------
// 門檻是估算加實測調出來的，不是標準值：
//   以 1 Hz 推拉車身、左右各約 4 度，座墊高度的感測器約 0.25 g；風吹和旁邊過車小很多。
const float SENS_G[3] = {0.40f, 0.25f, 0.15f};   // 低、中（預設）、高

enum Shake { SHAKE_NONE, SHAKE_LIGHT, SHAKE_LONG, SHAKE_REPEAT };

struct ShakeDetector {
  static const uint32_t HOLD_MS = 600;       // 來回搖一次會過零，600ms 內再超過門檻算同一次
  static const uint32_t SUSTAIN_MS = 3000;   // 連續 3 秒 → 警報
  static const uint32_t MIN_BURST_MS = 500;  // 短於 0.5 秒是碰撞，不算一次搖晃
  static const uint32_t WINDOW_MS = 30000;   // 30 秒內 3 次 → 警報
  float threshold = SENS_G[1];
  bool active = false;
  uint32_t start = 0, last = 0, bursts[2] = {0, 0};
  int nb = 0;

  void reset() { active = false; nb = 0; }
  float seconds() const { return (last - start) / 1000.0f; }

  Shake update(uint32_t now, float dev) {
    if (dev > threshold) {
      if (!active) { active = true; start = now; }
      last = now;
      if (now - start >= SUSTAIN_MS) { reset(); return SHAKE_LONG; }
    } else if (active && now - last > HOLD_MS) {
      active = false;
      if (last - start < MIN_BURST_MS) return SHAKE_NONE;
      int k = 0;
      for (int i = 0; i < nb; i++) if (now - bursts[i] < WINDOW_MS) bursts[k++] = bursts[i];
      nb = k;
      if (nb == 2) { nb = 0; return SHAKE_REPEAT; }
      bursts[nb++] = now;
      return SHAKE_LIGHT;
    }
    return SHAKE_NONE;
  }
};

// ---------- 自動上鎖：手機從近變遠 → 上鎖；從遠變近 → 解鎖 ----------
// 只在「改變的那一刻」動作，所以人在車旁手動上鎖後，不會立刻又被解開。
enum LockAction { LOCK_NONE, LOCK_ARM, LOCK_DISARM };

struct AutoLock {
  static const int NEAR_DBM = -60, FAR_DBM = -75;       // 中間留一段，避免在邊界一直切換。2026-12-21 Android 實測：旁邊 -50～-63、走到別的房間 -71～-87 且沒斷線
  static const uint32_t NEAR_MS = 1500, FAR_MS = 10000; // 提案：斷線超過 10 秒才上鎖
  static const uint32_t BOOT_MS = 40000;                // 剛開機先等手機連回來
  enum Zone { UNKNOWN, NEAR, AWAY } zone = UNKNOWN;
  uint32_t nearSince = 0, farSince = 0, unknownSince = 0;
  bool nearOn = false, farOn = false;

  void reset(uint32_t now) { zone = UNKNOWN; nearOn = farOn = false; unknownSince = now; }

  // still：車子最近幾秒沒在動。騎車時手機斷線不能上鎖，否則會邊騎邊叫。
  LockAction update(uint32_t now, bool connected, float rssi, bool still) {
    bool nearNow = connected && rssi >= NEAR_DBM;
    bool farNow = !connected || rssi <= FAR_DBM;
    if (!nearNow) nearOn = false; else if (!nearOn) { nearOn = true; nearSince = now; }
    if (!farNow) farOn = false; else if (!farOn) { farOn = true; farSince = now; }
    if (nearOn && zone != NEAR && now - nearSince >= NEAR_MS) { zone = NEAR; return LOCK_DISARM; }
    if (farOn && zone != AWAY && still && now - farSince >= FAR_MS && (zone == NEAR || now - unknownSince >= BOOT_MS)) {
      zone = AWAY; return LOCK_ARM;
    }
    return LOCK_NONE;
  }
};

// ---------- 車被移走：上鎖後離停車位置太遠 ----------
// GPS 靜止時也會飄，所以要超過 100 公尺、至少 5 顆衛星、連續 10 秒；每次上鎖只報一次。
inline double distanceM(double la1, double lo1, double la2, double lo2) {
  double x = (lo2 - lo1) * cos((la1 + la2) / 2 * M_PI / 180), y = la2 - la1;
  return sqrt(x * x + y * y) * 111195.0;
}
struct MoveGuard {
  static constexpr double FAR_M = 100;
  static const uint32_t HOLD_MS = 10000;
  static const int MIN_SATS = 5;
  bool have = false, away = false, told = false;
  double lat = 0, lon = 0;
  uint32_t since = 0;
  void reset() { have = away = told = false; }
  bool update(uint32_t now, bool fix, int sats, double la, double lo) {
    if (!fix || sats < MIN_SATS) { away = false; return false; }
    if (!have) { have = true; lat = la; lon = lo; return false; }
    if (told || distanceM(lat, lon, la, lo) < FAR_M) { away = false; return false; }
    if (!away) { away = true; since = now; }
    if (now - since < HOLD_MS) return false;
    return told = true;
  }
};

// ---------- 移動軌跡：車被移走後記下路線 ----------
// 存滿時隔一點刪一點，保留整條路線的形狀，而不是只剩最後一段。
struct TrackLog {
  static const int MAX = 60;
  static const uint32_t EVERY_MS = 5000;
  static constexpr double STEP_M = 10;
  struct P { uint32_t t; double lat, lon; } p[MAX], last;
  bool on = false;
  int n = 0;
  void start(uint32_t now, double la, double lo) { on = true; last = p[0] = {now, la, lo}; n = 1; }
  void stop() { on = false; }                        // 還沒送出的點留著，連上後照樣補傳
  bool add(uint32_t now, bool good, double la, double lo) {
    if (!on || !good || now - last.t < EVERY_MS || distanceM(last.lat, last.lon, la, lo) < STEP_M) return false;
    if (n == MAX) { for (int i = 1; i * 2 < MAX; i++) p[i] = p[i * 2]; n = MAX / 2; }
    last = p[n++] = {now, la, lo};
    return true;
  }
};

// ---------- 電量：18650 鋰電池（選配） ----------
// 電池經 1:1 分壓（兩顆 100kΩ）接到 BATT_PIN，ADC 讀到的是電池電壓的一半。
// 單顆鋰電池放電曲線：4.2V 滿、3.7V 約剩一半、3.3V 以下就快沒電。用分段直線近似。
inline int battPercent(int cellMv) {
  static const int mv[] = {3300, 3500, 3600, 3700, 3800, 3900, 4000, 4100, 4200};
  static const int pc[] = {0, 8, 18, 40, 58, 70, 80, 90, 100};
  if (cellMv <= mv[0]) return 0;
  for (int i = 1; i < 9; i++)
    if (cellMv <= mv[i]) return pc[i - 1] + (pc[i] - pc[i - 1]) * (cellMv - mv[i - 1]) / (mv[i] - mv[i - 1]);
  return 100;
}
