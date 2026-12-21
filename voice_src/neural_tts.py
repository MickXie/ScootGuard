"""用離線神經語音產生 lines.tsv 的每一句，存成 <輸出資料夾>/<名稱>.wav（還沒為小喇叭調整）。

安裝：python3 -m venv /tmp/tts && /tmp/tts/bin/pip install sherpa-onnx numpy
模型（下載後解壓縮）：https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models
  kokoro-int8-multi-lang-v1_1.tar.bz2（147 MB，Apache 2.0）或 vits-melo-tts-zh_en.tar.bz2（167 MB，MIT）
用法：/tmp/tts/bin/python voice_src/neural_tts.py <模型資料夾> <輸出資料夾> [聲音編號] [速度，小於 1 較慢] [台詞檔，預設 lines.tsv]
接著：platform/.venv/bin/python voice_src/build_voice.py --from <輸出資料夾>
"""
import sys
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx as so

HERE = Path(__file__).parent


def load(d: Path) -> so.OfflineTts:
    s = lambda n: str(d / n)
    lex = ",".join(str(p) for p in sorted(d.glob("lexicon*.txt")) if "gb" not in p.name)
    fsts = ",".join(str(d / n) for n in ("phone-zh.fst", "date-zh.fst", "number-zh.fst", "phone.fst", "date.fst", "number.fst")
                    if (d / n).exists())
    if (d / "voices.bin").exists():
        onnx = next(d.glob("model*.onnx"))
        m = so.OfflineTtsModelConfig(num_threads=4, kokoro=so.OfflineTtsKokoroModelConfig(
            model=str(onnx), voices=s("voices.bin"), tokens=s("tokens.txt"), lexicon=lex))
    else:
        m = so.OfflineTtsModelConfig(num_threads=4, vits=so.OfflineTtsVitsModelConfig(
            model=s("model.onnx"), tokens=s("tokens.txt"), lexicon=lex))
    c = so.OfflineTtsConfig(model=m, rule_fsts=fsts)
    if not c.validate():
        sys.exit("模型資料夾的檔案不完整")
    return so.OfflineTts(c)


def main() -> None:
    model, out = Path(sys.argv[1]), Path(sys.argv[2])
    sid = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    speed = float(sys.argv[4]) if len(sys.argv) > 4 else 0.85
    out.mkdir(parents=True, exist_ok=True)
    tts = load(model)
    src = HERE / (sys.argv[5] if len(sys.argv) > 5 else "lines.tsv")
    for line in src.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        name, text = line.split("\t")
        a = tts.generate(text, sid=sid, speed=speed)
        x = np.asarray(a.samples)
        with wave.open(str(out / f"{name}.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(a.sample_rate)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        print(f"{name:7s} {len(x) / a.sample_rate:.2f} 秒  {a.sample_rate} Hz  {text}", flush=True)


if __name__ == "__main__":
    main()
