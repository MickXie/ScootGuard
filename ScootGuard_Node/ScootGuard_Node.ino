// ScootGuard 節點韌體（MVP）
// 板子：ESP32-S3-N16R8，Arduino ESP32 core 3.x / 4.x
// 流程：SW-420 偵測震動 → 兩段式判斷 → 播放嚇阻語音 → 送 contentInstance 到 oneM2M IN-CSE
// 序列埠 115200：t = 模擬警報，f = 找車語音，a = 切換上鎖，s = 狀態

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

bool sendEvent(const String &con) {
  String body = String("{\"m2m:cin\":{\"cnf\":\"application/json:0\",\"con\":\"") + jsonEscape(con) + "\"}}";
  int code = m2mPost(String("/cse-in/") + AE_NAME + "/events", 4, body);
  Serial.printf("  → 送到 IN-CSE：HTTP %d\n", code);
  return code == 201;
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
               ",\"tilt_deg\":" + String(tilt, 0) + ",\"seq\":" + seq +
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

  i2s.setPins(PIN_BCLK, PIN_LRC, PIN_DIN);
  i2s.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO);

  wifiConfigured = strlen(WIFI_SSID) > 0;
  if (wifiConfigured) { WiFi.mode(WIFI_STA); connectWifi(10000); }
  else Serial.println("沒有設定 Wi-Fi：離線展示模式（照樣播語音）");

  PLAY(VOICE_ARMED);
  Serial.println("防盜已啟動。輸入 t 模擬警報、f 找車語音、a 切換上鎖、s 狀態");
}

void loop() {
  uint32_t now = millis();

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
    if (c == 's') Serial.printf("上鎖 %d｜Wi-Fi %d｜IN-CSE %d｜暫存 %d 筆｜傾斜 %.0f 度\n",
                                armed, WiFi.status() == WL_CONNECTED, cseReady, qn, tiltDeg());
  }

  static uint32_t lastWifiTry = 0;
  if (wifiConfigured && now - lastWifiTry > 15000) {
    lastWifiTry = now;
    if (WiFi.status() != WL_CONNECTED || !cseReady) connectWifi(3000);
    flushQueue();
  }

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
