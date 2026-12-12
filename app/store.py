"""저장 파일(daily.csv, options.csv, verdicts.csv). 같은 날짜는 새 값으로 바꾸고 이전 값은 changes.log에 남긴다."""
import csv
import datetime as dt

from .settings import DATA

DAILY_COLS = ["date", "kospi", "kospi200", "fut_code", "fut_close", "fut_oi", "next_code", "next_oi",
              "f_fut_qty", "f_fut_amt", "f_call_qty", "f_call_amt", "f_put_qty", "f_put_amt", "status"]
OPT_COLS = ["date", "product", "source", "side", "strike", "kospi", "oi", "chg", "volume"]
VER_COLS = ["date", "rule_label", "rule_score", "ai_label", "ai_confidence", "evidence", "prompt_version",
            "kospi", "next_pct", "rule_hit", "ai_hit"]


def _read(name):
    p = DATA / name
    if not p.exists():
        return []
    with p.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _write(name, cols, rows):
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / name).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})


def _log(msg):
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "changes.log").open("a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now().isoformat(timespec='seconds')} {msg}\n")


def _f(v):
    if v in (None, ""):
        return None
    try:
        return float(v)
    except ValueError:
        return v


def load_daily():
    return [{k: (_f(v) if k not in ("date", "fut_code", "next_code", "status") else v) for k, v in r.items()}
            for r in _read("daily.csv")]


def save_daily(new_rows):
    old = {r["date"]: r for r in _read("daily.csv")}
    for r in new_rows:
        prev = old.get(r["date"])
        if prev:
            diff = {k: (prev.get(k), r.get(k)) for k in DAILY_COLS
                    if str(prev.get(k) or "") != str("" if r.get(k) is None else r.get(k))}
            if diff:
                _log(f"daily {r['date']} 변경 {diff}")
        if prev:  # 새 값이 비어 있으면(KRX 휴무 등) 이미 받아 둔 확정값을 지우지 않는다
            r = {k: (prev.get(k) if (r.get(k) is None and prev.get(k) not in (None, "")) else r.get(k)) for k in set(r) | set(prev)}
        old[r["date"]] = r
    _write("daily.csv", DAILY_COLS, [old[k] for k in sorted(old)])


def load_options(date=None):
    rows = _read("options.csv")
    out = []
    for r in rows:
        if date and r["date"] != date:
            continue
        out.append({k: (_f(v) if k in ("strike", "kospi", "oi", "chg", "volume") else v) for k, v in r.items()})
    return out


def save_options(date, product, source, rows):
    keep = [r for r in _read("options.csv") if not (r["date"] == date and r["product"] == product)]
    for r in rows:
        keep.append({"date": date, "product": product, "source": source, **{k: r.get(k) for k in OPT_COLS[3:]}})
    keep.sort(key=lambda r: (r["date"], r["product"], r["side"], float(r["strike"] or 0)))
    _write("options.csv", OPT_COLS, keep)


def load_verdicts():
    return _read("verdicts.csv")


def save_verdicts(rows):
    _write("verdicts.csv", VER_COLS, sorted(rows, key=lambda r: r["date"]))


ALLOC_COLS = ["date", "product", "side", "strike", "x", "chg", "volume", "price"]


def save_alloc(date, rows):
    """행사가별 외인 추정 순매수(그날 몫). 같은 날짜는 새 값으로 바꾼다."""
    old = [r for r in _read("opt_foreign.csv") if r["date"] != date]
    _write("opt_foreign.csv", ALLOC_COLS, old + [dict(r, date=date) for r in rows])


def load_alloc(start=None, end=None):
    out = []
    for r in _read("opt_foreign.csv"):
        if (start and r["date"] < start) or (end and r["date"] > end):
            continue
        out.append({k: (_f(v) if k in ("strike", "x", "chg", "volume", "price") else v) for k, v in r.items()})
    return out
