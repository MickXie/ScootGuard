// 儀表板共用的小元件
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Icon, type IconName } from "../shared/Icon";
import { useCountUp } from "../shared/motion";
import { api, post, type Command, type State } from "./api";

export function Num({ v }: { v: number }) {
  const shown = useCountUp(v);
  return <>{shown.toFixed(Number.isInteger(v) ? 0 : 1)}</>;
}

export function Pill({ kind = "", dot = true, children }: { kind?: string; dot?: boolean; children: ReactNode }) {
  return <span className={`pill ${kind}`}>{dot && <i />}{children}</span>;
}

export const Card = ({ icon, title, right, children, className = "" }: {
  icon?: IconName; title?: ReactNode; right?: ReactNode; children?: ReactNode; className?: string;
}) => (
  <article className={`card ${className}`}>
    {title && <div className="card-hd"><h3>{icon && <span className="ic"><Icon name={icon} /></span>}{title}</h3>{right}</div>}
    {children}
  </article>
);

export function Kpi({ label, val, unit, sub, warn }: { label: string; val: number; unit: string; sub?: string; warn?: boolean }) {
  return (
    <div className={`kpi${warn ? " warn" : ""}`}>
      <div className="lb">{label}</div>
      <div className="val num"><Num v={val} /><small>{unit}</small></div>
      <div className="ft">{sub}</div>
    </div>
  );
}

/* ---------- 對車子下指令：送出後，等車子回報同一個編號才算完成 ---------- */
const WORD: Partial<Record<Command, [IconName, string, string]>> = {
  find: ["sound", "讓車子出聲", "車子出聲了：「我在這裡！我在這裡！」"],
  arm: ["lock", "上鎖", "已上鎖，防盜啟動"],
  disarm: ["unlock", "解鎖", "已解鎖，現在碰車不會發出警報"],
  test: ["bell", "測試警報", "測試警報播完了，AI 正在寫通知"],
  net_on: ["signal", "恢復網路", "車子恢復用 Wi-Fi 連線"],
};
/** 送出指令，等車子回報同一個編號；20 秒沒回報就當作失敗 */
export async function runCommand(c: Command, alive: () => boolean = () => true) {
  const { id } = await post<{ id: string }>("/api/command", { cmd: c });
  const end = Date.now() + 45000;   // 靠手機轉送時要等廣播（10 秒一次）再連線，比 Wi-Fi 慢
  while (Date.now() < end && alive()) {
    await new Promise((r) => setTimeout(r, 500));
    if ((await api<State>("/api/state").catch(() => null))?.status?.last_cmd === id) return true;
  }
  return false;
}
export function Commands({ st, list, onDone }: { st: State | null; list: Command[]; onDone?: () => void }) {
  const [busy, setBusy] = useState<Command | null>(null);
  const [msg, setMsg] = useState<{ t: string; ok: boolean } | null>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const run = async (c: Command) => {
    setBusy(c); setMsg({ t: "已送出，等車子回報⋯", ok: true });
    try {
      const done = await runCommand(c, () => alive.current);
      if (alive.current) setMsg(done ? { t: WORD[c]![2], ok: true } : { t: "20 秒內沒有收到車子的回報，請確認車子有連線", ok: false });
    } catch (e) { if (alive.current) setMsg({ t: e instanceof TypeError ? "連不到平台，請確認 start.sh 還在執行" : (e as Error).message, ok: false }); }
    if (alive.current) { setBusy(null); onDone?.(); }
  };
  const armed = !!st?.status?.armed, off = !!busy || !(st?.online || st?.phone_near), main: Command = armed ? "disarm" : "arm";
  const note = msg?.t ?? (st && !st.online ? (st.phone_near ? "車子沒有 Wi-Fi：指令會由附近裝了 App 的手機帶過去，要等幾秒" : "車子沒有連線，現在不能下指令") : "");
  return (
    <div className="ctl">
      <button className={`lockbtn${armed ? " on" : ""}`} disabled={off} onClick={() => run(main)}>
        <span className="lk"><Icon name={armed ? "lock" : "unlock"} /></span>
        <span className="tx"><b>{busy === main ? "等車子回報⋯" : armed ? "已上鎖" : "未上鎖"}</b><small>{armed ? "點一下解鎖" : "點一下上鎖"}</small></span>
        <Icon name="right" className="go" />
      </button>
      <div className="ctl-row">{list.map((c) => (
        <button key={c} disabled={off} onClick={() => run(c)}><Icon name={WORD[c]![0]} /><span>{busy === c ? "執行中⋯" : WORD[c]![1]}</span></button>))}</div>
      <p className={`msg cmd-msg${msg ? (msg.ok ? " ok" : " err") : ""}`} role="status">{note}</p>
    </div>
  );
}

/* ---------- 上鎖方式：手機鑰匙、靈敏度、音量 ---------- */
export function LockCard({ st, onDone }: { st: State | null; onDone?: () => void }) {
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const s = st?.status, off = busy || !(st?.online || st?.phone_near);
  const go = async (c: Command) => {
    setBusy(true); setErr("");
    try {
      if (!(await runCommand(c))) setErr("20 秒內沒有收到車子的回報");
      else if (c === "pair" && window.ScootGuardApp?.pairKey) {      // 在 App 裡：由 App 發起配對，系統會跳配對視窗
        const r = window.ScootGuardApp.pairKey();
        setErr({ started: "", no_device: "這支手機還沒聽到車子的藍牙，靠近車子一點，等幾秒再按一次。", bonded: "這支手機之前配對過舊的 ScootGuard：到「設定 → 藍牙」把 ScootGuard 取消配對，再按一次。", no_permission: "App 沒有藍牙權限：到手機設定 → 應用程式 → ScootGuard → 權限，允許「附近的裝置」。", failed: "手機沒有開始配對，請再按一次。" }[r] ?? "");
      }
    } catch (e) { setErr((e as Error).message); }
    setBusy(false); onDone?.();
  };
  const phone = !s?.phone ? "—" : { none: "還沒配對", pairing: "等待手機配對⋯", near: `已連線${s.phone_rssi != null ? `（${s.phone_rssi} dBm）` : ""}`, away: "不在附近" }[s.phone];
  const Seg = ({ k, cur, names }: { k: "sens" | "vol" | "style"; cur?: number; names: string[] }) => (
    <div className="seg3" role="group">{names.map((n, i) => <button key={n} disabled={off} aria-pressed={cur === i} onClick={() => cur !== i && go(`${k}_${i}` as Command)}>{n}</button>)}</div>);
  return (
    <Card icon="lock" title="上鎖方式" right={busy ? <Pill>等車子回報⋯</Pill> : undefined}>
      <dl className="lockset">
        <div><dt>手機鑰匙<small>{phone}</small></dt><dd>{s?.phone === "none" || s?.phone === "pairing"
          ? <button className="btn small" disabled={off || s.phone === "pairing"} onClick={() => go("pair")}>配對手機</button>
          : <button className="btn small ghost" disabled={off} onClick={() => confirm("要移除已配對的手機嗎？手機端也要按「忘記此裝置」。") && go("unpair")}>移除手機</button>}</dd></div>
        <div><dt>離開自動上鎖，靠近自動解鎖<small>手機走遠超過 10 秒才上鎖</small></dt><dd><button className="sw" role="switch" aria-checked={!!s?.auto} aria-label="自動上鎖" disabled={off} onClick={() => go(s?.auto ? "auto_off" : "auto_on")}><i /></button></dd></div>
        <div><dt>搖晃靈敏度<small>現在的門檻 {s?.thr ?? "—"} g</small></dt><dd><Seg k="sens" cur={s?.sens} names={["低", "中", "高"]} /></dd></div>
        <div><dt>喇叭音量<small>換音量會試播一次</small></dt><dd><Seg k="vol" cur={s?.vol} names={["小", "中", "大"]} /></dd></div>
        <div><dt>警告語音<small>標準之外的台詞由 AI 撰寫，換了會試播</small></dt><dd><Seg k="style" cur={s?.style} names={["標準", "AI 正經", "AI 搞笑"]} /></dd></div>
      </dl>
      {s?.phone === "pairing" && <p className="note">{window.ScootGuardApp?.pairKey ? "手機會跳出「要配對嗎？」，按「配對」。60 秒內沒完成就再按一次「配對手機」。" : "60 秒內打開手機的「設定 → 藍牙」，點「ScootGuard」並同意配對。Android 說「需要應用程式」的話，改在 ScootGuard App 裡按「配對手機」。"}</p>}
      {err && <p className="msg err" role="status">{err}</p>}
    </Card>
  );
}

/* ---------- 提示框：滑到有 data-tip 的東西上就顯示 ---------- */
export function Tooltip() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const move = (e: MouseEvent) => {
      const tip = ref.current!, t = (e.target as Element).closest?.("[data-tip]") as HTMLElement | null;
      if (!t) { tip.style.display = "none"; return; }
      tip.textContent = t.dataset.tip || ""; tip.style.display = "block";
      tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = e.clientY + 16 + "px";
    };
    document.addEventListener("mousemove", move);
    return () => document.removeEventListener("mousemove", move);
  }, []);
  return <div id="tip" ref={ref} role="tooltip" />;
}

/* ---------- 找車：車子離手機多遠 ---------- */
// 藍牙訊號強度換成遠近。門檻參考實測：車子旁邊 -50～-63 dBm、隔一個房間 -71～-87 dBm（ScootGuard_Node/logic.h 的 NEAR_DBM、FAR_DBM）
declare global { interface Window { ScootGuardApp?: { rssi(): string; pairKey?(): string } } }
const NEAR = [[-55, "就在旁邊"], [-65, "很近"], [-75, "附近"], [-85, "有點遠"]] as const;
export function nearText(rssi: number): [number, string] {
  const i = NEAR.findIndex(([db]) => rssi >= db);
  return i < 0 ? [1, "很遠"] : [5 - i, NEAR[i][1]];
}
/** 從 Android App 拿這支手機現在聽到的車子訊號（App 每次掃到廣播都會更新）；不是在 App 裡開就回傳 null */
function appRssi(): number | null {
  try {
    const r = JSON.parse(window.ScootGuardApp?.rssi() ?? "null") as { rssi: number; age_ms: number } | null;
    return r && r.age_ms < 8000 ? r.rssi : null;
  } catch { return null; }
}
export function FindNear({ st }: { st: State | null }) {
  const [mine, setMine] = useState<number | null>(appRssi);
  useEffect(() => {
    if (!window.ScootGuardApp) return;
    const t = setInterval(() => setMine(appRssi()), 1000);
    return () => clearInterval(t);
  }, []);
  const key = st?.online && st.status?.phone === "near" ? st.status.phone_rssi ?? null : null;
  const seen = st?.sighting?.rssi != null && st.sighting.ago_s < 60 ? st.sighting.rssi : null;
  const [rssi, from] = mine != null ? [mine, "這支手機現在聽到的"] : key != null ? [key, "車子量到配對手機的"] : seen != null ? [seen, `${st!.sighting!.ago_s} 秒前有手機聽到的`] : [null, ""];
  if (rssi == null) return <p className="near none">{window.ScootGuardApp ? "這支手機現在聽不到車子的藍牙，走近一點或按「讓車子出聲」。" : "在 ScootGuard App 裡打開，或配對手機鑰匙，這裡會顯示車子離你多遠。"}</p>;
  const [bars, word] = nearText(rssi);
  return (
    <div className="near" role="status" aria-label={`車子${word}`}>
      <span className="near-bars" aria-hidden="true">{[1, 2, 3, 4, 5].map((i) => <i key={i} className={i <= bars ? "on" : ""} style={{ height: `${6 + i * 4}px` }} />)}</span>
      <b>{word}</b><small>{from}藍牙訊號 {rssi} dBm</small>
    </div>
  );
}

/* ---------- 手機 Chrome 開儀表板時：提示裝 App（只要掃一次 QR code） ---------- */
// 掃電腦上的 QR code → Chrome 開儀表板並自動登入 → 這裡按「下載」安裝 → 按「打開 App」把網址和登入碼交給 App。
const HIDE = "sg-install-hide";
export function InstallBanner({ st }: { st: State | null }) {
  const [hide, setHide] = useState(() => { try { return localStorage.getItem(HIDE) === "1"; } catch { return false; } });
  const code = st?.phone?.code;
  if (hide || window.ScootGuardApp || !/Android/i.test(navigator.userAgent) || location.protocol !== "https:" || !st?.phone?.apk || !code) return null;
  const open = `scootguard://open?url=${encodeURIComponent(location.origin)}&code=${code}`;
  return (
    <div className="install" role="region" aria-label="安裝 App">
      <p><b>裝 ScootGuard App</b>鎖螢幕也收得到警報，經過車子時會在背景幫忙轉送。</p>
      <ol>
        <li><a className="btn small" href="/scootguard.apk">1. 下載安裝</a><small>Chrome 問「允許安裝不明應用程式」選允許</small></li>
        <li><a className="btn small" href={open}>2. 裝好後按這裡打開</a><small>App 會問「改用這個平台網址？」按「改用」</small></li>
      </ol>
      <button className="btn ghost small" onClick={() => { try { localStorage.setItem(HIDE, "1"); } catch { /* 私密模式 */ } setHide(true); }}>不用了</button>
    </div>
  );
}
