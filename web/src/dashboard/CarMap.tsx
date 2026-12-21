// 小地圖：車子的位置和被移走後的路線。底圖是 OpenStreetMap，沒有定位過就不放車子標記。
import { useEffect, useRef, useState } from "react";
import * as L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Icon } from "../shared/Icon";
import { ago, type Log, type Sight, type State } from "./api";

const TAIWAN: L.LatLngTuple = [23.75, 121];
const meters = (t: [number, number, number][]) => t.slice(1).reduce((s, p, i) => s + L.latLng(p[1], p[2]).distanceTo([t[i][1], t[i][2]]), 0);
const far = (m: number) => (m < 1000 ? `${Math.round(m)} 公尺` : `${(m / 1000).toFixed(1)} 公里`);
const clock = (s: number) => new Date(s * 1000).toTimeString().slice(0, 5);
const day = (s: number) => { const d = new Date(s * 1000); return `${d.getMonth() + 1}/${d.getDate()}`; };
/** 最近一段手機目擊：從最新一筆往回，前後相隔不到 30 分鐘的串在一起 */
function lastTrip(all: Sight[] | undefined): Sight[] {
  if (!all?.length) return [];
  const out = [all[all.length - 1]];
  for (let i = all.length - 2; i >= 0 && out[0][0] - all[i][0] < 1800; i--) out.unshift(all[i]);
  return out;
}

export function CarMap({ st, log, big }: { st: State | null; log: Log | null; big?: boolean }) {
  const box = useRef<HTMLDivElement>(null), map = useRef<L.Map | null>(null), layer = useRef<L.LayerGroup | null>(null), shown = useRef("");
  const [noTiles, setNoTiles] = useState(false), [showOld, setShowOld] = useState(false);
  // 路線只畫 24 小時內的：舊的路線（例如幾天前的示範資料）和現在的位置放在一起，地圖會縮得很遠、看起來像位置錯了
  const fresh = (t?: number) => t != null && Date.now() / 1000 - t < 86400;
  const p = st?.place ?? null, s = st?.status;
  // 超過 24 小時的路線不自動畫，地圖下方給一個按鈕「看 x/x 的移動路線」
  const anyTrack = log?.track && log.track.length > 1 ? log.track : null;
  const oldTrack = !!anyTrack && !!p && !fresh(anyTrack[anyTrack.length - 1][0]);
  const track = anyTrack && (!oldTrack || showOld) ? anyTrack : null;
  const trip = lastTrip(log?.sightings), seen = trip.length && (fresh(trip[trip.length - 1][0]) || !p) ? trip : null;
  // 都在 100 公尺內就是停在同一個地方（手機 GPS 會飄），只畫點、不連成路線
  const moved = !!seen && seen.some(([, la, lo]) => L.latLng(la, lo).distanceTo([seen[0][1], seen[0][2]]) > 100);
  const key = JSON.stringify([showOld, p && [p.lat, p.lon], p?.live, track?.length, track?.[0][0], seen?.length, seen?.[seen.length - 1]?.[0]]);

  useEffect(() => {
    const m = L.map(box.current!, { zoomControl: false, scrollWheelZoom: false, fadeAnimation: false }).setView(TAIWAN, 7);
    L.control.zoom({ position: "bottomright", zoomInTitle: "放大", zoomOutTitle: "縮小" }).addTo(m);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a>' })
      .on("tileerror", () => setNoTiles(true)).on("tileload", () => setNoTiles(false)).addTo(m);
    m.attributionControl.setPrefix(false);
    layer.current = L.layerGroup().addTo(m); map.current = m;
    const ro = new ResizeObserver(() => m.invalidateSize()); ro.observe(box.current!);
    return () => { ro.disconnect(); m.remove(); map.current = null; shown.current = ""; };
  }, []);

  useEffect(() => {
    const m = map.current, g = layer.current;
    if (!m || !g || shown.current === key) return;
    const first = !shown.current; shown.current = key;
    g.clearLayers();
    if (track) {
      const line = track.map(([, la, lo]) => [la, lo] as L.LatLngTuple);
      L.polyline(line, { className: "cm-line" }).addTo(g);
      L.marker(line[0], { icon: L.divIcon({ className: "cm-start", iconSize: [16, 16] }), title: "停車處", keyboard: false }).addTo(g);
    }
    if (seen) {
      const pts = seen.map(([, la, lo]) => [la, lo] as L.LatLngTuple);
      if (moved) L.polyline(pts, { className: "cm-seen-line" }).addTo(g);
      seen.forEach(([at, la, lo, acc]) => L.circleMarker([la, lo], { radius: 5, className: "cm-seen" }).bindTooltip(`${day(at)} ${clock(at)} 有手機看到車子${acc != null ? `（誤差約 ${acc} 公尺）` : ""}`).addTo(g));
    }
    if (p) L.marker([p.lat, p.lon], { icon: L.divIcon({ className: `cm-car${p.live ? " live" : ""}`, iconSize: [22, 22] }), title: "車子", keyboard: false }).addTo(g);
    const all = [...(track ?? []).map(([, la, lo]) => [la, lo] as L.LatLngTuple), ...(seen ?? []).map(([, la, lo]) => [la, lo] as L.LatLngTuple)];
    if (all.length) m.fitBounds(L.latLngBounds([...all, ...(p ? [[p.lat, p.lon] as L.LatLngTuple] : [])]), { padding: [36, 36], maxZoom: 17, animate: false });
    else if (p) { if (first || m.getZoom() < 14) m.setView([p.lat, p.lon], 17, { animate: false }); else m.panTo([p.lat, p.lon], { animate: false }); }
  }, [key]);

  const secs = p ? Math.max(0, Date.now() / 1000 - p.at) : 0;
  return (
    <div className={`cm${big ? " big" : ""}`}>
      <div className="cm-box"><div ref={box} className="cm-map" role="region" aria-label={p ? "車子位置的地圖" : "地圖，還沒有車子的位置"} />
        {!p && !seen && !track && <div className="cm-none"><b>還沒有定位</b><p>{s && s.sats_view > 0 ? `看得到 ${s.sats_view} 顆衛星，還算不出位置。` : "目前收不到衛星訊號。"}GPS 要在戶外才容易定位；室內找車請按「讓車子出聲」。</p></div>}
        {noTiles && <div className="cm-off">底圖載入失敗，要有網路才看得到街道</div>}</div>
      {p && <div className="cm-bar"><span><i className="car" />{p.src === "phone" ? `附近手機的位置（${ago(secs)}，誤差約 ${p.acc ?? 0} 公尺）` : p.live && st?.online ? "即時位置" : `最後位置（${ago(secs)}）`}</span><span className="num">{p.lat.toFixed(5)}, {p.lon.toFixed(5)}</span>
        <a className="btn small" href={st?.map ?? `https://maps.google.com/?q=${p.lat},${p.lon}`} target="_blank" rel="noreferrer"><Icon name="pin" />用 Google 地圖開啟</a></div>}
      {p?.src === "phone" && <p className="cm-trk">車上 GPS 還沒定位，先用旁邊那支手機（聽得到車子的藍牙，約 30 公尺內）自己的 GPS 位置代替。</p>}
      {seen && <p className="cm-trk seen"><i />{seen.length > 1 && moved ? `${day(seen[0][0])} ${clock(seen[0][0])} 到 ${clock(seen[seen.length - 1][0])}，有 ${seen.length} 次手機看到車子，虛線是串起來的路線。` : seen.length > 1 ? `${day(seen[0][0])} ${clock(seen[0][0])} 到 ${clock(seen[seen.length - 1][0])}，有 ${seen.length} 次手機看到車子，都在同一個地方附近（沒有移動）。` : `最後一次有手機看到車子：${day(seen[0][0])} ${clock(seen[0][0])}。`}位置是那支手機回報的。{seen.some((x) => x[4]) ? "（示範資料）" : ""}</p>}
      {track && <p className="cm-trk"><i />{oldTrack ? `${day(track[0][0])} ` : ""}{clock(track[0][0])} 到 {clock(track[track.length - 1][0])} 移動了 {far(meters(track))}，路線是車上 GPS 記的。{oldTrack ? "" : s?.tracking ? "正在記錄，沒網路時先存在車上。" : "已停止記錄。"}{log?.track_demo ? "（示範資料）" : ""}</p>}
      {oldTrack && <p className="cm-old"><button className="btn small ghost" onClick={() => setShowOld(!showOld)}>{showOld ? "收起舊路線，回到現在位置" : `看 ${day(anyTrack![0][0])} 的移動路線${log?.track_demo ? "（示範）" : ""}`}</button></p>}
    </div>
  );
}
