"""web/app.html + 예시 데이터 → web/index.html  (python build_web.py)
예시 데이터는 가상 시세(GBM)·데모 재무로 계산한 결과이며, NAS 연결 없이도 화면을 둘러볼 수 있게 내장한다."""
import json
import os
import tempfile

BASE = os.path.dirname(os.path.abspath(__file__))
os.environ["ERA_DATA_DIR"] = tempfile.mkdtemp(prefix="era3_demo_")

import pipeline as P  # noqa: E402
from common import load_config  # noqa: E402

cfg = load_config()
v = P.full_run(cfg, demo=True, log=lambda *a: None)
st = P.load_json("portfolio_state.json")
v["meta"] = {"demo": True, "names": [it["name"] for it in cfg["watchlist"]], "extra": [],
             "charter_targets": cfg["charter"]["default_targets"],
             "status": {"running": False, "last_full": v["asof"], "last_error": None},
             "llm": {"enabled": False, "model": cfg["llm"]["model"], "limit": cfg["llm"]["daily_limit"], "today": 0},
             "sources": {"toss": False, "toss_account": False, "dart": False, "quotes": {}},
             "state": {k: st.get(k) for k in ("holdings", "cash_krw", "fx", "targets", "qualitative", "price_overrides",
                                               "method_settings", "candidates", "picks", "my_buys", "watch_extra")}}
data = json.dumps(v, ensure_ascii=False, default=float).replace("</", "<\\/")
html = open(os.path.join(BASE, "web", "app.html"), encoding="utf-8").read()
engine = open(os.path.join(BASE, "web", "engine.js"), encoding="utf-8").read()
invest = open(os.path.join(BASE, "web", "invest_module.js"), encoding="utf-8").read()
agent = open(os.path.join(BASE, "web", "agent_module.js"), encoding="utf-8").read()
html = html.replace("/*ENGINE_JS*/", engine.replace("</", "<\\/")).replace("/*INVEST_JS*/", invest.replace("</script", "<\\/script")).replace("/*AGENT_JS*/", agent.replace("</script", "<\\/script"))
html = html.replace("/*DEMO_JSON*/", data)
open(os.path.join(BASE, "web", "index.html"), "w", encoding="utf-8").write(html)
print(f"web/index.html ({len(html) // 1024} KB, 예시 {len(v['stocks'])}종목)")
