// 「幫忙轉送」網頁：任何人的 Android Chrome 都能用藍牙連上車子，把加密封包轉給平台、把平台的回覆寫回車子。
// 封包是加密的（ScootGuard_Node/relay_crypto.h），這個網頁只負責搬，看不到內容。
import "../shared/theme.css";
import "./relay.css";

const SVC = "6e7a0001-5c6f-4f4e-9a1b-53636f6f7447";
const UP = "6e7a0002-5c6f-4f4e-9a1b-53636f6f7447";
const DOWN = "6e7a0003-5c6f-4f4e-9a1b-53636f6f7447";
const EVERY_MS = 3000;

// Web Bluetooth 的型別 TypeScript 沒有內建，只宣告用到的部分
type Chr = { readValue(): Promise<DataView>; writeValueWithResponse(v: BufferSource): Promise<void> };
type Gatt = { connected: boolean; connect(): Promise<Gatt>; disconnect(): void; getPrimaryService(u: string): Promise<{ getCharacteristic(u: string): Promise<Chr> }> };
type Dev = { name?: string; gatt?: Gatt; addEventListener(t: string, f: () => void): void };
const bt = (navigator as unknown as { bluetooth?: { requestDevice(o: object): Promise<Dev> } }).bluetooth;

const $ = (id: string) => document.getElementById(id)!;
const state = $("state"), detail = $("detail"), go = $("go") as HTMLButtonElement, stop = $("stop") as HTMLButtonElement;
let dev: Dev | null = null, running = false, sent = 0, fails = 0;

function show(main: string, sub = "", tone: "" | "ok" | "bad" = "") {
  state.textContent = main;
  state.className = `state ${tone}`;
  detail.textContent = sub;
}

const b64 = (v: DataView) => btoa(String.fromCharCode(...new Uint8Array(v.buffer, v.byteOffset, v.byteLength)));
const unb64 = (s: string) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function loop(up: Chr, down: Chr) {
  while (running && dev?.gatt?.connected) {
    try {
      const pkt = await up.readValue();
      if (pkt.byteLength > 0) {
        const r = await fetch("/api/relay", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ p: b64(pkt) }) });
        if (!r.ok) throw new Error(r.status === 400 ? "平台不認得這個封包" : `平台回應 ${r.status}`);
        const { p } = await r.json();
        await down.writeValueWithResponse(unb64(p));
        sent++; fails = 0;
        show("轉送中", `已經幫忙轉了 ${sent} 次，最後一次 ${new Date().toLocaleTimeString("zh-TW")}`, "ok");
      }
    } catch (e) {
      fails++;
      show("轉送暫時失敗，會再試", e instanceof Error ? e.message : String(e), "bad");
      if (fails >= 10) break;
    }
    await sleep(EVERY_MS);
  }
  if (running) show("和車子斷線了", "走近一點再按一次「連上車子」。", "bad");
  finish();
}

function finish() {
  running = false;
  go.hidden = false; stop.hidden = true;
}

go.addEventListener("click", async () => {
  if (!bt) return;
  try {
    show("找車子中…", "在跳出來的清單選「ScootGuard」。");
    dev = await bt.requestDevice({ filters: [{ name: "ScootGuard" }], optionalServices: [SVC] });
    dev.addEventListener("gattserverdisconnected", () => { if (running) show("和車子斷線了", "走近一點再按一次。", "bad"); });
    const gatt = await dev.gatt!.connect();
    const svc = await gatt.getPrimaryService(SVC);
    const [up, down] = await Promise.all([svc.getCharacteristic(UP), svc.getCharacteristic(DOWN)]);
    await down.writeValueWithResponse(new Uint8Array([0x68]));   // 先說 hi：車子就知道這是轉送，不會要求配對
    running = true; sent = 0; fails = 0;
    go.hidden = true; stop.hidden = false;
    show("連上了", "開始轉送…", "ok");
    loop(up, down);
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    show("沒有連上", /cancel/i.test(msg) ? "你取消了選擇。" : msg, "bad");
    finish();
  }
});

stop.addEventListener("click", () => {
  running = false;
  dev?.gatt?.disconnect();
  show("已停止", `這次幫忙轉了 ${sent} 次，謝謝你！`);
  finish();
});

if (!bt) {
  go.disabled = true;
  show("這個瀏覽器不能用藍牙", "請用 Android 手機的 Chrome 打開這個網址。iPhone 的瀏覽器目前不支援。", "bad");
}
$("support").textContent = location.protocol === "https:" || location.hostname === "127.0.0.1" || location.hostname === "localhost" ? "" : "要用 https 網址打開，藍牙才能用。";
