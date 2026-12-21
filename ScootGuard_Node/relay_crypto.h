// 手機轉送的加密：AES-128-GCM。金鑰 = SHA-256("ScootGuard relay v1|" + 平台權杖) 的前 16 bytes。
// 封包 = 版本 0x01 + 隨機數 12 bytes + 密文 + 驗證碼 16 bytes。
// 幫忙轉送的手機看不到內容（含位置），改了一個 bit 驗證就不會過。平台那邊是 platform/relay.py，格式要一樣。
// ESP32 core 4.x 的 mbedtls 4 只開放 PSA 介面，所以用 psa_*。
#pragma once
#include <psa/crypto.h>
#include <esp_random.h>
#include <string.h>

class RelayCrypto {
 public:
  static const size_t OVERHEAD = 1 + 12 + 16;
  bool begin(const char *token) {
    if (psa_crypto_init() != PSA_SUCCESS) return false;
    String s = String("ScootGuard relay v1|") + token;
    uint8_t h[32]; size_t hl = 0;
    if (psa_hash_compute(PSA_ALG_SHA_256, (const uint8_t *)s.c_str(), s.length(), h, sizeof(h), &hl) != PSA_SUCCESS) return false;
    psa_key_attributes_t a = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_usage_flags(&a, PSA_KEY_USAGE_ENCRYPT | PSA_KEY_USAGE_DECRYPT);
    psa_set_key_algorithm(&a, PSA_ALG_AEAD_WITH_AT_LEAST_THIS_LENGTH_TAG(PSA_ALG_GCM, 8));   // 轉送用 16 bytes 驗證碼，廣播用 8 bytes
    psa_set_key_type(&a, PSA_KEY_TYPE_AES);
    psa_set_key_bits(&a, 128);
    ready = psa_import_key(&a, h, 16, &key) == PSA_SUCCESS;
    return ready;
  }
  // 加密 plain → out（out 要有 n + OVERHEAD 的空間），回傳封包長度，失敗回傳 0
  size_t seal(const uint8_t *plain, size_t n, uint8_t *out) {
    if (!ready) return 0;
    out[0] = 1;
    esp_fill_random(out + 1, 12);
    size_t len = 0;
    if (psa_aead_encrypt(key, PSA_ALG_GCM, out + 1, 12, AAD, sizeof(AAD), plain, n, out + 13, n + 16, &len) != PSA_SUCCESS) return 0;
    return 13 + len;
  }
  // 藍牙廣播用的小封包（21 bytes，塞得進一般廣播的 31 bytes）：
  //   0x02 | 開機編號 4 | 計數 4（都是 little-endian）| 密文 4 | 驗證碼 8
  // 隨機數不放進封包，由「SGB\0＋開機編號＋計數」組成：開機編號只增不減、計數每次加一，所以不會重複。
  static const size_t BEACON_LEN = 21;
  bool beacon(uint32_t boot, uint32_t ctr, const uint8_t plain[4], uint8_t out[BEACON_LEN]) {
    if (!ready) return false;
    out[0] = 2;
    memcpy(out + 1, &boot, 4); memcpy(out + 5, &ctr, 4);   // ESP32 是 little-endian
    uint8_t nonce[12] = {'S', 'G', 'B', 0};
    memcpy(nonce + 4, out + 1, 8);
    size_t len = 0;
    return psa_aead_encrypt(key, PSA_ALG_AEAD_WITH_SHORTENED_TAG(PSA_ALG_GCM, 8), nonce, 12, BAAD, sizeof(BAAD),
                            plain, 4, out + 9, 12, &len) == PSA_SUCCESS && len == 12;
  }

  // 驗證並解密，失敗回傳 -1；成功時 out 最後補 0，可以當字串用
  int open(const uint8_t *pkt, size_t n, char *out, size_t cap) {
    if (!ready || n < OVERHEAD + 1 || pkt[0] != 1 || n - OVERHEAD >= cap) return -1;
    size_t len = 0;
    if (psa_aead_decrypt(key, PSA_ALG_GCM, pkt + 1, 12, AAD, sizeof(AAD), pkt + 13, n - 13, (uint8_t *)out, cap - 1, &len) != PSA_SUCCESS) return -1;
    out[len] = 0;
    return (int)len;
  }

 private:
  static constexpr uint8_t AAD[3] = {'S', 'G', '1'};
  static constexpr uint8_t BAAD[3] = {'S', 'G', 'B'};
  mbedtls_svc_key_id_t key = 0;
  bool ready = false;
};

// 遠端更新用：一邊下載一邊算 SHA-256
struct Sha256Stream {
  psa_hash_operation_t op = PSA_HASH_OPERATION_INIT;
  bool begin() { psa_crypto_init(); return psa_hash_setup(&op, PSA_ALG_SHA_256) == PSA_SUCCESS; }
  void update(const uint8_t *d, size_t n) { psa_hash_update(&op, d, n); }
  void hex(char out[65]) {
    uint8_t dig[32]; size_t l = 0;
    if (psa_hash_finish(&op, dig, sizeof(dig), &l) != PSA_SUCCESS) { out[0] = 0; return; }
    for (int i = 0; i < 32; i++) sprintf(out + i * 2, "%02x", dig[i]);
  }
  void abort() { psa_hash_abort(&op); }
};
