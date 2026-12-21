// 音樂盒：即時算出聲音，只存音符。不依賴 Arduino，可以在電腦上測試（tests/song_test.cpp）
// 旋律是 Jingle Bells 副歌（James Pierpont，1857，公有領域）
// 一次只發一個音，音和音之間留空白：小喇叭放和弦或餘音會糊在一起
#pragma once
#include <math.h>
#include <stdint.h>

struct SongNote { uint8_t midi, halves; };        // halves：幾個半拍
const SongNote SONG[] = {
  {76,2},{76,2},{76,4},  {76,2},{76,2},{76,4},  {76,2},{79,2},{72,3},{74,1},  {76,8},
  {77,2},{77,2},{77,3},{77,1},  {77,2},{76,2},{76,2},{76,1},{76,1},  {79,2},{79,2},{77,2},{74,2},  {72,8},
};

struct MusicBox {
  static constexpr float HALF_S = 0.25f, GAP_S = 0.07f;   // 一拍 0.5 秒；每個音最後留 0.07 秒安靜
  static const int N = sizeof(SONG) / sizeof(SONG[0]);
  int rate, note = -1, pos = 0;
  uint32_t t = 0, start = 0, end = 0;
  float ph = 0, step = 0;
  explicit MusicBox(int r) : rate(r) {}
  uint32_t at(int halves) const { return (uint32_t)(halves * HALF_S * rate); }
  bool done() const { return note >= N; }
  int16_t next() {
    if (t >= end) {
      if (++note >= N) return 0;
      start = at(pos); pos += SONG[note].halves; end = at(pos);
      ph = 0; step = 440.0f * powf(2, (SONG[note].midi - 69) / 12.0f) / rate;
    }
    const float s = (t - start) / (float)rate, left = (end - t) / (float)rate - GAP_S;
    t++;
    ph += step; if (ph >= 1) ph -= 1;
    if (left <= 0) return 0;
    const float env = fminf(1, s / 0.008f) * fminf(1, left / 0.03f) * (0.45f + 0.55f * expf(-s * 4));
    const float w = 2 * (float)M_PI * ph;
    return (int16_t)(32767 * 0.7f * env * (sinf(w) + 0.2f * sinf(2 * w)));
  }
};
