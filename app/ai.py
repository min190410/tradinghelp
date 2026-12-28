"""PRD 6장: 신호 묶음을 AI에 넘기고, 답을 검사한다. 키가 없거나 실패하면 None을 돌려 규칙 문장으로 대체된다."""
import json
import re

import requests

VERDICTS = {"상방 우위", "약한 상방", "중립", "약한 하방", "하방 우위", "판정 보류"}
CONF = {"높음": 3, "보통": 2, "낮음": 1}
REQUIRED = ("headline", "verdict", "confidence", "confidence_reason", "key_levels", "invalidation", "sections")


def call(provider, key, model, system, packet, max_tokens):
    user = "오늘의 입력 묶음입니다. 지시문의 7단계대로 추론하고 JSON 하나로만 답하세요.\n\n" + json.dumps(packet, ensure_ascii=False)
    if provider == "claude":
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=180,
                          headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                          json={"model": model, "max_tokens": max_tokens, "system": system,
                                "messages": [{"role": "user", "content": user}]})
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
    elif provider == "openai":
        r = requests.post("https://api.openai.com/v1/chat/completions", timeout=180,
                          headers={"authorization": "Bearer " + key, "content-type": "application/json"},
                          json={"model": model, "max_completion_tokens": max_tokens,
                                "response_format": {"type": "json_object"},
                                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"]
    else:
        raise ValueError("AI_PROVIDER는 claude 또는 openai")
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0) if m else text)


def _numbers(obj, acc):
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        acc.add(abs(float(obj)))
    elif isinstance(obj, str):
        for m in re.findall(r"\d[\d,]*\.?\d*", obj):
            try:
                acc.add(abs(float(m.replace(",", ""))))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for v in obj.values():
            _numbers(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            _numbers(v, acc)


def check(ans, packet, cap):
    """6.5 검사: 형식, 숫자, 확신도 상한. 통과하면 (답, []) / 실패하면 (None, 이유들)."""
    errs = [f"빠진 항목 {k}" for k in REQUIRED if k not in ans]
    if ans.get("verdict") not in VERDICTS:
        errs.append("verdict 값")
    if ans.get("confidence") not in CONF:
        errs.append("confidence 값")
    allowed = set()
    _numbers(packet, allowed)
    used = set()
    _numbers({k: ans.get(k) for k in ("headline", "confidence_reason", "key_levels", "invalidation", "sections", "trader")}, used)
    tr = ans.get("trader")
    if tr is not None:
        if not isinstance(tr, dict) or (tr.get("tomorrow") or {}).get("call") not in ("롱", "숏", "관망"):
            errs.append("trader.tomorrow.call 값")
    bad = [n for n in used if n > 31 and not any(abs(n - a) <= max(0.06, a * 0.005) for a in allowed)
           and not (1900 < n < 2100) and not (100 <= n <= 1231 and n == int(n) and n % 100 <= 31)]
    if bad:
        errs.append("묶음에 없는 숫자: " + ", ".join(str(b) for b in sorted(bad)[:5]))
    if errs:
        return None, errs
    if cap and CONF.get(ans["confidence"], 0) > CONF[cap]:
        ans["confidence"] = cap
        ans["confidence_reason"] = (ans.get("confidence_reason") or "") + f" (데이터 품질 상한으로 {cap})"
    return ans, []


def confidence_cap(unconfirmed, failed):
    if failed:
        return None
    n = len(unconfirmed)
    return None if n == 0 else "보통" if n <= 2 else "낮음"
