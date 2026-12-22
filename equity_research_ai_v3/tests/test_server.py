"""NAS API 서버 스모크 테스트 (데모 데이터, 외부 접속 없음)"""
import os, sys, tempfile
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
os.environ.update(ERA_DEMO="1", ERA_DATA_DIR=tempfile.mkdtemp(), APP_TOKEN="t" * 32)
os.environ.pop("ANTHROPIC_API_KEY", None)
from fastapi.testclient import TestClient
import server

c = TestClient(server.app)
H = {"Authorization": "Bearer " + "t" * 32}
assert c.get("/api/v3/health").json()["ok"]
assert c.get("/api/v3/view").status_code == 401
assert c.get("/api/v3/view", headers={"Authorization": "Bearer wrong"}).status_code == 401
v = c.get("/api/v3/view", headers=H).json()
assert len(v["stocks"]) == 13 and v["meta"]["names"][0] == "MSFT" and "charter_targets" in v["meta"]
r = c.get("/")
assert r.status_code == 200 and "EQUITY RESEARCH AI v3" in r.text and r.headers["x-frame-options"] == "DENY"
# 주문·중계 경로 없음
for path in ("/api/v2/toss/api/v1/orders", "/api/v3/orders", "/api/v1/orders"):
    assert c.post(path, headers=H, json={}).status_code in (404, 405), path
assert c.get("/docs").status_code == 404
# 목표 비중 20% 초과 차단
r = c.put("/api/v3/state", headers=H, json={"targets": {"MSFT": 25, "현금": 75}})
assert r.status_code == 422 and "20%" in r.json()["detail"]
assert c.put("/api/v3/state", headers=H, json={"targets": {"없는종목": 5}}).status_code == 422
# 확정: 투자원칙 손절선 아래 손절가는 409
kb = next(s for s in v["stocks"] if s["n"] == "KB금융")
bad = {"KB금융": {"b": kb["prices"]["b"], "s": kb["prices"]["s"], "l": kb["prices"]["charter_stop"] - 1000}}
r = c.put("/api/v3/prices", headers=H, json=bad)
assert r.status_code == 409 and r.json()["findings"][0]["level"] == "위반"
good = {"KB금융": {"b": 118000, "s": 170000, "l": kb["prices"]["charter_stop"] + 1000}}
v2 = c.put("/api/v3/prices", headers=H, json=good).json()
kb2 = next(s for s in v2["stocks"] if s["n"] == "KB금융")
assert kb2["prices"]["src"] == "확정" and kb2["prices"]["b"] == 118000
v3 = c.delete("/api/v3/prices/KB금융", headers=H).json()
assert next(s for s in v3["stocks"] if s["n"] == "KB금융")["prices"]["src"] == "추천"
# AI 점검: 키 없으면 꺼짐 안내 + 규칙 점검은 동작
r = c.post("/api/v3/review", headers=H, json={"draft": bad}).json()
assert r["rules"][0]["level"] == "위반" and r["llm"]["ok"] is False
# 주문표: 기본 목표는 합계 100 → CSV
r = c.get("/api/v3/orders.csv", headers=H)
assert r.status_code == 200 and r.content.startswith(b"\xef\xbb\xbf") and "rebalance_order_sheet_" in r.headers["content-disposition"]
# 목표 합계가 100이 아니면 409
c.put("/api/v3/state", headers=H, json={"targets": {"MSFT": 18, "현금": 25}})
assert c.get("/api/v3/orders.csv", headers=H).status_code == 409
# 정성 점검 저장 → 국면 변경
v4 = c.put("/api/v3/state", headers=H, json={"qualitative": {"market": {"h1": True, "h2": True, "h3": True}, "stocks": {}}}).json()
assert v4["regime"]["name"] == "과열"
# 보유 동기화는 키가 없으면 400
assert c.post("/api/v3/holdings/sync", headers=H).status_code == 400
# 투자 설정·CSV 후보·선택·내 매수가
c.put("/api/v3/state", headers=H, json={"qualitative": {"market": {"f1": True, "f2": True, "f3": True}, "stocks": {}}})
v5 = c.put("/api/v3/state", headers=H, json={
    "method_settings": {"weights": {"m": 2, "q": 8, "b": 3, "s": 0}, "kelly_fraction": 1, "cap_pct": 50, "n_pick": 3, "stop_pct": 8},
    "candidates": [{"n": "한빛통신", "s": "통신", "dy": 4.2, "po": 45, "pbr": 0.9, "per": 12, "eq": 55, "opm": 12, "yr": 6, "cut": False,
                    "px": 32000, "m60": 31000, "m120": 29500, "ret": 18, "rsi": 56, "atr": 576, "market": "KR", "code": "123456"}],
    "picks": ["한빛통신", "KB금융"], "my_buys": {"한빛통신": 30000}}).json()
assert v5["settings"]["cap_pct"] == 20 and v5["settings"]["n_pick"] == 3 and v5["settings"]["kelly_fraction"] == 1
assert any(u["n"] == "한빛통신" and u["source"] == "csv" for u in v5["universe"]) and v5["own_buys"]["한빛통신"] == 30000
hb = next(x for x in v5["stocks"] if x["n"] == "한빛통신")
assert hb["prices"]["ref"] == 30000 and hb["prices"]["l"] >= 26400 and len(v5["top"]["final"]) <= 3
assert all(i["f"] <= 0.20 + 1e-9 for i in v5["alloc"]["items"]) and v5["alloc"]["equity"] <= 0.75 + 1e-9
assert c.put("/api/v3/state", headers=H, json={"method_settings": {"kelly_fraction": 0.3}}).status_code == 422
assert c.put("/api/v3/state", headers=H, json={"method_settings": {"weights": {"m": 0, "q": 0, "b": 0, "s": 0}}}).status_code == 422
assert c.put("/api/v3/state", headers=H, json={"picks": ["없는종목"]}).status_code == 422
# 후보 → 관심종목 추가 (KR 코드 6자리 검증)
assert c.post("/api/v3/watchlist", headers=H, json={"name": "한빛통신", "code": "12AB", "market": "KR"}).status_code == 422
r = c.post("/api/v3/watchlist", headers=H, json={"name": "한빛통신", "code": "123456", "market": "KR", "sector": "통신"})
assert r.status_code == 200, r.text
import time; time.sleep(1.5)
st = server.state()
assert st["watch_extra"][0]["name"] == "한빛통신" and not any(x["n"] == "한빛통신" for x in st["candidates"])
assert "한빛통신" in server.names_now()
assert c.post("/api/v3/watchlist", headers=H, json={"name": "MSFT", "code": "MSFT", "market": "US"}).status_code == 409
assert c.delete("/api/v3/watchlist/MSFT", headers=H).status_code == 404
assert c.delete("/api/v3/watchlist/한빛통신", headers=H).status_code == 200
print("OK: 서버 스모크 테스트 통과")
