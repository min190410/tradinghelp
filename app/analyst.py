"""펀드매니저식 해석.

데이터가 직접 알려 주지 않는 것(외국인 실제 잔고, 행사가별 외국인 매매)을
알려진 숫자에서 추정하고, 추정이라는 점과 그 근거를 문장에 함께 남긴다.
"""
import math

MULT = 250000 / 1e8  # 계약 1개, 1포인트 = 25만 원 → 억 원


def sgn(x):
    return 1 if x > 0 else -1 if x < 0 else 0


def sg(x, digits=0):
    if x is None:
        return "—"
    return ("+" if x > 0 else "−" if x < 0 else "") + f"{abs(x):,.{digits}f}"


def md(d):
    return f"{int(d[4:6])}/{int(d[6:8])}"


def k(x):
    return f"{x:g}"


# ---------------------------------------------------------------- 선물 장부
def roll_info(days):
    """만기 주간 KRX 선물 자료로 롤오버 비율·결제 비율·스프레드를 구한다.
    days: 날짜순 [{date, near:{code,close,oi}, next:{code,close,oi}}] (만기일 포함, 근월물은 만기 월물 고정)"""
    days = [x for x in days if x.get("near") and x.get("next")]
    if len(days) < 3:
        return None
    first, eve, last = days[0], days[-2], days[-1]
    near0, near_eve = first["near"]["oi"] or 0, eve["near"]["oi"] or 0
    next_gain = (last["next"]["oi"] or 0) - (first["next"]["oi"] or 0)
    left = near0 - near_eve
    spreads = [x["next"]["close"] - x["near"]["close"] for x in days[:-1] if x["next"].get("close") and x["near"].get("close")]
    return {
        "start": first["date"], "expiry": last["date"],
        "near_code": first["near"]["code"], "next_code": first["next"]["code"],
        "near_oi_start": near0, "near_oi_eve": near_eve, "next_oi_start": first["next"]["oi"], "next_oi_end": last["next"]["oi"],
        "settle_share": near_eve / near0 if near0 else None,
        "roll_ratio": next_gain / left if left > 0 else None,
        "spread": sum(spreads) / len(spreads) if spreads else 0.0,
        "final": last["near"].get("close"),
    }


def book(rows, expiries, rolls):
    """외국인 선물 잔고를 이동평균 원가로 따라간다.

    rows: 날짜순 {date, qty, amt, close}. qty·amt는 전체 월물 합계 외국인 순매수(계약·억).
    expiries: 만기일(YYYYMMDD) 집합. rolls: {만기일: roll_info}.
    - 같은 방향으로 사면 평단을 가중평균으로 갱신, 반대 방향이면 잔고만 줄이고 평단은 그대로(실현손익 발생)
    - 만기일: 남은 근월물 중 결제 비율만큼은 결제로 사라졌다고 보고 빼고, 나머지는 차월물로 넘어간 것으로 보고
      평단에 월물 간 스프레드를 더한다. 롤오버 매매(근월 매도+차월 매수)는 합계 순매수에 0으로 잡혀 따로 보이지 않는다.
    """
    pos, avg, real = 0.0, None, 0.0
    out, pending_start = [], {}
    for r in rows:
        q, a, c = r.get("qty") or 0, r.get("amt") or 0, r.get("close")
        px = (a / (q * MULT)) if q else c
        if c and (px is None or abs(px / c - 1) > 0.03):
            px = c  # 롤오버 주간처럼 월물이 섞인 날은 체결 평균이 틀어지므로 종가로 대신
        act = "변화 없음"
        if q:
            if pos == 0 or sgn(q) == sgn(pos):
                avg = px if avg is None or pos == 0 else (avg * abs(pos) + px * abs(q)) / (abs(pos) + abs(q))
                act = ("신규 롱" if pos == 0 else "롱 추가") if q > 0 else ("신규 숏" if pos == 0 else "숏 추가")
                pos += q
            else:
                close_n = min(abs(q), abs(pos))
                real += (px - avg) * close_n * sgn(pos) * MULT
                act = "롱 청산" if pos > 0 else "숏 환매수"
                newpos = pos + q
                if newpos and sgn(newpos) != sgn(pos):
                    avg = px
                    act += " 후 반대 진입"
                pos = newpos
                if pos == 0:
                    avg = None
        for e, ri in rolls.items():
            if ri and r["date"] == ri["start"]:
                pending_start[e] = pos
        event = None
        if r["date"] in expiries and pos:
            ri = rolls.get(r["date"])
            share = ri["settle_share"] if ri and ri.get("settle_share") is not None else None
            if share is not None:
                base = pending_start.get(r["date"], pos)
                settled = base * share if sgn(base) == sgn(pos) else 0.0
                settled = sgn(pos) * min(abs(settled), abs(pos))
                if ri.get("final") and avg is not None:
                    real += (ri["final"] - avg) * settled * MULT
                pos -= settled
                if avg is not None:
                    avg += ri.get("spread") or 0.0
                event = {"settled": settled, "carried": pos, "share": share, "spread": ri.get("spread"),
                         "roll_ratio": ri.get("roll_ratio"), "base": base, "final": ri.get("final")}
            else:
                event = {"settled": None, "carried": pos}
        out.append({"date": r["date"], "qty": q, "amt": a, "px": px, "close": c, "pos": pos, "avg": avg,
                    "action": act, "realized": real, "expiry": event})
    return out


def futures_read(bk, rows, ratio, kospi, k200, fut_close, cycle_start, R):
    t = bk[-1]
    cyc = [b for b in bk if b["date"] >= cycle_start]
    avg_bal = sum(b["pos"] for b in bk) / len(bk) if bk else 0
    avg_bal_cyc = sum(b["pos"] for b in cyc) / len(cyc) if cyc else 0
    pos, avg = t["pos"], t["avg"]
    pnl = (fut_close - avg) * pos * MULT if avg is not None and fut_close else None
    basis = (fut_close - k200) if fut_close and k200 else 0
    avg_kospi = (avg - basis) * ratio if avg is not None else None  # 선물 평단을 현물 기준으로 옮겨 코스피로 환산
    last5 = bk[-5:]
    q5 = sum(b["qty"] for b in last5)
    a5 = sum(b["amt"] for b in last5)
    exp = next((b for b in reversed(bk) if b["expiry"]), None)
    raw_cum = sum(b["qty"] for b in bk)
    return {"pos": pos, "avg": avg, "avg_kospi": avg_kospi, "pnl": pnl, "realized": t["realized"],
            "avg_balance": avg_bal, "avg_balance_cycle": avg_bal_cyc, "q5": q5, "a5": a5,
            "today": t, "expiry": exp, "raw_cum": raw_cum, "gap": (fut_close - avg) if avg is not None else None,
            "series": [{"date": b["date"], "pos": round(b["pos"]), "qty": b["qty"], "avg": b["avg"] and round(b["avg"], 2),
                        "action": b["action"]} for b in bk]}


# ---------------------------------------------------------------- 옵션
def opt_kind(q, a):
    if q is None or a is None:
        return "미확인"
    if abs(q) < 300 and abs(a) < 5:
        return "미미"
    if q > 0 and a > 0:
        return "순매수"
    if q < 0 and a < 0:
        return "순매도"
    if q > 0 and a <= 0:
        return "외가 매수·근가 매도"  # 계약은 더 샀는데 프리미엄은 받음 → 싼 것을 많이 사고 비싼 것을 팔았다
    if q < 0 and a >= 0:
        return "근가 매수·외가 매도"
    return "미미"


def _candidates(board, side, k200):
    return [r for r in board if r["side"] == side and r.get("price") and r.get("chg", 0) > 0]


def match_strikes(board, side, prem, k200, n=2):
    """평균 프리미엄과 가격이 가까우면서 오늘 미결이 늘어난 행사가."""
    cs = _candidates(board, side, k200)
    if not cs or not prem or prem <= 0:
        return []
    for r in cs:
        r["_d"] = abs(math.log(max(r["price"], 0.01) / prem))
    near = [r for r in cs if r["_d"] <= math.log(2.5)]
    pool = near or sorted(cs, key=lambda r: r["_d"])[:3]
    return sorted(pool, key=lambda r: (r["_d"] - 0.15 * math.log(1 + r["chg"])))[:n]


def legs(board, side, k200):
    """스프레드일 때 근가(등가 ±3%) 다리와 외가 다리에서 미결이 가장 많이 늘어난 행사가."""
    cs = _candidates(board, side, k200)
    nearl = sorted([r for r in cs if abs(r["strike"] / k200 - 1) <= 0.03], key=lambda r: -r["chg"])[:2]
    far = [r for r in cs if abs(r["strike"] / k200 - 1) > 0.03]
    far = [r for r in far if (r["strike"] < k200 if side == "put" else r["strike"] > k200)]
    far = sorted(far, key=lambda r: -r["chg"])[:2]
    return nearl, far


def side_read(side, q, a, board, k200, ratio, label_days=""):
    kind = opt_kind(q, a)
    out = {"side": side, "q": q, "a": a, "kind": kind, "prem": None, "strikes": [], "near": [], "far": [], "bought": [], "sold": [],
           "score": 0.0, "walls": [], "text": ""}
    nm = "콜" if side == "call" else "풋"
    if kind in ("미확인", "미미"):
        out["text"] = f"외인 {nm}는 {label_days}{'자료 없음' if kind == '미확인' else '거래가 적어 방향 판단 보류'}."
        return out
    pts = lambda r: f"{k(r['strike'])}({round(r['strike'] * ratio):,})"
    if kind in ("순매수", "순매도"):
        prem = a / (q * MULT)
        out["prem"] = prem
        ms = match_strikes(board, side, prem, k200)
        out["strikes"] = ms
        where = ", ".join(pts(r) for r in ms) if ms else "특정 어려움"
        if kind == "순매수":
            if side == "call":
                out["score"] = 1.0
                out["text"] = (f"외인 콜 {sg(q)}계약 순매수, 평균 {prem:.1f}p를 내고 샀어요. 그 가격대이면서 미결이 늘어난 행사가는 {where} → "
                               f"이 위로 오른다는 상승 베팅으로 봐요.")
            else:
                out["score"] = -1.0
                out["text"] = (f"외인 풋 {sg(q)}계약 순매수, 평균 {prem:.1f}p를 냈어요. 해당 가격대는 {where} → "
                               f"하락 대비(헤지) 성격이에요.")
        else:
            if side == "put":
                out["score"] = 1.0
                out["walls"] = ms
                out["text"] = (f"외인 풋 {sg(q)}계약 순매도로 프리미엄 {abs(a):,.0f}억을 받았어요(평균 {prem:.1f}p). 그 가격대의 미결 증가 자리는 {where} → "
                               f"여기 아래로는 안 빠진다는 풋 매도, 즉 지지선을 깔고 있다고 봐요.")
            else:
                out["score"] = -1.0
                out["walls"] = ms
                out["text"] = (f"외인 콜 {sg(q)}계약 순매도로 프리미엄 {abs(a):,.0f}억을 받았어요(평균 {prem:.1f}p). 그 가격대의 미결 증가 자리는 {where} → "
                               f"여기 위로는 못 간다는 콜 매도, 즉 저항선이에요.")
    else:
        nearl, far = legs(board, side, k200)
        out["near"], out["far"] = nearl, far
        nt = ", ".join(pts(r) for r in nearl) or "등가 부근"
        ft = ", ".join(pts(r) for r in far) or "외가"
        if kind == "외가 매수·근가 매도":
            # 계약수는 순매수인데 프리미엄은 순매도 → 비싼 근가를 팔고 싼 외가를 더 많이 샀다
            if side == "put":
                out["score"] = 1.0
                out["walls"] = nearl
                out["text"] = (f"외인 풋은 계약으로는 {sg(q)} 순매수인데 프리미엄은 {abs(a):,.0f}억 받았어요. 비싼 근처 풋({nt})을 팔고 "
                               f"싼 외가 풋({ft})을 더 많이 산 구조로 읽혀요 → 근처 {nt}에서는 지지를 깔고, 급락만 보험으로 막아 둔 거예요.")
            else:
                out["score"] = -0.5
                out["walls"] = nearl
                out["text"] = (f"외인 콜은 계약으로는 {sg(q)} 순매수인데 프리미엄은 {abs(a):,.0f}억 받았어요. 근처 콜({nt})은 팔고 "
                               f"먼 외가 콜({ft})을 산 구조 → 가까운 위쪽은 막히지만 큰 상승은 열어 둔 포지션이에요.")
        else:
            if side == "put":
                out["score"] = -0.5
                out["text"] = (f"외인 풋은 계약으로는 {sg(q)} 순매도인데 프리미엄은 {abs(a):,.0f}억 냈어요. 먼 외가 풋({ft})을 팔고 "
                               f"근처 풋({nt})을 산 구조 → 가까운 하락은 대비하면서 큰 폭락은 없다고 본 거예요.")
                out["walls"] = far
            else:
                out["score"] = 0.5
                out["walls"] = far
                out["text"] = (f"외인 콜은 계약으로는 {sg(q)} 순매도인데 프리미엄은 {abs(a):,.0f}억 냈어요. 근처 콜({nt})을 사고 "
                               f"먼 외가 콜({ft})을 판 구조 → 가까운 상승은 노리되 그 위는 막힐 거라고 본 거예요.")
    if abs(a or 0) < 20 and abs(q or 0) < 1500:
        out["score"] *= 0.5
    if kind == "순매수":
        out["bought"], out["sold"] = out["strikes"], []
    elif kind == "순매도":
        out["bought"], out["sold"] = [], out["strikes"]
    elif kind == "외가 매수·근가 매도":
        out["bought"], out["sold"] = out["far"], out["near"]
    elif kind == "근가 매수·외가 매도":
        out["bought"], out["sold"] = out["near"], out["far"]
    return out


# ---------------------------------------------------------------- 종합
def verdict(fr, opt, mkt, R):
    parts, s = [], 0.0
    pos = fr["pos"]
    if pos >= 10000:
        s += 2
        parts.append(("선물 잔고 롱", +2))
    elif pos >= 3000:
        s += 1
        parts.append(("선물 잔고 롱(작음)", +1))
    elif pos <= -10000:
        s -= 2
        parts.append(("선물 잔고 숏", -2))
    elif pos <= -3000:
        s -= 1
        parts.append(("선물 잔고 숏(작음)", -1))
    tq = fr["today"]["qty"]
    if abs(tq) >= 2000:
        s += sgn(tq)
        parts.append(("당일 선물 " + ("순매수" if tq > 0 else "순매도"), sgn(tq)))
    if abs(fr["q5"]) >= 3000:
        s += 0.5 * sgn(fr["q5"])
        parts.append(("5일 흐름", 0.5 * sgn(fr["q5"])))
    for side in ("call", "put"):
        o = opt.get(side)
        if o and o["score"]:
            s += o["score"]
            parts.append((("콜" if side == "call" else "풋") + " " + o["kind"], o["score"]))
    label = "상방 우위" if s >= 3.5 else "약한 상방" if s >= 1 else "중립" if s > -1 else "약한 하방" if s > -3.5 else "하방 우위"
    fut_dir = sgn(pos) if abs(pos) >= 3000 else 0
    opt_dir = sgn(sum((opt.get(x) or {}).get("score", 0) for x in ("call", "put")))
    agree = fut_dir and opt_dir and fut_dir == opt_dir
    conflict = fut_dir and opt_dir and fut_dir != opt_dir
    conf = "보통" if agree else "낮음" if conflict else "낮음"
    if agree and abs(s) >= 4 and mkt.get("chg_pct") is not None and sgn(mkt["chg_pct"]) == sgn(s):
        conf = "높음"
    return {"score": round(s, 1), "label": label, "confidence": conf, "parts": parts}


def analyze(fr, opt, mkt, R, cycle_start, roll_prev, peaks=None):
    v = verdict(fr, opt, mkt, R)
    ratio, kospi = mkt["ratio"], mkt["kospi"]
    pos, avg_k = fr["pos"], fr["avg_kospi"]
    paras = []

    # 1. 선물 포지션과 평단
    t = fr["today"]
    if avg_k:
        rel = "위" if kospi > avg_k else "아래"
        pnl_t = f"평가{'익' if (fr['pnl'] or 0) >= 0 else '손'} 약 {sg(fr['pnl'])}억"
        p1 = (f"외인 선물 잔고는 추정 {sg(pos)}계약, 이동평균 평단 {fr['avg']:.1f}(코스피 약 {avg_k:,.0f})예요. "
              f"지금 코스피 {kospi:,.0f}는 평단보다 {abs(kospi - avg_k):,.0f}p {rel}라 {pnl_t}이에요. ")
    else:
        p1 = f"외인 선물 잔고는 추정 {sg(pos)}계약이에요. "
    if abs(fr["raw_cum"] - pos) >= 1000:
        p1 += (f"단순 누적 순매수는 {sg(fr['raw_cum'])}계약이지만, 만기 결제로 사라진 몫과 중간에 방향을 바꾼 구간을 반영하면 "
               f"실제 들고 있는 물량은 이 정도로 봐요. ")
    p1 += (f"3개월 평잔(하루 평균 잔고)은 {sg(fr['avg_balance'])}계약이라, 지금 잔고는 평잔의 "
           f"{(pos / fr['avg_balance']) if fr['avg_balance'] else 0:.1f}배예요. ")
    if t["qty"]:
        move = mkt.get("chg_pct")
        mv = f"코스피가 {sg(move, 2)}% 움직인 날" if move is not None else "당일"
        p1 += f"{mv} 외인은 {sg(t['qty'])}계약({sg(t['amt'])}억)을 거래했고, 잔고로 보면 '{t['action']}' 쪽이에요."
        if move is not None and move <= -2 and t["qty"] > 0 and pos > 0:
            p1 += " 급락에 롱을 더 실은 건 저가 매수 의지로 보되, 평단 아래에서의 물타기라 추가 하락 때 손절 물량이 될 수 있어요."
        elif move is not None and move >= 2 and t["qty"] < 0 and pos > 0:
            p1 += " 급등에 롱을 줄인 건 차익 실현이에요."
    paras.append({"title": "선물 포지션 · 평단 · 평잔", "text": p1})

    # 2. 롤오버
    ex = (fr["expiry"] or {}).get("expiry")
    if ex and ex.get("settled") is not None and roll_prev:
        rr = roll_prev.get("roll_ratio")
        p2 = (f"{md(roll_prev['expiry'])} 만기 때 시장 전체로 근월물 미결의 {ex['share'] * 100:.0f}%가 결제까지 남았고, "
              f"차월물 미결은 근월물이 줄어든 만큼의 {rr:.1f}배로 늘었어요" if rr else
              f"{md(roll_prev['expiry'])} 만기 때 근월물 미결의 {ex['share'] * 100:.0f}%가 결제까지 남았어요")
        p2 += (f". 외인도 같은 비율로 움직였다고 보면 {sg(ex['base'])}계약 중 {sg(ex['settled'])}계약은 결제로 정리되고 "
               f"{sg(ex['carried'])}계약이 다음 월물로 넘어왔어요. 넘어온 물량의 평단은 월물 간 가격 차 {sg(ex['spread'], 1)}p를 반영해 고쳤어요.")
        bk_week = [b for b in fr["series"] if roll_prev["start"] <= b["date"] <= roll_prev["expiry"]]
        wq = sum(b["qty"] for b in bk_week)
        if bk_week:
            p2 += (f" 만기 주간({md(roll_prev['start'])}~{md(roll_prev['expiry'])}) 외인 합계 순매수는 {sg(wq)}계약이라 "
                   + ("청산보다 이월에 무게를 둔 걸로 봐요." if wq >= 0 else "일부는 이월 대신 정리한 걸로 봐요."))
        paras.append({"title": "롤오버 · 만기 정리", "text": p2})

    # 레벨
    support, resist = [], []
    targets = []
    for side, bucket in (("put", support), ("call", resist)):
        o = opt.get(side)
        if o:
            for r in o["walls"]:
                kv = round(r["strike"] * ratio)
                item = {"kospi": kv, "why": f"외인 {'풋' if side == 'put' else '콜'} 매도 추정 {k(r['strike'])}"}
                if side == "put" and kv > kospi:
                    targets.append(item)  # 현재가 위 행사가 풋 매도 = 그 위로 돌아온다는 베팅
                elif side == "call" and kv < kospi:
                    support.append(dict(item, why=item["why"] + "(현재가 아래)"))
                else:
                    bucket.append(item)
    for key, bucket, nm in (("near_put", support, "풋 미결 집중"), ("far_put", support, "풋 미결 최대"),
                            ("near_call", resist, "콜 미결 집중"), ("far_call", resist, "콜 미결 최대")):
        r = (peaks or {}).get(key)
        if r:
            sd = opt.get("put" if "put" in key else "call") or {}
            tag = ""
            if any(x["strike"] == r["strike"] for x in sd.get("bought") or []):
                tag = " · 외인은 보험 매수 쪽" if "put" in key else " · 외인은 매수 쪽"
            elif any(x["strike"] == r["strike"] for x in sd.get("sold") or []):
                tag = " · 외인 매도 추정"
            bucket.append({"kospi": round(r["strike"] * ratio), "why": f"{nm} {k(r['strike'])}{tag}"})
    if avg_k:
        (support if kospi >= avg_k else resist).append(
            {"kospi": round(avg_k), "why": "외인 선물 평단" + ("" if kospi >= avg_k else "·본전 매물대")})
    support = sorted({x["kospi"]: x for x in reversed(support)}.values(), key=lambda x: -x["kospi"])
    resist = sorted({x["kospi"]: x for x in reversed(resist)}.values(), key=lambda x: x["kospi"])
    sup_below = [x for x in support if x["kospi"] <= kospi]
    res_above = [x for x in resist if x["kospi"] >= kospi]

    # 3. 옵션
    ot = " ".join(o["text"] for o in (opt.get("call"), opt.get("put")) if o)
    if ot and targets:
        ot += (" 특히 " + "·".join(f"{x['kospi']:,}" for x in targets) + " 자리는 지금 지수보다 위에 있는 행사가라, 여기서 풋을 판 건 "
               "만기까지 그 위로 돌아온다는 공격적인 상방 베팅이에요. 반대로 그 아래에 머물면 외인 풋 매도가 손실이 나서 "
               "헤지 매도(선물 매도)가 나올 수 있는 자리이기도 해요.")
    if ot:
        ot += " 외인 옵션 수급은 월물·위클리 합계라 행사가 연결은 가격과 미결 증가로 맞춘 추정이에요."
        paras.append({"title": "옵션 · 외인이 깐 자리", "text": ot})

    # 4. 종합
    lab = v["label"]
    why = ", ".join(f"{n}({sg(w, 1)})" for n, w in v["parts"]) or "뚜렷한 신호 없음"
    p4 = f"종합하면 '{lab}', 확신도 {v['confidence']}이에요. 근거 점수: {why}."
    if pos > 0 and avg_k and kospi < avg_k:
        p4 += (f" 외인 롱이 평단({avg_k:,.0f}) 아래에 물려 있어서, 반등이 나오면 평단 부근에서 본전 매도가 나올 수 있고 "
               f"더 빠지면 손절이 하락을 키울 수 있어요. 방향은 외인이 롱을 유지하느냐에 달렸어요.")
    elif pos < 0 and avg_k and kospi > avg_k:
        p4 += f" 외인 숏이 평단({avg_k:,.0f}) 위에서 손실 중이라 숏 환매수가 반등을 키울 수 있어요."
    paras.append({"title": "펀드매니저 판단", "text": p4})

    # 무효화·시나리오
    if "상방" in lab:
        key = sup_below[0]["kospi"] if sup_below else None
        inval = (f"{key:,} 아래 마감 + 외인 선물 순매도 전환" if key else "외인 선물 순매도 전환")
        up = res_above[0]["kospi"] if res_above else None
        scen = (f"1차 목표·저항은 {up:,}({res_above[0]['why']}), " if up else "") + (
            f"지켜야 할 자리는 {key:,}({sup_below[0]['why']})예요." if key else "")
    elif "하방" in lab:
        key = res_above[0]["kospi"] if res_above else None
        inval = (f"{key:,} 위 마감 + 외인 선물 순매수 전환" if key else "외인 선물 순매수 전환")
        dn = sup_below[0]["kospi"] if sup_below else None
        scen = (f"1차 지지는 {dn:,}({sup_below[0]['why']}), " if dn else "") + (
            f"되돌림 한계는 {key:,}({res_above[0]['why']})예요." if key else "")
    else:
        inval = "외인 선물이 한쪽으로 3,000계약 이상 쌓일 때 다시 판단"
        scen = ""
    if scen:
        paras.append({"title": "시나리오", "text": scen.strip(", ")})

    head = {
        "상방 우위": "외인, 롱 유지에 옵션까지 상방으로 기울었다",
        "약한 상방": "외인, 롱을 들고 하단을 받치는 중",
        "중립": "외인, 방향을 정하지 않고 양쪽을 열어 뒀다",
        "약한 하방": "외인, 하락 대비 쪽으로 기울었다",
        "하방 우위": "외인, 숏과 옵션 모두 하방으로 기울었다",
    }[lab]
    if pos > 0 and avg_k and kospi < avg_k and "상방" in lab:
        head = "외인, 평단 아래 물린 롱을 지키며 반등에 베팅"
    return {
        "headline": head, "label": lab, "confidence": v["confidence"], "score": v["score"], "parts": v["parts"],
        "paragraphs": paras, "support": support, "resistance": resist, "invalidation": inval, "targets": targets,
    }
