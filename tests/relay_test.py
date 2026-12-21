"""手機轉送的平台端測試（不用板子）：platform/.venv/bin/python tests/relay_test.py"""
import json
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent / "platform"))
import relay  # noqa: E402

fails = 0


def check(name: str, ok: bool) -> None:
    global fails
    print(("✓ " if ok else "✗ 失敗：") + name)
    fails += not ok


k = relay.derive_key("abc")
check("金鑰 16 bytes，同一個權杖算出一樣的", len(k) == 16 and k == relay.derive_key("abc") and k != relay.derive_key("abd"))
pkt = relay.seal(k, b'{"x":1}')
check("加密後打得開", relay.open_packet(k, pkt) == b'{"x":1}')
bad = bytearray(pkt); bad[20] ^= 1
check("改一個 bit 就打不開", relay.open_packet(k, bytes(bad)) is None)
check("用別的權杖打不開", relay.open_packet(relay.derive_key("zzz"), pkt) is None)
check("看不到明文", b'"x"' not in pkt)

# 假的平台：記下寫進 oneM2M 的東西
posted, cmd = [], {"con": f"disarm {int(time.time() * 1000)}"}
def m2m(method, path, ty=None, body=None, origin="CAdmin"):
    if method == "GET":
        return SimpleNamespace(ok=True, json=lambda: {"m2m:cin": cmd})
    posted.append((path, json.loads(body["m2m:cin"]["con"]), origin))
    return SimpleNamespace(ok=True, status_code=201)
relay.svc = SimpleNamespace(m2m=m2m, NODE="ScootGuard-Node-01", CSE_TOKEN="abc")
relay.web = SimpleNamespace(is_online=lambda: False, node={"status": None})
relay.key = k
relay.MARKS = Path(tempfile.mkdtemp()) / "marks.json"   # 不動到真的記錄檔
relay.SIGHTINGS = relay.MARKS.parent / "sightings.json"

ev = {"k": "e", "b": 7, "n": 3, "e": {"type": "vibration", "level": 2, "seq": 3}}
out = relay.handle(relay.seal(k, json.dumps(ev).encode()))
rep = json.loads(relay.open_packet(k, out))
check("事件用節點身分寫進 events，標 via=relay", posted and posted[0][0].endswith("/events") and posted[0][1]["via"] == "relay" and posted[0][2] == "CScootGuardNode01")
check("回覆帶收到的編號和待執行的指令", rep["ack"] == 3 and rep["b"] == 7 and rep["c"] == cmd["con"])
relay.handle(relay.seal(k, json.dumps(ev).encode()))
check("同一筆事件被重送只寫一次", len([p for p in posted if p[0].endswith("/events")]) == 1)
check("驗證失敗回傳 None", relay.handle(bytes(bad)) is None)

st = {"k": "s", "b": 7, "n": 9, "s": {"armed": True}}
relay.handle(relay.seal(k, json.dumps(st).encode()))
check("車子沒有 Wi-Fi 時，轉送的狀態寫進 status", posted[-1][0].endswith("/status") and posted[-1][1]["via"] == "relay")
n = len(posted)
relay.handle(relay.seal(k, json.dumps({**st, "s": {"armed": False}}).encode()))
check("重放舊的狀態封包（編號沒變大）不會蓋掉狀態", len(posted) == n)
relay.web = SimpleNamespace(is_online=lambda: True, node={"status": {"armed": True}})
relay.handle(relay.seal(k, json.dumps({**st, "n": 10}).encode()))
check("車子自己有 Wi-Fi 時，不重複寫狀態", len(posted) == n)

old = relay.seal(k, json.dumps(ev).encode())
relay.handle(relay.seal(k, json.dumps({**ev, "n": 4}).encode()))
ne = len([p for p in posted if p[0].endswith("/events")])
rep = json.loads(relay.open_packet(k, relay.handle(old)))
check("重放更早的事件：不再寫入，但還是回確認", ne == 2 and len([p for p in posted if p[0].endswith("/events")]) == 2 and rep["ack"] == 3)
relay.MARKS.write_text(relay.MARKS.read_text())    # 模擬平台重開：記錄在檔案裡
check("平台重開後還記得（存檔）", not relay.fresh(7, "e", 4) and relay.fresh(7, "e", 5) and relay.fresh(8, "e", 0))
check("有了較新的開機後，舊開機的封包（被留著晚點送）一律不收", not relay.fresh(7, "s", 999) and not relay.fresh(7, "e", 999))

relay.LOGIN_CODE = "24681357"
relay.SESSIONS = relay.MARKS.parent / "s.json"   # 不動到真的登入記錄
for _ in range(5):
    relay.try_login("00000000", "1.1.1.1")
check("同一個來源輸錯 5 次會被鎖", relay.try_login(relay.LOGIN_CODE, "1.1.1.1")[0] == 429)
check("別的來源（車主）不受影響，碼對就能登入", relay.try_login(relay.LOGIN_CODE, "2.2.2.2")[0] == 200)

cmd["con"] = f"disarm {int(time.time() * 1000) - 700_000}"
rep = json.loads(relay.open_packet(k, relay.handle(relay.seal(k, json.dumps(st).encode()))))
check("超過 10 分鐘的指令不轉送", "c" not in rep)

# ── 被動轉送（藍牙廣播）──
import base64
b = relay.seal_beacon(k, 9, 1, bytes([1, 2, 3, 0]))
check("廣播封包 21 bytes，打得開", len(b) == 21 and relay.open_beacon(k, b) == (9, 1, bytes([1, 2, 3, 0])))
bb = bytearray(b); bb[10] ^= 1
check("廣播改一個 bit 就打不開", relay.open_beacon(k, bytes(bb)) is None)
check("別的權杖打不開廣播", relay.open_beacon(relay.derive_key("zzz"), b) is None)
relay.web = SimpleNamespace(is_online=lambda: False, node={"status": {"last_cmd": "1"}})
cmd["con"] = f"find {int(time.time() * 1000)}"
out = relay.handle_beacon({"p": base64.b64encode(b).decode(), "lat": 25.15, "lon": 121.77, "acc": 12})
check("聽到廣播：記下手機位置和車子狀態", relay.sighting.get("lat") == 25.15 and relay.sighting.get("armed") is True and relay.sighting.get("queued") == 2)
check("車子沒網路、有 2 筆事件：叫手機連過去（第一次收到是 fresh）", out == {"connect": True, "fresh": True})
nb = relay.seal_beacon(k, 9, 2, bytes([1 | 2, 0, 255, 0]))
check("車子自己有 Wi-Fi：不用連", relay.handle_beacon({"p": base64.b64encode(nb).decode()})["connect"] is False)
cmd["con"] = "find 1"
relay.web = SimpleNamespace(is_online=lambda: False, node={"status": {"last_cmd": "1"}})
nb = relay.seal_beacon(k, 9, 3, bytes([1, 0, 255, 0]))
check("沒事件、指令也已經做過：不用連", relay.handle_beacon({"p": base64.b64encode(nb).decode()})["connect"] is False)
cmd["con"] = f"find {int(time.time() * 1000)}"
nb = relay.seal_beacon(k, 9, 4, bytes([1, 0, 255, 0]))
check("有新指令還沒送到車子：叫手機連過去", relay.handle_beacon({"p": base64.b64encode(nb).decode()})["connect"] is True)
t = relay.sighting["t"]; relay.sighting["t"] = 0
relay.handle_beacon({"p": base64.b64encode(nb).decode(), "lat": 1, "lon": 1})
check("同一則廣播再聽到一次：不重複記錄（位置不被蓋掉）", relay.sighting["t"] == 0 and relay.sighting["lat"] == 25.15)
old = relay.seal_beacon(k, 3, 99, bytes([0, 0, 255, 0]))
check("舊開機的廣播（重放）：不記錄、不叫人連", relay.handle_beacon({"p": base64.b64encode(old).decode()}) == {"connect": False, "fresh": False} and relay.sighting["t"] == 0)
nb2 = relay.seal_beacon(k, 9, 50, bytes([1, 2, 255, 0]))
check("新廣播 fresh，同一則重播就不是（手機鑰匙只對 fresh 的配對）", relay.handle_beacon({"p": base64.b64encode(nb2).decode()})["fresh"] is True and relay.handle_beacon({"p": base64.b64encode(nb2).decode()})["fresh"] is False)
check("亂填的位置不採用", relay._num("abc", -90, 90) is None and relay._num(200, -90, 90) is None)

print("全部通過" if not fails else f"失敗 {fails} 項")
sys.exit(fails)
