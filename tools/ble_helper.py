"""用電腦藍牙假裝「幫忙轉送的手機」：做的事和 web/relay.html 一樣。
用法：python tools/ble_helper.py <通道網址> <秒數>
要先 pip install bleak requests。Mac 要在 Claude app 的終端機分頁或「終端機」App 執行，才有藍牙權限（不然會被系統結束，代碼 134）。"""
import asyncio, base64, sys, time
import requests
from bleak import BleakClient, BleakScanner

UP = "6e7a0002-5c6f-4f4e-9a1b-53636f6f7447"
DOWN = "6e7a0003-5c6f-4f4e-9a1b-53636f6f7447"
URL, SECS = sys.argv[1].rstrip("/"), int(sys.argv[2])


async def main():
    dev = await BleakScanner.find_device_by_filter(lambda d, ad: (d.name or ad.local_name or "").startswith("ScootGuard"), timeout=20)
    if not dev:
        print("找不到 ScootGuard"); return
    print("找到", dev.name)
    async with BleakClient(dev) as c:
        await c.write_gatt_char(DOWN, b"h", response=True)
        print("已說 hi，開始轉送")
        t0, ok = time.time(), 0
        while time.time() - t0 < SECS:
            up = bytes(await c.read_gatt_char(UP))
            if len(up) > 13:
                r = requests.post(f"{URL}/api/relay", json={"p": base64.b64encode(up).decode()}, timeout=15)
                if r.ok:
                    await c.write_gatt_char(DOWN, base64.b64decode(r.json()["p"]), response=True)
                    ok += 1
                print(f"{time.time() - t0:5.0f}s 上傳 {len(up)}B → {r.status_code}（成功 {ok}）")
            await asyncio.sleep(3)

asyncio.run(main())
