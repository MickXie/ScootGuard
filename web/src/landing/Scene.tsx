// 首屏動畫：夜裡停著的一台機車（示意，不是真實資料）
// 劇本（秒）：停好上鎖 → 貓跳上座墊，只記錄 → 有人搖車，數滿 3 秒 → 車子開口、通知送出 → 找車 → 重來
import { useEffect, useRef, useState } from "react";
import { prefersReduced } from "../shared/motion";

export type Stage = { at: number; key: string; t: string; s: string; alarm?: boolean };
export const SCRIPT: Stage[] = [
  { at: 0, key: "park", t: "停好了，已上鎖", s: "座墊下的節點開始看守" },
  { at: 3.5, key: "cat", t: "貓跳上座墊", s: "輕輕晃一下，只記錄，不吵人" },
  { at: 8, key: "shake", t: "有人在搖車", s: "連續搖晃 3 秒，才算警報" },
  { at: 12.4, key: "alarm", t: "發出警報", s: "車子先開口，再把通知送給你", alarm: true },
  { at: 18.5, key: "find", t: "忘了停在哪？", s: "按一下，讓車子自己出聲" },
];
const LOOP = 23.5;

/** 側面的機車，地面在 y=600；首頁各張圖共用 */
export function Scooter({ ghost = false }: { ghost?: boolean }) {
  return (
    <g className={ghost ? "sc ghost" : "sc"}>
      {[250, 566].map((x) => <g key={x}><circle className="sc-tire" cx={x} cy={546} r={46} /><circle className="sc-rim" cx={x} cy={546} r={22} /><circle className="sc-hub" cx={x} cy={546} r={6} /></g>)}
      <path className="sc-pipe" d="M282 562 H372" />
      <path className="sc-metal" d="M536 430 L566 546" />
      <path className="sc-body2" d="M318 504 H474 C492 504 502 492 508 478 L526 488 C516 520 498 536 470 536 H334 Z" />
      <path className="sc-body" d="M170 458 C190 416 250 400 318 400 H404 C416 440 410 480 426 508 H322 C312 466 216 458 190 500 C176 494 168 476 170 458 Z" />
      <path className="sc-shine" d="M196 446 C224 424 268 416 330 416 H386" />
      <path className="sc-seat" d="M192 402 C206 374 258 370 300 376 C340 362 394 368 412 396 C404 408 208 412 192 402 Z" />
      <path className="sc-body" d="M472 508 C500 466 506 384 508 326 C526 312 554 322 560 344 C568 398 552 456 526 502 Z" />
      <path className="sc-shine" d="M524 346 C526 392 518 440 504 476" />
      <path className="sc-body" d="M500 524 C512 478 592 472 620 520 C590 502 544 502 514 534 Z" />
      <path className="sc-metal" d="M516 324 L502 292 M464 286 L516 296 M500 290 L484 246" />
      <ellipse className="sc-seat" cx={479} cy={234} rx={18} ry={12} transform="rotate(-18 479 234)" />
      <path className="sc-lamp" d="M552 334 C572 336 578 356 566 368 C558 362 552 350 552 334 Z" />
      <rect className="sc-tail" x={164} y={446} width={16} height={24} rx={6} />
    </g>
  );
}
/** 座墊下的 ScootGuard 節點 */
const Node = () => <g className="node"><circle className="node-ring" cx={350} cy={452} r={26} /><rect x={330} y={438} width={40} height={28} rx={8} /><circle className="node-led" cx={350} cy={452} r={5} /></g>;
const Waves = ({ x = 350, y = 440 }: { x?: number; y?: number }) => <g className="waves">{[0, 1, 2].map((k) => <circle key={k} cx={x} cy={y} r={250} style={{ animationDelay: `${k * .55}s` }} />)}</g>;
const Bubble = ({ text, cls, w }: { text: string; cls: string; w: number }) => (
  <g className={`say ${cls}`}><path d={`M${400 - w / 2 + 24} 96 H${400 + w / 2 - 24} a24 24 0 0 1 24 24 v36 a24 24 0 0 1 -24 24 H416 l-26 30 v-30 H${400 - w / 2 + 24} a24 24 0 0 1 -24 -24 v-36 a24 24 0 0 1 24 -24 Z`} /><text x={400} y={148} textAnchor="middle">{text}</text></g>
);

export function NightScene({ onStage }: { onStage: (s: Stage) => void }) {
  const ref = useRef<SVGSVGElement>(null);
  const [i, setI] = useState(() => (prefersReduced() ? 3 : 0));
  const [run, setRun] = useState(true);
  useEffect(() => { onStage(SCRIPT[i]); }, [i, onStage]);
  useEffect(() => {
    if (prefersReduced()) return;
    let seen = true;
    const upd = () => setRun(seen && !document.hidden);
    const io = new IntersectionObserver(([e]) => { seen = e.isIntersecting; upd(); });
    io.observe(ref.current!); document.addEventListener("visibilitychange", upd);
    return () => { io.disconnect(); document.removeEventListener("visibilitychange", upd); };
  }, []);
  useEffect(() => {
    if (!run || prefersReduced()) return;
    const t = setTimeout(() => setI((i + 1) % SCRIPT.length), ((SCRIPT[i + 1]?.at ?? LOOP) - SCRIPT[i].at) * 1000);
    return () => clearTimeout(t);
  }, [i, run]);
  return (
    <svg ref={ref} className={`scene s-${SCRIPT[i].key}${run ? "" : " paused"}`} viewBox="0 0 900 660" preserveAspectRatio="xMidYMax meet" aria-hidden="true">
      <defs>
        <linearGradient id="cone" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="var(--gold-glow)" stopOpacity=".34" /><stop offset="1" stopColor="var(--gold-glow)" stopOpacity=".03" /></linearGradient>
        <radialGradient id="pool"><stop offset="0" stopColor="var(--gold-glow)" stopOpacity=".3" /><stop offset="1" stopColor="var(--gold-glow)" stopOpacity="0" /></radialGradient>
      </defs>
      {/* 街景：樓房、窗戶、地面、停車格 */}
      <g className="city">
        <path d="M-900 600 V360 H-740 V280 H-600 V420 H-470 V320 H-320 V400 H-190 V240 H-40 V340 H70 V200 H210 V310 H330 V160 H480 V280 H590 V210 H730 V330 H850 V180 H1010 V300 H1200 V600 Z" />
        {[[100, 240], [150, 240], [100, 290], [360, 200], [410, 200], [410, 250], [360, 300], [620, 250], [670, 300], [890, 220], [940, 270], [890, 320]].map(([x, y], k) => <rect key={k} className={k % 4 === 1 ? "win-off" : ""} x={x} y={y} width={22} height={26} rx={3} style={{ animationDelay: `${k * 1.7}s` }} />)}
      </g>
      <line className="ground" x1={-1600} x2={1800} y1={594} y2={594} />
      <path className="slots" d="M120 604 L70 656 M690 604 L720 656 M1010 604 L1080 656" />
      <g transform="translate(690 60) scale(.9)"><Scooter ghost /></g>
      {/* 路燈 */}
      <path className="cone" d="M128 92 H196 L640 596 H40 Z" fill="url(#cone)" /><ellipse cx={350} cy={600} rx={340} ry={30} fill="url(#pool)" />
      <path className="post" d="M70 596 V110 C70 74 96 70 160 78" /><path className="bulb" d="M124 78 H200 L192 94 H132 Z" />

      <Waves />
      <g className="who"><g className="who-in">
        <path className="leg a" d="M700 440 L684 520 L690 592" /><path className="leg b" d="M716 440 L736 516 L734 592" />
        <path className="coat" d="M676 306 C690 280 734 280 746 310 C756 360 752 420 746 462 H674 C668 420 666 350 676 306 Z" />
        <path className="arm" d="M690 322 C650 340 590 326 524 298" />
        <path className="coat" d="M676 262 C672 222 744 214 748 260 C750 284 738 296 712 296 C688 296 678 284 676 262 Z" /><path className="face" d="M680 258 C684 240 706 238 712 256 C712 276 688 282 680 258 Z" />
      </g></g>
      <g className="bike"><Scooter /><Node />
        <g className="cat"><path d="M246 378 C230 372 228 336 250 322 L246 296 L262 306 H280 L296 296 L294 326 C314 340 316 370 306 378 Z" /><path className="tail" d="M306 372 C338 372 338 344 326 332" /><path className="eyes" d="M260 316 v5 M281 316 v5" /></g>
      </g>
      <g className="lockmark"><rect x={392} y={252} width={40} height={32} rx={8} /><path d="M400 252 v-10 a12 12 0 0 1 24 0 v10" /></g>
      <g className="count">{[0, 1, 2].map((k) => <g key={k} style={{ ["--k" as string]: k }}><circle className="c0" cx={300 + k * 90} cy={150} r={32} /><circle className="c1" cx={300 + k * 90} cy={150} r={32} pathLength={1} transform={`rotate(-90 ${300 + k * 90} 150)`} /><text x={300 + k * 90} y={159} textAnchor="middle">{k + 1}</text></g>)}</g>
      <path className="link" d="M372 436 C520 60 660 60 762 130" />
      <Bubble cls="warn" w={420} text="「請不要碰這台機車！」" /><Bubble cls="here" w={260} text="「我在這裡！」" />
      <g className="cell-phone"><rect x={764} y={70} width={112} height={196} rx={20} /><rect className="screen2" x={773} y={82} width={94} height={172} rx={12} />
        <g className="note"><rect x={779} y={112} width={82} height={56} rx={9} /><text x={788} y={134}>機車警報</text><text className="sm" x={788} y={154}>有人在搖車</text></g>
        <g className="ring"><circle cx={820} cy={168} r={33} /><text x={820} y={174} textAnchor="middle">出聲</text></g></g>
    </svg>
  );
}

/** 「晃 3 秒才算數」：車在晃，1、2、3 依序填滿，第三格滿了才亮喇叭 */
export function ShakeDemo() {
  return (
    <svg className="shake-demo" viewBox="0 0 760 200" aria-hidden="true">
      <g transform="translate(-60 -84) scale(.47)"><g className="bike"><Scooter /><Node /></g></g>
      {[0, 1, 2].map((k) => <g key={k} className="tick" style={{ ["--k" as string]: k }}><circle className="c0" cx={330 + k * 104} cy={108} r={38} /><circle className="c1" cx={330 + k * 104} cy={108} r={38} pathLength={1} transform={`rotate(-90 ${330 + k * 104} 108)`} /><text x={330 + k * 104} y={119} textAnchor="middle">{k + 1}</text></g>)}
      <g className="horn"><circle cx={672} cy={108} r={50} /><path d="M668 86 L650 100 H636 V118 H650 L668 132 Z M682 96 a18 18 0 0 1 0 26 M694 84 a36 36 0 0 1 0 50" /></g>
      <text className="cap" x={434} y={184} textAnchor="middle">連續搖晃的秒數</text><text className="cap" x={672} y={184} textAnchor="middle">開口警告</text>
    </svg>
  );
}

export { Node, Waves };
