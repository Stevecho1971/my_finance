"""AI 에이전트 최종 점검 테스트 — Claude API 대신 가짜 응답으로 도구 호출 흐름을 검증 (외부 접속 없음)"""
import json, os, sys, tempfile
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
os.environ.update(ERA_DEMO="1", ERA_DATA_DIR=tempfile.mkdtemp(), APP_TOKEN="t" * 32)
os.environ.pop("ANTHROPIC_API_KEY", None)
from fastapi.testclient import TestClient
import server, agent as AG

c = TestClient(server.app)
H = {"Authorization": "Bearer " + "t" * 32}
v = c.get("/api/v3/view", headers=H).json()
kb = next(s for s in v["stocks"] if s["n"] == "KB금융")
cs = kb["prices"]["charter_stop"]

# 1) 키 없으면 꺼짐 안내, 마지막 메시지가 질문이 아니면 거절, 역할 검증
r = c.post("/api/v3/agent", headers=H, json={"messages": [{"role": "user", "content": "점검해줘"}]}).json()
assert r["ok"] is False and "ANTHROPIC_API_KEY" in r["error"]
assert c.post("/api/v3/agent", headers=H, json={"messages": [{"role": "system", "content": "x"}]}).status_code == 422
assert c.post("/api/v3/agent", headers=H, json={"messages": [{"role": "user", "content": "x"}], "draft": {"없는종목": {"b": 1, "s": 2, "l": 1}}}).status_code == 422
try:
    AG.clean_messages([{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]); raise SystemExit("마지막 assistant 허용됨")
except ValueError:
    pass

# 2) 도구 상자 단독
def view_for(d):
    s2 = server.state(); s2["price_overrides"] = {**(s2.get("price_overrides") or {}), **d}
    vv = server.view(s2); return vv, vv["review"]
tb = AG.Toolbox(view_for, {})
pf = tb.run("get_portfolio", {})
assert pf["투자원칙"]["stop_pct"] == 12 and len(pf["종목"]) == 13 and pf["시장별"][0]["시장"] == "국내"
st = tb.run("get_stock", {"name": "KB금융"})
assert st["가격"]["투자원칙 손절선"] == cs and len(st["Gate"]) == 9
assert "error" in tb.run("get_stock", {"name": "없는종목"})
bad = tb.run("check_prices", {"name": "KB금융", "buy": kb["prices"]["b"], "sell": kb["prices"]["s"], "stop": cs - 1000})
assert bad["위반"] is True and "투자원칙 손절선" in bad["이 종목 규칙점검"][0]
assert tb.run("propose_prices", {"name": "KB금융", "buy": kb["prices"]["b"], "sell": kb["prices"]["s"], "stop": cs - 1000, "reason": "x"})["ok"] is False
assert tb.proposals == []
ok = tb.run("propose_prices", {"name": "KB금융", "buy": 118000, "sell": 170000, "stop": cs + 1000, "reason": "손익비 개선"})
assert ok["ok"] and tb.proposals[0]["n"] == "KB금융" and tb.proposals[0]["l"] == cs + 1000
assert tb.run("get_rebalance", {})["시장별"][1]["시장"] == "해외"
assert "error" in tb.run("place_order", {"name": "KB금융"})          # 주문 도구 없음
assert {t["name"] for t in AG.TOOLS} == set(AG.TOOL_LABEL)          # 도구 5개, 모두 읽기·제안
# 저장되지 않았는지
assert "KB금융" not in (server.state().get("price_overrides") or {})

# 3) 가짜 Claude: get_stock → check → propose → 답변
calls = []
def fake(body, headers):
    calls.append(body)
    assert headers["x-api-key"] == "k" and "snapshot" in body["system"] and len(body["tools"]) == 5
    step = len(calls)
    if step == 1:
        return 200, {"stop_reason": "tool_use", "usage": {"input_tokens": 100, "output_tokens": 10},
                     "content": [{"type": "text", "text": "확인해볼게요."},
                                 {"type": "tool_use", "id": "t1", "name": "get_stock", "input": {"name": "KB금융"}},
                                 {"type": "tool_use", "id": "t2", "name": "get_portfolio", "input": {}}]}
    if step == 2:
        res = {b["tool_use_id"]: json.loads(b["content"]) for b in body["messages"][-1]["content"]}
        assert res["t1"]["종목"] == "KB금융" and "규칙점검" in res["t2"]
        assert body["messages"][-2]["role"] == "assistant"
        return 200, {"stop_reason": "tool_use", "usage": {"input_tokens": 200, "output_tokens": 20},
                     "content": [{"type": "tool_use", "id": "t3", "name": "propose_prices",
                                  "input": {"name": "KB금융", "buy": 118000, "sell": 170000, "stop": cs + 1000, "reason": "손익비 1:1.5 이상"}}]}
    return 200, {"stop_reason": "end_turn", "usage": {"input_tokens": 300, "output_tokens": 30},
                 "content": [{"type": "text", "text": "KB금융 손절가를 투자원칙 손절선 위로 올리는 제안을 남겼어요."}]}

dd = os.environ["ERA_DATA_DIR"]
out = AG.chat([{"role": "user", "content": "확정 전에 KB금융 점검해줘"}], AG.Toolbox(view_for, {}), {"llm": {"enabled": True}}, "k", dd, http_post=fake)
assert out["ok"], out
assert out["reply"].startswith("KB금융") and len(calls) == 3
assert [t["tool"] for t in out["tools"]] == ["get_stock", "get_portfolio", "propose_prices"]
assert out["proposals"][0]["b"] == 118000 and out["tokens"] == {"in": 600, "out": 60} and out["calls_today"] == 1

# 4) 한도: daily_limit 1 이면 두 번째는 거절 (review 와 같은 사용량 파일)
r2 = AG.chat([{"role": "user", "content": "다시"}], AG.Toolbox(view_for, {}), {"llm": {"enabled": True, "daily_limit": 1}}, "k", dd, http_post=fake)
assert r2["ok"] is False and "한도" in r2["error"]

# 5) 무한 도구 호출 방지
def loop(body, headers):
    return 200, {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "x%d" % len(body["messages"]), "name": "get_portfolio", "input": {}}]}
r3 = AG.chat([{"role": "user", "content": "계속"}], AG.Toolbox(view_for, {}), {"llm": {"enabled": True}}, "k", tempfile.mkdtemp(), http_post=loop)
assert r3["ok"] and len(r3["tools"]) <= AG.MAX_STEPS + 1

# 6) API 오류 전달
r4 = AG.chat([{"role": "user", "content": "x"}], AG.Toolbox(view_for, {}), {"llm": {"enabled": True}}, "k", tempfile.mkdtemp(),
             http_post=lambda b, h: (529, {"error": {"message": "overloaded"}}))
assert r4["ok"] is False and "529" in r4["error"]
print("OK: AI 에이전트 테스트 통과 (도구 5개, 제안만, 한도·반복 제한)")
