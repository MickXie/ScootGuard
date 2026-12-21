// 儀表板外框與資料流程。分頁用網址的 #/<頁名>，可以直接分享或重新整理
import { useCallback, useEffect, useRef, useState } from "react";
import { Icon, Mark, type IconName } from "../shared/Icon";
import { api, type Log, type State } from "./api";
import { Tooltip, InstallBanner } from "./parts";
import { LivePage } from "./live";
import { Toasts } from "./Toasts";
import { AlertsPage, AskPage, Overview, SystemPage, WeekPage, liveView, type Msg } from "./pages";

type Page = "overview" | "live" | "alerts" | "week" | "ask" | "system";
const PAGES: Record<Page, [string, string, IconName, string]> = {
  overview: ["總覽", "車子現在的狀況，和今天發生的事", "home", "總覽"],
  live: ["即時監測", "搖晃、傾斜和 GPS，車子每 2 秒回報一次", "wave", "即時"],
  alerts: ["警報紀錄", "回報是不是真的有人動車，用來檢討誤報", "bell", "警報"],
  week: ["一週紀錄", "每一格是一小時，顏色越深，警報越多", "grid", "一週"],
  ask: ["問 AI", "用平常說話的方式，問你的車", "spark", "問 AI"],
  system: ["系統", "連線狀態、警報規則和資料說明", "gear", "系統"],
};
const readPage = (): Page => { const p = (location.hash.match(/^#\/(\w+)/) || [])[1]; return (p && p in PAGES ? p : "overview") as Page; };
const DOWN: State = { platform: false, online: false, age_s: null, status: null, map: null, trace: [], llm: null, llm_ok: false, telegram: false };

export function App() {
  const [page, setPage] = useState<Page>(readPage);
  const [st, setSt] = useState<State | null>(null);
  const [log, setLog] = useState<Log | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [big, setBigState] = useState(() => document.documentElement.classList.contains("big"));
  const lastLog = useRef("");

  useEffect(() => {
    const on = () => { setPage(readPage()); scrollTo(0, 0); };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  useEffect(() => { document.title = `${PAGES[page][0]}｜ScootGuard`; }, [page]);

  // 狀態每秒讀一次、紀錄每 2 秒讀一次；後端沒開時顯示「平台沒開」，不留舊畫面
  const reload = useCallback(() => api<Log>("/api/events").then((l) => {
    const k = JSON.stringify(l); if (k !== lastLog.current) { lastLog.current = k; setLog(l); }
  }).catch(() => {}), []);
  useEffect(() => {
    let dead = false;
    const go = () => api<State>("/api/state").catch(() => DOWN).then((s) => { if (!dead) setSt(s); });
    go(); reload();
    const a = setInterval(go, 1000), b = setInterval(reload, 2000);
    return () => { dead = true; clearInterval(a); clearInterval(b); };
  }, [reload]);

  const setBig = (b: boolean) => {
    document.documentElement.classList.toggle("big", b); setBigState(b);
    try { localStorage.setItem("scootguard-big", b ? "1" : "0"); } catch { /* 無痕模式 */ }
  };
  const v = liveView(st, log);
  const pend = (log?.events ?? []).filter((e) => e.type !== "test" && e.review === "pending").length;
  const links = (short: boolean) => (Object.keys(PAGES) as Page[]).map((p) => (
    <a key={p} href={`#/${p}`} aria-current={page === p ? "page" : undefined}><Icon name={PAGES[p][2]} />{PAGES[p][short ? 3 : 0]}
      {!short && p === "alerts" && pend > 0 && <span className="badge" aria-label={`${pend} 筆還沒回報`}>{pend}</span>}</a>));

  return (
    <>
      <aside className="side" aria-label="主選單">
        <a className="brand" href="/"><Mark size={30} />ScootGuard</a>
        <nav className="menu" aria-label="分頁">{links(false)}</nav>
        <div className="grow" />
        <a className="home" href="/"><Icon name="back" />回到首頁</a>
      </aside>
      <div className="main">
        <header className="top"><div className="in">
          <a className="tohome" href="/" aria-label="回到首頁"><Mark size={24} /><span>首頁</span></a>
          <div className="tl"><h1>{PAGES[page][0]}</h1><p className="sub">{PAGES[page][1]}</p></div>
          <a className={`livechip${st?.online ? " on" : ""}${v.cls === "alarm" ? " alarm" : ""}`} href="#/live"><i /><span>{v.sign}</span></a>
        </div></header>
        <main className="content">{(log?.track_demo || log?.events.some((e) => e.demo)) && <p className="demo-line">含示範資料（地圖路線與部分事件），實測結果見報告</p>}<InstallBanner st={st} /><section key={page} className="page enter" data-page={page}>
          {page === "overview" && <Overview st={st} log={log} reload={reload} />}
          {page === "live" && <LivePage st={st} log={log} reload={reload} />}
          {page === "alerts" && <AlertsPage log={log} reload={reload} />}
          {page === "week" && <WeekPage log={log} />}
          {page === "ask" && <AskPage st={st} msgs={msgs} setMsgs={setMsgs} />}
          {page === "system" && <SystemPage st={st} log={log} big={big} setBig={setBig} />}
        </section></main>
      </div>
      <nav className="tabbar" aria-label="分頁">{links(true)}</nav>
      <Toasts log={log} />
      <Tooltip />
    </>
  );
}
