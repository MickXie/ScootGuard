#!/bin/zsh
# GPS 測試：先燒「硬體測試程式」，再自動詢問 GPS，最後印出結果
# 用法：~/ScootGuard/gps-test.sh
# 測完要回到展示用的節點韌體，請執行 ~/ScootGuard/flash.sh
cd "$(dirname "$0")"
PORT=$(print -l /dev/cu.usbmodem*(N) | head -1)
if [ -z "$PORT" ]; then
  echo "✗ 找不到板子：USB 線有接好嗎？"
  exit 1
fi
FQBN="esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc,PartitionScheme=app3M_fat9M_16MB"
echo "→ 編譯硬體測試程式（約 1 分鐘）…"
arduino-cli compile --fqbn "$FQBN" ScootGuard_HardwareTest >/dev/null || { echo "✗ 編譯失敗"; exit 1; }
echo "→ 燒錄到 $PORT…"
arduino-cli upload -p "$PORT" --fqbn "$FQBN" ScootGuard_HardwareTest >/dev/null || {
  echo "✗ 燒錄失敗：按住 BOOT、按一下 RST、放開 BOOT，再執行一次"; exit 1; }
sleep 5
PORT=$(print -l /dev/cu.usbmodem*(N) | head -1)   # 重開機後序列埠名稱可能改變

echo ""
echo "═══ 1/2 監聽 24 支腳位 5 秒（看哪支腳有資料在跳）═══"
platform/.venv/bin/python tools/serial_cmd.py "$PORT" g 9 | grep -vE "^\s*$|^震動"
echo ""
echo "═══ 2/2 主動詢問 GPS（6 種鮑率，約 10 秒）═══"
platform/.venv/bin/python tools/serial_cmd.py "$PORT" u 14 | grep -vE "^\s*$|^震動"
echo ""
echo "判讀："
echo "  · 「GPS 的 TX 很可能接在 GPIO N」＋讀到 \$GPGGA / \$GPRMC 開頭的文字 = GPS 正常"
echo "  · 「所有腳位都沒有資料在跳」＋「所有鮑率都沒有回應」= GPS 沒在說話"
echo ""
echo "測完要回展示韌體：~/ScootGuard/flash.sh"
