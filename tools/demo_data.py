"""展示用的示範資料：模擬過去 2 週車子白天停在海大、晚上停在住處附近的紀錄。

    platform/.venv/bin/python tools/demo_data.py load     # 載入（會先清掉舊的示範資料，可以重複執行）
    platform/.venv/bin/python tools/demo_data.py load 25.1,121.7   # 指定住處座標

住處座標不寫在程式裡（GitHub 是公開的）：沒指定就用手機最近回報的位置（誤差 100 公尺內），都沒有就用基隆市區。
移動軌跡沿 OpenStreetMap 的真實道路算（tools/road_route.py）：只走機車能走的路、遵守單行道，不穿房子、不跨海。
    platform/.venv/bin/python tools/demo_data.py clear    # 全部清掉，回到只有真的紀錄

每一筆都帶 "demo": true（軌跡和目擊是 "demo" 欄），網頁會標「示範」，AI 回答時也知道是示範資料。
真的紀錄不會被改：事件、警報、誤報標記只加不刪；每天的連線時段先備份在 platform/.demo_backup/，clear 時還原。
平台開著也可以執行，網頁重新整理就會看到。
"""

import json
import math
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

PLATFORM = Path(__file__).resolve().parent.parent / "platform"
sys.path.insert(0, str(PLATFORM))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import alert_service as svc  # noqa: E402
import road_route  # noqa: E402
import relay  # noqa: E402
import web_server as web  # noqa: E402

BACKUP = PLATFORM / ".demo_backup"
DAYS = 14
# 停車的地方：海大校園機車停車場（公開地點）；晚上停的住處執行時才決定，見 home()
SCHOOL = (25.14960, 121.77670)
GATE = (25.15090, 121.77570)          # 海大濱海校門（北寧路上，公車站「海大(濱海校門)」旁）
TOWN = (25.12880, 121.74060)          # 沒有住處座標時的備用：基隆市區


def home() -> tuple:
    if len(sys.argv) > 2:
        la, lo = (float(x) for x in sys.argv[2].split(","))
        return la, lo
    real = [r for r in relay.load_sightings() if len(r) < 5 and (r[3] or 999) <= 100]
    return (real[-1][1], real[-1][2]) if real else TOWN


def stolen_route(rnd: random.Random, start_t: float, base: tuple) -> list:
    """車子停在海大濱海校門被牽走：先在校門附近巷子牽著繞一圈（走路速度），
    再騎往住處那一帶繞兩圈（騎車遵守單行道）。回傳 [[時間, 緯度, 經度], ...]"""
    s, n = min(base[0], GATE[0]) - 0.003, max(base[0], GATE[0]) + 0.003
    w, e = min(base[1], GATE[1]) - 0.003, max(base[1], GATE[1]) + 0.003
    roads = road_route.Roads(road_route.fetch((round(s, 3), round(w, 3), round(n, 3), round(e, 3))))
    push = roads.loops(GATE, n=1, lo=300, hi=600, rnd=rnd)
    out = road_route.timed(push, start_t, kmh=5)
    ride = roads.via([push[-1], base])
    out += road_route.timed(ride, out[-1][0] + 30, kmh=rnd.choice((24, 27)))[1:]
    around = roads.loops(base, n=2, lo=500, hi=1000, rnd=rnd, walk=False)
    out += road_route.timed(around, out[-1][0] + 5, kmh=20)[1:]
    return [[int(t), round(la + rnd.uniform(-0.00002, 0.00002), 6), round(lo + rnd.uniform(-0.00002, 0.00002), 6)] for t, la, lo in out]


def rw(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def write_json(path: Path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def clear(quiet: bool = False) -> None:
    keep = [l for l in rw(svc.EVENT_LOG) if l.strip() and not json.loads(l).get("demo")]
    gone = len(rw(svc.EVENT_LOG)) - len(keep)
    svc.EVENT_LOG.write_text("".join(l + "\n" for l in keep), encoding="utf-8")
    for f in (web.ALERTS, web.REVIEWS, web.TRACKS):
        d = web.load(f)
        if d:
            write_json(f, {k: v for k, v in d.items() if not str(k).startswith("demo-")})
    write_json(relay.SIGHTINGS, [r for r in relay.load_sightings() if len(r) < 5])
    if (BACKUP / "uptime.json").exists():
        old, now = json.loads((BACKUP / "uptime.json").read_text()), web.load(web.UPTIME)
        for day, hours in old.items():
            if hours is None:
                now.pop(day, None)
            else:
                now[day] = hours
        write_json(web.UPTIME, now)
        (BACKUP / "uptime.json").unlink()
    if not quiet:
        print(f"已清掉 {gone} 筆示範事件，以及示範的警報、標記、軌跡、目擊、連線時段。")


def load() -> None:
    clear(quiet=True)
    rnd = random.Random(1222)                    # 固定亂數，每次產生的內容一樣
    HOME = home()
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    events, alerts, reviews, uptime_add, sights = [], {}, {}, {}, []
    seq = 0

    def at(day: datetime, h: int, m: int) -> datetime:
        return day.replace(hour=h, minute=m, second=rnd.randrange(60))

    def ev(t: datetime, kind: str, level: int, place: tuple, **kw) -> dict:
        nonlocal seq
        seq += 1
        e = {"type": kind, "level": level, "duration_s": kw.get("dur", 0.0), "bursts": kw.get("bursts", 1),
             "tilt_deg": kw.get("tilt", -1), "seq": seq, "uptime_s": 3600 + seq * 97,
             "received_at": t.strftime("%Y-%m-%d %H:%M:%S"), "id": f"demo-{t:%Y%m%d%H%M%S}-{seq}", "demo": True,
             "lat": round(place[0] + rnd.uniform(-0.00006, 0.00006), 6), "lon": round(place[1] + rnd.uniform(-0.00006, 0.00006), 6), "gps_fix": True}
        events.append(e)
        if kw.get("review"):
            reviews[e["id"]] = kw["review"]
        return e

    for back in range(DAYS, 0, -1):
        day = today - timedelta(days=back)
        weekday = day.weekday() < 5
        # 有連線的時段：平日在學校 8–17 點、晚上在住處 19–23 點；假日只有下午到晚上
        hours = (list(range(8, 18)) + list(range(19, 24))) if weekday else list(range(14, 24))
        uptime_add[day.strftime("%Y-%m-%d")] = hours
        # 學校停車場：人多，常被停車的人碰到，多半是誤報
        if weekday:
            for _ in range(rnd.choice((0, 1, 1, 2))):
                t = at(day, rnd.choice((8, 9, 12, 13, 17)), rnd.randrange(60))
                ev(t, "vibration", 2, SCHOOL, dur=round(rnd.uniform(3.0, 4.2), 1), review=rnd.choice(("false_alarm", "false_alarm", None)))
        # 晚上停在住處附近：偶爾有人坐上來或搖車
        if rnd.random() < 0.45:
            t = at(day, rnd.choice((20, 21, 22, 23)), rnd.randrange(60))
            ev(t, "vibration", 2, HOME, bursts=3, dur=round(rnd.uniform(0.8, 1.6), 1))
        if back in (11, 4):                       # 每週一次測試警報
            ev(at(day, 18, 5), "test", 2, SCHOOL)

    # 幾個比較嚴重的事件，讓風險、再犯、夜間都有例子
    d = today - timedelta(days=9)
    e1 = at(d, 23, 41)
    ev(e1, "vibration", 2, HOME, dur=3.6, review="confirmed")
    ev(e1 + timedelta(seconds=74), "vibration", 3, HOME, bursts=3, dur=1.2, review="confirmed")
    ev(e1 + timedelta(seconds=133), "vibration", 4, HOME, dur=5.1, review="confirmed")
    d = today - timedelta(days=6)
    ev(at(d, 2, 17), "tipover", 2, HOME, tilt=78, review="confirmed")
    uptime_add[d.strftime("%Y-%m-%d")] = sorted(set(uptime_add[d.strftime("%Y-%m-%d")]) | {0, 1, 2, 3})
    # 有一晚車子停在海大濱海校門被牽走：校門附近繞一圈，再騎到住處那一帶繞兩圈；車上 GPS 記下路線，裝了 App 的手機在路上也看到它
    d = today - timedelta(days=3)
    t0 = at(d, 22, 48)
    ev(t0 - timedelta(seconds=40), "vibration", 2, GATE, dur=3.3, review="confirmed")
    ev(t0, "moved", 2, GATE, review="confirmed")
    track = stolen_route(rnd, t0.timestamp(), HOME)
    # 路上裝了 App 的手機看到它：校門附近 1 次、騎車途中 1 次、住處附近繞圈時 2 次
    for i in (len(track) // 4, len(track) * 2 // 3, len(track) * 5 // 6, len(track) - 1):
        sights.append([track[i][0] + 8, track[i][1] + 0.00004, track[i][2] - 0.00003, rnd.choice((9, 14, 22)), "demo"])
    # 平常停在學校，也會被路過的 App 看到
    for back in range(DAYS, 0, -1):
        day = today - timedelta(days=back)
        if day.weekday() < 5 and rnd.random() < 0.6:
            t = at(day, rnd.choice((10, 14, 16)), rnd.randrange(60))
            sights.append([int(t.timestamp()), round(SCHOOL[0] + rnd.uniform(-0.0001, 0.0001), 6), round(SCHOOL[1] + rnd.uniform(-0.0001, 0.0001), 6), rnd.choice((8, 12, 30)), "demo"])

    # 寫入：事件照時間插進真的紀錄裡
    real = [json.loads(l) for l in rw(svc.EVENT_LOG) if l.strip()]
    allev = sorted(real + events, key=lambda e: e.get("received_at", ""))
    svc.EVENT_LOG.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in allev), encoding="utf-8")
    for e in events:                              # 警報文字用和真的警報一樣的固定範本，不假裝是 AI 寫的
        n, why = svc.rule_risk(e)
        risk = None if e["type"] == "test" else svc.RISKS[n]
        alerts[e["id"]] = {"text": svc.template_alert(e), "by": "template", "notified": False, "risk": risk, "why": [] if risk is None else why, "ai": None}
    write_json(web.ALERTS, {**web.load(web.ALERTS), **alerts})
    write_json(web.REVIEWS, {**web.load(web.REVIEWS), **reviews})
    write_json(web.TRACKS, {**web.load(web.TRACKS), "demo-track": track})
    write_json(relay.SIGHTINGS, sorted(relay.load_sightings() + sights, key=lambda r: r[0]))
    BACKUP.mkdir(exist_ok=True)
    up = web.load(web.UPTIME)
    (BACKUP / "uptime.json").write_text(json.dumps({k: up.get(k) for k in uptime_add}))
    for k, hours in uptime_add.items():
        up[k] = sorted(set(up.get(k, [])) | set(hours))
    write_json(web.UPTIME, up)
    real_alarms = sum(e["type"] != "test" for e in events)
    print(f"已載入 {len(events)} 筆示範事件（{real_alarms} 次警報、{len(events) - real_alarms} 次測試），"
          f"{len(reviews)} 筆標記、1 條移動軌跡、{len(sights)} 筆手機目擊，涵蓋 {DAYS} 天。")
    print("網頁重新整理就會看到；要清掉：platform/.venv/bin/python tools/demo_data.py clear")


if __name__ == "__main__":
    {"load": load, "clear": clear}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: print(__doc__))()
