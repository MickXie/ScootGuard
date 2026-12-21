// 分頁：總覽／警報紀錄／一週紀錄／問 AI／系統；「即時監測」在 live.tsx
import { useEffect, useRef, useState, type ReactNode } from "react";
import QRCode from "qrcode";
import { Icon } from "../shared/Icon";
import { LEVEL, TYPE, WD, ago, detail, iso, isNight, linkText, lockWhy, post, powerText, recentAlarm, stamp, when, type Ev, type Log, type Review, type Secret, type State } from "./api";
import { CarMap } from "./CarMap";
import { canNotify, notifyOn, setNotify } from "./Toasts";
import { Card, Commands, FindNear, Kpi, Num, Pill, runCommand } from "./parts";

/* =================== 總覽 =================== */
export type View = { sign: string; color: string; cls: string; title: string; say: string };
export function liveView(st: State | null, log: Log | null): View {
  if (!st) return { sign: "⋯", color: "", cls: "off", title: "正在連線", say: "" };
  if (!st.platform) return { sign: "平台沒開", color: "", cls: "off", title: "平台沒有回應", say: "請在電腦執行 platform/start.sh。" };
  if (!st.online || !st.status) return { sign: "離線", color: "", cls: "off", title: "車子現在沒有連線",
    say: st.status ? `Wi-Fi 和手機轉送都沒有。最後一次回報是 ${ago(st.age_s ?? 0)}。斷線時警報會先存在車上，連上再補傳，喇叭不會出聲。` : "還沒收到車子的回報，請確認板子有接電。" };
  const al = recentAlarm(log);
  if (al) return { sign: al.type === "test" ? "測試" : "警報", color: "var(--alert)", cls: "alarm",
    title: al.type === "test" ? "剛剛觸發了測試警報" : `${TYPE[al.type] ?? "有狀況"}，請去看看`, say: al.alert?.text ?? "AI 正在寫通知⋯" };
  return st.status!.armed
    ? { sign: "看守中", color: "var(--s-active)", cls: "", title: "車子很平靜，防盜已啟動", say: lockWhy(st.status!) }
    : { sign: "未上鎖", color: "var(--s-lying)", cls: "", title: "現在碰車不會叫", say: lockWhy(st.status!) };
}
function Sign({ v }: { v: View }) {
  const last = useRef(v.sign);
  const [flip, setFlip] = useState(false);
  useEffect(() => {
    if (last.current === v.sign) return;
    last.current = v.sign; setFlip(true);
    const t = setTimeout(() => setFlip(false), 400);
    return () => clearTimeout(t);
  }, [v.sign]);
  return <div className={`sign ${v.cls}${flip ? " flip" : ""}`} style={{ ["--sc" as string]: v.color || undefined }}><div className="face"><span>{v.sign}</span></div></div>;
}
const REV: Record<Review, string> = { pending: "還沒回報", confirmed: "真的有人動車", false_alarm: "誤報" };

export function Overview({ st, log, reload }: { st: State | null; log: Log | null; reload: () => void }) {
  const v = liveView(st, log), on = !!st?.online, s = st?.status;
  const today = (log?.events ?? []).filter((e) => e.received_at.startsWith(iso(new Date())));
  const real = today.filter((e) => e.type !== "test"), tests = today.length - real.length;
  return (
    <>
      <div className="g2">
        <article className={`card live${v.cls === "alarm" ? " alarm" : ""}`} aria-live="polite">
          <div className="card-hd"><h3><span className="ic"><Icon name="shield" /></span>車子現在</h3>{on ? <Pill kind={v.cls === "alarm" ? "alert" : "ok"}>連線中</Pill> : <Pill>未連線</Pill>}</div>
          <div className="live-body"><Sign v={v} /><div><h2>{v.title}</h2><p className="say">{v.say}</p></div></div>
          <div className="metrics">
            <div className="metric"><small>最後更新</small><b>{s ? ago(st!.age_s ?? 0) : "—"}</b></div>
            <div className="metric"><small>傾斜</small><b>{on && s!.tilt_deg >= 0 ? `${s!.tilt_deg}°` : "—"}</b></div>
            <div className="metric"><small>看得到的衛星</small><b>{on ? `${s!.sats_view} 顆` : "—"}</b></div>
          </div>
          <Commands st={st} list={["find", "test"]} onDone={reload} />
          <FindNear st={st} />
        </article>
        <Card icon="cal" title="今天" right={!log ? null : real.length ? <Pill kind="alert">{real.length} 次警報</Pill> : <Pill kind="ok">沒有警報</Pill>}>
          {log ? <div className="today-stats">
            <div className={real.length ? "w" : ""}><small>警報</small><b className="num"><Num v={real.length} /><span>次</span></b></div>
            <div><small>再犯</small><b className="num"><Num v={real.filter((e) => e.level >= 3).length} /><span>次</span></b></div>
            <div><small>夜間</small><b className="num"><Num v={real.filter((e) => isNight(when(e).getHours())).length} /><span>次</span></b></div>
          </div> : <div className="skel"><i /><i /></div>}
          <p className="today-line">{!log ? "" : real.length ? `最近一次是 ${stamp(real[0])}，${TYPE[real[0].type] ?? real[0].type}。` : "車子有連線的時間裡，沒有警報。"}{tests > 0 && `另有 ${tests} 次測試，沒有算進來。`}</p>
          <div className="today-ft"><span className="page-note">夜間是 22:00 到 6:00</span><a className="btn small" href="#/alerts">看警報紀錄<Icon name="arrow" /></a></div>
        </Card>
      </div>
      <div className="g2e">
        <Card icon="bell" title="最近的警報" right={<a href="#/alerts">全部警報</a>}>
          {!log ? <div className="skel"><i /><i /></div> : log.events.length ? <ul className="mini-alerts">{log.events.slice(0, 3).map((e) => (
            <li key={e.id}><span className={`dot${e.type === "test" ? " t" : ""}`} /><div><b>{stamp(e)}</b>{e.demo && <span className="tag demo">示範</span>}<br /><span>{TYPE[e.type] ?? e.type}・{LEVEL[e.level] ?? ""}</span></div>{e.type !== "test" && <span className={`tag ${e.review}`}>{REV[e.review]}</span>}</li>
          ))}</ul> : <div className="calm"><Icon name="check" />還沒有任何警報。</div>}
        </Card>
        <Card icon="pin" title="位置" right={<a href="#/live">即時監測</a>}><CarMap st={st} log={log} /></Card>
      </div>
    </>
  );
}

/* =================== 警報紀錄 =================== */
export function AlertsPage({ log, reload }: { log: Log | null; reload: () => void }) {
  const [err, setErr] = useState(""), [tip, setTip] = useState("");
  if (!log) return <article className="card"><div className="skel"><i /><i /><i /></div></article>;
  const evs = log.events, pend = evs.filter((e) => e.type !== "test" && e.review === "pending").length;
  const review = (e: Ev, s: Review) => post<{ tuned: string | null }>("/api/review", { id: e.id, status: s }).then((r) => { setErr(""); setTip(r.tuned ? `誤報累積 2 次，搖晃靈敏度已自動調成「${r.tuned}」。` : ""); reload(); }).catch(() => setErr("沒有存成功，請再按一次。"));
  if (!evs.length) return <article className="card"><div className="calm"><Icon name="check" />還沒有任何警報。</div></article>;
  return (
    <article className="card">
      <div className="card-hd"><h3><span className="ic"><Icon name="bell" /></span>警報紀錄</h3><Pill kind="quiet" dot={false}>共 {evs.length} 筆・{pend} 筆還沒回報</Pill></div>
      {evs.some((e) => e.demo) && <p className="desc demo-note">標「示範」的是模擬兩週使用情形的示範資料，用來展示統計和問 AI；其他是車子真的送來的。</p>}
      {err && <p className="msg err" role="alert">{err}</p>}
      {tip && <p className="msg ok" role="status">{tip}</p>}
      <ol className="log">{evs.map((e) => (
        <li key={e.id} className={e.type === "test" ? "test" : `lv${e.level}`}>
          <div className="log-t"><b className="num">{stamp(e)}</b><span>{LEVEL[e.level] ?? `等級 ${e.level}`}</span>{e.demo && <span className="tag demo">示範</span>}</div>
          <div className="log-b">
            <h4>{TYPE[e.type] ?? e.type}{e.alert?.risk && e.type !== "test" && <span className={`risk r${e.alert.risk}`} title={e.alert.why?.join("、")}>風險{e.alert.risk}</span>}<small>{detail(e)}</small></h4>
            {e.alert ? <p>{e.alert.text}<em>{e.alert.by === "llm" ? `${e.alert.ai ?? "Claude"} 撰寫` : "系統範本"}・{e.alert.notified ? "已送到 Telegram" : "只顯示在這裡"}</em></p>
              : <p className="none">這筆沒有保存通知內容。</p>}
            {e.map && <a href={e.map} target="_blank" rel="noreferrer">當時位置</a>}
          </div>
          {e.type !== "test" && <div className="log-a" role="group" aria-label="回報這次警報">
            <button aria-pressed={e.review === "confirmed"} onClick={() => review(e, "confirmed")}>真的有人</button>
            <button aria-pressed={e.review === "false_alarm"} onClick={() => review(e, "false_alarm")}>誤報</button></div>}
        </li>))}</ol>
    </article>
  );
}

/* =================== 一週紀錄 =================== */
export function WeekPage({ log }: { log: Log | null }) {
  const [back, setBack] = useState(0);
  if (!log) return <article className="card"><div className="skel"><i /><i /><i /></div></article>;
  const days = Array.from({ length: 7 }, (_, i) => { const d = new Date(); d.setHours(12, 0, 0, 0); d.setDate(d.getDate() - back * 7 - (6 - i)); return d; });
  const real = log.events.filter((e) => e.type !== "test");
  const rows = days.map((d) => {
    const key = iso(d), evs = real.filter((e) => e.received_at.startsWith(key)), hrs = Array.from({ length: 24 }, (_, h) => evs.filter((e) => when(e).getHours() === h).length);
    const up = new Set([...(log.uptime[key] ?? []), ...log.events.filter((e) => e.received_at.startsWith(key)).map((e) => when(e).getHours())]);
    return { key, label: `${d.getMonth() + 1}/${d.getDate()}`, wd: WD[d.getDay()], evs, hrs, up };
  });
  const all = rows.flatMap((r) => r.evs), oldest = real.length ? when(real[real.length - 1]) : new Date();
  const now = new Date();
  return (
    <>
      <div className="weekstats">
        <Kpi label="警報" val={all.length} unit="次" sub={all.some((e) => e.demo) ? "這 7 天合計，不含測試，含示範資料" : "這 7 天合計，不含測試"} warn={all.length > 0} />
        <Kpi label="再犯以上" val={all.filter((e) => e.level >= 3).length} unit="次" sub="2 分鐘內又有人動車" />
        <Kpi label="夜間" val={all.filter((e) => isNight(when(e).getHours())).length} unit="次" sub="22:00 到 6:00" />
        <Kpi label="有連線的時段" val={rows.reduce((a, r) => a + r.up.size, 0)} unit="小時" sub="有收到車子回報的小時數" />
      </div>
      <Card icon="grid" title="每小時的警報次數" right={<div className="weeknav">
        <button aria-label="前一週" disabled={days[0] < oldest} onClick={() => setBack(back + 1)}><Icon name="left" /></button>
        <span className="num">{rows[0].label}–{rows[6].label}</span>
        <button aria-label="後一週" disabled={!back} onClick={() => setBack(back - 1)}><Icon name="right" /></button></div>}>
        <div className="wall-scroll" tabIndex={0} role="group" aria-label="一週警報次數，可左右捲動"><div className="wall">
          <span className="hd">日期</span><div className="hours">{Array.from({ length: 24 }, (_, h) => <span key={h}>{h % 3 === 0 ? h : ""}</span>)}</div>
          <span className="hd num">警報</span><span className="hd num">再犯</span><span className="hd num">夜間</span>
          {rows.map((r) => [
            <span key={r.key} className="date">{r.label}<small>（{r.wd}）</small></span>,
            <div key={r.key + "t"} className="tiles">{r.hrs.map((n, h) => {
              const future = new Date(`${r.key}T${String(h).padStart(2, "0")}:00`) > now, un = !future && !r.up.has(h);
              return <span key={h} className={`tile${n ? " l" + Math.min(5, n) : ""}${un ? " unav" : ""}${future ? " future" : ""}`}
                data-tip={`${r.label} ${h}:00–${h + 1}:00　${future ? "還沒到" : n ? `${n} 次警報` : un ? "車子沒有連線" : "沒有警報"}`} />;
            })}</div>,
            ...[r.evs.length, r.evs.filter((e) => e.level >= 3).length, r.evs.filter((e) => isNight(when(e).getHours())).length].map((n, i) =>
              <span key={r.key + i} className="n">{r.up.size ? n : "–"}</span>),
          ])}
        </div></div>
        <p className="scroll-hint">← 左右滑動，看整天和右邊的次數 →</p>
        <div className="wall-legend">
          <span>警報 0 次<span className="ramp">{[0, 1, 2, 3, 4, 5].map((i) => <i key={i} className={`tile${i ? " l" + i : ""}`} />)}</span>5 次以上</span>
          <span><i className="tile unav" />車子沒有連線，不知道有沒有狀況</span>
        </div>
      </Card>
    </>
  );
}

/* =================== 問 AI =================== */
type Msg = { me: boolean; t: string; by?: "llm" | "system"; ai?: string; err?: boolean };
const ASK = ["我的車在哪？", "今天有人動過我的車嗎？", "最近一次警報發生什麼事？", "現在有上鎖嗎？"];
const Linked = ({ t }: { t: string }) => <>{t.split(/(https:\/\/maps\.google\.com\/\S+)/).map((x, i) => (i % 2 ? <a key={i} href={x} target="_blank" rel="noreferrer">用 Google 地圖開啟</a> : x))}</>;
export function AskPage({ st, msgs, setMsgs }: { st: State | null; msgs: Msg[]; setMsgs: React.Dispatch<React.SetStateAction<Msg[]>> }) {
  const [q, setQ] = useState(""), [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { if (msgs.length) end.current?.scrollIntoView({ block: "nearest" }); }, [msgs, busy]);
  const ask = async (text: string) => {
    if (!text.trim() || busy) return;
    setMsgs((m) => [...m, { me: true, t: text }]); setQ(""); setBusy(true);
    try { const r = await post<{ text: string; by: "llm" | "system"; ai?: string }>("/api/ask", { q: text }); setMsgs((m) => [...m, { me: false, t: r.text, by: r.by, ai: r.ai }]); }
    catch { setMsgs((m) => [...m, { me: false, t: "連不到平台，請確認 start.sh 還在執行，再問一次。", err: true }]); }
    setBusy(false);
  };
  return (
    <article className="card chat">
      <div className="card-hd"><h3><span className="ic"><Icon name="spark" /></span>問問你的車</h3>{st?.platform && (st.llm_ok ? <Pill kind="ok">{st.llm}</Pill> : <Pill kind="warn">AI 現在不能用</Pill>)}</div>
      {st?.platform && !st.llm_ok && <p className="advice"><Icon name="alert" /><span>{st.llm_note || "還沒設定 AI"}，所以現在只能回答「車在哪」。請到 <a href="#/system">系統</a> 填 DeepSeek 金鑰。</span></p>}
      <div className="chat-log" role="log" aria-live="polite">
        {!msgs.length && <p className="chat-hi">AI 會讀車子的最新狀態和警報紀錄來回答。紀錄裡沒有的，它會說不知道。</p>}
        {msgs.map((m, i) => <div key={i} className={`b${m.me ? " me" : ""}${m.err ? " err" : ""}`}><p><Linked t={m.t} /></p>{m.by && <small>{m.by === "llm" ? `${m.ai ?? "AI"} 依紀錄回答` : "系統直接回答"}</small>}</div>)}
        {busy && <div className="b"><p className="wait">正在看紀錄<i /><i /><i /></p></div>}
        <div ref={end} />
      </div>
      <div className="chips">{ASK.map((x) => <button key={x} className="btn ghost small" disabled={busy} onClick={() => ask(x)}>{x}</button>)}</div>
      <form onSubmit={(e) => { e.preventDefault(); ask(q); }}><label className="sr" htmlFor="q">輸入問題</label>
        <input id="q" value={q} maxLength={500} onChange={(e) => setQ(e.target.value)} placeholder="例如：昨天晚上有人碰我的車嗎？" autoComplete="off" />
        <button className="btn" disabled={busy || !q.trim()}>送出</button></form>
    </article>
  );
}
export type { Msg };

/* =================== 系統 =================== */
function KeyForm({ st, name, label, hint, get, children }: { st: State | null; name: Secret; label: string; hint: string; get: [string, string]; children?: React.ReactNode }) {
  const [key, setKey] = useState(""), [busy, setBusy] = useState(false), [msg, setMsg] = useState<{ ok: boolean; t: string } | null>(null);
  const has = !!st?.keys?.[name], id = `key-${name}`;
  const save = async (value: string) => {
    setBusy(true); setMsg(null);
    try { await post("/api/key", { name, value }); setKey(""); setMsg({ ok: true, t: value ? "已確認可以用，並存好了。" : "已移除。" }); }
    catch (e) { setMsg({ ok: false, t: e instanceof TypeError ? "連不到平台，請確認 start.sh 還在執行。" : `沒有存：${(e as Error).message}。` }); }
    setBusy(false);
  };
  return (
    <form className="keyform" onSubmit={(e) => { e.preventDefault(); save(key.trim()); }}>
      <label htmlFor={id}>{label}{has && <Pill kind="ok">已設定</Pill>}</label>
      <div><input id={id} type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder={has ? "貼上新的可以更換" : "貼在這裡"} autoComplete="off" spellCheck={false} />
        <button className="btn" disabled={busy || !key.trim()}>{busy ? "確認中" : "儲存"}</button>
        {has && <button type="button" className="btn ghost" disabled={busy} onClick={() => save("")}>移除</button>}</div>
      <small>{hint}<a href={get[1]} target="_blank" rel="noreferrer">{get[0]}</a></small>
      {msg && <p className={msg.ok ? "msg ok" : "msg err"} role="status">{msg.t}</p>}
      {children}
    </form>
  );
}
function Keys({ st }: { st: State | null }) {
  const [tip, setTip] = useState<{ ok: boolean; t: string } | null>(null);
  const test = () => post("/api/telegram_test", {}).then(() => setTip({ ok: true, t: "已送出，請看手機。" })).catch((e) => setTip({ ok: false, t: `${(e as Error).message}。` }));
  return (
    <div className="set-row"><div><h3>金鑰設定</h3><p className="desc">存好馬上生效，不用重開。只存在這台電腦的 platform/secrets.env，不會上傳到 GitHub，網頁也不會再顯示內容。</p></div>
      <div className="keys">
        <KeyForm st={st} name="deepseek" label="DeepSeek API key" hint="寫通知和回答問題，有填就優先用它。" get={["申請金鑰", "https://platform.deepseek.com/api_keys"]} />
        <KeyForm st={st} name="anthropic" label="Claude API key（選填）" hint="沒有 DeepSeek 時使用。兩個都沒填，就用這台電腦登入的 Claude Code。" get={["申請金鑰", "https://platform.claude.com"]} />
        <KeyForm st={st} name="telegram" label="Telegram 機器人 token" hint="在 Telegram 找 BotFather，傳 /newbot 就會拿到。" get={["開啟 BotFather", "https://t.me/BotFather"]}>
          {st?.tg_bind && <p className="advice"><Icon name="phone" /><span><b>還差一步：綁定你的手機</b>用手機傳 <code>{st.tg_bind.cmd}</code> 給你的機器人{st.tg_bind.url && <>，或<a href={st.tg_bind.url} target="_blank" rel="noreferrer">打開機器人</a>按「開始」</>}。完成後這裡會自己更新。</span></p>}
          {st?.telegram && <div><button type="button" className="btn ghost" onClick={test}>傳一則測試訊息</button></div>}
          {st?.telegram && tip && <p className={tip.ok ? "msg ok" : "msg err"} role="status">{tip.t}</p>}
        </KeyForm>
      </div></div>
  );
}
function NotifyRow() {
  const [on, setOn] = useState(notifyOn), [msg, setMsg] = useState("");
  const flip = async (want: boolean) => { const ok = await setNotify(want); setOn(ok); setMsg(want && !ok ? "瀏覽器沒有允許通知。請到網址列左邊的網站設定，把「通知」改成允許。" : ""); };
  return (
    <div className="set-row"><div><h3>警報通知</h3><p className="desc">有新警報時，網頁右上角一定會跳出通知。看別的視窗時，也可以用電腦的系統通知。</p></div>
      <div><label className="switch"><span>電腦系統通知</span><input type="checkbox" checked={on} disabled={!canNotify} onChange={(e) => flip(e.target.checked)} /></label>
        {msg && <p className="msg err" role="status">{msg}</p>}
        <p className="desc">這個網頁要開著才會通知，放在背景太久可能會晚一點。</p>
        <p className="desc">手機：裝了 ScootGuard App（Android）就會跳手機的系統通知，鎖螢幕也收得到，約 5 秒內。手機的 Chrome 不能跳通知，請用 App 或 Telegram。</p></div></div>
  );
}
/** 手機轉送：給幫忙的人打開的網址，以及展示用的「假裝沒網路」 */
function RelayRow({ st }: { st: State | null }) {
  const r = st?.relay, s = st?.status, on = !!st?.online || !!st?.phone_near;
  const [msg, setMsg] = useState("");
  const [copied, setCopied] = useState(false);
  const url = r?.url ? `${r.url}/relay` : null;
  const netOff = async () => {
    setMsg("已送出：車子會斷開 Wi-Fi，接下來要靠手機轉送。");
    try { await post("/api/command", { cmd: "net_off" }); } catch (e) { setMsg((e as Error).message); }
  };
  const netOn = async () => {
    setMsg("已送出，等手機把指令帶給車子⋯");
    try { setMsg((await runCommand("net_on")) ? "車子恢復 Wi-Fi 了。" : "45 秒內沒有回報：附近有開著 App 或轉送網頁的手機嗎？"); } catch (e) { setMsg((e as Error).message); }
  };
  return (
    <div className="set-row"><div><h3>手機轉送</h3><p className="desc">車子沒網路時，任何人用 Android Chrome 打開這個網址，就能用藍牙幫忙把訊息帶到平台、把指令帶回車子。內容是加密的，幫忙的人看不到。</p></div>
      <div>
        {url ? <p className="relay-url"><code>{url}</code>
          <button className="btn ghost small" onClick={() => { navigator.clipboard?.writeText(url); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>{copied ? "已複製" : "複製"}</button></p>
          : <p className="desc">還沒有對外網址：平台啟動時會自動開 Cloudflare 臨時通道，需要先 <code>brew install cloudflared</code>。</p>}
        {url && <p className="desc">QR code 在上面「用手機開儀表板」的「給別人幫忙轉送」。</p>}
        <p className="desc">{r?.ago_s != null ? `最後一次有手機轉送：${ago(r.ago_s)}，共 ${r.count} 次。` : "這次啟動後還沒有手機轉送過。"}
          {on && s?.via === "relay" ? "現在車子的狀態是經由手機轉送的。" : ""}</p>
        <p className="desc">展示用：</p>
        <div className="relay-btns">
          <button className="btn ghost small" disabled={!on || !!s?.net_off} onClick={netOff}>讓車子假裝沒網路</button>
          <button className="btn ghost small" disabled={!on || !s?.net_off} onClick={netOn}>恢復網路</button>
        </div>
        {msg && <p className="desc" role="status">{msg}</p>}
      </div></div>
  );
}

/** 用手機相機掃的 QR code（在電腦上產生，不連外部服務） */
function Qr({ text, label }: { text: string; label: string }) {
  const [src, setSrc] = useState("");
  useEffect(() => { QRCode.toDataURL(text, { margin: 2, width: 480, errorCorrectionLevel: "M" }).then(setSrc, () => setSrc("")); }, [text]);
  return src ? <img className="qr" src={src} width={240} height={240} alt={label} /> : null;
}

/** 幾個 QR code 擠在一起手機會掃錯：一次只顯示一個，用按鈕切換 */
function QrPicker({ items }: { items: { name: string; text: string; desc: ReactNode }[] }) {
  const [i, setI] = useState(0);
  const cur = items[Math.min(i, items.length - 1)];
  if (!cur) return null;
  return (
    <div className="qr-pick">
      <div className="seg" role="tablist">
        {items.map((it, k) => <button key={it.name} role="tab" aria-selected={it === cur} className={it === cur ? "on" : ""} onClick={() => setI(k)}>{it.name}</button>)}
      </div>
      <div className="qr-box"><Qr text={cur.text} label={cur.name} /><p className="desc">{cur.desc}</p></div>
    </div>
  );
}

/** 手機開儀表板：同一個通道網址的 /app，第一次要輸入登入碼 */
function PhoneRow({ st }: { st: State | null }) {
  const base = st?.relay?.url, code = st?.phone?.code;
  const [copied, setCopied] = useState(false);
  const url = base ? `${base}/app` : null;
  return (
    <div className="set-row"><div><h3>用手機開儀表板</h3><p className="desc">手機用 4G 或任何 Wi-Fi 打開這個網址，輸入登入碼。登入後 30 天內不用再輸入。登入碼每次重開平台都會換。</p></div>
      <div>
        {url ? <p className="relay-url"><code>{url}</code>
          <button className="btn ghost small" onClick={() => { navigator.clipboard?.writeText(url); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>{copied ? "已複製" : "複製"}</button></p>
          : <p className="desc">還沒有對外網址：需要 Cloudflare 臨時通道（<code>brew install cloudflared</code>）。</p>}
        {code && <p className="desc">登入碼：<strong className="login-code">{code}</strong></p>}
        {base && code && <QrPicker items={[
          ...(st?.phone?.apk ? [{ name: "1. 安裝 App", text: `${base}/scootguard.apk`,
            desc: <>Android 手機用相機掃，下載 <code>ScootGuard.apk</code> 後點開安裝。第一次 Chrome 會問「要允許安裝不明應用程式嗎」，選允許。<br />只要裝一次；App 更新時再掃一次。</> }] : []),
          { name: "2. 用 App 開", text: `scootguard://open?url=${encodeURIComponent(base)}&code=${code}`,
            desc: <>裝好 App 後掃這個：App 會問「改用這個平台網址？」，按「改用」。之後打開 App 就是儀表板，背景也會幫忙被動轉送。<br />平台重開後網址會換，要再掃一次。QR code 裡有登入碼，不要拍給別人。</> },
          { name: "只用瀏覽器", text: `${url}#code=${code}`,
            desc: <>沒裝 App 也行：用相機掃，會在 Chrome 開儀表板並自動登入（沒有被動轉送）。<br />QR code 裡有登入碼，不要拍給別人。</> },
          { name: "給別人幫忙轉送", text: `${base}/relay`,
            desc: <>給沒裝 App 的人掃（Android Chrome）：開著網頁按一下就能幫忙轉送。不用登入，也看不到車子的資料。</> },
        ]} />}
      </div></div>
  );
}

/** 被動轉送：裝了 App 的手機在背景聽到車子的藍牙廣播，就回報位置；需要時自動連上去轉送 */
function SightingRow({ st }: { st: State | null }) {
  const s = st?.sighting;
  const osm = s?.lat != null && s?.lon != null ? `https://www.openstreetmap.org/?mlat=${s.lat}&mlon=${s.lon}#map=18/${s.lat}/${s.lon}` : null;
  return (
    <div className="set-row"><div><h3>被動轉送（App）</h3><p className="desc">像 AirTag：裝了 App 的手機經過車子旁邊，就會在背景回報「在哪裡看到車子」。車子沒網路時，App 會自動連上去把事件帶出來、把指令帶回去。</p></div>
      <div>
        {s ? <>
          <p className="desc">最後一次有手機看到車子：{ago(s.ago_s)}。當時車子{s.armed ? "已上鎖" : "未上鎖"}，{s.wifi ? "Wi-Fi 正常" : "沒有 Wi-Fi"}{s.queued ? `，有 ${s.queued} 筆事件等著送` : ""}{s.alarm ? "，10 分鐘內有警報" : ""}。</p>
          {osm ? <p className="desc">回報手機當時的位置（誤差約 {Math.round(s.acc ?? 0)} 公尺）：<a href={osm} target="_blank" rel="noreferrer">在地圖上看</a><br />位置是那支手機自己說的，平台無法驗證；車子的狀態才是加密驗證過的。</p> : <p className="desc">那支手機沒有提供位置。</p>}
        </> : <p className="desc">這次啟動後還沒有手機看到車子。</p>}
      </div></div>
  );
}

/** 遠端更新：不用接 USB，車子自己用 Wi-Fi 下載新韌體 */
function OtaRow({ st }: { st: State | null }) {
  const s = st?.status, fw = st?.fw, on = !!st?.online;
  const [msg, setMsg] = useState("");
  const go = async () => {
    setMsg("已送出，車子下載和重開機約 1 分鐘⋯");
    try { await post("/api/ota", {}); } catch (e) { setMsg((e as Error).message); }
  };
  return (
    <div className="set-row"><div><h3>遠端更新韌體</h3><p className="desc">換語音、改程式都不用接線。新版本連不上平台 2 分鐘，車子會自動退回舊版。</p></div>
      <div>
        <p className="desc">車上的版本：{s?.fw ? <code>{s.fw}</code> : "不明"}{s?.ota ? `（${s.ota}）` : ""}</p>
        <p className="desc">{fw ? `等著更新的版本：${new Date(fw.built * 1000).toLocaleString("zh-TW")} 編譯，${(fw.size / 1048576).toFixed(2)} MB。` : "還沒有新韌體：先在電腦執行 ./flash.sh --ota。"}</p>
        <button className="btn small" disabled={!fw || !on || s?.via === "relay"} onClick={go}>用 Wi-Fi 更新車子</button>
        {s?.via === "relay" && <p className="desc">經由手機轉送時不能更新，要等車子有 Wi-Fi。</p>}
        {msg && <p className="desc" role="status">{msg}</p>}
      </div></div>
  );
}

export function SystemPage({ st, log, big, setBig }: { st: State | null; log: Log | null; big: boolean; setBig: (b: boolean) => void }) {
  const s = st?.status, on = !!st?.online, demo = (log?.events ?? []).filter((e) => e.demo).length;
  const row = (k: string, ok: boolean, yes: string, no: string) => <li><span>{k}</span><Pill kind={ok ? "ok" : ""}>{ok ? yes : no}</Pill></li>;
  return (
    <article className="card">
      <div className="set-row"><div><h3>連線狀態</h3><p className="desc">從車子到通知，每一段現在通不通。</p></div>
        <ul className="sys">
          {row("oneM2M 平台（ACME CSE）", !!st?.platform, "運作中", "沒有回應")}
          {row("車上節點（ESP32-S3）", on, on && s ? linkText(s, st?.link) : "", "離線（Wi-Fi 和手機轉送都沒有）")}
          {row("供電", on && !!s!.power, on ? powerText(s!) : "", "不明")}
          {row("傾斜感測（MPU6050）", on && s!.tilt_deg >= 0, "正常", on ? "讀不到" : "不明")}
          {row("GPS（NEO-6M）", on && s!.gps_fix, "已定位", on ? `未定位，看得到 ${s!.sats_view} 顆` : "不明")}
          {row("AI 通知與問答", !!st?.llm_ok, st?.llm ?? "", `${st?.llm_note || "沒有設定"}，暫用範本`)}
          {row("Telegram 推播", !!st?.telegram, "已綁定", "還沒設定，通知只顯示在這裡")}
        </ul></div>
      <PhoneRow st={st} />
      <RelayRow st={st} />
      <SightingRow st={st} />
      <OtaRow st={st} />
      <Keys st={st} />
      <NotifyRow />
      <div className="set-row"><div><h3>顯示</h3><p className="desc">投影或遠一點看的時候，把字放大。</p></div>
        <div><label className="switch"><span>字放大</span><input type="checkbox" checked={big} onChange={(e) => setBig(e.target.checked)} /></label></div></div>
      <div className="set-row about"><div><h3>警報規則</h3></div><div>
        <p>上鎖後才偵測。搖晃幅度超過門檻並持續 3 秒、30 秒內晃 3 次，或比上鎖時多傾斜 45° 持續 2 秒，就發出警報。撞一下或輕輕晃都不算。</p>
        <p>2 分鐘內再犯，語音會換成更強的一句，最多三級。上鎖後 GPS 顯示車子離開超過 100 公尺，也會警報。</p>
        <p>標記 2 次搖晃誤報，靈敏度會自動調低一級。22:00 到 6:00 音量最多到「中」。</p></div></div>
      <div className="set-row about"><div><h3>資料</h3></div><div>
        {demo ? <p>現在載入了 <b>{demo} 筆示範資料</b>（模擬過去兩週停在學校和市區的情形），在列表裡標「示範」，用來展示一週統計、移動軌跡和問 AI。清掉：在電腦執行 <code>platform/.venv/bin/python tools/demo_data.py clear</code>。其他紀錄都來自車上的節點。</p>
          : <p>這裡的狀態和紀錄都來自車上的節點，沒有模擬資料。</p>}
        <p>從網頁觸發的測試警報會標成「測試」，不算進統計。</p>
        <p>紀錄存在這台電腦。產生通知和回答問題時，事件內容會送給你設定的 AI（{st?.llm ?? "還沒設定"}），不包含座標。</p></div></div>
      <div className="set-row about"><div><h3>關於</h3></div><div><p>ScootGuard：機車防盜與找車。國立臺灣海洋大學資工系「物聯網技術與應用」期末專題，第 11 組。</p></div></div>
    </article>
  );
}
