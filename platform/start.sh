#!/bin/zsh
# 一鍵啟動 ScootGuard 平台：oneM2M IN-CSE（ACME）＋ 警報服務
# 用法：在終端機執行  ./start.sh   （按 Ctrl+C 全部停止）
cd "$(dirname "$0")"
.venv/bin/acmecse --config acme.ini --headless --http --no-mqtt --no-coap --no-ws --log-level warn &
CSE_PID=$!
trap "kill $CSE_PID 2>/dev/null" EXIT
until curl -s -o /dev/null -H "X-M2M-Origin: CAdmin" -H "X-M2M-RI: up" -H "X-M2M-RVI: 3" http://127.0.0.1:8080/cse-in; do sleep 1; done
echo "IN-CSE 已啟動：http://$(ipconfig getifaddr en0 2>/dev/null || echo 本機IP):8080/cse-in"
.venv/bin/python -u alert_service.py
