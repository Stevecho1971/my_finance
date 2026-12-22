"""
v3.0 계산 파이프라인

collect()  : 시세(일봉)·재무(pykrx·yfinance·DART)를 모아 종목별 입력 행을 만든다 (하루 2회, 느림)
assemble() : 입력 행 + 포트폴리오 상태(보유·목표·확정가·정성 점검) + 장중 현재가 → 화면용 결과 (요청마다, 빠름)

    python pipeline.py --demo            # 가상 데이터로 전체 계산, data/ 에 저장하고 요약 출력
    python pipeline.py                   # 실데이터 (NAS 에서)
"""

from __future__ import annotations

import argparse
import json
import os
from copy import deepcopy
from datetime import datetime

import numpy as np

import charter as C
import methodology as M
import rebalance as RB
import review as RV
import scorecard as SC
from common import KST, fundamentals, load_config, load_ohlc, technicals

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
def data_dir() -> str:
    return os.environ.get("ERA_DATA_DIR", os.path.join(BASE_DIR, "data"))
REQUIRED = ("dy", "po", "pbr", "per", "eq", "opm", "yr", "m60", "m120", "atr")


def data_path(name: str) -> str:
    os.makedirs(data_dir(), exist_ok=True)
    return os.path.join(data_dir(), name)


def load_json(name: str, default=None):
    try:
        with open(data_path(name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return deepcopy(default)


def save_json(name: str, obj) -> None:
    tmp = data_path(name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=float)
    os.replace(tmp, data_path(name))


def is_financial(it: dict, cfg: dict) -> bool:
    return it.get("sector") in (cfg.get("financial_sectors") or [])


# ═══════════════ 1) 수집 ═══════════════
def collect(cfg: dict, demo: bool = False, dart_client=None, log=print) -> dict:
    rows = []
    for it in cfg["watchlist"]:
        try:
            df, src = load_ohlc(it, 420, adjusted=False, demo=demo, log=log)
            tech = technicals(df)
        except Exception as e:  # noqa: BLE001
            log(f"[오류] {it['name']} 시세 실패: {e}")
            rows.append({"n": it["name"], "code": it["code"], "market": it["market"], "cur": it["currency"],
                         "s": it.get("sector", ""), "error": "시세 없음"})
            continue
        fund, notes = fundamentals(it, tech["px"], demo=demo, log=log)
        fin = None
        if it["market"] == "KR":
            if dart_client is not None:
                try:
                    fin = dart_client.financials(it["code"])
                    if fin:
                        for k in ("eq", "opm"):
                            if fin.get(k) is not None:
                                fund[k] = fin[k]
                        notes.append(f"DART {fin.get('year')} {fin.get('fs_div')}")
                except Exception as e:  # noqa: BLE001
                    log(f"[알림] {it['name']} DART 실패: {e}")
            elif demo:
                eq, opm = fund.get("eq"), fund.get("opm")
                fin = {"debt_ratio": (100 - eq) / eq * 100 if eq else None,
                       "op_income": (1 if (opm or 0) >= 0 else -1), "demo": True}
        if fin is None and fund.get("eq"):
            fin = {"debt_ratio": (100 - fund["eq"]) / fund["eq"] * 100, "estimated": True}
        r = {"n": it["name"], "code": it["code"], "market": it["market"], "cur": it["currency"], "s": it.get("sector", ""),
             **fund, **{k: tech[k] for k in ("px", "m60", "m120", "ret", "rsi", "atr")},
             "date": tech["date"], "prev": tech["prev"], "high52": tech["high52"], "low52": tech["low52"],
             "src": src, "notes": notes, "fin": fin, "financial": is_financial(it, cfg),
             "toss_symbol": it.get("toss_symbol") or it["code"]}
        r.update((cfg.get("overrides") or {}).get(it["name"]) or {})
        if r["financial"]:
            r["eq"] = None
        rows.append(r)
    return {"asof": datetime.now(KST).isoformat(timespec="seconds"), "demo": demo, "rows": rows}


# ═══════════════ 2) 상태 ═══════════════
def default_state(cfg: dict, demo: bool = False) -> dict:
    ch = cfg.get("charter") or {}
    st = {"holdings": {}, "cash_krw": 0, "fx": None, "targets": dict(ch.get("default_targets") or {}),
          "price_overrides": {}, "qualitative": deepcopy(cfg.get("qualitative") or {}), "acks": {}, "updated_at": None,
          "method_settings": {}, "candidates": [], "picks": [], "my_buys": {}, "watch_extra": []}
    if demo:
        d = cfg.get("demo_state") or {}
        st.update({"holdings": deepcopy(d.get("holdings") or {}), "cash_krw": d.get("cash_krw", 0), "fx": d.get("fx")})
    return st


def _busdays(date_str: str) -> int:
    try:
        return int(np.busday_count(date_str[:10], datetime.now(KST).strftime("%Y-%m-%d")))
    except Exception:  # noqa: BLE001
        return 0


def effective_settings(cfg: dict, state: dict) -> dict:
    """config.yaml 방법론 기본값 + 통합 신호등에서 저장한 값. 종목당 상한은 투자원칙 이내"""
    cap = float((cfg.get("charter") or {}).get("max_weight_pct", 20))
    m = {**M.DEFAULTS, **(cfg.get("methodology") or {})}
    m["weights"] = {**M.DEFAULTS["weights"], **(m.get("weights") or {})}
    ov = state.get("method_settings") or {}
    if ov.get("weights"):
        m["weights"] = {k: float(ov["weights"].get(k, m["weights"][k])) for k in ("m", "q", "b", "s")}
    for k in ("kelly_fraction", "cap_pct", "n_pick", "stop_pct"):
        if ov.get(k) is not None:
            m[k] = ov[k]
    m["cap_pct"] = min(float(m["cap_pct"]), cap)
    m["n_pick"] = int(m["n_pick"])
    return m


def watchlist_with_extra(cfg: dict, state: dict | None) -> dict:
    extra = [w for w in (state or {}).get("watch_extra") or [] if w.get("name") and w.get("code")]
    names = {w["name"] for w in cfg["watchlist"]}
    cfg2 = dict(cfg)
    cfg2["watchlist"] = cfg["watchlist"] + [
        {**w, "currency": "USD" if w.get("market") == "US" else "KRW"} for w in extra if w["name"] not in names]
    return cfg2


# ═══════════════ 3) 조립 ═══════════════
def assemble(base: dict, state: dict, cfg: dict, quotes: dict | None = None) -> dict:
    ch = cfg.get("charter") or {}
    stop_pct, cap = float(ch.get("stop_pct", 12)), float(ch.get("max_weight_pct", 20))
    meth = effective_settings(cfg, state)
    quotes = quotes or {}
    live = quotes.get("px") or {}

    rows = []
    for r0 in base["rows"]:
        if r0.get("error"):
            continue
        r = dict(r0)
        r.setdefault("src", "watch")
        r["source"] = "watch"
        if live.get(r["n"]):
            r["px"], r["px_live"] = float(live[r["n"]]), True
        rows.append(r)
    names = {r["n"] for r in rows}
    for c in state.get("candidates") or []:
        if c.get("n") and c["n"] not in names:
            mk = c.get("market") or "KR"
            rows.append({**c, "market": mk, "cur": "USD" if mk == "US" else "KRW", "code": c.get("code") or "",
                         "s": c.get("s") or "", "source": "csv", "src": "CSV 후보", "fin": None, "financial": False})
            names.add(c["n"])

    hold = state.get("holdings") or {}
    avgs = {n: (h or {}).get("avg") for n, h in hold.items() if (h or {}).get("avg")}
    own = {**{n: v for n, v in (state.get("my_buys") or {}).items() if v}, **avgs}
    qual = state.get("qualitative") or cfg.get("qualitative") or {}
    ev = M.evaluate(rows, qual, meth, own)
    fx = quotes.get("fx") or state.get("fx") or base.get("fx") or 1400.0

    # 현재 비중 (총평가액 = 보유 평가액 + 현금)
    qmap = {r["n"]: {"px": r["px"], "cur": r["cur"], "market": r["market"]} for r in rows}
    fps = {}
    val = {n: float((h or {}).get("qty") or 0) * qmap[n]["px"] * (fx if qmap[n]["cur"] == "USD" else 1)
           for n, h in hold.items() if n in qmap}
    total = sum(val.values()) + float(state.get("cash_krw") or 0)
    wnow = {n: v / total * 100 for n, v in val.items()} if total else {}
    targets = state.get("targets") or {}

    stocks, stops, refs, alerts = [], {}, {}, []
    gcfg, vcfg = cfg.get("gates") or {}, cfg.get("verdict") or {}
    for o in ev["results"]:
        r, n = o["r"], o["r"]["n"]
        fp = C.final_prices(o, own.get(n), stop_pct, (state.get("price_overrides") or {}).get(n))
        fps[n] = fp
        color, sig = C.signal(r["px"], fp)
        miss = [k for k in REQUIRED if r.get(k) is None and not (k == "eq" and r.get("financial"))]
        ctx = {"market": r["market"], "financial": r.get("financial"), "fin": r.get("fin"), "px": r["px"],
               "stop": fp["l"] if fp else None, "ref": fp["ref"] if fp else None, "weight_now": wnow.get(n, 0),
               "weight_target": float(targets.get(n) or 0), "missing": miss,
               "age_days": _busdays(r["date"]) if r.get("date") else 0}
        gl = SC.gates(o, ctx, gcfg, ch)
        sc = SC.factor_points(o, ev["weights"])
        vd = SC.verdict(o["fs"], gl, vcfg, gcfg)
        rr = C.risk_reward(r["px"], fp) if fp else None
        k = C.kelly_for(o["fs"], rr, float(meth.get("kelly_fraction", 0.5)), meth["cap_pct"], eligible=not vd["fails"])
        if fp:
            stops[n], refs[n] = fp["l"], fp["ref"]
        held = n in hold and float((hold[n] or {}).get("qty") or 0) > 0
        if held and fp and r["px"] <= fp["l"]:
            ack = (state.get("acks") or {}).get(n) or {}
            alerts.append({"n": n, "px": r["px"], "stop": fp["l"], "avg": avgs.get(n), "cur": r["cur"],
                           "chg": (r["px"] / avgs[n] - 1) * 100 if avgs.get(n) else None,
                           "acked": ack.get("stop") == fp["l"], "acked_at": ack.get("at")})
        stocks.append({
            "n": n, "code": r["code"], "market": r["market"], "source": r.get("source", "watch"), "my_buy": (state.get("my_buys") or {}).get(n), "cur": r["cur"], "sector": r.get("s"), "px": r["px"],
            "px_live": bool(r.get("px_live")), "date": r.get("date"), "src": r.get("src"), "notes": r.get("notes"),
            "metrics": {k2: r.get(k2) for k2 in ("dy", "po", "pbr", "per", "eq", "opm", "yr", "cut", "m60", "m120", "ret", "rsi", "atr")},
            "fin": r.get("fin"), "financial": r.get("financial"), "flags": o["flags"],
            "grade": o["grade"], "scores": {"m": o["ms"], "q": o["qs"], "b": o["bs"], "s": o["ss"]},
            "score": sc, "gates": gl, "verdict": vd, "prices": fp, "signal": sig, "color": color, "rr": rr,
            "kelly": k, "fs": o["fs"], "held": held, "qty": float((hold.get(n) or {}).get("qty") or 0),
            "weight_now": wnow.get(n, 0), "weight_target": float(targets.get(n) or 0),
            "method": {"M": o["p"]["M"], "Q": o["p"]["Q"], "B": o["p"]["B"]} if o.get("p") else None,
        })

    plan = RB.plan(hold, targets, qmap, fx, float(state.get("cash_krw") or 0), {a["n"] for a in alerts},
                   cap_pct=cap, cash_min_pct=float(ch.get("cash_pct", 25)), stops=stops, refs=refs,
                   mdd_pct=float(ch.get("mdd_pct", 15)), market_targets=ch.get("market_targets"))

    in_port = [s for s in stocks if s["held"] or s["weight_target"] > 0]
    items = [{"n": s["n"], "cur": s["cur"], "px": s["px"], "ref": s["prices"]["ref"], "b": s["prices"]["b"],
              "s": s["prices"]["s"], "l": s["prices"]["l"]} for s in in_port if s["prices"]]
    rv = RV.rule_findings(items, {"weights": wnow, "cash_weight": plan["cash_weight"] if total else None,
                                  "cap_pct": cap, "cash_min_pct": float(ch.get("cash_pct", 25)),
                                  "markets": [{"label": m["label"], "weight": m["weight"] if total else None, "policy": m["policy"],
                                               "target_sum": m["target_sum"]} for m in plan["by_market"]],
                                  "market_gap_pct": float(ch.get("market_gap_pct", 5))}, stop_pct)

    counts = {k: sum(1 for s in stocks if s["verdict"]["k"] == k) for k in ("candidate", "watch", "avoid", "insufficient")}
    alloc = C.allocation(ev["top"]["final"], fps, float(meth["kelly_fraction"]), ev["regime"], float(meth["cap_pct"]),
                         float(ch.get("cash_pct", 25)))
    ukeys = ("n", "s", "cur", "market", "code", "source", "dy", "po", "pbr", "per", "eq", "opm", "yr", "cut",
             "px", "m60", "m120", "ret", "rsi", "atr")
    universe = [{k: r.get(k) for k in ukeys} for r in rows]
    return {
        "asof": base["asof"], "quotes_at": quotes.get("at"), "demo": base.get("demo", False), "fx": fx,
        "charter": {"stop_pct": stop_pct, "max_weight_pct": cap, "cash_pct": float(ch.get("cash_pct", 25)),
                    "mdd_pct": float(ch.get("mdd_pct", 15)), "market_targets": ch.get("market_targets") or {},
                    "market_gap_pct": float(ch.get("market_gap_pct", 5))},
        "verdict_cfg": {"candidate_min": vcfg.get("candidate_min", 60), "watch_min": vcfg.get("watch_min", 45)},
        "regime": {k: ev["regime"][k] for k in ("k", "name", "h", "f", "txt", "split", "eq")},
        "weights": ev["weights"], "stocks": stocks, "counts": counts, "alerts": alerts,
        "rebalance": plan, "review": rv, "errors": [r["n"] for r in base["rows"] if r.get("error")],
        "total_krw": total, "equity_weight": (sum(val.values()) / total * 100) if total else 0,
        "methodology": {"kelly_fraction": float(meth.get("kelly_fraction", 0.5)), "cap_pct": meth["cap_pct"]},
        "settings": meth, "universe": universe, "own_buys": own, "picks": state.get("picks") or [],
        "top": {k: [{"n": o["r"]["n"], "ms": o["ms"], "qs": o["qs"], "bs": o["bs"], "fs": o["fs"]} for o in v]
                for k, v in ev["top"].items()},
        "alloc": alloc, "qualitative": qual,
    }


def history_snapshot(view: dict) -> None:
    """판정 이력: 날짜별 종목 점수·판정·가격 (사후 복기용)"""
    day = view["asof"][:10]
    os.makedirs(data_path("history"), exist_ok=True)
    snap = {"asof": view["asof"], "regime": view["regime"]["name"],
            "stocks": [{"n": s["n"], "px": s["px"], "score": s["score"]["total"], "verdict": s["verdict"]["label"],
                        "signal": s["signal"], "prices": {k: (s["prices"] or {}).get(k) for k in ("b", "s", "l")}} for s in view["stocks"]]}
    with open(os.path.join(data_path("history"), f"{day}.json"), "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False)


def make_dart(cfg: dict):
    key = os.environ.get("DART_API_KEY")
    if not ((cfg.get("dart") or {}).get("enabled", True) and key):
        return None
    from dart import DartClient
    return DartClient(key, data_dir(), int((cfg.get("dart") or {}).get("refresh_days", 30)))


def full_run(cfg: dict, demo: bool = False, log=print) -> dict:
    state = load_json("portfolio_state.json") or default_state(cfg, demo)
    base = collect(watchlist_with_extra(cfg, state), demo=demo, dart_client=None if demo else make_dart(cfg), log=log)
    save_json("base.json", base)
    if not os.path.exists(data_path("portfolio_state.json")):
        save_json("portfolio_state.json", state)
    view = assemble(base, state, cfg, load_json("quotes.json", {}))
    history_snapshot(view)
    return view


def print_view(v: dict) -> None:
    print(f"\n■ 시장 국면 {v['regime']['name']} · 총평가액 {v['total_krw']:,.0f}원 · 현금 {v['rebalance']['cash_weight']:.1f}%")
    print(f"■ 판정: 후보 {v['counts']['candidate']} · 관찰 {v['counts']['watch']} · 회피 {v['counts']['avoid']} · 데이터 부족 {v['counts']['insufficient']}")
    for s in sorted(v["stocks"], key=lambda s: -s["score"]["total"]):
        p = s["prices"] or {}
        bad = ",".join(s["verdict"]["fails"])
        print(f"  {s['n']:<10} {s['score']['total']:>3}점 {s['verdict']['label']:<5} {s['signal']:<5} "
              f"매수 {p.get('b')} 매도 {p.get('s')} 손절 {p.get('l')} {('실패 ' + bad) if bad else ''}")
    for a in v["alerts"]:
        print(f"  [손절 경보] {a['n']} 현재가 {a['px']} ≤ 손절가 {a['stop']}")
    for r in v["rebalance"]["rows"]:
        if "weight" in r:
            print(f"  리밸런싱 {r['n']:<10} 현재 {r['weight']:5.1f}% 목표 {r['target']:5.1f}% → {r['action']}")
    for f in v["review"]:
        print(f"  점검 [{f['level']}] {f['text']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--config")
    a = ap.parse_args()
    if a.demo:
        os.environ.setdefault("ERA_DATA_DIR", os.path.join(BASE_DIR, "data_demo"))
    cfg = load_config(a.config)
    print_view(full_run(cfg, demo=a.demo))
    print("\n※ 정한 규칙의 계산 결과이며 투자 권유가 아닙니다.")


# ═══════════════ 4) 장중 현재가 (토스증권) ═══════════════
def make_toss(cfg: dict):
    tc = cfg.get("toss") or {}
    cid, sec = os.environ.get("TOSS_CLIENT_ID"), os.environ.get("TOSS_CLIENT_SECRET")
    if not (tc.get("enabled", True) and cid and sec):
        return None
    from toss import TossClient
    return TossClient(cid, sec, data_dir(), tc.get("base_url", "https://openapi.tossinvest.com"),
                      os.environ.get("TOSS_ACCOUNT"), tc.get("price_query_param", "symbols"))


def refresh_quotes(cfg: dict, base: dict, client=None, log=print) -> dict:
    """토스증권 현재가·환율 → data/quotes.json. 실패하면 이전 값을 유지하고 오류만 기록"""
    client = client or make_toss(cfg)
    old = load_json("quotes.json", {}) or {}
    if client is None:
        return old
    rows = [r for r in base["rows"] if not r.get("error")]
    sym2name = {str(r.get("toss_symbol") or r["code"]): r["n"] for r in rows}
    q = {"px": dict(old.get("px") or {}), "fx": old.get("fx"), "at": old.get("at"), "error": None}
    try:
        got = client.prices(list(sym2name))
        for sym, px in got.items():
            if sym in sym2name:
                q["px"][sym2name[sym]] = px
        fx = client.exchange_rate()
        if fx:
            q["fx"] = fx
        q["at"] = datetime.now(KST).isoformat(timespec="seconds")
        q["count"] = len(got)
    except Exception as e:  # noqa: BLE001
        q["error"] = str(e)[:200]
        log(f"[알림] 토스증권 시세 실패: {e}")
    save_json("quotes.json", q)
    return q
