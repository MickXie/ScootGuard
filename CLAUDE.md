# ScootGuard

機車防盜與找車的期末專題。**先讀 `HANDOFF.md`**：目前進度、展示前還沒做的事、未解決的問題、換電腦怎麼重建都在那裡。什麼連什麼、怎麼實現的在 `ARCHITECTURE.md`。接線和 oneM2M 資料格式在 `README.md`。

## 規則
- 回答和介面都用繁體中文，句子簡單。
- 這是公開 repo。`ScootGuard_Node/secrets.h` 和 `platform/secrets.env` 不能 commit；commit 前檢查 diff 有沒有密碼或 token。
- 不編造數字或測試結果。沒有實測的要寫「未實測」，示意圖要標「示意」。
- 警報服務（9090）和網頁（8088）只綁 127.0.0.1，不要改成對外開放。手機只能經過 8091（Cloudflare 通道）：轉送不用登入，儀表板要登入碼。
- `platform/ota/`（韌體檔含 Wi-Fi 密碼和權杖）、`.relay_url`、`.phone_sessions.json`、`.relay_marks.json`、`.login_code`、`.cloudflared.pid`、`ScootGuard_Node/fw_version.h`、`android/local.properties`、`android/**/build/` 不能 commit。
- 設定了 Wi-Fi 但斷線時，節點只暫存事件、不發聲（使用者的決定）。不要寫「沒網路也會響」。
- 示範資料（`tools/demo_data.py`）一定要帶 `demo` 標記，網頁和 AI 都要看得出是示範；不能做成看不出來的假紀錄，也不能把別的位置冒充成車上 GPS。GPS 沒定位時用附近手機的位置要寫明來源。

## 程式
- `ScootGuard_Node/logic.h`：上鎖、搖晃、移走的判斷，不依賴 Arduino。改了就跑 `c++ -std=c++17 tests/logic_test.cpp -o /tmp/t && /tmp/t`。
- `ScootGuard_Node/phone_key.h`：手機當鑰匙（BLE）。`voice_clips.h` 是產生出來的，改 `voice_src/lines.tsv` 後執行 `platform/.venv/bin/python voice_src/build_voice.py`。換成別的聲音或錄音用 `--from <資料夾>`。
- `ScootGuard_Node/voice_styles.h` 也是產生的（AI 寫的台詞）：改 `voice_src/styles.tsv` 後跑 `neural_tts.py` 和 `build_styles.py`。AI 寫的句子要有人看過才能用。
- 警報不能依賴 AI：改 `alert_service.py` 後跑 `platform/.venv/bin/python tests/platform_test.py`。
- 權杖檔 `platform/.cse_token*`、`ScootGuard_Node/cse_token.h` 不能 commit。
- 執行期資料（`events.jsonl`、`alerts.json`、`reviews.json`、`uptime.json`、`tracks.json`、`sightings.json`、`tuned.json`、`.demo_backup/`）有上 GitHub：使用者 2026-12-22 決定開源，含住處附近的位置也同意公開。commit 前仍要掃有沒有夾帶登入碼、通道網址、權杖、Telegram chat id。`platform/data/`（ACME 資料庫）不上傳。
- I2C 只有 `motionTask` 會讀 MPU6050；其他地方用 `nowX/nowY/nowZ`，不要直接讀。
- 節點的狀態欄位改了，要一起改 `platform/web_server.py` 和 `web/src/dashboard/api.ts`。
- 網頁顏色只寫在 `web/src/shared/theme.css`；首頁和儀表板的 CSS 不能同時載入；動畫要尊重 `prefers-reduced-motion`。
- 轉送封包格式改了，要一起改 `phone_key.h`／`.ino` 的 `relayTick`、`platform/relay.py`、`web/src/relay/main.ts`、`android/…/RelayService.java`，並跑 `platform/.venv/bin/python tests/relay_test.py`。廣播格式（`relay_crypto.h` 的 `beacon()`）要和 `relay.py` 的 `open_beacon()`、App 的掃描篩選一起改。
- 改網頁後執行 `cd web && npm run build`，重新整理就會看到。改 `platform/*.py` 要重開 `start.sh`。
