"""送一個指令給 ScootGuard 節點，並印出它的回應。

用法：python serial_cmd.py <序列埠> <指令字元> <讀取秒數>
"""
import sys
import time

import serial

port, cmd, secs = sys.argv[1], sys.argv[2], float(sys.argv[3])
p = None
for _ in range(30):
    try:
        p = serial.Serial(port, 115200, timeout=0.2)
        break
    except serial.SerialException:
        time.sleep(0.5)
if p is None:
    sys.exit(f"打不開 {port}：板子有接好嗎？Arduino 的序列埠監看視窗有沒有開著（要先關掉）？")
time.sleep(1.0)
p.reset_input_buffer()
p.write(cmd.encode())
p.flush()
end = time.time() + secs
while time.time() < end:
    data = p.read(512)
    if data:
        sys.stdout.write(data.decode("utf-8", "replace"))
        sys.stdout.flush()
print()
