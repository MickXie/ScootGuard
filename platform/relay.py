"""手機轉送與遠端更新

手機轉送（127.0.0.1:8091，由 start.sh 的 Cloudflare 臨時通道對外）：
  GET  /           「幫忙轉送」網頁（web/relay.html 建置後的 dist/relay.html），任何人用 Android Chrome 打開，透過藍牙連上車子
  POST /api/relay  手機把車子的加密封包送上來，回傳加密的回覆（收到第幾筆＋待執行的指令），手機再寫回車子
  封包格式和金鑰跟 ScootGuard_Node/relay_crypto.h 一樣。手機看不到內容，也改不了。
  驗證通過的事件和狀態，用節點的身分寫進 oneM2M，後面的 AI、Telegram、網頁都照原本的流程，只多一個 "via": "relay"。

遠端更新（0.0.0.0:8092，只在同一個 Wi-Fi）：
  GET /fw.bin  車子下載新韌體，要帶平台權杖。韌體裡有 Wi-Fi 密碼，所以不能公開。
"""

import base64
import hashlib
import json
import math
import mimetypes
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HERE = Path(__file__).parent
DIST = HERE.parent / "web" / "dist"          # 轉送網頁由 npm run build 產生（web/relay.html）
FW = HERE / "ota" / "fw.bin"
APK = HERE.parent / "android" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"   # cd android && ./gradlew assembleDebug
URL_FILE = HERE / ".relay_url"          # start.sh 把 Cloudflare 通道的網址寫在這裡
RELAY_PORT, OTA_PORT = 8091, 8092

# ── 手機開儀表板：登入碼 ───────────────────────────────────────
# 登入碼存在 .login_code（不 commit），平台重開也不變，手機不用重掃。
# 只印在電腦終端機和電腦上的儀表板。要換新的：刪掉 .login_code 再重開平台。
# 登入後給手機一個 30 天的 cookie；cookie 只存雜湊在 .phone_sessions.json。
CODE_FILE = HERE / ".login_code"


def _login_code() -> str:
    try:
        c = CODE_FILE.read_text().strip()
        if re.fullmatch(r"\d{8}", c):
            return c
    except OSError:
        pass
    c = f"{secrets.randbelow(10**8):08d}"
    CODE_FILE.write_text(c)
    CODE_FILE.chmod(0o600)
    return c


LOGIN_CODE = _login_code()
SESSIONS = HERE / ".phone_sessions.json"
SESSION_DAYS, MAX_FAILS, LOCK_S = 30, 5, 600
login_fails: dict = {}                  # 來源 IP → {"n": 錯幾次, "until": 鎖到幾點}；"*" 是全部加總
GLOBAL_FAILS = 50                       # 全部來源 10 分鐘內錯 50 次才全鎖（防大量 IP 一起猜）
_slock = threading.Lock()


def _h(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def _load_sessions() -> dict:
    try:
        d = json.loads(SESSIONS.read_text())
        return {k: v for k, v in d.items() if v > time.time()}
    except (OSError, ValueError):
        return {}


def try_login(code: str, ip: str = "?") -> tuple[int, dict, str | None]:
    """回傳（HTTP 狀態, 回應, 新 cookie 權杖或 None）。
    同一個來源輸錯 5 次鎖那個來源 10 分鐘；別人亂猜不會把車主鎖在外面。"""
    now = time.time()
    with _slock:
        for k in [k for k, v in login_fails.items() if v["until"] < now and now - v.get("t", now) > LOCK_S]:
            del login_fails[k]
        for who in (ip, "*"):
            f = login_fails.get(who)
            if f and now < f["until"]:
                return 429, {"error": f"輸錯太多次，請 {int(f['until'] - now) // 60 + 1} 分鐘後再試"}, None
        if not secrets.compare_digest(str(code), LOGIN_CODE):
            for who, limit in ((ip, MAX_FAILS), ("*", GLOBAL_FAILS)):
                f = login_fails.setdefault(who, {"n": 0, "until": 0.0, "t": now})
                if now - f["t"] > LOCK_S:
                    f.update(n=0, t=now)
                f["n"] += 1
                if f["n"] >= limit:
                    f.update(n=0, until=now + LOCK_S, t=now)
                    print(f"[手機] 登入碼輸錯太多次，鎖 10 分鐘（{'全部' if who == '*' else '一個來源'}）")
            return 401, {"error": "登入碼不對"}, None
        login_fails.pop(ip, None)
        tok = secrets.token_urlsafe(32)
        s = _load_sessions()
        s[_h(tok)] = now + SESSION_DAYS * 86400
        SESSIONS.write_text(json.dumps(s))
        os.chmod(SESSIONS, 0o600)
    print("[手機] 一支手機登入了儀表板")
    return 200, {"ok": True}, tok


def session_ok(cookie_header: str | None) -> bool:
    for part in (cookie_header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == "sg_s" and v:
            return _load_sessions().get(_h(v), 0) > time.time()
    return False
AAD = b"SG1"
CMD_MAX_AGE_S = 600                      # 超過 10 分鐘的指令不再轉送，免得很久以後才突然執行

svc = None
web = None
key = b""
# 防重放：每次開機的「事件」和「狀態」各記最大編號，存檔（平台重開也記得）。
# 編號不比它大的封包：事件只回確認不再寫入，狀態直接忽略。
MARKS = HERE / ".relay_marks.json"
_mlock = threading.Lock()


def _marks() -> dict:
    try:
        return json.loads(MARKS.read_text())
    except (OSError, ValueError):
        return {}


def fresh(boot: int, kind: str, n: int) -> bool:
    """開機編號不能比看過最新的還舊；n 要比這次開機、這一類封包看過的都大，才算新的。"""
    with _mlock:
        m = _marks()
        if boot < m.get("max_boot", 0):  # 舊開機的封包（被人留著晚點才送）一律不收
            return False
        k = f"{boot}:{kind}"
        if n <= m.get(k, -1):
            return False
        m["max_boot"] = max(boot, m.get("max_boot", 0))
        m[k] = n
        for old in [x for x in m if x != "max_boot" and int(x.split(":")[0]) < m["max_boot"]]:
            del m[old]                  # 舊開機已經全部拒收，不用再記
        MARKS.write_text(json.dumps(m))
        return True
stats = {"last": 0.0, "count": 0}        # 最後一次有手機轉送的時間、總共轉送幾筆


def derive_key(token: str) -> bytes:
    return hashlib.sha256(f"ScootGuard relay v1|{token}".encode()).digest()[:16]


def seal(k: bytes, plain: bytes) -> bytes:
    nonce = os.urandom(12)
    return b"\x01" + nonce + AESGCM(k).encrypt(nonce, plain, AAD)


def open_packet(k: bytes, pkt: bytes) -> bytes | None:
    if len(pkt) < 30 or pkt[0] != 1:
        return None
    try:
        return AESGCM(k).decrypt(pkt[1:13], pkt[13:], AAD)
    except Exception:          # 驗證失敗（被改過、用錯金鑰）
        return None


def pending_command() -> str | None:
    """commands container 最新一筆；太舊的不送。"""
    r = svc.m2m("GET", f"/cse-in/{svc.NODE}/commands/la")
    if not r.ok:
        return None
    con = r.json()["m2m:cin"]["con"]
    m = re.fullmatch(r"(\S+) (\d{10,16})", con)
    if not m or time.time() - int(m.group(2)) / 1000 > CMD_MAX_AGE_S:
        return None
    return con


def phone_near() -> bool:
    """2 分鐘內有裝 App 的手機聽到車子：車子沒 Wi-Fi 也能靠那支手機把指令帶過去。"""
    return bool(sighting) and time.time() - sighting["t"] < 120


def handle(pkt: bytes) -> bytes | None:
    """收到手機轉來的封包；回傳要寫回車子的封包，驗證失敗回傳 None。"""
    return handle_more(pkt)[0]


def handle_more(pkt: bytes) -> tuple[bytes | None, bool]:
    """同 handle，另外回傳「還要不要繼續轉」：還有事件、或指令車子還沒做，App 就不要斷開。"""
    plain = open_packet(key, pkt)
    if plain is None:
        return None, False
    msg = json.loads(plain)
    boot, n, kind = int(msg["b"]), int(msg["n"]), msg["k"]
    reply = {"b": boot}
    now = time.time()
    if kind == "e":
        if fresh(boot, "e", n):
            ev = {**msg["e"], "via": "relay"}
            r = svc.m2m("POST", f"/cse-in/{svc.NODE}/events", 4, {"m2m:cin": {"con": json.dumps(ev, ensure_ascii=False)}}, origin="CScootGuardNode01")
            if not r.ok:
                with _mlock:            # 沒寫進去：撤回記號，讓手機下次重送
                    m = _marks(); m[f"{boot}:e"] = n - 1; MARKS.write_text(json.dumps(m))
                raise RuntimeError(f"oneM2M {r.status_code}")
            print(f"[轉送] 手機送來一筆事件：{ev.get('type')}")
        reply["ack"] = n                # 重送的舊事件也回確認，車子才會從佇列拿掉
    elif kind == "s":
        # 車子自己有網路時，狀態已經用 Wi-Fi 送了，不重複寫；舊的狀態封包（重放）不寫
        if fresh(boot, "s", n) and not (web.is_online() and (web.node["status"] or {}).get("via") != "relay"):
            st = {**msg["s"], "via": "relay"}
            svc.m2m("POST", f"/cse-in/{svc.NODE}/status", 4, {"m2m:cin": {"con": json.dumps(st, ensure_ascii=False)}}, origin="CScootGuardNode01")
    stats["last"], stats["count"] = now, stats["count"] + 1
    more = kind == "e"                  # 送來的是事件：佇列可能還有
    if cmd := pending_command():
        reply["c"] = cmd
        if kind == "s" and str(msg["s"].get("last_cmd", "")) != cmd.split(" ")[1]:
            more = True                 # 指令剛帶過去，等車子回報做完
    return seal(key, json.dumps(reply, separators=(",", ":")).encode()), more


# ── 被動轉送（像 AirTag）────────────────────────────────────────
# 車子把 21 bytes 的加密小封包放在藍牙廣播；App 在背景聽到，連同手機位置送來 /api/beacon。
# 格式見 ScootGuard_Node/relay_crypto.h 的 beacon()。
BEACON_LEN = 21
sighting: dict = {}                     # 最後一次有手機看到車子：時間、手機位置、車子回報的旗標
beacon_stats = {"count": 0}

# 目擊紀錄：每次有手機在新的地方看到車子，就記一筆 [時間, 緯度, 經度, 誤差公尺]，串起來就是車子被移走的路線。
# 同一個地方（30 公尺內）10 分鐘只記一筆，最多留 500 筆。示範資料多一個第 5 欄 "demo"（tools/demo_data.py）。
SIGHTINGS = HERE / "sightings.json"
SIGHT_KEEP, SIGHT_SAME_M, SIGHT_SAME_S = 500, 30, 600


def meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(h))


def load_sightings() -> list:
    try:
        d = json.loads(SIGHTINGS.read_text())
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def add_sighting(t: float, lat: float, lon: float, acc: float | None) -> bool:
    """記一筆目擊；和上一筆是同一個地方、又不到 10 分鐘就不記。回傳有沒有記。"""
    with _mlock:
        rows = load_sightings()
        real = [r for r in rows if len(r) < 5]
        # 同一個地方：距離在 30 公尺內，或在兩次定位的誤差範圍內（手機放著不動，GPS 也會飄幾十公尺，不能當成車子在移動）
        same = max(SIGHT_SAME_M, acc or 0, (real[-1][3] or 0) if real else 0)
        if real and t - real[-1][0] < SIGHT_SAME_S and meters((real[-1][1], real[-1][2]), (lat, lon)) < same:
            return False
        rows.append([round(t), round(lat, 6), round(lon, 6), round(acc) if acc is not None else None])
        rows.sort(key=lambda r: r[0])
        tmp = SIGHTINGS.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows[-SIGHT_KEEP:]))
        tmp.replace(SIGHTINGS)
        return True


def open_beacon(k: bytes, data: bytes) -> tuple[int, int, bytes] | None:
    """驗證並解開廣播封包，回傳（開機編號, 計數, 4 bytes 明文）；不對就回傳 None。"""
    if len(data) != BEACON_LEN or data[0] != 2:
        return None
    nonce = b"SGB\0" + data[1:9]
    try:
        d = Cipher(algorithms.AES(k), modes.GCM(nonce, data[13:21], min_tag_length=8)).decryptor()
        d.authenticate_additional_data(b"SGB")
        plain = d.update(data[9:13]) + d.finalize()
    except (InvalidTag, ValueError):
        return None
    return int.from_bytes(data[1:5], "little"), int.from_bytes(data[5:9], "little"), plain


def seal_beacon(k: bytes, boot: int, ctr: int, plain: bytes) -> bytes:
    """產生和車子一樣的廣播封包（測試用）。"""
    head = bytes([2]) + boot.to_bytes(4, "little") + ctr.to_bytes(4, "little")
    e = Cipher(algorithms.AES(k), modes.GCM(b"SGB\0" + head[1:])).encryptor()
    e.authenticate_additional_data(b"SGB")
    ct = e.update(plain) + e.finalize()
    return head + ct + e.tag[:8]


def _num(v, lo: float, hi: float) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if lo <= x <= hi else None


def handle_beacon(body: dict) -> dict | None:
    """收到 App 轉來的廣播。回傳 {"connect": 要不要連過去}；驗證失敗回傳 None。"""
    got = open_beacon(key, base64.b64decode(str(body.get("p", "")), validate=True))
    if got is None:
        return None
    boot, ctr, plain = got
    flags, queued, mins = plain[0], plain[1], plain[2]
    with _mlock:
        newest = _marks().get("max_boot", 0)
    if boot < newest:                       # 舊開機的廣播（被錄下來重放）：不記錄、不叫人連
        return {"connect": False, "fresh": False}
    # new = 這次開機第一次收到的廣播。App 只對 new 的發送者做手機鑰匙配對：錄下來重播的一定不是 new
    if new := fresh(boot, "b", ctr):        # 同一則廣播會被聽到很多次，只記第一次
        beacon_stats["count"] += 1
        lat, lon = _num(body.get("lat"), -90, 90), _num(body.get("lon"), -180, 180)
        sighting.update(t=time.time(), armed=bool(flags & 1), wifi=bool(flags & 2), net_off=bool(flags & 4),
                        alarm=bool(flags & 8), queued=queued, mins=None if mins == 255 else mins)
        rssi = _num(body.get("rssi"), -127, 0)
        if rssi is not None:
            sighting["rssi"] = round(rssi)
        if lat is not None and lon is not None:   # 這支手機沒給位置時，保留上一次的位置
            acc = _num(body.get("acc"), 0, 100000)
            sighting.update(lat=lat, lon=lon, acc=acc, loc_t=time.time())
            if acc is None or acc <= 200:         # 誤差太大的位置不放進軌跡
                add_sighting(time.time(), lat, lon, acc)
    # 車子自己連得到平台就不用麻煩手機；連不到時，有事件要送或有指令還沒到才叫手機連過去
    if flags & 2:
        return {"connect": False, "fresh": new}
    cmd = pending_command()
    done = str((web.node["status"] or {}).get("last_cmd", ""))
    return {"connect": bool(queued) or bool(cmd and cmd.split(" ")[1] != done), "fresh": new}


def relay_url() -> str | None:
    try:
        return URL_FILE.read_text().strip() or None
    except OSError:
        return None


_fw_cache: dict = {}


def fw_info() -> dict | None:
    """等著被遠端更新的韌體；網頁每秒都會問，所以檔案沒變就不重算雜湊。"""
    if not FW.is_file():
        return None
    mt = FW.stat().st_mtime
    if _fw_cache.get("mtime") != mt:
        data = FW.read_bytes()
        _fw_cache.update(mtime=mt, info={"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "built": round(mt)})
    return _fw_cache["info"]


class RelayWeb(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def reply(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def file(self, name: str) -> None:
        f = (DIST / name).resolve()
        if not f.is_relative_to(DIST.resolve()) or not f.is_file():
            return self.reply(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        self.reply(200, f.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))

    def authed(self) -> bool:
        return session_ok(self.headers.get("Cookie"))

    def same_site(self) -> bool:
        """POST 只接受從同一個網址發出的（擋別的網站借手機瀏覽器送指令）。"""
        origin = self.headers.get("Origin")
        return origin is None or origin == f"https://{self.headers.get('Host', '')}"

    def to_dashboard(self, method: str, body: bytes = b"") -> None:
        """登入過的手機：把儀表板 API 轉給本機 8088。"""
        try:
            r = requests.request(method, f"http://127.0.0.1:{web.PORT}{self.path}", data=body or None, timeout=60,
                                 headers={"Content-Type": "application/json"} if method == "POST" else {})
            self.reply(r.status_code, r.content, r.headers.get("Content-Type", "application/json"))
        except requests.RequestException:
            self.reply(502, json.dumps({"error": "平台沒有回應"}).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        # 不用登入：轉送網頁、登入頁、/assets/。其他（儀表板、API）要先登入。
        path = self.path.split("?")[0]
        ok = self.authed()
        if path == "/relay" or (path == "/" and not ok):
            return self.file("relay.html")
        if path == "/login":
            return self.file("login.html")
        if path == "/scootguard.apk" and APK.is_file():
            # App 安裝檔不用登入就能下載：裡面沒有密碼或網址（網址是掃 QR code 才給的）
            return self.reply(200, APK.read_bytes(), "application/vnd.android.package-archive",
                              {"Content-Disposition": 'attachment; filename="ScootGuard.apk"'})
        if path.startswith("/assets/"):
            return self.file(path.lstrip("/"))
        if not ok:
            if path.startswith("/api/"):
                return self.reply(401, json.dumps({"error": "請先登入"}).encode(), "application/json; charset=utf-8")
            return self.reply(302, b"", "text/plain", {"Location": "/login"})
        if path in ("/", "/app", "/app/"):
            return self.file("index.html" if path == "/" else "app.html")
        if path in ("/api/state", "/api/events", "/api/latest"):
            return self.to_dashboard("GET")
        self.reply(404, b"not found", "text/plain")

    def do_POST(self):
        # 先把 body 整個讀掉：不讀的話，keep-alive 連線會把剩下的 body 當成下一個請求
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20000:
            self.close_connection = True
            return self.reply(413, b"{}", "application/json")
        body = self.rfile.read(n)
        if self.path == "/api/login" and n < 200 and self.same_site():
            try:
                # 經 Cloudflare 來的請求，真實來源在 CF-Connecting-IP（Cloudflare 會覆寫，外人改不了）
                ip = self.headers.get("CF-Connecting-IP") or self.client_address[0]
                code, out, tok = try_login(str(json.loads(body).get("code", "")), ip)
            except ValueError:
                code, out, tok = 400, {"error": "請求內容不正確"}, None
            extra = {"Set-Cookie": f"sg_s={tok}; Max-Age={SESSION_DAYS * 86400}; Path=/; HttpOnly; Secure; SameSite=Strict"} if tok else None
            return self.reply(code, json.dumps(out, ensure_ascii=False).encode(), "application/json; charset=utf-8", extra)
        if self.path.startswith("/api/") and self.path not in ("/api/relay", "/api/beacon"):
            if not self.authed() or not self.same_site():
                return self.reply(401, json.dumps({"error": "請先登入"}).encode(), "application/json; charset=utf-8")
            return self.to_dashboard("POST", body)
        if self.path == "/api/beacon" and n < 1000:
            try:
                out = handle_beacon(json.loads(body))
            except Exception as e:          # App 送來的東西不可信，任何錯誤都只回 400
                print(f"[被動轉送] 拒絕：{type(e).__name__}")
                out = None
            if out is None:
                return self.reply(400, json.dumps({"error": "廣播驗證失敗"}).encode(), "application/json; charset=utf-8")
            return self.reply(200, json.dumps(out).encode(), "application/json")
        if self.path != "/api/relay" or n > 4000:
            return self.reply(400, b"{}", "application/json")
        try:
            pkt = base64.b64decode(json.loads(body)["p"])
            out, more = handle_more(pkt)
        except Exception as e:          # 手機送來的東西不可信，任何錯誤都只回 400
            print(f"[轉送] 拒絕：{type(e).__name__}")
            out = None
        if out is None:
            return self.reply(400, json.dumps({"error": "封包驗證失敗"}).encode(), "application/json; charset=utf-8")
        # more 只是給 App 的提示（要不要保持連線），不是秘密，也改不了車子會做什麼
        self.reply(200, json.dumps({"p": base64.b64encode(out).decode(), "more": more}).encode(), "application/json")

    def log_message(self, *args):
        pass


class OtaFile(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/fw.bin" or self.headers.get("Authorization") != f"Bearer {svc.CSE_TOKEN}" or not FW.is_file():
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()
            return
        data = FW.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        print(f"[更新] 車子下載了新韌體（{len(data)} bytes）")

    def log_message(self, *args):
        pass


def start(service, web_module) -> None:
    global svc, web, key
    svc, web = service, web_module
    key = derive_key(svc.CSE_TOKEN)
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", RELAY_PORT), RelayWeb).serve_forever, daemon=True).start()
    threading.Thread(target=ThreadingHTTPServer(("0.0.0.0", OTA_PORT), OtaFile).serve_forever, daemon=True).start()
    print(f"[轉送] 轉送網頁 http://127.0.0.1:{RELAY_PORT}（對外網址由 Cloudflare 通道提供）｜韌體下載埠 {OTA_PORT}")
    print(f"[手機] 儀表板登入碼：{LOGIN_CODE}（手機開「通道網址/app」輸入一次，30 天內不用再輸）")
