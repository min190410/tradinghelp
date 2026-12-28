"""계산 결과(state)로 AI 입력 묶음, 규칙 문장, 화면용 report.json을 만든다."""

import re

NAMES = {"monthly": "월물", "weekly_thu": "위클리 목", "weekly_mon": "위클리 월"}
SIDE = {"call": "콜", "put": "풋"}


def f0(x):
    return "—" if x is None else f"{x:,.0f}"


def sg(x, digits=0):
    if x is None:
        return "—"
    return ("+" if x > 0 else "−" if x < 0 else "") + f"{abs(x):,.{digits}f}"


def kstr(strike):
    return f"{strike:g}"


def md(date):
    return f"{date[4:6]}/{date[6:8]}"


# ---------- AI 입력 묶음 (PRD 6.2) ----------
def packet(st):
    fs, m = st["fs"], st["market"]
    prods = {}
    for key in NAMES:
        p = st["products"].get(key)
        if not p:
            prods[key] = None
            continue
        pk = p["peaks"]
        prods[key] = {
            "name": st["product_names"].get(key, NAMES[key]), "basis": p["basis"],
            "oi_peaks": {k: ({"strike": v["strike"], "kospi": round(v["kospi"]), "oi": v["oi"]} if v else None)
                         for k, v in pk.items()},
            "walls": [{"side": s, "strike": w["strike"], "kospi": round(w["kospi"]), "chg": w["chg"], "conf": w["conf"]}
                      for s in ("call", "put") for w in p["sides"][s]["walls"]],
            "increases": [{"side": s, "strike": r["strike"], "kospi": round(r["kospi"]), "oi": r["oi"], "chg": r["chg"],
                           "share_pct": round(r["share"] * 100)} for s in ("call", "put") for r in p["sides"][s]["highlights"]],
            "foreign_position": {s: {"foreign_qty": p["sides"][s]["foreign"], "oi_chg": p["sides"][s]["oi_chg"],
                                     "P1": p["sides"][s]["class"]} for s in ("call", "put")},
            "signals": {"O7": [round(k * m["ratio"]) for k in p["vol_trades"]],
                        "O8": p["band"] and {"low": round(p["band"]["lo"]), "high": round(p["band"]["hi"])}},
        }
    return {
        "date": st["date"], "is_futures_expiry": st["is_expiry"],
        "market": {"kospi": m["kospi"], "kospi200": m["kospi200"], "futures_close": m["fut_close"],
                   "kospi_per_k200": round(m["ratio"], 4)},
        "futures": {
            "cum_contracts": round(fs["cum_qty"]), "cum_amount_eok": round(fs["cum_amt"]),
            "avg_price": fs["avg"] and round(fs["avg"], 1), "avg_price_kospi": fs["avg_kospi"] and round(fs["avg_kospi"]),
            "avg_price_reliable": fs["avg_reliable"], "pnl_eok": fs["pnl_eok"] and round(fs["pnl_eok"]),
            "last3": {"contracts": round(fs["last3_qty"]), "amount_eok": round(fs["last3_amt"])},
            "today": {"contracts": round(fs["today_qty"]), "amount_eok": round(fs["today_amt"])},
            "from_peak_pct": round(fs["from_peak"] * 100, 1),
            "signals": {k: fs[k] for k in ("F1", "F2", "F3", "F4", "F5")},
        },
        "rollover": {"R1": st["roll"]["R1"], "R2": st["roll"]["R2"]},
        "options": prods,
        "cross": st["xs"],
        "quality": st["quality"],
        "rule_verdict": st["rule"],
        "history": st.get("history", {}),
    }


# ---------- 규칙 문장 (AI가 없거나 검사에서 떨어졌을 때) ----------
def rule_text(st):
    fs = st["fs"]
    head = f"외국인 선물 누적 {fs['F1']} {sg(fs['cum_qty'])} 계약 · 최근 3일 {fs['F3'].split('·')[0]}"
    avg_txt = "—" if fs["avg"] is None else f"{fs['avg']:.1f}"
    sec = {
        "futures": f"누적 {sg(fs['cum_qty'])} 계약({sg(fs['cum_amt'])}억) {fs['F1']}, 평균단가 {avg_txt} 대비 {fs['F2']}. "
                   f"최근 3일 {sg(fs['last3_qty'])} 계약, 당일 성격 {fs['F5']}.",
        "rollover": {"해당 없음": "만기 5거래일 전이 아니라 롤오버는 판정하지 않음.",
                     "미확인": "롤오버 판정에 필요한 월물별 미결이 미확인."}.get(
            st["roll"]["R1"], f"롤오버 {st['roll']['R1']}, 만기 충격 {st['roll']['R2']}."),
    }
    for key in NAMES:
        p = st["products"].get(key)
        if not p:
            sec[key] = "데이터 없음"
            continue
        parts = []
        for s in ("put", "call"):
            sd = p["sides"][s]
            if sd["walls"]:
                w = sd["walls"][0]
                parts.append(f"{SIDE[s]} 벽 {kstr(w['strike'])}({round(w['kospi']):,}) {'지지' if s == 'put' else '저항'}")
            else:
                pk = p["peaks"]["near_put" if s == "put" else "near_call"]
                if pk:
                    parts.append(f"{SIDE[s]} 미결 집중 {kstr(pk['strike'])}({round(pk['kospi']):,})")
            parts.append(f"{SIDE[s]} 외국인 {sd['class']}")
        sec[key] = " · ".join(parts) + "."
    x1 = st["xs"]["X1"]
    sec["cross"] = ("겹치는 벽: " + ", ".join(f"{SIDE[x['side']]} {x['kospi']:,}" for x in x1)) if x1 else "겹치는 벽 없음."
    return head, sec


# ---------- 화면용 report.json ----------
def board_rows(p, k200, ratio):
    if not p:
        return None
    by = {}
    for r in p["rows"]:
        by.setdefault(r["strike"], {})[r["side"]] = r
    rows, placed = [], False
    for k in sorted(by, reverse=True):
        if not placed and k < k200:
            rows.append(None)
            placed = True
        c, q = by[k].get("call", {}), by[k].get("put", {})
        rows.append([kstr(k), round(k * ratio), c.get("oi", 0), c.get("chg", 0), q.get("oi", 0), q.get("chg", 0),
                     bool(c.get("hot") or q.get("hot"))])
    if not placed:
        rows.append(None)
    return rows


def judge(side, cls, kospi):
    b = cls[len("혼합(우세: "):-1] if cls.startswith("혼합") else cls
    wall = f"{SIDE[side]} 벽 {kospi:,} {'지지' if side == 'put' else '저항'}"
    bet = "하락 대비" if side == "put" else "상승 베팅"
    return {"신규 매도": wall, "신규 매수": bet, "환매수": f"{SIDE[side]} 벽 약화", "전매도": f"{bet} 정리"}.get(
        b, f"{wall} / {bet}")


def compare_view(A, ai, rule, m):
    """로직(규칙 분석)과 AI 판단을 나란히 비교할 자료."""
    if not A:
        return None
    k_now = m["kospi"]

    def lv(xs, below):
        xs = [x for x in xs if (x["kospi"] <= k_now if below else x["kospi"] >= k_now)]
        return [{"kospi": x["kospi"], "why": x["why"]} for x in xs[:2]]
    logic = {"label": A["label"], "confidence": A["confidence"], "score": A["score"], "parts": A["parts"],
             "support": lv(A["support"], True), "resistance": lv(A["resistance"], False), "invalidation": A["invalidation"]}
    aiv = None
    if ai:
        kl = ai.get("key_levels") or {}
        aiv = {"label": ai["verdict"], "confidence": ai["confidence"], "reason": ai.get("confidence_reason", ""),
               "support": [{"kospi": x.get("kospi"), "why": x.get("source", "")} for x in (kl.get("support") or [])[:2]],
               "resistance": [{"kospi": x.get("kospi"), "why": x.get("source", "")} for x in (kl.get("resistance") or [])[:2]],
               "invalidation": ai.get("invalidation", ""), "why": (ai.get("vs_rule") or {}).get("why", "")}
    amap = {}
    for v in (ai or {}).get("strike_views") or []:
        side = "call" if str(v.get("side", "")).startswith("콜") or v.get("side") == "call" else "put"
        try:
            amap[(side, float(v.get("strike")))] = v
        except (TypeError, ValueError):
            pass
    rows, seen = [], set()
    for x in (A.get("strikes") or []) + (A.get("weekly_strikes") or []):
        key = (x["side"], float(x["strike"]))
        if key in seen:
            continue
        seen.add(key)
        lview = "몫 작음" if x["conf"] == "—" else ("매수" if x["act"].endswith("매수") else "매도")
        a = amap.get(key)
        aview = (a or {}).get("view") or ("—" if ai else None)
        same = None if not a or aview == "판단 보류" or lview == "몫 작음" else (aview == lview)
        rows.append({"side": x["side"], "strike": x["strike"], "kospi": x["kospi"], "weekly": x.get("product") == "weekly",
                     "logic": lview, "logic_act": x["act"], "logic_mean": x["mean"], "logic_conf": x["conf"], "x": x["x"],
                     "ai": aview, "ai_mean": (a or {}).get("meaning", ""), "ai_reason": (a or {}).get("reason", ""), "same": same})
    n = [r for r in rows if r["same"] is not None]
    return {"logic": logic, "ai": aiv, "same": bool(ai) and ai["verdict"] == A["label"], "strikes": rows,
            "agree": sum(1 for r in n if r["same"]), "total": len(n)}


def build(st, ai_ans, ai_err):
    m, fs = st["market"], st["fs"]
    head_rule, sec_rule = rule_text(st)
    use_ai = ai_ans is not None
    sections = dict(sec_rule)
    if use_ai:
        for k, v in (ai_ans.get("sections") or {}).items():
            if v:
                sections[k] = v
    mp = st["products"].get("monthly")
    # 레벨 지도
    pts = []
    if mp:
        pk = mp["peaks"]
        for key, kind, up in (("far_put", "put", 1), ("near_put", "put", 0), ("near_call", "call", 1), ("far_call", "call", 0)):
            r = pk.get(key)
            if not r or (key.startswith("far") and pk.get("near" + key[3:]) is r):
                continue
            is_wall = any(w is r for w in mp["sides"][kind]["walls"])
            near = key.startswith("near")
            name = f"{SIDE[kind]} 벽" if is_wall else f"{SIDE[kind]} 미결 {'집중' if near else '최대'}"
            pts.append({"v": round(r["kospi"]), "name": name, "kind": kind, "up": up})
    A = st.get("analysis")
    avg_k = (A or {}).get("book", {}).get("avg_kospi") if A else fs.get("avg_kospi")
    if avg_k:
        pts.append({"v": round(avg_k), "name": "외인 평단", "kind": "avg", "up": 1})
    if A:
        for x in (A.get("support") or []) + (A.get("targets") or []):
            if x["why"].startswith("외인 풋"):
                pts.append({"v": x["kospi"], "name": "풋 매도 " + x["why"].split()[-1], "kind": "put", "up": 0})
        for x in A.get("resistance") or []:
            if x["why"].startswith("외인 콜"):
                pts.append({"v": x["kospi"], "name": "콜 매도 " + x["why"].split()[-1], "kind": "call", "up": 1})
    pts.append({"v": round(m["kospi"]), "name": "현재", "kind": "now", "up": 0})
    seen, uniq = set(), []
    for p in sorted(pts, key=lambda p: p["v"]):
        if (p["v"], p["kind"]) not in seen:
            seen.add((p["v"], p["kind"]))
            uniq.append(p)
    band = None
    if mp:
        if mp["band"]:
            band = {"lo": round(mp["band"]["lo"]), "hi": round(mp["band"]["hi"]), "confirmed": True}
        elif mp["peaks"]["near_put"] and mp["peaks"]["near_call"]:
            band = {"lo": round(mp["peaks"]["near_put"]["kospi"]), "hi": round(mp["peaks"]["near_call"]["kospi"]), "confirmed": False}
    # 미결 증가 표
    inc = []
    if mp:
        for s in ("put", "call"):
            for r in mp["sides"][s]["highlights"]:
                pos_, jd = mp["sides"][s]["class"], judge(s, mp["sides"][s]["class"], round(r["kospi"]))
                ao = ((A or {}).get("options") or {}).get(s)
                if ao:
                    kv = round(r["kospi"])
                    if r["strike"] in ao.get("sold", []):
                        pos_ = "매도 추정"
                        jd = (f"풋 매도 · {kv:,} 위 회복 베팅" if kv > m["kospi"] else f"풋 매도 · {kv:,} 지지") if s == "put" else (
                            f"콜 매도 · {kv:,} 저항" if kv > m["kospi"] else f"콜 매도 · 현재가 아래")
                    elif r["strike"] in ao.get("bought", []):
                        pos_ = "매수 추정"
                        jd = "하락 보험" if s == "put" else f"{kv:,} 위 상승 베팅"
                    else:
                        pos_ = "주체 미상"
                        jd = "외인 수급과 연결 안 됨"
                inc.append({"label": f"{SIDE[s]} {kstr(r['strike'])} · {round(r['kospi']):,}", "oi": r["oi"], "chg": r["chg"],
                            "position": pos_, "judge": jd, "vol": r["strike"] in mp["vol_trades"]})
        inc.sort(key=lambda x: -x["chg"])
    walls_txt = []
    if mp:
        for s in ("put", "call"):
            for w in mp["sides"][s]["walls"]:
                walls_txt.append(f"{SIDE[s]} {round(w['kospi']):,}")
    levels = []
    if use_ai:
        kl = ai_ans.get("key_levels") or {}
        for lab, key in (("지지", "support"), ("저항", "resistance")):
            for x in kl.get(key) or []:
                levels.append([lab, f"{x.get('kospi'):,} · {x.get('source', '')}" if isinstance(x.get("kospi"), (int, float)) else str(x)])
        levels.append(["무효화", ai_ans.get("invalidation", "")])
    elif A:
        sup = [x for x in A["support"] if x["kospi"] <= m["kospi"]][:2]
        res = [x for x in A["resistance"] if x["kospi"] >= m["kospi"]][:2]
        for x in sup:
            levels.append(["지지", f"{x['kospi']:,} · {x['why']}"])
        for x in res:
            levels.append(["저항", f"{x['kospi']:,} · {x['why']}"])
        levels.append(["무효화", A["invalidation"]])
    else:
        if fs.get("avg_kospi"):
            levels.append(["평균단가", f"{round(fs['avg_kospi']):,}"])
    if not A or use_ai:
        levels.insert(min(1, len(levels)), ["벽", ", ".join(walls_txt) if walls_txt else "확인된 벽 없음"])
    if A and A.get("series"):
        series = [{"d": md(x["d"]), "amt": x["amt"], "cum": x["cum"], "pos": x["pos"], "exp": x["exp"]} for x in A["series"]]
    else:
        series = [{"d": md(s["date"]), "amt": round(s["amt"]), "cum": round(s["cum_amt"])} for s in fs["series"]]
    rule = st["rule"]
    rep = {
        "asof": st["date"], "generated_at": st.get("generated_at"), "sample": st.get("sample", False),
        "is_expiry": st["is_expiry"],
        "headline": ((ai_ans.get("headline") if use_ai and len(ai_ans.get("headline") or "") <= 34 else None)
                     or (A and A["headline"]) or head_rule),
        "analysis": A and {k_: A[k_] for k_ in ("label", "confidence", "score", "parts", "paragraphs", "support",
                                                 "resistance", "invalidation", "targets", "book", "roll", "options", "chg_pct",
                                                 "strikes", "weekly_strikes", "cycle", "delta", "oi_map", "brief") if k_ in A},
        "market": {"kospi": m["kospi"], "kospi200": m["kospi200"], "futures": m["fut_close"], "ratio": m["ratio"]},
        "futures": {
            "window": [series[0]["d"], series[-1]["d"]], "series": series,
            "peak": {"d": md(fs["peak"]["date"]), "cum": round(fs["peak"]["cum_amt"])},
            "cum_qty": round(fs["cum_qty"]), "cum_amt": round(fs["cum_amt"]),
            "avg": fs["avg"] and round(fs["avg"], 1), "avg_kospi": fs["avg_kospi"] and round(fs["avg_kospi"]),
            "avg_reliable": fs["avg_reliable"], "gap": fs["gap"] and round(fs["gap"], 1),
            "pnl": fs["pnl_eok"] and round(fs["pnl_eok"]),
            "last3_qty": round(fs["last3_qty"]), "last3_amt": round(fs["last3_amt"]),
            "today_qty": round(fs["today_qty"]), "today_amt": round(fs["today_amt"]),
        },
        "verdict": {
            "ai": {"label": ai_ans["verdict"], "confidence": ai_ans["confidence"],
                   "text": ai_ans.get("confidence_reason", "")} if use_ai else None,
            "ai_error": ai_err,
            "rule": rule,
            "same": (not use_ai) or ai_ans["verdict"] == rule["label"],
            "levels": levels,
        },
        "compare": compare_view(A, ai_ans if use_ai else None, rule, m),
        "trader": (ai_ans.get("trader") if use_ai else None),
        "levels": uniq, "band": band,
        "options": {
            "products": [{"key": k, "name": st["product_names"].get(k, NAMES[k]),
                          "basis": (st["products"].get(k) or {}).get("basis"),
                          "rows": board_rows(st["products"].get(k), m["kospi200"], m["ratio"]),
                          "pos": ({s: {"foreign": st["products"][k]["sides"][s]["foreign"],
                                       "oi_chg": st["products"][k]["sides"][s]["oi_chg"],
                                       "class": (((A or {}).get("options") or {}).get(s) or {}).get("kind")
                                       if (k == "monthly" and A) else st["products"][k]["sides"][s]["class"]} for s in ("call", "put")}
                                  if st["products"].get(k) else None)} for k in NAMES],
            "increases": inc,
            "last_known": st.get("foreign_last_known"),
        },
        "sections": sections,
        "quality": st["quality"],
        "hit": st.get("hit"),
    }
    ks = set()
    for x in ((A or {}).get("oi_map") or []) + ((A or {}).get("strikes") or []) + ((A or {}).get("weekly_strikes") or []):
        ks.add(float(x["strike"]))
    for p_ in rep["options"]["products"]:
        for r in p_["rows"] or []:
            if r:
                try:
                    ks.add(float(str(r[0]).replace(",", "")))
                except ValueError:
                    pass
    if ks:
        fx = lambda o: with_kospi(o, ks, m["ratio"])
        rep["trader"] = fx(rep["trader"])
        if rep["analysis"]:
            for k_ in ("paragraphs", "parts", "brief", "invalidation"):
                if k_ in rep["analysis"]:
                    rep["analysis"][k_] = fx(rep["analysis"][k_])
        if rep["verdict"]["ai"]:
            rep["verdict"]["ai"]["text"] = fx(rep["verdict"]["ai"]["text"])
        rep["sections"] = fx(rep["sections"])
        if rep.get("compare"):
            rep["compare"] = fx(rep["compare"])
    return rep


_KRE = re.compile(r"(?<![\d,.+\-−(])(\d{3}(?:\.5)?)(?![\d.,(]|\s*(?:계약|억|p|%|배|점|일|원|만|건))")


def with_kospi(o, ks, ratio):
    """문장 속 행사가(850·900 같은) 뒤에 괄호로 코스피 환산값을 붙인다. 이미 괄호가 있으면 그대로 둔다."""
    if isinstance(o, str):
        def rp(mt):
            v = float(mt.group(1))
            return f"{mt.group(1)}({round(v * ratio):,})" if v in ks else mt.group(1)
        return _KRE.sub(rp, o)
    if isinstance(o, list):
        return [with_kospi(x, ks, ratio) for x in o]
    if isinstance(o, tuple):
        return tuple(with_kospi(x, ks, ratio) for x in o)
    if isinstance(o, dict):
        return {k: (v if k in ("call", "side", "label", "kind") else with_kospi(v, ks, ratio)) for k, v in o.items()}
    return o
