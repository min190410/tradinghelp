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
    cum_a, cum_qd = 0.0, 0.0  # 매매금액 기준 평단: 누적 순매수 금액 ÷ (금액을 그날 코스피200 지수로 나눈 계약 환산)
    out, pending_start = [], {}
    for r in rows:
        q, a, c = r.get("qty") or 0, r.get("amt") or 0, r.get("close")
        kx = r.get("k200")
        if a and kx:
            cum_a += a
            cum_qd += a / (kx * MULT)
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
                if pos:
                    keep = 1 - settled / pos  # 결제로 빠진 비율만큼 누적 금액·환산 계약을 함께 줄여 평단은 유지
                    cum_a *= keep
                    cum_qd *= keep
                pos -= settled
                if avg is not None:
                    avg += ri.get("spread") or 0.0
                event = {"settled": settled, "carried": pos, "share": share, "spread": ri.get("spread"),
                         "roll_ratio": ri.get("roll_ratio"), "base": base, "final": ri.get("final")}
            else:
                event = {"settled": None, "carried": pos}
        avg_amt = (cum_a / (cum_qd * MULT)) if cum_qd and sgn(cum_qd) == sgn(pos) and abs(cum_qd) >= 500 else None
        out.append({"date": r["date"], "qty": q, "amt": a, "px": px, "close": c, "pos": pos, "avg": avg_amt, "avg_ma": avg,
                    "cum_a": cum_a, "cum_qd": cum_qd,
                    "action": act, "realized": real, "expiry": event})
    return out


def futures_read(bk, rows, ratio, kospi, k200, fut_close, cycle_start, R):
    t = bk[-1]
    cyc = [b for b in bk if b["date"] >= cycle_start]
    avg_bal = sum(b["pos"] for b in bk) / len(bk) if bk else 0
    avg_bal_cyc = sum(b["pos"] for b in cyc) / len(cyc) if cyc else 0
    pos, avg = t["pos"], t["avg"]
    # 평단은 그날 코스피200 지수 기준이라 손익도 오늘 코스피200 지수와 비교
    pnl = (k200 - avg) * pos * MULT if avg is not None and k200 else None
    avg_kospi = avg * ratio if avg is not None else None
    last5 = bk[-5:]
    q5 = sum(b["qty"] for b in last5)
    a5 = sum(b["amt"] for b in last5)
    exp = next((b for b in reversed(bk) if b["expiry"]), None)
    raw_cum = sum(b["qty"] for b in bk)
    return {"pos": pos, "avg": avg, "avg_kospi": avg_kospi, "pnl": pnl, "realized": t["realized"],
            "avg_balance": avg_bal, "avg_balance_cycle": avg_bal_cyc, "q5": q5, "a5": a5,
            "today": t, "expiry": exp, "raw_cum": raw_cum, "gap": (k200 - avg) if avg is not None and k200 else None,
            "cum_a": t["cum_a"], "cum_qd": t["cum_qd"],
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
                out["text"] = (f"외인 콜 {sg(q)} 계약 순매수, 평균 {prem:.1f}p를 내고 샀어요. 그 가격대이면서 미결이 늘어난 행사가는 {where} → "
                               f"이 위로 오른다는 상승 베팅으로 봐요.")
            else:
                out["score"] = -1.0
                out["text"] = (f"외인 풋 {sg(q)} 계약 순매수, 평균 {prem:.1f}p를 냈어요. 해당 가격대는 {where} → "
                               f"하락 대비(헤지) 성격이에요.")
        else:
            if side == "put":
                out["score"] = 1.0
                out["walls"] = ms
                out["text"] = (f"외인 풋 {sg(q)} 계약 순매도로 프리미엄 {abs(a):,.0f}억을 받았어요(평균 {prem:.1f}p). 그 가격대의 미결 증가 자리는 {where} → "
                               f"여기 아래로는 안 빠진다는 풋 매도, 즉 지지선을 깔고 있다고 봐요.")
            else:
                out["score"] = -1.0
                out["walls"] = ms
                out["text"] = (f"외인 콜 {sg(q)} 계약 순매도로 프리미엄 {abs(a):,.0f}억을 받았어요(평균 {prem:.1f}p). 그 가격대의 미결 증가 자리는 {where} → "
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


# ---------------------------------------------------------------- 행사가별 외인 배분
def allocate(rows, Q, A_eok):
    """외인 순매수 계약수 Q와 프리미엄 A(억)를 행사가별로 나눈다.

    가정: 외인은 거래가 많은 행사가에서 거래량에 비례해 움직이고, 행사가별 몫은 가격에 대해 선형
    x_k = v_k·(a + b·p_k). 두 조건 Σx_k = Q, Σx_k·p_k = A/MULT 로 a, b를 푼다.
    계약수와 프리미엄의 부호가 엇갈리면 b가 커져 비싼 행사가와 싼 행사가의 부호가 갈린다(스프레드).
    한 행사가 몫은 그날 거래량을 넘지 않게 자르고 나머지로 다시 푼다."""
    cs = [r for r in rows if (r.get("price") or 0) > 0 and (r.get("volume") or 0) > 0]
    for r in rows:
        r["x"] = 0.0
        # 외인 몫은 미결이 실제로 움직인 행사가에 몰린다고 보고, 거래량은 일부만 반영
        r["w"] = abs(r.get("chg") or 0) + 0.1 * (r.get("volume") or 0)
    if not cs or Q is None or A_eok is None:
        return rows
    P = A_eok / MULT
    free, fixedQ, fixedP = list(cs), 0.0, 0.0
    for _ in range(6):
        S0 = sum(r["w"] for r in free)
        S1 = sum(r["w"] * r["price"] for r in free)
        S2 = sum(r["w"] * r["price"] ** 2 for r in free)
        q, pp = Q - fixedQ, P - fixedP
        det = S0 * S2 - S1 * S1
        if S0 <= 0:
            break
        if abs(det) < 1e-9 * max(1.0, S0 * S2):
            a, b = q / S0, 0.0
        else:
            a, b = (q * S2 - pp * S1) / det, (S0 * pp - S1 * q) / det
        over = []
        for r in free:
            r["x"] = r["w"] * (a + b * r["price"])
            if abs(r["x"]) > r["volume"]:
                over.append(r)
        if not over:
            break
        for r in over:
            r["x"] = sgn(r["x"]) * r["volume"]
            fixedQ += r["x"]
            fixedP += r["x"] * r["price"]
            free.remove(r)
        if not free:
            break
    return rows


ROLE = {
    ("call", 1, 1): ("콜 신규 매수", "상승 베팅", +1), ("call", -1, 1): ("콜 신규 매도", "저항 벽", -1),
    ("call", 1, -1): ("콜 환매수", "저항 해제", +1), ("call", -1, -1): ("콜 전매도", "상승 베팅 정리", -1),
    ("put", -1, 1): ("풋 신규 매도", "지지 벽", +1), ("put", 1, 1): ("풋 신규 매수", "하락 베팅·보험", -1),
    ("put", 1, -1): ("풋 환매수", "지지 해제", -1), ("put", -1, -1): ("풋 전매도", "하락 대비 정리", +1),
}


def strike_views(rows, cum, ratio, k200, top=12):
    """행사가별 판정. rows: 오늘 보드(+x). cum: {(side,strike): 사이클 누적 추정}."""
    out = []
    for r in rows:
        chg = r.get("chg") or 0
        x = r.get("x") or 0
        if chg == 0 and abs(x) < 50:
            continue
        c = cum.get((r["side"], r["strike"]), x)
        base = abs(chg) if chg else max(r.get("volume") or 0, 1)
        share = abs(x) / base if base else 0
        if abs(x) < 10:
            act, mean, conf, sc = "외인 비중 작음", "개인·기관 주도", "—", 0
        else:
            act, mean, sc = ROLE[(r["side"], sgn(x), 1 if chg >= 0 else -1)]
            conf = "높음" if share >= 0.3 else "보통" if share >= 0.1 else "낮음"
        kv = round(r["strike"] * ratio)
        if act.endswith("매도") and mean.endswith("벽"):
            if r["side"] == "put" and r["strike"] > k200:
                mean = "현재가 위 풋 매도 · 회복 베팅"
            if r["side"] == "call" and r["strike"] < k200:
                mean = "현재가 아래 콜 매도"
        out.append({"product": r.get("product", "monthly"), "side": r["side"], "strike": r["strike"], "kospi": kv,
                    "oi": r.get("oi"), "chg": chg, "volume": r.get("volume"), "price": r.get("price"),
                    "x": round(x), "cum": round(c), "share": round(share, 2), "act": act, "mean": mean, "conf": conf,
                    "score": sc, "delta": r.get("delta")})
    out.sort(key=lambda v: -(max(v["chg"], 0) + abs(v["x"])))
    return out[:top]


def option_delta(cum_rows, board):
    """사이클 누적 추정 포지션 × 오늘 델타 = 외인 옵션의 선물 환산 계약."""
    dl = {(r["side"], r["strike"]): r.get("delta") for r in board}
    tot = 0.0
    for (side, k_), x in cum_rows.items():
        d = dl.get((side, k_))
        if d is not None:
            tot += x * d
    return tot


def oi_map(board, cum, ratio, kospi, k200, band=0.13):
    """월물 행사가별 미결 + 외인 사이클 누적 추정 → 그 미결에서 외인이 산 쪽인지 판 쪽인지."""
    out = []
    for r in board:
        oi = r.get("oi") or 0
        if oi <= 0 or abs(r["strike"] / k200 - 1) > band:
            continue
        fx = cum.get((r["side"], r["strike"]), 0) or 0
        kv = round(r["strike"] * ratio)
        share = abs(fx) / oi if oi else 0
        call = r["side"] == "call"
        if abs(fx) < 20 or share < 0.05:
            d, who, mean = "none", "외인 몫 작음", "개인·기관끼리 쌓은 미결이라 외인 방향 신호는 아니에요"
        elif call and fx > 0:
            d, who = "up", "외인 매수"
            mean = f"코스피 {kv:,} 위로 가야 외인이 돈 버는 자리 → 상방 베팅"
        elif call:
            d, who = "down", "외인 매도"
            mean = (f"외인이 지금 지수 아래 콜을 팔았어요 → 위를 막는 쪽" if kv < kospi
                    else f"코스피 {kv:,} 아래 머물러야 외인이 돈 버는 자리 → 저항(상단 뚜껑)")
        elif fx < 0:
            d, who = "up", "외인 매도"
            mean = (f"지금 지수보다 위 풋을 팔았어요 → {kv:,} 위로 회복한다는 공격적 상방 베팅" if kv > kospi
                    else f"코스피 {kv:,} 위만 지키면 외인이 돈 버는 자리 → 지지(바닥)")
        else:
            d, who = "down", "외인 매수"
            mean = f"코스피 {kv:,} 아래로 빠져야 외인이 돈 버는 자리 → 하락 베팅·보험"
        out.append({"side": r["side"], "strike": r["strike"], "kospi": kv, "oi": round(oi), "chg": round(r.get("chg") or 0),
                    "fx": round(fx), "share": round(share, 2), "dir": d, "who": who, "mean": mean})
    out.sort(key=lambda x: x["kospi"])
    return out


def oi_reads(m, top=3):
    """콜·풋 각각 미결이 가장 많이 쌓인 자리를 외인 편과 함께."""
    out = []
    for side in ("call", "put"):
        xs = sorted([x for x in m if x["side"] == side], key=lambda x: -x["oi"])[:top]
        out += xs
    return out


def brief(fr, m, v, mkt, sup, res):
    """주식 매니저에게 건네는 네 줄."""
    kospi = mkt["kospi"]
    ks = lambda xs: "·".join(f"{k(x['strike'])}({x['kospi']:,})" for x in xs)
    lines = []
    pos, avg_k = fr["pos"], fr["avg_kospi"]
    side = "사서(롱)" if pos > 0 else "팔아서(숏)"
    if avg_k:
        gap = kospi - avg_k
        pl = ("이익" if (gap > 0) == (pos > 0) else "손실")
        lines.append(["선물", f"외인은 지수 선물 {abs(pos):,.0f} 계약을 {side} 들고 있어요. 평단은 코스피 {avg_k:,.0f}, 지금 {abs(gap):,.0f}p {pl} 구간이에요. "
                      + ("주식으로 치면 지수를 크게 사 둔 상태예요." if pos > 0 else "주식으로 치면 지수를 크게 공매도해 둔 상태예요.")])
    sig = [x for x in m if x["dir"] != "none"]
    cb = sorted([x for x in sig if x["side"] == "call" and x["fx"] > 0], key=lambda x: -x["fx"])[:2]
    cs = sorted([x for x in sig if x["side"] == "call" and x["fx"] < 0 and x["kospi"] >= kospi], key=lambda x: x["fx"])[:2]
    ps = sorted([x for x in sig if x["side"] == "put" and x["fx"] < 0], key=lambda x: x["fx"])[:2]
    pb = sorted([x for x in sig if x["side"] == "put" and x["fx"] > 0], key=lambda x: -x["fx"])[:2]
    up = []
    if cb:
        up.append(f"{ks(cb)} 콜을 샀어요 → 지수가 그 위로 가야 돈 버는 상승 베팅이에요.")
    if cs:
        up.append(f"{ks(cs)} 콜은 팔았어요 → 그 위로는 잘 못 간다고 보는 상단 뚜껑이에요.")
    if up:
        lines.append(["위쪽", " ".join(up)])
    dn = []
    if ps:
        dn.append(f"{ks(ps)} 풋을 팔았어요 → 그 아래로는 안 빠진다고 보고 받치는 바닥이에요.")
    if pb:
        dn.append(f"{ks(pb)} 풋은 샀어요 → 그 아래로 빠질 때를 대비한 하락 보험이에요.")
    if dn:
        lines.append(["아래쪽", " ".join(dn)])
    lab = v["label"]
    jo = "이에요" if (ord(lab[-1]) - 0xAC00) % 28 else "예요"
    key_s = sup[0]["kospi"] if sup else None
    key_r = res[0]["kospi"] if res else None
    if "상방" in lab:
        t = f"판정은 {lab}{jo}. " + (f"{key_s:,} 위에서는 지수 매수 관점을 유지하고, " if key_s else "") + \
            (f"{key_s:,} 아래로 마감하면서 외인이 선물을 팔기 시작하면 비중을 줄일 신호예요." if key_s else "외인이 선물을 팔기 시작하면 비중을 줄일 신호예요.") + \
            (f" 1차로 열어 둘 자리는 {key_r:,}이에요." if key_r else "")
    elif "하방" in lab:
        t = f"판정은 {lab}{jo}. " + (f"{key_r:,} 아래에서는 지수 비중을 가볍게 두고, " if key_r else "") + \
            (f"{key_r:,} 위로 마감하면서 외인이 선물을 다시 사면 판단을 바꿔요." if key_r else "외인이 선물을 다시 사면 판단을 바꿔요.") + \
            (f" 1차 지지는 {key_s:,}이에요." if key_s else "")
    else:
        t = "판정은 중립이에요. 외인이 한쪽으로 선물을 쌓을 때까지 지수 비중은 그대로 두고 지켜봐요."
    lines.append(["그래서", t])
    return lines


# ---------------------------------------------------------------- 종합
CONF_W = {"높음": 1.0, "보통": 0.6, "낮음": 0.3}


def option_score(ov):
    """행사가별 판정(신규 매수·매도 방향 × 확신도 × 외인 몫)을 모아 옵션 쪽 점수와 델타 점수를 만든다."""
    views = (ov or {}).get("views") or []
    groups = {}
    for v in views:
        w = v["score"] * CONF_W.get(v["conf"], 0) * min(abs(v["x"]), 3000) / 1000
        if not w:
            continue
        g = groups.setdefault(v["act"], {"w": 0.0, "ks": [], "mean": v["mean"]})
        g["w"] += w
        g["ks"].append(v)
    raw = sum(g["w"] for g in groups.values())
    scale = (max(-2.0, min(2.0, raw)) / raw) if raw else 0
    parts = []
    for act, g in sorted(groups.items(), key=lambda kv: -abs(kv[1]["w"])):
        ks = sorted(g["ks"], key=lambda v: -abs(v["x"]))[:3]
        mean = "회복 베팅" if act == "풋 신규 매도" and all("회복" in v["mean"] for v in ks) else g["mean"]
        label = f"{act} {'·'.join(k(v['strike']) for v in ks)} → {mean}"
        wt = round(g["w"] * scale, 1)
        if wt:
            parts.append((label, wt))
    d = (ov or {}).get("opt_delta") or 0
    d_s = sgn(d) if abs(d) >= 1000 else 0
    return round(raw * scale, 1), d_s, parts


def verdict(fr, opt, mkt, R, ov=None):
    parts, s = [], 0.0
    pos = fr["pos"]
    pw = 2 if abs(pos) >= 10000 else 1 if abs(pos) >= 3000 else 0
    if pw:
        s += pw * sgn(pos)
        parts.append((f"선물 {'롱' if pos > 0 else '숏'} 잔고 {sg(pos)} 계약", pw * sgn(pos)))
    tq = fr["today"]["qty"]
    if abs(tq) >= 2000:
        s += sgn(tq)
        parts.append((f"당일 선물 {'순매수' if tq > 0 else '순매도'} {sg(tq)} 계약", sgn(tq)))
    if abs(fr["q5"]) >= 3000:
        s += 0.5 * sgn(fr["q5"])
        parts.append((f"5일 선물 {'순매수' if fr['q5'] > 0 else '순매도'} {sg(fr['q5'])} 계약", 0.5 * sgn(fr["q5"])))
    if ov:
        os_, ds_, oparts = option_score(ov)
        s += os_
        parts += oparts
        if ds_:
            s += ds_
            parts.append((f"외인 옵션 델타 {sg(ov.get('opt_delta'))} 계약({'롱' if ds_ > 0 else '숏'})", ds_))
        opt_dir_v = sgn(os_ + ds_)
    else:
        for side in ("call", "put"):
            o = opt.get(side)
            if o and o["score"]:
                s += o["score"]
                parts.append((("콜" if side == "call" else "풋") + " " + o["kind"], o["score"]))
        opt_dir_v = sgn(sum((opt.get(x) or {}).get("score", 0) for x in ("call", "put")))
    label = "상방 우위" if s >= 3.5 else "약한 상방" if s >= 1 else "중립" if s > -1 else "약한 하방" if s > -3.5 else "하방 우위"
    fut_dir = sgn(pos) if abs(pos) >= 3000 else 0
    opt_dir = opt_dir_v
    agree = fut_dir and opt_dir and fut_dir == opt_dir
    conflict = fut_dir and opt_dir and fut_dir != opt_dir
    conf = "보통" if agree else "낮음" if conflict else "낮음"
    if agree and abs(s) >= 4 and mkt.get("chg_pct") is not None and sgn(mkt["chg_pct"]) == sgn(s):
        conf = "높음"
    return {"score": round(s, 1), "label": label, "confidence": conf, "parts": parts}


def analyze(fr, opt, mkt, R, cycle_start, roll_prev, peaks=None, ov=None):
    v = verdict(fr, opt, mkt, R, ov)
    ratio, kospi = mkt["ratio"], mkt["kospi"]
    pos, avg_k = fr["pos"], fr["avg_kospi"]
    paras = []

    # 1. 선물 포지션과 평단
    t = fr["today"]
    if avg_k:
        rel = "위" if kospi > avg_k else "아래"
        pnl_t = f"평가{'익' if (fr['pnl'] or 0) >= 0 else '손'} 약 {sg(fr['pnl'])}억"
        p1 = (f"외인 선물 잔고는 추정 {sg(pos)} 계약, 매매금액 기준 평단 {fr['avg']:.1f}(코스피 약 {avg_k:,.0f})예요. "
              f"지금 코스피 {kospi:,.0f}는 평단보다 {abs(kospi - avg_k):,.0f}p {rel}라 {pnl_t}이에요. ")
    else:
        p1 = f"외인 선물 잔고는 추정 {sg(pos)} 계약이에요. "
    if abs(fr["raw_cum"] - pos) >= 1000:
        p1 += f"단순 누적은 {sg(fr['raw_cum'])} 계약이지만 만기 결제로 사라진 몫을 빼면 이 정도예요. "
    p1 += (f"3개월 평잔(하루 평균 잔고)은 {sg(fr['avg_balance'])} 계약이라, 지금 잔고는 평잔의 "
           f"{(pos / fr['avg_balance']) if fr['avg_balance'] else 0:.1f}배예요. ")
    if t["qty"]:
        move = mkt.get("chg_pct")
        mv = f"코스피가 {sg(move, 2)}% 움직인 날" if move is not None else "당일"
        p1 += f"{mv} 외인은 {sg(t['qty'])} 계약({sg(t['amt'])}억)을 거래했고, 잔고로 보면 '{t['action']}' 쪽이에요."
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
        p2 += (f". 외인도 같은 비율로 움직였다고 보면 {sg(ex['base'])} 계약 중 {sg(ex['settled'])} 계약은 결제로 정리되고 "
               f"{sg(ex['carried'])} 계약이 다음 월물로 넘어왔어요. 평단은 지수 기준이라 월물이 바뀌어도 그대로 이어져요.")
        bk_week = [b for b in fr["series"] if roll_prev["start"] <= b["date"] <= roll_prev["expiry"]]
        wq = sum(b["qty"] for b in bk_week)
        if bk_week:
            p2 += (f" 만기 주간({md(roll_prev['start'])}~{md(roll_prev['expiry'])}) 외인 합계 순매수는 {sg(wq)} 계약이라 "
                   + ("청산보다 이월에 무게를 둔 걸로 봐요." if wq >= 0 else "일부는 이월 대신 정리한 걸로 봐요."))
        paras.append({"title": "롤오버 · 만기 정리", "text": p2})

    # 레벨
    support, resist, targets = [], [], []
    views = (ov or {}).get("views") or []
    vmap = {(x["side"], x["strike"]): x for x in views}
    if ov:
        for x in views:
            if x["conf"] == "—":
                continue
            kv = x["kospi"]
            if x["act"] == "풋 신규 매도":
                item = {"kospi": kv, "why": f"외인 풋 매도 {k(x['strike'])}·확신 {x['conf']}"}
                (targets if kv > kospi else support).append(item)
            elif x["act"] == "콜 신규 매도":
                item = {"kospi": kv, "why": f"외인 콜 매도 {k(x['strike'])}·확신 {x['conf']}"}
                (resist if kv >= kospi else support).append(item)
    else:
        for side, bucket in (("put", support), ("call", resist)):
            o = opt.get(side)
            if o:
                for r in o["walls"]:
                    kv = round(r["strike"] * ratio)
                    item = {"kospi": kv, "why": f"외인 {'풋' if side == 'put' else '콜'} 매도 추정 {k(r['strike'])}"}
                    if side == "put" and kv > kospi:
                        targets.append(item)
                    elif side == "call" and kv < kospi:
                        support.append(dict(item, why=item["why"] + "(현재가 아래)"))
                    else:
                        bucket.append(item)
    for key, bucket, nm in (("near_put", support, "풋 미결 집중"), ("far_put", support, "풋 미결 최대"),
                            ("near_call", resist, "콜 미결 집중"), ("far_call", resist, "콜 미결 최대")):
        r = (peaks or {}).get(key)
        if r:
            side = "put" if "put" in key else "call"
            x = vmap.get((side, r["strike"]))
            tag = ""
            if x and x["conf"] != "—":
                tag = f" · {x['act']}({x['conf']})"
            elif x:
                tag = " · 외인 비중 작음"
            bucket.append({"kospi": round(r["strike"] * ratio), "why": f"{nm} {k(r['strike'])}{tag}"})
    if avg_k:
        (support if kospi >= avg_k else resist).append(
            {"kospi": round(avg_k), "why": "외인 선물 평단" + ("" if kospi >= avg_k else "·본전 매물대")})
    support = sorted({x["kospi"]: x for x in reversed(support)}.values(), key=lambda x: -x["kospi"])
    resist = sorted({x["kospi"]: x for x in reversed(resist)}.values(), key=lambda x: x["kospi"])
    sup_below = [x for x in support if x["kospi"] <= kospi]
    res_above = [x for x in resist if x["kospi"] >= kospi]

    # 3. 옵션
    if ov:
        cy = ov["cycle"]
        nw, pv = cy["now"], cy["prev"]
        ot = (f"이번 옵션 사이클({md(cy['start'])}~) 외인 누적은 콜 {sg(nw['call']['q'])} 계약({sg(nw['call']['a'])}억), "
              f"풋 {sg(nw['put']['q'])} 계약({sg(nw['put']['a'])}억)이에요. 직전 사이클({md(cy['prev_start'])}~{md(cy['prev_end'])} 만기 결제)은 "
              f"콜 {sg(pv['call']['q'])} 계약({sg(pv['call']['a'])}억), 풋 {sg(pv['put']['q'])} 계약({sg(pv['put']['a'])}억)으로 마감했어요. "
              f"프리미엄 금액이 마이너스면 외인이 옵션을 팔아 돈을 받은 쪽, 플러스면 돈을 내고 산 쪽이에요.")
        groups = {}
        for x in views:
            if x["conf"] in ("—",):
                continue
            groups.setdefault(x["act"], []).append(x)
        say = []
        for act in ("풋 신규 매도", "콜 신규 매도", "콜 신규 매수", "풋 신규 매수", "풋 환매수", "콜 환매수", "풋 전매도", "콜 전매도"):
            xs = groups.get(act)
            if not xs:
                continue
            lst = ", ".join(f"{k(x['strike'])}({x['kospi']:,}) {sg(x['x'])} 계약·확신 {x['conf']}" for x in xs[:3])
            say.append(f"{act} → {xs[0]['mean']}: {lst}")
        if say:
            ot2 = "행사가별로 보면 " + " / ".join(say) + "."
        else:
            ot2 = "미결이 늘어난 행사가 중 외인 몫이 뚜렷한 곳은 없어요."
        if targets:
            ot2 += (" " + "·".join(f"{x['kospi']:,}" for x in targets) + "는 지금 지수보다 위 행사가의 풋 매도라, 만기까지 그 위로 "
                    "돌아온다는 공격적 상방 베팅이자 그 아래에 머물면 외인 헤지 매도가 나올 수 있는 자리예요.")
        od, fp = ov["opt_delta"], ov["fut_pos"]
        tot = od + fp
        ot3 = (f"외인 옵션 포지션을 선물로 환산(델타)하면 {sg(od)} 계약, 선물 잔고 {sg(fp)} 계약과 합치면 {sg(tot)} 계약 "
               + ("롱 노출이라 지수가 오를 때 이익이 나는 쪽에 서 있어요." if tot > 0 else "숏 노출이라 지수가 내릴 때 이익이 나는 쪽에 서 있어요." if tot < 0 else "중립이에요."))
        paras.append({"title": "옵션 · 만기 사이클 누적", "text": ot})
        om = ov.get("oi_map") or []
        rd = oi_reads(om)
        if rd:
            ot2 = " ".join(f"{'콜' if x['side'] == 'call' else '풋'} {k(x['strike'])}({x['kospi']:,}) 미결 {x['oi']:,} 계약 중 외인 {sg(x['fx'])} 계약 → {x['who']}, {x['mean']}." for x in rd)
        paras.append({"title": "미결 집중 자리 · 외인은 어느 편", "text": "미결은 산 쪽과 판 쪽이 늘 같은 수량이라 많이 쌓였다는 것만으로는 방향을 알 수 없어요. 외인이 산 쪽인지 판 쪽인지가 방향이에요. " + ot2})
        paras.append({"title": "외인 전체 노출 · 델타", "text": ot3})
    else:
        ot = " ".join(o["text"] for o in (opt.get("call"), opt.get("put")) if o)
        if ot and targets:
            ot += (" 특히 " + "·".join(f"{x['kospi']:,}" for x in targets) + " 자리는 지금 지수보다 위에 있는 행사가라, 여기서 풋을 판 건 "
                   "만기까지 그 위로 돌아온다는 공격적인 상방 베팅이에요.")
        if ot:
            ot += " 외인 옵션 수급은 월물·위클리 합계라 행사가 연결은 가격과 미결 증가로 맞춘 추정이에요."
            paras.append({"title": "옵션 · 외인이 깐 자리", "text": ot})

    # 4. 종합
    lab = v["label"]
    why = " / ".join(f"{n} ({sg(w, 1)}점)" for n, w in v["parts"]) or "뚜렷한 신호 없음"
    p4 = f"종합하면 '{lab}', 확신도 {v['confidence']}이에요." if v["parts"] else f"종합하면 '{lab}'이에요. 뚜렷한 신호는 없어요."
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
        inval = "외인 선물이 한쪽으로 3,000 계약 이상 쌓일 때 다시 판단"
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
        "paragraphs": paras, "brief": brief(fr, (ov or {}).get("oi_map") or [], v, mkt, sup_below, res_above), "support": support, "resistance": resist, "invalidation": inval, "targets": targets,
    }
