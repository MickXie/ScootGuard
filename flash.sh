#!/bin/zsh
# 重新編譯並燒錄節點韌體（改過 ScootGuard_Node/secrets.h 之後執行）
# 用法：./flash.sh         用 USB 燒錄
#       ./flash.sh --ota   不用接線：編譯後放到平台，再請車子用 Wi-Fi 自己下載（平台要在執行，車子要連線中）
cd "$(dirname "$0")"
FQBN="esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc,PartitionScheme=app3M_fat9M_16MB"
if [ "$1" != "--ota" ]; then
  PORT=$(print -l /dev/cu.usbmodem*(N) /dev/cu.usbserial*(N) /dev/cu.wchusbserial*(N) | head -1)
  if [ -z "$PORT" ]; then
    echo "✗ 找不到板子：USB 線有接好嗎？（不想接線可以用 ./flash.sh --ota）"
    exit 1
  fi
fi
platform/.venv/bin/python platform/cse_token.py || { echo "✗ 產生平台權杖失敗：先照 HANDOFF.md 建好 platform/.venv"; exit 1; }
echo "→ 編譯中（約 1 分鐘）…"
echo "#define FW_BUILD \"$(date '+%m/%d %H:%M:%S')\"" > ScootGuard_Node/fw_version.h   # 版本 = 編譯時間，網頁看得到
mkdir -p platform/ota
arduino-cli compile --fqbn "$FQBN" --output-dir platform/ota/build ScootGuard_Node || exit 1
cp platform/ota/build/ScootGuard_Node.ino.bin platform/ota/fw.bin
if [ "$1" = "--ota" ]; then
  echo "→ 請車子用 Wi-Fi 下載新韌體…"
  curl -s -X POST -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:8088/api/ota; echo
  echo "✓ 已送出。約 1 分鐘後在網頁「系統」頁看韌體版本有沒有變"
  exit 0
fi
UP="$FQBN"
[[ "$PORT" == *usbmodem* ]] || UP="$FQBN,UploadSpeed=230400"   # 接在 UART 接口時用較穩的速度
echo "→ 燒錄到 $PORT…"
arduino-cli upload -p "$PORT" --fqbn "$UP" --input-dir platform/ota/build ScootGuard_Node || {
  echo "✗ 燒錄失敗：按住板子的 BOOT 鍵、按一下 RST、放開 BOOT，再執行一次"
  exit 1
}
echo "✓ 完成，約 5 秒後可以執行 ./test.sh"
