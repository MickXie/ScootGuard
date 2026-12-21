#!/bin/zsh
# ScootGuard 展示測試
# 用法：./test.sh        觸發一次警報（預設）
#       ./test.sh s      看節點狀態（上鎖、Wi-Fi、平台）
#       ./test.sh f      播放找車語音
#       ./test.sh w      掃描附近 Wi-Fi
#       ./test.sh h      測試節點連得到平台嗎
#       ./test.sh g      找 GPS（監聽 24 支腳位 5 秒；要燒錄 ScootGuard_HardwareTest 才有這功能）
#       ./test.sh u      主動詢問 GPS（6 種鮑率；同上）
#       ./test.sh d      接線診斷（MPU6050、GPS、SW-420；同上）
cd "$(dirname "$0")"
CMD=${1:-t}

PORT=$(print -l /dev/cu.usbmodem*(N) | head -1)
if [ -z "$PORT" ]; then
  if [ -n "$(print -l /dev/cu.usbserial*(N) /dev/cu.wchusbserial*(N))" ]; then
    echo "△ 板子接在 UART 接口：可以燒錄，但這裡收不到訊息。請改插板子的另一個 USB 接口（USB／OTG），或從網頁操作"
    exit 1
  fi
  echo "✗ 找不到板子：USB 線有接好嗎？（要用能傳資料的線）"
  exit 1
fi
echo "✓ 板子：$PORT"

if curl -s -o /dev/null -m 2 -H "X-M2M-Origin: CAdmin" -H "X-M2M-RI: test" -H "X-M2M-RVI: 3" http://127.0.0.1:8080/cse-in; then
  echo "✓ 平台：運作中"
else
  echo "△ 平台：沒有啟動（要測完整流程，請另開一個終端機執行 platform/start.sh）"
fi

echo "→ 送出指令「$CMD」，讀取板子回應…"
echo "────────────────────────────"
platform/.venv/bin/python tools/serial_cmd.py "$PORT" "$CMD" 10
echo "────────────────────────────"

if [ "$CMD" = "t" ]; then
  echo "看到「送到 IN-CSE：HTTP 201」= 上傳成功"
  echo "約 10 秒後，執行 platform/start.sh 的那個終端機會出現「[通知] …」= LLM 警報完成"
fi
