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
};
/** 送出指令，等車子回報同一個編號；20 秒沒回報就當作失敗 */
export async function runCommand(c: Command, alive: () => boolean = () => true) {
  const { id } = await post<{ id: string }>("/api/command", { cmd: c });
  const end = Date.now() + 20000;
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
  const armed = !!st?.status?.armed, off = !!busy || !st?.online, main: Command = armed ? "disarm" : "arm";
  const note = msg?.t ?? (st && !st.online ? "車子沒有連線，現在不能下指令" : "");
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
  const s = st?.status, off = busy || !st?.online;
  const go = async (c: Command) => {
    setBusy(true); setErr("");
    try { if (!(await runCommand(c))) setErr("20 秒內沒有收到車子的回報"); } catch (e) { setErr((e as Error).message); }
    setBusy(false); onDone?.();
  };
  const phone = !s?.phone ? "—" : { none: "還沒配對", pairing: "等待手機配對⋯", near: `已連線${s.phone_rssi != null ? `（${s.phone_rssi} dBm）` : ""}`, away: "不在附近" }[s.phone];
  const Seg = ({ k, cur, names }: { k: "sens" | "vol"; cur?: number; names: string[] }) => (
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
      </dl>
      {s?.phone === "pairing" && <p className="note">60 秒內打開手機的「設定 → 藍牙」，點「ScootGuard」並同意配對。</p>}
      {err && <p className="msg err" role="status">{err}</p>}
    </Card>
  );
}

/* ---------- 位置：有定位給地圖連結，沒有就說沒有 ---------- */
export function Location({ st }: { st: State | null }) {
  const s = st?.status;
  if (!s) return <div className="empty"><Icon name="eye" />還沒收到車子的位置資料。</div>;
  if (!st!.map) return (
    <div className="nofix"><b>還沒有定位</b>
      <p>{s.sats_view > 0 ? `看得到 ${s.sats_view} 顆衛星，還算不出位置。` : "目前收不到衛星訊號。"}GPS 要在戶外才容易定位，室內找車請按「讓車子出聲」。</p></div>
  );
  return (
    <div className="fix"><small>{!st!.online ? "離線前最後的位置" : s.gps_fix ? "即時位置" : `最後定位位置（${s.fix_age_s ?? "?"} 秒前）`}</small>
      <b className="num">{s.lat!.toFixed(5)}, {s.lon!.toFixed(5)}</b>
      <a className="btn small" href={st!.map!} target="_blank" rel="noreferrer"><Icon name="pin" />用 Google 地圖開啟</a></div>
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
