"""用電腦藍牙聽車子的廣播（被動轉送那段），送到平台看驗不驗得過。
用法：python tools/beacon_listen.py <平台網址，例如 http://127.0.0.1:8091> <秒數>
要先 pip install bleak requests。Mac 要在 Claude app 的終端機分頁或「終端機」App 執行，才有藍牙權限。"""
import asyncio, base64, sys, time
import requests
from bleak import BleakScanner

URL, SECS = sys.argv[1].rstrip("/"), int(sys.argv[2])
last = None


def seen(dev, ad):
    global last
    d = ad.manufacturer_data.get(0xFFFF)
    if not d or len(d) != 21 or d[0] != 2 or d == last:
        return
    last = d
    boot, ctr = int.from_bytes(d[1:5], "little"), int.from_bytes(d[5:9], "little")
    r = requests.post(f"{URL}/api/beacon", json={"p": base64.b64encode(d).decode()}, timeout=10)
    print(f"{time.strftime('%H:%M:%S')} 開機 {boot} 計數 {ctr} 訊號 {ad.rssi} dBm → {r.status_code} {r.text}")


async def main():
    async with BleakScanner(seen):
        await asyncio.sleep(SECS)

asyncio.run(main())
