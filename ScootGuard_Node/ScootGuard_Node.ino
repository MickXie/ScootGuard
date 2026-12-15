// ScootGuard 節點韌體（MVP）
// 板子：ESP32-S3-N16R8，Arduino ESP32 core 3.x / 4.x
// 流程：SW-420 偵測震動 → 兩段式判斷 → 播放嚇阻語音 → 送 contentInstance 到 oneM2M IN-CSE
//       事件和每 60 秒的狀態都附上 GPS 位置（NEO-6M，GPIO 18/17）
// 序列埠 115200：t = 模擬警報，f = 找車語音，a = 切換上鎖，s = 狀態，g = GPS

#include <WiFi.h>
#include <HTTPClient.h>
#include <Wire.h>
#include <ESP_I2S.h>
#include <math.h>
#include "secrets.h"
#include "voice_clips.h"

// ---- 腳位（和接線圖一致）----
const int PIN_VIB = 11, PIN_SDA = 8, PIN_SCL = 9;
const int PIN_BCLK = 5, PIN_LRC = 4, PIN_DIN = 6, PIN_AMP_SD = 7;
const int PIN_LED = 12;
const int PIN_GPS_RX = 18, PIN_GPS_TX = 17;   // GPS 的 TX 接 GPIO 18、RX 接 GPIO 17

// ---- 判斷參數 ----
const uint32_t ACTIVE_GAP_MS     = 300;    // 300ms 內有震動算「正在晃」
const uint32_t SUSTAIN_MS        = 3000;   // 連續晃 3 秒 → 警報
const int      BURSTS_FOR_ALARM  = 3;      // 30 秒內晃 3 次 → 警報
const uint32_t BURST_WINDOW_MS   = 30000;
const uint32_t COOLDOWN_MS       = 2500;   // 播完語音後忽略震動（避免喇叭自己震到感測器）
const uint32_t ESCALATE_WINDOW_MS = 120000;// 2 分鐘內再犯就換更強的語音
const float    VOLUME            = 0.45f;  // 3Ω 喇叭不要開太大
const float    TILT_ALARM_DEG    = 60.0f;
const bool     QUIET_WHEN_OFFLINE = true;  // 設定了 Wi-Fi 但完全沒連線時：只暫存、不發聲

const char *AE_NAME = "ScootGuard-Node-01";
const char *ORIGIN  = "CScootGuardNode01";

I2SClass i2s;
volatile uint32_t edgeCount = 0, lastEdgeMs = 0;
void IRAM_ATTR onVib() { edgeCount++; lastEdgeMs = millis(); }

bool armed = true;
bool wifiConfigured = false, cseReady = false, mpuOk = false;
float baseX = 0, baseY = 0, baseZ = 1;
uint32_t seq = 0, ignoreUntil = 0, lastAlarmMs = 0;
int alarmLevel = 0;

// 斷線時暫存的事件
String queue[20];
int qn = 0;

// ---------- 語音 ----------
void playClip(const int16_t *clip, size_t n) {
  static int16_t buf[256];
  digitalWrite(PIN_AMP_SD, HIGH);
  size_t k = 0;
  for (size_t i = 0; i < n; i++) {
    buf[k++] = (int16_t)(clip[i] * VOLUME);
    if (k == 256) { i2s.write((uint8_t *)buf, sizeof(buf)); k = 0; }
  }
  if (k) i2s.write((uint8_t *)buf, k * sizeof(int16_t));
  memset(buf, 0, sizeof(buf));
  i2s.write((uint8_t *)buf, sizeof(buf));  // 補一段靜音，避免尾音爆音
  ignoreUntil = millis() + COOLDOWN_MS;
}
#define PLAY(name) playClip(name, sizeof(name) / sizeof(name[0]))

// ---------- MPU6050（讀不到就跳過）----------
bool readAccel(float &ax, float &ay, float &az) {
  Wire.beginTransmission(0x68); Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((uint8_t)0x68, (uint8_t)6) != 6) return false;
  int16_t x = (Wire.read() << 8) | Wire.read();
  int16_t y = (Wire.read() << 8) | Wire.read();
  int16_t z = (Wire.read() << 8) | Wire.read();
  ax = x / 16384.0f; ay = y / 16384.0f; az = z / 16384.0f;
  return true;
}
float tiltDeg() {
  float ax, ay, az;
  if (!mpuOk || !readAccel(ax, ay, az)) return -1;
  float dot = ax * baseX + ay * baseY + az * baseZ;
  float m = sqrtf(ax * ax + ay * ay + az * az) * sqrtf(baseX * baseX + baseY * baseY + baseZ * baseZ);
  if (m < 0.01f) return -1;
  return acosf(constrain(dot / m, -1.0f, 1.0f)) * 180.0f / PI;
}

// ---------- GPS（NEO-6M，9600 baud，NMEA）----------
// 只解析兩種句子：$GPRMC（有沒有定位、經緯度）、$GPGGA（衛星數）
struct {
  bool fix = false;          // 目前是否定位
  double lat = 0, lon = 0;   // 最後一次定位的位置（十進位度數）
  int sats = 0;              // 定位用的衛星數（GGA）
  int satsView = 0;          // 看得到的衛星數（GSV），室內沒定位時也有數字
  uint32_t fixMs = 0;        // 最後一次定位的 millis()，0 = 從來沒定位過
  uint32_t sentences = 0;    // 收到幾句有效的 NMEA（用來判斷 GPS 有沒有接好）
  uint32_t bytes = 0, badSum = 0;  // 原始位元組數、checksum 錯誤句數（除錯用）
} gps;

// "2502.1234","N" → 25.035390（NMEA 是「度 + 分」的格式）
double nmeaToDeg(const String &v, const String &hemi) {
  if (v.length() < 4) return 0;
  int dot = v.indexOf('.');
  int degLen = (dot > 0 ? dot : v.length()) - 2;
  double d = v.substring(0, degLen).toDouble() + v.substring(degLen).toDouble() / 60.0;
  return (hemi == "S" || hemi == "W") ? -d : d;
}

bool nmeaChecksumOk(const String &s) {
  int star = s.lastIndexOf('*');
  if (s[0] != '$' || star < 0 || star + 3 > (int)s.length()) return false;
  uint8_t sum = 0;
  for (int i = 1; i < star; i++) sum ^= (uint8_t)s[i];
  return sum == (uint8_t)strtol(s.substring(star + 1, star + 3).c_str(), nullptr, 16);
}

void parseNmea(const String &s) {
  if (!nmeaChecksumOk(s)) { gps.badSum++; return; }
  gps.sentences++;
  String f[15];
  int n = 0, start = 0, star = s.lastIndexOf('*');
  for (int i = 0; i <= star && n < 15; i++)
    if (s[i] == ',' || i == star) { f[n++] = s.substring(start, i); start = i + 1; }
  if (f[0].endsWith("RMC") && n >= 7) {
    gps.fix = f[2] == "A";
    if (gps.fix) {
      gps.lat = nmeaToDeg(f[3], f[4]);
      gps.lon = nmeaToDeg(f[5], f[6]);
      gps.fixMs = millis();
    }
  } else if (f[0].endsWith("GGA") && n >= 8) {
    gps.sats = f[7].toInt();
  } else if (f[0].endsWith("GSV") && n >= 4) {
    gps.satsView = f[3].toInt();
  }
}

void pollGps() {
  static String line;
  while (Serial1.available()) {
    char c = Serial1.read();
    gps.bytes++;
    if (c == '\n') { if (line.startsWith("$")) parseNmea(line); line = ""; }
    else if (c != '\r' && line.length() < 100) line += c;
  }
}

// 放進事件 / 狀態 JSON 的位置欄位；從來沒定位過就給 null
String gpsJson() {
  String j = String("\"gps_fix\":") + (gps.fix ? "true" : "false") + ",\"sats\":" + gps.sats + ",\"sats_view\":" + gps.satsView;
  if (gps.fixMs) {
    j += ",\"lat\":" + String(gps.lat, 6) + ",\"lon\":" + String(gps.lon, 6) +
         ",\"fix_age_s\":" + ((millis() - gps.fixMs) / 1000);
  } else {
    j += ",\"lat\":null,\"lon\":null";
  }
  return j;
}

// ---------- oneM2M ----------
int m2mPost(const String &path, int ty, const String &body) {
  if (WiFi.status() != WL_CONNECTED) return -1;
  HTTPClient http;
  http.setTimeout(3000);
  http.begin(String("http://") + CSE_HOST + ":" + CSE_PORT + path);
  http.addHeader("X-M2M-Origin", ORIGIN);
  http.addHeader("X-M2M-RI", String("req") + millis());
  http.addHeader("X-M2M-RVI", "3");
  http.addHeader("Accept", "application/json");
  http.addHeader("Content-Type", String("application/json;ty=") + ty);
  int code = http.POST(body);
  http.end();
  return code;
}

bool setupCse() {
  String ae = String("{\"m2m:ae\":{\"rn\":\"") + AE_NAME + "\",\"api\":\"Nscootguard\",\"rr\":true,\"srv\":[\"3\"]}}";
  int c1 = m2mPost("/cse-in", 2, ae);
  int c2 = m2mPost(String("/cse-in/") + AE_NAME, 3, "{\"m2m:cnt\":{\"rn\":\"events\"}}");
  int c3 = m2mPost(String("/cse-in/") + AE_NAME, 3, "{\"m2m:cnt\":{\"rn\":\"status\"}}");
  Serial.printf("oneM2M 註冊：AE %d、events %d、status %d（201 = 新建，403/409 = 已存在）\n", c1, c2, c3);
  return c2 == 201 || c2 == 409;  // AE 已註冊時會回 403，只要 events container 在就能用
}

String jsonEscape(const String &s) {
  String o;
  for (char c : s) { if (c == '"' || c == '\\') o += '\\'; o += c; }
  return o;
}

bool sendCin(const char *container, const String &con) {
  String body = String("{\"m2m:cin\":{\"cnf\":\"application/json:0\",\"con\":\"") + jsonEscape(con) + "\"}}";
  int code = m2mPost(String("/cse-in/") + AE_NAME + "/" + container, 4, body);
  Serial.printf("  → 送到 IN-CSE /%s：HTTP %d\n", container, code);
  return code == 201;
}
bool sendEvent(const String &con) { return sendCin("events", con); }

// 定期狀態（找車用）：每 60 秒一筆，只在有連線時送，不暫存（舊位置沒意義）
void sendStatus() {
  if (!online()) return;
  String con = String("{\"armed\":") + (armed ? "true" : "false") + "," + gpsJson() +
               ",\"tilt_deg\":" + String(tiltDeg(), 0) + ",\"queued\":" + qn +
               ",\"uptime_s\":" + (millis() / 1000) + "}";
  sendCin("status", con);
}

bool online() { return wifiConfigured && WiFi.status() == WL_CONNECTED && cseReady; }

void flushQueue() {
  while (qn > 0 && online()) {
    if (!sendEvent(queue[0])) break;
    for (int i = 1; i < qn; i++) queue[i - 1] = queue[i];
    qn--;
  }
}

// ---------- 事件 ----------
void raiseEvent(const char *type, int level, float durS, int bursts) {
  seq++;
  float tilt = tiltDeg();
  String con = String("{\"type\":\"") + type + "\",\"level\":" + level +
               ",\"duration_s\":" + String(durS, 1) + ",\"bursts\":" + bursts +
               ",\"tilt_deg\":" + String(tilt, 0) + "," + gpsJson() + ",\"seq\":" + seq +
               ",\"uptime_s\":" + (millis() / 1000) + "}";
  Serial.printf("[事件 #%lu] %s\n", (unsigned long)seq, con.c_str());

  bool isAlarm = level >= 2;
  bool canSpeak = !wifiConfigured || online() || !QUIET_WHEN_OFFLINE;
  if (isAlarm && canSpeak) {
    digitalWrite(PIN_LED, HIGH);
    if (alarmLevel <= 1) PLAY(VOICE_WARN1);
    else if (alarmLevel == 2) PLAY(VOICE_WARN2);
    else PLAY(VOICE_WARN3);
    digitalWrite(PIN_LED, LOW);
  } else if (isAlarm) {
    Serial.println("  完全沒有連線：只暫存、不發聲");
  }

  if (online()) {
    flushQueue();
    if (!sendEvent(con) && qn < 20) queue[qn++] = con;
  } else if (wifiConfigured && qn < 20) {
    queue[qn++] = con;
    Serial.printf("  暫存中（%d 筆）\n", qn);
  }
}

void triggerAlarm(const char *type, float durS, int bursts) {
  uint32_t now = millis();
  alarmLevel = (lastAlarmMs && now - lastAlarmMs < ESCALATE_WINDOW_MS) ? min(alarmLevel + 1, 3) : 1;
  lastAlarmMs = now;
  raiseEvent(type, 1 + alarmLevel, durS, bursts);
}

// ---------- Wi-Fi ----------
void connectWifi(uint32_t waitMs) {
  if (!wifiConfigured) return;
  if (WiFi.status() != WL_CONNECTED) {
    static bool begun = false;
    if (!begun) { WiFi.begin(WIFI_SSID, WIFI_PASS); begun = true; }  // 只呼叫一次，之後讓它自己重連
    else WiFi.reconnect();
    uint32_t t = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t < waitMs) delay(200);
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("Wi-Fi 已連線，IP %s\n", WiFi.localIP().toString().c_str());
    if (!cseReady) cseReady = setupCse();
  } else {
    Serial.println("Wi-Fi 連不上，稍後重試");
  }
}

void setup() {
  Serial.begin(115200);
  delay(1200);
  Serial.println("\n=== ScootGuard 節點 ===");
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_AMP_SD, OUTPUT);
  pinMode(PIN_VIB, INPUT);
  attachInterrupt(digitalPinToInterrupt(PIN_VIB), onVib, RISING);

  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.beginTransmission(0x68); Wire.write(0x6B); Wire.write(0);
  mpuOk = Wire.endTransmission() == 0 && readAccel(baseX, baseY, baseZ);
  Serial.printf("MPU6050：%s\n", mpuOk ? "正常（傾倒偵測開啟）" : "讀不到（先略過傾倒偵測）");

  Serial1.setRxBufferSize(2048);  // 播語音時會卡住幾秒，緩衝區大一點才不會漏掉 NMEA
  Serial1.begin(9600, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);

  i2s.setPins(PIN_BCLK, PIN_LRC, PIN_DIN);
  i2s.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO);

  wifiConfigured = strlen(WIFI_SSID) > 0;
  if (wifiConfigured) { WiFi.mode(WIFI_STA); connectWifi(10000); }
  else Serial.println("沒有設定 Wi-Fi：離線展示模式（照樣播語音）");

  PLAY(VOICE_ARMED);
  Serial.println("防盜已啟動。輸入 t 模擬警報、f 找車語音、a 切換上鎖、s 狀態、g GPS");
}

void loop() {
  uint32_t now = millis();
  pollGps();

  if (Serial.available()) {
    char c = Serial.read();
    if (c == 't') triggerAlarm("vibration", 3.0f, 3);
    if (c == 'f') { digitalWrite(PIN_LED, HIGH); PLAY(VOICE_FIND); digitalWrite(PIN_LED, LOW); }
    if (c == 'a') { armed = !armed; Serial.printf("上鎖：%s\n", armed ? "是" : "否"); if (armed) PLAY(VOICE_ARMED); }
    if (c == 'h') {  // 最基本的 HTTP 測試：確認連得到 IN-CSE
      WiFiClient cl;
      uint32_t t0 = millis();
      bool ok = cl.connect(CSE_HOST, CSE_PORT, 3000);
      Serial.printf("TCP 連線 %s:%d → %s（%lu ms）\n", CSE_HOST, CSE_PORT, ok ? "成功" : "失敗", millis() - t0);
      if (ok) {
        cl.print("GET /cse-in HTTP/1.1\r\nHost: cse\r\nX-M2M-Origin: CAdmin\r\nX-M2M-RI: h1\r\nX-M2M-RVI: 3\r\nAccept: application/json\r\nConnection: close\r\n\r\n");
        uint32_t t1 = millis();
        while (!cl.available() && millis() - t1 < 6000) delay(10);
        String head = cl.readStringUntil('\n');
        Serial.printf("回應（%lu ms）：%s\n", millis() - t1, head.length() ? head.c_str() : "（沒有任何回應）");
        cl.stop();
      }
    }
    if (c == 'w') {
      Serial.println("掃描 Wi-Fi 中…");
      WiFi.disconnect(false);
      delay(200);
      int n = WiFi.scanNetworks();
      for (int i = 0; i < n; i++)
        Serial.printf("  %-24s 訊號 %d dBm  頻道 %d%s\n", WiFi.SSID(i).c_str(), WiFi.RSSI(i), WiFi.channel(i),
                      WiFi.SSID(i) == WIFI_SSID ? "  ← 就是這個" : "");
      Serial.printf("共 %d 個（ESP32-S3 只看得到 2.4GHz）\n", n);
    }
    if (c == 's') Serial.printf("上鎖 %d｜Wi-Fi %d｜IN-CSE %d｜暫存 %d 筆｜傾斜 %.0f 度｜GPS %s，看得到 %d 顆\n",
                                armed, WiFi.status() == WL_CONNECTED, cseReady, qn, tiltDeg(),
                                gps.fix ? "已定位" : "未定位", gps.satsView);
    if (c == 'g') {
      Serial.printf("GPS：%lu bytes、%lu 句 NMEA（checksum 錯 %lu）｜%s｜定位用 %d 顆、看得到 %d 顆\n", (unsigned long)gps.bytes, (unsigned long)gps.sentences, (unsigned long)gps.badSum,
                    gps.fix ? "已定位" : "未定位", gps.sats, gps.satsView);
      if (gps.sentences == 0) Serial.println("  完全沒收到資料：檢查 GPS 的 TX 是否接在 GPIO 18");
      if (gps.fixMs) Serial.printf("  位置 %.6f, %.6f（%lu 秒前）\n  https://maps.google.com/?q=%.6f,%.6f\n",
                                   gps.lat, gps.lon, (unsigned long)((now - gps.fixMs) / 1000), gps.lat, gps.lon);
      Serial.printf("  {%s}\n", gpsJson().c_str());
    }
  }

  static uint32_t lastWifiTry = 0;
  if (wifiConfigured && now - lastWifiTry > 15000) {
    lastWifiTry = now;
    if (WiFi.status() != WL_CONNECTED || !cseReady) connectWifi(3000);
    flushQueue();
  }

  static uint32_t lastStatus = 0;
  if (now - lastStatus > 60000) { lastStatus = now; sendStatus(); }

  if (!armed) return;
  if (now < ignoreUntil) { edgeCount = 0; return; }

  // 兩段式判斷
  static bool active = false;
  static uint32_t activeStart = 0;
  static uint32_t bursts[BURSTS_FOR_ALARM];
  static int nb = 0;
  bool shakingNow = edgeCount > 0 && (now - lastEdgeMs) < ACTIVE_GAP_MS;

  if (shakingNow && !active) {            // 新的一次晃動
    active = true; activeStart = now;
    int k = 0;
    for (int i = 0; i < nb; i++) if (now - bursts[i] < BURST_WINDOW_MS) bursts[k++] = bursts[i];
    nb = k;
    if (nb < BURSTS_FOR_ALARM) bursts[nb++] = now;
    if (nb >= BURSTS_FOR_ALARM) { nb = 0; active = false; edgeCount = 0; triggerAlarm("vibration", 0.5f, BURSTS_FOR_ALARM); return; }
    Serial.printf("輕碰（30 秒內第 %d 次）：只記錄\n", nb);
  }
  if (active && shakingNow && now - activeStart >= SUSTAIN_MS) {
    active = false; nb = 0; edgeCount = 0;
    triggerAlarm("vibration", (now - activeStart) / 1000.0f, 1);
    return;
  }
  if (active && !shakingNow) { active = false; edgeCount = 0; }

  // 傾倒偵測（MPU6050 正常時）
  static uint32_t tiltSince = 0;
  static uint32_t lastTiltCheck = 0;
  if (mpuOk && now - lastTiltCheck > 200) {
    lastTiltCheck = now;
    float t = tiltDeg();
    if (t > TILT_ALARM_DEG) {
      if (!tiltSince) tiltSince = now;
      if (now - tiltSince > 2000) { tiltSince = 0; triggerAlarm("tipover", 2.0f, 0); }
    } else tiltSince = 0;
  }
}
