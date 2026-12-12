"""설정과 비밀 값 읽기. 키는 환경 변수(깃허브 Secrets 또는 .env)에서만 읽는다."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DOCS = ROOT / "docs"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def load_dotenv():
    """내 컴퓨터에서 돌릴 때만 쓰는 .env 읽기. 깃허브에서는 Secrets가 환경 변수로 들어온다."""
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def env(name, required=False):
    v = os.environ.get(name, "").strip()
    if required and not v:
        raise SystemExit(f"[설정 오류] {name} 값이 비어 있어요. 깃허브 Secrets 또는 .env를 확인해 주세요.")
    return v
