"""把 AI 寫的語音（styles.tsv）做成 ScootGuard_Node/voice_styles.h，用 8 位元 μ-law 省一半空間。

用法：先用 neural_tts.py 產生 WAV（台詞檔填 styles.tsv），再執行
      platform/.venv/bin/python voice_src/build_styles.py <WAV 資料夾>
"""
import sys
import wave
from pathlib import Path

import numpy as np

import build_voice as bv

bv.RATE = 22050      # 和 voice_clips.h 一樣
OUT = bv.OUT.parent / "voice_styles.h"


def ulaw(x: np.ndarray) -> np.ndarray:
    """-1..1 → 0..255；節點用同一個公式還原。"""
    return np.round((np.sign(x) * np.log1p(255 * np.abs(x)) / np.log(256) + 1) * 127.5).astype(np.uint8)


def main() -> None:
    src = Path(sys.argv[1])
    (bv.HERE / "styles").mkdir(exist_ok=True)
    out = ["// 自動產生（voice_src/build_styles.py），請不要手動修改：AI 寫的台詞，8 位元 μ-law", "#pragma once", "#include <stdint.h>", ""]
    for line in (bv.HERE / "styles.tsv").read_text(encoding="utf-8").splitlines():
        name, text = line.split("\t")
        x = bv.polish_soft(bv.read(src / f"{name}.wav"))
        on = np.flatnonzero(np.abs(x) > 0.01)
        x = x[max(on[0] - 200, 0): on[-1] + 1500]
        x = np.clip(np.concatenate([np.zeros(int(bv.RATE * 0.08)), x, np.zeros(int(bv.RATE * 0.05))]), -1, 1)
        u = ulaw(x)
        back = np.sign(u / 127.5 - 1) * (256 ** np.abs(u / 127.5 - 1) - 1) / 255
        snr = 10 * np.log10(np.mean(x ** 2) / np.mean((x - back) ** 2))
        with wave.open(str(bv.HERE / "styles" / f"{name}.wav"), "wb") as w:     # 存還原後的聲音：在電腦上聽到的就是節點播的
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(bv.RATE); w.writeframes((back * 32767).astype("<i2").tobytes())
        body = ",\n  ".join(",".join(map(str, u[i:i + 32])) for i in range(0, len(u), 32))
        out.append(f"const uint8_t VOICE_{name.upper()}[{len(u)}] = {{\n  {body}}};\n")
        print(f"{name:5s} {len(u) / bv.RATE:.2f} 秒　{len(u) // 1024} KB　訊噪比 {snr:.0f} dB　{text}")
    OUT.write_text("\n".join(out), encoding="utf-8")


if __name__ == "__main__":
    main()
