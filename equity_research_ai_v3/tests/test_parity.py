"""웹앱(JS) ruleFindings 와 review.py rule_findings 가 같은 결과를 내는지 확인 (node 필요)"""
import json, os, random, re, subprocess, sys, tempfile
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
import review as RV

src = open(os.path.join(BASE, "web", "app.html"), encoding="utf-8").read()
rules = re.search(r"// @@rules-start(.*?)// @@rules-end", src, re.S).group(1)
random.seed(7)
cases = []
for _ in range(300):
    cur = random.choice(["KRW", "USD"])
    px = random.choice([180.0, 450.0, 120000.0, 900000.0])
    items = [{"n": f"S{i}", "cur": cur, "px": px, "ref": px * random.uniform(0.6, 1.4),
              "b": px * random.uniform(0.6, 1.2), "s": px * random.uniform(0.8, 1.7), "l": px * random.uniform(0.5, 1.1)} for i in range(3)]
    port = {"weights": {"A": random.uniform(5, 30), "B": random.uniform(5, 30)}, "cash_weight": random.uniform(5, 40),
            "cap_pct": 20, "cash_min_pct": 25, "market_gap_pct": 5,
            "markets": [{"label": "국내", "weight": random.uniform(10, 50), "policy": 30, "target_sum": random.choice([30, 30, 27.5])},
                        {"label": "해외", "weight": random.choice([None, random.uniform(20, 60)]), "policy": 45, "target_sum": 45}]}
    cases.append((items, port))
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
    f.write(rules + "\nconst cases=" + json.dumps(cases) + ";\nconsole.log(JSON.stringify(cases.map(([i,p])=>ruleFindings(i,p,12).map(x=>x.level+'|'+x.text))));")
js = json.loads(subprocess.check_output(["node", f.name]))
py = [[x["level"] + "|" + x["text"] for x in RV.rule_findings(i, p, 12)] for i, p in cases]
bad = [k for k in range(len(cases)) if js[k] != py[k]]
assert not bad, (bad[:3], js[bad[0]], py[bad[0]])
print(f"OK: 규칙 점검 JS·파이썬 일치 ({len(cases)}개 경우, 항목 {sum(map(len, py))}개)")
