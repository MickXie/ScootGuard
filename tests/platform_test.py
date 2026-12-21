"""平台測試：不連網、不碰真的紀錄。執行：platform/.venv/bin/python tests/platform_test.py"""
import json
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "platform"))
import alert_service as a  # noqa: E402
import web_server as w  # noqa: E402

tmp = Path(tempfile.mkdtemp())
for m, k in ((a, "EVENT_LOG"), (w, "ALERTS"), (w, "TRACKS")):
    setattr(m, k, tmp / getattr(m, k).name)
w.svc, sent, fails = a, [], 0
real_send, a.tg_send = a.tg_send, lambda t: sent.append(t) or True
a.TG_TOKEN = a.tg_chat_id = ""


def check(name: str, ok: bool) -> None:
    global fails
    fails += not ok
    print("✓" if ok else "✗ 失敗：", name)


class Res:
    def __init__(self, code=200, body=None):
        self.status_code, self.ok, self.body = code, code < 400, body

    def json(self):
        if self.body is None:
            raise ValueError
        return self.body


def alarm(post, **ev) -> tuple[str, float, dict]:
    """用假的 DeepSeek 觸發一次警報，回傳通知、花的時間、網頁紀錄。"""
    a.deepseek_key, a.requests.post, a.llm_ok = "x" * 20, post, True
    sent.clear()
    e = {"id": str(time.time_ns()), "type": "vibration", "level": 2, "duration_s": 3.0, "bursts": 1, "tilt_deg": 2, "received_at": "2026-12-21 15:00:00", **ev}
    t = time.time()
    a.handle_event(e)
    return (sent[0] if len(sent) == 1 else ""), time.time() - t, w.load(w.ALERTS)[e["id"]]


def boom(exc):
    def f(*_, **__):
        raise exc
    return f


real_post, a.AI_WAIT_S = a.requests.post, 1
ok = {"choices": [{"message": {"content": "風險：中\n車子被搖晃，請去看看。"}}]}
text, _, rec = alarm(lambda *_, **__: Res(200, ok))
check("DeepSeek 正常：用 AI 寫的", text == "【風險中】車子被搖晃，請去看看。" and rec["by"] == "llm")
for name, post in {
    "連不上": boom(a.requests.ConnectionError()), "逾時錯誤": boom(a.requests.Timeout()), "金鑰無效 401": lambda *_, **__: Res(401),
    "餘額不足 402": lambda *_, **__: Res(402), "太多請求 429": lambda *_, **__: Res(429), "伺服器壞掉 500": lambda *_, **__: Res(500),
    "回的不是 JSON": lambda *_, **__: Res(200), "回空白": lambda *_, **__: Res(200, {"choices": [{"message": {"content": ""}}]}),
    "沒預期的程式錯誤": boom(RuntimeError("x")),
}.items():
    text, _, rec = alarm(post)
    check(f"DeepSeek {name}：改送固定範本", "連續搖晃約 3 秒" in text and rec["by"] == "template" and rec["ai"] is None)
text, took, rec = alarm(lambda *_, **__: time.sleep(4) or Res(200, ok))
check(f"DeepSeek 卡住不回：時限一到就送範本（{took:.1f} 秒）", "連續搖晃" in text and took < 1.5 and rec["by"] == "template")
for ev, want in (({"type": "tipover", "tilt_deg": 62}, "傾斜約 62 度"), ({"type": "moved"}, "100 公尺"), ({"type": "test"}, "測試警報"), ({"bursts": 3, "level": 3}, "30 秒內被搖晃 3 次"), ({"level": 4}, "立刻前往")):
    check(f"範本：{want}", want in alarm(boom(a.requests.ConnectionError()), **ev)[0])
alarm(boom(a.requests.ConnectionError())); a.llm_ok = False; hit = []; a.requests.post = lambda *_, **__: hit.append(1); sent.clear()
a.handle_event({"id": "known", "type": "vibration", "level": 2, "received_at": "2026-12-21 15:00:00"})
check("已知 AI 不能用：不再等它，直接送範本", len(sent) == 1 and not hit)
text, _, rec = alarm(lambda *_, **__: Res(200, {"choices": [{"message": {"content": "風險：低\n這是測試。"}}]}), type="test")
bad, _, _ = alarm(lambda *_, **__: Res(200, {"choices": [{"message": {"content": "風險：低\n這是測試，無實際風險。"}}]}), type="test")
check("測試警報：AI 內文提到風險就換範本", "風險" not in bad and "測試" in bad)
check("測試警報：標「測試」，不寫風險", text == "【測試】這是測試。" and rec["risk"] is None)
a.deepseek_key, a.llm, cli, a.CLAUDE_CLI = "", None, a.CLAUDE_CLI, "/nope"
e = {"id": "none", "type": "vibration", "level": 2, "received_at": "2026-12-21 15:00:00"}; sent.clear(); a.handle_event(e)
check("完全沒有設定 AI：一樣有通知", len(sent) == 1)

# Telegram 送出
a.TG_TOKEN = a.tg_chat_id = "1"; sleep, a.time.sleep = a.time.sleep, lambda s: None; tries = []
a.requests.post = lambda *_, **k: tries.append(k["json"]) or (Res(502) if len(tries) < 3 else Res())
check("Telegram 暫時失敗：會再試，第 3 次成功", real_send("x") and len(tries) == 3 and "上鎖" in str(tries[0]["reply_markup"]))

# Telegram 控制
cmds = []; w.node.update(cse=True, seen=time.time() + 99, status={"armed": True, "phone": "none", "last_cmd": ""})
def cmd(c):
    cmds.append(c); w.node["status"]["last_cmd"] = "7"; return 200, {"id": "7"}
w.send_command = cmd
check("Telegram「上鎖」：送指令並等車子回報", a.tg_control("上鎖", time.time()).startswith("已上鎖") and cmds == ["arm"])
check("一小時前傳的「解鎖」：不執行", "過期" in a.tg_control("解鎖", time.time() - 3600) and cmds == ["arm"])
check("聊天提到解鎖：不會誤觸", a.tg_control("昨天有解鎖嗎", time.time()) is None and cmds == ["arm"])
w.send_command = lambda c: (200, {"id": "8"})
check("車子沒回報：不會說成功", "沒有收到" in a.tg_control("/unlock", time.time()))
w.send_command = lambda c: (409, {"error": "車子現在沒有連線，指令送不到"})
check("車子離線：說明原因", "沒有連線" in a.tg_control("找車", time.time()))
check("現在狀況：不用 AI", "已上鎖" in a.tg_control("現在狀況", time.time()))

# 移動軌跡
CT = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S,%f")
def batch(ri, pts, tid="ab"):
    con = json.dumps({"type": "track", "id": tid, "pts": pts})
    a.m2m = lambda *_, **__: Res(200, {"m2m:cin": {"ri": ri, "ct": CT, "con": con}})
    w.poll_track()
batch("1", [[25.15, 121.77, 20], [25.151, 121.77, 10]]); batch("1", [[25.15, 121.77, 20]])
check("軌跡：同一批不重複收", len(w.last_track()) == 2)
batch("2", [[25.152, 121.77, 0], [999, 0, 0]])
check("軌跡：接在後面、時間遞增、丟掉不合理座標", [p[1] for p in w.last_track()] == [25.15, 25.151, 25.152])
w.node["track_ri"] = None; batch("2", [[25.152, 121.77, 0]])
check("軌跡：服務重開後不重複加", len(w.last_track()) == 3)

# 電量低通知（A4）
w.node["batt_warned"] = False
a.tg_send = lambda t: sent.append(t) or True
check("電量：沒接電池（沒有 batt）不通知", w.battery_check({"armed": True}) is None)
check("電量：50% 不通知", w.battery_check({"batt": 50}) is None)
check("電量：低於 20% 通知一次", "19%" in (w.battery_check({"batt": 19}) or "") and w.battery_check({"batt": 15}) is None)
w.battery_check({"batt": 25})
check("電量：只充到 25% 不重新通知", w.battery_check({"batt": 18}) is None)
w.battery_check({"batt": 35})
check("電量：充回 30% 以上，之後低電量會再通知", w.battery_check({"batt": 19}) is not None)

# 目擊紀錄串成軌跡
import relay as r  # noqa: E402
r.SIGHTINGS = tmp / "sightings.json"
t0 = 1_800_000_000
r.add_sighting(t0, 25.15, 121.77, 10)
check("目擊：同一個地方 10 分鐘內只記一筆", not r.add_sighting(t0 + 60, 25.15005, 121.77, 10))
check("目擊：移動超過 30 公尺就記", r.add_sighting(t0 + 90, 25.151, 121.77, 10))
check("目擊：同一個地方過了 10 分鐘再記", r.add_sighting(t0 + 800, 25.151, 121.77, 10))
check("目擊：照時間排序", [x[0] for x in r.load_sightings()] == [t0, t0 + 90, t0 + 800])
check("目擊：手機不動、GPS 飄 50 公尺（誤差 56 公尺）不算移動", not r.add_sighting(t0 + 820, 25.15145, 121.77, 56))

print(f"失敗 {fails} 項" if fails else "全部通過")
sys.exit(bool(fails))
