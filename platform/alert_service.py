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
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import anthropic
import requests

HERE = Path(__file__).parent
CSE = "http://127.0.0.1:8080"
NODE = "ScootGuard-Node-01"
LISTEN_PORT = 9090
NOTIFY_URL = f"http://127.0.0.1:{LISTEN_PORT}/notify"
EVENT_LOG = HERE / "events.jsonl"
CHAT_ID_FILE = HERE / ".telegram_chat_id"
MODEL = "claude-opus-5-5"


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
BIND_CODE = f"{secrets.randbelow(1_000_000):06d}"  # 每次啟動產生的一次性綁定碼


# ---------------- oneM2M ----------------
def m2m(method: str, path: str, ty: int | None = None, body: dict | None = None,
        origin: str = "CAdmin"):
    headers = {
        "X-M2M-Origin": origin,
        "X-M2M-RI": f"alert{time.time_ns()}",
        "X-M2M-RVI": "3",
        "Accept": "application/json",
    }
    if ty:
        headers["Content-Type"] = f"application/json;ty={ty}"
    return requests.request(method, CSE + path, headers=headers, json=body, timeout=5)


def setup_cse() -> None:
    # 節點可能還沒上線，先幫它把 AE 和 container 建好（已存在會回 409，沒關係）
    r = requests.post(
        CSE + "/cse-in",
        headers={
            "X-M2M-Origin": "CScootGuardNode01", "X-M2M-RI": "setup-ae", "X-M2M-RVI": "3",
            "Accept": "application/json", "Content-Type": "application/json;ty=2",
        },
        json={"m2m:ae": {"rn": NODE, "api": "Nscootguard", "rr": True, "srv": ["3"]}},
        timeout=5,
    )
    print(f"[oneM2M] 節點 AE：{r.status_code}")
    # 用節點自己的身分建 container：ACME 只讓建立者寫入，用 CAdmin 建的話節點會被 403 擋下
    for cnt in ("events", "status"):
        r = m2m("POST", f"/cse-in/{NODE}", 3, {"m2m:cnt": {"rn": cnt}}, origin="CScootGuardNode01")
        print(f"[oneM2M] container {cnt}：{r.status_code}")
    r = requests.post(
        CSE + "/cse-in",
        headers={
            "X-M2M-Origin": "CAlertService", "X-M2M-RI": "setup-alert", "X-M2M-RVI": "3",
            "Accept": "application/json", "Content-Type": "application/json;ty=2",
        },
        json={"m2m:ae": {"rn": "Alert-Service", "api": "Nalert", "rr": True, "srv": ["3"]}},
        timeout=5,
    )
    print(f"[oneM2M] Alert-Service AE：{r.status_code}（201 = 新建，403 = 已註冊）")
    m2m("DELETE", f"/cse-in/{NODE}/events/alert-sub")
    sub = {"m2m:sub": {"rn": "alert-sub", "nu": [NOTIFY_URL], "enc": {"net": [3]}, "nct": 1}}
    r = m2m("POST", f"/cse-in/{NODE}/events", 23, sub)
    print(f"[oneM2M] 訂閱 events：{r.status_code}{'' if r.ok else ' ' + r.text[:200]}")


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
    "type=vibration 是車被搖晃，type=tipover 是車倒了；level 2 是第一次警報、3 是再犯、4 是持續騷擾。"
    "tilt_deg 為 -1 代表沒有傾斜資料。gps_fix=false 或 lat 為 null 代表沒有即時定位。"
    "不要寫出經緯度或網址（系統會自動附上地圖連結），不要加表情符號，不要編造事件裡沒有的資訊。"
)
QA_SYSTEM = (
    "你是 ScootGuard 機車防盜系統的助理，用繁體中文、簡短回答車主關於自己機車的問題。"
    "只能根據提供的事件紀錄和最新狀態回答；紀錄裡沒有的就說不知道。"
    "不要寫出經緯度或網址（系統會自動附上地圖連結）。"
)


def map_link(d: dict | None) -> str | None:
    """有座標就回傳 Google 地圖連結；由程式產生，不讓 LLM 自己寫座標，避免編造位置。"""
    if not d or d.get("lat") is None or d.get("lon") is None:
        return None
    return f"https://maps.google.com/?q={d['lat']:.6f},{d['lon']:.6f}"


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
        return "還沒收到節點的狀態回報（節點每 60 秒回報一次）。"
    link = map_link(st)
    if link is None:
        return f"節點在線，但 GPS 還沒定位（目前看得到 {st.get('sats_view', 0)} 顆衛星，室內通常定位不到）。"
    age = st.get("fix_age_s", 0)
    fresh = "即時位置" if st.get("gps_fix") else f"最後定位位置（{age} 秒前）"
    return f"機車的{fresh}：\n{link}"


CLAUDE_CLI = shutil.which("claude") or str(Path.home() / ".local/bin/claude")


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
    return out if r.returncode == 0 and out else None


def ask_llm(system: str, prompt: str) -> str | None:
    """呼叫 Claude；失敗或拒答時回傳 None，讓呼叫端改用模板。"""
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


def template_alert(ev: dict) -> str:
    what = "被推倒" if ev.get("type") == "tipover" else "被持續搖晃"
    lvl = {2: "請留意", 3: "再次發生，請盡快查看", 4: "持續騷擾中，建議立刻前往或通知警衛"}.get(ev.get("level", 2), "請留意")
    return f"ScootGuard 警報：你的機車{what}（第 {ev.get('seq', '?')} 筆事件），{lvl}。"


# ---------------- Telegram ----------------
def tg_send(text: str) -> None:
    print(f"[通知] {text}")
    if not (TG_TOKEN and tg_chat_id):
        return
    try:
        requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                      json={"chat_id": tg_chat_id, "text": text}, timeout=10)
    except requests.RequestException as e:
        print(f"[Telegram] 傳送失敗：{e}")


def tg_poll_loop() -> None:
    global tg_chat_id
    offset = 0
    while True:
        try:
            r = requests.get(f"https://api.telegram.org/bot{TG_TOKEN}/getUpdates",
                             params={"timeout": 30, "offset": offset}, timeout=40).json()
        except requests.RequestException:
            time.sleep(5)
            continue
        for u in r.get("result", []):
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            text = (msg.get("text") or "").strip()
            chat = str(msg.get("chat", {}).get("id", ""))
            if not chat or not text:
                continue
            if not tg_chat_id:
                # 只接受「/bind 驗證碼」，驗證碼只印在本機終端機，避免陌生人搶先綁定
                if text == f"/bind {BIND_CODE}":
                    tg_chat_id = chat
                    CHAT_ID_FILE.write_text(chat)
                    tg_send("已綁定這個聊天室，之後的 ScootGuard 警報都會傳到這裡。")
                continue
            if chat != tg_chat_id:
                continue
            if text in ("/where", "車在哪", "車在哪裡", "我的車在哪"):
                tg_send(where_text())
                continue
            events = recent_events()
            st = latest_status()
            prompt = (f"最新狀態：{json.dumps(st, ensure_ascii=False)}\n"
                      f"事件紀錄（JSON，每行一筆）：\n{json.dumps(events, ensure_ascii=False)}\n\n車主的問題：{text}")
            answer = ask_llm(QA_SYSTEM, prompt) or f"目前共有 {len(events)} 筆事件紀錄（LLM 未啟用，無法回答細節）。"
            if any(k in text for k in ("哪", "位置", "where")) and (link := map_link(st)):
                answer += f"\n{link}"
            tg_send(answer)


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
        ev["received_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        save_event(ev)
        threading.Thread(target=handle_event, args=(ev,), daemon=True).start()

    def log_message(self, *args):
        pass


def handle_event(ev: dict) -> None:
    print(f"[事件] {ev}")
    if ev.get("level", 0) < 2:
        return
    text = ask_llm(ALERT_SYSTEM, json.dumps(ev, ensure_ascii=False)) or template_alert(ev)
    if link := map_link(ev):
        text += f"\n位置：{link}"
    tg_send(text)


def main() -> None:
    # IN-CSE 跑在同一台電腦，只接受本機連線，避免同網路的人送假事件
    server = ThreadingHTTPServer(("127.0.0.1", LISTEN_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"[服務] 通知接收：{NOTIFY_URL}")
    llm_mode = ("Claude API " + MODEL) if llm else ("Claude Code CLI（claude -p）" if Path(CLAUDE_CLI).exists() else "模板")
    print(f"[服務] LLM：{llm_mode}")
    print(f"[服務] Telegram：{'已設定' if TG_TOKEN else '未設定，只印在終端機'}{'（chat id 已綁定）' if tg_chat_id else ''}")
    setup_cse()
    if TG_TOKEN:
        if not tg_chat_id:
            print(f"[Telegram] 請用手機傳「/bind {BIND_CODE}」給你的機器人完成綁定")
        threading.Thread(target=tg_poll_loop, daemon=True).start()
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
