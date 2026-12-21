package app.scootguard.helper;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanFilter;
import android.bluetooth.le.ScanRecord;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.webkit.CookieManager;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.util.Base64;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Arrays;
import java.util.Collections;
import java.util.Date;
import java.util.Locale;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/**
 * 被動轉送（像 AirTag）：
 * 1. 一直聽車子的藍牙廣播（廠商資料 0xFFFF，第一個 byte 是 2，共 21 bytes，已加密）。
 * 2. 聽到就連同手機位置送到平台 /api/beacon；平台回覆要不要連過去。
 * 3. 要的話自動連上車子，跑和轉送網頁一樣的流程（讀 UP → /api/relay → 寫 DOWN），平台說不用了就斷開。
 * 手機看不到內容：廣播和封包都用車子和平台才有的金鑰加密。
 */
@SuppressLint("MissingPermission")   // 權限在 MainActivity 要到才會啟動這個服務
public class RelayService extends Service {
    // 最近一次聽到車子廣播的訊號強度，給儀表板的「找車」顯示遠近（MainActivity 的 ScootGuardApp.rssi()）
    static volatile int lastRssi = 0;
    static volatile long lastRssiAt = 0;
    // 手機鑰匙配對的對象：只記「平台驗證過廣播內容」的裝置（加密＋驗證碼，別人偽造不出來），
    // 不能只看廣播格式，否則有人假裝成 ScootGuard，手機就會跟它配對（它是藍牙鍵盤，配對後能送按鍵）
    static volatile BluetoothDevice lastDevice = null;
    static volatile long lastVerifiedAt = 0;
    private static final String TAG = "ScootGuard";
    static final UUID SVC = UUID.fromString("6e7a0001-5c6f-4f4e-9a1b-53636f6f7447");
    static final UUID UP = UUID.fromString("6e7a0002-5c6f-4f4e-9a1b-53636f6f7447");
    static final UUID DOWN = UUID.fromString("6e7a0003-5c6f-4f4e-9a1b-53636f6f7447");
    static final int COMPANY = 0xFFFF, BEACON_LEN = 21, MAX_ROUNDS = 25;

    static volatile String statusLine = "被動轉送：啟動中⋯";

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService net = Executors.newSingleThreadExecutor();
    private final ScheduledExecutorService alertPoll = Executors.newSingleThreadScheduledExecutor();
    private boolean polling = false;
    private BluetoothLeScanner scanner;
    private LocationManager lm;
    private volatile Location lastLoc;
    private byte[] lastBeacon;
    private long lastBeaconPost, cooldownUntil, lastRelayAt;
    private int seen, relays;
    private volatile boolean busy;

    // 連線中的狀態
    private BluetoothGatt gatt;
    private BluetoothGattCharacteristic up, down;
    private int phase, rounds;          // phase：1 打招呼、2 寫回覆
    private boolean more;

    static void start(Context c) {
        Intent i = new Intent(c, RelayService.class);
        if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i); else c.startService(i);
    }

    @Override public IBinder onBind(Intent i) { return null; }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        startForegroundNotice();
        startLocation();
        startScan();
        if (!polling) { polling = true; alertPoll.scheduleWithFixedDelay(this::checkAlerts, 3, 5, TimeUnit.SECONDS); }
        return START_STICKY;
    }

    // ── 警報通知：每 5 秒問平台有沒有新警報，有就跳手機的系統通知（鎖螢幕也會跳） ──
    // 用 App 登入儀表板時存的 cookie 問「通道網址/api/latest」，只拿最新 5 筆，不含示範資料。
    // 第一次只記住現在最新的一筆，不會把以前的警報全部跳出來。
    private void checkAlerts() {
        try {
            String base = base();
            String cookie = base == null ? null : CookieManager.getInstance().getCookie(base);
            if (cookie == null) return;                       // 還沒在 App 裡登入
            HttpURLConnection c = (HttpURLConnection) new URL(base + "/api/latest").openConnection();
            c.setConnectTimeout(8000); c.setReadTimeout(8000);
            c.setRequestProperty("Cookie", cookie);
            if (c.getResponseCode() != 200) { c.disconnect(); return; }
            ByteArrayOutputStream buf = new ByteArrayOutputStream();
            try (InputStream in = c.getInputStream()) { byte[] b = new byte[4096]; int n; while ((n = in.read(b)) > 0) buf.write(b, 0, n); }
            c.disconnect();
            JSONArray a = new JSONObject(buf.toString("UTF-8")).getJSONArray("alerts");
            android.content.SharedPreferences sp = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE);
            String seen = sp.getString("alert_seen", null);
            if (seen == null) { sp.edit().putString("alert_seen", a.length() > 0 ? a.getJSONObject(a.length() - 1).getString("id") : "").apply(); return; }
            int start = 0;
            for (int i = 0; i < a.length(); i++) if (a.getJSONObject(i).getString("id").equals(seen)) start = i + 1;
            for (int i = start; i < a.length(); i++) {
                JSONObject e = a.getJSONObject(i);
                if (e.optInt("age_s") > 600) { seen = e.getString("id"); continue; }      // 太舊的（手機關機很久）不補跳
                if (e.isNull("text") && e.optInt("age_s") < 30) break;                 // AI 還在寫，下次再問
                showAlert(e);
                seen = e.getString("id");
            }
            sp.edit().putString("alert_seen", seen).apply();
        } catch (Exception e) {
            Log.i(TAG, "警報通知：" + e.getClass().getSimpleName());
        }
    }

    private void showAlert(JSONObject e) {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (Build.VERSION.SDK_INT >= 26)
            nm.createNotificationChannel(new NotificationChannel("alerts", "機車警報", NotificationManager.IMPORTANCE_HIGH));
        String type = e.optString("type");
        String what = "vibration".equals(type) ? "車身被搖晃" : "tipover".equals(type) ? "車子傾倒" : "moved".equals(type) ? "車子被移走" : "test".equals(type) ? "測試警報" : "有狀況";
        String risk = e.isNull("risk") ? "" : "（風險" + e.optString("risk") + "）";
        String text = e.isNull("text") ? "請打開 App 查看。" : e.optString("text");
        PendingIntent open = PendingIntent.getActivity(this, 2, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder b = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(this, "alerts") : new Notification.Builder(this);
        Notification n = b.setSmallIcon(android.R.drawable.stat_sys_warning)
                .setContentTitle("ScootGuard：" + what + risk)
                .setContentText(text).setStyle(new Notification.BigTextStyle().bigText(text))
                .setContentIntent(open).setAutoCancel(true).setCategory(Notification.CATEGORY_ALARM).build();
        nm.notify(e.optString("id").hashCode(), n);
    }

    private String base() { return getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE).getString("url", null); }

    private void startForegroundNotice() {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (Build.VERSION.SDK_INT >= 26)
            nm.createNotificationChannel(new NotificationChannel("relay", "被動轉送", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder b = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(this, "relay") : new Notification.Builder(this);
        Notification n = b.setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
                .setContentTitle("ScootGuard 幫忙轉送中")
                .setContentText("附近有 ScootGuard 機車沒網路時，會自動幫它把訊息送出去")
                .setContentIntent(open).setOngoing(true).build();
        if (Build.VERSION.SDK_INT >= 29) {
            int type = ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE;
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED)
                type |= ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION;
            startForeground(1, n, type);
        } else startForeground(1, n);
    }

    private final LocationListener locListener = loc -> lastLoc = loc;

    private void startLocation() {
        if (lm != null || checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) return;
        lm = getSystemService(LocationManager.class);
        for (String p : new String[]{LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER}) {
            try {
                if (!lm.isProviderEnabled(p)) continue;
                Location l = lm.getLastKnownLocation(p);
                if (l != null && (lastLoc == null || l.getTime() > lastLoc.getTime())) lastLoc = l;
                lm.requestLocationUpdates(p, 30000, 0, locListener, Looper.getMainLooper());
            } catch (Exception e) { Log.w(TAG, "位置：" + e); }
        }
    }

    private void startScan() {
        if (scanner != null) return;
        BluetoothAdapter a = getSystemService(BluetoothManager.class).getAdapter();
        if (a == null || !a.isEnabled()) { setStatus("被動轉送：藍牙沒開"); main.postDelayed(this::startScan, 10000); return; }
        scanner = a.getBluetoothLeScanner();
        // 只要 ScootGuard 的廣播：廠商資料 0xFFFF、第一個 byte 是 2。有篩選條件，螢幕關掉時 Android 也會繼續掃
        ScanFilter f = new ScanFilter.Builder().setManufacturerData(COMPANY, new byte[]{2}, new byte[]{(byte) 0xFF}).build();
        ScanSettings s = new ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_BALANCED).build();
        scanner.startScan(Collections.singletonList(f), s, scanCb);
        setStatus("被動轉送：在聽附近的 ScootGuard");
    }

    private final ScanCallback scanCb = new ScanCallback() {
        @Override
        public void onScanResult(int type, ScanResult r) {
            ScanRecord rec = r.getScanRecord();
            byte[] d = rec == null ? null : rec.getManufacturerSpecificData(COMPANY);
            if (d == null || d.length != BEACON_LEN || d[0] != 2) return;
            long now = System.currentTimeMillis();
            lastRssi = r.getRssi(); lastRssiAt = now;
            // 同一則廣播 30 秒內只送一次；車子狀態變了（內容不同）就馬上送
            if (Arrays.equals(d, lastBeacon) && now - lastBeaconPost < 30000) return;
            lastBeacon = d; lastBeaconPost = now; seen++;
            BluetoothDevice dev = r.getDevice();
            net.execute(() -> postBeacon(d, dev));
        }
        @Override
        public void onScanFailed(int code) { setStatus("被動轉送：藍牙掃描失敗（" + code + "），10 秒後重試"); scanner = null; main.postDelayed(RelayService.this::startScan, 10000); }
    };

    private void postBeacon(byte[] d, BluetoothDevice dev) {
        String base = base();
        if (base == null) { setStatus("被動轉送：還沒設定平台網址（掃電腦上的 App QR code）"); return; }
        try {
            JSONObject j = new JSONObject().put("p", Base64.encodeToString(d, Base64.NO_WRAP)).put("rssi", lastRssi);
            Location l = lastLoc;
            if (l != null && System.currentTimeMillis() - l.getTime() < 10 * 60000) {
                j.put("lat", l.getLatitude()).put("lon", l.getLongitude()).put("acc", l.getAccuracy());
            }
            JSONObject res = post(base + "/api/beacon", j);
            // fresh = 平台驗證通過，而且是這次開機第一次收到的廣播；錄下來重播的不會是 fresh
            if (res != null && res.optBoolean("fresh")) { lastDevice = dev; lastVerifiedAt = System.currentTimeMillis(); }
            boolean connect = res != null && res.optBoolean("connect");
            setStatus("被動轉送：看到車子 " + seen + " 次" + (connect ? "，車子需要幫忙，連線中⋯" : ""));
            if (connect) main.post(() -> startSession(dev));
        } catch (Exception e) {
            setStatus("被動轉送：連不到平台（" + e.getClass().getSimpleName() + "）");
        }
    }

    // ── 連上車子轉送 ──
    private void startSession(BluetoothDevice dev) {
        long now = System.currentTimeMillis();
        if (busy || now < cooldownUntil) return;
        busy = true; rounds = 0; more = true; phase = 0;
        gatt = Build.VERSION.SDK_INT >= 23 ? dev.connectGatt(this, false, gattCb, BluetoothDevice.TRANSPORT_LE) : dev.connectGatt(this, false, gattCb);
        main.postDelayed(timeout, 60000);
    }

    private final Runnable timeout = () -> end("超過 60 秒");

    private void end(String why) {
        main.removeCallbacks(timeout);
        if (!busy) return;
        busy = false;
        cooldownUntil = System.currentTimeMillis() + 15000;
        if (gatt != null) { try { gatt.disconnect(); gatt.close(); } catch (Exception ignored) {} gatt = null; }
        Log.i(TAG, "轉送結束：" + why);
        setStatus("被動轉送：看到車子 " + seen + " 次，幫忙轉送 " + relays + " 次" + (lastRelayAt > 0 ? "（最後 " + new SimpleDateFormat("HH:mm", Locale.TAIWAN).format(new Date(lastRelayAt)) + "）" : ""));
    }

    private void write(BluetoothGattCharacteristic ch, byte[] v) {
        if (Build.VERSION.SDK_INT >= 33) gatt.writeCharacteristic(ch, v, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT);
        else { ch.setValue(v); ch.setWriteType(BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT); gatt.writeCharacteristic(ch); }
    }

    private void readUp() {
        if (!busy || gatt == null) return;
        if (++rounds > MAX_ROUNDS) { end("轉了 " + MAX_ROUNDS + " 輪"); return; }
        gatt.readCharacteristic(up);
    }

    private void gotUp(byte[] v) {
        if (v == null || v.length < 30) { main.postDelayed(this::readUp, 1000); return; }   // 車子還沒準備好封包
        net.execute(() -> {
            try {
                JSONObject res = post(base() + "/api/relay", new JSONObject().put("p", Base64.encodeToString(v, Base64.NO_WRAP)));
                if (res == null || !res.has("p")) { main.post(() -> end("平台不收這個封包")); return; }
                byte[] reply = Base64.decode(res.getString("p"), Base64.NO_WRAP);
                boolean m = res.optBoolean("more");
                relays++; lastRelayAt = System.currentTimeMillis();
                main.post(() -> { if (!busy || gatt == null) return; more = m; phase = 2; write(down, reply); });
            } catch (Exception e) {
                main.post(() -> end("連不到平台"));
            }
        });
    }

    private final BluetoothGattCallback gattCb = new BluetoothGattCallback() {
        @Override
        public void onConnectionStateChange(BluetoothGatt g, int status, int state) {
            main.post(() -> {
                if (state == BluetoothProfile.STATE_CONNECTED) g.discoverServices();
                else end("斷線（" + status + "）");
            });
        }
        @Override
        public void onServicesDiscovered(BluetoothGatt g, int status) {
            main.post(() -> {
                BluetoothGattService s = g.getService(SVC);
                if (s == null) { end("車子沒有轉送服務"); return; }
                up = s.getCharacteristic(UP); down = s.getCharacteristic(DOWN);
                phase = 1;
                write(down, new byte[]{'h'});   // 先打招呼：車子就知道是來幫忙的，不會要求配對
            });
        }
        @Override
        public void onCharacteristicWrite(BluetoothGatt g, BluetoothGattCharacteristic ch, int status) {
            main.post(() -> {
                if (status != BluetoothGatt.GATT_SUCCESS) { end("寫入失敗（" + status + "）"); return; }
                if (phase == 1) { if (!g.requestMtu(256)) readUp(); }
                else if (phase == 2) { if (more) main.postDelayed(RelayService.this::readUp, 1200); else end("平台說不用了"); }
            });
        }
        @Override
        public void onMtuChanged(BluetoothGatt g, int mtu, int status) { main.post(RelayService.this::readUp); }
        @Override
        public void onCharacteristicRead(BluetoothGatt g, BluetoothGattCharacteristic ch, byte[] value, int status) {
            main.post(() -> { if (status == BluetoothGatt.GATT_SUCCESS) gotUp(value); else end("讀取失敗（" + status + "）"); });
        }
        @Override
        @SuppressWarnings("deprecation")
        public void onCharacteristicRead(BluetoothGatt g, BluetoothGattCharacteristic ch, int status) {
            if (Build.VERSION.SDK_INT >= 33) return;   // 新版 Android 走上面那個
            byte[] v = ch.getValue();
            main.post(() -> { if (status == BluetoothGatt.GATT_SUCCESS) gotUp(v); else end("讀取失敗（" + status + "）"); });
        }
    };

    private static JSONObject post(String url, JSONObject body) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(10000); c.setReadTimeout(20000);
        c.setRequestMethod("POST");
        c.setRequestProperty("Content-Type", "application/json");
        c.setDoOutput(true);
        try (OutputStream o = c.getOutputStream()) { o.write(body.toString().getBytes(StandardCharsets.UTF_8)); }
        int code = c.getResponseCode();
        InputStream in = code < 400 ? c.getInputStream() : c.getErrorStream();
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        if (in != null) { byte[] b = new byte[4096]; int n; while ((n = in.read(b)) > 0) buf.write(b, 0, n); in.close(); }
        c.disconnect();
        return code == 200 ? new JSONObject(buf.toString("UTF-8")) : null;
    }

    private void setStatus(String s) { statusLine = s; Log.i(TAG, s); }

    @Override
    public void onDestroy() {
        try { if (scanner != null) scanner.stopScan(scanCb); } catch (Exception ignored) {}
        if (lm != null) lm.removeUpdates(locListener);
        end("服務停止");
        net.shutdownNow();
        alertPoll.shutdownNow();
        super.onDestroy();
    }
}
