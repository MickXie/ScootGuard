"""ScootGuard 網頁後端：提供產品首頁、儀表板和 /api

資料全部來自 oneM2M IN-CSE（節點的 status）和警報服務的事件紀錄，沒有假資料。
只接受本機連線；網頁下的指令會寫進 oneM2M 的 commands container，由節點自己來拿。
"""

import json
import re
import mimetypes
import threading
import time
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

import relay

HERE = Path(__file__).parent
DIST = HERE.parent / "web" / "dist"
PORT = 8088
OFFLINE_AFTER = 12          # 節點每 2 秒回報，12 秒沒消息就當作離線
COMMANDS = {"find", "arm", "disarm", "test", "pair", "unpair", "auto_on", "auto_off", "net_off", "net_on"} | {f"{k}_{i}" for k in ("sens", "vol", "style") for i in range(3)}
INTERNAL = {"night_0", "night_1"}      # 只有後端自己能下，網頁不能
OTA_CMD = re.compile(r"ota:[0-9a-f]{64}:\d{6,7}")   # 遠端更新，由 /api/ota 產生
ALERTS, REVIEWS, UPTIME = HERE / "alerts.json", HERE / "reviews.json", HERE / "uptime.json"
TUNED = HERE / "tuned.json"
PLACE = HERE / "place.json"            # 最後一次定位的位置，車子重開機或離線後還找得到
TRACKS = HERE / "tracks.json"          # 移動軌跡：{編號: [[時間, 緯度, 經度], …]}

svc = None                  # alert_service 模組，由 start() 傳入
lock = threading.Lock()
node: dict = {"ri": None, "seen": 0.0, "status": None, "cse": False}
trace: deque = deque(maxlen=240)   # (時間, 0.5 秒內的最大搖晃幅度 g, 傾斜角)


def load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def store(path: Path, key: str, value) -> None:
    with lock:
        d = load(path)
        d[key] = value
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def event_id(ev: dict) -> str:
    return ev.get("id") or f"{ev.get('received_at', '')}#{ev.get('seq', '')}"


def record_alert(ev: dict, text: str, by: str, notified: bool, risk: str | None, why: list[str], ai: str | None = None) -> None:
    store(ALERTS, event_id(ev), {"text": text, "by": by, "notified": notified, "risk": risk, "why": why, "ai": ai if by == "llm" else None})


def tune_from_reviews() -> str | None:
    """每累積 2 筆搖晃誤報，就把靈敏度調低一級；用過的不重複算。"""
    if not is_online() or not (node["status"] or {}).get("sens"):
        return None                               # 離線，或已經是最低
    kinds = {event_id(e): e.get("type") for e in svc.recent_events(500)}
    used = load(TUNED)
    fresh = [i for i, s in load(REVIEWS).items() if s == "false_alarm" and kinds.get(i) == "vibration" and i not in used]
    if len(fresh) < 2:
        return None
    to = node["status"]["sens"] - 1
    if send_command(f"sens_{to}")[0] != 200:
        return None
    for i in fresh:
        store(TUNED, i, True)
    return ["低", "中", "高"][to]


def night_loop() -> None:
    """22:00 到 6:00 告訴車子現在是夜間，音量最多到「中」；車子重開機後會重新通知。"""
    while True:
        h = datetime.now().hour
        want = h >= 22 or h < 6
        try:
            if is_online() and node["status"].get("night", want) != want:
                send_command(f"night_{int(want)}")
        except requests.RequestException:
            pass
        time.sleep(20)


# ---------------- 讀節點狀態 ----------------
def made_at(cin: dict) -> float:
    return datetime.strptime(cin["ct"].split(",")[0], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc).timestamp()


_reader: list = []


def reader() -> str:
    """儀表板用車主 App（Owner-App）的身分讀狀態和位置，由 ACP 決定能不能讀。
    第一次讀不到（例如舊的 CSE 資料庫還沒套用新的 ACP）就改用管理者身分，儀表板不會因此斷線。"""
    if not _reader:
        r = svc.m2m("GET", f"/cse-in/{svc.NODE}/status/la", origin=svc.OWNER)
        _reader.append(svc.OWNER if r.status_code in (200, 404) else "CAdmin")
        print(f"[oneM2M] 儀表板讀取身分：{'Owner-App（ACP 允許讀取）' if _reader[0] == svc.OWNER else f'管理者（Owner-App 被拒絕：{r.status_code}）'}")
    return _reader[0]


def poll_track() -> None:
    """讀 location container 最新一筆；節點每 10 秒最多送一批，每批的點附有「幾秒前」。"""
    r = svc.m2m("GET", f"/cse-in/{svc.NODE}/location/la", origin=reader())
    cin = r.json().get("m2m:cin") if r.ok else None
    if not cin or cin["ri"] == node.get("track_ri"):
        return
    node["track_ri"] = cin["ri"]
    con = json.loads(cin["con"])
    if con.get("type") != "track":
        return
    t0, old = made_at(cin), load(TRACKS).get(str(con["id"]), [])
    new = [[round(t0 - age), lat, lon] for lat, lon, age in con["pts"] if abs(lat) <= 90 and abs(lon) <= 180]
    fresh = [p for p in new if not old or p[0] > old[-1][0]]          # 服務重開時不會重複加
    if fresh:
        store(TRACKS, str(con["id"]), old + fresh)


PHONE_PLACE_MAX_S, PHONE_PLACE_MAX_ACC = 30 * 60, 100


def phone_place() -> dict | None:
    """車上 GPS 沒定位時的代替位置：最近 30 分鐘內聽到車子的那支手機，它自己的 GPS 位置（誤差 100 公尺內）。
    手機聽得到車子的藍牙，代表車子在它 10–30 公尺內。網頁和 Telegram 都會寫清楚是「附近手機的位置」。"""
    s = relay.sighting
    if s.get("lat") is None or time.time() - s.get("loc_t", 0) > PHONE_PLACE_MAX_S or (s.get("acc") or 0) > PHONE_PLACE_MAX_ACC:
        return None
    return {"lat": s["lat"], "lon": s["lon"], "at": round(s["loc_t"]), "live": False, "src": "phone", "acc": round(s.get("acc") or 0)}


def place(st: dict | None) -> dict | None:
    p, ph = load(PLACE), phone_place()
    if p and not (ph and ph["at"] > p["at"]):         # 車上 GPS 的位置比較新，就用車上的
        return {**p, "live": bool(is_online() and st and st.get("gps_fix")), "src": "gps"}
    return ph


def last_track_item() -> tuple:
    """最新的一條軌跡：(編號, 軌跡)；沒有就是 (None, None)"""
    tracks = [(k, t) for k, t in load(TRACKS).items() if t]
    return max(tracks, key=lambda kt: kt[1][-1][0]) if tracks else (None, None)


def last_track() -> list | None:
    return last_track_item()[1]


def poll_loop() -> None:
    hour_done, turn = None, 0
    while True:
        try:
            turn += 1
            if turn % 3 == 0:
                poll_track()
            r = svc.m2m("GET", f"/cse-in/{svc.NODE}/status/la", origin=reader())
            node["cse"] = True
            cin = r.json().get("m2m:cin") if r.ok else None
            if cin and cin["ri"] != node["ri"]:
                made = made_at(cin)
                st = json.loads(cin["con"])
                now = time.time()
                # 服務剛啟動時讀到的可能是很久以前的狀態，用建立時間判斷
                node.update(ri=cin["ri"], seen=min(now, made + 1), status=st)
                if now - made < OFFLINE_AFTER:
                    battery_check(st)
                if st.get("gps_fix") and svc.map_link(st):
                    PLACE.write_text(json.dumps({"lat": st["lat"], "lon": st["lon"], "at": round(made)}))
                if now - made < OFFLINE_AFTER:
                    mot = st.get("mot") or []
                    for i, v in enumerate(mot):
                        trace.append((now - (len(mot) - 1 - i) * 0.5, v, st.get("tilt_deg", -1)))
                    d = datetime.now()
                    if (d.date(), d.hour) != hour_done:
                        hour_done = (d.date(), d.hour)
                        day = d.strftime("%Y-%m-%d")
                        store(UPTIME, day, sorted(set(load(UPTIME).get(day, [])) | {d.hour}))
        except requests.RequestException:
            node["cse"] = False
        except (KeyError, ValueError):
            pass
        time.sleep(1)


BATT_LOW, BATT_OK = 20, 30     # 低於 20% 通知一次；充回 30% 以上才會再通知


def battery_check(st: dict) -> str | None:
    """提案的替代流程 A4：電量低於 20% 時通知車主充電。只有接了 18650 電池（韌體設 BATT_PIN）才有 batt。
    回傳送出的通知文字（測試用）。"""
    b = st.get("batt")
    if not isinstance(b, (int, float)):
        return None
    if b >= BATT_OK:
        node["batt_warned"] = False
    if b >= BATT_LOW or node.get("batt_warned"):
        return None
    node["batt_warned"] = True
    text = f"ScootGuard：車上電池剩 {int(b)}%，請記得充電，免得停車時沒電、防盜停止。"
    threading.Thread(target=svc.tg_send, args=(text,), daemon=True).start()
    print(f"[電量] {text}")
    return text


def is_online() -> bool:
    return node["cse"] and node["status"] is not None and time.time() - node["seen"] < OFFLINE_AFTER


def link() -> str | None:
    """車子現在靠什麼連到平台。只要還有資料進來就不算離線，兩條路都斷才是 None。
    wifi：車子自己用 Wi-Fi 回報；relay：手機連上車子轉送狀態；phone：沒連上，但 2 分鐘內有 App 聽到車子的廣播。"""
    if is_online():
        return "relay" if (node["status"] or {}).get("via") == "relay" else "wifi"
    return "phone" if relay.phone_near() else None


def state() -> dict:
    now, st, ln = time.time(), node["status"], link()
    if ln == "phone" and st:            # 只有廣播時，上鎖狀態以廣播為準（比最後一次完整回報新）
        st = {**st, "armed": relay.sighting.get("armed", st.get("armed")), "queued": relay.sighting.get("queued", 0), "via": "relay"}
    return {
        "platform": node["cse"], "online": ln is not None, "link": ln,
        "age_s": round(now - node["seen"], 1) if st else None,
        "status": st, "map": svc.map_link(st), "place": place(st),
        "trace": [[round(t - now, 2), v, tilt] for t, v, tilt in list(trace) if now - t < 60],
        "llm": svc.ai_name(), "llm_ok": svc.llm_ok, "llm_note": svc.llm_note,
        "keys": {"deepseek": bool(svc.deepseek_key), "anthropic": svc.llm is not None, "telegram": bool(svc.TG_TOKEN)},   # 只說有沒有填，不回傳內容
        "tg_bind": svc.tg_bind(),
        "telegram": bool(svc.TG_TOKEN and svc.tg_chat_id),
        "phone": {"code": relay.LOGIN_CODE, "apk": relay.APK.is_file()},
        "relay": {"url": relay.relay_url(), "ago_s": round(now - relay.stats["last"]) if relay.stats["last"] else None, "count": relay.stats["count"]},
        "fw": relay.fw_info(),
        "phone_near": relay.phone_near(),
        "sighting": {**relay.sighting, "ago_s": round(now - relay.sighting["t"])} if relay.sighting else None,
    }


def events() -> dict:
    alerts, reviews = load(ALERTS), load(REVIEWS)
    out = []
    for ev in svc.recent_events(500):
        i = event_id(ev)
        out.append({**ev, "id": i, "map": svc.map_link(ev), "alert": alerts.get(i), "review": reviews.get(i, "pending")})
    return {"events": out[::-1], "uptime": load(UPTIME), "track": last_track(), "track_demo": str(last_track_item()[0] or "").startswith("demo"), "sightings": relay.load_sightings()[-200:]}


def latest_alerts() -> dict:
    """給手機 App 跳系統通知：最新 5 筆警報（不含示範資料），由舊到新。App 每 5 秒問一次，所以要小。
    text 是 None 代表 AI 還在寫（最多 4 秒），App 會等下一次再問。"""
    alerts, now = load(ALERTS), time.time()
    out = []
    for ev in svc.recent_events(30):
        if ev.get("demo") or ev.get("level", 0) < 2:
            continue
        i = event_id(ev)
        try:
            age = now - datetime.strptime(ev["received_at"], "%Y-%m-%d %H:%M:%S").timestamp()
        except (KeyError, ValueError):
            age = 0
        al = alerts.get(i) or {}
        out.append({"id": i, "type": ev.get("type"), "level": ev.get("level"), "text": al.get("text"),
                    "risk": al.get("risk"), "age_s": round(age)})
    return {"alerts": out[-5:]}


def send_command(cmd: str) -> tuple[int, dict]:
    if cmd not in COMMANDS | INTERNAL and not OTA_CMD.fullmatch(cmd):
        return 400, {"error": "不認得的指令"}
    if link() is None:
        return 409, {"error": "車子現在沒有連線（Wi-Fi 和手機轉送都沒有），指令送不到"}
    cid = str(time.time_ns() // 1_000_000)
    r = svc.m2m("POST", f"/cse-in/{svc.NODE}/commands", 4, {"m2m:cin": {"con": f"{cmd} {cid}"}})
    return (200, {"id": cid}) if r.ok else (502, {"error": f"平台沒有收下指令（{r.status_code}）"})


class Web(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def local(self) -> bool:
        """擋掉別的網站借瀏覽器打進來的請求。"""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        origin = self.headers.get("Origin")
        return host in ("127.0.0.1", "localhost") and origin in (None, f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")

    def reply(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def js(self, obj, code: int = 200) -> None:
        self.reply(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        if not self.local():
            return self.js({"error": "只接受本機連線"}, 403)
        path = self.path.split("?")[0]
        if path == "/api/state":
            return self.js(state())
        if path == "/api/events":
            return self.js(events())
        if path == "/api/latest":
            return self.js(latest_alerts())
        name = {"/": "index.html", "/app": "app.html", "/app/": "app.html"}.get(path, path.lstrip("/"))
        f = (DIST / name).resolve()
        if not f.is_relative_to(DIST.resolve()) or not f.is_file():
            return self.reply(404, "找不到這個頁面。網頁還沒建置的話，請在 web/ 執行 npm install && npm run build".encode(), "text/plain; charset=utf-8")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/"):
            ctype += "; charset=utf-8"
        self.reply(200, f.read_bytes(), ctype, "max-age=31536000, immutable" if "/assets/" in path else "no-cache")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(min(n, 20000))
        if not self.local() or not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.js({"error": "只接受本機連線"}, 403)
        try:
            b = json.loads(raw or b"{}")
            if self.path == "/api/command":
                cmd = str(b.get("cmd"))
                code, out = send_command(cmd if cmd in COMMANDS else "")
                return self.js(out, code)
            if self.path == "/api/review" and b.get("status") in ("confirmed", "false_alarm", "pending"):
                store(REVIEWS, str(b["id"]), b["status"])
                return self.js({"ok": True, "tuned": tune_from_reviews()})
            if self.path == "/api/key" and b.get("name") in svc.SECRETS and isinstance(b.get("value"), str):
                problem = svc.set_secret(b["name"], b["value"].strip())
                return self.js({"error": problem} if problem else {"ok": True}, 400 if problem else 200)
            if self.path == "/api/ota":
                fw = relay.fw_info()
                if not fw:
                    return self.js({"error": "還沒有新韌體：先執行 ./flash.sh --ota"}, 409)
                code, out = send_command(f"ota:{fw['sha256']}:{fw['size']}")
                return self.js(out, code)
            if self.path == "/api/telegram_test":
                sent = svc.tg_send("ScootGuard 測試訊息：Telegram 推播正常。")
                return self.js({"ok": True} if sent else {"error": "沒有送出，請確認已經綁定"}, 200 if sent else 502)
            if self.path == "/api/ask" and str(b.get("q", "")).strip():
                return self.js(svc.answer(str(b["q"]).strip()[:500]))
        except requests.RequestException:
            return self.js({"error": "平台沒有回應"}, 502)
        except (ValueError, KeyError, AttributeError):
            pass
        self.js({"error": "請求內容不正確"}, 400)

    def log_message(self, *args):
        pass


def start(service) -> None:
    global svc
    svc = service
    threading.Thread(target=poll_loop, daemon=True).start()
    threading.Thread(target=night_loop, daemon=True).start()
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", PORT), Web).serve_forever, daemon=True).start()
    print(f"[網頁] 首頁 http://127.0.0.1:{PORT}　儀表板 http://127.0.0.1:{PORT}/app")
