"""產生節點的語音檔：macOS 台灣中文語音 → 為小喇叭調整 → ScootGuard_Node/voice_clips.h

小喇叭（約 3 cm）發不出低音，低音只會讓振膜亂抖、把字蓋掉。做法：
  1. 切掉 380 Hz 以下  2. 提高 2–4.5 kHz（子音，聽得懂字的關鍵）
  3. 壓縮大小聲差距    4. 音量拉到固定的平均值，再限制峰值避免破音
用法：platform/.venv/bin/python voice_src/build_voice.py                         （美佳，目前韌體用的）
      platform/.venv/bin/python voice_src/build_voice.py --from <資料夾>         （用資料夾裡的 armed.wav、find.wav…）
--from 可以放 neural_tts.py 產生的檔案、voice_src/candidates/ 的候選，或自己的錄音（16-bit WAV，取樣率不限）。
"""
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
OUT = HERE.parent / "ScootGuard_Node" / "voice_clips.h"
# 16 kHz 是這塊板子實際聽過會響的取樣率
RATE, VOICE, WPM = 16000, "Meijia", 165
TARGET_RMS, PEAK = 0.25, 0.89     # 有聲音的部分的平均值、峰值上限


def eq(x: np.ndarray) -> np.ndarray:
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    hp = 1 / np.sqrt(1 + (380 / np.maximum(f, 1)) ** 8)                       # 24 dB/oct 高通
    presence = 10 ** (6 / 20 * np.exp(-(np.log2(np.maximum(f, 1) / 3000) / 0.75) ** 2))  # 3 kHz +6 dB
    return np.fft.irfft(np.fft.rfft(x) * hp * presence, len(x))


def envelope(x: np.ndarray, ms: float) -> np.ndarray:
    n = int(RATE * ms / 1000)
    return np.sqrt(np.convolve(x * x, np.hanning(n) / np.hanning(n).sum(), "same") + 1e-9)


def polish_soft(x: np.ndarray) -> np.ndarray:
    """給自然的聲音用：只切低音、輕微壓縮，不做限幅，避免產生沙啞的電子聲。"""
    f = np.maximum(np.fft.rfftfreq(len(x), 1 / RATE), 1)
    gain = 10 ** (4 / 20 * np.exp(-(np.log2(f / 3000) / 0.75) ** 2)) / np.sqrt(1 + (350 / f) ** 8)
    x = np.fft.irfft(np.fft.rfft(x) * gain, len(x))
    x /= np.abs(x).max()
    e = envelope(x, 25)
    x = x * np.minimum((0.12 / e) ** 0.35, 3) * (e > 0.004)
    return 0.8 * x / np.abs(x).max()


def polish(x: np.ndarray) -> np.ndarray:
    x = eq(x)
    x /= np.abs(x).max()
    e = envelope(x, 25)
    x = x * np.minimum((0.12 / e) ** 0.6, 4) * (e > 0.004)                    # 約 2.5:1 壓縮，靜音不放大
    voiced = envelope(x, 25) > 0.03
    x *= TARGET_RMS / np.sqrt(np.mean(x[voiced] ** 2))
    return PEAK * np.tanh(x / PEAK)                                           # 柔和限幅


def read(p: Path) -> np.ndarray:
    with wave.open(str(p)) as w:
        if w.getsampwidth() != 2:
            sys.exit(f"{p.name} 要是 16-bit WAV")
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels()).mean(axis=1) / 32768
        sr = w.getframerate()
    if sr == RATE:
        return x
    n = round(len(x) * RATE / sr)                                             # 用 FFT 換取樣率，不會有假高頻
    X = np.fft.rfft(x)
    Y = np.zeros(n // 2 + 1, complex)
    k = min(len(X), len(Y))
    Y[:k] = X[:k]
    return np.fft.irfft(Y, n) * n / len(x)


def main() -> None:
    global RATE
    src = Path(sys.argv[sys.argv.index("--from") + 1]) if "--from" in sys.argv else None
    if src:
        RATE = 22050                                                          # 保留較多子音；這塊板子實際播過
    lines = [l.split("\t") for l in (HERE / "lines.tsv").read_text(encoding="utf-8").splitlines() if l.strip()]
    out = [f"// 自動產生（voice_src/build_voice.py），請不要手動修改：{src.name if src else "macOS " + VOICE}",
           "#pragma once", "#include <stdint.h>", f"const uint32_t VOICE_RATE = {RATE};", ""]
    for name, text in lines:
        p = HERE / f"{name}.wav"
        if src:
            x = polish_soft(read(src / f"{name}.wav"))
        else:
            subprocess.run(["say", "-v", VOICE, "-r", str(WPM), "-o", str(p), f"--data-format=LEI16@{RATE}", text], check=True)
            x = polish(read(p))
        on = np.flatnonzero(np.abs(x) > 0.01)
        x = x[max(on[0] - 200, 0): on[-1] + 1500]
        x = np.concatenate([np.zeros(int(RATE * 0.08)), x, np.zeros(int(RATE * 0.05))])  # 擴大機剛醒來會吃掉第一個字
        pcm = np.clip(x * 32767, -32768, 32767).astype("<i2")
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm.tobytes())
        body = ",\n  ".join(",".join(map(str, pcm[i:i + 24])) for i in range(0, len(pcm), 24))
        out.append(f"const int16_t VOICE_{name.upper()}[{len(pcm)}] = {{\n  {body}}};\n")
        print(f"{name:7s} {len(pcm) / RATE:.2f} 秒　平均 {np.sqrt(np.mean(x ** 2)):.3f}　峰值 {np.abs(x).max():.2f}　{text}")
    OUT.write_text("\n".join(out), encoding="utf-8")


if __name__ == "__main__":
    main()
