"""
100점 스코어카드와 9대 Risk Gate (통합계획서 v3.0 5.1·5.2장)

- 100점 = 배당·가치(28) + 퀀트·차트(28) + 버핏(28) + 정성(16): methodology.evaluate 의 4개 점수를 가중치로 환산
- Gate 는 통과(pass)·경고(warn)·실패(fail)·해당 없음(na)으로 판정, 실패가 하나라도 있으면 회피
순수 함수만 둔다. 결과는 정한 규칙의 계산이며 투자 권유가 아니다.
"""

from __future__ import annotations

import methodology as M

GATES = [
    ("G1", "기준표"), ("G2", "재무 건전성"), ("G3", "실적 정점"), ("G4", "테마"), ("G5", "단기 과열"),
    ("G6", "추세·손절"), ("G7", "단일 비중"), ("G8", "하방 예산"), ("G9", "데이터"),
]
RULE_NAMES = {k: n for k, n, *_ in M.RULES}


def factor_points(o: dict, W: dict) -> dict:
    """4개 방법론 점수(0~100)를 100점 만점의 배점으로 환산"""
    pts = {"m": W["m"] * o["ms"], "q": W["q"] * o["qs"], "b": W["b"] * o["bs"], "s": W["s"] * o["ss"]}
    return {"points": {k: round(v, 1) for k, v in pts.items()},
            "max": {k: round(W[k] * 100, 1) for k in pts},
            "total": o["fs"]}


def _g(gid, status, detail=""):
    return {"id": gid, "name": dict(GATES)[gid], "status": status, "detail": detail}


def gates(o: dict, ctx: dict, gcfg: dict, charter: dict) -> list[dict]:
    """
    o   : methodology.evaluate 결과 1건
    ctx : {market, financial, fin(재무: debt_ratio, op_income), px, stop, ref, weight_now, weight_target,
           missing(list), age_days}
    """
    r, fl = o["r"], o["flags"]
    out = []

    # G1 기준표
    zeros = [RULE_NAMES[M.RULES[i][0]] for i, v in enumerate(o["grade"]["g"]) if v == 0]
    if zeros:
        st = "fail" if ctx["market"] in (gcfg.get("g1_fail_markets") or ["KR"]) else "warn"
        out.append(_g("G1", st, "사지 않음: " + ", ".join(zeros)))
    else:
        out.append(_g("G1", "pass"))

    # G2 재무 건전성 (DART 우선, 없으면 영업이익률로 대신 판단)
    fin = ctx.get("fin") or {}
    dr, opi = fin.get("debt_ratio"), fin.get("op_income")
    opm = M._num(r.get("opm"))
    if opi is not None and opi < 0:
        out.append(_g("G2", "fail", "영업적자"))
    elif opi is None and opm is not None and opm < 0:
        out.append(_g("G2", "fail", f"영업이익률 {opm:.1f}%"))
    elif dr is not None and not ctx.get("financial") and dr > gcfg.get("debt_ratio_max", 200):
        out.append(_g("G2", "fail", f"부채비율 {dr:.0f}%"))
    elif dr is None and opi is None and opm is None:
        out.append(_g("G2", "na", "재무 데이터 없음"))
    else:
        out.append(_g("G2", "pass", "금융업: 부채비율 제외" if ctx.get("financial") else ""))

    # G3 실적 정점 함정: 정상 이익(BPS×15%) 기준 PER = PBR / 0.15
    pbr = M._num(r.get("pbr"))
    if fl.get("peak"):
        per_n = pbr / 0.15 if pbr else None
        if per_n is not None and per_n > gcfg.get("peak_per_max", 20):
            out.append(_g("G3", "fail", f"정상 이익 기준 PER {per_n:.0f}배"))
        else:
            out.append(_g("G3", "warn", "실적 정점 플래그"))
    else:
        out.append(_g("G3", "pass"))

    # G4 테마
    out.append(_g("G4", "fail", "테마·찌라시 플래그") if fl.get("theme") else _g("G4", "pass"))

    # G5 단기 과열
    rsi = M._num(r.get("rsi"))
    if rsi is None:
        out.append(_g("G5", "na", "RSI 없음"))
    elif rsi >= gcfg.get("rsi_fail", 80):
        out.append(_g("G5", "fail", f"RSI {rsi:.0f}"))
    elif rsi >= gcfg.get("rsi_warn", 70):
        out.append(_g("G5", "warn", f"RSI {rsi:.0f}"))
    else:
        out.append(_g("G5", "pass", f"RSI {rsi:.0f}"))

    # G6 추세·손절
    px, stop, m120 = ctx["px"], ctx.get("stop"), M._num(r.get("m120"))
    if stop is not None and px <= stop:
        out.append(_g("G6", "fail", "손절가 도달"))
    elif m120 and px < m120:
        out.append(_g("G6", "warn", "120일선 아래"))
    else:
        out.append(_g("G6", "pass"))

    # G7 단일 비중
    cap = charter.get("max_weight_pct", 20)
    wn, wt = ctx.get("weight_now") or 0, ctx.get("weight_target") or 0
    if wn > cap:
        out.append(_g("G7", "fail", f"현재 {wn:.1f}% > {cap}% (FORCE_TRIM_CAP)"))
    elif wt > cap:
        out.append(_g("G7", "fail", f"목표 {wt:.1f}% > {cap}%"))
    else:
        out.append(_g("G7", "pass"))

    # G8 하방 예산 (종목 단위; 합계는 rebalance 에서)
    ref = ctx.get("ref")
    if stop and ref and wn:
        risk = wn * max(0.0, (ref - stop) / ref)
        lim = charter.get("per_stock_risk_pct", 3)
        out.append(_g("G8", "fail" if risk > lim else "pass", f"손절 시 계좌 −{risk:.1f}%"))
    else:
        out.append(_g("G8", "na", "미보유"))

    # G9 데이터
    miss, age = ctx.get("missing") or [], ctx.get("age_days") or 0
    if len(miss) >= gcfg.get("missing_fail", 3):
        out.append(_g("G9", "fail", "누락: " + ", ".join(miss)))
    elif age > gcfg.get("data_max_age_days", 3):
        out.append(_g("G9", "fail", f"{age}영업일 지난 데이터"))
    elif miss:
        out.append(_g("G9", "warn", "누락: " + ", ".join(miss)))
    else:
        out.append(_g("G9", "pass"))
    return out


def verdict(score: int, gate_list: list[dict], vcfg: dict, gcfg: dict) -> dict:
    fails = [g["id"] for g in gate_list if g["status"] == "fail"]
    warns = [g["id"] for g in gate_list if g["status"] == "warn"]
    g9 = next(g for g in gate_list if g["id"] == "G9")
    if g9["status"] == "fail" and g9["detail"].startswith("누락"):
        k, label = "insufficient", "데이터 부족"
    elif fails:
        k, label = "avoid", "회피"
    elif score < vcfg.get("watch_min", 45):
        k, label = "avoid", "회피"
    elif score >= vcfg.get("candidate_min", 60) and not warns:
        k, label = "candidate", "후보"
    else:
        k, label = "watch", "관찰"
    parts = []
    if fails:
        parts.append(", ".join(fails) + " 실패")
    if k == "avoid" and not fails:
        parts.append(f"{vcfg.get('watch_min', 45)}점 미만")
    if k == "watch" and score < vcfg.get("candidate_min", 60):
        parts.append(f"{vcfg.get('candidate_min', 60)}점 미만")
    if warns:
        parts.append(", ".join(warns) + " 경고")
    reason = " · ".join(parts)
    return {"k": k, "label": label, "fails": fails, "warns": warns, "reason": reason}
