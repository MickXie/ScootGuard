// 手機當鑰匙（BLE）：不用裝 App。節點假裝成藍牙遙控器，配對過的手機一靠近就會自動連上，
// 連線加訊號強度就知道車主在不在。節點不會送出任何按鍵。
// 安全：只有「配對時間」內（網頁或序列埠開啟，60 秒）才收新手機；其他時間沒配對過的不能當鑰匙。
//
// 手機轉送：任何手機用「幫忙轉送」網頁（Android Chrome）連上來，都可以讀 UP、寫 DOWN。
// 內容用 relay_crypto.h 加密並驗證，幫忙的人看不到位置、也改不了內容，所以不用配對。
// 連上後 2.5 秒內寫過 DOWN 的連線當作「轉送」，不要求加密，也不會被當成鑰匙；其他連線照舊檢查是不是車主。
#pragma once
#include <BLE.h>
#include <Preferences.h>
#include <hid/HIDTypes.h>
#include <host/ble_gap.h>

static const uint8_t KEY_REPORT_MAP[] = {   // 只宣告一顆「音量加」：iPhone 的螢幕鍵盤不會因此消失
  USAGE_PAGE(1), 0x0C, USAGE(1), 0x01, COLLECTION(1), 0x01, REPORT_ID(1), 0x01,
  LOGICAL_MINIMUM(1), 0x00, LOGICAL_MAXIMUM(1), 0x01, REPORT_SIZE(1), 0x01, REPORT_COUNT(1), 0x01,
  USAGE(1), 0xE9, HIDINPUT(1), 0x02, REPORT_COUNT(1), 0x07, HIDINPUT(1), 0x03, END_COLLECTION(0)};

// 轉送用的服務；網頁 web/relay.html 用同一組 UUID
static const BLEUUID RELAY_SVC("6e7a0001-5c6f-4f4e-9a1b-53636f6f7447");
static const BLEUUID RELAY_UP("6e7a0002-5c6f-4f4e-9a1b-53636f6f7447");    // 板子 → 手機（讀）
static const BLEUUID RELAY_DOWN("6e7a0003-5c6f-4f4e-9a1b-53636f6f7447");  // 手機 → 板子（寫）

class PhoneKey {
 public:
  static const uint32_t PAIR_MS = 60000, AUTH_MS = 15000, HELLO_MS = 6000, HELPER_MAX_MS = 300000;
  static const int SLOTS = 3;     // NimBLE 最多同時 3 個連線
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
    server.onConnect([this](BLEServer, const BLEConnInfo &c) {
      for (auto &s : slot) if (!s.used) { s.used = true; s.handle = c.getHandle(); s.ms = millis(); s.role = ROLE_UNKNOWN; s.secAsked = false; break; }
      needAdv = true;                                  // 繼續廣播，別的手機才找得到
    });
    server.onDisconnect([this](BLEServer, const BLEConnInfo &c, uint8_t) {
      for (auto &s : slot) if (s.used && s.handle == c.getHandle()) s.used = false;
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
    up = rs.createCharacteristic(RELAY_UP, BLEProperty::Read, BLEPermission::ReadOpen);
    down = rs.createCharacteristic(RELAY_DOWN, BLEProperty::Write, BLEPermission::WriteOpen);
    up.setValue(String(""));
    down.onWrite([this](BLECharacteristic &chr, const BLEConnInfo &c) {
      // 幫忙轉送最多佔 SLOTS-1 個位置，至少留一個給車主手機（不然自動解鎖會被別人擋掉）
      for (auto &s : slot) if (s.used && s.handle == c.getHandle() && s.role == ROLE_UNKNOWN) {
        if (helpers() >= SLOTS - 1) { server.disconnect(s.handle); return; }
        s.role = ROLE_HELPER;
      }
      size_t n = 0; const uint8_t *d = chr.getValue(&n);
      if (n > 1 && n <= sizeof(inbox) && !inboxFull) { memcpy(inbox, d, n); inboxLen = n; inboxFull = true; }   // 只說 hi（1 byte）時不用處理
    });
    server.start();
    BLEAdvertising adv = BLE.getAdvertising();
    adv.setAppearance(0x0180);                         // 遙控器
    adv.addServiceUUID(BLEUUID((uint16_t)0x1812));
    adv.setScanResponse(true);
    adv.start();
  }

  // 被動轉送：把加密的小封包放進廣播（廠商資料，公司編號 0xFFFF 是測試用）。
  // 名字和「遙控器」標記移到掃描回應，手機的藍牙設定一樣看得到 ScootGuard。
  void setBeacon(const uint8_t *d, size_t n) {
    if (!ok) return;
    BLEAdvertisementData a, r;
    a.setFlags(BLEAdvFlag::GeneralDisc | BLEAdvFlag::BrEdrNotSupported);
    a.setManufacturerData(0xFFFF, d, n);
    r.setName("ScootGuard");
    r.setAppearance(0x0180);
    r.addServiceUUID(BLEUUID((uint16_t)0x1812));
    BLEAdvertising adv = BLE.getAdvertising();
    adv.setAdvertisementData(a);
    adv.setScanResponseData(r);
    if (server.getConnectedCount() < SLOTS) adv.start();   // 換內容要重新開始廣播；連滿時不廣播（原本就是這樣）
  }

  void openPairing() { if (!ok) return; pairUntil = millis() + PAIR_MS; pairing = true; BLE.getSecurity().setAuthenticationMode(true, false, true); }
  void forgetAll() {
    if (!ok) return;
    owners = ""; prefs->remove("owners");
    for (auto &s : slot) if (s.used && s.role == ROLE_OWNER) server.disconnect(s.handle);
    BLE.getSecurity().deleteAllBonds();
  }
  bool paired() const { return owners.length() > 0; }
  bool isPairing() const { return pairing; }
  bool present() const { for (auto &s : slot) if (s.used && s.role == ROLE_OWNER) return true; return false; }
  float rssi() const { return level; }
  int helpers() const { int n = 0; for (auto &s : slot) if (s.used && s.role == ROLE_HELPER) n++; return n; }

  // 轉送：板子要給手機的封包放這裡；手機寫進來的封包用 takeInbox 取走
  void setUp(const uint8_t *d, size_t n) { if (ok) up.setValue(d, n); }
  bool takeInbox(uint8_t *out, size_t &n) {
    if (!inboxFull) return false;
    memcpy(out, inbox, inboxLen); n = inboxLen; inboxFull = false; return true;
  }

  // 主迴圈呼叫：會等待的工作都放這裡，不在藍牙回呼裡做
  void poll() {
    if (!ok) return;
    uint32_t now = millis();
    if (pairing && (int32_t)(now - pairUntil) >= 0) closePairing();
    for (auto &s : slot) {
      if (!s.used) continue;
      // 沒說 hi 的連線：當作可能是車主的手機，要求加密（配對過的手機不會跳出任何畫面）
      if (s.role == ROLE_UNKNOWN && !s.secAsked && now - s.ms > HELLO_MS) { s.secAsked = true; BLE.getSecurity().startSecurity(s.handle); }
      if (s.role == ROLE_UNKNOWN && now - s.ms > (pairing ? PAIR_MS : AUTH_MS)) { s.ms = now; server.disconnect(s.handle); }
      if (s.role == ROLE_HELPER && now - s.ms > HELPER_MAX_MS) { s.ms = now; server.disconnect(s.handle); }   // 轉送最多佔 5 分鐘，讓別人也能連
    }
    if (authNew) {
      authNew = false;
      String id = authId;
      Slot *s = find(authConn);
      if (s && s->role == ROLE_UNKNOWN) {
        if (owners.indexOf(id) >= 0 && authBonded) trust(*s);
        else if (pairing && authBonded) {
          owners += id + ";"; prefs->putString("owners", owners); trust(*s); closePairing();
          Serial.println("[藍牙] 手機配對完成");
        } else { Serial.println("[藍牙] 拒絕沒配對過的裝置"); server.disconnect(authConn); }
      }
    }
    if (needAdv) { needAdv = false; if (server.getConnectedCount() < SLOTS) BLE.startAdvertising(); }
    Slot *o = owner();
    if (o && now - lastRssi >= 200) {
      lastRssi = now;
      int8_t r = 0;
      if (ble_gap_conn_rssi(o->handle, &r) == 0 && r < 0) level = fresh ? r : level * 0.8f + r * 0.2f, fresh = false;
    }
  }

 private:
  enum Role : uint8_t { ROLE_UNKNOWN, ROLE_HELPER, ROLE_OWNER };
  struct Slot { bool used = false; uint16_t handle = 0; uint32_t ms = 0; Role role = ROLE_UNKNOWN; bool secAsked = false; };
  Slot *find(uint16_t h) { for (auto &s : slot) if (s.used && s.handle == h) return &s; return nullptr; }
  Slot *owner() { for (auto &s : slot) if (s.used && s.role == ROLE_OWNER) return &s; return nullptr; }
  void trust(Slot &s) { s.role = ROLE_OWNER; fresh = true; level = -127; }
  void closePairing() { pairing = false; BLE.getSecurity().setAuthenticationMode(false, false, true); }
  Preferences *prefs = nullptr;
  BLEServer server;
  BLECharacteristic up, down;
  String owners, authId;
  Slot slot[SLOTS];                                  // 藍牙工作和主迴圈都會碰：只改單一欄位，不整個複製
  volatile bool needAdv = false, authNew = false, authBonded = false, inboxFull = false;
  volatile uint16_t authConn = 0;
  uint8_t inbox[256]; volatile size_t inboxLen = 0;
  bool pairing = false, fresh = true;
  uint32_t pairUntil = 0, lastRssi = 0;
  float level = -127;
};
