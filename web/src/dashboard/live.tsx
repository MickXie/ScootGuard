// 「即時監測」頁：節點每 2 秒回報一次，內含每 0.5 秒的最大搖晃幅度和傾斜角
import { useLayoutEffect, useRef, useState } from "react";
import { Icon } from "../shared/Icon";
import { TYPE, ago, lockWhy, recentAlarm, type Log, type State } from "./api";
import { Commands, Location, LockCard } from "./parts";

const SPAN = 60;
function useWidth() {
  const ref = useRef<SVGSVGElement>(null);
  const [W, setW] = useState(800);
  useLayoutEffect(() => {
    const el = ref.current!;
    const m = () => setW(Math.max(Math.round(el.getBoundingClientRect().width) || 800, 260));
    m(); const ro = new ResizeObserver(m); ro.observe(el); return () => ro.disconnect();
  }, []);
  return [ref, W] as const;
}
const L = 44, R = 12, T = 14, B = 28;
const TimeAxis = ({ W, H }: { W: number; H: number }) => <>{[-60, -45, -30, -15, 0].map((t) => (
  <text key={t} x={L + ((t + SPAN) / SPAN) * (W - L - R)} y={H - 8} textAnchor={t === 0 ? "end" : "middle"} className="ax">{t ? `${t} 秒` : "現在"}</text>))}</>;

/* 搖晃：每一根是 0.5 秒內的最大幅度（g），虛線以上才算 */
function VibChart({ trace, thr }: { trace: State["trace"]; thr: number }) {
  const [ref, W] = useWidth();
  const H = 220, max = Math.max(thr * 2, ...trace.map((p) => p[1]));
  const X = (t: number) => L + ((t + SPAN) / SPAN) * (W - L - R), Y = (v: number) => T + (1 - v / max) * (H - T - B);
  const bw = Math.max(2, ((W - L - R) / (SPAN * 2)) * 0.7);
  return (
    <svg ref={ref} className="lv-mi" viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img" aria-label="最近 60 秒的搖晃幅度">
      {[0, max / 2, max].map((v) => <g key={v}><line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} className="gl" /><text x={L - 8} y={Y(v) + 4} textAnchor="end" className="ax">{v.toFixed(2)}</text></g>)}
      {trace.map(([t, v]) => <rect key={t} x={X(t) - bw / 2} y={v ? Y(v) : Y(0) - 2} width={bw} height={v ? Math.max(2, Y(0) - Y(v)) : 2} rx={1.5} className={v > thr ? "vb over" : "vb"} />)}
      <line x1={L} x2={W - R} y1={Y(thr)} y2={Y(thr)} className="thr" /><text x={W - R - 4} y={Y(thr) - 6} textAnchor="end" className="thr-t">超過 {thr} g 才算搖晃</text>
      <TimeAxis W={W} H={H} />
    </svg>
  );
}

/* 傾斜角：虛線是 45 度的警報門檻 */
function TiltChart({ trace }: { trace: State["trace"] }) {
  const [ref, W] = useWidth();
  const H = 190, X = (t: number) => L + ((t + SPAN) / SPAN) * (W - L - R), Y = (v: number) => T + (1 - Math.min(v, 90) / 90) * (H - T - B);
  const pts = trace.filter((p) => p[2] >= 0);
  // 中斷超過 6 秒就斷開，不要用直線連過去
  const line = pts.map(([t, , v], i) => `${i && t - pts[i - 1][0] < 6 ? "L" : "M"}${X(t).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  return (
    <svg ref={ref} className="lv-mi" viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img" aria-label="最近 60 秒的傾斜角，警報門檻 45 度">
      {[0, 90].map((v) => <g key={v}><line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} className="gl" /><text x={L - 8} y={Y(v) + 4} textAnchor="end" className="ax">{v}°</text></g>)}
      <line x1={L} x2={W - R} y1={Y(45)} y2={Y(45)} className="thr" /><text x={W - R - 4} y={Y(45) - 6} textAnchor="end" className="thr-t">傾倒門檻 45°</text>
      {line && <path d={line} className="ln" />}
      <TimeAxis W={W} H={H} />
    </svg>
  );
}

export function LivePage({ st, log, reload }: { st: State | null; log: Log | null; reload: () => void }) {
  const s = st?.status, on = !!st?.online, al = recentAlarm(log);
  const [word, tone, head, say] = !st ? ["讀取中", "cal", "正在連線到平台⋯", ""]
    : !st.platform ? ["平台沒開", "off", "oneM2M 平台沒有回應", "請在電腦執行 platform/start.sh。"]
    : !on ? ["離線", "unav", "車子現在沒有連線", s ? `最後一次回報是 ${ago(st.age_s ?? 0)}。斷線時警報會先存在車上，連上再補傳，喇叭不會出聲。` : "還沒收到任何回報。"]
    : al ? ["警報", "alarm", `${TYPE[al.type] ?? "警報"}（${ago((Date.now() - new Date(al.received_at.replace(" ", "T")).getTime()) / 1000)}）`, al.alert?.text ?? "AI 正在寫通知⋯"]
    : s!.armed ? ["看守中", "ok", "車子很平靜", lockWhy(s!)]
    : ["未上鎖", "warn", "現在碰車不會叫", lockWhy(s!)];
  const live = on ? st!.trace : [];
  const m: [string, string][] = [
    ["傾斜", on && s!.tilt_deg >= 0 ? `${s!.tilt_deg}°` : "—"],
    ["衛星（看得到）", on ? `${s!.sats_view} 顆` : "—"],
    ["Wi-Fi 訊號", on && s!.rssi != null ? `${s!.rssi} dBm` : "—"],
    ["等待補傳", on ? `${s!.queued} 筆` : "—"],
  ];
  return (
    <>
      <article className={`lv-hero t-${tone}`} aria-live="polite">
        <div className="lv-orb"><span>{word}</span></div>
        <div className="lv-txt"><div className="lv-mode">ScootGuard-Node-01{on && <em>{ago(st!.age_s ?? 0)}更新</em>}</div><h2>{head}</h2><p>{say}</p></div>
        <div className="lv-metrics">{m.map(([k, x]) => <div key={k}><small>{k}</small><b className="num">{x}</b></div>)}</div>
      </article>
      <div className="lv-grid">
        <article className="card lv-mon">
          <div className="card-hd"><h3><span className="ic"><Icon name="wave" /></span>搖晃幅度</h3><span className="lv-dim">最近 60 秒・每 0.5 秒的最大值</span></div>
          <div className="lv-plot"><VibChart trace={live} thr={s?.thr ?? 0.25} />{!on && <div className="lv-empty">車子連線後，這裡會即時顯示搖晃</div>}</div>
          <div className="card-hd lv-sub"><h3><span className="ic"><Icon name="signal" /></span>傾斜</h3><span className="lv-dim">和上鎖時的姿勢相差幾度</span></div>
          <div className="lv-plot"><TiltChart trace={live} />{!on && <div className="lv-empty">沒有資料</div>}</div>
          <div className="lv-legend"><span><i className="pos" />搖晃</span><span><i className="ln" />傾斜角</span><span><i className="th" />警報門檻</span><span className="lv-dim">喇叭自己造成的震動已經扣掉</span></div>
        </article>
        <div className="lv-side">
          <article className="card"><div className="card-hd"><h3><span className="ic"><Icon name="gear" /></span>控制車子</h3></div>
            <Commands st={st} list={["find", "test"]} onDone={reload} />
            <p className="note"><Icon name="shield" />指令寫進 oneM2M 平台，車子每 2 秒讀一次，做完會回報編號。</p></article>
          <LockCard st={st} onDone={reload} />
          <article className="card"><div className="card-hd"><h3><span className="ic"><Icon name="pin" /></span>位置</h3></div><Location st={st} /></article>
        </div>
      </div>
    </>
  );
}
