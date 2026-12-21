# ScootGuard 交接（2026-12-21）

期末展示：**2026-12-22**。評分：主題相關 30、創意與實用 30、完成度與展示 40；要拿最高級距，需要用到課程以外的工具（本專題用 LLM）。

## 給下一位的 Claude：先做這些

1. 讀完這份和 `README.md`、`CLAUDE.md`。
2. 問使用者：板子在不在手上、在哪個 Wi-Fi。先處理下面的「未解決」。
3. 用繁體中文回答，說明要簡單、直接，沒做到的要說沒做到。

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
- LLM：有 `ANTHROPIC_API_KEY` 就用 API；沒有就用這台電腦的 Claude Code，要先執行 `claude` 並 `/login`。兩者都沒有時，通知改用固定範本。
- 金鑰和 Wi-Fi 密碼由使用者自己填，不要請他貼在對話裡，也不要 commit。

## 未解決

- **喇叭沒有聲音（最優先）**。2026-12-21 下午開始，使用者聽不到任何聲音，在那之前會響。
  - 已確認：I2S 啟動成功；GPIO 4、5、6、7 沒有短路到地；擴大機 SD 腳有接到（量到 1.6 V，空腳是 3.2 V）。
  - 還沒確認：喇叭兩條線、GPIO 4／5／6 到擴大機的線、擴大機的 5 V 供電。發生前板子被大力搖過並翻倒，線可能鬆了。
  - **已排除程式**：把之前會響的舊版韌體（commit `aec6e94`）原樣燒回去，一樣沒聲音。所以是接線或零件。
  - 下一步：用三用電表量喇叭電阻（正常約 3–4 Ω）和擴大機 VIN–GND（約 5 V），再重插 GPIO 5／4／6 的線。用 `f` 反覆播放來聽。
- **手機鑰匙沒有用真手機測過**：配對、走遠上鎖、靠近解鎖。遠近門檻在 `logic.h` 的 `NEAR_DBM`、`FAR_DBM`。iPhone／Android 會不會自動重連要實測。
- **搖晃門檻沒有在真機車上調過**：預設 0.25 g 是估算值。序列埠輸入 `m` 可以看 10 秒的實際幅度。
- **LLM 登入過期**：原本那台電腦的 Claude Code 需要重新 `/login`，目前警報用範本。
- **oneM2M 沒有身分驗證**：ACP 靠 `X-M2M-Origin` 認身分，同一個 Wi-Fi 的人可以冒充節點。展示可以接受，報告要列為限制；正式使用要加憑證或 TLS。
- Telegram 還沒設定；GPS 還沒在戶外定位成功過，所以「移走 100 公尺」警報和停車位置只測過邏輯。

## 對照提案

| 提案項目 | 現況 |
|---|---|
| 兩段式搖晃判斷、傾倒、三級語音、斷線只暫存不發聲 | 有；傾倒與搖晃有真板子的觸發紀錄 |
| oneM2M 註冊、訂閱、指令、位置權限（ACP） | 有；用 ACME CSE 取代 Eclipse OM2M |
| 離開自動上鎖、靠近自動解鎖 | 程式完成，沒用手機測過；不用 App，手機把節點當藍牙遙控器連線 |
| 標記誤報後自動調門檻、風險等級、夜間音量 | 有；風險先由規則算，LLM 可以調整 |
| 停車位置、車被移走 | 程式完成，等戶外 GPS 驗證；用節點的 GPS，不是手機的 |
| 儀表板 | 自己做的網頁，取代 Grafana；Node-RED 改用 Python |
| App Inventor App、協助手機轉送、移動軌跡 | **沒做** |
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
- 燒錄失敗：按住 BOOT、按一下 RST、放開 BOOT，再執行一次。
