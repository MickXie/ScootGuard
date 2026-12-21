# ScootGuard 交接（2026-12-21 深夜更新）

期末展示：**2026-12-22**。評分：主題相關 30、創意與實用 30、完成度與展示 40；要拿最高級距，需要用到課程以外的工具（本專題用 LLM）。

## 給下一位的 Claude：先做這些

1. 讀完這份、[ARCHITECTURE.md](ARCHITECTURE.md)（什麼連什麼、怎麼做到的）、`README.md`（接線、資料欄位）、`CLAUDE.md`（規則）。
2. 用繁體中文回答，說明要簡單、直接，沒做到的要說沒做到。
3. 問使用者：板子在不在手上、接電腦還是行動電源、用哪個 Wi-Fi。
4. 照「換電腦要重建的東西」裝好，再照「展示前還沒做」由上往下做。需要人聽、人按、人搖的步驟，一次只請他做一件。

## 現在的狀態（2026-12-21 深夜）

板子上是最新韌體（`12/21 23:15:39`，會廣播加密狀態），`main` 和 GitHub 一致。系統分成這幾塊，細節都在 [ARCHITECTURE.md](ARCHITECTURE.md)：

| 部分 | 怎麼連 | 實測 |
|---|---|---|
| 節點 ⇄ oneM2M CSE | Wi-Fi，HTTP＋權杖，每 2 秒回報、讀指令 | ✓ 指令 1.5–2.1 秒到車子 |
| 警報 → AI → Telegram | CSE 訂閱通知 → DeepSeek（4 秒沒回就用範本）→ Telegram | ✓ 5.7–6.4 秒到手機 |
| 電腦儀表板 | `http://127.0.0.1:8088/app`，只給本機 | ✓ |
| 手機儀表板 | Cloudflare 臨時通道 `/app`，8 位數登入碼 | ✓ 外部網址實測，指令有到車子 |
| 手機鑰匙 | 藍牙配對，看訊號強度自動上鎖／解鎖 | ✓ Android；iPhone 未實測 |
| 手機轉送（網頁） | 車子沒網路時，別人的手機開網頁、按一下，用藍牙轉送加密封包 | ✓ 用 Mac 藍牙實測；Android 網頁未實測 |
| 連線判斷 | Wi-Fi、手機轉送、2 分鐘內有 App 聽到廣播，任一條有就算在線；全斷才算離線 | ✓ 用假資料驗證 5 種情況；實機未測 |
| **被動轉送（App）** | 像 AirTag：車子在藍牙廣播放加密狀態，裝了 App 的 Android 手機在背景聽到就回報位置；車子沒網路時自動連上去轉送 | ✓ 背景看到車子並回報位置（誤差約 55 公尺）；✓ 斷網後自動連上把狀態帶回；✓ 指令方向（恢復網路）約 11 秒帶回車子 |
| 遠端更新 | `./flash.sh --ota`，車子用 Wi-Fi 下載，壞了自動退回 | ✓ 3 次成功，約 40 秒 |
| 供電 | 顯示接電腦（不限）或行動電源＋已用時間 | ✓；電量讀不到 |

### 怎麼操作

| 要做什麼 | 怎麼做 |
|---|---|
| 啟動全部 | `./platform/start.sh`（終端機不要關；關了全部停止） |
| 電腦看儀表板 | <http://127.0.0.1:8088/app> |
| 手機看儀表板 | 電腦儀表板「系統」頁 →「用手機開儀表板」，QR code 一次顯示一個，用上面的按鈕切換：「1. 安裝 App」→「2. 用 App 開」；不裝 App 用「只用瀏覽器」 |
| 網址和登入碼 | **平台重開不會換**（通道另外常駐、登入碼存在 `platform/.login_code`）。電腦重開機或通道掛掉才會換，換了手機要重掃「2. 用 App 開」。要強制換：`./platform/start.sh --new-url`；換登入碼：刪掉 `platform/.login_code` 再重開 |
| 改了 App | `cd android && JAVA_HOME="/Applications/Android Studio.app/Contents/jbr/Contents/Home" ./gradlew assembleDebug`；手機掃「1. 安裝 App」重裝，或接 USB：`~/Library/Android/sdk/platform-tools/adb install -r android/app/build/outputs/apk/debug/app-debug.apk` |
| 改了韌體 | 板子接 USB：`./flash.sh`；不接線：`./flash.sh --ota`（車子要在線） |
| 展示「沒網路靠手機轉送」 | 「系統」頁按「讓車子假裝沒網路」→ 裝了 App 的手機放在車子旁邊（不用打開）→ 按「恢復網路」，約 10–20 秒指令經藍牙帶回車子。沒裝 App 的手機改開「通道網址/relay」按一下 |
| 用 Mac 假裝幫忙的手機 | 在 Claude app 的終端機分頁或「終端機」App（才有藍牙權限）跑 `python tools/ble_helper.py <通道網址> <秒數>`（要先 `pip install bleak requests`） |

## 展示前還沒做（照順序）

- [x] **0. 被動轉送的指令方向**：2026-12-22 實測成功。按「假裝沒網路」後 App 自動接手（儀表板從 Wi-Fi 變成「手機藍牙轉送」，沒有變離線）；按「恢復網路」約 11 秒指令經 App 帶到車子，1 分鐘內車子回到 Wi-Fi，沒有重開機。手機是開著螢幕還是鎖著沒記錄，所以 0-1 還要做。
- [ ] **0-1. 螢幕關著也會轉送**：手機鎖螢幕放口袋，重做一次第 0 項。三星的省電可能把 App 停掉：設定 → 電池 → 背景使用限制，把 ScootGuard 設成「不受限制」。
- [ ] **0-2. 真的斷 Wi-Fi**：把 Wi-Fi 分享器關掉（不是按「假裝沒網路」），確認 App 會接手、開回來後車子自己回到 Wi-Fi。目前只用 `net_off` 測過。
- [ ] **1. 固定接線**：杜邦線用膠帶或熱熔膠固定。完成：上鎖後用力搖 10 次，語音還在，網頁沒有斷線。
- [ ] **2. 照 [DEMO.md](DEMO.md) 走兩遍並錄影**，當作現場失敗時的備案。
- [ ] **3. 展示場地用手機熱點**：2026-12-22 `secrets.h` 改成第一組家裡 Wi-Fi、第二組使用者的手機熱點（取代教室 Wi-Fi），已用 `./flash.sh --ota` 送進車子（韌體 `12/22 00:10:34`）。**車子自動改連熱點還沒實測**。測法：手機開熱點（iPhone 開「最大化相容性」才是 2.4 GHz）、電腦也連熱點，讓車子連不到家裡 Wi-Fi，1–2 分鐘內儀表板要顯示「在線（Wi-Fi）」。電腦和車子之間不經過 4G，4G 差只影響 AI 文字（4 秒改用範本）、Telegram、手機儀表板。熱點密碼曾出現在對話裡，展示後建議換掉並重送。
- [ ] **4. 簡報更新**：<https://claude.ai/artifact/KtU51BQiybgFfXNFNc1ubn>。第 8 頁「實測結果」加上遠端更新、手機儀表板、藍牙轉送；第 10 頁「限制」照本文件的「未解決」改。
- [ ] **5. 供電**：展示時建議插筆電 USB。用行動電源的話，有些行動電源電流太小會自己關機（燈熄了按一下就好）。
- [ ] **6. Android 轉送網頁**（選做）：用 Android Chrome 開「通道網址/relay」實際轉送一次。
- [ ] **7. Telegram 按鈕**（選做）：用真的手機按一次「找車」。
- [ ] **8. 戶外 GPS**（選做）：在戶外空曠處等幾分鐘，才能驗證停車位置、移走警報、移動軌跡。

## 已經完成的紀錄（2026-12-21）

- 跑起來、喇叭換成 MeloTTS 並確認清楚、LLM（DeepSeek）、Telegram 推播、平台身分驗證、AI 故障時改用範本、AI 寫的三種警告語音、手機鑰匙（Android）、簡報 11 頁。
- 拿掉播聖誕歌功能。問 AI 時，事件先整理成中文並附上車主標的誤報，溫度 0.3，回答不再前後矛盾。
- 新功能（分支 `power-ota-relay`，已合併到 `main`）：供電顯示、遠端更新、手機轉送、手機儀表板，以及安全修正（防重放、登入依來源鎖定、藍牙留位置給車主）。
- CPU 降頻試過，會讓行動電源自動關機，已拿掉。
- 被動轉送（分支 `passive-relay`，已合併到 `main`）：車子藍牙廣播加密狀態、平台 `/api/beacon`、Android App（`android/`，打開就是儀表板、背景轉送）、APK 掃 QR code 安裝、網址和登入碼平台重開不換、QR code 一次一個。

### 喇叭

現況：**已解決**。沒聲音是接線鬆脫，重插後恢復；電子聲是原本的美佳語音品質低，換成 MeloTTS 後使用者確認清楚。以下留著，之後再出問題時用。

1. **先分辨是電路還是語音**：聽兩句話中間安靜的時候。
   - 有滋滋聲：電路雜音。拔掉 USB，在擴大機 VIN 和 GND 之間並聯 10 µF 以上電解電容（長腳接 VIN，不能反接）和 0.1 µF 陶瓷電容，盡量靠近擴大機。
   - 很安靜：語音的問題，換語音（下一步）。
2. **想換別組**：`voice_src/candidates/` 有三組已產生的自然語音（`kokoro_female`、`kokoro_male`、`melo`）。先在電腦上聽 `warn1.wav` 挑一組，再執行：
   ```bash
   platform/.venv/bin/python voice_src/build_voice.py --from voice_src/candidates/kokoro_female
   ./flash.sh && ./test.sh f
   ```
   口音可能偏中國大陸。要換回原本的美佳：不加 `--from` 再跑一次（只有 macOS 可以）。
3. **自己錄音最自然**：把 `voice_src/lines.tsv` 的 6 句各錄成一個 16-bit WAV，檔名用第一欄（`armed.wav`…），放在同一個資料夾，用 `--from` 指定。手機的 m4a 可以轉：`afconvert -f WAVE -d LEI16 in.m4a warn1.wav`。注意這個 repo 是公開的。
4. **加外殼**：喇叭貼緊紙杯或小盒子的開口，邊緣封起來。裸露的小喇叭聲音會又小又薄。
5. **又沒聲音了**：是接線。序列埠輸入 `v`，擴大機 SD 腳正常約 2.2 V；沒聲音時是 1.6 V，線沒接是 3.2 V。已用舊版韌體（`aec6e94`）證明過不是程式的問題。

想再挑別的聲音：用 `voice_src/neural_tts.py`，安裝方式寫在檔案開頭。Kokoro 有 100 種以上的聲音編號（女聲從 3 開始，男聲從 58 開始）。

## 換電腦要重建的東西（不在 GitHub 上）

需要 macOS（產生語音用 `say`；只執行平台的話其他系統也可以）、Python 3、Node.js、`arduino-cli`（esp32 core 4.0.0）、`cloudflared`（手機用的對外網址）。改 App 要 Android Studio（用它附的 JDK 21 和 Android SDK 34；App 是 Java，不用 Kotlin）。

```bash
git clone https://github.com/MickXie/ScootGuard.git && cd ScootGuard
brew install cloudflared                                         # 手機用的對外網址
python3 -m venv platform/.venv
platform/.venv/bin/pip install acmecse anthropic requests numpy pyserial cryptography
cp ScootGuard_Node/secrets.example.h ScootGuard_Node/secrets.h   # 自己填 Wi-Fi、電腦 IP
cp platform/secrets.env.example platform/secrets.env             # 選填：API key、Telegram token
(cd web && npm install && npm run build)
./platform/start.sh                                              # 平台＋網頁 http://127.0.0.1:8088
./flash.sh                                                       # 編譯並燒錄（板子接 USB）
./flash.sh --ota                                                 # 之後可以不接線，用 Wi-Fi 更新
```

- 換電腦後，`secrets.h` 的 `CSE_HOST` 一定要改成新電腦的 IP，或填 `CSE_MDNS`，再重新燒錄。
- LLM：最優先用 DeepSeek（金鑰都在網頁「系統」頁填，換電腦要重填）；再來是 `ANTHROPIC_API_KEY`；都沒有就用這台電腦的 Claude Code，要先執行 `claude` 並 `/login`。兩者都沒有時，通知改用固定範本。
- 金鑰和 Wi-Fi 密碼由使用者自己填，不要請他貼在對話裡，也不要 commit。

## 未解決（細節）

- **手機鑰匙只測過 Android**：iPhone 會不會自動重連未實測。遠近門檻在 `logic.h` 的 `NEAR_DBM`、`FAR_DBM`；實測旁邊 -50～-63、別的房間 -71～-87 dBm。
- **說話時的吱吱聲**：不說話時的滋滋聲已解決（播完就關擴大機）。顏家駿回報他測試時說話中仍有吱吱聲，已排除電源來源、Wi-Fi、語音檔；換成 MeloTTS 後，使用者聽「我在這裡」是清楚的。
- **被動轉送 App**：只有 Android（iPhone 不准一般 App 在背景一直掃藍牙，要做也只能用 Apple「尋找」網路，需要認證）。三星手機實測（Android 17，SM-S9360）：背景看到車子、回報位置、斷網後自動連上帶回狀態都成功；指令方向 2026-12-22 實測成功（約 11 秒）。廣播用的廠商編號 0xFFFF 是測試用編號。只有在裝 App 的手機待在車子旁邊（約 10–30 公尺）時才有用，車子停著沒人經過時一樣斷線；真要隨時連線要加 4G 模組。
- **網址仍是臨時通道**：平台重開不換，但電腦重開機或 `cloudflared` 掛掉就會換。要永久不換，要有 Cloudflare 帳號和自己的網域，改用具名通道（沒做）。
- **手機藍牙轉送**：2026-12-21 用 Mac 藍牙（Python bleak，做的事和轉送網頁一樣）實測成功：車子關掉 Wi-Fi 後，狀態改由藍牙轉送到平台（約每 3 秒一次，33 次全部成功）；網頁送「恢復網路」，6.3 秒經藍牙到車子，車子回到 Wi-Fi。**Android Chrome 的轉送網頁本身未實測**。Mac 要從 Claude app 的終端機分頁或「終端機」App 跑，才有藍牙權限。
- **行動電源**：電量讀不到（行動電源不提供），網頁只顯示「行動電源，已用 N 分鐘」。插原生 USB 且電腦有開序列埠時顯示「接電腦（不限）」。
- **沒有省電**：原本把 CPU 降到 80 MHz，但接行動電源時兩次都在開機 81、87 秒停止（行動電源燈熄了：用電太小被當成沒接東西，自動關機），所以拿掉了。深度睡眠、震動喚醒沒做（醒來要重連 Wi-Fi，警報會慢好幾秒）。
- **搖晃門檻沒有在真機車上調過**：新版韌體在桌上實際觸發過 6 次震動警報（12/21 14:46–14:48）；預設 0.25 g 是估算值。序列埠輸入 `m` 可以看 10 秒的實際幅度。
- **oneM2M 連線沒有加密**：權杖和 ACP 擋得住一般人，但同一個 Wi-Fi 上能側錄封包的人仍可能拿到權杖。報告要列為限制；正式使用要加 TLS。
- GPS 還沒在戶外定位成功過，所以「移走 100 公尺」警報和停車位置只測過邏輯。

## 對照提案

| 提案項目 | 現況 |
|---|---|
| 兩段式搖晃判斷、傾倒、三級語音、斷線只暫存不發聲 | 有；傾倒與搖晃有真板子的觸發紀錄 |
| oneM2M 註冊、訂閱、指令、位置權限（ACP） | 有；用 ACME CSE 取代 Eclipse OM2M |
| 離開自動上鎖、靠近自動解鎖 | 有；Android 實測成功，iPhone 未實測；不用 App，手機把節點當藍牙遙控器連線 |
| 標記誤報後自動調門檻、風險等級、夜間音量 | 有；風險先由規則算，LLM 可以調整 |
| 停車位置、車被移走 | 程式完成，等戶外 GPS 驗證；用節點的 GPS，不是手機的 |
| 儀表板 | 自己做的網頁，取代 Grafana；Node-RED 改用 Python |
| 移動軌跡 | 程式完成（斷線先存在車上，最多 60 點，連上補傳），等戶外 GPS 驗證 |
| 協助手機轉送 | 有兩種：網頁（要開著按一下）和 Android App（被動，像 AirTag）。Mac 藍牙實測來回都通；App 實測背景回報位置、帶回狀態、帶指令回車子都成功。iPhone 都不支援 |
| 手機開儀表板 | 有；經 Cloudflare 通道，要登入碼，外部網址實測過 |
| 遠端更新韌體 | 有；2026-12-21 用 Wi-Fi 更新成功（下載 32 秒，重開後 4 秒確認可用） |
| App | 有，但不是 App Inventor：Android 原生 App（Java），打開是儀表板、背景被動轉送。iPhone 沒有 App |
| 低電量通知、睡眠省電、18650 電池 | 只做了：顯示供電來源與已用時間。CPU 降頻試過但會讓行動電源自動關機，已拿掉。電量、深度睡眠、電池**沒做**（沒有量電壓的電路） |
| LLM 產生語音包、惡搞語音 | 有；AI 寫、人挑選、燒錄進板子。換台詞可以用 `./flash.sh --ota` 遠端更新 |
| 裝上實車測試、展示影片 | **沒做** |

簡報要把「沒做」列為未來工作，不要寫成已完成。

## 除錯

序列埠 115200，或 `platform/.venv/bin/python tools/serial_cmd.py /dev/cu.usbmodemXXXX <指令> <秒數>`：

| 指令 | 用途 |
|---|---|
| `v` | 喇叭檢查：擴大機接線、短路、震動 |
| `f` / `t` | 播找車語音／模擬警報 |
| `m` | 顯示搖晃幅度 10 秒 |
| `a` / `p` | 切換上鎖／開始配對手機 60 秒 |
| `s` / `g` / `h` / `w` | 狀態／GPS／測試平台連線／掃描 Wi-Fi |

- 沒上鎖時怎麼搖都不會叫，這是設計。上鎖後 5 秒才開始偵測。
- 找不到平台：電腦和板子要在同一個 2.4 GHz Wi-Fi，`start.sh` 要在執行。
- 板子有兩個 USB 接口，都能燒錄；`test.sh` 和序列埠指令只能用原生 USB 那個（電腦上顯示 `usbmodem`）。
- 燒錄失敗：按住 BOOT、按一下 RST、放開 BOOT，再執行一次。
