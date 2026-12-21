package app.scootguard.helper;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.JsResult;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;

/**
 * 打開 App 就是儀表板（內嵌網頁），同時在背景開「被動轉送」服務。
 * 第一次：用手機相機掃電腦儀表板「系統」頁的 App QR code（scootguard://open?url=…&code=…），
 * App 記住網址並自動登入；之後打開就直接是儀表板。
 */
public class MainActivity extends Activity {
    static final String PREFS = "sg";
    private WebView web;
    private TextView bar;
    private final Handler ui = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        bar = new TextView(this);
        bar.setPadding(24, 12, 24, 12);
        bar.setTextSize(13);
        bar.setTextColor(Color.parseColor("#17281F"));
        bar.setBackgroundColor(Color.parseColor("#E6E8DA"));
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        CookieManager.getInstance().setAcceptCookie(true);
        // 給儀表板的「找車」：這支手機現在聽到車子的訊號多強（只有這一個數字，沒有其他資料）。只會在自己的平台網址裡開，見下面的 shouldOverrideUrlLoading
        web.addJavascriptInterface(new Object() {
            @JavascriptInterface
            public String rssi() {
                long at = RelayService.lastRssiAt;
                return at == 0 ? "null" : "{\"rssi\":" + RelayService.lastRssi + ",\"age_ms\":" + (System.currentTimeMillis() - at) + "}";
            }
            // 手機鑰匙配對：新版 Android 從「設定 → 藍牙」點 ScootGuard 會說「需要應用程式才能使用這個裝置」，
            // 改由 App 對最近聽到的車子發起配對，系統會跳出正常的配對視窗。車子要先在配對模式（網頁按「配對手機」）。
            @JavascriptInterface
            public String pairKey() {
                android.bluetooth.BluetoothDevice d = RelayService.lastDevice;
                if (d == null || System.currentTimeMillis() - RelayService.lastVerifiedAt > 60000) return "no_device";
                try {
                    if (d.getBondState() == android.bluetooth.BluetoothDevice.BOND_BONDED) return "bonded";
                    return d.createBond() ? "started" : "failed";
                } catch (SecurityException e) { return "no_permission"; }
            }
        }, "ScootGuardApp");
        // WebView 預設不顯示網頁的 confirm()/alert()，confirm 會直接當成「取消」（例如「移除手機」按了沒反應）。
        // 這裡改用 Android 的對話框顯示。
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onJsConfirm(WebView v, String url, String message, JsResult r) {
                new AlertDialog.Builder(MainActivity.this).setMessage(message)
                        .setPositiveButton("確定", (d, w) -> r.confirm())
                        .setNegativeButton("取消", (d, w) -> r.cancel())
                        .setOnCancelListener(d -> r.cancel())
                        .show();
                return true;
            }
            @Override
            public boolean onJsAlert(WebView v, String url, String message, JsResult r) {
                new AlertDialog.Builder(MainActivity.this).setMessage(message)
                        .setPositiveButton("好", (d, w) -> r.confirm())
                        .setOnCancelListener(d -> r.confirm())
                        .show();
                return true;
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                String base = baseUrl();
                Uri u = r.getUrl(), b = base == null ? null : Uri.parse(base);
                // 比對完整的 scheme＋主機＋埠，不能只比開頭：x.trycloudflare.com.壞人.com 也是同樣開頭
                if (b != null && "https".equals(u.getScheme()) && b.getHost() != null
                        && b.getHost().equalsIgnoreCase(u.getHost()) && u.getPort() == b.getPort()) return false;   // 自己的網址留在 App 裡
                String sc = u.getScheme();
                if ("https".equals(sc) || "http".equals(sc)) startActivity(new Intent(Intent.ACTION_VIEW, u));   // 其他網頁（地圖等）用瀏覽器開
                return true;                                                                                       // 其他 scheme 一律不開
            }
            @Override
            public void onPageFinished(WebView v, String url) { CookieManager.getInstance().flush(); }   // 登入記住
        });
        root.addView(bar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        root.addView(web, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        setContentView(root);
        handle(getIntent());
        askPermissionsThenStart();
        ui.post(tick);
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        handle(i);
    }

    String baseUrl() { return getSharedPreferences(PREFS, MODE_PRIVATE).getString("url", null); }

    /** 從 QR code 打開：記住網址；有登入碼就放在 # 後面（不會送到伺服器），登入頁會自動送出 */
    private void handle(Intent i) {
        Uri d = i == null ? null : i.getData();
        if (d != null && "scootguard".equals(d.getScheme())) {
            String url = d.getQueryParameter("url");
            String code = d.getQueryParameter("code");
            if (code != null && !code.matches("\\d{8}")) code = null;
            if (url != null && url.matches("https://[a-z0-9-]+\\.trycloudflare\\.com") && !url.equals(baseUrl())) {
                // 任何網頁都能放這種連結，所以換網址前一定要使用者看過、按確定。
                // 不然壞人的連結可以讓 App 默默把手機位置送到他的伺服器。
                final String u = url, c = code;
                new AlertDialog.Builder(this)
                        .setTitle("改用這個平台網址？")
                        .setMessage(url.replace("https://", "") + "\n\n只有在你剛剛掃了自己電腦上的 ScootGuard QR code 時才按「改用」。"
                                + "App 會把「在哪裡看到車子」送到這個網址。")
                        .setPositiveButton("改用", (dlg, w) -> {
                            getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString("url", u).apply();
                            RelayService.start(this);   // 服務改用新網址
                            open(c);
                        })
                        .setNegativeButton("取消", (dlg, w) -> open(null))
                        .setCancelable(false)
                        .show();
                return;
            }
            open(code);
            return;
        }
        open(null);
    }

    private void open(String code) {
        String base = baseUrl();
        if (base == null) {
            web.loadDataWithBaseURL(null, "<html><body style='font-family:sans-serif;padding:24px;line-height:1.7'>"
                    + "<h2>還沒設定</h2><p>在電腦打開 ScootGuard 儀表板 →「系統」頁 →「用 App 開」，"
                    + "用手機相機掃那個 QR code。</p></body></html>", "text/html", "utf-8", null);
            return;
        }
        web.loadUrl(base + "/app" + (code != null ? "#code=" + code : ""));
    }

    private final Runnable tick = new Runnable() {
        @Override public void run() {
            bar.setText(RelayService.statusLine);
            ui.postDelayed(this, 2000);
        }
    };

    private void askPermissionsThenStart() {
        List<String> need = new ArrayList<>();
        if (Build.VERSION.SDK_INT >= 31) {
            need.add(Manifest.permission.BLUETOOTH_SCAN);
            need.add(Manifest.permission.BLUETOOTH_CONNECT);
        }
        need.add(Manifest.permission.ACCESS_FINE_LOCATION);
        if (Build.VERSION.SDK_INT >= 33) need.add(Manifest.permission.POST_NOTIFICATIONS);
        List<String> missing = new ArrayList<>();
        for (String p : need) if (checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) missing.add(p);
        if (missing.isEmpty()) RelayService.start(this);
        else requestPermissions(missing.toArray(new String[0]), 1);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] res) {
        for (int r : res) if (r != PackageManager.PERMISSION_GRANTED) {
            RelayService.statusLine = "被動轉送沒有開：要允許「附近的裝置」和「位置」權限（到設定 → 應用程式 → ScootGuard 打開）";
            return;
        }
        RelayService.start(this);
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        ui.removeCallbacks(tick);
        super.onDestroy();
    }
}
