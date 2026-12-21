#!/bin/zsh
# 重新編譯並燒錄節點韌體（改過 ScootGuard_Node/secrets.h 之後執行）
# 用法：./flash.sh
cd "$(dirname "$0")"
PORT=$(print -l /dev/cu.usbmodem*(N) /dev/cu.usbserial*(N) /dev/cu.wchusbserial*(N) | head -1)
if [ -z "$PORT" ]; then
  echo "✗ 找不到板子：USB 線有接好嗎？"
  exit 1
fi
FQBN="esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc,PartitionScheme=app3M_fat9M_16MB"
UP="$FQBN"
[[ "$PORT" == *usbmodem* ]] || UP="$FQBN,UploadSpeed=230400"   # 接在 UART 接口時用較穩的速度
platform/.venv/bin/python platform/cse_token.py || { echo "✗ 產生平台權杖失敗：先照 HANDOFF.md 建好 platform/.venv"; exit 1; }
echo "→ 編譯中（約 1 分鐘）…"
arduino-cli compile --fqbn "$FQBN" ScootGuard_Node || exit 1
echo "→ 燒錄到 $PORT…"
arduino-cli upload -p "$PORT" --fqbn "$UP" ScootGuard_Node || {
  echo "✗ 燒錄失敗：按住板子的 BOOT 鍵、按一下 RST、放開 BOOT，再執行一次"
  exit 1
}
echo "✓ 完成，約 5 秒後可以執行 ./test.sh"
