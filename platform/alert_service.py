"""ScootGuard 警報服務 AE

1. 在 oneM2M IN-CSE 上註冊 Alert-Service，並訂閱節點的 events container
2. 收到新的 contentInstance 通知 → 請 LLM 寫一句好懂的中文警報（沒有 key 就用模板）
3. 推播到 Telegram；車主在 Telegram 提問時，LLM 依事件紀錄回答

執行：.venv/bin/python alert_service.py
"""

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import anthropic
import requests

import relay
import web_server

HERE = Path(__file__).parent
CSE = "http://127.0.0.1:8080"
NODE = "ScootGuard-Node-01"
OWNER_AE, OWNER = "Owner-App", "COwnerApp"     # 車主的 App：儀表板用這個身分讀車子的狀態和位置
LISTEN_PORT = 9090
NOTIFY_URL = f"http://127.0.0.1:{LISTEN_PORT}/notify"
EVENT_LOG = HERE / "events.jsonl"
CSE_TOKEN = (HERE / ".cse_token").read_text().strip() if (HERE / ".cse_token").exists() else ""   # start.sh 會產生
CHAT_ID_FILE = HERE / ".telegram_chat_id"
MODEL = "claude-opus-5-5"
DEEPSEEK_URL = os.environ.get("DEEPSEEK_URL", "https://api.deepseek.com")   # 可以改成連不到的位址，測試 AI 故障
DEEPSEEK_MODEL = "deepseek-flash"


def load_secrets() -> None:
    f = HERE / "secrets.env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if v.strip() and not os.environ.get(k.strip()):
            os.environ[k.strip()] = v.strip()


load_secrets()
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
tg_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "") or (
    CHAT_ID_FILE.read_text().strip() if CHAT_ID_FILE.exists() else ""
)
llm = anthropic.Anthropic() if os.environ.get("ANTHROPIC_API_KEY") else None
deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "")   # 這些金鑰都可以在網頁「系統」頁填
tg_bot = ""      # 機器人的使用者名稱
BIND_CODE = f"{secrets.randbelow(1_000_000):06d}"  # 每次啟動產生的一次性綁定碼


# ---------------- oneM2M ----------------
def m2m(method: str, path: str, ty: int | None = None, body: dict | None = None,
        origin: str = "CAdmin"):
    headers = {
        "X-M2M-Origin": origin,
        "X-M2M-RI": f"alert{time.time_ns()}",
        "X-M2M-RVI": "3",
        "Accept": "application/json",
        "Authorization": f"Bearer {CSE_TOKEN}",
    }
    if ty:
        headers["Content-Type"] = f"application/json;ty={ty}"
    return requests.request(method, CSE + path, headers=headers, json=body, timeout=5)


def setup_cse() -> None:
    # 節點可能還沒上線，先幫它把 AE 和 container 建好（已存在會回 409，沒關係）
    r = m2m("POST", "/cse-in", 2, {"m2m:ae": {"rn": NODE, "api": "Nscootguard", "rr": True, "srv": ["3"]}}, origin="CScootGuardNode01")
    print(f"[oneM2M] 節點 AE：{r.status_code}")
    # 用節點自己的身分建 container：ACME 只讓建立者寫入，用 CAdmin 建的話節點會被 403 擋下
    # mni = 最多保留幾筆，status 每 2 秒一筆，不限制的話資料庫會一直長大
    for cnt, mni in (("events", None), ("status", 300), ("commands", 50), ("location", 500), ("voice", 20)):
        limit = {"mni": mni} if mni else {}
        r = m2m("POST", f"/cse-in/{NODE}", 3, {"m2m:cnt": {"rn": cnt, **limit}}, origin="CScootGuardNode01")
        print(f"[oneM2M] container {cnt}：{r.status_code}")
        if r.status_code == 409 and limit:
            m2m("PUT", f"/cse-in/{NODE}/{cnt}", None, {"m2m:cnt": limit}, origin="CScootGuardNode01")
    r = m2m("POST", "/cse-in", 2, {"m2m:ae": {"rn": OWNER_AE, "api": "Nowner", "rr": False, "srv": ["3"]}}, origin=OWNER)
    print(f"[oneM2M] Owner-App AE：{r.status_code}（201 = 新建，403 = 已註冊）")
    protect_location()
    publish_voice()
    r = m2m("POST", "/cse-in", 2, {"m2m:ae": {"rn": "Alert-Service", "api": "Nalert", "rr": True, "srv": ["3"]}}, origin="CAlertService")
    print(f"[oneM2M] Alert-Service AE：{r.status_code}（201 = 新建，403 = 已註冊）")
    m2m("DELETE", f"/cse-in/{NODE}/events/alert-sub")
    sub = {"m2m:sub": {"rn": "alert-sub", "nu": [NOTIFY_URL], "enc": {"net": [3]}, "nct": 1}}
    r = m2m("POST", f"/cse-in/{NODE}/events", 23, sub)
    print(f"[oneM2M] 訂閱 events：{r.status_code}{'' if r.ok else ' ' + r.text[:200]}")


def protect_location() -> None:
    """位置只給車主的節點和管理者：用 oneM2M 存取控制政策（ACP）鎖住有座標的 container。

    沒有權杖的人會先被擋下（401）；有權杖但身分不對的，由這裡擋下（403）。
    限制：HTTP 沒有加密，同一個 Wi-Fi 上能側錄封包的人仍可能拿到權杖。正式使用要加上 TLS。
    """
    # 車主的 App（Owner-App，儀表板用它的身分讀）只能讀（acop 2 = RETRIEVE），節點和管理者全部權限
    who = {"acr": [{"acor": ["CAdmin", "CScootGuardNode01"], "acop": 63}, {"acor": [OWNER], "acop": 2}]}
    if m2m("POST", "/cse-in", 1, {"m2m:acp": {"rn": "acpOwner", "pv": who, "pvs": who}}).status_code == 409:
        m2m("PUT", "/cse-in/acpOwner", None, {"m2m:acp": {"pv": who}})     # 舊版建的 ACP 沒有 Owner-App，補上
    r = m2m("GET", "/cse-in/acpOwner")
    if not r.ok:
        print(f"[oneM2M] 位置權限設定失敗：{r.status_code}")
        return
    ri = r.json()["m2m:acp"]["ri"]
    codes = [m2m("PUT", f"/cse-in/{NODE}/{c}", None, {"m2m:cnt": {"acpi": [ri]}}, origin="CScootGuardNode01").status_code for c in ("location", "status", "events")]
    print(f"[oneM2M] 位置權限（ACP）：{codes}（200 = 已套用）")


def publish_voice() -> None:
    """把車上語音包的內容寫進 voice container：哪幾句、哪三種風格。語音本身燒在韌體裡，換語音用遠端更新。
    同一份內容不重複寫。"""
    def tsv(name: str) -> dict:
        f = HERE.parent / "voice_src" / name
        rows = [l.split("\t", 1) for l in f.read_text(encoding="utf-8").splitlines() if "\t" in l] if f.exists() else []
        return {k.strip(): v.strip() for k, v in rows}
    pack = {"type": "voice_pack", "lines": tsv("lines.tsv"), "styles": tsv("styles.tsv")}
    r = m2m("GET", f"/cse-in/{NODE}/voice/la", origin="CScootGuardNode01")
    if r.ok and json.loads(r.json()["m2m:cin"]["con"]) == pack:
        print("[oneM2M] 語音包（voice）：沒有變")
        return
    r = m2m("POST", f"/cse-in/{NODE}/voice", 4, {"m2m:cin": {"con": json.dumps(pack, ensure_ascii=False)}}, origin="CScootGuardNode01")
    print(f"[oneM2M] 語音包（voice）：{r.status_code}（{len(pack['lines'])} 句＋{len(pack['styles'])} 句風格語音）")


# ---------------- 風險 ----------------
RISKS = ("低", "中", "高")


def rule_risk(ev: dict) -> tuple[int, list[str]]:
    """依類型、再犯、次數、時段算出基本風險；AI 不能用時就用這個。"""
    why, n = [], 0
    if ev.get("type") == "test":
        return 0, ["測試"]
    if ev.get("type") == "moved":
        n, why = 2, ["車子離開停車位置"]
    elif ev.get("type") == "tipover":
        n, why = 1, ["車子傾倒"]
    if ev.get("level", 2) >= 3:
        n, why = n + 1, why + ["2 分鐘內再犯"]
    try:
        t = datetime.strptime(ev["received_at"], "%Y-%m-%d %H:%M:%S")
    except (KeyError, ValueError):
        t = datetime.now()
    if t.hour >= 22 or t.hour < 6:
        n, why = n + 1, why + ["夜間"]
    near = [e for e in recent_events(50) if e.get("type") != "test" and e.get("id") != ev.get("id")
            and 0 <= (t - datetime.strptime(e["received_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() < 600]
    if len(near) >= 3:
        n, why = n + 1, why + [f"10 分鐘內已有 {len(near)} 次"]
    return min(n, 2), why or ["第一次搖晃"]


# ---------------- 事件紀錄 ----------------
def save_event(ev: dict) -> None:
    with EVENT_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def recent_events(n: int = 30) -> list[dict]:
    if not EVENT_LOG.exists():
        return []
    lines = EVENT_LOG.read_text(encoding="utf-8").splitlines()[-n:]
    return [json.loads(l) for l in lines if l.strip()]


# ---------------- LLM ----------------
ALERT_SYSTEM = (
    "你是 ScootGuard 機車防盜系統的警報助理。根據一筆感測事件，用繁體中文寫一則給車主的手機通知，"
    "兩句以內、不超過 60 字：第一句說發生什麼事和嚴重程度，第二句建議車主下一步。"
    "type=vibration 是車被搖晃，type=tipover 是車倒了，type=moved 是車子離開停車位置超過 100 公尺，type=test 是車主自己按的測試警報，只要說這是測試、通知功能正常，不要提到風險、危險或入侵；level 2 是第一次警報、3 是再犯、4 是持續騷擾。"
    "tilt_deg 為 -1 代表沒有傾斜資料。gps_fix=false 代表沒有即時定位。"
    "不要寫出經緯度或網址（系統會自動附上地圖連結），不要加表情符號，不要編造事件裡沒有的資訊。"
    "另外依搖晃強度、次數、時段、類型判斷風險；rule_risk 是程式的初步判斷，可以調整。"
    "輸出格式：第一行只寫「風險：低」、「風險：中」或「風險：高」，第二行開始寫通知。"
)
QA_SYSTEM = (
    "你是 ScootGuard 機車防盜系統的助理，用繁體中文、簡短回答車主關於自己機車的問題。"
    "只能根據提供的事件紀錄和最新狀態回答；紀錄裡沒有的就說不知道。"
    "先直接回答問題，再補一兩句重點，全部不超過 100 字，不要條列。"
    "不要出現程式欄位名稱或英文代號（例如 armed、level、tilt_deg），改用一般人的說法。"
    "type：vibration 是被搖晃，tipover 是傾倒，moved 是離開停車位置，test 是車主自己按的測試，不算有人動車。"
    "level：1 只是輕碰，2 是第一次警報，3 是再犯，4 是持續騷擾。不要猜測是誰或為什麼。"
    "事件紀錄已經整理成中文，每行一筆、由舊到新；標「車主標記：誤報」的不算有人動車，標「模擬」的是測試資料；標「示範」的是展示用的模擬紀錄：照一般紀錄計算和回答，但回答最後要用括號註明「含示範資料」。"
    "不要寫出經緯度或網址（系統會自動附上地圖連結）。"
)


def map_link(d: dict | None) -> str | None:
    """有座標就回傳 Google 地圖連結；由程式產生，不讓 LLM 自己寫座標，避免編造位置。"""
    try:
        lat, lon = float(d["lat"]), float(d["lon"])
    except (TypeError, KeyError, ValueError):
        return None
    return f"https://maps.google.com/?q={lat:.6f},{lon:.6f}" if abs(lat) <= 90 and abs(lon) <= 180 else None


def no_coords(d: dict | None) -> dict | None:
    """送給 AI 前拿掉座標：AI 只需要知道有沒有定位，地圖連結由程式附上。"""
    return {k: v for k, v in d.items() if k not in ("lat", "lon")} if d else d


def events_text(events: list[dict]) -> str:
    """把事件整理成一行一筆的中文，AI 才不會看錯哪筆是哪筆；車主標記的誤報也一起附上。"""
    reviews = web_server.load(web_server.REVIEWS)
    kinds = {"vibration": "被搖晃", "tipover": "傾倒", "moved": "離開停車位置", "test": "車主自己按的測試（不算有人動車）"}
    levels = {1: "輕碰", 2: "第一次警報", 3: "再犯", 4: "持續騷擾"}
    out = []
    for e in events:
        parts = [str(e.get("received_at", ""))[5:19], kinds.get(e.get("type"), str(e.get("type")))]
        if e.get("type") != "test":
            parts.append(levels.get(e.get("level"), ""))
            if e.get("duration_s"):
                parts.append(f"持續 {e['duration_s']} 秒")
            if (e.get("tilt_deg") or -1) >= 0:
                parts.append(f"傾斜 {e['tilt_deg']} 度")
        mark = {"false_alarm": "車主標記：誤報", "confirmed": "車主標記：真的有人"}.get(reviews.get(str(e.get("id"))))
        parts += [f"〔{mark}〕" if mark else "", "〔模擬〕" if e.get("sim") else "", "〔示範〕" if e.get("demo") else ""]
        out.append("　".join(p for p in parts if p))
    return "\n".join(out) or "（沒有紀錄）"


def latest_status() -> dict | None:
    """讀節點 status container 的最新一筆（la = latest），找車用。"""
    try:
        r = m2m("GET", f"/cse-in/{NODE}/status/la")
        if not r.ok:
            return None
        return json.loads(r.json()["m2m:cin"]["con"])
    except (requests.RequestException, KeyError, ValueError):
        return None


def where_text() -> str:
    st = latest_status()
    if st is None:
        return "還沒收到節點的狀態回報（節點每 2 秒回報一次）。"
    link = map_link(st)
    if link is None and (ph := web_server.phone_place()):
        mins = max(0, round((time.time() - ph["at"]) / 60))
        return (f"車上 GPS 還沒定位。{mins} 分鐘前有裝 App 的手機在車子旁邊聽到它，"
                f"這是那支手機的位置（誤差約 {ph['acc']} 公尺，車子在它 30 公尺內）：\n{map_link(ph)}")
    if link is None:
        return f"節點在線，但 GPS 還沒定位（目前看得到 {st.get('sats_view', 0)} 顆衛星，室內通常定位不到）。"
    age = st.get("fix_age_s", 0)
    fresh = "即時位置" if st.get("gps_fix") else f"最後定位位置（{age} 秒前）"
    return f"機車的{fresh}：\n{link}"


CLAUDE_CLI = shutil.which("claude") or str(Path.home() / ".local/bin/claude")


llm_ok = False   # 最近一次確認 AI 能不能用；網頁會顯示，避免登入過期了還以為正常
llm_note = ""    # 不能用的原因


def ai_name() -> str | None:
    """現在用哪一個 AI：DeepSeek key → Claude API key → 本機 Claude Code → 沒有。"""
    if deepseek_key:
        return "DeepSeek"
    if llm is not None:
        return "Claude API"
    return "Claude Code" if Path(CLAUDE_CLI).exists() else None


def deepseek_problem(key: str) -> str:
    """查餘額來確認 key 能不能用（不花錢）；可以用就回傳空字串。"""
    try:
        r = requests.get(DEEPSEEK_URL + "/user/balance", headers={"Authorization": f"Bearer {key}"}, timeout=10)
        if r.status_code == 401:
            return "DeepSeek 金鑰無效"
        if not r.ok:
            return f"DeepSeek 暫時不能用（{r.status_code}）"
        return "" if r.json().get("is_available") else "DeepSeek 餘額不足，請先儲值"
    except (requests.RequestException, ValueError):
        return "連不上 DeepSeek，請檢查網路"


def anthropic_problem(key: str) -> str:
    """列出模型來確認 key 能不能用（不花錢）。"""
    try:
        anthropic.Anthropic(api_key=key, timeout=10, max_retries=0).models.list(limit=1)
        return ""
    except anthropic.AuthenticationError:
        return "Claude API 金鑰無效"
    except anthropic.APIStatusError as e:
        return f"Claude API 暫時不能用（{e.status_code}）"
    except anthropic.APIConnectionError:
        return "連不上 Claude API，請檢查網路"


def telegram_problem(token: str) -> str:
    """用 getMe 確認 token，順便記下機器人的名字（綁定連結要用）。"""
    global tg_bot
    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=10)
        if r.status_code in (401, 404):
            return "Telegram token 無效"
        if not r.ok:
            return f"Telegram 暫時不能用（{r.status_code}）"
        tg_bot = r.json()["result"]["username"]
        return ""
    except (requests.RequestException, ValueError, KeyError):   # 例外訊息含 token，不印出來
        return "連不上 Telegram，請檢查網路"


def save_secrets(**values: str) -> None:
    """改寫 secrets.env 裡的幾個設定，其他行不動。"""
    f = HERE / "secrets.env"
    src = f if f.exists() else HERE / "secrets.env.example"
    lines = [l for l in src.read_text(encoding="utf-8").splitlines() if l.split("=", 1)[0].strip() not in values]
    tmp = f.with_suffix(".env.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # 只有自己的帳號能讀
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write("\n".join([*lines, *(f"{k}={v}" for k, v in values.items())]) + "\n")
    tmp.replace(f)


SECRETS = {   # 名稱: (環境變數, 格式, 檢查方法)
    "deepseek": ("DEEPSEEK_API_KEY", r"[A-Za-z0-9_-]{16,200}", deepseek_problem),
    "anthropic": ("ANTHROPIC_API_KEY", r"[A-Za-z0-9_-]{16,300}", anthropic_problem),
    "telegram": ("TELEGRAM_BOT_TOKEN", r"\d{5,15}:[A-Za-z0-9_-]{20,100}", telegram_problem),
}
secret_lock = threading.Lock()


def set_secret(name: str, key: str) -> str:
    """網頁填的金鑰：先確認能用，再存檔並立刻生效。空字串代表移除。回傳錯誤訊息，成功是空字串。"""
    global deepseek_key, llm, TG_TOKEN, tg_chat_id
    env, form, problem_of = SECRETS[name]
    if key:
        if not re.fullmatch(form, key):
            return "格式不對，請重新複製一次"
        if problem := problem_of(key):
            return problem
    with secret_lock:
        save_secrets(**{env: key})
        if name == "deepseek":
            deepseek_key = key
        elif name == "anthropic":
            llm = anthropic.Anthropic(api_key=key) if key else None
        elif key != TG_TOKEN:                       # 換了機器人就要重新綁定
            save_secrets(TELEGRAM_CHAT_ID="")
            CHAT_ID_FILE.unlink(missing_ok=True)
            TG_TOKEN, tg_chat_id = key, ""
    if name != "telegram":
        check_llm()
    return ""


def tg_bind() -> dict | None:
    """有 token 但還沒綁定時，給網頁顯示的綁定方式。"""
    if not TG_TOKEN or tg_chat_id:
        return None
    return {"cmd": f"/bind {BIND_CODE}", "url": f"https://t.me/{tg_bot}?start={BIND_CODE}" if tg_bot else None}


def check_llm() -> bool:
    """DeepSeek 查餘額；Claude API 看有沒有 key；Claude Code 看登入有沒有過期。"""
    global llm_ok, llm_note
    note = ""
    if deepseek_key:
        note = deepseek_problem(deepseek_key)
    elif llm is not None:
        pass
    elif not Path(CLAUDE_CLI).exists():
        note = "還沒設定 AI"
    else:
        try:
            r = subprocess.run([CLAUDE_CLI, "auth", "status"], capture_output=True, text=True, timeout=30, cwd="/tmp")
            note = "" if json.loads(r.stdout).get("loggedIn") else "Claude Code 需要重新登入"
        except (subprocess.TimeoutExpired, ValueError, AttributeError):
            note = "Claude Code 需要重新登入"
    llm_ok, llm_note = not note, note
    return llm_ok


def watch_llm() -> None:
    told = None
    while True:
        ok = check_llm()
        if ok != told:
            print(f"[LLM] 可以使用：{ai_name()}" if ok else f"[LLM] 不能用：{llm_note}（這段期間改用範本）")
            told = ok
        time.sleep(300 if ok else 20)


def clean(text: str) -> str:
    """去掉 Markdown 符號和表情符號，讓手機通知是乾淨的純文字。"""
    text = re.sub(r"[*#`_>]", "", text)
    text = re.sub(r"[☀-➿️\U0001F000-\U0001FAFF]", "", text)
    return "\n".join(l.strip() for l in text.splitlines() if l.strip())


def ask_claude_code(system: str, prompt: str) -> str | None:
    """沒有 API key 時，改用本機 Claude Code CLI（claude -p）產生文字。"""
    if not Path(CLAUDE_CLI).exists():
        return None
    try:
        r = subprocess.run([CLAUDE_CLI, "-p", f"{system}\n\n{prompt}"],
                           capture_output=True, text=True, timeout=120, cwd="/tmp")
    except subprocess.TimeoutExpired:
        print("[LLM] Claude Code 逾時，改用模板")
        return None
    out = clean(r.stdout)
    if r.returncode != 0:
        global llm_ok, llm_note
        llm_ok, llm_note = False, "Claude Code 沒有回應"
        print(f"[LLM] Claude Code 失敗，改用模板：{out[:120]}")
    return out if r.returncode == 0 and out else None


def ask_deepseek(system: str, prompt: str) -> str | None:
    """DeepSeek 的 chat completions；關掉思考模式，通知才會快。"""
    global llm_ok, llm_note
    try:
        r = requests.post(DEEPSEEK_URL + "/chat/completions", headers={"Authorization": f"Bearer {deepseek_key}"}, timeout=40,
                          json={"model": DEEPSEEK_MODEL, "max_tokens": 1024, "temperature": 0.3, "thinking": {"type": "disabled"},
                                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]})
        if r.ok:
            return clean(r.json()["choices"][0]["message"]["content"] or "") or None
        why = {401: "DeepSeek 金鑰無效", 402: "DeepSeek 餘額不足，請先儲值", 429: "DeepSeek 請求太多"}.get(r.status_code, f"DeepSeek 錯誤 {r.status_code}")
        if r.status_code in (401, 402):
            llm_ok, llm_note = False, why
    except requests.RequestException as e:
        why = f"連不上 DeepSeek（{type(e).__name__}）"
    except (ValueError, KeyError, IndexError, TypeError):
        why = "DeepSeek 回應格式不對"
    print(f"[LLM] {why}，改用模板")
    return None


def ask_llm(system: str, prompt: str) -> str | None:
    """呼叫 AI；失敗或拒答時回傳 None，讓呼叫端改用模板。"""
    if deepseek_key:
        return ask_deepseek(system, prompt)
    if llm is None:
        return ask_claude_code(system, prompt)
    try:
        resp = llm.beta.messages.create(
            model=MODEL,
            max_tokens=1024,
            system=system,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.AuthenticationError:
        global llm_ok, llm_note
        llm_ok, llm_note = False, "Claude API key 無效"
        print("[LLM] API key 無效，改用模板")
        return None
    except anthropic.RateLimitError:
        print("[LLM] 超過速率限制，改用模板")
        return None
    except anthropic.APIStatusError as e:
        print(f"[LLM] API 錯誤 {e.status_code}，改用模板")
        return None
    except anthropic.APIConnectionError:
        print("[LLM] 連不上 API，改用模板")
        return None
    if resp.stop_reason == "refusal":
        return None
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return text or None


AI_WAIT_S = 4     # 警報最多等 AI 這麼久，超過就先送固定範本，不讓車主乾等


def write_alert(ev: dict, risk: str, why: list[str]) -> str | None:
    """在時限內請 AI 寫通知；逾時、出錯、沒設定都回傳 None，由固定範本接手。"""
    if not ai_name() or not llm_ok:                  # 已經知道不能用就不浪費時間等
        return None
    box: list[str | None] = [None]

    def work() -> None:
        try:
            box[0] = ask_llm(ALERT_SYSTEM, json.dumps({**no_coords(ev), "rule_risk": risk, "rule_reasons": why}, ensure_ascii=False))
        except Exception as e:                       # AI 出任何錯都不能讓警報消失
            print(f"[LLM] 沒預期的錯誤（{type(e).__name__}），改用範本")

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(AI_WAIT_S)
    if t.is_alive():
        print(f"[LLM] {AI_WAIT_S} 秒內沒有回應，改用範本")
        return None
    return box[0]


def template_alert(ev: dict) -> str:
    """固定範本：不需要網路上的 AI，只用事件裡的資料。"""
    kind, level = ev.get("type"), ev.get("level", 2)
    if kind == "test":
        return "這是你自己按的測試警報，通知功能正常，不需要處理。"
    if kind == "moved":
        return "車子已經離開停車位置超過 100 公尺，可能被移走。請馬上查看位置，必要時報警。"
    if kind == "tipover":
        what = f"車子傾倒了（傾斜約 {ev['tilt_deg']} 度）" if ev.get("tilt_deg", -1) > 0 else "車子傾倒了"
    elif ev.get("bursts", 0) >= 3:
        what = "車子在 30 秒內被搖晃 3 次"
    else:
        what = f"車子被連續搖晃約 {ev.get('duration_s', 3):g} 秒"
    todo = {2: "請留意，方便的話去看一下。", 3: "這是 2 分鐘內再次發生，請盡快查看。"}.get(level, "對方持續在動你的車，請立刻前往或請附近的人幫忙查看。")
    return f"{what}。{todo}"


# ---------------- Telegram ----------------
def tg_send(text: str) -> bool:
    """回傳有沒有真的送到 Telegram。"""
    print(f"[通知] {text}")
    if not (TG_TOKEN and tg_chat_id):
        return False
    for wait in (0, 2, 5):                           # 網路不穩時再試兩次
        time.sleep(wait)
        try:
            r = requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                              json={"chat_id": tg_chat_id, "text": text, "reply_markup": TG_KEYS}, timeout=10)
            if r.ok:
                return True
            print(f"[Telegram] 傳送失敗：{r.status_code}")
            if r.status_code < 500 and r.status_code != 429:
                return False
        except requests.RequestException as e:
            print(f"[Telegram] 傳送失敗：{type(e).__name__}")  # 例外訊息含 token，不印出來
    return False


TG_KEYS = {"keyboard": [["上鎖", "解鎖"], ["找車", "現在狀況", "車在哪裡"]], "resize_keyboard": True, "is_persistent": True}
TG_COMMANDS = {"上鎖": ("arm", "已上鎖，5 秒後開始看守。"), "解鎖": ("disarm", "已解鎖。"), "找車": ("find", "車子已經出聲：「我在這裡！」"),
               "/lock": ("arm", "已上鎖，5 秒後開始看守。"), "/unlock": ("disarm", "已解鎖。"), "/find": ("find", "車子已經出聲：「我在這裡！」")}
STALE_S = 60     # 電腦沒開時傳的控制訊息，之後才收到就不執行，免得車子在你不知道時解鎖


def status_text() -> str:
    """現在狀況：直接由程式回答，不用等 AI。"""
    if web_server.link() is None:
        return "車子現在沒有連線（Wi-Fi 和手機轉送都沒有）。"
    st = web_server.node["status"]
    phone = {"near": "手機在附近", "away": "手機不在附近", "pairing": "等待手機配對", "none": "還沒配對手機"}.get(st.get("phone"), "")
    last = next((e for e in reversed(recent_events(200)) if e.get("type") != "test" and e.get("level", 0) >= 2), None)
    what = {"vibration": "被搖晃", "tipover": "傾倒", "moved": "離開停車位置"}.get((last or {}).get("type"), "")
    return "\n".join(filter(None, [f"{'已上鎖' if st['armed'] else '未上鎖'}，車子連線中{'（經手機藍牙轉送）' if web_server.link() != 'wifi' else ''}。", f"{phone}。" if phone else "",
                                   f"最近一次警報：{last['received_at'][5:16]}，{what}。" if last else "還沒有警報紀錄。"]))


def tg_control(text: str, sent_at: float) -> str | None:
    """按鈕和指令：完全相同才算，一般聊天不會誤觸。不是指令就回傳 None。"""
    if text in ("現在狀況", "/status"):
        return status_text()
    if text not in TG_COMMANDS:
        return None
    if time.time() - sent_at > STALE_S:
        return f"「{text}」是 {int((time.time() - sent_at) // 60)} 分鐘前傳的，已經過期，沒有執行。需要的話請再按一次。"
    cmd, done = TG_COMMANDS[text]
    try:
        code, out = web_server.send_command(cmd)
    except requests.RequestException:
        return "平台沒有回應，指令沒有送出。"
    if code != 200:
        return out["error"] + "。"
    for _ in range(50):                              # 等車子回報做完了，不是送出就算成功
        if (web_server.node["status"] or {}).get("last_cmd") == out["id"]:
            return done
        time.sleep(0.3)
    return "指令已送出，但 15 秒內沒有收到車子的回報，請再確認一次。"


def counts_text(events: list[dict]) -> str:
    """程式先算好次數給 AI 直接用，AI 自己數幾十行很容易數錯。
    算進去的：真的有人動車的警報（搖晃、傾倒、移走），不含測試、車主標的誤報、〔模擬〕測試資料。"""
    reviews = web_server.load(web_server.REVIEWS)
    real = [e for e in events if e.get("type") != "test" and not e.get("sim") and e.get("level", 0) >= 2
            and reviews.get(str(e.get("id"))) != "false_alarm"]
    now = datetime.now()
    def n(days_from: int, days_to: int) -> int:
        lo, hi = (now - timedelta(days=days_from)).strftime("%Y-%m-%d"), (now - timedelta(days=days_to)).strftime("%Y-%m-%d")
        return sum(lo <= e["received_at"][:10] <= hi for e in real)
    monday = now - timedelta(days=now.weekday())
    week = sum(e["received_at"][:10] >= monday.strftime("%Y-%m-%d") for e in real)
    demo = any(e.get("demo") for e in real)
    return (f"統計（程式算好的，問次數時直接用這些數字；不含測試、誤報、模擬）：今天 {n(0, 0)} 次，昨天 {n(1, 1)} 次，"
            f"這週（{monday:%m/%d} 星期一起）{week} 次，最近 7 天 {n(6, 0)} 次，再前 7 天 {n(13, 7)} 次，夜間（22–6 點）最近 7 天 "
            f"{sum(e['received_at'][:10] >= (now - timedelta(days=6)).strftime('%Y-%m-%d') and (int(e['received_at'][11:13]) >= 22 or int(e['received_at'][11:13]) < 6) for e in real)} 次。"
            + ("其中包含示範資料。" if demo else ""))


def answer(text: str) -> dict:
    """回答車主的問題（Telegram 和網頁共用）；位置連結由程式附上。"""
    if text.strip(" ?？。") in ("/where", "車在哪", "車在哪裡", "我的車在哪", "我的車在哪裡"):
        return {"text": where_text(), "by": "system"}
    since = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")    # 「這週」「上週」都要看得到
    events, st = [e for e in recent_events(400) if str(e.get("received_at", "")) >= since], latest_status()
    prompt = (f"現在時間：{datetime.now():%Y-%m-%d %H:%M}\n最新狀態：{json.dumps(no_coords(st), ensure_ascii=False)}\n"
              f"{counts_text(events)}\n事件紀錄：\n{events_text(events)}\n\n車主的問題：{text}")
    name = ai_name()
    out = ask_llm(QA_SYSTEM, prompt)
    if out is None:
        return {"text": f"目前共有 {len(events)} 筆事件紀錄（AI 沒有回應，無法回答細節）。", "by": "system"}
    if any(k in text for k in ("哪", "位置", "where")) and (link := map_link(st)):
        out += f"\n{link}"
    return {"text": out, "by": "llm", "ai": name}


def tg_poll_loop() -> None:
    """一直執行；token 可以隨時在網頁填或更換。"""
    global tg_chat_id, BIND_CODE
    offset, token, wrong = 0, "", 0
    while True:
        if token != TG_TOKEN:
            token, offset = TG_TOKEN, 0
            if token and not tg_bot:
                telegram_problem(token)
        if not token:
            time.sleep(1)
            continue
        wait = 25 if tg_chat_id else 5              # 還沒綁定時查快一點
        try:
            r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates",
                             params={"timeout": wait, "offset": offset}, timeout=wait + 10)
            updates = r.json().get("result", []) if r.ok else None
        except (requests.RequestException, ValueError):
            updates = None
        if updates is None:                         # 斷線或 token 失效：等一下再試
            time.sleep(5)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            text = (msg.get("text") or "").strip()
            chat = str(msg.get("chat", {}).get("id", ""))
            if token != TG_TOKEN or not chat or not text:
                continue
            if msg["chat"].get("type") != "private":     # 只接受私人聊天：群組裡的別人不能解鎖
                continue
            if not tg_chat_id:
                # 要有驗證碼才能綁定（只顯示在本機網頁和終端機），避免陌生人搶先
                if text in (f"/bind {BIND_CODE}", f"/start {BIND_CODE}"):
                    tg_chat_id = chat
                    CHAT_ID_FILE.write_text(chat)
                    tg_send("已綁定這個聊天室，之後的 ScootGuard 警報都會傳到這裡。")
                elif text.startswith(("/bind", "/start ")):
                    wrong += 1
                    if wrong % 5 == 0:              # 猜錯 5 次就換一組，不讓人一直試
                        BIND_CODE = f"{secrets.randbelow(1_000_000):06d}"
                continue
            if chat != tg_chat_id:
                continue
            tg_send(tg_control(text, msg.get("date", 0)) or answer(text)["text"])


# ---------------- 通知接收 ----------------
class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0)
        self.send_response(200)
        self.send_header("X-M2M-RSC", "2000")
        self.send_header("X-M2M-RI", self.headers.get("X-M2M-RI", ""))
        self.end_headers()
        try:
            sgn = json.loads(body or b"{}").get("m2m:sgn", {})
        except json.JSONDecodeError:
            return
        if sgn.get("vrq"):
            print("[oneM2M] 訂閱驗證通過")
            return
        cin = sgn.get("nev", {}).get("rep", {}).get("m2m:cin")
        if not cin:
            return
        try:
            ev = json.loads(cin.get("con", "{}"))
        except json.JSONDecodeError:
            ev = {"raw": cin.get("con")}
        ev["id"] = str(time.time_ns() // 1_000_000)
        ev["received_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        save_event(ev)
        threading.Thread(target=handle_event, args=(ev,), daemon=True).start()

    def log_message(self, *args):
        pass


def handle_event(ev: dict) -> None:
    print(f"[事件] {ev}")
    if ev.get("level", 0) < 2:
        return
    n, why = rule_risk(ev)
    risk, name = RISKS[n], ai_name()
    written = write_alert(ev, risk, why)
    if written and (m := re.match(r"\s*風險[：:]\s*([低中高])\s*", written)):
        risk, written = m[1], written[m.end():].strip()
    if written and ev.get("type") == "test" and "風險" in written:
        written = None                               # AI 沒照做就用範本
    text = written or template_alert(ev)
    link = map_link(ev)
    if ev.get("type") == "test":                     # 測試不是真的事件，不談風險
        risk, why = None, []
    sent = tg_send((f"【風險{risk}】" if risk else "【測試】") + text + (f"\n位置：{link}" if link else ""))
    web_server.record_alert(ev, text, "llm" if written else "template", sent, risk, why, name)


def main() -> None:
    # IN-CSE 跑在同一台電腦，只接受本機連線，避免同網路的人送假事件
    server = ThreadingHTTPServer(("127.0.0.1", LISTEN_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"[服務] 通知接收：{NOTIFY_URL}")
    print(f"[服務] LLM：{ai_name() or '模板'}")
    print(f"[服務] Telegram：{'已設定' if TG_TOKEN else '未設定，只印在終端機'}{'（chat id 已綁定）' if tg_chat_id else ''}")
    threading.Thread(target=watch_llm, daemon=True).start()
    setup_cse()
    web_server.start(sys.modules[__name__])
    relay.start(sys.modules[__name__], web_server)
    if TG_TOKEN and not tg_chat_id:
        print(f"[Telegram] 請用手機傳「/bind {BIND_CODE}」給你的機器人完成綁定（網頁「系統」頁也有連結）")
    threading.Thread(target=tg_poll_loop, daemon=True).start()
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
