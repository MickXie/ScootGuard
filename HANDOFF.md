# ScootGuard 交接（2026-12-21）

期末展示：**2026-12-22**。評分：主題相關 30、創意與實用 30、完成度與展示 40；要拿最高級距，需要用到課程以外的工具（本專題用 LLM）。

## 給下一位的 Claude：先做這些

1. 讀完這份、`README.md`、`CLAUDE.md`。
2. 用繁體中文回答，說明要簡單、直接，沒做到的要說沒做到。
3. 問使用者三件事：板子在不在手上、用哪個 Wi-Fi、手邊有沒有電容和三用電表。
4. 照「換電腦要重建的東西」裝好，再照「今晚要完成」由上往下做。需要人聽、人按、人搖的步驟，一次只請他做一件。

## 今晚要完成（2026-12-21，照順序）

前 5 項是展示必要的，6 之後有時間再做。

- [x] **1. 跑起來**（原本那台電腦已完成；換電腦要重做）：`./platform/start.sh`，填好 `secrets.h` 後 `./flash.sh`，再 `./test.sh`。
      完成：網頁顯示「連線中」，`./test.sh` 出現 `HTTP 201`。
- [x] **2. 喇叭聽得清楚**：已換成 MeloTTS 語音並燒進板子，使用者確認「我在這裡」聽得清楚（當時音量為「小」）。其他 5 句還沒逐句確認，做第 5 項時順便聽。
- [ ] **3. 固定接線**：杜邦線用膠帶或熱熔膠固定。完成：上鎖後用力搖 10 次，語音還在，網頁沒有斷線。
- [x] **4. LLM 恢復**：原本那台電腦已登入（`claude auth login`）。實測：測試警報 10.1 秒後出現 Claude 寫的文字，網頁問答 9.2 秒回覆。
      換電腦要重新登入，或自己在 `platform/secrets.env` 填 API key。登入是分開的：登入網站或桌面 App 不算。展示當天早上用 `claude auth status` 再確認一次。
      改用 DeepSeek（12/21 實測，家用 Wi-Fi）：測試警報 6.8–7.2 秒送到 Telegram（3 次，含播完語音），問答 0.6–0.9 秒（3 次）。金鑰在網頁「系統」頁填。
- [ ] **5. 照展示流程走兩遍**（完整步驟和備案在 [DEMO.md](DEMO.md)）：上鎖 → 輕碰一下（不該叫）→ 持續搖 3 秒以上（警告）→ 推倒（傾倒警報）→ 網頁看紀錄 → 標記誤報 → 讓車子出聲 → 解鎖。
      順便**錄影**，當作現場失敗時的備案。
- [x] **6. 手機鑰匙**：顏家駿用 Android 實測成功（12/21）：走遠約 10 秒上鎖、靠近解鎖。門檻改成 -60／-75 dBm。iPhone 未實測；換手機要重新配對（網頁「即時監測」→「上鎖方式」→ 配對，60 秒內用手機藍牙連 `ScootGuard`）。
- [ ] **7. 明天的場地**（原本那台電腦的 `secrets.h` 已填教室 Wi-Fi 和 `CSE_MDNS`；教室連線和手機熱點都還沒實測）：教室 Wi-Fi 可以填在 `secrets.h` 的 `WIFI_SSID2`。電腦 IP 會變，請填 `CSE_MDNS`，再燒錄。教室網路可能不讓裝置互連，準備手機熱點（2.4 GHz）當備案。
- [x] **8. 簡報**：11 頁，含三人分段的講稿：<https://claude.ai/artifact/KtU51BQiybgFfXNFNc1ubn>（私人連結，擁有者按分享後別人才看得到）。做完新的實測後，要更新第 8 頁「實測結果」和第 10 頁「限制與未來工作」。
- [ ] **9. 戶外 GPS**（選做）：要在戶外空曠處等幾分鐘。
- [x] **10. Telegram**：12/21 實測推播成功（用 Telegram 提問還沒實測）。換電腦要重設：網頁「系統」頁填 token，再照畫面用手機綁定，按「傳一則測試訊息」。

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

需要 macOS（產生語音用 `say`；只執行平台的話其他系統也可以）、Python 3、Node.js、`arduino-cli`（esp32 core 4.0.0）。

```bash
git clone https://github.com/MickXie/ScootGuard.git && cd ScootGuard
python3 -m venv platform/.venv
platform/.venv/bin/pip install acmecse anthropic requests numpy pyserial
cp ScootGuard_Node/secrets.example.h ScootGuard_Node/secrets.h   # 自己填 Wi-Fi、電腦 IP
cp platform/secrets.env.example platform/secrets.env             # 選填：API key、Telegram token
(cd web && npm install && npm run build)
./platform/start.sh                                              # 平台＋網頁 http://127.0.0.1:8088
./flash.sh                                                       # 編譯並燒錄（板子接 USB）
```

- 換電腦後，`secrets.h` 的 `CSE_HOST` 一定要改成新電腦的 IP，或填 `CSE_MDNS`，再重新燒錄。
- LLM：最優先用 DeepSeek（金鑰都在網頁「系統」頁填，換電腦要重填）；再來是 `ANTHROPIC_API_KEY`；都沒有就用這台電腦的 Claude Code，要先執行 `claude` 並 `/login`。兩者都沒有時，通知改用固定範本。
- 金鑰和 Wi-Fi 密碼由使用者自己填，不要請他貼在對話裡，也不要 commit。

## 未解決（細節）

- **手機鑰匙只測過 Android**：iPhone 會不會自動重連未實測。遠近門檻在 `logic.h` 的 `NEAR_DBM`、`FAR_DBM`；實測旁邊 -50～-63、別的房間 -71～-87 dBm。
- **說話時的吱吱聲**：不說話時的滋滋聲已解決（播完就關擴大機）。顏家駿回報他測試時說話中仍有吱吱聲，已排除電源來源、Wi-Fi、語音檔；換成 MeloTTS 後，使用者聽「我在這裡」是清楚的。
- **手機轉送 Telegram（`ble-relay` 分支，實驗）**：板子沒網路時，用藍牙把警報交給手機 Chrome 轉送。能編譯，**未燒錄、未實測**，展示前不要合併進 `main`。
- **搖晃門檻沒有在真機車上調過**：新版韌體在桌上實際觸發過 6 次震動警報（12/21 14:46–14:48）；預設 0.25 g 是估算值。序列埠輸入 `m` 可以看 10 秒的實際幅度。
- **oneM2M 沒有身分驗證**：ACP 靠 `X-M2M-Origin` 認身分，同一個 Wi-Fi 的人可以冒充節點。展示可以接受，報告要列為限制；正式使用要加憑證或 TLS。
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
| 協助手機轉送 | 實驗中（`ble-relay` 分支），未實測 |
| App Inventor App、移動軌跡 | **沒做** |
| 低電量通知、睡眠省電、18650 電池 | **沒做**，硬體沒有量電池電壓的電路 |
| LLM 產生並更新語音包、惡搞音效 | **沒做**，語音是固定 6 句 |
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
