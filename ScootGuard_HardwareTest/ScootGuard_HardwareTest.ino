// ScootGuard 硬體測試程式
// 板子：ESP32-S3-N16R8（Arduino ESP32 core 3.x）
// 用途：一次確認 SW-420、MPU6050、MAX98357A＋喇叭、LED、GPS 都接對了。
// 序列埠監看視窗請設 115200 baud。輸入 b 播放測試音，輸入 l 切換 LED，輸入 d 執行接線診斷。

#include <Wire.h>
#include <ESP_I2S.h>
#include <math.h>

// ---- 腳位（和接線圖一致）----
const int PIN_VIB     = 11;  // SW-420 DO
const int PIN_SDA     = 8;   // MPU6050 SDA
const int PIN_SCL     = 9;   // MPU6050 SCL
const int PIN_MPU_INT = 10;  // MPU6050 INT（這支測試程式先不用）
const int PIN_BCLK    = 5;   // MAX98357A BCLK
const int PIN_LRC     = 4;   // MAX98357A LRC
const int PIN_DIN     = 6;   // MAX98357A DIN
const int PIN_AMP_SD  = 7;   // MAX98357A SD（HIGH = 開啟）
const int PIN_LED     = 12;  // 經 330Ω 接 LED 長腳
const int PIN_GPS_RX  = 18;  // 接 GPS 的 TX（實測 GPS 的 TX 接在 GPIO 18）
const int PIN_GPS_TX  = 17;  // 接 GPS 的 RX

const uint8_t MPU_ADDR   = 0x68;
const int     SAMPLE_RATE = 16000;
const int16_t VOLUME      = 3000;   // 約 10% 音量；3Ω 喇叭不要開太大
const float   TILT_ALARM  = 60.0;   // 傾斜超過幾度算「倒了」

I2SClass i2s;
volatile uint32_t vibCount = 0;
void IRAM_ATTR onVibration() { vibCount++; }

bool  mpuOk = false;
float baseX = 0, baseY = 0, baseZ = 1;  // 開機時的重力方向（當作直立基準）

uint32_t gpsLines = 0;
bool     gpsFix   = false;
String   gpsLine;

// ---------- 喇叭 ----------
void beep(int freq, int ms) {
  static int16_t buf[256];
  const int total = SAMPLE_RATE * ms / 1000;
  int n = 0;
  for (int s = 0; s < total; s++) {
    buf[n++] = (int16_t)(VOLUME * sinf(2.0f * PI * freq * s / SAMPLE_RATE));
    if (n == 256) { i2s.write((uint8_t *)buf, sizeof(buf)); n = 0; }
  }
  if (n) i2s.write((uint8_t *)buf, n * sizeof(int16_t));
}

// ---------- MPU6050 ----------
bool mpuWake() {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x6B);  // PWR_MGMT_1
  Wire.write(0x00);  // 解除睡眠
  return Wire.endTransmission() == 0;
}

bool readAccel(float &ax, float &ay, float &az) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x3B);  // ACCEL_XOUT_H
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(MPU_ADDR, (uint8_t)6) != 6) return false;
  int16_t x = (Wire.read() << 8) | Wire.read();
  int16_t y = (Wire.read() << 8) | Wire.read();
  int16_t z = (Wire.read() << 8) | Wire.read();
  ax = x / 16384.0f;  // ±2g 範圍
  ay = y / 16384.0f;
  az = z / 16384.0f;
  return true;
}

// 目前重力方向和開機基準之間的夾角（度）
float tiltFromBase(float ax, float ay, float az) {
  float dot = ax * baseX + ay * baseY + az * baseZ;
  float m1 = sqrtf(ax * ax + ay * ay + az * az);
  float m2 = sqrtf(baseX * baseX + baseY * baseY + baseZ * baseZ);
  if (m1 < 0.01f || m2 < 0.01f) return 0;
  float c = constrain(dot / (m1 * m2), -1.0f, 1.0f);
  return acosf(c) * 180.0f / PI;
}

void i2cScan() {
  Serial.print("I2C 掃描結果：");
  bool found = false;
  for (uint8_t a = 1; a < 127; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) {
      Serial.printf("0x%02X ", a);
      found = true;
    }
  }
  Serial.println(found ? "" : "沒找到任何裝置（檢查 SDA/SCL/VCC）");
}

// ---------- GPS ----------
void readGps() {
  while (Serial1.available()) {
    char c = Serial1.read();
    if (c == '\n') {
      if (gpsLine.startsWith("$")) {
        gpsLines++;
        // $GPRMC 或 $GNRMC 的第 3 個欄位：A = 已定位，V = 未定位
        if (gpsLine.indexOf("RMC,") > 0) {
          int c1 = gpsLine.indexOf(',');
          int c2 = gpsLine.indexOf(',', c1 + 1);
          gpsFix = (c2 > 0 && gpsLine.charAt(c2 + 1) == 'A');
        }
      }
      gpsLine = "";
    } else if (c != '\r' && gpsLine.length() < 120) {
      gpsLine += c;
    }
  }
}

// 診斷：把各訊號線暫時改成輸入，量它們的電壓高低
// 有上拉電阻或模組有通電時，閒置狀態應該是 HIGH
void diagnose() {
  Serial.println("\n--- 診斷開始 ---");
  Wire.end();
  Serial1.end();
  // 用內部下拉：沒接線 → LOW；接到有上拉電阻的模組 → HIGH
  pinMode(PIN_SDA, INPUT_PULLDOWN);
  pinMode(PIN_SCL, INPUT_PULLDOWN);
  pinMode(PIN_MPU_INT, INPUT_PULLDOWN);
  pinMode(PIN_GPS_RX, INPUT_PULLDOWN);
  pinMode(PIN_GPS_TX, INPUT_PULLDOWN);
  delay(20);
  Serial.printf("SDA (GPIO %d) = %s（接好且 MPU 有電 → HIGH；沒接 → LOW）\n", PIN_SDA, digitalRead(PIN_SDA) ? "HIGH" : "LOW");
  Serial.printf("SCL (GPIO %d) = %s（接好且 MPU 有電 → HIGH；沒接 → LOW）\n", PIN_SCL, digitalRead(PIN_SCL) ? "HIGH" : "LOW");
  Serial.printf("INT (GPIO %d) = %s\n", PIN_MPU_INT, digitalRead(PIN_MPU_INT) ? "HIGH" : "LOW");
  int h17 = 0, h18 = 0, low17 = 0, low18 = 0;
  for (int i = 0; i < 4000; i++) {
    int a = digitalRead(PIN_GPS_RX), b = digitalRead(PIN_GPS_TX);
    h17 += a; h18 += b; if (!a) low17++; if (!b) low18++;
    delayMicroseconds(500);
  }
  Serial.printf("GPIO %d：2 秒內 HIGH %d%%（GPS TX 接這裡、有資料 → 約 90~99%%；沒接 → 0%%）\n", PIN_GPS_RX, h17 * 100 / 4000);
  Serial.printf("GPIO %d：2 秒內 HIGH %d%%（如果這支才有 90~99%%，代表 GPS TX/RX 接反）\n", PIN_GPS_TX, h18 * 100 / 4000);
  Serial.printf("SW-420 DO (GPIO %d) = %s（靜止時應為 LOW）\n", PIN_VIB, digitalRead(PIN_VIB) ? "HIGH" : "LOW");
  Wire.begin(PIN_SCL, PIN_SDA);
  Serial.print("[SDA/SCL 對調測試] ");
  i2cScan();
  Wire.end();
  Wire.begin(PIN_SDA, PIN_SCL);
  Serial.print("[正常接法] ");
  i2cScan();
  mpuOk = mpuWake();
  if (mpuOk) readAccel(baseX, baseY, baseZ);
  Serial.printf("MPU6050：%s\n", mpuOk ? "正常" : "讀不到");
  Serial1.begin(9600, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);
  Serial.println("--- 診斷結束 ---\n");
}

// 自動找腳位：掃描所有安全 GPIO，找出 MPU6050 和 GPS 實際接在哪裡
// 只把腳位設成輸入，不會輸出電壓，所以不怕接錯
const int CAND[] = {1, 2, 3, 8, 9, 10, 13, 14, 15, 16, 17, 18, 21, 38, 39, 40, 41, 42, 47};
const int NCAND = sizeof(CAND) / sizeof(CAND[0]);

void findPins() {
  Serial.println("\n--- 自動找腳位 ---");
  Wire.end();
  Serial1.end();
  int highs[NCAND], edges[NCAND], last[NCAND];
  for (int i = 0; i < NCAND; i++) { pinMode(CAND[i], INPUT_PULLDOWN); highs[i] = 0; edges[i] = 0; }
  delay(10);
  for (int i = 0; i < NCAND; i++) last[i] = digitalRead(CAND[i]);
  const int SAMPLES = 20000;
  for (int s = 0; s < SAMPLES; s++) {
    for (int i = 0; i < NCAND; i++) {
      int v = digitalRead(CAND[i]);
      highs[i] += v;
      if (v != last[i]) { edges[i]++; last[i] = v; }
    }
    delayMicroseconds(40);
  }
  Serial.println("有電壓的腳位（其他腳位都是 0%）：");
  bool any = false;
  for (int i = 0; i < NCAND; i++) {
    if (highs[i] == 0) continue;
    any = true;
    int pct = (int)((long)highs[i] * 100 / SAMPLES);
    const char *hint = "";
    if (edges[i] > 50 && pct > 70) hint = " ← 像 GPS 的 TX（有資料在跳）";
    else if (edges[i] == 0 && pct > 95) hint = " ← 穩定 HIGH（可能是 MPU6050 的 SDA/SCL 或 SW-420）";
    Serial.printf("  GPIO %2d：HIGH %3d%%，變化 %d 次%s\n", CAND[i], pct, edges[i], hint);
  }
  if (!any) Serial.println("  全部都是 0%：MPU6050 和 GPS 可能都沒有電");

  Serial.println("嘗試所有穩定 HIGH 的腳位組合找 MPU6050（0x68）：");
  bool found = false;
  for (int a = 0; a < NCAND; a++) {
    if (highs[a] * 100L / SAMPLES < 95) continue;
    for (int b = 0; b < NCAND; b++) {
      if (a == b || highs[b] * 100L / SAMPLES < 95) continue;
      Wire.begin(CAND[a], CAND[b], 100000);
      Wire.beginTransmission(MPU_ADDR);
      if (Wire.endTransmission() == 0) {
        Serial.printf("  找到了！SDA 接在 GPIO %d，SCL 接在 GPIO %d\n", CAND[a], CAND[b]);
        found = true;
      }
      Wire.end();
    }
  }
  if (!found) Serial.println("  沒找到 MPU6050");
  Wire.begin(PIN_SDA, PIN_SCL);
  Serial1.begin(9600, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);
  Serial.println("--- 結束 ---\n");
}

// 專門找 GPS：監聽更多腳位 5 秒（含板子上印 RX/TX 的 GPIO 44/43），
// 找到有資料在跳的腳位就用它讀 GPS 原始資料
const int GPS_CAND[] = {0, 1, 2, 3, 8, 9, 10, 13, 14, 15, 16, 17, 18, 21, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47};
const int NGPS = sizeof(GPS_CAND) / sizeof(GPS_CAND[0]);

void findGps() {
  Serial.println("\n--- 找 GPS（監聽 5 秒）---");
  Serial1.end();
  Wire.end();
  int edges[NGPS], last[NGPS];
  for (int i = 0; i < NGPS; i++) { pinMode(GPS_CAND[i], INPUT_PULLDOWN); edges[i] = 0; }
  delay(10);
  for (int i = 0; i < NGPS; i++) last[i] = digitalRead(GPS_CAND[i]);
  uint32_t end = millis() + 5000;
  while (millis() < end) {
    for (int i = 0; i < NGPS; i++) {
      int v = digitalRead(GPS_CAND[i]);
      if (v != last[i]) { edges[i]++; last[i] = v; }
    }
    delayMicroseconds(20);
  }
  int best = -1, bestEdges = 0;
  for (int i = 0; i < NGPS; i++) {
    if (edges[i] > 0) Serial.printf("  GPIO %2d：變化 %d 次（最後狀態 %s）\n", GPS_CAND[i], edges[i], last[i] ? "HIGH" : "LOW");
    if (edges[i] > bestEdges) { bestEdges = edges[i]; best = GPS_CAND[i]; }
  }
  if (best < 0 || bestEdges < 20) {
    Serial.println("  所有腳位都沒有資料在跳：GPS 沒在送資料（沒電、TX 沒接到，或排針沒焊好）");
  } else {
    Serial.printf("  GPS 的 TX 很可能接在 GPIO %d，用 9600 baud 讀 3 秒原始資料：\n", best);
    Serial1.begin(9600, SERIAL_8N1, best, -1);
    uint32_t t = millis() + 3000;
    while (millis() < t) { while (Serial1.available()) Serial.write(Serial1.read()); }
    Serial1.end();
    Serial.println();
  }
  Wire.begin(PIN_SDA, PIN_SCL);
  Serial1.begin(9600, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);
  Serial.println("--- 結束 ---\n");
}

// 主動詢問 GPS（u-blox UBX 指令）：就算 NMEA 輸出被關掉，只要有電、RX 有接，它也會回答
void sendUbx(uint8_t cls, uint8_t id, const uint8_t *payload, uint16_t len) {
  uint8_t ckA = 0, ckB = 0;
  uint8_t head[4] = {cls, id, (uint8_t)(len & 0xFF), (uint8_t)(len >> 8)};
  Serial1.write(0xB5); Serial1.write(0x62);
  for (int i = 0; i < 4; i++) { Serial1.write(head[i]); ckA += head[i]; ckB += ckA; }
  for (int i = 0; i < len; i++) { Serial1.write(payload[i]); ckA += payload[i]; ckB += ckA; }
  Serial1.write(ckA); Serial1.write(ckB);
  Serial1.flush();
}

void probeGps() {
  Serial.println("\n--- 主動詢問 GPS ---");
  const long bauds[] = {9600, 4800, 19200, 38400, 57600, 115200};
  long okBaud = 0;
  for (long b : bauds) {
    Serial1.end();
    Serial1.begin(b, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);
    delay(50);
    while (Serial1.available()) Serial1.read();
    sendUbx(0x0A, 0x04, nullptr, 0);  // UBX-MON-VER：詢問版本
    uint32_t t = millis() + 1200;
    int n = 0, hdr = 0; uint8_t prev = 0;
    while (millis() < t) {
      while (Serial1.available()) {
        uint8_t c = Serial1.read(); n++;
        if (prev == 0xB5 && c == 0x62) hdr++;
        prev = c;
      }
    }
    Serial.printf("  %6ld baud：收到 %d bytes，UBX 回應 %d 個\n", b, n, hdr);
    if (hdr > 0 && okBaud == 0) okBaud = b;
  }
  if (okBaud == 0) {
    Serial.println("  所有鮑率都沒有回應：GPS 沒有電，或 TX/RX 兩條線都沒接通（排針焊點最可疑）");
  } else {
    Serial.printf("  GPS 有回應（%ld baud）！送出「恢復出廠設定」並改回 9600\n", okBaud);
    Serial1.end();
    Serial1.begin(okBaud, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);
    const uint8_t reset[13] = {0xFF, 0xFF, 0x00, 0x00, 0, 0, 0, 0, 0xFF, 0xFF, 0x00, 0x00, 0x07};
    sendUbx(0x06, 0x09, reset, 13);  // UBX-CFG-CFG：清除並載入預設值
    delay(1500);
    Serial1.end();
    Serial1.begin(9600, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);
    Serial.println("  9600 baud 讀 3 秒：");
    uint32_t t = millis() + 3000;
    while (millis() < t) { while (Serial1.available()) Serial.write(Serial1.read()); }
    Serial.println();
  }
  Serial1.end();
  Serial1.begin(9600, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);
  Serial.println("--- 結束 ---\n");
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println("\n=== ScootGuard 硬體測試 ===");

  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_AMP_SD, OUTPUT);
  digitalWrite(PIN_AMP_SD, HIGH);  // 開啟擴大機

  pinMode(PIN_VIB, INPUT);
  attachInterrupt(digitalPinToInterrupt(PIN_VIB), onVibration, RISING);

  Wire.begin(PIN_SDA, PIN_SCL);
  i2cScan();
  mpuOk = mpuWake();
  delay(100);
  if (mpuOk && readAccel(baseX, baseY, baseZ)) {
    Serial.println("MPU6050：正常（目前姿勢當作直立基準）");
  } else {
    mpuOk = false;
    Serial.println("MPU6050：讀不到，請檢查接線");
  }

  i2s.setPins(PIN_BCLK, PIN_LRC, PIN_DIN);
  if (i2s.begin(I2S_MODE_STD, SAMPLE_RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO)) {
    Serial.println("擴大機：I2S 啟動，播放開機提示音");
    beep(660, 150);
    beep(880, 150);
  } else {
    Serial.println("擴大機：I2S 啟動失敗");
  }

  Serial1.begin(9600, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);
  Serial.println("GPS：等待資料中（室內可能定位不到，但應該收得到句子）");

  // LED 閃兩下
  for (int i = 0; i < 2; i++) {
    digitalWrite(PIN_LED, HIGH); delay(200);
    digitalWrite(PIN_LED, LOW);  delay(200);
  }
  Serial.println("開始監測；敲桌子或傾斜板子試試看。");
}

void loop() {
  readGps();

  if (Serial.available()) {
    char c = Serial.read();
    if (c == 'b') beep(880, 300);
    if (c == 'l') digitalWrite(PIN_LED, !digitalRead(PIN_LED));
    if (c == 'd') diagnose();
    if (c == 'f') findPins();
    if (c == 'g') findGps();
    if (c == 'u') probeGps();
  }

  static uint32_t last = 0, lastVib = 0;
  if (millis() - last < 500) return;
  last = millis();

  uint32_t v = vibCount;
  bool shaking = (v != lastVib);
  lastVib = v;

  float tilt = -1;
  if (mpuOk) {
    float ax, ay, az;
    if (readAccel(ax, ay, az)) tilt = tiltFromBase(ax, ay, az);
  }

  Serial.printf("震動：%s（累計 %lu）｜傾斜：", shaking ? "有" : "無", (unsigned long)v);
  if (tilt >= 0) Serial.printf("%.0f 度", tilt); else Serial.print("讀不到");
  Serial.printf("｜GPS：收到 %lu 句，定位：%s\n", (unsigned long)gpsLines, gpsFix ? "有" : "還沒");

  if (shaking) {
    digitalWrite(PIN_LED, HIGH);
    beep(880, 200);
  } else {
    digitalWrite(PIN_LED, LOW);
  }
  if (tilt > TILT_ALARM) {
    Serial.println("  → 傾斜超過門檻，判定為倒車");
    beep(440, 300);
  }
}
