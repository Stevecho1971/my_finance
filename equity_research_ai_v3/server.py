"""
EQUITY RESEARCH AI v3.0 — NAS API 서버 (FastAPI)

- 화면(web/index.html)과 /api/v3/* 를 같은 주소에서 제공 → CORS 불필요, 다른 출처 요청은 받지 않음
- 모든 API 는 접속 토큰(APP_TOKEN) 필수. 증권사·DART·Claude 키는 서버 환경변수에만 있고 화면으로 내려가지 않음
- 토스증권 주문 경로를 중계하는 엔드포인트는 없음 (조회 전용). 주문표 CSV 만 내려줌

실행:  uvicorn server:app --host 0.0.0.0 --port 8000     (Docker: docker compose up -d)
데모:  ERA_DEMO=1 uvicorn server:app --port 8000
"""

from __future__ import annotations

import asyncio
import hmac
import os
import secrets
import threading
from copy import deepcopy
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:  # noqa: BLE001
    pass

DEMO = os.environ.get("ERA_DEMO") == "1"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if DEMO:
    os.environ.setdefault("ERA_DATA_DIR", os.path.join(BASE_DIR, "data_demo"))

import pipeline as P  # noqa: E402
import rebalance as RB  # noqa: E402
import review as RV  # noqa: E402
import agent as AG  # noqa: E402
from common import KST, load_config  # noqa: E402

CFG = load_config(os.environ.get("ERA_CONFIG"))
NAMES = [it["name"] for it in CFG["watchlist"]]
LOCK = threading.Lock()
STATUS = {"running": False, "last_full": None, "last_quotes": None, "last_error": None}


# ═══════════════ 접속 토큰 ═══════════════
def _app_token() -> str:
    tok = os.environ.get("APP_TOKEN", "").strip()
    if tok:
        if len(tok) < 24:
            raise SystemExit("APP_TOKEN 은 24자 이상이어야 합니다")
        return tok
    path = P.data_path("app_token.txt")
    if os.path.exists(path):
        return open(path, encoding="utf-8").read().strip()
    tok = secrets.token_urlsafe(32)
    with open(path, "w", encoding="utf-8") as f:
        f.write(tok)
    os.chmod(path, 0o600)
    print(f"[안내] APP_TOKEN 이 없어 새로 만들었습니다: {path} 파일을 확인해 웹앱 설정에 입력하세요")
    return tok


TOKEN = _app_token()


def auth(request: Request) -> None:
    h = request.headers.get("authorization", "")
    given = h[7:] if h.lower().startswith("bearer ") else ""
    if not given or not hmac.compare_digest(given.encode(), TOKEN.encode()):
        raise HTTPException(401, "접속 토큰이 필요합니다")


app = FastAPI(title="EQUITY RESEARCH AI v3", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' "
                                               "https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; "
                                               "connect-src 'self'; frame-ancestors 'none'")
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ═══════════════ 데이터 ═══════════════
def base_data() -> dict:
    b = P.load_json("base.json")
    if b is None:
        P.full_run(CFG, demo=DEMO)
        b = P.load_json("base.json")
    return b


def state() -> dict:
    s = P.load_json("portfolio_state.json")
    if s is None:
        s = P.default_state(CFG, DEMO)
        P.save_json("portfolio_state.json", s)
    return s


def save_state(s: dict) -> None:
    s["updated_at"] = datetime.now(KST).isoformat(timespec="seconds")
    P.save_json("portfolio_state.json", s)


def view(st: dict | None = None) -> dict:
    v = P.assemble(base_data(), st or state(), CFG, P.load_json("quotes.json", {}))
    lc = CFG.get("llm") or {}
    v["meta"] = {
        "demo": DEMO, "names": names_now(st or state()), "extra": [w["name"] for w in (st or state()).get("watch_extra") or []],
        "status": STATUS,
        "charter_targets": (CFG.get("charter") or {}).get("default_targets") or {},
        "llm": {"enabled": bool(lc.get("enabled", True) and os.environ.get("ANTHROPIC_API_KEY")),
                "model": lc.get("model"), "limit": lc.get("daily_limit", 60), "today": RV.usage_today(P.data_dir())},
        "sources": {"toss": bool(os.environ.get("TOSS_CLIENT_ID")), "toss_account": bool(os.environ.get("TOSS_ACCOUNT")),
                    "dart": bool(os.environ.get("DART_API_KEY")), "quotes": P.load_json("quotes.json", {})},
        "state": {k: st_v for k, st_v in (st or state()).items() if k in ("holdings", "cash_krw", "fx", "targets", "qualitative",
                  "price_overrides", "updated_at", "method_settings", "candidates", "picks", "my_buys", "watch_extra")},
    }
    return v


# ═══════════════ 입력 검증 ═══════════════
class Holding(BaseModel):
    qty: float = Field(ge=0, le=1e9)
    avg: float | None = Field(default=None, ge=0, le=1e10)


class StatePatch(BaseModel):
    holdings: dict[str, Holding] | None = None
    cash_krw: float | None = Field(default=None, ge=0, le=1e13)
    fx: float | None = Field(default=None, gt=0, le=1e5)
    targets: dict[str, float] | None = None
    qualitative: dict | None = None
    method_settings: MethodSettings | None = None
    candidates: list[Candidate] | None = Field(default=None, max_length=60)
    picks: list[str] | None = Field(default=None, max_length=5)
    my_buys: dict[str, float] | None = None


class PriceSet(BaseModel):
    b: float = Field(gt=0)
    s: float = Field(gt=0)
    l: float = Field(gt=0)


class MethodSettings(BaseModel):
    weights: dict[str, float] | None = None
    kelly_fraction: float | None = None
    cap_pct: float | None = Field(default=None, ge=1, le=100)
    n_pick: int | None = Field(default=None, ge=3, le=5)
    stop_pct: float | None = Field(default=None, ge=1, le=50)


class Candidate(BaseModel):
    """종목 스크리닝 CSV 후보 1행 (16열 + 선택: 시장·코드)"""
    n: str = Field(min_length=1, max_length=40)
    s: str = Field(default="", max_length=40)
    dy: float | None = None
    po: float | None = None
    pbr: float | None = None
    per: float | None = None
    eq: float | None = None
    opm: float | None = None
    yr: float | None = None
    cut: bool = False
    px: float | None = Field(default=None, ge=0)
    m60: float | None = None
    m120: float | None = None
    ret: float | None = None
    rsi: float | None = None
    atr: float | None = None
    market: str = Field(default="KR", pattern="^(KR|US)$")
    code: str = Field(default="", max_length=20)


class WatchAdd(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9.\-]+$")
    market: str = Field(pattern="^(KR|US)$")
    exchange: str | None = Field(default=None, pattern="^(KOSPI|KOSDAQ)$")
    sector: str = Field(default="", max_length=40)


class ReviewReq(BaseModel):
    draft: dict[str, PriceSet] | None = None
    llm: bool = True


def names_now(st: dict | None = None) -> list[str]:
    st = st if st is not None else state()
    return NAMES + [w["name"] for w in st.get("watch_extra") or [] if w["name"] not in NAMES]


def universe_names(st: dict) -> set[str]:
    return set(names_now(st)) | {c["n"] for c in st.get("candidates") or []}


def _check_names(keys, allow_cash=False, pool=None):
    pool = pool if pool is not None else names_now()
    bad = [k for k in keys if k not in pool and not (allow_cash and k == RB.CASH)]
    if bad:
        raise HTTPException(422, f"관심종목에 없는 이름: {', '.join(bad)} (config.yaml watchlist 에 먼저 추가)")


# ═══════════════ API ═══════════════
@app.get("/api/v3/health")
def health():
    return {"ok": True, "demo": DEMO}


@app.get("/api/v3/view", dependencies=[Depends(auth)])
def get_view():
    return view()


@app.put("/api/v3/state", dependencies=[Depends(auth)])
def put_state(p: StatePatch):
    cap = float((CFG.get("charter") or {}).get("max_weight_pct", 20))
    with LOCK:
        s = state()
        if p.holdings is not None:
            _check_names(p.holdings)
            s["holdings"] = {k: v.model_dump() for k, v in p.holdings.items() if v.qty > 0}
        if p.targets is not None:
            _check_names(p.targets, allow_cash=True)
            over = [k for k, v in p.targets.items() if k != RB.CASH and v > cap]
            if over:
                raise HTTPException(422, f"단일 종목 목표 비중은 {cap:g}%를 넘을 수 없습니다: {', '.join(over)}")
            if any(v < 0 or v > 100 for v in p.targets.values()):
                raise HTTPException(422, "목표 비중은 0~100% 사이여야 합니다")
            s["targets"] = {k: round(float(v), 2) for k, v in p.targets.items() if v > 0 or k == RB.CASH}
        if p.cash_krw is not None:
            s["cash_krw"] = p.cash_krw
        if p.fx is not None:
            s["fx"] = p.fx
        if p.method_settings is not None:
            ms = p.method_settings.model_dump(exclude_none=True)
            if "weights" in ms:
                w = {k: float(ms["weights"].get(k, 0)) for k in ("m", "q", "b", "s")}
                if any(v < 0 or v > 10 for v in w.values()) or not any(w.values()):
                    raise HTTPException(422, "방법론 가중치는 0~10, 하나 이상은 0보다 커야 합니다")
                ms["weights"] = w
            if "kelly_fraction" in ms and ms["kelly_fraction"] not in (0.25, 0.5, 1):
                raise HTTPException(422, "켈리 배수는 ¼·½·1 중 하나입니다")
            if "cap_pct" in ms:
                ms["cap_pct"] = min(ms["cap_pct"], cap)
            s["method_settings"] = {**(s.get("method_settings") or {}), **ms}
        if p.candidates is not None:
            seen, cands = set(), []
            for c in p.candidates:
                if c.n in seen:
                    continue
                seen.add(c.n)
                cands.append(c.model_dump())
            s["candidates"] = cands
        if p.my_buys is not None:
            _check_names(p.my_buys, pool=universe_names(s))
            s["my_buys"] = {k: float(v) for k, v in p.my_buys.items() if v and v > 0}
        if p.picks is not None:
            _check_names(p.picks, pool=universe_names(s))
            s["picks"] = list(dict.fromkeys(p.picks))[:5]
        if p.qualitative is not None:
            m = {k: bool(v) for k, v in (p.qualitative.get("market") or {}).items() if k[:1] in "hf" and len(k) == 2}
            pool = universe_names(s)
            stocks = {n: {k: bool(v) for k, v in (fl or {}).items() if k in ("lead", "theme", "peak", "tpcut", "ret", "est")}
                      for n, fl in (p.qualitative.get("stocks") or {}).items() if n in pool}
            s["qualitative"] = {"market": m, "stocks": stocks}
        save_state(s)
        return view(s)


def _draft_findings(s: dict, draft: dict) -> tuple[dict, list]:
    s2 = deepcopy(s)
    s2["price_overrides"] = {**(s2.get("price_overrides") or {}), **{k: v.model_dump() for k, v in draft.items()}}
    v = view(s2)
    return v, v["review"]


@app.put("/api/v3/prices", dependencies=[Depends(auth)])
def confirm_prices(draft: dict[str, PriceSet]):
    """포트폴리오 확정: 규칙 점검에 '위반'이 있으면 저장하지 않는다"""
    _check_names(draft)
    with LOCK:
        s = state()
        v, rv = _draft_findings(s, draft)
        bad = [f for f in rv if f["level"] == "위반"]
        if bad:
            return JSONResponse({"detail": "투자원칙 위반이 있어 확정하지 않았습니다", "findings": bad}, status_code=409)
        s["price_overrides"] = {**(s.get("price_overrides") or {}), **{k: d.model_dump() for k, d in draft.items()}}
        save_state(s)
        return view(s)


@app.delete("/api/v3/prices/{name}", dependencies=[Depends(auth)])
def reset_price(name: str):
    with LOCK:
        s = state()
        (s.get("price_overrides") or {}).pop(name, None)
        save_state(s)
        return view(s)


@app.post("/api/v3/review", dependencies=[Depends(auth)])
def post_review(req: ReviewReq):
    s = state()
    draft = req.draft or {}
    _check_names(draft)
    v, rv = _draft_findings(s, draft) if draft else (view(s), None)
    rules = rv if rv is not None else v["review"]
    out = {"rules": rules, "at": datetime.now(KST).strftime("%H:%M:%S")}
    if req.llm:
        payload = RV.build_payload(v, {k: d.model_dump() for k, d in draft.items()})
        out["llm"] = RV.llm_review(payload, CFG, os.environ.get("ANTHROPIC_API_KEY"), P.data_dir())
    return out


class ChatMsg(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=AG.MAX_CHARS * 3)


class AgentReq(BaseModel):
    messages: list[ChatMsg] = Field(min_length=1, max_length=60)
    draft: dict[str, PriceSet] | None = None


@app.post("/api/v3/agent", dependencies=[Depends(auth)])
def post_agent(req: AgentReq):
    """AI 에이전트와 대화로 최종 점검. 도구는 읽기 전용이며 가격 변경은 '제안'만 돌려준다."""
    s = state()
    draft = {k: d.model_dump() for k, d in (req.draft or {}).items()}
    _check_names(draft)

    def view_for(d: dict):
        s2 = deepcopy(s)
        s2["price_overrides"] = {**(s2.get("price_overrides") or {}), **d}
        v = view(s2)
        return v, v["review"]

    tb = AG.Toolbox(view_for, draft)
    out = AG.chat([m.model_dump() for m in req.messages], tb, CFG, os.environ.get("ANTHROPIC_API_KEY"), P.data_dir())
    out["at"] = datetime.now(KST).strftime("%H:%M:%S")
    return out


@app.post("/api/v3/watchlist", dependencies=[Depends(auth)])
async def add_watch(w: WatchAdd):
    """스크리닝 후보를 관심종목으로: 다음 전체 계산부터 실시세·재무를 수집한다"""
    with LOCK:
        s = state()
        if w.name in names_now(s):
            raise HTTPException(409, "이미 관심종목입니다")
        if w.market == "KR" and not (w.code.isdigit() and len(w.code) == 6):
            raise HTTPException(422, "국내 종목코드는 6자리 숫자입니다")
        item = {"name": w.name, "code": w.code.upper() if w.market == "US" else w.code, "market": w.market, "sector": w.sector}
        if w.market == "KR":
            item["exchange"] = w.exchange or "KOSPI"
        s.setdefault("watch_extra", []).append(item)
        s["candidates"] = [c for c in s.get("candidates") or [] if c["n"] != w.name]
        save_state(s)
    asyncio.get_running_loop().run_in_executor(None, _full_run)
    return {"added": item, "detail": "관심종목에 추가했습니다. 전체 계산이 끝나면 실데이터로 반영됩니다."}


@app.delete("/api/v3/watchlist/{name}", dependencies=[Depends(auth)])
def del_watch(name: str):
    with LOCK:
        s = state()
        before = len(s.get("watch_extra") or [])
        s["watch_extra"] = [w for w in s.get("watch_extra") or [] if w["name"] != name]
        if len(s["watch_extra"]) == before:
            raise HTTPException(404, "추가한 관심종목이 아닙니다 (config.yaml 관심종목은 파일에서 지웁니다)")
        save_state(s)
        return view(s)


@app.post("/api/v3/ack/{name}", dependencies=[Depends(auth)])
def ack(name: str):
    _check_names([name])
    with LOCK:
        s = state()
        v = view(s)
        a = next((x for x in v["alerts"] if x["n"] == name), None)
        if not a:
            raise HTTPException(404, "해당 종목의 손절 경보가 없습니다")
        s.setdefault("acks", {})[name] = {"stop": a["stop"], "at": datetime.now(KST).isoformat(timespec="seconds")}
        save_state(s)
        return view(s)


@app.get("/api/v3/orders.csv", dependencies=[Depends(auth)])
def orders_csv():
    v = view()
    plan = v["rebalance"]
    if not plan["valid"]:
        raise HTTPException(409, "목표 비중을 먼저 고치세요: " + " / ".join(plan["issues"]))
    stamp = datetime.now(KST).strftime("%Y%m%d_%H%M")
    return Response(RB.to_csv(plan, stamp), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="rebalance_order_sheet_{stamp}.csv"'})


@app.post("/api/v3/holdings/sync", dependencies=[Depends(auth)])
def sync_holdings():
    """토스증권 보유 종목(조회)으로 보유 수량·평균가를 채운다. 관심종목에 있는 종목만"""
    client = P.make_toss(CFG)
    if client is None or not os.environ.get("TOSS_ACCOUNT"):
        raise HTTPException(400, "토스증권 키와 TOSS_ACCOUNT 가 설정되지 않았습니다")
    try:
        got = client.holdings()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"토스증권 보유 조회 실패: {e}") from e
    sym2name = {str(it.get("toss_symbol") or it["code"]): it["name"] for it in CFG["watchlist"]}
    with LOCK:
        s = state()
        h = {sym2name[g["symbol"]]: {"qty": g["qty"], "avg": g["avg"]} for g in got if g["symbol"] in sym2name and g["qty"]}
        s["holdings"] = h
        save_state(s)
        unknown = [g["symbol"] for g in got if g["symbol"] not in sym2name]
        v = view(s)
        v["sync"] = {"matched": len(h), "unknown": unknown}
        return v


def _full_run():
    if STATUS["running"]:
        return
    STATUS["running"] = True
    try:
        P.full_run(CFG, demo=DEMO)
        STATUS["last_full"] = datetime.now(KST).isoformat(timespec="seconds")
        STATUS["last_error"] = None
    except Exception as e:  # noqa: BLE001
        STATUS["last_error"] = f"{type(e).__name__}: {e}"[:300]
    finally:
        STATUS["running"] = False


@app.post("/api/v3/refresh", dependencies=[Depends(auth)])
async def refresh():
    if STATUS["running"]:
        return {"started": False, "detail": "이미 계산 중입니다"}
    asyncio.get_running_loop().run_in_executor(None, _full_run)
    return {"started": True}


# ═══════════════ 스케줄 ═══════════════
def _market_open(now: datetime) -> bool:
    hm, wd = now.hour * 60 + now.minute, now.weekday()
    kr = wd < 5 and 9 * 60 <= hm <= 15 * 60 + 35
    us = (wd < 5 and hm >= 23 * 60) or (0 < wd <= 5 and hm <= 6 * 60 + 5)  # 서머타임이 아니면 30분씩 늦음 → 넉넉히
    return kr or us


async def scheduler():
    sc = CFG.get("schedule") or {}
    times = set(sc.get("full_run_times") or ["07:10", "16:10"])
    every = int((CFG.get("toss") or {}).get("quote_interval_min", 5))
    done, last_q = set(), None
    while True:
        now = datetime.now(KST)
        slot = now.strftime("%Y-%m-%d ") + now.strftime("%H:%M")
        if now.strftime("%H:%M") in times and slot not in done and not DEMO:
            done.add(slot)
            await asyncio.get_running_loop().run_in_executor(None, _full_run)
        if not DEMO and _market_open(now) and (last_q is None or (now - last_q).total_seconds() >= every * 60):
            last_q = now
            b = P.load_json("base.json")
            if b:
                q = await asyncio.get_running_loop().run_in_executor(None, P.refresh_quotes, CFG, b)
                STATUS["last_quotes"] = q.get("at")
        await asyncio.sleep(30)


@app.on_event("startup")
async def _start():
    if P.load_json("base.json") is None:
        await asyncio.get_running_loop().run_in_executor(None, _full_run)
    asyncio.create_task(scheduler())


# ═══════════════ 화면 ═══════════════
WEB = os.path.join(BASE_DIR, "web", "index.html")


@app.get("/")
def index():
    return FileResponse(WEB, media_type="text/html")
