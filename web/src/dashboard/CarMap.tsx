// 小地圖：車子的位置和被移走後的路線。底圖是 OpenStreetMap，沒有定位過就不放車子標記。
import { useEffect, useRef, useState } from "react";
import * as L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Icon } from "../shared/Icon";
import { ago, type Log, type State } from "./api";

const TAIWAN: L.LatLngTuple = [23.75, 121];
const meters = (t: [number, number, number][]) => t.slice(1).reduce((s, p, i) => s + L.latLng(p[1], p[2]).distanceTo([t[i][1], t[i][2]]), 0);
const far = (m: number) => (m < 1000 ? `${Math.round(m)} 公尺` : `${(m / 1000).toFixed(1)} 公里`);
const clock = (s: number) => new Date(s * 1000).toTimeString().slice(0, 5);

export function CarMap({ st, log, big }: { st: State | null; log: Log | null; big?: boolean }) {
  const box = useRef<HTMLDivElement>(null), map = useRef<L.Map | null>(null), layer = useRef<L.LayerGroup | null>(null), shown = useRef("");
  const [noTiles, setNoTiles] = useState(false);
  const p = st?.place ?? null, s = st?.status, track = log?.track && log.track.length > 1 ? log.track : null;
  const key = JSON.stringify([p && [p.lat, p.lon], p?.live, track?.length, track?.[0][0]]);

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
    if (p) L.marker([p.lat, p.lon], { icon: L.divIcon({ className: `cm-car${p.live ? " live" : ""}`, iconSize: [22, 22] }), title: "車子", keyboard: false }).addTo(g);
    if (track) m.fitBounds(L.latLngBounds([...track.map(([, la, lo]) => [la, lo] as L.LatLngTuple), ...(p ? [[p.lat, p.lon] as L.LatLngTuple] : [])]), { padding: [36, 36], maxZoom: 17, animate: false });
    else if (p) { if (first || m.getZoom() < 14) m.setView([p.lat, p.lon], 17, { animate: false }); else m.panTo([p.lat, p.lon], { animate: false }); }
  }, [key]);

  const secs = p ? Math.max(0, Date.now() / 1000 - p.at) : 0;
  return (
    <div className={`cm${big ? " big" : ""}`}>
      <div className="cm-box"><div ref={box} className="cm-map" role="region" aria-label={p ? "車子位置的地圖" : "地圖，還沒有車子的位置"} />
        {!p && <div className="cm-none"><b>還沒有定位</b><p>{s && s.sats_view > 0 ? `看得到 ${s.sats_view} 顆衛星，還算不出位置。` : "目前收不到衛星訊號。"}GPS 要在戶外才容易定位；室內找車請按「讓車子出聲」。</p></div>}
        {noTiles && <div className="cm-off">底圖載入失敗，要有網路才看得到街道</div>}</div>
      {p && <div className="cm-bar"><span><i className="car" />{p.live && st?.online ? "即時位置" : `最後位置（${ago(secs)}）`}</span><span className="num">{p.lat.toFixed(5)}, {p.lon.toFixed(5)}</span>
        <a className="btn small" href={st?.map ?? `https://maps.google.com/?q=${p.lat},${p.lon}`} target="_blank" rel="noreferrer"><Icon name="pin" />用 Google 地圖開啟</a></div>}
      {track && <p className="cm-trk"><i />{clock(track[0][0])} 到 {clock(track[track.length - 1][0])} 移動了 {far(meters(track))}。{s?.tracking ? "正在記錄，沒網路時先存在車上。" : "已停止記錄。"}</p>}
    </div>
  );
}
