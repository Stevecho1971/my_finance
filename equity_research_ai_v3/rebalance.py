"""
리밸런싱 계산과 주문표 CSV (통합계획서 5.4장)

권장 주문 수량 = (목표 비중 × 총평가액 − 현재 평가액) ÷ (현재가 × 환율), 0 쪽으로 내림.
손절 경보 중인 종목의 추가 매수는 '보류'. 주문은 사람이 증권사 앱에서 직접 낸다 — 이 모듈은 표만 만든다.
"""

from __future__ import annotations

import csv
import io
import math

CASH = "현금"
MARKETS = (("KR", "국내"), ("US", "해외"))


def plan(holdings: dict, targets: dict, quotes: dict, fx: float, cash_krw: float,
         stop_alerts: set | None = None, cap_pct: float = 20, cash_min_pct: float = 25,
         stops: dict | None = None, refs: dict | None = None, mdd_pct: float = 15,
         market_targets: dict | None = None) -> dict:
    """
    holdings: {종목: {qty, avg}}
    targets : {종목: %, "현금": %}
    quotes  : {종목: {px, cur, market}}  (cur: KRW·USD, market: KR·US)
    stops/refs: {종목: 손절가}, {종목: 기준가}  (G8 합계용)
    """
    stop_alerts = stop_alerts or set()
    names = [n for n in dict.fromkeys(list(holdings) + [k for k in targets if k != CASH])]
    rows, total = [], float(cash_krw)
    for n in names:
        q = quotes.get(n)
        qty = float((holdings.get(n) or {}).get("qty") or 0)
        if not q:
            rows.append({"n": n, "missing": True, "market": None, "qty": qty, "target": float(targets.get(n) or 0)})
            continue
        rate = fx if q["cur"] == "USD" else 1.0
        val = qty * q["px"] * rate
        total += val
        rows.append({"n": n, "market": q.get("market") or ("US" if q["cur"] == "USD" else "KR"), "cur": q["cur"], "px": q["px"], "rate": rate, "qty": qty, "value": val,
                     "avg": (holdings.get(n) or {}).get("avg"), "target": float(targets.get(n) or 0)})

    tsum = sum(float(v or 0) for v in targets.values())
    out_rows, post_cash, risk_sum = [], float(cash_krw), 0.0
    for r in rows:
        if r.get("missing"):
            r.update({"action": "시세 없음", "order": 0})
            out_rows.append(r)
            continue
        w = r["value"] / total * 100 if total else 0
        tgt_val = r["target"] / 100 * total
        raw = (tgt_val - r["value"]) / (r["px"] * r["rate"]) if r["px"] else 0
        order = int(math.trunc(raw))
        held_back = order > 0 and r["n"] in stop_alerts
        if held_back:
            order = 0
        new_qty = r["qty"] + order
        post_cash -= order * r["px"] * r["rate"]
        new_w = new_qty * r["px"] * r["rate"] / total * 100 if total else 0
        if stops and refs and r["n"] in stops and refs.get(r["n"]):
            risk_sum += new_w * max(0.0, (refs[r["n"]] - stops[r["n"]]) / refs[r["n"]])
        cap_state = "초과" if w > cap_pct else "목표 초과" if r["target"] > cap_pct else "이내"
        action = ("보류 · 손절 경보" if held_back else f"매수 {order}주" if order > 0 else f"매도 {-order}주" if order < 0 else "유지")
        out_rows.append({**r, "weight": w, "gap": w - r["target"], "cap": cap_state, "order": order, "action": action,
                         "held_back": held_back, "force_trim": w > cap_pct, "new_weight": new_w})

    cash_w = cash_krw / total * 100 if total else 0
    post_cash_w = post_cash / total * 100 if total else 0
    issues = []
    if abs(tsum - 100) > 0.05:
        issues.append(f"목표 비중 합계 {tsum:.1f}% (100%가 아님)")
    for n, v in targets.items():
        if n != CASH and float(v or 0) > cap_pct:
            issues.append(f"{n} 목표 {float(v):.1f}%가 상한 {cap_pct}% 초과")
    if float(targets.get(CASH) or 0) < cash_min_pct:
        issues.append(f"현금 목표 {float(targets.get(CASH) or 0):.1f}%가 투자원칙 {cash_min_pct}% 미만")
    by_market = []
    for m, label in MARKETS:
        rs = [r for r in out_rows if r.get("market") == m and "weight" in r]
        by_market.append({"m": m, "label": label, "count": len(rs), "value": sum(r["value"] for r in rs),
                          "weight": sum(r["weight"] for r in rs), "new_weight": sum(r["new_weight"] for r in rs),
                          "target_sum": sum(r["target"] for r in out_rows if r.get("market") == m),
                          "policy": (market_targets or {}).get(m)})
    return {"rows": out_rows, "by_market": by_market, "total_krw": total, "cash_krw": cash_krw, "cash_weight": cash_w,
            "target_sum": tsum, "target_cash": float(targets.get(CASH) or 0), "post_cash_weight": post_cash_w,
            "post_max": max(((r["n"], r["new_weight"]) for r in out_rows if "new_weight" in r), key=lambda x: x[1], default=None),
            "risk_sum": risk_sum, "mdd_pct": mdd_pct, "fx": fx, "issues": issues, "valid": not issues}


def to_csv(p: dict, stamp: str) -> str:
    """엑셀 한글 깨짐 방지용 BOM 포함 주문표"""
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow(["기준시각", stamp])
    w.writerow(["시장", "종목", "통화", "현재가", "보유수량", "목표비중(%)", "현재비중(%)", "괴리(%p)", "구분", "수량", "참고"])
    order = {"KR": 0, "US": 1}
    for r in sorted(p["rows"], key=lambda r: order.get(r.get("market"), 2)):
        if r.get("missing"):
            w.writerow(["", r["n"], "", "", r["qty"], r["target"], "", "", "", 0, "시세 없음"])
            continue
        side = "매수" if r["order"] > 0 else "매도" if r["order"] < 0 else "유지"
        note = "손절 경보로 매수 보류" if r["held_back"] else "FORCE_TRIM_CAP" if r["force_trim"] else ""
        w.writerow([dict(MARKETS).get(r["market"], ""), r["n"], r["cur"], r["px"], int(r["qty"]), f"{r['target']:.1f}", f"{r['weight']:.2f}",
                    f"{r['gap']:+.2f}", side, abs(r["order"]), note])
    w.writerow([])
    w.writerow(["현금(원)", round(p["cash_krw"]), "체결 후 현금 비중(%)", f"{p['post_cash_weight']:.1f}"])
    w.writerow(["※ 참고용 주문표입니다. 주문은 증권사 앱에서 직접 확인하고 입력하세요. 투자 권유가 아닙니다."])
    return buf.getvalue()
