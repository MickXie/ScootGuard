// 儀表板的資料：型別、API 呼叫、格式化。資料來自 platform/web_server.py
export type NodeStatus = {
  armed: boolean; gps_fix: boolean; sats: number; sats_view: number; lat: number | null; lon: number | null; fix_age_s?: number;
  tilt_deg: number; queued: number; thr?: number; sens?: number; vol?: number; style?: number; tracking?: boolean; auto?: boolean; lock_by?: "manual" | "phone" | "boot";
  phone?: "none" | "pairing" | "near" | "away"; phone_rssi?: number | null; rssi?: number; last_cmd?: string; uptime_s: number;
  power?: "pc" | "usb"; power_min?: number; batt?: number; helpers?: number; net_off?: boolean; via?: "relay"; fw?: string; ota?: string; cpu_mhz?: number;
};
export type Secret = "deepseek" | "anthropic" | "telegram";
export type State = {
  platform: boolean; online: boolean; link?: "wifi" | "relay" | "phone" | null; age_s: number | null; status: NodeStatus | null; map: string | null; place?: { lat: number; lon: number; at: number; live: boolean; src?: "gps" | "phone"; acc?: number } | null;
  trace: [number, number, number][];           // [幾秒前（負數）, 0.5 秒內的最大搖晃幅度（g）, 傾斜角]
  llm: string | null; llm_ok: boolean; llm_note?: string; telegram: boolean;
  keys?: Record<Secret, boolean>; tg_bind?: { cmd: string; url: string | null } | null;
  phone?: { code: string; apk?: boolean };
  phone_near?: boolean;
  sighting?: { ago_s: number; armed: boolean; wifi: boolean; net_off: boolean; alarm: boolean; queued: number; mins: number | null; lat?: number; lon?: number; acc?: number | null; rssi?: number } | null;
  relay?: { url: string | null; ago_s: number | null; count: number }; fw?: { sha256: string; size: number; built: number } | null;
};
export type Review = "pending" | "confirmed" | "false_alarm";
export type Ev = {
  id: string; type: string; level: number; duration_s: number; bursts: number; tilt_deg: number; seq: number; received_at: string;
  demo?: boolean; map: string | null; alert: { text: string; by: "llm" | "template"; ai?: string | null; notified: boolean; risk?: "低" | "中" | "高"; why?: string[] } | null; review: Review;
};
/** 手機目擊：[時間（秒）, 緯度, 經度, 誤差公尺, "demo"（示範資料才有）] */
export type Sight = [number, number, number, number | null, string?];
export type Log = { events: Ev[]; uptime: Record<string, number[]>; track?: [number, number, number][] | null; track_demo?: boolean; sightings?: Sight[] };
export type Command = "find" | "arm" | "disarm" | "test" | "pair" | "unpair" | "auto_on" | "auto_off" | "net_off" | "net_on" | `sens_${0 | 1 | 2}` | `vol_${0 | 1 | 2}` | `style_${0 | 1 | 2}`;

export const api = <T,>(p: string): Promise<T> => fetch(p, { cache: "no-store" }).then((r) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); });
export const post = <T,>(p: string, body: unknown): Promise<T> =>
  fetch(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .then(async (r) => { const j = await r.json(); if (!r.ok) throw new Error(j.error || String(r.status)); return j; });

// ---------- 格式 ----------
export const WD = ["日", "一", "二", "三", "四", "五", "六"];
export const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const when = (ev: Ev) => new Date(ev.received_at.replace(" ", "T"));
export const isNight = (h: number) => h >= 22 || h < 6;
export const ago = (s: number) => (s < 60 ? `${Math.max(0, Math.round(s))} 秒前` : s < 3600 ? `${Math.round(s / 60)} 分鐘前` : s < 86400 ? `${Math.round(s / 3600)} 小時前` : `${Math.round(s / 86400)} 天前`);
export const stamp = (ev: Ev) => { const d = when(ev); return `${d.getMonth() + 1}/${d.getDate()}（${WD[d.getDay()]}）${ev.received_at.slice(11, 16)}`; };

export const TYPE: Record<string, string> = { vibration: "車身被搖晃", tipover: "車子傾倒", moved: "車子被移走", test: "測試警報" };
export const LEVEL: Record<number, string> = { 2: "第一次", 3: "2 分鐘內再犯", 4: "持續騷擾" };
export const detail = (ev: Ev) => ev.type === "test" ? "從網頁或指令觸發，不是真的有人動車"
  : ev.type === "moved" ? "離停車位置超過 100 公尺"
  : ev.type === "tipover" ? `傾斜 ${ev.tilt_deg}°，超過 45° 且持續 2 秒`
  : ev.bursts >= 3 ? "30 秒內晃了 3 次" : `連續搖晃 ${ev.duration_s} 秒`;

/** 現在的鎖是誰上的、手機在不在 */
export const lockWhy = (s: NodeStatus) => {
  const by = s.lock_by === "phone" ? (s.armed ? "手機走遠，車子自動上鎖。" : "手機靠近，車子自動解鎖。") : s.lock_by === "manual" ? (s.armed ? "你手動上鎖。" : "你手動解鎖。") : "維持上次關機前的狀態。";
  return by + (s.phone === "none" ? "還沒配對手機，只能手動上鎖。" : s.auto === false ? "自動上鎖已關閉。" : s.armed ? "手機靠近就會自動解鎖。" : "手機走遠 10 秒後會自動上鎖。");
};

/** 供電：接電腦沒有電量問題；行動電源或充電器讀不到剩幾 %，只能說用了多久 */
export const powerText = (s: NodeStatus) => s.batt != null ? `電池 ${s.batt}%${s.batt < 20 ? "，請充電" : ""}` : !s.power ? "—" : s.power === "pc" ? "接電腦（不限）"
  : `行動電源，已用 ${(s.power_min ?? 0) < 60 ? `${s.power_min ?? 0} 分鐘` : `${Math.floor((s.power_min ?? 0) / 60)} 小時 ${(s.power_min ?? 0) % 60} 分`}`;
/** 這筆狀態怎麼送來的 */
export const linkText = (s: NodeStatus, link?: State["link"]) =>
  link === "phone" ? "附近手機聽得到（藍牙廣播）" : s.via === "relay" ? "手機藍牙轉送" : s.rssi != null ? `Wi-Fi ${s.rssi} dBm` : "Wi-Fi";

/** 最近 2 分鐘內的警報：總覽和即時頁用它決定要不要變紅 */
export const recentAlarm = (log: Log | null) => {
  const ev = log?.events[0];
  return ev && Date.now() - when(ev).getTime() < 120000 ? ev : null;
};
