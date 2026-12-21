#!/bin/zsh
# 一鍵啟動 ScootGuard 平台：oneM2M IN-CSE（ACME）＋ 警報服務
# 用法：在終端機執行  ./start.sh   （按 Ctrl+C 全部停止）
cd "$(dirname "$0")"
if [ ! -f ../web/dist/app.html ] && command -v npm >/dev/null; then
  echo "第一次執行：建置網頁…"
  (cd ../web && npm install --no-fund --no-audit && npm run build) || echo "網頁建置失敗，平台照常啟動"
fi
.venv/bin/python cse_token.py || exit 1
.venv/bin/acmecse --config acme.ini --headless --http --no-mqtt --no-coap --no-ws --log-level warn &
CSE_PID=$!
# 手機轉送：用 Cloudflare 臨時通道把 127.0.0.1:8091 對外（登入後才看得到儀表板）。
# 通道和平台分開跑：平台重開時沿用同一個通道，網址就不會換，手機不用重掃。
# 要換新網址（例如網址外流）：./start.sh --new-url
CF_PID=$(cat .cloudflared.pid 2>/dev/null)
if [ "$1" = "--new-url" ] && [ -n "$CF_PID" ]; then kill "$CF_PID" 2>/dev/null; CF_PID=""; fi
if [ -n "$CF_PID" ] && ps -p "$CF_PID" -o command= 2>/dev/null | grep -q "cloudflared tunnel" && [ -s .relay_url ]; then
  echo "[轉送] 沿用原本的通道，網址不變：$(cat .relay_url)"
elif command -v cloudflared >/dev/null; then
  rm -f .relay_url
  # 另開一個工作階段：按 Ctrl+C 關平台時，通道不會一起被關掉
  .venv/bin/python -c 'import subprocess; print(subprocess.Popen(["cloudflared", "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:8091"], stdin=subprocess.DEVNULL, stdout=open(".cloudflared.log", "w"), stderr=subprocess.STDOUT, start_new_session=True).pid)' > .cloudflared.pid
  ( for i in $(seq 1 60); do
      u=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' .cloudflared.log | head -1)
      if [ -n "$u" ]; then echo "$u" > .relay_url; echo "[轉送] 手機轉送網址：$u"; break; fi
      sleep 1
    done ) &
else
  rm -f .relay_url
  echo "[轉送] 沒有 cloudflared（brew install cloudflared），手機轉送只能在這台電腦上用"
fi
trap "kill $CSE_PID 2>/dev/null" EXIT   # 不關通道：下次啟動沿用同一個網址
until curl -s -o /dev/null -H "X-M2M-Origin: CAdmin" -H "X-M2M-RI: up" -H "X-M2M-RVI: 3" http://127.0.0.1:8080/cse-in; do sleep 1; done
echo "IN-CSE 已啟動：http://$(ipconfig getifaddr en0 2>/dev/null || echo 本機IP):8080/cse-in"
.venv/bin/python -u alert_service.py
