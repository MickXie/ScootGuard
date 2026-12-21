// 手機開儀表板的登入頁：送出登入碼，成功後平台設好 cookie，再轉到 /app
import "../shared/theme.css";
import "../relay/relay.css";

const f = document.getElementById("f") as HTMLFormElement;
const code = document.getElementById("code") as HTMLInputElement;
const msg = document.getElementById("msg")!;

// 從 QR code 來的：網址 # 後面帶登入碼（# 後面不會送到伺服器），自動登入後從網址列拿掉
const fromQr = new URLSearchParams(location.hash.slice(1)).get("code");
history.replaceState(null, "", location.pathname);
if (fromQr && /^\d{8}$/.test(fromQr)) {
  code.value = fromQr;
  queueMicrotask(() => f.requestSubmit());
}

code.addEventListener("input", () => { msg.textContent = ""; code.value = code.value.replace(/\D/g, ""); });
f.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (code.value.length !== 8) { msg.textContent = "登入碼是 8 位數字"; return; }
  msg.textContent = "登入中⋯";
  try {
    const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: code.value }) });
    const j = await r.json();
    if (r.ok) location.href = "/app";
    else msg.textContent = j.error || "登入失敗";
  } catch {
    msg.textContent = "連不到平台，請確認電腦上的 start.sh 還在執行";
  }
});
