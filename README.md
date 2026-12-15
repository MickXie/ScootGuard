# ScootGuard：會說話的機車防盜與找車系統

國立臺灣海洋大學「物聯網技術與應用」期末專題（第 11 組：謝侑均、潘鑫哲、顏家駿）

裝在任何機車上的低成本節點：偵測搖晃與傾倒，當場播放中文嚇阻語音，並透過 oneM2M 平台把事件送到警報服務，由 LLM 寫成給車主的通知。

## 系統架構

```
ESP32-S3 節點 ──Wi-Fi/HTTP──▶ oneM2M IN-CSE（ACME CSE）──訂閱通知──▶ 警報服務 AE ──▶ LLM 寫警報 ──▶ Telegram
 震動 / 三軸 / 喇叭              AE · container · contentInstance          Python
```

## 資料夾

| 資料夾 | 內容 |
|---|---|
| `ScootGuard_Node/` | 節點韌體：兩段式震動判斷、中文語音嚇阻、傾倒偵測、上傳 oneM2M |
| `ScootGuard_HardwareTest/` | 硬體測試與診斷程式（接線診斷 `d`、腳位掃描 `f`、GPS 詢問 `u`） |
| `platform/` | ACME CSE 設定、警報服務 `alert_service.py`、一鍵啟動 `start.sh` |
| `voice_src/` | 嚇阻語音台詞與原始音檔（macOS Meijia 語音） |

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
2. Arduino 設定：ESP32S3 Dev Module、Flash 16MB、PSRAM OPI、USB CDC On Boot Enabled
3. 用 arduino-cli 燒錄：

```bash
arduino-cli compile --fqbn "esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc,PartitionScheme=app3M_fat9M_16MB" ScootGuard_Node
```

序列埠（115200）指令：`t` 模擬警報、`f` 找車語音、`a` 切換上鎖、`s` 狀態、`g` GPS 狀態與地圖連結、`w` 掃描 Wi-Fi、`h` 測試連線

節點寫入兩個 oneM2M container：

| container | 什麼時候寫 | 內容 |
|---|---|---|
| `events` | 警報發生時（斷線時暫存，最多 20 筆） | 事件類型、等級、傾斜角度、GPS 位置 |
| `status` | 每 60 秒（只在連線時，不暫存） | 上鎖狀態、GPS 位置、衛星數、傾斜角度 |

GPS 欄位：`gps_fix` 是否定位、`sats` 定位用衛星數、`sats_view` 看得到的衛星數、`lat` / `lon`（從沒定位過是 `null`）、`fix_age_s` 距離最後一次定位幾秒。

## 平台與警報服務

```bash
cd platform
python3 -m venv .venv && .venv/bin/pip install acmecse anthropic requests pyserial
cp secrets.env.example secrets.env   # 選填：Anthropic API key、Telegram token
./start.sh
```

沒有 API key 時會改用本機 Claude Code（`claude -p`）產生警報，兩者都沒有就用內建模板。

警報有座標時，服務會在 LLM 寫的文字後面自動附上 Google 地圖連結（座標由程式產生，不讓 LLM 自己寫，避免編造位置）。在 Telegram 傳 `/where` 或「車在哪」會讀 `status` 的最新一筆，回覆位置連結。

## 展示用腳本

```bash
./flash.sh      # 改過 secrets.h 後重新燒錄
./test.sh       # 觸發一次警報並顯示板子回應（s 狀態、f 找車、w 掃描 Wi-Fi、h 測連線）
```
