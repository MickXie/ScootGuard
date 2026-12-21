// 手機當鑰匙（BLE）：不用裝 App。節點假裝成藍牙遙控器，配對過的手機一靠近就會自動連上，
// 連線加訊號強度就知道車主在不在。節點不會送出任何按鍵。
// 安全：只有「配對時間」內（網頁或序列埠開啟，60 秒）才收新手機；其他時間沒配對過的一律踢掉。
// 手機轉送（實驗）：事件也從藍牙通知給已配對的手機，手機上的 docs/relay.html 在車子沒網路時代轉 Telegram。
#pragma once
#include <BLE.h>
#include <Preferences.h>
#include <hid/HIDTypes.h>
#include <host/ble_gap.h>

static const uint8_t KEY_REPORT_MAP[] = {   // 只宣告一顆「音量加」：iPhone 的螢幕鍵盤不會因此消失
  USAGE_PAGE(1), 0x0C, USAGE(1), 0x01, COLLECTION(1), 0x01, REPORT_ID(1), 0x01,
  LOGICAL_MINIMUM(1), 0x00, LOGICAL_MAXIMUM(1), 0x01, REPORT_SIZE(1), 0x01, REPORT_COUNT(1), 0x01,
  USAGE(1), 0xE9, HIDINPUT(1), 0x02, REPORT_COUNT(1), 0x07, HIDINPUT(1), 0x03, END_COLLECTION(0)};

// 手機轉送用的服務；網頁 docs/relay.html 用同一組 UUID
static const BLEUUID RELAY_SVC("6e7a0001-5c6f-4f4e-9a1b-53636f6f7447");
static const BLEUUID RELAY_CHR("6e7a0002-5c6f-4f4e-9a1b-53636f6f7447");

class PhoneKey {
 public:
  static const uint32_t PAIR_MS = 60000, AUTH_MS = 15000;
  bool ok = false;

  void begin(Preferences &p) {
    prefs = &p;
    owners = p.getString("owners", "");
    ok = (bool)BLE.begin("ScootGuard");
    if (!ok) return;
    BLESecurity sec = BLE.getSecurity();
    sec.setIOCapability(BLEIOCapability::NoInputNoOutput);
    sec.setAuthenticationMode(false, false, true);     // 平常不接受新的綁定
    sec.onAuthenticationComplete([this](const BLEConnInfo &c, bool good) {
      if (good) { authId = c.getIdAddress().toString(); authBonded = c.isBonded(); authConn = c.getHandle(); authNew = true; }
    });
    server = BLE.createServer();
    // 已經有手機連著時還會繼續廣播，手機上的轉送網頁才找得到板子；這時新連進來的另外記，不蓋掉車主的連線
    server.onConnect([this](BLEServer, const BLEConnInfo &c) {
      if (linked) { other = c.getHandle(); otherMs = millis(); hasOther = true; otherOk = false; }
      else { conn = c.getHandle(); connMs = millis(); trusted = false; linked = true; needSec = true; }
      needAdv = true;
    });
    server.onDisconnect([this](BLEServer, const BLEConnInfo &c, uint8_t) {
      if (hasOther && c.getHandle() == other) hasOther = false;
      else if (c.getHandle() == conn) { linked = false; trusted = false; }
      needAdv = true;
    });
    static BLEHIDDevice hid(server);
    hid.manufacturer("ScootGuard");
    hid.pnp(0x02, 0x303A, 0x0001, 0x0100);
    hid.hidInfo(0x00, 0x02);
    hid.reportMap(KEY_REPORT_MAP, sizeof(KEY_REPORT_MAP));
    hid.setBatteryLevel(100);
    hid.inputReport(1);
    BLEService rs = server.createService(RELAY_SVC);
    relayChr = rs.createCharacteristic(RELAY_CHR, BLEProperty::Read | BLEProperty::Notify, BLEPermission::ReadEncrypted);
    relayChr.setValue(String("{}"));
    server.start();
    BLEAdvertising adv = BLE.getAdvertising();
    adv.setAppearance(0x0180);                         // 遙控器
    adv.addServiceUUID(BLEUUID((uint16_t)0x1812));
    adv.setScanResponse(true);
    adv.start();
  }

  void openPairing() { if (!ok) return; pairUntil = millis() + PAIR_MS; pairing = true; BLE.getSecurity().setAuthenticationMode(true, false, true); }
  void forgetAll() {
    if (!ok) return;
    owners = ""; prefs->remove("owners");
    if (linked) server.disconnect(conn);
    BLE.getSecurity().deleteAllBonds();
  }
  bool paired() const { return owners.length() > 0; }
  bool isPairing() const { return pairing; }
  bool present() const { return trusted && linked; }

  // 把事件交給已配對的手機：值放完整 JSON，通知只是「有新事件」，手機收到後再讀整筆（不受 MTU 限制）
  void relay(const String &json) {
    if (!ok) return;
    relayChr.setValue(json);
    if (present()) relayChr.notify(conn);
    if (hasOther && otherOk) relayChr.notify(other);
  }
  float rssi() const { return level; }

  // 主迴圈呼叫：會等待的工作都放這裡，不在藍牙回呼裡做
  void poll() {
    if (!ok) return;
    uint32_t now = millis();
    if (pairing && (int32_t)(now - pairUntil) >= 0) closePairing();
    if (needSec && linked && now - connMs > 300) { needSec = false; BLE.getSecurity().startSecurity(conn); }
    if (authNew) {
      authNew = false;
      String id = authId;
      if (hasOther && authConn == other) { if (owners.indexOf(id) >= 0 && authBonded) otherOk = true; else server.disconnect(authConn); }
      else if (owners.indexOf(id) >= 0 && authBonded) trust();
      else if (pairing && authBonded) {
        owners += id + ";"; prefs->putString("owners", owners); trust(); closePairing();
        Serial.println("[藍牙] 手機配對完成");
      } else { Serial.println("[藍牙] 拒絕沒配對過的裝置"); server.disconnect(authConn); }
    }
    if (linked && !trusted && now - connMs > (pairing ? PAIR_MS : AUTH_MS)) { connMs = now; server.disconnect(conn); }
    if (hasOther && !otherOk && now - otherMs > AUTH_MS) { otherMs = now; server.disconnect(other); }   // 第二個連線要是配對過的手機才留著
    if (needAdv) { needAdv = false; BLE.startAdvertising(); }
    if (present() && now - lastRssi >= 200) {
      lastRssi = now;
      int8_t r = 0;
      if (ble_gap_conn_rssi(conn, &r) == 0 && r < 0) level = fresh ? r : level * 0.8f + r * 0.2f, fresh = false;
    }
  }

 private:
  void trust() { trusted = true; fresh = true; level = -127; }
  void closePairing() { pairing = false; BLE.getSecurity().setAuthenticationMode(false, false, true); }
  Preferences *prefs = nullptr;
  BLEServer server;
  BLECharacteristic relayChr;
  String owners, authId;
  volatile bool linked = false, trusted = false, needSec = false, needAdv = false, authNew = false, authBonded = false;
  volatile uint16_t conn = 0, authConn = 0, other = 0;
  volatile uint32_t connMs = 0, otherMs = 0;
  volatile bool hasOther = false, otherOk = false;
  bool pairing = false, fresh = true;
  uint32_t pairUntil = 0, lastRssi = 0;
  float level = -127;
};
