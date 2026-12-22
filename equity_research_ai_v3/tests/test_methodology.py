"""대시보드(JS) 계산 결과와 파이썬 이식본이 같은지 확인하는 회귀 테스트.
기준값: 대시보드 '관심 5종목 불러오기' + '2026년 12월 상황' 체크 상태에서 나온 숫자."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from methodology import evaluate, round_price

REAL5 = """삼성전자,반도체,1.0,6,1.91,5.59,75,45,1,N,178100,200000,230000,62,40,8000
SK하이닉스,반도체,0.25,1,7.13,4.66,70,70,1,N,1225000,1450000,1700000,108,42,60000
현대차,자동차,3.77,34,0.62,9.59,36,6,4,N,274500,290000,380000,-3,45,11000
한화에어로스페이스,방산,1.10,25,3.38,22.3,31,11.6,3,N,636000,720000,880000,-28,40,28000
안랩,보안SW,0.43,35,7.59,80.2,80,8,0,N,322500,170000,120000,437,85,38000"""
KEYS = "n s dy po pbr per eq opm yr cut px m60 m120 ret rsi atr".split()

def rows():
    out = []
    for line in REAL5.splitlines():
        c = line.split(",")
        r = dict(zip(KEYS, c))
        for k in KEYS[2:]:
            if k != "cut":
                r[k] = float(r[k])
        r["cut"] = c[9].upper().startswith("Y")
        out.append(r)
    return out

QUAL = {"market": {k: True for k in ["f1", "f2", "f3", "f6", "f7", "h6", "h7"]},
        "stocks": {"삼성전자": {"peak": 1, "tpcut": 1, "est": 1, "ret": 1},
                   "SK하이닉스": {"peak": 1, "tpcut": 1, "est": 1, "ret": 1},
                   "현대차": {"tpcut": 1, "ret": 1}, "한화에어로스페이스": {"tpcut": 1, "est": 1}, "안랩": {"theme": 1}}}

# 대시보드 결과: (매수가, 매도가, 손절가, 통합점수)
EXPECTED = {"현대차": (342000, 562000, 186600, 50), "삼성전자": (216500, 336500, 116700, 46),
            "SK하이닉스": (956000, 1251000, 609000, 43), "안랩": (94900, 175000, 41750, 28),
            "한화에어로스페이스": (602000, 865000, 393500, 26)}

def test_matches_dashboard():
    res = evaluate(rows(), QUAL)
    assert res["regime"]["name"] == "공포"
    got = {o["r"]["n"]: (round_price(o["p"]["b"]), round_price(o["p"]["s"]), round_price(o["p"]["l"]), o["fs"])
           for o in res["results"]}
    assert got == EXPECTED, got
    assert [o["r"]["n"] for o in res["top"]["final"]] == ["현대차"]
    assert round(res["top"]["final"][0]["kelly"]["f"] * 100) == 14
    assert [(o["r"]["n"], o["qs"]) for o in res["top"]["q"]][:3] == [("안랩", 61), ("SK하이닉스", 56), ("삼성전자", 54)]
    assert [(o["r"]["n"], o["bs"]) for o in res["top"]["b"]][:2] == [("삼성전자", 77), ("SK하이닉스", 62)]

if __name__ == "__main__":
    test_matches_dashboard()
    print("OK: 대시보드와 동일한 결과")
