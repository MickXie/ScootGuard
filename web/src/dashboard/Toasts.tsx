// 新警報跳出通知：任何分頁都看得到。先跳出發生什麼事，AI 寫好後補上說明。
// 頁面不在眼前時，另外用電腦的系統通知（要在「系統」頁打開）。
import { useEffect, useRef, useState } from "react";
import { Icon } from "../shared/Icon";
import { LEVEL, TYPE, detail, when, type Ev, type Log } from "./api";

const KEY = "scootguard-notify";
export const canNotify = "Notification" in window;
export const notifyOn = () => { try { return canNotify && Notification.permission === "granted" && localStorage.getItem(KEY) === "1"; } catch { return false; } };
/** 打開或關閉系統通知；回傳最後是不是打開的 */
export async function setNotify(on: boolean) {
  if (on && (await Notification.requestPermission()) !== "granted") return false;
  try { localStorage.setItem(KEY, on ? "1" : "0"); } catch { return false; }
  return on;
}

const isTest = (e: Ev) => e.type === "test";
const title = (e: Ev) => (isTest(e) ? "測試警報" : `警報：${TYPE[e.type] ?? e.type}`);

export function Toasts({ log }: { log: Log | null }) {
  const [ids, setIds] = useState<string[]>([]);
  const seen = useRef<Set<string> | null>(null), told = useRef(new Set<string>());

  useEffect(() => {
    if (!log) return;
    const evs = log.events.filter((e) => e.level >= 2);
    if (!seen.current) { seen.current = new Set(evs.map((e) => e.id)); return; }   // 打開網頁前的舊紀錄不跳
    const fresh = evs.filter((e) => !seen.current!.has(e.id));
    if (fresh.length) {
      fresh.forEach((e) => seen.current!.add(e.id));
      setIds((x) => [...fresh.map((e) => e.id), ...x].slice(0, 3));
      fresh.forEach((e) => told.current.add(e.id));
    }
    for (const e of evs) {
      if (!told.current.has(e.id) || !e.alert) continue;                          // 等 AI 寫好再送系統通知
      told.current.delete(e.id);
      if (notifyOn() && !document.hasFocus()) {
        const n = new Notification(`ScootGuard ${title(e)}`, { body: e.alert.text, tag: e.id });
        n.onclick = () => { window.focus(); location.hash = "#/alerts"; n.close(); };
      }
    }
  }, [log]);

  const close = (id: string) => setIds((x) => x.filter((i) => i !== id));
  const list = ids.map((id) => log?.events.find((e) => e.id === id)).filter((e): e is Ev => !!e);
  return <div className="toasts">{list.map((e) => <Toast key={e.id} e={e} close={close} />)}</div>;
}

function Toast({ e, close }: { e: Ev; close: (id: string) => void }) {
  const done = !!e.alert, test = isTest(e);
  useEffect(() => {                                   // 測試的會自己消失；真的警報留著，等人按掉
    if (!test || !done) return;
    const t = setTimeout(() => close(e.id), 10000);
    return () => clearTimeout(t);
  }, [test, done, e.id]);
  return (
    <div className={`toast${test ? " test" : ""}`} role={test ? "status" : "alert"}>
      <span className="ti"><Icon name={test ? "bell" : "alert"} /></span>
      <div>
        <b>{title(e)}{!test && e.alert?.risk && <span className={`risk r${e.alert.risk}`}>風險{e.alert.risk}</span>}</b>
        <small>{when(e).toTimeString().slice(0, 5)}・{test ? "從網頁或指令觸發" : `${LEVEL[e.level] ?? ""}・${detail(e)}`}</small>
        <p>{e.alert ? e.alert.text : "AI 正在寫說明⋯"}</p>
        <a href="#/alerts" onClick={() => close(e.id)}>看警報紀錄</a>
      </div>
      <button type="button" aria-label="關閉通知" onClick={() => close(e.id)}><Icon name="plus" /></button>
    </div>
  );
}
