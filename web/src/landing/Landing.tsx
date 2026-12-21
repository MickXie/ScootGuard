// 首頁（產品介紹）。成果的數字是 2026-12-21 用真的板子量的，量法寫在 README
import { useEffect, useRef, useState, type ReactNode } from "react";
import { NightScene, Node, SCRIPT, Scooter, ShakeDemo, Waves, type Stage } from "./Scene";
import { Icon, Mark } from "../shared/Icon";
import { prefersReduced, useInView } from "../shared/motion";

/* ---------- 示意用的一週紀錄（固定的假資料，畫面上標了「示意」） ---------- */
const HOT: Record<string, number> = { "1-2": 1, "3-23": 2, "4-1": 1, "5-18": 1, "6-0": 4, "6-1": 2 };
const pattern = (d: number, h: number) => HOT[`${d}-${h}`] ?? 0;
const MOCK_DAYS = ["一", "二", "三", "四", "五", "六", "日"];

/* ---------- 導覽列：首屏上透明，往下捲變實心；往下收起、往上出現 ---------- */
function Nav() {
  const [solid, setSolid] = useState(false);
  const [hide, setHide] = useState(false);
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    let lastY = scrollY;
    const on = () => {
      const y = scrollY, heroH = document.querySelector<HTMLElement>(".hero")?.offsetHeight ?? 600;
      setSolid(y > heroH - 90);
      const focused = ref.current?.matches(":focus-within");
      if (y > 400 && y > lastY + 4 && !focused) setHide(true);
      else if (y < lastY - 4 || y < 400) setHide(false);
      lastY = y;
    };
    addEventListener("scroll", on, { passive: true }); on();
    return () => removeEventListener("scroll", on);
  }, []);
  return (
    <header ref={ref} className={`nav${solid ? " solid" : ""}${hide ? " hide" : ""}`}>
      <div className="wrap bar">
        <a className="brand" href="/" aria-label="ScootGuard 首頁"><Mark />ScootGuard</a>
        <nav className="links" aria-label="首頁導覽">
          <a href="#product">儀表板</a><a href="#how">運作方式</a><a href="#results">實測成果</a><a href="#find">找車</a><a href="#faq">常見問題</a>
        </nav>
        <a className="btn" href="/app">進入儀表板</a>
      </div>
    </header>
  );
}

/* ---------- 首屏 ---------- */
function Hero() {
  const [stage, setStage] = useState<Stage>(SCRIPT[0]);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const r = requestAnimationFrame(() => requestAnimationFrame(() => setReady(true)));
    const t = setTimeout(() => setReady(true), 400);   // 分頁在背景時 rAF 不跑：標題還是要出現
    return () => { cancelAnimationFrame(r); clearTimeout(t); };
  }, []);
  const lines = ["有人動你的車，", "它會自己", "開口說話。"];
  return (
    <section className={`hero${ready ? " ready" : ""}`} aria-labelledby="hero-title">
      <div className={`wrap story-${stage.key}`}>
          <h1 id="hero-title">
            {lines.map((l, i) => <span className={`ln ${i ? "says" : "touch"}`} key={l}><span style={{ transitionDelay: `${120 + i * 110}ms` }}>{l}</span></span>)}
          </h1>
          <div className="scene-box">
            <NightScene onStage={setStage} />
            <div className={`readout${stage.alarm ? " alarm" : ""}`} aria-live="off">
              <i className="dot" /><b>{stage.t}</b><small>{stage.s}</small>
            </div>
          </div>
          <div className="copy">
          <p className="lede">離開時手機走遠，車子自己上鎖；有人用力搖車或推倒它，喇叭先開口警告，再把通知送給你。忘了停在哪，也能叫它出聲。</p>
          <div className="cta">
            <a className="btn solid" href="/app">進入儀表板</a>
            <a className="btn line" href="#how">看它怎麼判斷</a>
          </div>
          </div>
        <div className="foot">
          <ul className="facts">
            <li><Icon name="check" />中文語音，三級警告</li>
            <li><Icon name="check" />輕碰只記錄，不吵人</li>
            <li><Icon name="check" />資料走 oneM2M 標準平台</li>
          </ul>
        </div>
      </div>
    </section>
  );
}

/* ---------- 產品：儀表板大圖＋手機通知 ---------- */
function Product() {
  const [noticeRef, noticeIn] = useInView<HTMLDivElement>(.6);
  return (
    <section className="product" id="product" aria-labelledby="product-title">
      <div className="wrap">
        <div className="stage">
          <div className="screen" role="img" aria-label="儀表板畫面示意：車子正在看守中、今天的警報次數、一週紀錄與 AI 通知">
            <div className="chrome"><i /><i /><i /><span>儀表板畫面示意</span></div>
            <div className="app">
              <aside><b><Mark size={16} />ScootGuard</b><span className="on">總覽</span><span>即時監測</span><span>警報紀錄</span><span>一週紀錄</span><span>問 AI</span></aside>
              <div className="main">
                <h4>車子現在</h4>
                <div className="tile">
                  <div className="lock"><div className="win">看守中</div><div><strong>車子很平靜，防盜已啟動</strong><small>1 秒前更新</small></div></div>
                  <div className="kpis">
                    <div className="hi"><small>警報</small><b className="num">2<span>次</span></b></div>
                    <div><small>再犯</small><b className="num">1<span>次</span></b></div>
                    <div><small>傾斜</small><b className="num">3<span>度</span></b></div>
                  </div>
                </div>
                <div className="tile"><small>這一週什麼時候有人動車</small>
                  <div className="week">{MOCK_DAYS.map((d, i) => <WeekRow key={d} label={d} row={i} />)}</div>
                </div>
                <div className="tile summary"><b>你問</b>昨天晚上有人碰我的車嗎？<br /><b>AI 答</b>有，凌晨 0 點多有 4 次警報，其中幾次是短時間內再犯，建議換個地方停。</div>
              </div>
            </div>
          </div>
          <div ref={noticeRef} className={`notice${noticeIn ? " in" : ""}`} role="img" aria-label="手機通知示意">
            <span className="ic"><Icon name="bell" /></span>
            <div><b>通知示意：車身被搖晃</b><small>你的機車連續搖晃超過 3 秒，已經用語音警告。建議先到附近看一下。</small></div>
          </div>
        </div>
        <div className="intro">
          <h2 id="product-title">車子怎麼了，<br />一頁就看得到。</h2>
          <p>現在有沒有上鎖、有沒有人動過、停在哪裡。狀態由車上的感測器回報，AI 只負責把它寫成好懂的一句話。</p>
        </div>
        <Bento />
      </div>
    </section>
  );
}
function WeekRow({ label, row }: { label: string; row: number }) {
  return <><span>{label}</span>{Array.from({ length: 24 }, (_, h) => <i key={h} className={`l${pattern(row, h)}`} />)}</>;
}

function Typing({ text, start }: { text: string; start: boolean }) {
  const [n, setN] = useState(() => (prefersReduced() ? text.length : 0));
  useEffect(() => {
    if (!start || n >= text.length) return;
    const t = setTimeout(() => setN(n + 1), 42);
    return () => clearTimeout(t);
  }, [start, n, text]);
  return <><span>{text.slice(0, n)}</span><span className="caret" /></>;
}

function Bento() {
  const [bubbleRef, bubbleIn] = useInView<HTMLDivElement>(.6);
  const [mwRef, mwIn] = useInView<HTMLDivElement>(.4);
  return (
    <div className="bento">
      <article className="cell a">
        <h3>晃 3 秒才算數，不亂叫</h3>
        <p>風吹、路過擦到，幅度小又很快停；想移車或撬鎖，會大力晃個不停。車上的程式看「晃多大、多久、幾次」，而且上鎖後才開始看。</p>
        <ShakeDemo />
      </article>
      <article className="cell b">
        <h3>它真的會說話</h3>
        <p>2 分鐘內再犯，就換更強的一句，共三級。</p>
        <div ref={bubbleRef} className="bubble">
          <Typing start={bubbleIn} text="請不要碰這台機車，你的行為已經被記錄了。⋯⋯警告！這台車有防盜系統，車主已經收到通知。⋯⋯最後警告！請立刻離開，我正在通知車主！" />
        </div>
      </article>
      <article className="cell c">
        <h3>哪個時段最危險，一眼看出來</h3>
        <p>每一格是一小時，顏色越深，警報越多。（圖為示意）</p>
        <div ref={mwRef} className={`mini-week${mwIn ? " in" : ""}`} aria-hidden="true">
          {Array.from({ length: 24 * 5 }, (_, k) => <i key={k} className={`l${pattern(2 + Math.floor(k / 24), k % 24)}`} style={{ ["--k" as string]: k }} />)}
        </div>
      </article>
      <article className="cell d">
        <h3>不知道的，就說不知道</h3>
        <p>車子斷線時不會假裝平安，GPS 沒定位就不給位置。斷線期間的警報先存在車上，連上再補傳。</p>
        <div className="states" aria-hidden="true">
          <div><i style={{ background: "var(--brand)" }} />看守中</div>
          <div><i style={{ background: "var(--gold)" }} />沒有上鎖</div>
          <div><i className="hatch" />離線，不知道現況</div>
        </div>
      </article>
    </div>
  );
}

/* ---------- 運作方式：左邊步驟固定，右邊的圖捲到哪，左邊亮哪一步 ---------- */
const STEPS = [
  { h: "車上感測", p: "MPU6050 量搖晃的幅度和傾斜，GPS 記位置。上鎖後，ESP32-S3 在車上判斷：用力晃 3 秒、30 秒內晃 3 次，或比上鎖時多傾斜 45 度，就是警報。" },
  { h: "先出聲，再上傳", p: "喇叭先用中文警告，播完再把事件送到 oneM2M 平台。連不上時，事件先存在車上。" },
  { h: "AI 寫成通知", p: "AI 把感測數字寫成一句好懂的通知，也能回答你的問題。地圖連結由程式附上，AI 不能自己編位置。" },
];
function How() {
  const [on, setOn] = useState(0);
  const panels = useRef<(HTMLDivElement | null)[]>([]);
  useEffect(() => {
    const io = new IntersectionObserver((ens) => ens.forEach((en) => {
      if (en.isIntersecting) setOn(Number((en.target as HTMLElement).dataset.i));
    }), { rootMargin: "-45% 0px -45% 0px" });
    panels.current.forEach((p) => p && io.observe(p));
    return () => io.disconnect();
  }, []);
  const panel = (i: number, label: string, tag: string, body: ReactNode) => (
    <div className={`panel${on === i || prefersReduced() ? " on" : ""}`} data-i={i} ref={(el) => { panels.current[i] = el; }} role="img" aria-label={label}>
      {body}<span className="tag">{tag}</span>
    </div>
  );
  return (
    <section className="how sec" id="how" aria-labelledby="how-title">
      <div className="wrap">
        <div className="intro">
          <h2 id="how-title">從一次搖晃，<br />到一句通知。</h2>
          <p>要不要警告，由車上的程式決定，不用等 AI。平台和 AI 負責讓你知道，還有回答你的問題。</p>
        </div>
        <div className="scrolly">
          <ol className="steps">
            {STEPS.map((s, i) => (
              <li key={s.h} className={on === i ? "on" : ""}><span className="n num">{i + 1}</span><h3>{s.h}</h3><p>{s.p}</p></li>
            ))}
          </ol>
          <div className="panels">
            {panel(0, "示意：機車上的三種感測器", "三種感測器，一片 ESP32-S3",
              <svg viewBox="80 150 640 480" aria-hidden="true">
                <line x1="80" x2="720" y1="594" y2="594" stroke="color-mix(in srgb, var(--glow-2) 30%, transparent)" strokeWidth="2" />
                <Scooter /><Node />
                {([[300, 420, 200, 270, "搖晃"], [350, 452, 350, 200, "傾斜"], [530, 340, 640, 230, "GPS"]] as const).map(([x, y, tx, ty, t]) => <g key={t}>
                  <line x1={x} y1={y} x2={tx} y2={ty} stroke="var(--glow)" strokeWidth="2" strokeDasharray="5 6" /><circle cx={x} cy={y} r="8" fill="var(--glow)" />
                  <rect x={tx - 54} y={ty - 24} width="108" height="46" rx="23" fill="var(--night-4)" /><text x={tx} y={ty + 6} fill="#fff" fontSize="20" textAnchor="middle">{t}</text></g>)}
              </svg>)}
            {panel(1, "示意：喇叭播出警告，再把事件送到 oneM2M 平台", "語音檔存在車上，不用等雲端產生",
              <svg viewBox="60 60 800 600" className="talk" aria-hidden="true">
                <line x1="60" x2="860" y1="594" y2="594" stroke="color-mix(in srgb, var(--glow-2) 30%, transparent)" strokeWidth="2" />
                <Waves /><Scooter /><Node />
                <rect x="90" y="96" width="420" height="96" rx="28" fill="#fff" /><path d="M300 190 l26 44 l18 -44 Z" fill="#fff" />
                <text x="116" y="132" fill="var(--brand)" fontSize="19" fontWeight="600">1　先開口</text><text x="116" y="168" fill="var(--ink)" fontSize="25">「請不要碰這台機車⋯」</text>
                <path d="M376 452 C520 452 600 420 690 356" fill="none" stroke="var(--glow-2)" strokeWidth="3" strokeDasharray="8 9" className="flow" />
                <rect x="616" y="236" width="224" height="112" rx="24" fill="var(--night-4)" stroke="var(--glow-2)" strokeWidth="1.5" /><text x="640" y="276" fill="var(--glow-2)" fontSize="19" fontWeight="600">2　再上傳</text><text x="640" y="314" fill="#fff" fontSize="22">oneM2M 平台</text>
              </svg>)}
            {panel(2, "示意：手機收到通知", "通知示意；手機推播走 Telegram，要先設定機器人",
              <div className="phone" aria-hidden="true">
                <div className="clock num">10:12</div>
                <div className="msg first"><b><span>ScootGuard</span><span>現在</span></b><strong>車身被搖晃</strong>你的機車連續搖晃超過 3 秒，已經用語音警告。建議先到附近看一下。</div>
                <div className="msg"><b><span>你問</span><span>昨天</span></b>我的車在哪？</div>
              </div>)}
          </div>
        </div>
      </div>
    </section>
  );
}

/* ---------- 成果 ---------- */
function Results() {
  const [ref, inView] = useInView<HTMLDivElement>(.5);
  return (
    <section className="sec results" id="results" aria-labelledby="results-title">
      <div className="wrap">
        <div className="intro">
          <h2 id="results-title">用真的板子，<br />測過才說。</h2>
          <p>下面的數字是 2026 年 12 月 21 日在實機上量的。還沒做到的，也一起寫在下面。</p>
        </div>
        <div className="result-grid">
          <div>
            <div ref={ref} className={`dots${inView ? " in" : ""}`} role="img" aria-label="從網頁下 12 個指令，車子完成 12 個">
              {Array.from({ length: 12 }, (_, i) => <i key={i} className="hit" style={{ ["--k" as string]: i }} />)}
            </div>
            <div className="dots-cap"><b className="num">12 / 12</b><span>從網頁下的指令，車子都有做完並回報</span></div>
          </div>
          <div className="figures">
            <div><b className="num">約 2<small>秒</small></b><p>按下「解鎖」，到車子回報完成（9 次）</p></div>
            <div><b className="num">4–6<small>秒</small></b><p>按下測試警報，到平台收到事件（2 次，含播完語音）</p></div>
            <div><b className="num">3<small>級</small></b><p>中文語音警告，2 分鐘內再犯就升級</p></div>
            <div><b className="num">0<small>筆錯誤</small></b><p>GPS 傳回 131 句資料，檢查碼全部正確</p></div>
          </div>
        </div>
        <p className="caveat">目前在室內用實機測試，還沒有裝上機車長期使用，所以沒有誤報率可以報告。GPS 收得到衛星，但室內還沒有完成定位。系統是多一層提醒，不能取代大鎖。</p>
      </div>
    </section>
  );
}

/* ---------- 找車 ---------- */
function Find() {
  return (
    <section className="privacy sec" id="find" aria-labelledby="find-title">
      <div className="wrap">
        <div className="seen">
          <div className="view ours"><span className="label">按一下，車子會說</span><div className="big">「我在這裡！<br />我在這裡！」</div></div>
          <div className="view cam"><span className="label">室內停車場的 GPS</span><div className="big">收不到訊號時，<br />我們不亂給位置。</div></div>
        </div>
        <div className="split">
          <div>
            <h2 id="find-title">在外面看地圖，<br />在附近聽聲音。</h2>
            <ul className="checks">
              <li><Icon name="check" /><span>戶外用 GPS 座標，直接開 Google 地圖</span></li>
              <li><Icon name="check" /><span>到了附近，按一下讓車子出聲、亮燈</span></li>
              <li><Icon name="check" /><span>用平常說話的方式問：「我的車在哪？」</span></li>
              <li><Icon name="check" /><span>警報會附上當時的位置，車被移走也有線索</span></li>
            </ul>
          </div>
          <table className="compare">
            <thead><tr><th scope="col"><span className="sr">項目</span></th><th scope="col">ScootGuard</th><th scope="col">只有大鎖</th></tr></thead>
            <tbody>
              <tr><th scope="row">有人搖車</th><td>用中文警告</td><td>沒有反應</td></tr>
              <tr><th scope="row">車主知不知道</th><td>收到通知</td><td>回來才發現</td></tr>
              <tr><th scope="row">忘記停哪裡</th><td>地圖或出聲</td><td>自己找</td></tr>
              <tr><th scope="row">擋得住硬撬</th><td>不行，要搭配大鎖</td><td>可以拖延</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

/* ---------- 常見問題：展開、收合有高度動畫 ---------- */
const QA = [
  ["風吹或隔壁停車碰到，會一直叫嗎？", "不會。幅度太小或只撞一下都不算；要用力搖晃 3 秒，或 30 秒內晃 3 次，才會發出警報。靈敏度可以在儀表板調高或調低。播完語音後的 2.5 秒也不判斷，避免喇叭自己震到感測器。"],
  ["沒有網路還有用嗎？", "會繼續記錄，但不出聲。連不到平台時通知送不到你手上，所以我們設定成只把警報存在車上，最多 20 筆，連上後再補傳。這個設定可以在韌體裡改。"],
  ["AI 做什麼？會不會亂講？", "AI 不決定要不要警報，只把事件寫成通知，和依紀錄回答問題。經緯度和地圖連結由程式附上，不交給 AI 寫。AI 連不上時，改用固定的範本。"],
  ["為什麼用 oneM2M？", "oneM2M 是物聯網的國際標準。車子把事件和狀態寫進平台，警報服務訂閱事件，網頁的指令也寫進平台讓車子讀。每一段都能單獨替換。"],
  ["資料存在哪裡？", "紀錄存在你自己的電腦，網頁只接受本機連線。產生通知和回答問題時，事件內容會送給你設定的 AI（DeepSeek 或 Claude），不包含座標。"],
  ["能取代大鎖嗎？", "不能。它負責嚇阻、通知和找車，擋不住硬撬。請和實體鎖一起用。"],
];
function QAItem({ q, a }: { q: string; a: string }) {
  const d = useRef<HTMLDetailsElement>(null), ans = useRef<HTMLDivElement>(null);
  const onClick = (ev: React.MouseEvent) => {
    const el = d.current!, box = ans.current!;
    if (prefersReduced() || !box.animate) return;
    ev.preventDefault();
    if (el.open) {
      const h = box.offsetHeight;
      box.animate([{ height: h + "px", opacity: 1 }, { height: "0px", opacity: 0 }], { duration: 380, easing: "cubic-bezier(.2,.7,.1,1)" })
        .onfinish = () => { el.open = false; };
    } else {
      el.open = true;
      const h = box.offsetHeight;
      box.animate([{ height: "0px", opacity: 0 }, { height: h + "px", opacity: 1 }], { duration: 480, easing: "cubic-bezier(.2,.7,.1,1)" });
    }
  };
  return (
    <details ref={d}>
      <summary onClick={onClick}>{q}<span className="pm" aria-hidden="true"><Icon name="plus" /></span></summary>
      <div className="ans" ref={ans}><p>{a}</p></div>
    </details>
  );
}
function Faq() {
  return (
    <section className="sec" id="faq" aria-labelledby="faq-title">
      <div className="wrap faq">
        <h2 id="faq-title">車主最常問的事</h2>
        <div className="qa">{QA.map(([q, a]) => <QAItem key={q} q={q} a={a} />)}</div>
      </div>
    </section>
  );
}

export function Landing() {
  return (
    <>
      <a className="skip" href="#main">跳到主要內容</a>
      <Nav />
      <main id="main">
        <Hero />
        <Product />
        <How />
        <Results />
        <Find />
        <Faq />
        <section className="final" aria-labelledby="final-title">
          <div className="wrap">
            <h2 id="final-title">打開儀表板，<br />看看你的車。</h2>
            <p>即時搖晃、警報紀錄、找車和問 AI，都在同一個地方。</p>
            <a className="btn solid" href="/app">進入儀表板</a>
          </div>
          <div className="wordmark" aria-hidden="true">ScootGuard</div>
        </section>
      </main>
      <footer className="foot-bar">
        <div className="wrap">
          <span>ScootGuard：機車防盜與找車。海大資工「物聯網技術與應用」期末專題，第 11 組</span>
          <span>謝侑均、潘鑫哲、顏家駿</span>
        </div>
      </footer>
    </>
  );
}
