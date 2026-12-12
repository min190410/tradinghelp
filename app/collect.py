"""원천 데이터 수집과 응답 해석. 해석 함수는 키 없이도 시험할 수 있게 응답(JSON)만 받는다."""
import re


def num(x):
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().replace(",", "")
    if s in ("", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


# ---------- LS증권: 투자자별 (t1665) ----------
def parse_investor(resp, inv_cfg):
    out = {}
    for row in resp.get("t1665OutBlock1", []) or []:
        d = str(row.get("date", "")).strip()
        if not d:
            continue
        qty = num(row.get(inv_cfg["foreign_qty_field"]))
        amt = num(row.get(inv_cfg["foreign_amt_field"]))
        out[d] = {"qty": qty, "amt_eok": None if amt is None else amt * inv_cfg["amt_to_eok"],
                  "price": num(row.get("jisu")), "raw": row}
    return out


def pick_series(rows, product, month=None):
    """한 상품 안에 여러 만기가 섞여 오므로 한 만기만 고른다. 월물은 해당 월, 위클리는 거래가 가장 많은 만기."""
    rows = [r for r in rows if r["product"] == product]
    if not rows:
        return [], ""
    if month:
        hit = [r for r in rows if month in r["series"].replace(" ", "")]
        if hit:
            return hit, month
    vol = {}
    for r in rows:
        vol[r["series"]] = vol.get(r["series"], 0) + (r["volume"] or 0) + (r["oi"] or 0) * 1e-6
    best = max(vol, key=vol.get)
    return [r for r in rows if r["series"] == best], best


def fetch_investor(ls, kind, from_date, to_date):
    inv = ls.cfg["investor"]
    t = inv["targets"][kind]
    body = {"t1665InBlock": {"market": t["market"], "upcode": t["upcode"], "gubun2": inv["gubun2"],
                             "gubun3": inv["gubun3"], "from_date": from_date, "to_date": to_date}}
    return ls.tr("investor", inv["tr"], body)


# ---------- LS증권: 선물 마스터와 일봉 ----------
def pick_futures_codes(resp, override=None):
    """'F 2612'처럼 단일 월물만 골라 만기 순으로 근월물·차월물을 고른다."""
    override = override or {}
    rows = []
    for key, block in (resp or {}).items():
        if not (key.endswith("OutBlock") and isinstance(block, list)):
            continue
        for r in block:
            m = re.fullmatch(r"F\s*(\d{4})", str(r.get("hname", "")).strip())
            if m and r.get("shcode"):
                rows.append((m.group(1), r["shcode"]))
    rows.sort()
    near = override.get("near") or (rows[0][1] if rows else "")
    nxt = override.get("next") or (rows[1][1] if len(rows) > 1 else "")
    near_ym = next((ym for ym, c in rows if c == near), "")
    return near, nxt, near_ym


MASTER_TRIES = (("t8432", {"gubun": ""}), ("t9943", {"gubun": ""}), ("t8432", {"gubun": "F"}), ("t9943", {"gubun": "F"}))


def fetch_futures_master(ls):
    """코스피200 선물 종목 목록. 앱 등록 상태에 따라 막힌 TR이 있어 차례로 시도한다."""
    errs = []
    for tr, inblock in MASTER_TRIES:
        try:
            res = ls.tr("fo_market", tr, {f"{tr}InBlock": inblock})
            if pick_futures_codes(res)[0]:
                return res
            errs.append(f"{tr}{inblock}: 코스피200 선물 없음")
        except Exception as e:  # noqa: BLE001
            errs.append(f"{tr}{inblock}: {e}")
    raise RuntimeError("선물 종목 목록을 못 받음 / " + " / ".join(errs))


def krx_futures_codes(rows, day):
    """LS 마스터가 막혔을 때 KRX 선물 일별 자료에서 코스피200 선물 종목코드를 고른다."""
    found = []
    for r in rows or []:
        name = str(r.get("ISU_NM", ""))
        if "코스피200" not in name.replace(" ", "") or any(w in name for w in ("미니", "위클리", "스프레드", "SP")):
            continue
        code = str(r.get("ISU_SRT_CD") or r.get("ISU_CD") or "")
        m = re.search(r"(\d{6})|(\d{4})", name.replace(" ", ""))
        if code and m:
            ym = (m.group(1) or ("20" + m.group(2)))[-6:]
            found.append((ym, code[-8:]))
    found.sort()
    return found


def parse_fut_chart(resp):
    out = []
    for r in resp.get("t8416OutBlock1", []) or []:
        out.append({"date": str(r.get("date")), "close": num(r.get("close")),
                    "oi": num(r.get("openyak")), "volume": num(r.get("jdiff_vol"))})
    return sorted(out, key=lambda x: x["date"])


def krx_futures(rows):
    """KRX 선물 일별 자료에서 코스피200 선물 주간(정규) 행만 종목코드별로 모은다."""
    out = {}
    for r in rows or []:
        if str(r.get("PROD_NM", "")).strip() != "코스피200 선물" or "야간" in str(r.get("ISU_NM", "")):
            continue
        if r.get("MKT_NM") and r.get("MKT_NM") != "정규":
            continue
        code = str(r.get("ISU_CD", "")).strip()
        out[code] = {"close": num(r.get("TDD_CLSPRC")) or num(r.get("SETL_PRC")),
                     "oi": num(r.get("ACC_OPNINT_QTY")), "volume": num(r.get("ACC_TRDVOL")) or 0}
    return out


def krx_contracts(rows):
    """KRX 선물 일별 자료의 코스피200 선물 주간 행을 만기 순으로."""
    out = []
    for r in rows or []:
        if str(r.get("PROD_NM", "")).strip() != "코스피200 선물" or "야간" in str(r.get("ISU_NM", "")):
            continue
        if r.get("MKT_NM") and r.get("MKT_NM") != "정규":
            continue
        m = re.search(r"F\s*(\d{6})", str(r.get("ISU_NM", "")))
        if not m:
            continue
        out.append({"code": str(r.get("ISU_CD", "")).strip(), "ym": m.group(1),
                    "close": num(r.get("TDD_CLSPRC")) or num(r.get("SETL_PRC")),
                    "oi": num(r.get("ACC_OPNINT_QTY")) or 0, "volume": num(r.get("ACC_TRDVOL")) or 0})
    return sorted(out, key=lambda x: x["ym"])


def fetch_quote(ls, code):
    """선물 현재가(t2101): 장 마감 후에는 그날 종가·미결제약정."""
    o = ls.tr("fo_market", "t2101", {"t2101InBlock": {"focode": code}}).get("t2101OutBlock") or {}
    return {"close": num(o.get("price")), "oi": num(o.get("mgjv")), "volume": num(o.get("volume")) or 0}


def fetch_fut_chart(ls, shcode, sdate, edate):
    body = {"t8416InBlock": {"shcode": shcode, "gubun": "2", "qrycnt": 500, "sdate": sdate,
                             "edate": edate, "cts_date": "", "comp_yn": "N"}}
    return ls.tr("fo_chart", "t8416", body)


# ---------- LS증권: 지수 (t1514) ----------
def parse_index(resp):
    return {str(r.get("date")): num(r.get("jisu")) for r in resp.get("t1514OutBlock1", []) or []}


def fetch_index(ls, upcode, cnt=120):
    body = {"t1514InBlock": {"upcode": upcode, "gubun1": " ", "gubun2": "1", "cts_date": " ",
                             "cnt": cnt, "rate_gbn": "1"}}
    return ls.tr("index", "t1514", body)


# ---------- LS증권: 옵션전광판 (t2301) ----------
def parse_board(resp):
    rows = []
    for block in ("t2301OutBlock1", "t2301OutBlock2"):
        for r in resp.get(block, []) or []:
            code = str(r.get("optcode", ""))
            side = "call" if code[:1] in ("2", "B") else "put" if code[:1] in ("3", "C") else (
                "call" if block.endswith("1") else "put")
            rows.append({"side": side, "strike": num(r.get("actprice")), "kospi": num(r.get("jisuconv")),
                         "oi": num(r.get("mgjv")) or 0, "chg": num(r.get("mgjvupdn")) or 0,
                         "volume": num(r.get("volume")) or 0, "price": num(r.get("price")), "code": code,
                         "delta": num(r.get("delt")), "iv": num(r.get("iv"))})
    return [r for r in rows if r["strike"]]


def fetch_board(ls, yyyymm, gubun=""):
    return ls.tr("fo_market", "t2301", {"t2301InBlock": {"yyyymm": yyyymm, "gubun": gubun}})


# ---------- KRX: 옵션 종목별 일별매매정보 ----------
def krx_option_rows(rows, kcfg):
    """KRX 응답을 상품(월물/위클리 목/위클리 월) × 콜풋 × 행사가 행으로 바꾼다."""
    f = kcfg["fields"]
    out = []
    for r in rows:
        name = str(r.get(f["name"], ""))
        if "야간" in name:
            continue
        name = re.sub(r"\s*\((정규|주간)\)\s*$", "", name).strip()
        prod = str(r.get(f["product"], "")) + " " + name
        if not any(w in prod for w in kcfg["kospi200_option_words"]) or any(w in prod for w in kcfg["mini_words"]):
            continue
        if any(w in prod for w in kcfg["weekly_words"]["thu"]):
            product = "weekly_thu"
        elif any(w in prod for w in kcfg["weekly_words"]["mon"]):
            product = "weekly_mon"
        else:
            product = "monthly"
        right = str(r.get(f["right"], "")).upper()
        side = "call" if ("CALL" in right or " C " in f" {name} " or "콜" in right) else "put"
        m = re.search(r"(\d+(?:\.\d+)?)\s*$", name)
        ym = re.search(r"(20\d{2})(\d{2})|\b(\d{2})(\d{2})\b", name)
        if not m:
            continue
        out.append({"product": product, "side": side, "strike": float(m.group(1)),
                    "oi": num(r.get(f["oi"])) or 0, "volume": num(r.get(f["volume"])) or 0,
                    "close": num(r.get(f["close"])), "name": name,
                    "series": re.sub(r"\s+", " ", re.sub(r"(^|\s)(C|P|CALL|PUT|콜|풋)(\s|$)", " ", name[:m.start()])).strip()})
    return out
