"""실행 진입점.

  python -m app.main            장 마감 후 정규 실행 (깃허브 자동 실행이 부르는 것)
  python -m app.main --sample   키 없이 12/10 샘플로 화면 만들기
  python -m app.main --probe    각 API 응답 원본을 data/probe/에 저장 (처음 설정 확인용)
"""
import argparse
import datetime as dt
import json
import sys
import traceback
from zoneinfo import ZoneInfo

from . import ai, calc, collect, report, sample, store
from . import analyst
from .clients import KRXClient, LSClient
from .settings import CFG, DATA, DOCS, ROOT, env, load_dotenv

R = CFG["rules"]
HOL = set(CFG["holidays"])
KST = ZoneInfo("Asia/Seoul")


def now_kst():
    return dt.datetime.now(KST)


def write_report(rep):
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- 샘플
def run_sample():
    rows = sample.daily_rows()
    fs = calc.futures_stats(rows, R)
    k200, kospi = 823.90, 5351
    ratio = kospi / k200
    mp = calc.options_product(sample.option_rows(), k200, ratio, {"call": None, "put": None}, R, basis="합계 기준")
    products = {"monthly": mp, "weekly_thu": None, "weekly_mon": None}
    xs = calc.cross(products, R)
    unconfirmed = ["외국인 옵션 방향", "롤오버", "위클리 옵션"]
    st = {
        "date": "20261210", "is_expiry": True, "sample": True, "generated_at": now_kst().isoformat(timespec="minutes"),
        "market": {"kospi": kospi, "kospi200": k200, "fut_close": 827.25, "ratio": ratio},
        "fs": fs, "roll": {"R1": "미확인", "R2": "미확인"}, "products": products,
        "product_names": {"monthly": "월물 1월", "weekly_thu": "위클리 목", "weekly_mon": "위클리 월"},
        "foreign_last_known": "12/8 · 콜 −386 · 풋 −651 (월물·위클리 합계)",
        "xs": xs, "quality": {"Q1": "주의", "unconfirmed": unconfirmed, "confidence_cap": "보통", "notes": []},
        "hit": None,
    }
    st["rule"] = calc.rule_verdict(fs, products, k200, xs, st["quality"]["Q1"])
    analysis = None
    pk = report.packet(st)
    if analysis and (pk.get("options") or {}).get("monthly"):
        for side_ in ("call", "put"):
            ao = analysis["options"][side_]
            pk["options"]["monthly"]["foreign_position"][side_]["P1"] = (
                f"{ao['kind']} (외인 순매수 {ao['q']}계약·프리미엄 {ao['a']}억, 매도 추정 {ao['sold']}, 매수 추정 {ao['bought']})")
    if analysis:
        pk["analyst"] = {k_: analysis.get(k_) for k_ in ("label", "confidence", "score", "parts", "support", "resistance",
                                                         "invalidation", "targets", "book", "options", "delta")}
        pk["analyst"]["strikes"] = [{k_: x.get(k_) for k_ in ("product", "side", "strike", "kospi", "oi", "chg", "x", "cum", "share", "act", "mean", "conf", "delta")}
                                    for x in (analysis.get("strikes") or []) + (analysis.get("weekly_strikes") or [])]
        pk["analyst"]["oi_concentration"] = [{k_: x[k_] for k_ in ("side", "strike", "kospi", "oi", "fx", "share", "who", "mean")}
                                             for x in analyst.oi_reads(analysis.get("oi_map") or [], 4)]
        cy_ = analysis.get("cycle") or {}
        pk["analyst"]["option_cycle"] = {k_: cy_.get(k_) for k_ in ("start", "now", "prev_start", "prev_end", "prev", "daily")}
    ans, errs = ai.check(json.loads(json.dumps(sample.AI_SAMPLE)), pk, "낮음")
    rep = report.build(st, ans, errs or None)
    write_report(rep)
    print("샘플 report.json 작성 완료:", DOCS / "report.json")
    print("규칙 판정:", st["rule"], "/ AI 검사:", "통과" if ans else errs)


# ---------------------------------------------------------------- 점검
def summarize(name, res, krx_filter=False):
    """실행 기록에서 응답 구조를 볼 수 있게 필드 이름과 앞뒤 몇 줄만 찍는다. 키·토큰은 응답에 없다."""
    def show(rows, label):
        rows = rows or []
        print(f"  [{name}] {label}: {len(rows)}행")
        for r in rows[:2] + rows[-1:]:
            print("   ", json.dumps(r, ensure_ascii=False)[:700])
    if isinstance(res, list):
        if krx_filter:
            pick = [r for r in res if "코스피200" in (str(r.get("ISU_NM", "")) + str(r.get("IDX_NM", ""))).replace(" ", "")] or res[:3]
            show(pick[:6] + [r for r in pick if "위클리" in str(r.get("ISU_NM", "")) or "위클리" in str(r.get("PROD_NM", ""))][:3], "코스피200 일부")
            print("    상품명 종류:", sorted({str(r.get("PROD_NM", "")) for r in res})[:40])
        else:
            show(res, "목록")
        return
    for k, v in (res or {}).items():
        if isinstance(v, list):
            show(v, k)
        elif isinstance(v, dict):
            print(f"  [{name}] {k}:", json.dumps(v, ensure_ascii=False)[:500])


def run_hist():
    """과거 3개월 외국인 선물·옵션 일별 순매수와 KRX 선물 월물별 미결을 실행 기록에 찍는다."""
    load_dotenv()
    ls = LSClient(env("LS_APP_KEY", True), env("LS_APP_SECRET", True), CFG["ls"])
    today = now_kst().date()
    frm = calc.ds(today - dt.timedelta(days=100))
    for kind in ("futures", "call", "put"):
        try:
            res = collect.fetch_investor(ls, kind, frm, calc.ds(today))
            rows = res.get("t1665OutBlock1") or []
            print(f"[hist {kind}] {res.get('t1665OutBlock')} {len(rows)}행")
            print("  " + " ".join(f"{r.get('date')}:{r.get('sv_17')}/{r.get('sa_17')}/{r.get('jisu')}" for r in rows))
        except Exception as e:  # noqa: BLE001
            print(f"[hist {kind}] 실패 {e}")
    key = env("KRX_API_KEY")
    if key:
        krx = KRXClient(key, CFG["krx"])
        d = today
        for _ in range(9):
            d = calc.prev_trading(d, HOL)
            try:
                rows = krx.get("futures", calc.ds(d))
                k = [r for r in rows if str(r.get("PROD_NM")) == "코스피200 선물" and r.get("MKT_NM") == "정규"]
                print(f"[krx fut {calc.ds(d)}] " + " | ".join(f"{r['ISU_CD']} {r['ISU_NM']} 종가{r.get('TDD_CLSPRC')} 정산{r.get('SETL_PRC')} 미결{r.get('ACC_OPNINT_QTY')} 거래{r.get('ACC_TRDVOL')}" for r in k))
            except Exception as e:  # noqa: BLE001
                print("[krx fut] 실패", e)


def run_probe():
    load_dotenv()
    out = DATA / "probe"
    out.mkdir(parents=True, exist_ok=True)
    ls = LSClient(env("LS_APP_KEY", True), env("LS_APP_SECRET", True), CFG["ls"])
    today = now_kst().date()
    start = today - dt.timedelta(days=10)
    jobs = [("t8432_futures_master", lambda: collect.fetch_futures_master(ls)),
            ("t1514_kospi", lambda: collect.fetch_index(ls, CFG["ls"]["index_upcode"]["kospi"], 5)),
            ("t1514_kospi200", lambda: collect.fetch_index(ls, CFG["ls"]["index_upcode"]["kospi200"], 5))]
    for kind in ("futures", "call", "put"):
        jobs.append((f"t1665_{kind}", lambda k=kind: collect.fetch_investor(ls, k, calc.ds(start), calc.ds(today))))
    for name, fn in jobs:
        try:
            res = fn()
            (out / f"{name}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
            print("저장:", name)
            summarize(name, res)
        except Exception as e:  # noqa: BLE001
            print("실패:", name, e)
    try:
        near, nxt, ym = collect.pick_futures_codes(json.loads((out / "t8432_futures_master.json").read_text(encoding="utf-8")))
        res = collect.fetch_fut_chart(ls, near, calc.ds(start), calc.ds(today))
        print("근월물", near, "차월물", nxt, ym)
        (out / "t8416_near.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        summarize("t8416_near", res)
    except Exception as e:  # noqa: BLE001
        print("실패: 선물 일봉", e)
    oym = option_month(today)
    for g in ("", "W", "M", "G"):
        try:
            res = collect.fetch_board(ls, oym, g)
            (out / f"t2301_{oym}_{g or 'blank'}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
            summarize(f"t2301_{oym}_{g or 'blank'}", res)
        except Exception as e:  # noqa: BLE001
            print("실패: t2301", g or "blank", e)
    key = env("KRX_API_KEY")
    if key:
        krx = KRXClient(key, CFG["krx"])
        day = calc.ds(calc.prev_trading(today, HOL))
        for k in ("futures", "options", "index"):
            try:
                res = krx.get(k, day)
                (out / f"krx_{k}_{day}.json").write_text(json.dumps(res[:300], ensure_ascii=False, indent=1), encoding="utf-8")
                print("저장: krx", k, len(res), "행")
                summarize(f"krx_{k}", res, krx_filter=True)
            except Exception as e:  # noqa: BLE001
                print("실패: krx", k, e)
    # 추가 확인: t1665 시장 구분 조합, t2101 현재가, 위클리 조회 방식
    try:
        near, nxt, ym = collect.pick_futures_codes(collect.fetch_futures_master(ls))
    except Exception as e:  # noqa: BLE001
        near = ""
        print("실패: 선물 마스터", e)
    for mk, up in (("4", "900"), ("5", "700"), ("5", "800"), ("6", "700"), ("6", "800"), ("7", "700"), ("7", "800"), ("4", "700"), ("4", "800"), ("8", "700")):
        try:
            body = {"t1665InBlock": {"market": mk, "upcode": up, "gubun2": "1", "gubun3": "1", "from_date": calc.ds(start), "to_date": calc.ds(today)}}
            res = ls.tr("investor", "t1665", body)
            r0 = (res.get("t1665OutBlock1") or [{}])[0]
            print(f"  [t1665 {mk}/{up}] {res.get('t1665OutBlock')} 첫줄 date={r0.get('date')} sv_08={r0.get('sv_08')} sv_17={r0.get('sv_17')} sa_17={r0.get('sa_17')} jisu={r0.get('jisu')}")
        except Exception as e:  # noqa: BLE001
            print(f"  [t1665 {mk}/{up}] 실패 {e}")
    for g2 in ("2", "3"):
        try:
            body = {"t1665InBlock": {"market": "5", "upcode": "900", "gubun2": g2, "gubun3": "1", "from_date": calc.ds(start), "to_date": calc.ds(today)}}
            res = ls.tr("investor", "t1665", body)
            r0 = (res.get("t1665OutBlock1") or [{}])[0]
            print(f"  [t1665 5/900 gubun2={g2}] date={r0.get('date')} sv_17={r0.get('sv_17')} sa_17={r0.get('sa_17')} sv_08={r0.get('sv_08')}")
        except Exception as e:  # noqa: BLE001
            print(f"  [t1665 gubun2={g2}] 실패 {e}")
    if near:
        try:
            summarize("t2101_near", ls.tr("fo_market", "t2101", {"t2101InBlock": {"focode": near}}))
        except Exception as e:  # noqa: BLE001
            print("실패: t2101", e)
        for tr in ("t8415", "t8416"):
            try:
                body = {f"{tr}InBlock": {"shcode": near, "ncnt": 1, "gubun": "2", "qrycnt": 5, "nday": "1", "sdate": calc.ds(start), "stime": "", "edate": calc.ds(today), "etime": "", "cts_date": "", "cts_time": "", "comp_yn": "N"}}
                summarize(tr, ls.tr("fo_chart", tr, body))
            except Exception as e:  # noqa: BLE001
                print("실패:", tr, e)
    for ym2, g in (("202612", "W"), ("", "W"), ("202612", "")):
        try:
            res = collect.fetch_board(ls, ym2, g)
            print(f"  [t2301 {ym2 or 'blank'}/{g or 'blank'}] 콜 {len(res.get('t2301OutBlock1') or [])}행, 첫 코드 {(res.get('t2301OutBlock1') or [{}])[0].get('optcode')}")
        except Exception as e:  # noqa: BLE001
            print("실패: t2301", ym2, g, e)
    print("\n끝. data/probe 폴더의 파일을 열어 config.json의 '확인필요' 값을 맞춰 주세요. 이 파일들에는 키가 들어 있지 않아요.")


def option_month(day):
    st = calc.second_thursday(day.year, day.month, HOL)
    if day > st:
        y, m = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
        return f"{y}{m:02d}"
    return f"{day.year}{day.month:02d}"


def get_roll(krx, expiry):
    """직전 만기 주간(만기 포함 6거래일) KRX 선물 미결로 롤오버 정보를 만들고 data/rolls.json에 남긴다."""
    path = DATA / "rolls.json"
    cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    key = calc.ds(expiry)
    if key in cache:
        return cache[key]
    if not krx:
        return None
    days, d = [expiry], expiry
    for _ in range(5):
        d = calc.prev_trading(d, HOL)
        days.insert(0, d)
    last = collect.krx_contracts(krx.get("futures", key))
    if not last:
        return None
    exp_ym = last[0]["ym"]
    out = []
    for day in days:
        cs = collect.krx_contracts(krx.get("futures", calc.ds(day)))
        near = next((c for c in cs if c["ym"] == exp_ym), None)
        nxt = next((c for c in cs if c["ym"] > exp_ym), None)
        out.append({"date": calc.ds(day), "near": near, "next": nxt})
    info = analyst.roll_info(out)
    if info:
        cache[key] = info
        DATA.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return info


# ---------------------------------------------------------------- 정규 실행
def run(date_arg=None):
    load_dotenv()
    today = calc.d(date_arg) if date_arg else now_kst().date()
    if not calc.is_trading(today, HOL):
        print("휴장일이라 실행하지 않아요:", today)
        return
    ls = LSClient(env("LS_APP_KEY", True), env("LS_APP_SECRET", True), CFG["ls"])
    krx_key = env("KRX_API_KEY")
    unconfirmed, notes = [], []

    start, expiry = calc.window(today, HOL)
    sdate, edate = calc.ds(start), calc.ds(today)
    near, nxt, near_ym = collect.pick_futures_codes(collect.fetch_futures_master(ls), CFG["ls"]["futures_code_override"])
    idx = {}
    for name, code in CFG["ls"]["index_upcode"].items():
        idx[name] = collect.parse_index(collect.fetch_index(ls, code, 120))
    if edate not in idx["kospi"]:
        print("오늘 지수 마감 자료가 없어 휴장으로 보고 실행하지 않아요:", edate)
        return
    prev_expiry = start - dt.timedelta(days=1)
    while not calc.is_trading(prev_expiry, HOL):
        prev_expiry -= dt.timedelta(days=1)
    prev_start = calc.window(prev_expiry, HOL)[0]
    inv = {}
    for kind in ("futures", "call", "put"):
        try:
            inv[kind] = collect.parse_investor(collect.fetch_investor(ls, kind, calc.ds(prev_start), edate), CFG["ls"]["investor"])
        except Exception as e:  # noqa: BLE001
            inv[kind] = {}
            unconfirmed.append({"futures": "외국인 선물 수급", "call": "외국인 콜 수급", "put": "외국인 풋 수급"}[kind])
            notes.append(f"{kind} 투자자 조회 실패: {e}")
    krx = KRXClient(krx_key, CFG["krx"]) if krx_key else None
    saved = {r["date"]: r for r in store.load_daily()}
    near_chart, next_chart = {}, {}
    for dd in sorted(k for k in idx["kospi"] if sdate <= k <= edate):
        o = saved.get(dd)
        if dd != edate and o and o.get("fut_code") == near and o.get("fut_close") and o.get("fut_oi"):
            near_chart[dd] = {"close": o["fut_close"], "oi": o.get("fut_oi"), "volume": 1}
            next_chart[dd] = {"oi": o.get("next_oi")}
            continue
        got = {}
        if krx:
            try:
                got = collect.krx_futures(krx.get("futures", dd))
            except Exception as e:  # noqa: BLE001
                notes.append(f"KRX 선물 {dd} 조회 실패: {e}")
        if near in got:
            near_chart[dd] = got[near]
            next_chart[dd] = got.get(nxt) or {}
        elif o and o.get("fut_code") == near and o.get("fut_close") and o.get("fut_oi"):
            near_chart[dd] = {"close": o["fut_close"], "oi": o.get("fut_oi"), "volume": 1}  # 저장해 둔 확정값
            next_chart[dd] = {"oi": o.get("next_oi")}
        elif dd == edate:
            # KRX 확정값은 다음 날 아침에 올라온다. 장 마감 직후에는 외국인 수급 응답에 담긴 선물 종가를 쓰고 미결은 비워 둔다
            near_chart[dd] = {"close": (inv["futures"].get(dd) or {}).get("price"), "oi": None, "volume": 1}
            notes.append("오늘 선물 미결제약정은 KRX 확정 전이라 내일 채워짐")
    if edate not in near_chart or not near_chart[edate].get("close"):
        raise SystemExit("오늘 근월물 종가를 받지 못했어요.")

    mult = R["multiplier"] / 1e8
    rows = []
    for dd in sorted(k for k in near_chart if sdate <= k <= edate):
        f, c, p = inv["futures"].get(dd, {}), inv["call"].get(dd, {}), inv["put"].get(dd, {})
        rows.append({"date": dd, "kospi": idx["kospi"].get(dd), "kospi200": idx["kospi200"].get(dd),
                     "fut_code": near, "fut_close": near_chart[dd]["close"], "fut_oi": near_chart[dd]["oi"],
                     "next_code": nxt, "next_oi": (next_chart.get(dd) or {}).get("oi"),
                     "f_fut_qty": f.get("qty"),
                     "f_fut_amt": f.get("amt_eok") if f.get("amt_eok") is not None else (
                         None if f.get("qty") is None else round(f["qty"] * near_chart[dd]["close"] * mult, 1)),
                     "f_call_qty": c.get("qty"), "f_call_amt": c.get("amt_eok"),
                     "f_put_qty": p.get("qty"), "f_put_amt": p.get("amt_eok"), "status": "정상"})
    if not rows or rows[-1]["date"] != edate:
        raise SystemExit("오늘 행을 만들지 못했어요. --probe로 응답을 확인해 주세요.")
    t = rows[-1]
    if not t["kospi"] or not t["kospi200"]:
        raise SystemExit("코스피·코스피200 종가를 받지 못했어요. config.json의 index_upcode를 확인해 주세요.")
    prev_cum = None
    old = {r["date"]: r for r in store.load_daily()}
    store.save_daily(rows)
    ratio = t["kospi"] / t["kospi200"]

    fs = calc.futures_stats(rows, R)
    q1 = "정상"
    if t["f_fut_qty"] is None and t["f_fut_amt"] is None:
        q1 = "검증 실패"
        notes.append("오늘 외국인 선물 순매수를 받지 못함")
    # 정합성: 매번 누적 구간 전체를 다시 받으므로, 어제 저장값과 다르면 원천 수정으로 보고 새 값을 쓰되 기록을 남긴다
    if len(rows) >= 2 and rows[-2]["date"] in old and old[rows[-2]["date"]].get("f_fut_qty") is not None:
        stored = sum((old.get(r["date"]) or {}).get("f_fut_qty") or 0 for r in rows[:-1])
        fresh = fs["series"][-2]["cum_qty"]
        if abs(stored - fresh) > 1:
            notes.append(f"지난 값이 원천에서 수정됨: 어제까지 누적 {stored:,.0f} → {fresh:,.0f}계약 (새 값 반영)")
        if abs(fresh + fs["series"][-1]["qty"] - fs["cum_qty"]) > 1:
            q1 = "검증 실패"
            notes.append("어제까지 누적 + 오늘 순매수 ≠ 오늘 누적")
    if calc.outlier(rows, R):
        notes.append("오늘 외국인 선물 순매수가 최근 60일 대비 이상치")
    cum_before = None
    k = R["rollover_days"] + 1
    if len(rows) > k:
        cum_before = sum(r.get("f_fut_qty") or 0 for r in rows[:-k])
    roll = calc.rollover(rows, today, expiry, cum_before, R, HOL)
    if roll["R1"] == "미확인":
        unconfirmed.append("롤오버")

    # 옵션
    foreign = {"call": t["f_call_qty"], "put": t["f_put_qty"]}
    if foreign["call"] is None or foreign["put"] is None:
        unconfirmed.append("외국인 옵션 방향")
    oym = option_month(today)
    products, names = {}, {"monthly": f"월물 {int(oym[4:])}월", "weekly_thu": "위클리 목", "weekly_mon": "위클리 월"}
    # LS 전광판은 '지금' 값이라, 그날 장 마감(15:45) 이후 같은 날 안에 돌 때만 그날 값이다.
    # 그 밖(지난 날짜 다시 만들기, 다음 날 아침·장중 실행)에는 KRX 그날 확정값을 쓴다.
    nk = now_kst()
    past = not (nk.date() == today and nk.hour * 60 + nk.minute >= 15 * 60 + 45)
    try:
        if past and krx:
            k1 = collect.pick_series(collect.krx_option_rows(krx.get("options", edate), CFG["krx"]), "monthly", oym)[0]
            k0 = collect.pick_series(collect.krx_option_rows(krx.get("options", calc.ds(calc.prev_trading(today, HOL))), CFG["krx"]), "monthly", oym)[0]
            if not k1:
                # 아직 KRX 확정값이 안 올라왔으면 리포트를 쓰지 않고 끝낸다 → 다음 예약 실행이 다시 채운다
                print(f"KRX에 {edate} 월물 확정값이 아직 없어 다음 실행으로 미뤄요")
                raise SystemExit(0)
            prev_oi = {(r["side"], r["strike"]): r["oi"] for r in k0}
            mrows = [{"side": r["side"], "strike": r["strike"], "kospi": r["strike"] * ratio, "oi": r["oi"],
                      "chg": r["oi"] - prev_oi.get((r["side"], r["strike"]), r["oi"]), "volume": r["volume"],
                      "price": r.get("close"), "code": "", "delta": None, "iv": None} for r in k1]
            src = "KRX"
        else:
            mrows = collect.parse_board(collect.fetch_board(ls, oym, CFG["ls"]["option_board"]["monthly_gubun"]))
            src = "LS"
        store.save_options(edate, "monthly", src, mrows)
        products["monthly"] = calc.options_product(mrows, t["kospi200"], ratio, foreign, R, basis="합계 기준")
    except Exception as e:  # noqa: BLE001
        if past and krx:
            # 지난 날짜를 KRX 없이 만들면 옵션이 빠진 리포트가 좋은 리포트를 덮어쓴다 → 쓰지 않고 다음 실행으로 미룬다
            print(f"KRX 옵션 조회 실패({e}) → {edate} 리포트는 다음 실행으로 미뤄요")
            raise SystemExit(0)
        products["monthly"] = None
        unconfirmed.append("월물 옵션")
        notes.append(f"옵션전광판 실패: {e}")
    krx_prev = None
    if krx:
        d1 = today
        try:
            r1 = collect.krx_option_rows(krx.get("options", calc.ds(d1)), CFG["krx"])
            if not r1:  # 장 마감 직후에는 오늘 자료가 아직 없음 → 전일 확정값
                d1 = calc.prev_trading(today, HOL)
                r1 = collect.krx_option_rows(krx.get("options", calc.ds(d1)), CFG["krx"])
            d2 = calc.prev_trading(d1, HOL)
            r2 = collect.krx_option_rows(krx.get("options", calc.ds(d2)), CFG["krx"])
            krx_prev = (d1, r1, r2)
        except Exception as e:  # noqa: BLE001
            notes.append(f"KRX 옵션 조회 실패: {e}")
    else:
        notes.append("KRX_API_KEY 없음: 미결 확정값 검증과 위클리 보완을 건너뜀")
    for key, gkey in (("weekly_thu", "weekly_thu_gubun"), ("weekly_mon", "weekly_mon_gubun")):
        g = CFG["ls"]["option_board"][gkey]
        products[key] = None
        try:
            if g:
                wr = collect.parse_board(collect.fetch_board(ls, oym, g))
                store.save_options(edate, key, "LS", wr)
                products[key] = calc.options_product(wr, t["kospi200"], ratio, foreign, R, basis="합계 기준")
            elif krx_prev:
                d1, r1, r2 = krx_prev
                cur, ser = collect.pick_series(r1, key)
                prev_oi = {(r["side"], r["strike"]): r["oi"] for r in r2 if r["product"] == key and r["series"] == ser}
                wr = [dict(r, chg=r["oi"] - prev_oi.get((r["side"], r["strike"]), r["oi"])) for r in cur]
                if wr:
                    store.save_options(calc.ds(d1), key, "KRX", wr)
                    products[key] = calc.options_product(wr, t["kospi200"], ratio, {"call": None, "put": None}, R,
                                                         basis="KRX 확정")
                    names[key] += f" ({calc.ds(d1)[4:6]}/{calc.ds(d1)[6:]} 기준)"
        except Exception as e:  # noqa: BLE001
            notes.append(f"{names[key]} 실패: {e}")
        if not products[key]:
            unconfirmed.append(names[key])
    if krx_prev:  # 전일 LS 월물 미결을 KRX 확정값으로 검증
        d1, r1, _ = krx_prev
        ls_prev = {(r["side"], r["strike"]): r["oi"] for r in store.load_options(calc.ds(d1)) if r["product"] == "monthly"}
        kx = {(r["side"], r["strike"]): r["oi"] for r in collect.pick_series(r1, "monthly", oym)[0]}
        diff = [k for k in ls_prev if k in kx and abs(ls_prev[k] - kx[k]) > 0]
        if diff:
            notes.append(f"전일 월물 미결 {len(diff)}개 행사가가 KRX 확정값과 다름 → KRX 값으로 고침")
            fixed = [{"side": s, "strike": k, "kospi": None, "oi": v, "chg": None, "volume": None} for (s, k), v in kx.items()]
            store.save_options(calc.ds(d1), "monthly", "KRX", fixed)

    xs = calc.cross(products, R)
    if q1 != "검증 실패" and (unconfirmed or notes):
        q1 = "주의"
    quality = {"Q1": q1, "unconfirmed": unconfirmed, "notes": notes,
               "confidence_cap": ai.confidence_cap(unconfirmed, q1 == "검증 실패")}
    rule = calc.rule_verdict(fs, products, t["kospi200"], xs, q1)

    # 펀드매니저식 분석: 직전 만기 이전 3개월 수급까지 이어 붙여 잔고·평단·평잔을 추정하고 옵션 수급을 행사가에 연결
    analysis = None
    try:
        flow = []
        for dd in sorted(inv["futures"]):
            if calc.ds(prev_start) <= dd <= edate:
                fv = inv["futures"][dd]
                flow.append({"date": dd, "qty": fv.get("qty"), "amt": fv.get("amt_eok"),
                             "close": (near_chart.get(dd) or {}).get("close") or fv.get("price"),
                             "k200": idx["kospi200"].get(dd)})
        roll_prev = get_roll(krx, prev_expiry)
        bk = analyst.book(flow, {calc.ds(prev_expiry)}, {calc.ds(prev_expiry): roll_prev} if roll_prev else {})
        fr = analyst.futures_read(bk, flow, ratio, t["kospi"], t["kospi200"], t["fut_close"], sdate, R)
        board = [dict(r) for r in (locals().get("mrows") or [])
                 if abs(r["strike"] / t["kospi200"] - 1) <= 0.12]
        opt, opt5 = {}, {}
        recent = sorted(d_ for d_ in inv["call"] if d_ <= edate)[-5:]
        for side in ("call", "put"):
            cv = inv[side].get(edate, {})
            opt[side] = analyst.side_read(side, cv.get("qty"), cv.get("amt_eok"), board, t["kospi200"], ratio)
            opt5[side] = {"q": sum(inv[side][d_].get("qty") or 0 for d_ in recent),
                          "a": sum(inv[side][d_].get("amt_eok") or 0 for d_ in recent),
                          "days": [{"d": d_, "q": inv[side][d_].get("qty"), "a": inv[side][d_].get("amt_eok")} for d_ in recent]}
        # 행사가별 외인 배분: 월물(LS 당일) + 가장 가까운 위클리(LS 당일, 구분 W)
        alloc_rows = {"call": [], "put": []}
        for r in board:
            alloc_rows[r["side"]].append(dict(r, product="monthly"))
        try:
            if past:
                raise RuntimeError("지난 날짜는 위클리 당일 전광판이 없어 건너뜀")
            wls = collect.parse_board(collect.fetch_board(ls, "", "W"))
            for r in wls:
                if abs(r["strike"] / t["kospi200"] - 1) <= 0.12:
                    alloc_rows[r["side"]].append(dict(r, product="weekly"))
        except Exception as e:  # noqa: BLE001
            notes.append(f"위클리 전광판 조회 실패: {e}")
        for side in ("call", "put"):
            cv = inv[side].get(edate, {})
            analyst.allocate(alloc_rows[side], cv.get("qty"), cv.get("amt_eok"))
        store.save_alloc(edate, [{"product": r["product"], "side": r["side"], "strike": r["strike"], "x": round(r["x"], 1),
                                  "chg": r.get("chg"), "volume": r.get("volume"), "price": r.get("price")}
                                 for side in ("call", "put") for r in alloc_rows[side] if abs(r["x"]) >= 0.5])
        # 옵션 만기 사이클: 직전 월물 옵션 만기 다음 날부터
        st_ = calc.second_thursday(today.year, today.month, HOL)
        if today > st_:
            ocs = st_ + dt.timedelta(days=1)
            pm = (today.year, today.month)
        else:
            py, pm_ = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
            ocs = calc.second_thursday(py, pm_, HOL) + dt.timedelta(days=1)
        pe = ocs - dt.timedelta(days=1)
        py2, pm2 = (pe.year - 1, 12) if pe.month == 1 else (pe.year, pe.month - 1)
        pcs = calc.second_thursday(py2, pm2, HOL) + dt.timedelta(days=1)
        cum = {}
        for r in store.load_alloc(calc.ds(ocs), edate):
            if r["product"] == "monthly":
                cum[(r["side"], r["strike"])] = cum.get((r["side"], r["strike"]), 0) + (r["x"] or 0)
        views = []
        for side in ("call", "put"):
            mon = [r for r in alloc_rows[side] if r["product"] == "monthly"]
            views += analyst.strike_views(mon, cum, ratio, t["kospi200"], top=8)
        views.sort(key=lambda v: -(max(v["chg"], 0) + abs(v["x"])))
        wk_views = []
        for side in ("call", "put"):
            wk = [r for r in alloc_rows[side] if r["product"] == "weekly"]
            wk_views += analyst.strike_views(wk, {}, ratio, t["kospi200"], top=3)
        opt_delta = analyst.option_delta(cum, board)

        def flow_sum(a_, b_):
            return {side: {"q": round(sum(inv[side][d_].get("qty") or 0 for d_ in inv[side] if a_ <= d_ <= b_)),
                           "a": round(sum(inv[side][d_].get("amt_eok") or 0 for d_ in inv[side] if a_ <= d_ <= b_)),
                           "days": len([d_ for d_ in inv[side] if a_ <= d_ <= b_])} for side in ("call", "put")}
        cycle = {"start": calc.ds(ocs), "now": flow_sum(calc.ds(ocs), edate),
                 "prev_start": calc.ds(pcs), "prev_end": calc.ds(pe), "prev": flow_sum(calc.ds(pcs), calc.ds(pe)),
                 "daily": [{"d": d_, "cq": inv["call"][d_].get("qty"), "ca": inv["call"][d_].get("amt_eok"),
                            "pq": (inv["put"].get(d_) or {}).get("qty"), "pa": (inv["put"].get(d_) or {}).get("amt_eok")}
                           for d_ in sorted(inv["call"]) if calc.ds(pcs) <= d_ <= edate]}
        kd = sorted(x for x in idx["kospi"] if x < edate)
        chg = (t["kospi"] / idx["kospi"][kd[-1]] - 1) * 100 if kd and idx["kospi"][kd[-1]] else None
        mkt = {"kospi": t["kospi"], "k200": t["kospi200"], "ratio": ratio, "chg_pct": chg}
        om = analyst.oi_map(board, cum, ratio, t["kospi"], t["kospi200"])
        ov = {"views": views, "weekly": wk_views, "opt_delta": opt_delta, "fut_pos": fr["pos"], "cycle": cycle, "oi_map": om}
        analysis = analyst.analyze(fr, opt, mkt, R, sdate, roll_prev, (products.get("monthly") or {}).get("peaks"), ov)
        cum = 0.0
        long_series = []
        for b in bk:
            cum += b["amt"] or 0
            long_series.append({"d": b["date"], "amt": round(b["amt"] or 0), "cum": round(cum), "pos": round(b["pos"]),
                                "exp": bool(b["expiry"])})
        analysis.update({
            "book": {"pos": round(fr["pos"]), "avg": fr["avg"] and round(fr["avg"], 1),
                     "avg_kospi": fr["avg_kospi"] and round(fr["avg_kospi"]), "pnl": fr["pnl"] and round(fr["pnl"]),
                     "avg_balance": round(fr["avg_balance"]), "raw_cum": round(fr["raw_cum"]),
                     "q5": round(fr["q5"]), "a5": round(fr["a5"]), "today": {"qty": fr["today"]["qty"], "amt": fr["today"]["amt"],
                                                                             "action": fr["today"]["action"]},
                     "expiry": fr["expiry"] and {k_: (round(v_, 3) if isinstance(v_, float) else v_) for k_, v_ in fr["expiry"]["expiry"].items()},
                     "expiry_date": fr["expiry"] and fr["expiry"]["date"], "start": calc.ds(prev_start)},
            "roll": roll_prev,
            "options": {side: {"q": opt[side]["q"], "a": opt[side]["a"], "kind": opt[side]["kind"],
                               "prem": opt[side]["prem"] and round(opt[side]["prem"], 1),
                               "strikes": [{"strike": r["strike"], "kospi": round(r["strike"] * ratio), "price": r.get("price"),
                                            "chg": r.get("chg")} for r in (opt[side]["walls"] or opt[side]["strikes"] or opt[side]["near"])],
                               "sold": [r["strike"] for r in opt[side]["sold"]], "bought": [r["strike"] for r in opt[side]["bought"]],
                               "q5": opt5[side]["q"], "a5": round(opt5[side]["a"]), "days": opt5[side]["days"]}
                        for side in ("call", "put")},
            "series": long_series, "chg_pct": chg and round(chg, 2),
            "strikes": views, "weekly_strikes": wk_views, "cycle": cycle, "oi_map": om,
            "delta": {"options": round(opt_delta), "futures": round(fr["pos"]), "total": round(opt_delta + fr["pos"])},
        })
        rule = {"score": analysis["score"], "label": analysis["label"]}
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        notes.append(f"분석 계산 실패: {e}")

    # 적중률: 지난 판정에 다음 날 등락 채우기
    vers = store.load_verdicts()
    kospi_by = {r["date"]: r.get("kospi") for r in store.load_daily()}
    dates = sorted(kospi_by)
    for v in vers:
        if v.get("next_pct") in (None, "") and v["date"] in dates:
            i = dates.index(v["date"])
            if i + 1 < len(dates) and kospi_by[v["date"]] and kospi_by[dates[i + 1]]:
                pct = (kospi_by[dates[i + 1]] / kospi_by[v["date"]] - 1) * 100
                v["next_pct"] = round(pct, 3)
                v["rule_hit"] = calc.hit(v["rule_label"], pct, R["hit_threshold_pct"])
                v["ai_hit"] = calc.hit(v.get("ai_label"), pct, R["hit_threshold_pct"])
    done = [v for v in vers if v.get("next_pct") not in (None, "")][-20:]

    def rate(k):
        xs_ = [str(v.get(k)) == "True" for v in done if str(v.get(k)) in ("True", "False")]
        return round(100 * sum(xs_) / len(xs_)) if len(xs_) >= 20 else None
    hit_info = {"rule": rate("rule_hit"), "ai": rate("ai_hit"), "n": len(done)}
    prev = [v for v in vers if v["date"] < edate][-1:]

    st = {"date": edate, "is_expiry": today == expiry, "generated_at": now_kst().isoformat(timespec="minutes"),
          "market": {"kospi": t["kospi"], "kospi200": t["kospi200"], "fut_close": t["fut_close"], "ratio": ratio},
          "fs": fs, "roll": roll, "products": products, "product_names": names, "xs": xs, "quality": quality,
          "rule": rule, "hit": hit_info, "analysis": analysis,
          "history": {"previous": [{"date": v["date"], "verdict": v.get("ai_label") or v["rule_label"],
                                    "evidence": (v.get("evidence") or "").split("|")} for v in prev],
                      "hit_rate_20d": hit_info}}

    # AI
    ans, ai_err = None, None
    pk = report.packet(st)
    if analysis and (pk.get("options") or {}).get("monthly"):
        for side_ in ("call", "put"):
            ao = analysis["options"][side_]
            pk["options"]["monthly"]["foreign_position"][side_]["P1"] = (
                f"{ao['kind']} (외인 순매수 {ao['q']}계약·프리미엄 {ao['a']}억, 매도 추정 {ao['sold']}, 매수 추정 {ao['bought']})")
    if analysis:
        pk["analyst"] = {k_: analysis.get(k_) for k_ in ("label", "confidence", "score", "parts", "support", "resistance",
                                                         "invalidation", "targets", "book", "options", "delta")}
        pk["analyst"]["strikes"] = [{k_: x.get(k_) for k_ in ("product", "side", "strike", "kospi", "oi", "chg", "x", "cum", "share", "act", "mean", "conf", "delta")}
                                    for x in (analysis.get("strikes") or []) + (analysis.get("weekly_strikes") or [])]
        pk["analyst"]["oi_concentration"] = [{k_: x[k_] for k_ in ("side", "strike", "kospi", "oi", "fx", "share", "who", "mean")}
                                             for x in analyst.oi_reads(analysis.get("oi_map") or [], 4)]
        cy_ = analysis.get("cycle") or {}
        pk["analyst"]["option_cycle"] = {k_: cy_.get(k_) for k_ in ("start", "now", "prev_start", "prev_end", "prev", "daily")}
    pkey = env("AI_API_KEY")
    if pkey and q1 != "검증 실패":
        provider = (env("AI_PROVIDER") or "").lower()
        # 키 모양으로 회사를 알아낸다: Claude 키는 sk-ant-로 시작, 그 밖의 sk- 키는 OpenAI
        if pkey.startswith("sk-ant-"):
            provider = "claude"
        elif provider in ("", "claude"):
            provider = "openai"
        model = env("AI_MODEL") or CFG["ai"]["default_model"][provider]
        system = (ROOT / CFG["ai"]["prompt_file"]).read_text(encoding="utf-8")
        for attempt in range(2):
            try:
                raw = ai.call(provider, pkey, model, system, pk,
                              CFG["ai"]["max_tokens"] * (4 if provider == "openai" else 1))
                ans, errs = ai.check(raw, pk, quality["confidence_cap"])
                if ans:
                    break
                ai_err = "검사 탈락: " + "; ".join(errs)
            except Exception as e:  # noqa: BLE001
                ai_err = f"AI 호출 실패: {e}"
    elif q1 == "검증 실패":
        ai_err = "검증 실패로 AI 판정을 막음"

    rep = report.build(st, ans, ai_err)
    write_report(rep)
    hist = DATA / "history"
    hist.mkdir(parents=True, exist_ok=True)
    (hist / f"{edate}.json").write_text(json.dumps({"packet": pk, "ai": ans, "ai_error": ai_err,
                                                    "prompt_version": CFG["ai"]["prompt_version"]},
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
    vers = [v for v in vers if v["date"] != edate] + [{
        "date": edate, "rule_label": rule["label"], "rule_score": rule["score"],
        "ai_label": ans and ans["verdict"], "ai_confidence": ans and ans["confidence"],
        "evidence": "|".join((ans or {}).get("evidence", [])), "prompt_version": CFG["ai"]["prompt_version"],
        "kospi": t["kospi"]}]
    store.save_verdicts(vers)
    print(f"완료 {edate}: 규칙 {rule['label']} / AI {ans['verdict'] if ans else '없음'} / 품질 {q1}")
    for n in notes:
        print(" -", n)


def last_closed_day():
    """지금(한국 시간) 기준으로 장 마감 자료가 나온 가장 최근 거래일.
    깃허브 예약 실행은 몇 시간씩 늦게 돌 수 있어서, 실행 시각이 아니라 이 날짜를 기준으로 리포트를 만든다."""
    now = now_kst()
    d = now.date()
    if now.hour * 60 + now.minute < 16 * 60 + 10:  # 파생 마감(15:45) 뒤 자료가 정리되는 16:10 전이면 전 거래일
        d -= dt.timedelta(days=1)
    while not calc.is_trading(d, HOL):
        d -= dt.timedelta(days=1)
    return d


def missing_days(target):
    """마지막으로 만든 리포트 다음 날부터 target까지 빠진 거래일(최대 10일)."""
    last = None
    try:
        last = calc.d(json.loads((DOCS / "report.json").read_text(encoding="utf-8")).get("asof", "")[:8])
    except Exception:  # noqa: BLE001
        pass
    if not last or last >= target:
        return [] if last and last >= target else [target]
    days, d = [], last + dt.timedelta(days=1)
    while d <= target:
        if calc.is_trading(d, HOL):
            days.append(d)
        d += dt.timedelta(days=1)
    return days[-10:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--hist", action="store_true")
    ap.add_argument("--date", help="YYYYMMDD (다시 돌릴 날짜)")
    ap.add_argument("--dates", help="YYYYMMDD,YYYYMMDD,... 여러 날짜를 차례로")
    a = ap.parse_args()
    try:
        if a.sample:
            run_sample()
        elif a.probe:
            run_probe()
        elif a.hist:
            run_hist()
        elif a.dates:
            for x in [y.strip() for y in a.dates.split(",") if y.strip()]:
                print("=== 날짜", x)
                run(x)
        elif a.date:
            run(a.date)
        else:
            target = last_closed_day()
            todo = missing_days(target)
            if not todo:
                print("이미 반영됨:", calc.ds(target))
            for d_ in todo:
                print("=== 날짜", calc.ds(d_))
                run(calc.ds(d_))
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
