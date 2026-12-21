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

print("全部通過" if not fails else f"失敗 {fails} 項")
sys.exit(fails)
