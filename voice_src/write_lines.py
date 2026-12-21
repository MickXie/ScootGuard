"""請 AI 寫嚇阻台詞的候選，存成 voice_src/ai_lines.json。

AI 寫的句子不會直接上喇叭：人看過後，把選中的放進 styles.tsv，再執行 neural_tts.py 和 build_styles.py。
用法：platform/.venv/bin/python voice_src/write_lines.py      （要先在網頁「系統」頁填 DeepSeek 金鑰）
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "platform"))
import alert_service as svc  # noqa: E402

SYSTEM = (
    "你是機車防盜喇叭的台詞作者，用台灣口語的繁體中文。只輸出 JSON 物件，不要其他文字。每句 12 到 20 個字，目的是讓搖車的人停手。"
    "不能有髒話、歧視、威脅傷人。這台車沒有攝影機，也不會報警，不能說有錄影、拍照、報警、警察，也不能說車主正在趕來。"
    "可以說的事實：車子有防盜系統、會記錄、會通知車主。只用中文字和標點，不要英文和數字，用逗號、句號或驚嘆號斷成短句。"
)
PROMPT = (
    "寫兩種風格，各三個等級，每個等級 4 句不同說法。serious：正經。funny：好笑，讓人愣一下就停手。"
    "level1 是第一次被搖，禮貌提醒；level2 是兩分鐘內再犯，語氣加重；level3 是持續騷擾，最強烈。"
    '格式：{"serious":{"level1":[],"level2":[],"level3":[]},"funny":{"level1":[],"level2":[],"level3":[]}}'
)
FALSE_CLAIMS = ("錄影", "拍照", "拍下", "攝影", "鏡頭", "報警", "警察", "趕來", "趕過來", "路上")   # 我們做不到的事


def main() -> None:
    out = svc.ask_llm(SYSTEM, PROMPT)
    if not out:
        sys.exit("AI 沒有回應，請到網頁「系統」頁檢查金鑰")
    try:
        data = json.loads(out[out.index("{"): out.rindex("}") + 1])
    except ValueError:
        sys.exit("AI 回的格式不對，再執行一次")
    for style, levels in data.items():
        for level, lines in levels.items():
            keep = [l for l in lines if not any(w in l for w in FALSE_CLAIMS)]
            levels[level] = keep
            print(style, level, *(f"\n  {l}" for l in keep), f"\n  （擋掉 {len(lines) - len(keep)} 句不實的）" if len(keep) < len(lines) else "")
    (HERE / "ai_lines.json").write_text(json.dumps({"ai": svc.ai_name(), "lines": data}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
