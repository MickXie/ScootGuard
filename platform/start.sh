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
# 手機轉送：用 Cloudflare 臨時通道把 127.0.0.1:8091 對外（只有轉送網頁和加密的轉送入口，儀表板不會出去）
rm -f .relay_url
if command -v cloudflared >/dev/null; then
  cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8091 > .cloudflared.log 2>&1 &
  CF_PID=$!
  ( for i in $(seq 1 60); do
      u=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' .cloudflared.log | head -1)
      if [ -n "$u" ]; then echo "$u" > .relay_url; echo "[轉送] 手機轉送網址：$u"; break; fi
      sleep 1
    done ) &
else
  echo "[轉送] 沒有 cloudflared（brew install cloudflared），手機轉送只能在這台電腦上用"
fi
trap "kill $CSE_PID $CF_PID 2>/dev/null" EXIT
until curl -s -o /dev/null -H "X-M2M-Origin: CAdmin" -H "X-M2M-RI: up" -H "X-M2M-RVI: 3" http://127.0.0.1:8080/cse-in; do sleep 1; done
echo "IN-CSE 已啟動：http://$(ipconfig getifaddr en0 2>/dev/null || echo 本機IP):8080/cse-in"
.venv/bin/python -u alert_service.py
