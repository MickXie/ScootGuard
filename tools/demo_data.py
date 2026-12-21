"""展示用的示範資料：模擬過去 2 週車子停在學校和市區的紀錄。

    platform/.venv/bin/python tools/demo_data.py load     # 載入（會先清掉舊的示範資料，可以重複執行）
    platform/.venv/bin/python tools/demo_data.py clear    # 全部清掉，回到只有真的紀錄

每一筆都帶 "demo": true（軌跡和目擊是 "demo" 欄），網頁會標「示範」，AI 回答時也知道是示範資料。
真的紀錄不會被改：事件、警報、誤報標記只加不刪；每天的連線時段先備份在 platform/.demo_backup/，clear 時還原。
平台開著也可以執行，網頁重新整理就會看到。
"""

import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

PLATFORM = Path(__file__).resolve().parent.parent / "platform"
sys.path.insert(0, str(PLATFORM))
import alert_service as svc  # noqa: E402
import relay  # noqa: E402
import web_server as web  # noqa: E402

BACKUP = PLATFORM / ".demo_backup"
DAYS = 14
# 停車的地方：海大校園機車停車場、基隆市區（公開地點，不是誰的住處）
SCHOOL = (25.14960, 121.77670)
TOWN = (25.12880, 121.74060)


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
        # 有連線的時段：平日在學校 8–17 點、晚上在市區 19–23 點；假日只有下午到晚上
        hours = (list(range(8, 18)) + list(range(19, 24))) if weekday else list(range(14, 24))
        uptime_add[day.strftime("%Y-%m-%d")] = hours
        # 學校停車場：人多，常被停車的人碰到，多半是誤報
        if weekday:
            for _ in range(rnd.choice((0, 1, 1, 2))):
                t = at(day, rnd.choice((8, 9, 12, 13, 17)), rnd.randrange(60))
                ev(t, "vibration", 2, SCHOOL, dur=round(rnd.uniform(3.0, 4.2), 1), review=rnd.choice(("false_alarm", "false_alarm", None)))
        # 晚上在市區：偶爾有人坐上來或搖車
        if rnd.random() < 0.45:
            t = at(day, rnd.choice((20, 21, 22, 23)), rnd.randrange(60))
            ev(t, "vibration", 2, TOWN, bursts=3, dur=round(rnd.uniform(0.8, 1.6), 1))
        if back in (11, 4):                       # 每週一次測試警報
            ev(at(day, 18, 5), "test", 2, SCHOOL)

    # 幾個比較嚴重的事件，讓風險、再犯、夜間都有例子
    d = today - timedelta(days=9)
    e1 = at(d, 23, 41)
    ev(e1, "vibration", 2, TOWN, dur=3.6, review="confirmed")
    ev(e1 + timedelta(seconds=74), "vibration", 3, TOWN, bursts=3, dur=1.2, review="confirmed")
    ev(e1 + timedelta(seconds=133), "vibration", 4, TOWN, dur=5.1, review="confirmed")
    d = today - timedelta(days=6)
    ev(at(d, 2, 17), "tipover", 2, TOWN, tilt=78, review="confirmed")
    uptime_add[d.strftime("%Y-%m-%d")] = sorted(set(uptime_add[d.strftime("%Y-%m-%d")]) | {0, 1, 2, 3})
    # 有一晚車子被牽走約 400 公尺：車上的 GPS 記下路線，裝了 App 的手機在路上也看到它
    d = today - timedelta(days=3)
    t0 = at(d, 22, 48)
    ev(t0 - timedelta(seconds=40), "vibration", 2, TOWN, dur=3.3, review="confirmed")
    ev(t0, "moved", 2, (TOWN[0] + 0.0009, TOWN[1] + 0.0004), review="confirmed")
    route = [(TOWN[0] + i * 0.00045, TOWN[1] + i * 0.00022 + (0.00015 if i % 3 == 1 else 0)) for i in range(9)]
    track = [[int((t0 + timedelta(seconds=i * 25)).timestamp()) - 60, round(la, 6), round(lo, 6)] for i, (la, lo) in enumerate(route)]
    for i in (2, 5, 8):
        sights.append([track[i][0] + 8, track[i][1] + 0.00003, track[i][2] - 0.00002, rnd.choice((9, 14, 22)), "demo"])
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
