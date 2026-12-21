// ScootGuard 節點韌體（MVP）
// 板子：ESP32-S3-N16R8，Arduino ESP32 core 3.x / 4.x
// 流程：上鎖後才偵測 → MPU6050 看搖晃幅度 → 兩段式判斷 → 播放嚇阻語音 → 送 contentInstance 到 oneM2M IN-CSE
//       每 2 秒回報一次狀態（GPS、傾斜、震動曲線），並讀取網頁下的指令（commands container）
// 手機當鑰匙：走遠自動上鎖、靠近自動解鎖（phone_key.h）；判斷邏輯在 logic.h
// 沒網路時：任何手機開「幫忙轉送」網頁，用藍牙把加密的事件和狀態帶到平台、把指令帶回來（relay_crypto.h）
// 遠端更新：平台送 ota 指令，板子用 Wi-Fi 下載新韌體；新版連不上平台 2 分鐘就自動退回舊版
// 序列埠 115200：t = 模擬警報，f = 找車語音，a = 切換上鎖，p = 配對手機，m = 看搖晃幅度 10 秒，s = 狀態，g = GPS

#include <WiFi.h>
#include <HTTPClient.h>
#include <ESPmDNS.h>
#include <Wire.h>
#include <ESP_I2S.h>
#include <math.h>
#include "secrets.h"
#include "voice_clips.h"
#include "voice_styles.h"
#include "logic.h"
#include "phone_key.h"
#include "relay_crypto.h"
#include <Update.h>
#include <esp_ota_ops.h>
#if __has_include("cse_token.h")
#include "cse_token.h"             // flash.sh 自動產生：和平台共用的權杖，沒有它平台會回 401
#else
#define CSE_TOKEN ""
#endif

// ---- 腳位（和接線圖一致）----
const int PIN_VIB = 11, PIN_SDA = 8, PIN_SCL = 9;
const int PIN_BCLK = 5, PIN_LRC = 4, PIN_DIN = 6, PIN_AMP_SD = 7;
const int PIN_LED = 12;
const int PIN_GPS_RX = 18, PIN_GPS_TX = 17;   // GPS 的 TX 接 GPIO 18、RX 接 GPIO 17

// ---- 判斷參數 ----
const uint32_t COOLDOWN_MS       = 2500;   // 播完語音後忽略震動（避免喇叭自己震到感測器）
const uint32_t ESCALATE_WINDOW_MS = 120000;// 2 分鐘內再犯就換更強的語音
const float    VOLUMES[3]        = {0.35f, 0.60f, 0.85f};  // 小、中、大；語音檔的峰值已經限制過
const uint32_t ARM_GRACE_MS      = 5000;   // 上鎖後 5 秒才開始看，讓車主把手拿開
const float    TILT_ALARM_DEG    = 45.0f;  // 和上鎖當下的姿勢比；側柱立正只差十幾度
const bool     QUIET_WHEN_OFFLINE = true;  // 設定了 Wi-Fi 但完全沒連線時：只暫存、不發聲

const char *AE_NAME = "ScootGuard-Node-01";
const char *ORIGIN  = "CScootGuardNode01";
#if __has_include("fw_version.h")
#include "fw_version.h"            // flash.sh 每次編譯都會寫新的時間
#else
#define FW_BUILD __DATE__ " " __TIME__
#endif
const char *FW_VERSION = FW_BUILD;  // 網頁看得到，用來確認遠端更新有沒有換成新版
const int   OTA_PORT = 8092;                        // 平台放新韌體的地方（只在同一個 Wi-Fi）

I2SClass i2s;
volatile uint32_t lastEdgeMs = 0;   // SW-420：只在 MPU6050 讀不到時備用
void IRAM_ATTR onVib() { lastEdgeMs = millis(); }

// 第二組 Wi-Fi 和平台電腦名稱都是選填（寫在 secrets.h）：換場地不用重新燒錄
#ifndef WIFI_SSID2
#define WIFI_SSID2 ""
#define WIFI_PASS2 ""
#endif
#ifndef CSE_MDNS
#define CSE_MDNS ""
#endif
// 選配 18650 電池：在 secrets.h 加 #define BATT_PIN 2（電池經兩顆 100kΩ 分壓接到 GPIO 2）。沒定義就不回報電量
#ifdef BATT_PIN
int battPct() {
  uint32_t sum = 0;
  for (int i = 0; i < 8; i++) sum += analogReadMilliVolts(BATT_PIN);
  return battPercent(sum / 8 * 2);
}
#define BATT_JSON (",\"batt\":" + String(battPct()))
#else
#define BATT_JSON String("")
#endif
String cseHost = CSE_HOST;         // 連不到時會用 CSE_MDNS 重新找
int cseFails = 0;                  // 連續失敗次數，3 次就當作平台離線
String lastCmd = "";               // 最後執行的指令編號，回報給網頁確認
bool cmdPrimed = false;            // 開機後先記住舊指令，不重複執行
float motBuf[8]; int motN = 0;     // 每 0.5 秒的最大搖晃幅度（g）

Preferences prefs;                 // 斷電後記得上鎖狀態和設定
PhoneKey phone;
AutoLock autoLock;
ShakeDetector shake;
MoveGuard moveGuard;
TrackLog track;                    // 車被移走後的路線
uint32_t trackId = 0;
bool night = false;                // 夜間（平台依時間通知）：音量最多到「中」
bool armed = false, autoOn = true;
int sens = 1, vol = 2, style = 0;  // style：警告語音 0 標準、1 AI 正經、2 AI 搞笑
const char *lockBy = "boot";       // 最後一次上鎖／解鎖是誰做的：manual、phone、boot
uint32_t armedAt = 0;

// 感測工作每 10ms 讀一次 MPU6050，不會被網路或語音卡住；主迴圈只讀結果
volatile float nowX = 0, nowY = 0, nowZ = 1, motPeak = 0;
volatile uint32_t lastMoveMs = 0;
volatile int shakeResult = SHAKE_NONE;
volatile float shakeSecs = 0;
volatile bool speaking = false, shakeReset = false;
bool wifiConfigured = false, cseReady = false, mpuOk = false;
float baseX = 0, baseY = 0, baseZ = 1;
uint32_t seq = 0, ignoreUntil = 0, lastAlarmMs = 0;
int alarmLevel = 0;

// 斷線時暫存的事件
String queue[20];
uint32_t queueSeq[20];            // 每筆的 seq，手機轉送時用來確認是哪一筆送到了
int qn = 0;

// 手機轉送
RelayCrypto relayBox;
uint32_t bootId = 0, relayCtr = 0, relayOkMs = 0;
uint64_t lastCmdNum = 0;           // 執行過最大的指令編號（存在快閃記憶體），舊指令被重送也不會再執行
bool netOff = false;               // 展示用：假裝沒網路（序列埠 o 或網頁指令 net_off）
bool relayActive() { return relayOkMs && millis() - relayOkMs < 60000; }

// 供電：接電腦時電腦會和板子通訊；行動電源或充電器只有供電
bool onPc = false; uint32_t usbPowerSince = 0;
String otaNote = "";               // 最近一次遠端更新的結果
bool otaChecked = false;

// ---------- 語音 ----------
// 標準語音是 16 位元；AI 寫的台詞用 8 位元 μ-law 存，播放時還原
inline int16_t sampleOf(int16_t v) { return v; }
inline int16_t sampleOf(uint8_t v) {
  static int16_t table[256]; static bool ready = false;
  if (!ready) { for (int i = 0; i < 256; i++) { float y = i / 127.5f - 1; table[i] = (int16_t)(copysignf((powf(256, fabsf(y)) - 1) / 255, y) * 32767); } ready = true; }
  return table[v];
}
template <typename T> void playClip(const T *clip, size_t n) {
  static int16_t buf[256];
  speaking = true;
  const float g = VOLUMES[night ? min(vol, 1) : vol];
  memset(buf, 0, sizeof(buf));
  i2s.write((uint8_t *)buf, sizeof(buf));  // 先送靜音，擴大機打開時才不會吃掉第一個字
  digitalWrite(PIN_AMP_SD, HIGH);
  delay(10);
  size_t k = 0;
  for (size_t i = 0; i < n; i++) {
    buf[k++] = (int16_t)(sampleOf(clip[i]) * g);
    if (k == 256) { i2s.write((uint8_t *)buf, sizeof(buf)); k = 0; }
  }
  if (k) i2s.write((uint8_t *)buf, k * sizeof(int16_t));
  memset(buf, 0, sizeof(buf));
  i2s.write((uint8_t *)buf, sizeof(buf));  // 補一段靜音，避免尾音爆音
  delay(150);                              // 等 I2S 緩衝區播完
  digitalWrite(PIN_AMP_SD, LOW);           // 不說話時關掉擴大機，才不會一直有滋滋聲
  ignoreUntil = millis() + COOLDOWN_MS;
  speaking = false;
}
#define PLAY(name) playClip(name, sizeof(name) / sizeof(name[0]))

void playWarning(int step) {       // step 1～3：越來越強烈
  if (style == 1) { if (step <= 1) PLAY(VOICE_AI1); else if (step == 2) PLAY(VOICE_AI2); else PLAY(VOICE_AI3); }
  else if (style == 2) { if (step <= 1) PLAY(VOICE_FUN1); else if (step == 2) PLAY(VOICE_FUN2); else PLAY(VOICE_FUN3); }
  else { if (step <= 1) PLAY(VOICE_WARN1); else if (step == 2) PLAY(VOICE_WARN2); else PLAY(VOICE_WARN3); }
}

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
  if (!mpuOk) return -1;
  float ax = nowX, ay = nowY, az = nowZ;
  float dot = ax * baseX + ay * baseY + az * baseZ;
  float m = sqrtf(ax * ax + ay * ay + az * az) * sqrtf(baseX * baseX + baseY * baseY + baseZ * baseZ);
  if (m < 0.01f) return -1;
  return acosf(constrain(dot / m, -1.0f, 1.0f)) * 180.0f / PI;
}

// 現在的姿勢當作基準。側柱、中柱、斜坡都可以，所以每次上鎖都重設
void setBase() { baseX = nowX; baseY = nowY; baseZ = nowZ; }

// 每 10ms 一次：慢的平均是「姿勢」，和它的差就是「搖晃」（單位 g）
void motionTask(void *) {
  float x, y, z, mx = baseX, my = baseY, mz = baseZ;
  TickType_t tick = xTaskGetTickCount();
  for (;;) {
    vTaskDelayUntil(&tick, pdMS_TO_TICKS(10));
    uint32_t now = millis();
    float dev = 0;
    if (mpuOk) {
      if (!readAccel(x, y, z)) continue;
      const float slow = 0.01f, quick = 0.1f;       // 時間常數約 1 秒、0.1 秒
      mx += (x - mx) * slow; my += (y - my) * slow; mz += (z - mz) * slow;
      nowX += (x - nowX) * quick; nowY += (y - nowY) * quick; nowZ += (z - nowZ) * quick;
      dev = sqrtf((x - mx) * (x - mx) + (y - my) * (y - my) + (z - mz) * (z - mz));
    } else if (lastEdgeMs && now - lastEdgeMs < 100) dev = 1;
    if (speaking || (int32_t)(now - ignoreUntil) < 0) { shake.reset(); continue; }   // 喇叭自己的震動不算
    if (dev > motPeak) motPeak = dev;
    if (dev > 0.06f) lastMoveMs = now;
    if (shakeReset) { shake.reset(); shakeReset = false; }
    shake.threshold = SENS_G[sens];
    if (!armed || now - armedAt < ARM_GRACE_MS) { shake.reset(); continue; }
    int res = shake.update(now, dev);
    if (res && shakeResult < res) { shakeSecs = shake.seconds(); shakeResult = res; }
  }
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
  http.setConnectTimeout(1200);
  http.setTimeout(3000);
  http.begin(String("http://") + cseHost + ":" + CSE_PORT + path);
  http.addHeader("X-M2M-Origin", ORIGIN);
  http.addHeader("X-M2M-RI", String("req") + millis());
  http.addHeader("X-M2M-RVI", "3");
  http.addHeader("Accept", "application/json");
  http.addHeader("Authorization", "Bearer " CSE_TOKEN);
  http.addHeader("Content-Type", String("application/json;ty=") + ty);
  int code = http.POST(body);
  http.end();
  noteResult(code);
  return code;
}

// 連續 3 次連不到就標成離線，讓主迴圈重新找平台
void noteResult(int code) {
  if (code > 0) { cseFails = 0; return; }
  if (++cseFails >= 3 && cseReady) { cseReady = false; Serial.println("平台連不到，稍後重新尋找"); }
}

// 讀 container 最新一筆的 con；沒有資料回傳 404
int m2mLatest(const char *container, String &con) {
  HTTPClient http;
  http.setConnectTimeout(1200);
  http.setTimeout(3000);
  http.begin(String("http://") + cseHost + ":" + CSE_PORT + "/cse-in/" + AE_NAME + "/" + container + "/la");
  http.addHeader("X-M2M-Origin", ORIGIN);
  http.addHeader("X-M2M-RI", String("get") + millis());
  http.addHeader("X-M2M-RVI", "3");
  http.addHeader("Accept", "application/json");
  http.addHeader("Authorization", "Bearer " CSE_TOKEN);
  int code = http.GET();
  if (code == 200) {
    String b = http.getString();
    int k = b.indexOf("\"con\"");
    int q1 = k < 0 ? -1 : b.indexOf('"', b.indexOf(':', k));
    int q2 = q1 < 0 ? -1 : b.indexOf('"', q1 + 1);
    con = q2 > 0 ? b.substring(q1 + 1, q2) : "";
  }
  http.end();
  noteResult(code);
  return code;
}

// 先試目前的 IP，不通就用電腦名稱（mDNS）找新的 IP
bool findCse() {
  WiFiClient c;
  if (c.connect(cseHost.c_str(), CSE_PORT, 1000)) { c.stop(); return true; }
  if (strlen(CSE_MDNS) == 0) return false;
  static bool started = false;
  if (!started) started = MDNS.begin("scootguard");
  IPAddress ip = MDNS.queryHost(CSE_MDNS, 2000);
  if (ip == IPAddress()) return false;
  cseHost = ip.toString();
  Serial.printf("用電腦名稱找到平台：%s\n", cseHost.c_str());
  return true;
}

bool setupCse() {
  if (!findCse()) { Serial.println("找不到平台：電腦有執行 platform/start.sh 嗎？"); return false; }
  cseFails = 0;
  String ae = String("{\"m2m:ae\":{\"rn\":\"") + AE_NAME + "\",\"api\":\"Nscootguard\",\"rr\":true,\"srv\":[\"3\"]}}";
  int c1 = m2mPost("/cse-in", 2, ae);
  int c2 = m2mPost(String("/cse-in/") + AE_NAME, 3, "{\"m2m:cnt\":{\"rn\":\"events\"}}");
  int c3 = m2mPost(String("/cse-in/") + AE_NAME, 3, "{\"m2m:cnt\":{\"rn\":\"status\",\"mni\":300}}");
  m2mPost(String("/cse-in/") + AE_NAME, 3, "{\"m2m:cnt\":{\"rn\":\"commands\",\"mni\":50}}");
  m2mPost(String("/cse-in/") + AE_NAME, 3, "{\"m2m:cnt\":{\"rn\":\"location\",\"mni\":500}}");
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
  if (strcmp(container, "status") != 0)  // 狀態每 2 秒一筆，不印
    Serial.printf("  → 送到 IN-CSE /%s：HTTP %d\n", container, code);
  return code == 201;
}
bool sendEvent(const String &con) { return sendCin("events", con); }

// 狀態 JSON；compact 給手機轉送用（藍牙一次最多 512 bytes），拿掉比較不重要的欄位
String statusJson(bool compact) {
  String mot;
  if (!compact) { for (int i = 0; i < motN; i++) { if (i) mot += ","; mot += String(motBuf[i], 2); } motN = 0; }
  String j = String("{\"armed\":") + (armed ? "true" : "false") + ",\"tilt_deg\":" + (mpuOk ? String(tiltDeg(), 0) : String("-1")) +
             ",\"queued\":" + qn + ",\"last_cmd\":\"" + lastCmd + "\",\"sens\":" + sens + ",\"vol\":" + vol + ",\"style\":" + style +
             ",\"auto\":" + (autoOn ? "true" : "false") + ",\"lock_by\":\"" + lockBy + "\"" +
             ",\"phone\":\"" + (phone.isPairing() ? "pairing" : !phone.paired() ? "none" : phone.present() ? "near" : "away") + "\"" +
             ",\"power\":\"" + (onPc ? "pc" : "usb") + "\",\"power_min\":" + ((millis() - usbPowerSince) / 60000) +
             ",\"helpers\":" + phone.helpers() + ",\"net_off\":" + (netOff ? "true" : "false") + ",\"uptime_s\":" + (millis() / 1000) + BATT_JSON;
  if (compact) return j + ",\"gps_fix\":" + (gps.fix ? "true" : "false") + (gps.fixMs ? ",\"lat\":" + String(gps.lat, 6) + ",\"lon\":" + String(gps.lon, 6) : String("")) + "}";
  return j + "," + gpsJson() + ",\"rssi\":" + WiFi.RSSI() + ",\"mot\":[" + mot + "],\"thr\":" + String(SENS_G[sens], 2) +
         ",\"night\":" + (night ? "true" : "false") + ",\"tracking\":" + (track.on ? "true" : "false") +
         ",\"phone_rssi\":" + (phone.present() ? String(phone.rssi(), 0) : String("null")) +
         ",\"fw\":\"" + FW_VERSION + "\",\"ota\":\"" + otaNote + "\",\"cpu_mhz\":" + getCpuFrequencyMhz() + "}";
}

// 定期狀態：每 2 秒一筆，只在有連線時送，不暫存（舊狀態沒意義）
void sendStatus() {
  if (!online()) return;
  sendCin("status", statusJson(false));
}

// 移動軌跡：有連線才送，送成功才清掉；斷線期間的點會留著，連上後一次補傳
void sendTrack() {
  if (!track.n || !online()) return;
  String con = String("{\"type\":\"track\",\"id\":\"") + String(trackId, HEX) + "\",\"pts\":[";
  uint32_t now = millis();
  for (int i = 0; i < track.n; i++)
    con += String(i ? "," : "") + "[" + String(track.p[i].lat, 6) + "," + String(track.p[i].lon, 6) + "," + ((now - track.p[i].t) / 1000) + "]";
  if (sendCin("location", con + "]}")) track.n = 0;
}

bool online() { return wifiConfigured && !netOff && WiFi.status() == WL_CONNECTED && cseReady; }

void popQueue() {
  for (int i = 1; i < qn; i++) { queue[i - 1] = queue[i]; queueSeq[i - 1] = queueSeq[i]; }
  if (qn) qn--;
}
void pushQueue(const String &con) {
  if (qn >= 20) popQueue();          // 滿了丟掉最舊的
  queue[qn] = con; queueSeq[qn] = seq; qn++;
}

void flushQueue() {
  while (qn > 0 && online()) {
    if (!sendEvent(queue[0])) break;
    popQueue();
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
  bool canSpeak = !wifiConfigured || online() || relayActive() || !QUIET_WHEN_OFFLINE;
  if (isAlarm && canSpeak) {
    digitalWrite(PIN_LED, HIGH);
    playWarning(alarmLevel);
    digitalWrite(PIN_LED, LOW);
  } else if (isAlarm) {
    Serial.println("  完全沒有連線：只暫存、不發聲");
  }

  if (online()) {
    flushQueue();
    if (!sendEvent(con)) pushQueue(con);
  } else {
    pushQueue(con);
    Serial.printf("  暫存中（%d 筆），等 Wi-Fi 或手機轉送\n", qn);
  }
}

void triggerAlarm(const char *type, float durS, int bursts) {
  uint32_t now = millis();
  alarmLevel = (lastAlarmMs && now - lastAlarmMs < ESCALATE_WINDOW_MS) ? min(alarmLevel + 1, 3) : 1;
  lastAlarmMs = now;
  raiseEvent(type, 1 + alarmLevel, durS, bursts);
}

// ---------- 喇叭自我檢查 ----------
// 播 300 Hz 純音，用 MPU6050 量板子的震動有沒有變大；喇叭和板子放在同一個桌面或盒子才準
void setMpuFilter(uint8_t v) { Wire.beginTransmission(0x68); Wire.write(0x1A); Wire.write(v); Wire.endTransmission(); }
float vibRms(bool tone) {
  static int16_t buf[128];
  float x, y, z, sum = 0, sq = 0, ph = 0; int n = 0;
  uint32_t t0 = millis();
  while (millis() - t0 < 1500) {
    for (int i = 0; i < 128; i++) { buf[i] = tone ? (int16_t)(20000 * sinf(ph)) : 0; ph += 2 * PI * 300 / VOICE_RATE; if (ph > 2 * PI) ph -= 2 * PI; }
    i2s.write((uint8_t *)buf, sizeof(buf));
    if (millis() - t0 > 200 && readAccel(x, y, z)) { float m = x + y + z; sum += m; sq += m * m; n++; }
  }
  return n ? sqrtf(max(0.0f, sq / n - (sum / n) * (sum / n))) * 1000 : -1;
}
void speakerTest() {
  speaking = true; delay(30); setMpuFilter(0); delay(50);
  // 擴大機的 SD 腳內部有約 100k 下拉：有接到時上拉只會到 2 V 多，線掉了會和空腳一樣接近 3.3 V
  auto pulled = [](int pin) {
    pinMode(pin, INPUT); analogReadMilliVolts(pin);          // analogRead 會關掉上拉，所以之後再打開
    gpio_pullup_en((gpio_num_t)pin); delay(20);
    int mv = analogReadMilliVolts(pin); gpio_pullup_dis((gpio_num_t)pin); return mv;
  };
  int sd = pulled(PIN_AMP_SD), spare = pulled(1);            // GPIO 1 沒接東西，當對照
  Serial.printf("擴大機 SD 腳 %d mV，空腳對照 %d mV\n", sd, spare);
  pinMode(PIN_AMP_SD, OUTPUT);
  i2s.end();
  for (int p : {PIN_LRC, PIN_BCLK, PIN_DIN, PIN_AMP_SD}) {   // 輸出高、低各讀一次：讀不到就是短路
    pinMode(p, INPUT | OUTPUT); digitalWrite(p, HIGH); delay(2); int h = digitalRead(p); digitalWrite(p, LOW); delay(2);
    Serial.printf("  GPIO %d：高 %d、低 %d%s\n", p, h, digitalRead(p), h ? "" : "  ← 可能短路到地");
  }
  i2s.setPins(PIN_BCLK, PIN_LRC, PIN_DIN);
  Serial.printf("  I2S 重新啟動：%s\n", i2s.begin(I2S_MODE_STD, VOICE_RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO) ? "成功" : "失敗");
  digitalWrite(PIN_AMP_SD, LOW);  float off = vibRms(true);     // 擴大機關閉：對照組
  digitalWrite(PIN_AMP_SD, HIGH); float quiet = vibRms(false), on = vibRms(true), on2 = vibRms(true);
  int16_t zero[128] = {0}; i2s.write((uint8_t *)zero, sizeof(zero));
  delay(150); digitalWrite(PIN_AMP_SD, LOW);
  setMpuFilter(4); ignoreUntil = millis() + COOLDOWN_MS; speaking = false;
  Serial.printf("喇叭檢查（震動 mg）：擴大機關 %.1f｜開但靜音 %.1f｜播放 %.1f、%.1f\n", off, quiet, on, on2);
}

// ---------- 上鎖 ----------
void setLock(bool on, const char *by) {
  bool changed = armed != on;
  lockBy = by;
  if (on) { setBase(); shakeReset = true; shakeResult = SHAKE_NONE; alarmLevel = 0; lastAlarmMs = 0; moveGuard.reset(); }
  else track.stop();
  armed = on;
  if (changed) prefs.putBool("armed", on);
  Serial.printf("[%s] %s\n", by, on ? "上鎖" : "解鎖");
  sendStatus();                             // 先回報再開口，網頁不用等語音播完
  if (on && changed && online()) sendCin("location", String("{\"type\":\"parked\",") + gpsJson() + ",\"by\":\"" + by + "\"}");
  if (on) PLAY(VOICE_ARMED); else PLAY(VOICE_UNLOCK);
  armedAt = millis();                       // 語音播完才開始算緩衝時間
}

// ---------- 網頁指令 ----------
void findMe() { digitalWrite(PIN_LED, HIGH); PLAY(VOICE_FIND); digitalWrite(PIN_LED, LOW); }

// 指令格式「動作 編號」，例如 "find 1734758123"；編號是平台的毫秒時間，越新越大
void runCommand(const String &act, const String &id) {
  uint64_t num = strtoull(id.c_str(), nullptr, 10);
  if (num > lastCmdNum) { lastCmdNum = num; prefs.putULong64("lcmd", num); }
  lastCmd = id;
  Serial.printf("[指令] %s %s\n", act.c_str(), id.c_str());
  if (act == "find") findMe();
  else if (act == "arm") setLock(true, "manual");
  else if (act == "disarm") setLock(false, "manual");
  else if (act == "pair") phone.openPairing();
  else if (act == "unpair") { phone.forgetAll(); autoLock.reset(millis()); }
  else if (act == "auto_on" || act == "auto_off") { autoOn = act == "auto_on"; prefs.putBool("auto", autoOn); }
  else if (act.startsWith("night_")) night = act.endsWith("1");
  else if (act.startsWith("sens_")) { sens = constrain(act.substring(5).toInt(), 0, 2); prefs.putInt("sens", sens); }
  else if (act.startsWith("vol_")) { vol = constrain(act.substring(4).toInt(), 0, 2); prefs.putInt("vol", vol); PLAY(VOICE_FIND); }
  else if (act.startsWith("style_")) { style = constrain(act.substring(6).toInt(), 0, 2); prefs.putInt("style", style); sendStatus(); playWarning(1); }
  else if (act == "test") triggerAlarm("test", 0, 0);
  else if (act == "net_off" || act == "net_on") setNetOff(act == "net_off");
  else if (act.startsWith("ota:")) { sendStatus(); doOta(act); }
  sendStatus();
}

void pollCommands() {
  if (!online()) return;
  String con;
  int code = m2mLatest("commands", con);
  if (code != 200 && code != 404) return;
  int sp = con.indexOf(' ');
  String act = con.substring(0, max(sp, 0)), id = con.substring(sp + 1);
  if (!cmdPrimed) { cmdPrimed = true; lastCmd = id; return; }
  if (sp < 1 || id == lastCmd) return;
  if (strtoull(id.c_str(), nullptr, 10) <= lastCmdNum) { lastCmd = id; return; }   // 已經從手機轉送執行過
  runCommand(act, id);
}

// 展示用：假裝沒網路。之後只能靠手機轉送收到 net_on，或序列埠輸入 o
void setNetOff(bool off) {
  netOff = off;
  Serial.printf("[網路] %s\n", off ? "假裝沒網路：只暫存，等手機轉送" : "恢復網路");
  if (off) { cseReady = false; WiFi.disconnect(); }
}

// ---------- 手機轉送 ----------
// 每秒更新一次 UP：有暫存的事件就給最舊那筆，沒有就給精簡狀態；手機寫回來的 DOWN 帶著「收到第幾筆」和指令
// 被動轉送：每 10 秒（或狀態變了）把加密的小狀態放進藍牙廣播。
// 裝了 App 的手機在背景聽到，就把它和手機的位置送到平台；平台再決定要不要叫手機連過來。
// 明文 4 bytes：旗標（1 上鎖、2 Wi-Fi 連得到平台、4 假裝沒網路、8 十分鐘內有警報）、待送事件數、距離上次警報幾分鐘（255＝沒有）、保留
uint32_t beaconCtr = 0;
void beaconTick() {
  static uint32_t last = 0;
  static uint8_t prev[4] = {0xFF, 0xFF, 0xFF, 0xFF};
  uint32_t mins = lastAlarmMs ? (millis() - lastAlarmMs) / 60000 : 255;
  uint8_t plain[4] = {(uint8_t)((armed ? 1 : 0) | (online() ? 2 : 0) | (netOff ? 4 : 0) | (mins < 10 ? 8 : 0)),
                      (uint8_t)qn, (uint8_t)min<uint32_t>(mins, 255), 0};
  if (millis() - last < 10000 && memcmp(plain, prev, 4) == 0) return;
  if (millis() - last < 1000) return;                     // 狀態一直變時，最快 1 秒換一次
  last = millis(); memcpy(prev, plain, 4);
  uint8_t b[RelayCrypto::BEACON_LEN];
  if (relayBox.beacon(bootId, ++beaconCtr, plain, b)) phone.setBeacon(b, sizeof(b));
}

void relayTick() {
  static uint8_t pkt[512];
  static char plain[480];
  size_t n = 0;
  if (phone.takeInbox(pkt, n)) {
    int m = relayBox.open(pkt, n, plain, sizeof(plain));
    if (m < 0) Serial.println("[轉送] 收到的封包驗證失敗，丟掉");
    else {
      relayOkMs = millis();
      String d = String(plain);
      auto num = [&](const char *k) -> uint64_t { int i = d.indexOf(String("\"") + k + "\":"); return i < 0 ? 0 : strtoull(d.c_str() + i + strlen(k) + 3, nullptr, 10); };
      if (num("b") == bootId && qn && num("ack") == queueSeq[0]) { popQueue(); Serial.printf("[轉送] 事件已送到平台，剩 %d 筆\n", qn); }
      int c = d.indexOf("\"c\":\"");
      if (c >= 0) {
        String cmd = d.substring(c + 5, d.indexOf('"', c + 5));
        int sp = cmd.indexOf(' ');
        String act = cmd.substring(0, max(sp, 0)), id = cmd.substring(sp + 1);
        if (sp > 0 && strtoull(id.c_str(), nullptr, 10) > lastCmdNum) runCommand(act, id);
      }
    }
  }
  static uint32_t last = 0;
  if (millis() - last < 1000) return;
  last = millis();
  String body = qn ? String("{\"k\":\"e\",\"b\":") + bootId + ",\"n\":" + queueSeq[0] + ",\"e\":" + queue[0] + "}"
                   : String("{\"k\":\"s\",\"b\":") + bootId + ",\"n\":" + (++relayCtr) + ",\"s\":" + statusJson(true) + "}";
  if (body.length() + RelayCrypto::OVERHEAD > sizeof(pkt)) { Serial.printf("[轉送] 資料太長（%d bytes），略過\n", body.length()); return; }
  size_t len = relayBox.seal((const uint8_t *)body.c_str(), body.length(), pkt);
  if (len) phone.setUp(pkt, len);
}

// ---------- 遠端更新 ----------
// 指令 "ota:<SHA-256>:<大小>"：從平台電腦的 8092 埠下載，邊寫邊算雜湊，對了才換版本並重開
void doOta(const String &act) {
  int a = act.indexOf(':'), b = act.indexOf(':', a + 1);
  String want = act.substring(a + 1, b); want.toLowerCase();
  size_t size = act.substring(b + 1).toInt();
  auto fail = [&](const String &why) { otaNote = why; Serial.printf("[更新] 失敗：%s\n", why.c_str()); Update.abort(); };
  if (want.length() != 64 || size < 100000) return fail("指令格式不對");
  if (WiFi.status() != WL_CONNECTED) return fail("沒有 Wi-Fi");
  Serial.printf("[更新] 下載新韌體 %u bytes…\n", (unsigned)size);
  HTTPClient http;
  http.setTimeout(15000);
  http.begin(String("http://") + cseHost + ":" + OTA_PORT + "/fw.bin");
  http.addHeader("Authorization", "Bearer " CSE_TOKEN);
  int code = http.GET();
  if (code != 200 || (size_t)http.getSize() != size) { http.end(); return fail(String("下載失敗（HTTP ") + code + "）"); }
  if (!Update.begin(size, U_FLASH)) { http.end(); return fail("空間不夠"); }
  Sha256Stream h; h.begin();
  NetworkClient *st = http.getStreamPtr();
  static uint8_t buf[2048];
  size_t got = 0; uint32_t t0 = millis(), lastData = millis();
  digitalWrite(PIN_LED, HIGH);
  while (got < size && millis() - lastData < 15000) {
    int k = st->readBytes(buf, min(sizeof(buf), size - got));
    if (k <= 0) { delay(5); continue; }
    lastData = millis();
    h.update(buf, k);
    if (Update.write(buf, k) != (size_t)k) break;
    got += k;
  }
  digitalWrite(PIN_LED, LOW);
  http.end();
  char hex[65]; h.hex(hex);
  if (got != size) return fail("下載中斷");
  if (want != hex) return fail("檔案驗證不符");
  if (!Update.end(true)) return fail(String("寫入失敗 ") + Update.errorString());
  otaNote = String("已下載（") + (millis() - t0) / 1000 + " 秒），重新開機";
  Serial.printf("[更新] %s\n", otaNote.c_str());
  sendStatus();
  delay(500);
  ESP.restart();
}

// 新版開機後先不算數，連上平台才確認；2 分鐘還連不上就退回舊版
extern "C" bool verifyRollbackLater() { return true; }   // 要用 C 的名字，才蓋得過 core 內建的版本
void checkOtaHealth() {
  if (otaChecked) return;
  esp_ota_img_states_t st;
  bool pending = esp_ota_get_state_partition(esp_ota_get_running_partition(), &st) == ESP_OK && st == ESP_OTA_IMG_PENDING_VERIFY;
  if (!pending) { otaChecked = true; return; }
  if (cseReady) { esp_ota_mark_app_valid_cancel_rollback(); otaChecked = true; otaNote = "新版本已確認可用"; Serial.println("[更新] 新版本連上平台，確認可用"); }
  else if (millis() > 120000) { Serial.println("[更新] 新版本 2 分鐘連不上平台，退回舊版"); esp_ota_mark_app_invalid_rollback_and_reboot(); }
}

// ---------- Wi-Fi ----------
void beginWifi() {
  static int idx = -1;
  const char *ssid[] = {WIFI_SSID, WIFI_SSID2}, *pass[] = {WIFI_PASS, WIFI_PASS2};
  idx = strlen(WIFI_SSID2) ? (idx + 1) % 2 : 0;
  WiFi.disconnect();
  delay(100);
  WiFi.begin(ssid[idx], pass[idx]);
  Serial.printf("連線到 Wi-Fi 第 %d 組…\n", idx + 1);
}

void connectWifi(uint32_t waitMs) {
  if (!wifiConfigured || netOff) return;
  if (WiFi.status() != WL_CONNECTED) {
    beginWifi();
    uint32_t t = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t < waitMs) delay(100);
  }
  if (WiFi.status() == WL_CONNECTED && !cseReady) {
    Serial.printf("Wi-Fi 已連線，IP %s\n", WiFi.localIP().toString().c_str());
    cseReady = setupCse();
  }
}

void setup() {
  Serial.begin(115200);
  delay(1200);
  Serial.println("\n=== ScootGuard 節點 ===");
  // 不降頻：降到 80 MHz 時用電太小，行動電源以為沒接東西，開機約 80 秒就自動關機（2026-12-21 兩次實測）
  Serial.printf("韌體版本 %s｜CPU %lu MHz\n", FW_VERSION, (unsigned long)getCpuFrequencyMhz());
  if (!relayBox.begin(CSE_TOKEN)) Serial.println("轉送加密啟動失敗");
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_AMP_SD, OUTPUT);
  pinMode(PIN_VIB, INPUT);
  attachInterrupt(digitalPinToInterrupt(PIN_VIB), onVib, RISING);

  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.beginTransmission(0x68); Wire.write(0x6B); Wire.write(0);
  mpuOk = Wire.endTransmission() == 0;
  Wire.beginTransmission(0x68); Wire.write(0x1A); Wire.write(4); Wire.endTransmission();  // 21 Hz 低通：濾掉引擎、過車的細碎震動
  delay(100);
  mpuOk = mpuOk && readAccel(baseX, baseY, baseZ);
  nowX = baseX; nowY = baseY; nowZ = baseZ;
  Serial.printf("MPU6050：%s\n", mpuOk ? "正常（傾倒偵測開啟）" : "讀不到（先略過傾倒偵測）");

  prefs.begin("scootguard");
  armed = prefs.getBool("armed", false);      // 斷電再上電，維持原本的上鎖狀態
  autoOn = prefs.getBool("auto", true);
  sens = constrain(prefs.getInt("sens", 1), 0, 2);
  vol = constrain(prefs.getInt("vol", 2), 0, 2);
  style = constrain(prefs.getInt("style", 0), 0, 2);
  lastCmdNum = prefs.getULong64("lcmd", 0);
  bootId = prefs.getUInt("boot", 0) + 1;   // 開機編號只會變大（存起來）：平台拒收比最新還舊的開機的封包
  prefs.putUInt("boot", bootId);
  xTaskCreatePinnedToCore(motionTask, "motion", 4096, nullptr, 3, nullptr, 1);

  Serial1.setRxBufferSize(2048);  // 播語音時會卡住幾秒，緩衝區大一點才不會漏掉 NMEA
  Serial1.begin(9600, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);

  i2s.setPins(PIN_BCLK, PIN_LRC, PIN_DIN);
  bool audioOk = i2s.begin(I2S_MODE_STD, VOICE_RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO);
  Serial.printf("喇叭輸出：%s，%lu Hz\n", audioOk ? "正常" : "啟動失敗", (unsigned long)VOICE_RATE);

  wifiConfigured = strlen(WIFI_SSID) > 0;
  if (wifiConfigured) {
    WiFi.mode(WIFI_STA);
    connectWifi(8000);
    if (WiFi.status() != WL_CONNECTED) connectWifi(8000);  // 換第二組再試一次
  }
  else Serial.println("沒有設定 Wi-Fi：離線展示模式（照樣播語音）");

  phone.begin(prefs);
  Serial.printf("藍牙：%s，%s\n", phone.ok ? "正常" : "啟動失敗", phone.paired() ? "已配對手機" : "還沒配對手機");
  autoLock.reset(millis());

  if (armed) PLAY(VOICE_ARMED);
  armedAt = millis();
  Serial.printf("%s。輸入 a 切換上鎖、p 配對手機、m 看搖晃幅度、t 模擬警報、f 找車語音、s 狀態、g GPS\n", armed ? "已上鎖" : "未上鎖");
}

void loop() {
  uint32_t now = millis();
  pollGps();
  relayTick();
  beaconTick();
  checkOtaHealth();
  bool pc = HWCDC::isPlugged();                 // 供電來源：換了就重新算時間
  if (pc != onPc) { onPc = pc; usbPowerSince = now; }

  if (Serial.available()) {
    char c = Serial.read();
    if (c == 't') triggerAlarm("test", 0, 0);
    if (c == 'f') findMe();
    if (c == 'o') setNetOff(!netOff);
    if (c == 'a') setLock(!armed, "manual");
    if (c == 'v') { Serial.printf("上次重開機原因代碼 %d（1 上電、3 軟體、4 當機、9 電壓不足）｜開機 %lu 秒\n", (int)esp_reset_reason(), millis() / 1000); speakerTest(); }
    if (c == 'p') { phone.openPairing(); Serial.println("60 秒內，到手機的「設定 → 藍牙」點 ScootGuard"); }
    if (c == 'm') {
      Serial.printf("搖搖看（門檻 %.2f g）：\n", SENS_G[sens]);
      for (int i = 0; i < 20; i++) { motPeak = 0; delay(500); Serial.printf("  %.2f g%s\n", (float)motPeak, motPeak > SENS_G[sens] ? "  ← 超過門檻" : ""); }
    }
    if (c == 'h') {  // 最基本的 HTTP 測試：確認連得到 IN-CSE
      WiFiClient cl;
      uint32_t t0 = millis();
      bool ok = cl.connect(cseHost.c_str(), CSE_PORT, 3000);
      Serial.printf("TCP 連線 %s:%d → %s（%lu ms）\n", cseHost.c_str(), CSE_PORT, ok ? "成功" : "失敗", millis() - t0);
      if (ok) {
        cl.print("GET /cse-in HTTP/1.1\r\nHost: cse\r\nX-M2M-Origin: CAdmin\r\nX-M2M-RI: h1\r\nX-M2M-RVI: 3\r\nAccept: application/json\r\nAuthorization: Bearer " CSE_TOKEN "\r\nConnection: close\r\n\r\n");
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
    if (c == 's') Serial.printf("手機：%s，連線 %d，訊號 %.0f dBm｜自動上鎖 %d｜靈敏度 %d｜音量 %d｜剩餘記憶體 %lu\n", phone.paired() ? "已配對" : "未配對",
                                phone.present(), phone.rssi(), autoOn, sens, vol, (unsigned long)ESP.getFreeHeap());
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
    if (WiFi.status() != WL_CONNECTED || !cseReady) connectWifi(500);
    flushQueue();
  }

  // 手機走遠自動上鎖、靠近自動解鎖
  static uint32_t lastAuto = 0;
  phone.poll();
  if (now - lastAuto >= 200) {
    lastAuto = now;
    if (phone.paired()) {
      LockAction a = autoLock.update(now, phone.present(), phone.rssi(), now - lastMoveMs > 5000);
      if (autoOn && a == LOCK_ARM && !armed) setLock(true, "phone");
      if (autoOn && a == LOCK_DISARM && armed) setLock(false, "phone");
    }
  }

  // 每 0.5 秒記一次搖晃幅度，每 2 秒回報並讀取網頁指令
  static uint32_t lastSample = 0, lastStatus = 0;
  if (now - lastSample >= 500) {
    lastSample = now;
    if (motN < 8) motBuf[motN++] = motPeak;
    motPeak = 0;
  }
  if (now - lastStatus >= 2000) { lastStatus = now; sendStatus(); pollCommands(); now = millis(); }

  // 被移走後：每 5 秒、移動 10 公尺以上記一個點，每 10 秒上傳一次
  static uint32_t lastTrack = 0;
  track.add(now, gps.fix && gps.sats >= 4, gps.lat, gps.lon);
  if (now - lastTrack >= 10000) { lastTrack = now; sendTrack(); }

  now = millis();
  if (!armed || now - armedAt < ARM_GRACE_MS || (int32_t)(now - ignoreUntil) < 0) { shakeResult = SHAKE_NONE; return; }

  int res = shakeResult;
  if (res) {
    float secs = shakeSecs;
    shakeResult = SHAKE_NONE;
    if (res == SHAKE_LIGHT) Serial.println("搖了一下：只記錄");
    else { triggerAlarm("vibration", res == SHAKE_LONG ? 3.0f : secs, res == SHAKE_LONG ? 1 : 3); return; }
  }

  if (moveGuard.update(now, gps.fix, gps.sats, gps.lat, gps.lon)) {
    trackId = esp_random();
    track.start(now, moveGuard.lat, moveGuard.lon);
    triggerAlarm("moved", 0, 0);
    return;
  }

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
