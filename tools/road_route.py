"""沿真實道路算路線（示範資料用）：OpenStreetMap 道路 + 自己算最短路，不呼叫導航服務。

- 只走機車能走的路（不走人行道、階梯、步道、高速公路、私人道路），遵守單行道，所以不會穿過房子、不會跨海。
- 道路資料用 Overpass API 抓一個矩形範圍，存在 tools/.osm_cache/（不上 GitHub），之後不再連網。
"""

import heapq
import json
import math
import urllib.parse
import urllib.request
from pathlib import Path

CACHE = Path(__file__).resolve().parent / ".osm_cache"
ROADS = "primary|primary_link|secondary|secondary_link|tertiary|tertiary_link|unclassified|residential|living_street|service"


def meters(a, b) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(h))


def fetch(bbox: tuple) -> list:
    """bbox = (南, 西, 北, 東)。回傳 Overpass 的 ways（含 geometry 與節點編號）。"""
    CACHE.mkdir(exist_ok=True)
    f = CACHE / ("roads_" + "_".join(f"{x:.3f}" for x in bbox) + ".json")
    if f.exists():
        return json.loads(f.read_text())
    for old in CACHE.glob("roads_*.json"):        # 之前抓過、範圍涵蓋得到的就直接用，不必再連網
        s, w, nn, e = (float(x) for x in old.stem.split("_")[1:])
        if s <= bbox[0] and w <= bbox[1] and nn >= bbox[2] and e >= bbox[3]:
            return json.loads(old.read_text())
    q = f'[out:json][timeout:60];way["highway"~"^({ROADS})$"]({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]});out geom;'
    err = None
    for url in ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter", "https://overpass-api.de/api/interpreter"):
        req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(), headers={"User-Agent": "ScootGuard-demo-data"})
        try:
            ways = json.loads(urllib.request.urlopen(req, timeout=90).read())["elements"]
            break
        except Exception as e:                    # 伺服器忙（502/504）就換一台
            err = e
    else:
        raise RuntimeError(f"抓不到道路資料：{err}")
    f.write_text(json.dumps(ways))
    return ways


class Roads:
    def __init__(self, ways: list):
        self.pos, self.adj = {}, {}
        for w in ways:
            tg = w.get("tags", {})
            if tg.get("access") in ("private", "no") or tg.get("motor_vehicle") == "no" or tg.get("motorcycle") == "no":
                continue
            if tg.get("service") in ("parking_aisle", "driveway"):
                continue
            ow = tg.get("oneway", "no")
            ids, geo = w["nodes"], w["geometry"]
            for n, g in zip(ids, geo):
                self.pos[n] = (g["lat"], g["lon"])
            for a, b in zip(ids, ids[1:]):
                d = meters(self.pos[a], self.pos[b])
                if ow != "-1":
                    self.adj.setdefault(a, []).append((b, d))
                if ow in ("no", "-1", "false", "0") or tg.get("oneway:motorcycle") == "no":
                    self.adj.setdefault(b, []).append((a, d))
        # 只留最大的連通區（避免吸附到不連通的小段路）
        big = max(self._reach_sets(), key=len)
        self.adj = {n: [(m, d) for m, d in e if m in big] for n, e in self.adj.items() if n in big}
        self.nodes = [n for n in big if n in self.adj]
        # 牽著車用走的：可以逆向走單行道（不分方向）
        self.walk = {}
        for a, e in self.adj.items():
            for b, d in e:
                self.walk.setdefault(a, {})[b] = d; self.walk.setdefault(b, {})[a] = d

    def _reach_sets(self):
        und = {}
        for a, e in self.adj.items():
            for b, _ in e:
                und.setdefault(a, set()).add(b); und.setdefault(b, set()).add(a)
        seen = set()
        for s in und:
            if s in seen:
                continue
            comp, st = set(), [s]
            while st:
                x = st.pop()
                if x in comp:
                    continue
                comp.add(x); st.extend(und[x] - comp)
            seen |= comp
            yield comp

    def snap(self, p) -> int:
        return min(self.nodes, key=lambda n: meters(self.pos[n], p))

    def dijkstra(self, a: int, walk: bool = False, stop: int | None = None):
        g = self.walk if walk else self.adj
        dist, prev, h = {a: 0.0}, {}, [(0.0, a)]
        while h:
            d, x = heapq.heappop(h)
            if x == stop:
                break
            if d > dist[x]:
                continue
            for y, w in (g.get(x, {}).items() if walk else g.get(x, ())):
                if d + w < dist.get(y, 1e18):
                    dist[y], prev[y] = d + w, x
                    heapq.heappush(h, (d + w, y))
        return dist, prev

    def path(self, a: int, b: int, walk: bool = False) -> list:
        dist, prev = self.dijkstra(a, walk, b)
        if b not in dist:
            raise ValueError("兩點之間沒有可以走的路")
        out = [b]
        while out[-1] != a:
            out.append(prev[out[-1]])
        return out[::-1]

    def loops(self, home, n: int = 2, lo: float = 350, hi: float = 700, rnd=None, walk: bool = True) -> list:
        """從 home 出發、沿巷子繞回來的圈。挑重複走的路最少的 n 圈，彼此盡量不一樣。回傳座標串。
        walk=True 是牽車用走的（可以逆向）；False 是騎車（遵守單行道）。"""
        import random
        rnd = rnd or random.Random(0)
        h = self.snap(home)
        dh, ph = self.dijkstra(h, walk=walk)
        cand = [x for x, d in dh.items() if lo / 4 <= d <= hi / 2.5]
        cand = rnd.sample(cand, min(70, len(cand)))
        trees = {x: self.dijkstra(x, walk=walk) for x in cand}

        def back(prev, a, b):
            out = [b]
            while out[-1] != a:
                out.append(prev[out[-1]])
            return out[::-1]
        found = []
        for i, x in enumerate(cand):
            for y in cand[i + 1:]:
                dxy, dyh = trees[x][0].get(y), trees[y][0].get(h)
                if dxy is None or dyh is None:
                    continue
                total = dh[x] + dxy + dyh
                if not lo <= total <= hi:
                    continue
                route = back(ph, h, x) + back(trees[x][1], x, y)[1:] + back(trees[y][1], y, h)[1:]
                edges = [frozenset(e) for e in zip(route, route[1:])]
                seen, rep = set(), 0.0
                for e, (a, b) in zip(edges, zip(route, route[1:])):
                    if e in seen:
                        rep += self.walk[a][b]
                    seen.add(e)
                found.append((rep / total, route, set(edges)))
        found.sort(key=lambda f: f[0])
        pick = []
        for score, route, es in found:
            if all(len(es & q[2]) < 0.4 * len(es) for q in pick):
                pick.append((score, route, es))
            if len(pick) == n:
                break
        out = [h]
        for _, route, _ in pick:
            out += route[1:]
        return [self.pos[x] for x in out]

    def via(self, points: list) -> list:
        """依序經過 points（座標），回傳整條路線的座標。"""
        ns = [self.snap(p) for p in points]
        line = [ns[0]]
        for a, b in zip(ns, ns[1:]):
            line += self.path(a, b)[1:]
        return [self.pos[n] for n in line]


def timed(line: list, start: float, kmh: float, every_s: float = 5) -> list:
    """沿路線用固定速度走，每 every_s 秒取一點：[[時間, 緯度, 經度], ...]"""
    v = kmh / 3.6
    out, t, left = [[start, *line[0]]], start, every_s * v
    for a, b in zip(line, line[1:]):
        seg = meters(a, b)
        pos = 0.0
        while seg - pos >= left:
            pos += left
            f = pos / seg
            t += every_s
            out.append([t, a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f])
            left = every_s * v
        left -= seg - pos
    t += every_s * (1 - left / (every_s * v))
    out.append([t, *line[-1]])
    return out
