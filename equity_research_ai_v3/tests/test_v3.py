"""v3.0 엔진·데이터 모듈 단위 테스트 (외부 접속 없이 실행). python tests/test_v3.py"""
import io
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import charter as C
import dart
import rebalance as RB
import review as RV
import scorecard as SC
import toss

GCFG = {"g1_fail_markets": ["KR"], "debt_ratio_max": 200, "peak_per_max": 20, "rsi_warn": 70, "rsi_fail": 80,
        "data_max_age_days": 3, "missing_fail": 3}
CH = {"max_weight_pct": 20, "per_stock_risk_pct": 3}
VC = {"candidate_min": 60, "watch_min": 45}


def obj(g=(2, 2, 2, 2, 2, 2, 2), flags=None, **r):
    base = {"n": "X", "cur": "KRW", "px": 100000, "pbr": 1.0, "opm": 12, "rsi": 50, "m120": 90000}
    base.update(r)
    return {"r": base, "flags": flags or {}, "grade": {"g": list(g), "x": 0 in g}, "ms": 80, "qs": 60, "bs": 60, "ss": 50,
            "fs": 65, "p": {"b": 95000, "s": 130000, "l": 80000}}


def ctx(**k):
    c = {"market": "KR", "financial": False, "fin": {"debt_ratio": 80, "op_income": 1}, "px": 100000, "stop": 88000,
         "ref": 100000, "weight_now": 10, "weight_target": 10, "missing": [], "age_days": 0}
    c.update(k)
    return c


def status(gl, gid):
    return next(g["status"] for g in gl if g["id"] == gid)


def test_gates():
    gl = SC.gates(obj(), ctx(), GCFG, CH)
    assert all(g["status"] in ("pass",) for g in gl), gl
    assert SC.verdict(65, gl, VC, GCFG)["label"] == "후보"
    # G1: 국내는 실패, 미국은 경고
    assert status(SC.gates(obj(g=(2, 2, 0, 2, 2, 2, 2)), ctx(), GCFG, CH), "G1") == "fail"
    assert status(SC.gates(obj(g=(2, 2, 0, 2, 2, 2, 2)), ctx(market="US"), GCFG, CH), "G1") == "warn"
    # G2: 부채비율 200% 초과 실패, 금융업은 예외, 영업적자 실패
    assert status(SC.gates(obj(), ctx(fin={"debt_ratio": 250, "op_income": 1}), GCFG, CH), "G2") == "fail"
    assert status(SC.gates(obj(), ctx(financial=True, fin={"debt_ratio": 1200, "op_income": 1}), GCFG, CH), "G2") == "pass"
    assert status(SC.gates(obj(), ctx(fin={"debt_ratio": 50, "op_income": -5}), GCFG, CH), "G2") == "fail"
    # G3: 정점 + PBR 3.38 → 정상 PER 22.5 > 20 실패
    assert status(SC.gates(obj(flags={"peak": True}, pbr=3.38), ctx(), GCFG, CH), "G3") == "fail"
    assert status(SC.gates(obj(flags={"peak": True}, pbr=2.0), ctx(), GCFG, CH), "G3") == "warn"
    # G5 경계
    assert status(SC.gates(obj(rsi=70), ctx(), GCFG, CH), "G5") == "warn"
    assert status(SC.gates(obj(rsi=80), ctx(), GCFG, CH), "G5") == "fail"
    # G6 손절가 도달
    assert status(SC.gates(obj(), ctx(px=88000), GCFG, CH), "G6") == "fail"
    assert status(SC.gates(obj(), ctx(px=95000), GCFG, CH), "G6") == "pass"
    # G7 20% 초과
    assert "FORCE_TRIM_CAP" in next(g for g in SC.gates(obj(), ctx(weight_now=21.6), GCFG, CH) if g["id"] == "G7")["detail"]
    # G8: 25% × 12% = 3.0 → 통과, 26% → 3.12 실패
    assert status(SC.gates(obj(), ctx(weight_now=19.9), GCFG, CH), "G8") == "pass"
    assert status(SC.gates(obj(), ctx(weight_now=30, ref=100000, stop=88000), GCFG, CH), "G8") == "fail"
    # G9 누락 3개 → 데이터 부족
    gl = SC.gates(obj(), ctx(missing=["dy", "po", "eq"]), GCFG, CH)
    assert SC.verdict(65, gl, VC, GCFG)["label"] == "데이터 부족"
    # 판정 경계
    ok = SC.gates(obj(), ctx(), GCFG, CH)
    assert SC.verdict(60, ok, VC, GCFG)["label"] == "후보"
    assert SC.verdict(59, ok, VC, GCFG)["label"] == "관찰"
    assert SC.verdict(44, ok, VC, GCFG)["label"] == "회피"


def test_charter_prices():
    o = obj()
    fp = C.final_prices(o, None, 12)  # 진입가 = min(95000, 100000) = 95000 → 투자원칙 손절선 83,600
    assert fp["l"] == 83600 and fp["method_stop"] == 80000 and fp["ref"] == 95000
    fp = C.final_prices(o, 104000, 12)  # 보유: 104,000 × 0.88 = 91,520 → 호가 100원 올림 91,600
    assert fp["l"] == 91600, fp
    fp = C.final_prices(o, None, 12, {"b": 90000, "s": 150000, "l": 85000})
    assert fp["src"] == "확정" and fp["l"] == 85000 and fp["rec"]["l"] == 83600
    assert C.signal(80000, fp)[1] == "손절" and C.signal(160000, fp)[1] == "매도" and C.signal(90000, fp)[1] == "매수"
    usd = obj(cur="USD", px=450)
    usd["p"] = {"b": 412, "s": 520, "l": 300}
    assert C.final_prices(usd, 410, 12)["l"] == 360.8


def test_rebalance_matches_mockup():
    """대시보드 예시 화면의 숫자와 같은지 (총 1억, 환율 1,400)"""
    hold = {"MSFT": {"qty": 31}, "GOOGL": {"qty": 48}, "AMZN": {"qty": 45}, "삼성전자": {"qty": 51},
            "SK하이닉스": {"qty": 24}, "KB금융": {"qty": 80}}
    tg = {"MSFT": 18, "GOOGL": 14, "AMZN": 13, "삼성전자": 10, "SK하이닉스": 10, "KB금융": 10, "현금": 25}
    q = {"MSFT": {"px": 450, "cur": "USD"}, "GOOGL": {"px": 180, "cur": "USD"}, "AMZN": {"px": 220, "cur": "USD"},
         "삼성전자": {"px": 160000, "cur": "KRW"}, "SK하이닉스": {"px": 900000, "cur": "KRW"}, "KB금융": {"px": 120000, "cur": "KRW"}}
    p = RB.plan(hold, tg, q, 1400, 15154000, {"삼성전자"})
    act = {r["n"]: r["action"] for r in p["rows"]}
    assert round(p["total_krw"]) == 100000000
    assert act == {"MSFT": "매도 2주", "GOOGL": "매수 7주", "AMZN": "매도 2주", "삼성전자": "보류 · 손절 경보",
                   "SK하이닉스": "매도 12주", "KB금융": "매수 3주"}, act
    assert next(r for r in p["rows"] if r["n"] == "SK하이닉스")["force_trim"]
    assert abs(p["post_cash_weight"] - 25.7) < 0.05 and p["valid"]
    q2 = {k: {**v, "market": "US" if v["cur"] == "USD" else "KR"} for k, v in q.items()}
    pm = RB.plan(hold, tg, q2, 1400, 15154000, {"삼성전자"}, market_targets={"KR": 30, "US": 45})
    kr, us = pm["by_market"]
    assert kr["label"] == "국내" and kr["count"] == 3 and abs(kr["weight"] - 39.36) < 0.01 and kr["target_sum"] == 30
    assert us["count"] == 3 and abs(us["weight"] - 45.486) < 0.01 and us["policy"] == 45
    f = RV.rule_findings([], {"markets": [{"label": "국내", "weight": kr["weight"], "policy": 30, "target_sum": 30},
                                          {"label": "해외", "weight": us["weight"], "policy": 45, "target_sum": 44}], "market_gap_pct": 5})
    assert [x["text"] for x in f] == ["국내 비중 39.4%가 투자원칙 배분 30%와 +9.4%p 차이납니다.", "해외 목표 합계 44.0%가 투자원칙 배분 45%와 다릅니다."], f
    csv_m = RB.to_csv(pm, "x")
    assert csv_m.splitlines()[2].startswith("국내,") and "\n해외,MSFT" in csv_m
    csv_text = RB.to_csv(p, "2026-12-21 11:25")
    assert csv_text.startswith("\ufeff") and "FORCE_TRIM_CAP" in csv_text and "손절 경보로 매수 보류" in csv_text
    bad = RB.plan(hold, {**tg, "MSFT": 25, "현금": 18}, q, 1400, 15154000)
    assert not bad["valid"] and len(bad["issues"]) == 2


def test_review_rules():
    items = [{"n": "KB금융", "cur": "KRW", "px": 120000, "ref": 104000, "b": 121500, "s": 158000, "l": 80000}]
    f = RV.rule_findings(items, {"weights": {"SK하이닉스": 21.6}, "cash_weight": 15.2, "cap_pct": 20, "cash_min_pct": 25})
    lv = [x["level"] for x in f]
    assert lv[0] == "위반" and "투자원칙 손절선" in f[0]["text"]
    assert sum(1 for x in f if "상한" in x["text"]) == 1 and sum(1 for x in f if "현금" in x["text"]) == 1


def test_llm_review_mocked():
    with tempfile.TemporaryDirectory() as d:
        cfg = {"llm": {"enabled": True, "daily_limit": 2, "model": "claude-sonnet-5-5"}}
        sent = {}

        def fake(body, headers):
            sent.update(body=body, headers=headers)
            return 200, {"model": "claude-sonnet-5-5", "usage": {"input_tokens": 900, "output_tokens": 120},
                         "content": [{"type": "text", "text": '설명 {"summary": "요약", "findings": [{"level": "경고", "text": "집중"}, {"level": "이상", "text": "x"}]}'}]}
        r = RV.llm_review({"종목": []}, cfg, "sk-test", d, http_post=fake)
        assert r["ok"] and r["findings"][0]["level"] == "경고" and r["findings"][1]["level"] == "참고"
        assert sent["headers"]["x-api-key"] == "sk-test" and "투자 자문가가 아니며" in sent["body"]["system"]
        RV.llm_review({}, cfg, "sk-test", d, http_post=fake)
        r3 = RV.llm_review({}, cfg, "sk-test", d, http_post=fake)
        assert not r3["ok"] and "한도" in r3["error"]
        assert not RV.llm_review({}, cfg, None, d)["ok"]


def test_toss_readonly_and_token_cache():
    with tempfile.TemporaryDirectory() as d:
        calls = []

        def http(method, url, headers, params, data):
            calls.append((method, url))
            if url.endswith("/oauth2/token"):
                assert data["grant_type"] == "client_credentials" and data["client_id"] == "cid"
                return 200, {}, {"access_token": "T1", "expires_in": 3600}
            if url.endswith("/api/v1/prices"):
                assert headers["Authorization"] == "Bearer T1"
                return 200, {}, {"result": [{"symbol": "005930", "currentPrice": {"value": "160,000"}}, {"symbol": "AAPL", "price": 270.5}]}
            if url.endswith("/api/v1/exchange-rate"):
                return 200, {}, {"result": {"rate": 1400.5}}
            return 404, {}, {}
        c = toss.TossClient("cid", "sec", d, http=http)
        assert c.prices(["005930", "AAPL"]) == {"005930": 160000.0, "AAPL": 270.5}
        assert c.exchange_rate() == 1400.5
        c2 = toss.TossClient("cid", "sec", d, http=http)  # 새 인스턴스도 캐시된 토큰 사용
        c2.prices(["005930"])
        assert sum(1 for m, u in calls if u.endswith("/oauth2/token")) == 1
        for bad in (lambda: c._send("GET", "/api/v1/orders"), lambda: c._send("POST", "/api/v1/orders"),
                    lambda: c._send("DELETE", "/api/v1/orders/1")):
            try:
                bad()
                raise AssertionError("주문 경로가 막히지 않음")
            except toss.TossError:
                pass
        assert not hasattr(c, "order") and not hasattr(c, "place_order")


def test_toss_ip_denied():
    with tempfile.TemporaryDirectory() as d:
        c = toss.TossClient("cid", "sec", d, http=lambda *a: (403, {}, {"error": "access_denied"}))
        try:
            c.token()
            raise AssertionError
        except toss.TossError as e:
            assert "허용 IP" in str(e)


def test_dart_parse():
    xml = ("<result><list><corp_code>00126380</corp_code><corp_name>삼성전자</corp_name><stock_code>005930</stock_code></list>"
           "<list><corp_code>00999999</corp_code><corp_name>비상장</corp_name><stock_code> </stock_code></list></result>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("CORPCODE.xml", xml)
    assert dart.parse_corpcode_zip(buf.getvalue()) == {"005930": "00126380"}
    resp = {"status": "000", "list": [
        {"fs_div": "CFS", "bsns_year": "2025", "account_nm": "매출액", "thstrm_amount": "300,000"},
        {"fs_div": "CFS", "account_nm": "영업이익", "thstrm_amount": "45,000"},
        {"fs_div": "CFS", "account_nm": "자산총계", "thstrm_amount": "500,000"},
        {"fs_div": "CFS", "account_nm": "부채총계", "thstrm_amount": "125,000"},
        {"fs_div": "CFS", "account_nm": "자본총계", "thstrm_amount": "375,000"},
        {"fs_div": "OFS", "account_nm": "매출액", "thstrm_amount": "1"}]}
    v = dart.parse_accounts(resp)
    assert v["fs_div"] == "CFS" and abs(v["eq"] - 75) < 1e-9 and abs(v["debt_ratio"] - 33.333) < 0.01 and abs(v["opm"] - 15) < 1e-9
    assert dart.parse_accounts({"status": "013"}) is None
    with tempfile.TemporaryDirectory() as d:
        def get(url, params):
            if url.endswith("corpCode.xml"):
                return 200, buf.getvalue()
            return 200, json.dumps(resp).encode()
        dc = dart.DartClient("k", d, http_get=get)
        assert dc.financials("005930")["year"] == "2025" and dc.financials("999999") is None


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"OK: {n}개 테스트 통과")
