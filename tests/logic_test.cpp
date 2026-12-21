// 在電腦上測試判斷邏輯：c++ -std=c++17 tests/logic_test.cpp -o /tmp/t && /tmp/t
#include "../ScootGuard_Node/logic.h"
#include <cstdio>
#include <functional>
int fails = 0;
void check(const char *name, bool ok) { printf("%s %s\n", ok ? "✓" : "✗", name); fails += !ok; }

// 100 Hz 跑一段，回傳各種結果的次數
struct R { int light = 0, lng = 0, rep = 0; uint32_t at = 0; };
R run(float secs, std::function<float(float)> f, float thr = SENS_G[1]) {
  ShakeDetector d; d.threshold = thr; R r;
  for (uint32_t ms = 1000; ms < 1000 + secs * 1000; ms += 10) {
    Shake s = d.update(ms, fabsf(f((ms - 1000) / 1000.0f)));
    if (s == SHAKE_LIGHT) r.light++;
    if (s == SHAKE_LONG || s == SHAKE_REPEAT) { (s == SHAKE_LONG ? r.lng : r.rep)++; if (!r.at) r.at = ms - 1000; }
  }
  return r;
}
float rock(float t, float g, float hz = 1) { return g * sinf(2 * M_PI * hz * t); }

int main() {
  R r = run(60, [](float t) { return rock(t, 0.08f, 0.7f); });
  check("風吹 0.08g 一分鐘：不叫、不記", !r.light && !r.lng && !r.rep);
  r = run(60, [](float t) { return fmodf(t, 5) < 0.15f ? 0.9f : 0.02f; });
  check("每 5 秒撞一下（很大但很短）：不叫", !r.lng && !r.rep);
  r = run(10, [](float t) { return t < 1.2f ? rock(t, 0.4f) : 0.02f; });
  check("搖一下 1.2 秒就停：只記錄", r.light == 1 && !r.lng && !r.rep);
  r = run(6, [](float t) { return rock(t, 0.45f); });
  check("持續用力搖：約 3 秒發警報", r.lng >= 1 && r.at >= 3000 && r.at < 3700);
  r = run(25, [](float t) { return fmodf(t, 8) < 1.2f ? rock(t, 0.45f) : 0.02f; });
  check("30 秒內搖 3 次：發警報", r.rep == 1 && !r.lng);
  r = run(80, [](float t) { return fmodf(t, 25) < 1.2f ? rock(t, 0.45f) : 0.02f; });
  check("每 25 秒才搖一次：不發警報", !r.rep && !r.lng);
  check("0.3g：低靈敏不叫、中會叫", !run(6, [](float t) { return rock(t, 0.3f); }, SENS_G[0]).lng && run(6, [](float t) { return rock(t, 0.3f); }).lng);

  AutoLock a; uint32_t now = 0; int arm = 0, dis = 0;
  auto go = [&](float s, bool c, float rssi, bool still = true) { arm = dis = 0; for (int i = 0; i < s * 5; i++) { now += 200; LockAction x = a.update(now, c, rssi, still); arm += x == LOCK_ARM; dis += x == LOCK_DISARM; } };
  a.reset(now); go(30, false, 0); check("剛開機 30 秒：先等手機，不動作", !arm && !dis);
  go(5, true, -55); check("手機靠近：解鎖一次", dis == 1 && !arm);
  go(60, true, -68); check("在中間距離徘徊：不動作", !arm && !dis);
  go(12, true, -78); check("走遠但沒斷線（實測 -78）：上鎖", arm == 1);
  go(5, true, -55); check("再靠近：解鎖", dis == 1);
  go(6, false, 0); go(3, true, -60); check("短暫斷線 6 秒：不上鎖", !arm && !dis);
  go(9, false, 0); check("斷線 9 秒：還不上鎖", !arm);
  go(3, false, 0); check("斷線超過 10 秒：上鎖一次", arm == 1);
  go(60, false, 0); check("之後一直不在：不重複上鎖", !arm && !dis);
  go(5, true, -60); check("走回來：解鎖", dis == 1);
  go(60, true, -60); check("一直在車旁：不會解開手動上的鎖", !arm && !dis);
  go(60, false, 0, false); check("騎車中手機斷線：不上鎖", !arm);
  go(3, false, 0, true); check("停下來後才上鎖", arm == 1);
  a.reset(now); go(60, false, 0); check("重開機後手機不在：上鎖", arm == 1);

  MoveGuard m; int hit = 0; auto mv = [&](float s, double la, double lo, int sats = 7) { hit = 0; for (int i = 0; i < s; i++) { now += 1000; hit += m.update(now, true, sats, la, lo); } };
  check("距離：緯度差 0.001 度約 111 公尺", fabs(distanceM(25.15, 121.77, 25.151, 121.77) - 111) < 1);
  mv(5, 25.15, 121.77); mv(60, 25.1503, 121.7703); check("GPS 飄 45 公尺：不警報", !hit);
  mv(5, 25.152, 121.77); mv(5, 25.15, 121.77); check("短暫跳點 5 秒：不警報", !hit);
  mv(60, 25.152, 121.77, 4); check("衛星不足 5 顆：不採用", !hit);
  mv(60, 25.152, 121.77); check("移走 220 公尺：警報一次", hit == 1);

  TrackLog k; now = 1000000; int added = 0;
  auto ride = [&](int secs, double step, bool good = true) { static double la = 25.15; added = 0; for (int i = 0; i < secs; i++) { now += 1000; la += step; added += k.add(now, good, la, 121.77); } };
  ride(60, 0.0001); check("軌跡：還沒被移走時不記", !added && !k.n);
  k.start(now, 25.15, 121.77); ride(60, 0.0001); check("軌跡：移動中約每 5 秒一點", added >= 11 && added <= 12 && k.n == added + 1);
  ride(60, 0); check("軌跡：停著不動不記", !added);
  ride(30, 0.0001, false); check("軌跡：沒定位不記", !added);
  ride(1200, 0.0001); bool inOrder = true; for (int i = 1; i < k.n; i++) inOrder &= k.p[i].t > k.p[i - 1].t;
  check("軌跡：斷線 20 分鐘，不超量、保留起點、順序正確", k.n <= TrackLog::MAX && k.p[0].lat == 25.15 && inOrder && k.p[k.n - 1].t == k.last.t);
  k.stop(); int left = k.n; ride(60, 0.0001); check("軌跡：解鎖後停止，但保留未送出的點", !added && k.n == left);
  check("電量：4.2V 是 100%、3.3V 以下是 0%", battPercent(4200) == 100 && battPercent(3200) == 0 && battPercent(4300) == 100);
  check("電量：3.7V 約一半、低於 20% 在 3.6V 附近", battPercent(3700) == 40 && battPercent(3600) == 18 && battPercent(3650) > 18 && battPercent(3650) < 40);
  printf(fails ? "失敗 %d 項\n" : "全部通過\n", fails); return fails;
}
