// 音樂盒測試：c++ -std=c++17 tests/song_test.cpp -o /tmp/s && /tmp/s [輸出.wav]
#include "../ScootGuard_Node/song.h"
#include <cstdio>
#include <vector>
int fails = 0;
void check(const char *n, bool ok) { printf("%s %s\n", ok ? "✓" : "✗ 失敗：", n); fails += !ok; }
int main(int argc, char **argv) {
  const int R = 22050; MusicBox m(R); std::vector<int16_t> x;
  while (!m.done() && x.size() < R * 30u) x.push_back(m.next());
  int halves = 0; for (auto &n : SONG) halves += n.halves;
  check("共 32 拍，16 秒", halves == 64 && fabs(x.size() / (float)R - 16) < 0.01);
  int peak = 0; for (int s : x) peak = std::max(peak, abs(s));
  check("音量夠大、沒有破音", peak > 12000 && peak < 32000);
  int bad = 0, pos = 0;                            // 每個音：在自己的拍點上，該音高的能量要比旁邊半音大
  auto power = [&](int a, float hz) { double c = 0, s = 0; for (int i = 0; i < 4000; i++) { double w = 2 * M_PI * hz * i / R; c += x[a + i] * cos(w); s += x[a + i] * sin(w); } return c * c + s * s; };
  for (auto &n : SONG) {
    int a = m.at(pos); float hz = 440 * powf(2, (n.midi - 69) / 12.0f);
    if (power(a, hz) < 2 * power(a, hz * 1.0595f) || power(a, hz) < 2 * power(a, hz / 1.0595f)) bad++;
    pos += n.halves;
  }
  check("25 個音的音高和拍點都對", bad == 0 && MusicBox::N == 25);
  int loud = 0; pos = 0;                           // 每個音結束前都要安靜，才不會擠在一起
  for (auto &n : SONG) { pos += n.halves; for (int i = m.at(pos) - R / 20; i < (int)m.at(pos) - 1; i++) loud = std::max(loud, abs(x[i])); }
  check("音和音之間有空白", loud == 0);
  if (argc > 1) { FILE *f = fopen(argv[1], "wb"); uint32_t d = x.size() * 2, h[11] = {0x46464952, 36 + d, 0x45564157, 0x20746d66, 16, 0x00010001, (uint32_t)R, (uint32_t)R * 2, 0x00100002, 0x61746164, d}; fwrite(h, 4, 11, f); fwrite(x.data(), 2, x.size(), f); fclose(f); }
  printf(fails ? "失敗 %d 項\n" : "全部通過\n", fails); return fails;
}
