"""웹앱 계산 엔진(web/engine.js)과 파이썬 엔진(methodology·charter)이 같은 결과를 내는지 확인 (node 필요)
- 예시 데이터 13종목, 대시보드 관심 5종목(REAL5), 가상 20종목 × 여러 설정(가중치·켈리·상한·종목 수·국면·내 매수가·확정가)"""
import json
import os
import random
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tests"))
import charter as C  # noqa: E402
import methodology as M  # noqa: E402
from test_methodology import QUAL as QUAL5, rows as real5_rows  # noqa: E402

random.seed(11)
CH = {"stop_pct": 12, "cash_pct": 25}


def py_run(rows, qual, st, own, ov):
    ev = M.evaluate(rows, qual, st, own)
    fps = {o["r"]["n"]: C.final_prices(o, own.get(o["r"]["n"]), CH["stop_pct"], ov.get(o["r"]["n"])) for o in ev["results"]}
    al = C.allocation(ev["top"]["final"], fps, ev["settings"]["kelly_fraction"], ev["regime"], ev["settings"]["cap_pct"], CH["cash_pct"])
    return summarize(ev, fps, al)


def summarize(ev, fps, al):
    rnd = lambda x: None if x is None else round(x, 4)
    return {
        "regime": ev["regime"]["k"],
        "res": [[o["r"]["n"], o["ms"], o["qs"], o["bs"], o["ss"], o["fs"], o["color"],
                 None if not o["p"] else [rnd(o["p"]["b"]), rnd(o["p"]["s"]), rnd(o["p"]["l"])]] for o in ev["results"]],
        "fps": {n: None if not v else [v["b"], v["s"], v["l"], v["charter_stop"], v["src"]] for n, v in fps.items()},
        "top": {k: [o["r"]["n"] for o in v] for k, v in ev["top"].items()},
        "kelly": [rnd(o["kelly"]["f"]) for o in ev["top"]["final"]],
        "alloc": [[i["n"], rnd(i["f"]), i.get("why")] for i in al["items"]], "eq": rnd(al["equity"]),
    }


def gen_rows(k):
    out = []
    for i in range(k):
        px = random.choice([9840, 32000, 58000, 142000, 267500, 1225000])
        out.append({"n": f"T{i:02d}", "s": random.choice(["IT", "금융", "소재", "통신"]), "cur": "KRW",
                    "dy": round(random.uniform(0, 9), 2), "po": round(random.uniform(0, 95), 1), "pbr": round(random.uniform(0.3, 5), 2),
                    "per": random.choice([0, round(random.uniform(3, 40), 1)]), "eq": round(random.uniform(5, 85), 1),
                    "opm": round(random.uniform(-5, 40), 1), "yr": random.randint(0, 9), "cut": random.random() < 0.15,
                    "px": px, "m60": round(px * random.uniform(0.85, 1.15)), "m120": round(px * random.uniform(0.8, 1.2)),
                    "ret": round(random.uniform(-30, 60), 1), "rsi": round(random.uniform(25, 85)), "atr": round(px * random.uniform(0.01, 0.05))})
    return out


cases = []
real5 = [{**r, "cur": "KRW"} for r in real5_rows()]
cases.append((real5, QUAL5, {}, {}, {}))
cases.append((real5, QUAL5, {"weights": {"m": 2, "q": 8, "b": 3, "s": 0}, "kelly_fraction": 1, "cap_pct": 15, "n_pick": 3, "stop_pct": 7},
              {"현대차": 300000}, {"삼성전자": {"b": 170000, "s": 260000, "l": 165000}}))
for t in range(30):
    rows = gen_rows(20)
    mk = {k: random.random() < 0.4 for k in ["h1", "h2", "h3", "h4", "h5", "h6", "h7", "h8", "f1", "f2", "f3", "f4", "f5", "f6", "f7"]}
    stf = {r["n"]: {k: random.random() < 0.2 for k in ("lead", "theme", "peak", "tpcut", "ret", "est")} for r in rows[:8]}
    st = {"weights": {k: random.randint(0, 10) for k in "mqbs"}, "kelly_fraction": random.choice([0.25, 0.5, 1]),
          "cap_pct": random.choice([10, 15, 20]), "n_pick": random.choice([3, 4, 5]), "stop_pct": random.choice([5, 10, 15])}
    if not any(st["weights"].values()):
        st["weights"]["m"] = 1
    own = {r["n"]: round(r["px"] * random.uniform(0.7, 1.2)) for r in rows[:5]}
    cases.append((rows, {"market": mk, "stocks": stf}, st, own, {}))

py = [py_run(*c) for c in cases]
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
    f.write(f"""const ENG=require({json.dumps(os.path.join(BASE, 'web', 'engine.js'))});
const cases={json.dumps(cases, ensure_ascii=False)};const CH={json.dumps(CH)};
const rnd=x=>x==null?null:Math.round(x*1e4)/1e4;
const out=cases.map(([rows,qual,st,own,ov])=>{{const ev=ENG.run(rows,qual,st,own,ov,CH);
 return {{regime:ev.regime.k,res:ev.results.map(o=>[o.r.n,o.ms,o.qs,o.bs,o.ss,o.fs,o.color,o.p?[rnd(o.p.b),rnd(o.p.s),rnd(o.p.l)]:null]),
 fps:Object.fromEntries(Object.entries(ev.fps).map(([n,v])=>[n,v?[v.b,v.s,v.l,v.charter_stop,v.src]:null])),
 top:Object.fromEntries(Object.entries(ev.top).map(([k,v])=>[k,v.map(o=>o.r.n)])),kelly:ev.top.final.map(o=>rnd(o.kelly.f)),
 alloc:ev.alloc.items.map(i=>[i.n,rnd(i.f),i.why??null]),eq:rnd(ev.alloc.equity)}}}});
console.log(JSON.stringify(out));""")
js = json.loads(subprocess.check_output(["node", f.name]))


def close(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return a is not None and b is not None and abs(a - b) <= 1e-3 * max(1, abs(a))
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
    return a == b


bad = [i for i in range(len(cases)) if not close(json.loads(json.dumps(py[i])), js[i])]
if bad:
    i = bad[0]
    for k in py[i]:
        if not close(json.loads(json.dumps(py[i][k])), js[i][k]):
            print("불일치", i, k, "\nPY", json.dumps(py[i][k], ensure_ascii=False)[:600], "\nJS", json.dumps(js[i][k], ensure_ascii=False)[:600])
            break
    raise SystemExit(f"불일치 {len(bad)}건")
print(f"OK: 웹앱 엔진과 파이썬 엔진 일치 ({len(cases)}개 경우, 종목 {sum(len(c[0]) for c in cases)}개)")
