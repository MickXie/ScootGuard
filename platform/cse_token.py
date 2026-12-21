"""產生節點和平台共用的權杖（只在這台電腦，不會上傳到 GitHub）。start.sh 和 flash.sh 會自動執行。

- platform/.cse_token：權杖本身，警報服務用
- platform/.cse_token_hash：給 ACME CSE 比對用的雜湊
- ScootGuard_Node/cse_token.h：給節點韌體用；換電腦或刪掉權杖後，要重新執行 flash.sh
"""
import hashlib
import hmac
import os
import secrets
from pathlib import Path

HERE = Path(__file__).parent
SALT = "acme"                # ACME CSE 的預設值；權杖本身是 192 位元亂數，所以不靠它保密


def write(path: Path, text: str) -> None:
    if path.exists() and path.read_text() == text:
        return
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


if __name__ == "__main__":
    f = HERE / ".cse_token"
    if not f.exists() or not f.read_text().strip():
        write(f, secrets.token_hex(24))
        print("已產生新的平台權杖：節點要重新執行 ./flash.sh 才連得上")
    token = f.read_text().strip()
    write(HERE / ".cse_token_hash", hmac.new(SALT.encode(), token.encode(), hashlib.sha256).hexdigest() + "\n")
    write(HERE.parent / "ScootGuard_Node" / "cse_token.h", f'#pragma once\n#define CSE_TOKEN "{token}"\n')
