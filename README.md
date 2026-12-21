# ScootGuard：會說話的機車防盜與找車系統

國立臺灣海洋大學「物聯網技術與應用」期末專題（第 11 組：謝侑均、潘鑫哲、顏家駿）

> 要接手繼續做：先看 [HANDOFF.md](HANDOFF.md)。 上台展示：看 [DEMO.md](DEMO.md)。

裝在任何機車上的低成本節點：偵測搖晃與傾倒，當場播放中文嚇阻語音，並透過 oneM2M 平台把事件送到警報服務，由 LLM 寫成給車主的通知。

## 系統架構

完整的連線方式和每一段怎麼實現，見 [ARCHITECTURE.md](ARCHITECTURE.md)。

```
ESP32-S3 節點 ──Wi-Fi/HTTP──▶ oneM2M IN-CSE（ACME CSE）──訂閱通知──▶ 警報服務 AE ──▶ LLM 寫警報 ──▶ Telegram
 震動 / 三軸 / 喇叭              AE · container · contentInstance          Python
```

警報服務同時提供網頁：`http://127.0.0.1:8088`（首頁）和 `/app`（儀表板）。網頁的指令寫進 oneM2M 的 `commands` container，節點每 2 秒讀一次，做完把指令編號放進下一筆 `status` 回報。

### 對外連線（手機）

| 埠 | 綁在 | 給誰 | 說明 |
|---|---|---|---|
| 8080 | 區網 | 節點 | oneM2M CSE，要權杖 |
| 8088 | 127.0.0.1 | 這台電腦 | 儀表板，不對外 |
| 8091 | 127.0.0.1，經 Cloudflare 臨時通道對外 | 手機 | `/relay` 轉送網頁、`/api/beacon` 被動轉送、`/scootguard.apk` App（不用登入）；`/app` 儀表板（要登入碼） |
| 8092 | 區網 | 節點 | 遠端更新下載韌體，要權杖 |

- **Cloudflare 臨時通道**：`start.sh` 自動開（要先 `brew install cloudflared`），平台重開時沿用同一個網址（電腦重開機才會換），顯示在終端機和儀表板「系統」頁。
- **手機開儀表板**：打開「通道網址/app」，輸入登入碼（8 位數字，存在 `platform/.login_code`，只顯示在電腦上）。登入後 30 天內不用再輸入。輸錯 5 次鎖 10 分鐘。Cookie 是 HttpOnly、Secure、SameSite=Strict，POST 還會檢查 Origin。
- **手機轉送**：車子沒網路時，別人的 Android Chrome 打開「通道網址/relay」，用藍牙讀車子的加密封包（AES-128-GCM，金鑰由權杖導出），送到平台，再把指令帶回車子。幫忙的人看不到內容，也改不了。平台記住每次開機的最大封包編號，重放舊封包無效；車子只執行編號比上次大的指令。iPhone 的瀏覽器不支援 Web Bluetooth。
- **被動轉送 App**（`android/`）：像 AirTag。車子在藍牙廣播放 21 bytes 的加密狀態，裝了 App 的 Android 手機在背景聽到，就把它和手機位置送到平台；車子沒網路而且有事件或指令時，App 自動連上去轉送。App 打開就是儀表板。安裝：儀表板「系統」頁掃「1. 安裝 App」。細節見 [ARCHITECTURE.md](ARCHITECTURE.md) 3.5b。
- **遠端更新**：`./flash.sh --ota` 編譯後請車子用 Wi-Fi 下載（`ota:<sha256>:<大小>` 指令），邊下載邊驗 SHA-256。新版開機 120 秒內沒連上平台，會自動退回舊版。韌體檔含 Wi-Fi 密碼和權杖，只放在 8092 且要權杖，不能公開。

## 資料夾

| 資料夾 | 內容 |
|---|---|
| `ScootGuard_Node/` | 節點韌體：兩段式震動判斷、中文語音嚇阻、傾倒偵測、上傳 oneM2M |
| `ScootGuard_HardwareTest/` | 硬體測試與診斷程式（接線診斷 `d`、腳位掃描 `f`、GPS 詢問 `u`） |
| `platform/` | ACME CSE 設定、警報服務 `alert_service.py`、一鍵啟動 `start.sh` |
| `platform/web_server.py` | 網頁後端：讀節點狀態、事件紀錄、下指令、問答（只接受本機連線） |
| `web/` | 產品首頁與儀表板（React＋Vite），`npm run build` 後由後端提供 |
| `voice_src/` | 嚇阻語音台詞與音檔（MeloTTS 離線語音） |

## 硬體與接線

開發板：ESP32-S3-N16R8（避開 35–37 PSRAM、19/20 USB、0/3/45/46 開機腳）

| 零件 | 腳位 | 電源 |
|---|---|---|
| SW-420 震動感測器 DO | GPIO 11 | 3V3 |
| MPU6050 SDA / SCL / INT | GPIO 8 / 9 / 10 | 3V3 |
| MAX98357A BCLK / LRC / DIN / SD | GPIO 5 / 4 / 6 / 7 | 5Vin |
| LED（經 330Ω） | GPIO 12 | — |
| NEO-6M GPS（GY-GPS6MV2）TX / RX | GPIO 18 / 17（GPS 的 TX 接 18，9600 baud） | 3V3 或 5Vin（模組有穩壓） |

> GPS 的 TX 線建議用杜邦線直接接 ESP32，不要經過麵包板；實測麵包板接觸不良時整條線完全沒訊號。

## 節點韌體

1. 複製 `ScootGuard_Node/secrets.example.h` 成 `secrets.h`，填入 2.4GHz Wi-Fi 與電腦 IP
   - 選填 `CSE_MDNS`（電腦名稱）：換場地 IP 變了也能自動找到平台
   - 選填 `WIFI_SSID2`：第一組連不上會自動換第二組
2. Arduino 設定：ESP32S3 Dev Module、Flash 16MB、PSRAM OPI、USB CDC On Boot Enabled
3. 用 arduino-cli 燒錄：

```bash
arduino-cli compile --fqbn "esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc,PartitionScheme=app3M_fat9M_16MB" ScootGuard_Node
```

序列埠（115200）指令：`o` 假裝沒網路（切換）、`t` 模擬警報、`f` 找車語音、`a` 切換上鎖、`p` 配對手機、`m` 顯示搖晃幅度 10 秒、`s` 狀態、`g` GPS 狀態與地圖連結、`w` 掃描 Wi-Fi、`h` 測試連線、`v` 喇叭檢查

### 上鎖與搖晃判斷

- 只有上鎖後才偵測，上鎖 5 秒後開始。斷電再開會維持原本的上鎖狀態。
- 手機鑰匙：在儀表板按「配對手機」，60 秒內到手機的藍牙設定點 ScootGuard。之後手機走遠 10 秒自動上鎖，靠近自動解鎖，不用裝 App。用連線訊號強度判斷遠近，不能防中繼攻擊。
- 搖晃看 MPU6050 的加速度變化，門檻低／中／高是 0.40／0.25／0.15 g（估算值，要在實車上調整）。超過門檻持續 3 秒，或 30 秒內 3 次才警報；短於 0.5 秒的碰撞不算。
- 移走：上鎖後 GPS 顯示離開超過 100 公尺並持續 10 秒（至少 5 顆衛星）。還沒在戶外實測。
- 傾倒：和上鎖時的姿勢相差超過 45 度，持續 2 秒。
- 邏輯測試：`c++ -std=c++17 tests/logic_test.cpp -o /tmp/t && /tmp/t`
- AI 寫的警告語音：`voice_src/write_lines.py` 請 AI 寫候選 → 人挑選放進 `styles.tsv` → `neural_tts.py` → `build_styles.py`。
- 重做語音：改 `voice_src/lines.tsv` 後執行 `platform/.venv/bin/python voice_src/build_voice.py`

節點使用四個 oneM2M container：

| container | 什麼時候寫 | 內容 |
|---|---|---|
| `events` | 警報發生時（斷線時暫存，最多 20 筆） | 事件類型、等級、傾斜角度、GPS 位置 |
| `status` | 每 2 秒（只在連線時，不暫存，平台保留 300 筆） | 上鎖狀態、GPS、傾斜角度、每 0.5 秒的最大搖晃幅度（g）、手機鑰匙狀態、最後執行的指令 |
| `location` | 每次上鎖時；被移走後每 10 秒 | 停車位置、移動軌跡（`type: track`，每點附「幾秒前」）；用 ACP 限制只有節點和管理者能讀 |
| `commands` | 網頁寫入，節點讀取 | `動作 編號`：`find` 出聲、`arm` 上鎖、`disarm` 解鎖、`test` 測試警報、`pair`／`unpair` 手機配對、`auto_on`／`auto_off` 自動上鎖、`sens_0`–`2` 靈敏度、`vol_0`–`2` 音量、`style_0`–`2` 警告語音 |

GPS 欄位：`gps_fix` 是否定位、`sats` 定位用衛星數、`sats_view` 看得到的衛星數、`lat` / `lon`（從沒定位過是 `null`）、`fix_age_s` 距離最後一次定位幾秒。

## 平台與警報服務

```bash
cd platform
python3 -m venv .venv && .venv/bin/pip install acmecse anthropic requests pyserial cryptography
cp secrets.env.example secrets.env   # 選填：Anthropic API key、Telegram token
./start.sh
```

AI 的順序：DeepSeek key → Anthropic key → 本機 Claude Code → 內建範本。DeepSeek、Claude API、Telegram 的金鑰都在網頁「系統」頁填：會先確認能不能用，再存進 `platform/secrets.env`，馬上生效。Wi-Fi 密碼不在這裡，它要編譯進板子（`ScootGuard_Node/secrets.h`）。

網頁開著時，有新警報會在右上角跳出通知；「系統」頁可以另外打開電腦的系統通知。選了一個就不會自動換到下一個，出錯或 4 秒沒回應時用範本。

沒有 API key 時會改用本機 Claude Code（`claude -p`）產生警報，兩者都沒有就用內建模板。Claude Code 登入過期時，終端機和網頁的「系統」頁會提示，執行 `claude` 後輸入 `/login` 即可。

警報有座標時，服務會在 LLM 寫的文字後面自動附上 Google 地圖連結（座標由程式產生，不讓 LLM 自己寫，避免編造位置）。在 Telegram 傳 `/where` 或「車在哪」會讀 `status` 的最新一筆，回覆位置連結。

在 Telegram 也可以按按鈕控制：上鎖、解鎖、找車、現在狀況、車在哪裡（只接受私人聊天，群組裡的訊息不理會）。車子回報完成才會說成功；超過 60 秒前的控制訊息不執行。

平台測試（不連網）：`platform/.venv/bin/python tests/platform_test.py`

**身分驗證**：`cse_token.py` 產生節點和平台共用的權杖，沒有權杖的請求一律 401。權杖不會上傳；換電腦後要重新執行 `./flash.sh`。

地圖底圖來自 OpenStreetMap，看地圖時瀏覽器會向它下載那一區的圖片。

## 網頁

第一次執行 `./start.sh` 會自動建置，需要 Node.js。改過 `web/src` 後要重新建置：

```bash
cd web && npm install && npm run build
```

換配色：改 `web/index.html` 和 `web/app.html` 第 2 行的 `data-theme`（lake、forest、clay、plum、sea、mono）。

首頁的實測數字（2026-12-21，家用 Wi-Fi、室內）：從網頁送出 12 個指令（9 次解除、1 次上鎖、2 次測試警報），計時從送出到 `status.last_cmd` 出現同一個編號。解除 1.5–2.1 秒；測試警報從送出到事件進平台 4.2 秒和 6.1 秒，包含播完語音。

## 展示用腳本

```bash
./flash.sh      # 改過 secrets.h 後重新燒錄（板子接 USB）
./flash.sh --ota   # 不接線：請車子用 Wi-Fi 下載新韌體（平台要開著）
./test.sh       # 觸發一次警報並顯示板子回應（s 狀態、f 找車、w 掃描 Wi-Fi、h 測連線）
```
