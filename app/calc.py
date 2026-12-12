"""PRD 4장(데이터 처리 규칙)과 5장(신호·규칙 판정) 구현. API와 무관한 순수 계산만 둔다."""
import datetime as dt
import statistics


def d(s):
    return dt.date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def ds(x):
    return x.strftime("%Y%m%d")


def is_trading(day, holidays):
    return day.weekday() < 5 and day.isoformat() not in holidays


def prev_trading(day, holidays):
    day -= dt.timedelta(days=1)
    while not is_trading(day, holidays):
        day -= dt.timedelta(days=1)
    return day


def second_thursday(y, m, holidays):
    first = dt.date(y, m, 1)
    day = first + dt.timedelta(days=(3 - first.weekday()) % 7 + 7)
    while not is_trading(day, holidays):
        day -= dt.timedelta(days=1)
    return day


def futures_expiries(around, holidays):
    out = []
    for y in (around.year - 1, around.year, around.year + 1):
        for m in (3, 6, 9, 12):
            out.append(second_thursday(y, m, holidays))
    return sorted(out)


def window(today, holidays):
    """누적 구간: 직전 선물 만기 다음 거래일 ~ 이번 만기일."""
    exps = futures_expiries(today, holidays)
    cur = next(e for e in exps if e >= today)
    prev = max(e for e in exps if e < today)
    return prev + dt.timedelta(days=1), cur


def trading_days_between(a, b, holidays):
    n, day = 0, a
    while day < b:
        day += dt.timedelta(days=1)
        if is_trading(day, holidays):
            n += 1
    return n


# ---------- 선물 ----------
def futures_stats(rows, R):
    """rows: 누적 구간의 날짜순 일별 행(f_fut_qty, f_fut_amt, fut_close, fut_oi)."""
    cum_q = cum_a = 0.0
    series = []
    for r in rows:
        q = r.get("f_fut_qty")
        a = r.get("f_fut_amt")
        if q is None and a is not None and r.get("fut_close"):
            q = a * 1e8 / (r["fut_close"] * R["multiplier"])
            r["qty_converted"] = True
        cum_q += q or 0
        cum_a += a or 0
        series.append({"date": r["date"], "qty": q or 0, "amt": a or 0, "cum_qty": cum_q, "cum_amt": cum_a})
    t = rows[-1]
    avg = cum_a * 1e8 / (cum_q * R["multiplier"]) if abs(cum_q) > 0 else None
    ratio = t["kospi"] / t["kospi200"] if t.get("kospi") and t.get("kospi200") else None
    signs = {1 if s["cum_qty"] > 0 else -1 for s in series if abs(s["cum_qty"]) > 0}
    reliable = abs(cum_q) >= R["neutral_contracts"] and len(signs) <= 1
    pnl = (t["fut_close"] - avg) * cum_q * R["multiplier"] / 1e8 if avg and t.get("fut_close") else None
    last3 = series[-3:]
    peak_i = max(range(len(series)), key=lambda i: series[i]["cum_amt"] if cum_a >= 0 else -series[i]["cum_amt"])
    peak = series[peak_i]
    from_peak = (cum_a - peak["cum_amt"]) / abs(peak["cum_amt"]) if peak["cum_amt"] else 0
    st = {
        "series": series, "cum_qty": cum_q, "cum_amt": cum_a, "avg": avg,
        "avg_kospi": avg * ratio if avg and ratio else None, "avg_reliable": reliable,
        "pnl_eok": pnl, "gap": (t["fut_close"] - avg) if avg and t.get("fut_close") else None,
        "last3_qty": sum(s["qty"] for s in last3), "last3_amt": sum(s["amt"] for s in last3),
        "today_qty": series[-1]["qty"], "today_amt": series[-1]["amt"],
        "peak": peak, "from_peak": from_peak,
    }
    # 신호 F1~F5
    st["F1"] = "롱" if cum_q >= R["neutral_contracts"] else "숏" if cum_q <= -R["neutral_contracts"] else "중립"
    if st["gap"] is None or st["F1"] == "중립":
        st["F2"] = "해당 없음"
    else:
        win = st["gap"] > 0 if st["F1"] == "롱" else st["gap"] < 0
        st["F2"] = f"{'수익' if win else '손실'}, {st['gap']:+.1f}p"
    strong = abs(st["last3_qty"]) >= R["short_flow_ratio"] * max(abs(cum_q), 1)
    st["F3"] = ("순매수" if st["last3_qty"] > 0 else "순매도") + ("·강함" if strong else "·약함")
    last5 = series[-5:]
    against = sum(1 for s in last5 if (s["qty"] < 0 if cum_q > 0 else s["qty"] > 0))
    st["F4"] = "있음" if (st["F1"] != "중립" and (against >= 4 or from_peak <= -R["trend_peak_drop"])) else "없음"
    if len(rows) >= 2 and rows[-1].get("fut_oi") is not None and rows[-2].get("fut_oi") is not None:
        oi_up = rows[-1]["fut_oi"] - rows[-2]["fut_oi"] > 0
        buy = series[-1]["qty"] > 0
        st["F5"] = {(True, True): "신규 롱", (True, False): "숏 청산",
                    (False, True): "신규 숏", (False, False): "롱 청산"}[(buy, oi_up)]
    else:
        st["F5"] = "미확인"
    return st


def outlier(rows, R):
    qs = [r.get("f_fut_qty") for r in rows[-61:-1] if r.get("f_fut_qty") is not None]
    if len(qs) < 20 or rows[-1].get("f_fut_qty") is None:
        return False
    sd = statistics.pstdev(qs)
    return sd > 0 and abs(rows[-1]["f_fut_qty"]) > R["outlier_sigma"] * sd


# ---------- 롤오버 ----------
def rollover(rows, today, expiry, cum_before, R, holidays):
    left = trading_days_between(today, expiry, holidays)
    if left > R["rollover_days"]:
        return {"R1": "해당 없음", "R2": "해당 없음", "days_left": left}
    recent = rows[-(R["rollover_days"] + 1):]
    if any(r.get("fut_oi") is None or r.get("next_oi") is None for r in recent) or len(recent) < 2:
        return {"R1": "미확인", "R2": "미확인", "days_left": left}
    near_drop = sum(max(0, a["fut_oi"] - b["fut_oi"]) for a, b in zip(recent, recent[1:]))
    next_up = sum(max(0, b["next_oi"] - a["next_oi"]) for a, b in zip(recent, recent[1:]))
    ratio = next_up / near_drop if near_drop else None
    sold = -sum(min(0, r.get("f_fut_qty") or 0) for r in recent[1:])
    if ratio is None:
        r1 = "미확인"
    elif ratio < R["rollover_weak"]:
        r1 = "이월 약함"
    elif ratio >= R["rollover_carry"] and sold < R["rollover_cut"] * abs(cum_before or 1):
        r1 = "포지션 이월"
    else:
        r1 = "청산 후 이월"
    remain = recent[-1]["fut_oi"] / recent[0]["fut_oi"] if recent[0]["fut_oi"] else None
    r2 = "미확인" if remain is None else "작음" if remain <= R["expiry_small"] else "주의" if remain >= R["expiry_watch"] else "보통"
    return {"R1": r1, "R2": r2, "ratio": ratio, "days_left": left}


# ---------- 옵션 ----------
def classify(foreign_qty, oi_chg, R):
    """외국인 순매수 부호 × 미결 증감 부호 → 포지션 성격 (PRD 4.5)."""
    if foreign_qty is None:
        return "미확인"
    if oi_chg == 0 or foreign_qty == 0:
        return "변화 없음"
    label = {(True, True): "신규 매수", (True, False): "환매수",
             (False, True): "신규 매도", (False, False): "전매도"}[(foreign_qty > 0, oi_chg > 0)]
    if abs(foreign_qty) > R["mixed_ratio"] * abs(oi_chg):
        return f"혼합(우세: {label})"
    return label


def base_label(c):
    return c[len("혼합(우세: "):-1] if c.startswith("혼합") else c


def options_product(rows, k200, ratio, foreign, R, basis="상품별"):
    """rows: side, strike, oi, chg, volume, (kospi). foreign: {'call': qty|None, 'put': qty|None}."""
    lo, hi = k200 * (1 - R["strike_range"]), k200 * (1 + R["strike_range"])
    rows = [dict(r, kospi=r.get("kospi") or r["strike"] * ratio) for r in rows if lo <= r["strike"] <= hi]
    out = {"rows": rows, "basis": basis, "sides": {}}
    for side in ("call", "put"):
        rs = [r for r in rows if r["side"] == side]
        chg = sum(r["chg"] for r in rs)
        inc = sum(max(0, r["chg"]) for r in rs)
        cls = classify(foreign.get(side), chg, R)
        top = sorted([r for r in rs if r["chg"] > 0], key=lambda r: -r["chg"])[:R["highlight_top"]]
        hl = [r for r in top if r["chg"] >= R["highlight_min"] or (inc and r["chg"] >= R["highlight_share"] * inc)]
        for r in hl:
            share = r["chg"] / inc if inc else 0
            conf = "높음" if share >= R["share_high"] else "보통" if share >= R["share_mid"] else "낮음"
            if basis != "상품별":
                conf = {"높음": "보통", "보통": "낮음", "낮음": "낮음"}[conf]
            r["share"] = share
            r["conf"] = conf
            r["hot"] = True
        b = base_label(cls)
        walls = [r for r in hl if b == "신규 매도"]
        out["sides"][side] = {"oi_chg": chg, "foreign": foreign.get(side), "class": cls, "highlights": hl, "walls": walls}
    # 미결 집중(최대) — 벽 여부와 무관하게 위치만
    below = [r for r in rows if r["side"] == "put" and r["strike"] <= k200]
    above = [r for r in rows if r["side"] == "call" and r["strike"] >= k200]
    near_lo, near_hi = k200 * (1 - R["near_range"]), k200 * (1 + R["near_range"])

    def mx(rs):
        return max(rs, key=lambda r: r["oi"]) if rs else None
    out["peaks"] = {
        "near_put": mx([r for r in below if r["strike"] >= near_lo]), "far_put": mx(below),
        "near_call": mx([r for r in above if r["strike"] <= near_hi]), "far_call": mx(above),
    }
    # 변동성 거래 O7
    by = {}
    for r in rows:
        by.setdefault(r["strike"], {})[r["side"]] = r
    out["vol_trades"] = [k for k, v in by.items() if "call" in v and "put" in v
                         and v["call"]["chg"] >= R["vol_trade_min"] and v["put"]["chg"] >= R["vol_trade_min"]
                         and 0.5 <= v["call"]["chg"] / v["put"]["chg"] <= 2]
    pw = [r for r in out["sides"]["put"]["walls"] if r["strike"] <= k200]
    cw = [r for r in out["sides"]["call"]["walls"] if r["strike"] >= k200]
    out["band"] = ({"lo": max(pw, key=lambda r: r["strike"])["kospi"], "hi": min(cw, key=lambda r: r["strike"])["kospi"],
                    "confirmed": True} if pw and cw else None)
    return out


def cross(products, R):
    walls = []
    for key, p in products.items():
        if not p:
            continue
        for side in ("call", "put"):
            for w in p["sides"][side]["walls"]:
                walls.append((key, side, w["kospi"]))
    x1 = []
    for i, a in enumerate(walls):
        same = [b for b in walls[i + 1:] if b[1] == a[1] and b[0] != a[0] and abs(b[2] - a[2]) <= a[2] * R["overlap_pct"]]
        if same:
            x1.append({"side": a[1], "kospi": round(a[2]), "products": 1 + len(same)})
    return {"X1": x1}


# ---------- 규칙 판정 (PRD 5.1) ----------
def rule_verdict(fs, products, k200, xs, quality):
    if quality == "검증 실패":
        return {"score": None, "label": "판정 보류"}
    s = {"롱": 2, "숏": -2}.get(fs["F1"], 0)
    if fs["F3"].endswith("강함"):
        s += 1 if fs["F3"].startswith("순매수") else -1
    s += {"신규 롱": 1, "신규 숏": -1}.get(fs["F5"], 0)
    if fs["F4"] == "있음":
        s += -1 if fs["F1"] == "롱" else 1 if fs["F1"] == "숏" else 0
    p = products.get("monthly")
    if p:
        if any(w["conf"] == "높음" and k200 * 0.97 <= w["strike"] <= k200 for w in p["sides"]["put"]["walls"]):
            s += 1
        if any(w["conf"] == "높음" and k200 <= w["strike"] <= k200 * 1.03 for w in p["sides"]["call"]["walls"]):
            s -= 1
    for x in xs["X1"]:
        s += 1 if x["side"] == "put" else -1
    label = "상방 우위" if s >= 3 else "약한 상방" if s >= 1 else "중립" if s == 0 else "약한 하방" if s >= -2 else "하방 우위"
    return {"score": s, "label": label}


def hit(label, next_pct, th):
    if next_pct is None or label in (None, "", "판정 보류"):
        return None
    if "상방" in label:
        return next_pct >= th
    if "하방" in label:
        return next_pct <= -th
    return abs(next_pct) < th
