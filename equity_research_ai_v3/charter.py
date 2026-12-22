"""
투자원칙 가격 규칙과 사용자 확정 가격 (통합계획서 5.3장, D2)

- 매수·매도가: 3개 방법론 가중평균(시장 국면 조정 포함) 그대로
- 손절가: 방법론 손절가와 기준가 × (1 − 12%) 중 높은(더 빠른) 값. 기준가 = 평균 매수가, 미보유면 진입 예정가
- 사용자가 '포트폴리오 확정'에서 정한 가격(overrides)이 있으면 그것을 쓴다. 단 투자원칙 손절선보다 낮은 손절가는 위반으로 표시
"""

from __future__ import annotations

import math

import methodology as M


def ceil_price(p: float, cur: str) -> float:
    """손절가는 투자원칙 손절선 아래로 내려가지 않도록 호가 단위로 올림"""
    if cur != "KRW":
        return math.ceil(round(p * 100, 6)) / 100
    t = M.tick(p, cur)
    return int(math.ceil(round(p / t, 6)) * t)


def charter_stop(ref: float, stop_pct: float) -> float:
    return ref * (1 - stop_pct / 100)


def final_prices(o: dict, avg: float | None, stop_pct: float, override: dict | None = None) -> dict | None:
    p = o.get("p")
    if not p:
        return None
    r = o["r"]
    cur, px = r["cur"], r["px"]
    b, s = p["b"], p["s"]
    entry = min(b, px)
    ref = avg if avg else entry
    cstop = charter_stop(ref, stop_pct)
    l = max(p["l"], cstop)
    rec = {"b": M.round_price(b, cur), "s": M.round_price(s, cur), "l": ceil_price(l, cur)}
    out = dict(rec)
    src = "추천"
    if override:
        for k in ("b", "s", "l"):
            v = M._num(override.get(k))
            if v and v > 0:
                out[k] = M.round_price(v, cur)
                src = "확정"
    return {**out, "rec": rec, "ref": ref, "charter_stop": ceil_price(cstop, cur), "method_stop": M.round_price(p["l"], cur),
            "src": src, "held": bool(avg)}


def signal(px: float, fp: dict | None) -> tuple[str, str]:
    """신호등: 빨강 손절, 노랑 매도, 초록 매수, 그 외 보유·관망"""
    if not fp:
        return "", "데이터 부족"
    if px <= fp["l"]:
        return "r", "손절"
    if px >= fp["s"]:
        return "y", "매도"
    if px <= fp["b"]:
        return "g", "매수"
    return "", "보유·관망"


def risk_reward(px: float, fp: dict) -> float | None:
    e = min(fp["b"], px)
    if e <= fp["l"]:
        return None
    return (fp["s"] - e) / (e - fp["l"])


def kelly_for(fs: float, rr: float | None, kf: float, cap_pct: float, eligible: bool) -> float | None:
    """확정 가격 기준 하프 켈리 (Gate 통과 종목만). None = 계산 대상 아님"""
    if not eligible:
        return None
    if not rr or rr <= 0:
        return 0.0
    pw = M.win_prob(fs)
    return max(0.0, min(cap_pct / 100, kf * (pw - (1 - pw) / rr)))


def allocation(final: list[dict], fps: dict, kf: float, reg: dict, cap_pct: float, cash_min_pct: float) -> dict:
    """
    통합 포트폴리오의 소프식(켈리) 비중 — 투자원칙 반영판
    - 가격은 투자원칙 손절가가 들어간 최종 가격(fps)으로 계산
    - 종목당 상한 cap_pct(투자원칙 20% 이내), 주식 합계는 시장 국면 상한과 (100 − 현금 투자원칙) 중 작은 값
    final: methodology.evaluate 의 top.final,  fps: {종목: final_prices 결과}
    """
    eq_cap = min(reg["eq"], 1 - cash_min_pct / 100)
    items = []
    for o in final:
        n, px = o["r"]["n"], o["r"]["px"]
        fp = fps.get(n)
        it = {"n": n, "fs": o["fs"], "f": 0.0}
        if not fp:
            it["why"] = "가격 없음"
        else:
            e = fp["ref"]
            up, dn = fp["s"] - e, e - fp["l"]
            if up <= 0 or dn <= 0:
                it["why"] = "손익비 계산 불가"
            else:
                b = up / dn
                pw = M.win_prob(o["fs"])
                f = kf * reg["km"] * (pw - (1 - pw) / b)
                it.update(b=b, pw=pw)
                if f <= 0:
                    it["why"] = "우위 없음"
                else:
                    it["f"] = min(f, cap_pct / 100)
                    it["capped"] = f > cap_pct / 100
        items.append(it)
    raw = sum(i["f"] for i in items)
    scale = eq_cap / raw if raw > eq_cap else 1
    for i in items:
        i["f"] *= scale
        i["scaled"] = scale < 1
    equity = raw * scale
    return {"items": items, "equity": equity, "cash": max(0.0, 1 - equity), "eq_cap": eq_cap}
