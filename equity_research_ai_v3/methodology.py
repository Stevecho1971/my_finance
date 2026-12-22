"""
통합 투자 방법론 (대시보드 '봇 관리 · 투자 대시보드'의 계산 로직을 파이썬으로 옮긴 것)

1) 배당·가치 기준표   : 7개 지표를 매수(2)·중립(1)·사지 않음(0)으로 판정, 사지 않음이 하나라도 있으면 제외
2) 퀀트·차트·소프     : 가치·퀄리티·모멘텀·추세 순위 점수 + 60일선/ATR 가격 + 하프 켈리 비중
3) 버핏 가치투자      : ROE·재무안정성·해자·꾸준함·안전마진 점수 + 내재가치 가격
4) 정성 점검          : 시장 국면(과열·중립·공포) 체크리스트 + 종목별 플래그

네 방법론의 점수와 매수·매도·손절가를 가중평균하고, 신호등(초록 매수, 노랑 매도, 빨강 손절)으로 표시한다.
입출력(I/O)이 없는 순수 함수만 둔다. 계산 결과는 정한 규칙의 출력이며 투자 권유가 아니다.
"""

from __future__ import annotations

import math
from copy import deepcopy

# ── 1) 배당·가치 기준표 ───────────────────────────────────────────
# (키, 이름, 매수 기준 설명, 사지 않음 기준 설명, 매수 조건, 사지 않음 조건)
RULES = [
    ("dy", "배당수익률", "3~5%", "7% 이상", lambda v, r: 3 <= v <= 5, lambda v, r: v >= 7),
    ("po", "배당성향", "30~50%", "70% 이상", lambda v, r: 30 <= v <= 50, lambda v, r: v >= 70),
    ("pbr", "PBR", "0.6~1.2배", "1.8배 이상", lambda v, r: 0.6 <= v <= 1.2, lambda v, r: v >= 1.8),
    ("per", "PER", "10~15배", "5배 이하·20배 초과", lambda v, r: 10 <= v <= 15, lambda v, r: v <= 5 or v > 20),
    ("eq", "자기자본비율", "50% 이상", "20% 이하", lambda v, r: v >= 50, lambda v, r: v <= 20),
    ("opm", "영업이익률", "10% 이상", "5% 미만", lambda v, r: v >= 10, lambda v, r: v < 5),
    ("yr", "연속 증배 연수", "3년 이상", "배당 삭감 있음",
     lambda v, r: v >= 3 and not r.get("cut"), lambda v, r: bool(r.get("cut"))),
]

# ── 4) 정성 점검 ─────────────────────────────────────────────────
HEAT = [
    ("h1", "상위 1~2개 업종이 시총·거래대금의 30~50% 이상"),
    ("h2", "사상 최대 실적에도 주가 하락(호재 둔감)"),
    ("h3", "레버리지 ETF·신용잔고 급증, 하루 변동폭 확대"),
    ("h4", "덜 오른 관련주로 순환매 확산"),
    ("h5", "증권사 전망 상단·외국계 목표치 줄상향"),
    ("h6", "첫 목표주가 하향 리포트 등장"),
    ("h7", "중앙은행 금리 인상 시작"),
    ("h8", "테마·찌라시 급등주 속출"),
]
FEAR = [
    ("f1", "지수·주도주 고점 대비 −40% 이상"),
    ("f2", "목표주가 일제 하향, 극단적 비관 리포트"),
    ("f3", "개인 이탈·예탁금 급감"),
    ("f4", "연간 전망이 보수적으로 수렴(3포 전망)"),
    ("f5", "주도주 PBR이 과거 저점(약 1배) 근처"),
    ("f6", "이익 추정치는 상향 중(실적·주가 괴리)"),
    ("f7", "자사주·주주환원·증안펀드 등 수급 지지"),
]
STOCK_FLAGS = [
    ("lead", "주도 업종 대장주", -10),
    ("theme", "테마·찌라시", -20),
    ("peak", "경기민감 실적 정점", -10),
    ("tpcut", "목표가 하향 시작", -5),
    ("ret", "주주환원 확대", 10),
    ("est", "이익 추정 상향", 10),
]

DEFAULTS = {
    "weights": {"m": 5, "q": 5, "b": 5, "s": 3},  # 배당·가치, 퀀트·차트, 버핏, 정성
    "stop_pct": 10,      # 배당·가치 방법론 손절 %
    "kelly_fraction": 0.5,
    "cap_pct": 25,       # 종목당 최대 비중 %
    "n_pick": 5,         # 통합 포트폴리오 종목 수 (3~5)
}


def jround(x: float) -> int:
    """JavaScript Math.round 와 같은 반올림(.5는 올림)"""
    return int(math.floor(x + 0.5))


def tick(p: float, currency: str = "KRW") -> float:
    if currency != "KRW":
        return 0.01
    return (1 if p < 2000 else 5 if p < 5000 else 10 if p < 20000 else 50 if p < 50000
            else 100 if p < 200000 else 500 if p < 500000 else 1000)


def round_price(p: float | None, currency: str = "KRW") -> float | None:
    if p is None or not p > 0:
        return None
    t = tick(p, currency)
    v = jround(p / t) * t
    return round(v, 2) if currency != "KRW" else int(v)


def _num(v) -> float | None:
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def grade(r: dict) -> dict:
    """배당·가치 기준표 판정. 값이 없으면 중립(1)으로 보고 missing 에 기록한다."""
    g, missing = [], []
    for key, _name, _b, _a, buy, avoid in RULES:
        v = _num(r.get(key))
        if v is None:
            g.append(1)
            missing.append(key)
            continue
        g.append(0 if avoid(v, r) else 2 if buy(v, r) else 1)
    return {"g": g, "sc": sum(g), "x": 0 in g, "missing": missing}


def band(r: dict) -> dict | None:
    """기준표의 매수 구간(배당수익률·PER·PBR 동시 충족)과 매도 검토가를 주가로 역산"""
    px, per, pbr, dy = _num(r.get("px")), _num(r.get("per")), _num(r.get("pbr")), _num(r.get("dy")) or 0
    if not px or not per or not pbr:
        return None
    eps, bps, dps = px / per, px / pbr, px * dy / 100
    lo = max(dps / 0.05, eps * 10, bps * 0.6)
    hi = min(dps / 0.03 if dps > 0 else 0, eps * 15, bps * 1.2)
    sell = min(eps * 20, bps * 1.8)
    return {"lo": lo, "hi": hi, "sell": sell, "ok": hi > lo}


def _pct_rank(values, higher_better=False):
    """대시보드와 같은 순위 점수(0~1). 동점은 가장 낮은 순위를 공유한다."""
    srt = sorted(values)
    n = (len(values) - 1) or 1
    out = []
    for v in values:
        i = srt.index(v)
        out.append(i / n if higher_better else 1 - i / n)
    return out


def quant_scores(rows: list[dict]) -> list[int]:
    """퀀트 점수(100): 가치 30% + 퀄리티 25% + 모멘텀 25% + 추세 20% (후보 간 상대 순위)"""
    if not rows:
        return []
    f = lambda r, k, d=0.0: _num(r.get(k)) if _num(r.get(k)) is not None else d
    pe = _pct_rank([f(r, "per") if f(r, "per") > 0 else 1e9 for r in rows])
    pb = _pct_rank([f(r, "pbr", 1e9) for r in rows])
    op = _pct_rank([f(r, "opm", -1e9) for r in rows], True)
    eq = _pct_rank([f(r, "eq", -1e9) for r in rows], True)
    mo = _pct_rank([f(r, "ret", -1e9) for r in rows], True)
    out = []
    for i, r in enumerate(rows):
        px, m60, m120 = f(r, "px"), f(r, "m60"), f(r, "m120")
        tr = (0.5 if m120 and px > m120 else 0) + (0.5 if m60 and m120 and m60 > m120 else 0)
        out.append(jround(100 * (0.3 * (pe[i] + pb[i]) / 2 + 0.25 * (op[i] + eq[i]) / 2 + 0.25 * mo[i] + 0.2 * tr)))
    return out


def regime(market_checks: dict) -> dict:
    h = sum(1 for k, _ in HEAT if market_checks.get(k))
    f = sum(1 for k, _ in FEAR if market_checks.get(k))
    if h >= 3 and h > f:
        return {"k": "heat", "name": "과열", "h": h, "f": f, "km": 0.5, "eq": 0.6, "bm": 0.95, "sm": 0.92, "pm": 0.7,
                "split": False, "txt": "켈리 ×0.5 · 주식 비중 최대 60% · 매수가 5% 낮춤 · 매도가 8% 낮춰 일찍 익절 · 손절폭 30% 좁힘"}
    if f >= 3 and f > h:
        return {"k": "fear", "name": "공포", "h": h, "f": f, "km": 1, "eq": 1.0, "bm": 1.03, "sm": 1, "pm": 1,
                "split": True, "txt": "매수가 3% 높여 3회 분할 진입(현재가·−10%·−20%) · 손절가는 마지막 분할가 기준 · 주식 비중 상한 없음"}
    return {"k": "mid", "name": "중립", "h": h, "f": f, "km": 1, "eq": 0.85, "bm": 1, "sm": 1, "pm": 1,
            "split": False, "txt": "기본 규칙 · 주식 비중 최대 85%"}


def adjust_peak(r: dict, flags: dict) -> dict:
    """'경기민감 실적 정점' 플래그: EPS를 BPS×15%(정상 이익)로 바꿔 낮은 PER 함정을 피한다."""
    px, pbr = _num(r.get("px")), _num(r.get("pbr"))
    if not flags.get("peak") or not pbr or pbr <= 0 or not px:
        return r
    eps_n = px / pbr * 0.15
    return {**r, "per": px / eps_n}


def qual_score(flags: dict) -> int:
    s = 50 + 2 * sum(w for k, _, w in STOCK_FLAGS if flags.get(k))
    return max(0, min(100, s))


def roe(r: dict) -> float:
    per, pbr = _num(r.get("per")), _num(r.get("pbr"))
    return pbr / per * 100 if per and per > 0 and pbr and pbr > 0 else 0


def _clp(x, a, b):
    return min(1, max(0, (x - a) / (b - a)))


def buffett(r: dict) -> dict | None:
    px, per = _num(r.get("px")), _num(r.get("per"))
    if not px or not per or per <= 0:
        return None
    R = roe(r)
    po = _num(r.get("po")) or 0
    g = min(5, max(0, R * (1 - min(100, po) / 100))) / 100
    iv = (px / per) * (1 + g) / (0.10 - g)
    return {"R": R, "iv": iv, "b": iv * 0.75, "s": iv * 1.5}


def buffett_score(r: dict) -> int:
    B = buffett(r)
    if not B:
        return 0
    eq, opm, yr = _num(r.get("eq")) or 0, _num(r.get("opm")) or 0, _num(r.get("yr")) or 0
    return jround(100 * (0.3 * _clp(B["R"], 5, 20) + 0.2 * _clp(eq, 20, 70) + 0.2 * _clp(opm, 5, 20)
                         + 0.15 * (0 if r.get("cut") else _clp(yr, 0, 10)) + 0.15 * _clp(B["iv"] / _num(r["px"]) - 1, 0, 0.5)))


def norm_weights(w: dict) -> dict:
    t = (w["m"] + w["q"] + w["b"] + w["s"]) or 1
    return {k: w[k] / t for k in ("m", "q", "b", "s")}


def blended_prices(r: dict, flags: dict, W: dict, reg: dict, stop_pct: float, own_buy: float | None) -> dict | None:
    ra = adjust_peak(r, flags)
    z = band(ra)
    M = {"b": (z["lo"] + z["hi"]) / 2, "s": z["sell"]} if z and z["ok"] else None
    m60, atr, px = _num(r.get("m60")), _num(r.get("atr")), _num(r.get("px"))
    Q = {"b": m60, "s": m60 + 4 * atr} if m60 and atr else None
    B = buffett(ra)
    parts = [(p, wt, k) for p, wt, k in ((M, W["m"], "m"), (Q, W["q"], "q"), (B, W["b"], "b")) if p and wt > 0]
    if not parts:
        return None
    sw = sum(wt for _, wt, _ in parts)
    mix = lambda f: sum(p[f] * wt for p, wt, _ in parts) / sw
    b = mix("b") * reg["bm"]
    own = bool(own_buy and own_buy > 0)
    e = own_buy if own else min(b, px)
    pm = reg["pm"]
    el = e * 0.8 if reg["split"] else e
    L = {"m": el * (1 - stop_pct * pm / 100),
         "q": el - 2 * atr * pm if atr else el * (1 - stop_pct * pm / 100),
         "b": el * (1 - 0.25 * pm)}
    for p, _, k in parts:
        p["l"] = L[k]
    return {"b": b, "s": mix("s") * reg["sm"], "l": mix("l"), "own": own, "e": e, "M": M, "Q": Q, "B": B}


def signal(r: dict, p: dict | None) -> tuple[str, str]:
    """(색, 문구): r 빨강 손절 · y 노랑 매도 · g 초록 매수 · '' 보유·관망"""
    if not p:
        return "", "계산 불가"
    px = r["px"]
    if px <= p["l"]:
        return "r", "손절 신호"
    if px >= p["s"]:
        return "y", "매도 신호"
    if px <= p["b"]:
        return "g", "매수 신호"
    return "", "보유·관망"


def win_prob(fs: float) -> float:
    return min(0.65, max(0.35, 0.45 + 0.15 * (fs - 50) / 50))


def kelly(o: dict, kf: float, reg: dict, cap_pct: float) -> dict:
    p = o["p"]
    if not p:
        return {"f": 0.0, "why": "가격 없음"}
    e = p["e"]
    up, dn = p["s"] - e, e - p["l"]
    if up <= 0 or dn <= 0:
        return {"f": 0.0, "why": "손익비 계산 불가"}
    b = up / dn
    pw = win_prob(o["fs"])
    f = kf * reg["km"] * (pw - (1 - pw) / b)
    if f <= 0:
        return {"f": 0.0, "b": b, "pw": pw, "why": "우위 없음"}
    return {"f": min(f, cap_pct / 100), "b": b, "pw": pw, "capped": f > cap_pct / 100}


def evaluate(rows: list[dict], qual: dict | None = None, settings: dict | None = None,
             own_buys: dict | None = None) -> dict:
    """
    rows: [{n, s(업종), cur(통화), dy, po, pbr, per, eq, opm, yr, cut, px, m60, m120, ret, rsi, atr}, ...]
    qual: {"market": {h1: True, ...}, "stocks": {종목명: {peak: True, ...}}}
    settings: DEFAULTS 와 같은 구조 (일부만 줘도 됨)
    own_buys: {종목명: 평균 매수가}  (보유 종목이면 손절가를 실제 매수가 기준으로 계산)
    """
    rows = deepcopy(rows)
    qual = qual or {}
    st = {**DEFAULTS, **(settings or {})}
    st["weights"] = {**DEFAULTS["weights"], **(st.get("weights") or {})}
    own_buys = own_buys or {}
    reg = regime(qual.get("market", {}))
    W = norm_weights(st["weights"])
    stock_flags = qual.get("stocks", {})

    qs = quant_scores(rows)
    results = []
    for r, q in zip(rows, qs):
        fl = stock_flags.get(r["n"], {}) or {}
        g = grade(r)
        ms = 0 if g["x"] else jround(g["sc"] / 14 * 100)
        bs = buffett_score(adjust_peak(r, fl))
        ss = qual_score(fl)
        fs = jround(W["m"] * ms + W["q"] * q + W["b"] * bs + W["s"] * ss)
        p = blended_prices(r, fl, W, reg, st["stop_pct"], _num(own_buys.get(r["n"])))
        color, text = signal(r, p)
        results.append({"r": r, "flags": fl, "grade": g, "ms": ms, "qs": q, "bs": bs, "ss": ss, "fs": fs,
                        "p": p, "color": color, "signal": text, "roe": roe(r),
                        "overheated": (_num(r.get("rsi")) or 0) >= 70})

    n_pick = max(3, min(5, int(st["n_pick"])))
    top_m = sorted([o for o in results if not o["grade"]["x"]], key=lambda o: (-o["ms"], -(_num(o["r"].get("dy")) or 0)))[:n_pick]
    top_q = sorted([o for o in results if (_num(o["r"].get("per")) or 0) > 0], key=lambda o: -o["qs"])[:n_pick]
    top_b = sorted([o for o in results if (_num(o["r"].get("per")) or 0) > 0], key=lambda o: -o["bs"])[:n_pick]
    final = sorted([o for o in results if not o["grade"]["x"]], key=lambda o: -o["fs"])[:n_pick]

    ks = [(o, kelly(o, st["kelly_fraction"], reg, st["cap_pct"])) for o in final]
    raw = sum(k["f"] for _, k in ks)
    scale = reg["eq"] / raw if raw > reg["eq"] else 1
    for o, k in ks:
        k["f"] *= scale
        k["scaled"] = scale < 1
        o["kelly"] = k
    equity = raw * scale
    return {"regime": reg, "weights": W, "settings": st, "results": results,
            "top": {"m": top_m, "q": top_q, "b": top_b, "final": final},
            "equity": equity, "cash": max(0.0, 1 - equity)}
