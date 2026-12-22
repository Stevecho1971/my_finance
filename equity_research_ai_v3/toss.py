"""
토스증권 Open API 조회 전용 클라이언트 (통합계획서 6·7장)

확인된 사양 (openapi.tossinvest.com/openapi-docs/overview.md):
- 토큰: POST /oauth2/token, form-urlencoded (grant_type=client_credentials, client_id, client_secret)
- 클라이언트당 유효 토큰은 하나 → 새로 받으면 이전 토큰이 폐기되므로 파일에 캐시하고 만료·폐기 때만 재발급
- 허용 IP 미등록 시 403, 호출 한도 초과 시 429(Retry-After)
- 시세 GET /api/v1/prices, 환율 GET /api/v1/exchange-rate, 보유 GET /api/v1/holdings (X-Tossinvest-Account 필요)

이 모듈은 조회 경로만 호출한다. 주문·정정·취소 경로는 ALLOWED_GET 에 없으므로 요청 자체를 만들지 않는다.
응답 필드 이름은 공개 문서에서 확인하지 못해 여러 이름을 시도한다 — 첫 실데이터 실행 때 data/toss_last_*.json 으로 확인.
"""

from __future__ import annotations

import json
import os
import time

ALLOWED_GET = ("/api/v1/prices", "/api/v1/exchange-rate", "/api/v1/holdings", "/api/v1/stocks")
TOKEN_PATH = "/oauth2/token"


class TossError(RuntimeError):
    pass


class TossClient:
    def __init__(self, client_id: str, client_secret: str, data_dir: str, base_url: str = "https://openapi.tossinvest.com",
                 account: str | None = None, price_param: str = "symbols", http=None):
        self.cid, self.secret, self.base = client_id, client_secret, base_url.rstrip("/")
        self.account, self.price_param = account, price_param
        self.token_file = os.path.join(data_dir, "toss_token.json")
        self.dir = data_dir
        self.http = http  # 테스트용 주입: http(method, url, headers, params, data) -> (status, headers, json)

    # ── 전송 ────────────────────────────────────────────────
    def _send(self, method, path, headers=None, params=None, data=None):
        if method == "GET" and path not in ALLOWED_GET:
            raise TossError(f"허용되지 않은 경로: {path}")
        if method == "POST" and path != TOKEN_PATH:
            raise TossError("토큰 발급 외의 POST 는 보내지 않습니다")
        if method not in ("GET", "POST"):
            raise TossError("조회 전용 클라이언트입니다")
        url = self.base + path
        if self.http:
            return self.http(method, url, headers or {}, params or {}, data)
        import httpx
        r = httpx.request(method, url, headers=headers, params=params, data=data, timeout=15)
        try:
            body = r.json()
        except ValueError:
            body = {}
        return r.status_code, dict(r.headers), body

    # ── 토큰 (하나만 유지) ───────────────────────────────────
    def _cached_token(self):
        try:
            t = json.load(open(self.token_file, encoding="utf-8"))
            if t.get("expires_at", 0) - 60 > time.time():
                return t["access_token"]
        except Exception:  # noqa: BLE001
            pass
        return None

    def token(self, force: bool = False) -> str:
        if not force:
            t = self._cached_token()
            if t:
                return t
        status, _, body = self._send("POST", TOKEN_PATH, {"Content-Type": "application/x-www-form-urlencoded"},
                                     data={"grant_type": "client_credentials", "client_id": self.cid, "client_secret": self.secret})
        if status == 403 or (isinstance(body, dict) and body.get("error") == "access_denied"):
            raise TossError("토큰 발급 거부: 토스증권 WTS > 설정 > Open API > 허용 IP 에 NAS 공인 IP를 등록하세요")
        tok = body.get("access_token") or (body.get("body") or {}).get("access_token") if isinstance(body, dict) else None
        if status != 200 or not tok:
            raise TossError(f"토큰 발급 실패 (HTTP {status})")
        exp = float(body.get("expires_in") or 6 * 3600)
        with open(self.token_file, "w", encoding="utf-8") as f:
            json.dump({"access_token": tok, "expires_at": time.time() + exp}, f)
        try:
            os.chmod(self.token_file, 0o600)
        except OSError:
            pass
        return tok

    def _get(self, path, params=None, account=False, _retry=True):
        h = {"Authorization": f"Bearer {self.token()}", "Accept": "application/json"}
        if account:
            if not self.account:
                raise TossError("계좌 조회에는 TOSS_ACCOUNT 가 필요합니다")
            h["X-Tossinvest-Account"] = self.account
        status, hdr, body = self._send("GET", path, h, params)
        if status == 401 and _retry:
            self.token(force=True)
            return self._get(path, params, account, _retry=False)
        if status == 429 and _retry:
            time.sleep(min(5.0, float((hdr or {}).get("Retry-After") or 1)))
            return self._get(path, params, account, _retry=False)
        if status == 403:
            raise TossError("403 ip-not-allowed: 허용 IP 를 확인하세요")
        if status != 200:
            raise TossError(f"{path} HTTP {status}")
        try:
            with open(os.path.join(self.dir, "toss_last_" + path.rsplit("/", 1)[-1] + ".json"), "w", encoding="utf-8") as f:
                json.dump(body, f, ensure_ascii=False)
        except OSError:
            pass
        return body

    # ── 조회 ────────────────────────────────────────────────
    def prices(self, symbols: list[str]) -> dict:
        """{심볼: 현재가}"""
        out = {}
        for i in range(0, len(symbols), 20):
            chunk = symbols[i:i + 20]
            body = self._get("/api/v1/prices", {self.price_param: ",".join(chunk)})
            out.update(extract_prices(body))
        return out

    def exchange_rate(self) -> float | None:
        return extract_rate(self._get("/api/v1/exchange-rate"))

    def holdings(self) -> list[dict]:
        return extract_holdings(self._get("/api/v1/holdings", account=True))


# ═══════════════ 응답 해석 (필드 이름을 여러 가지로 시도) ═══════════════
SYM_KEYS = ("symbol", "stockCode", "code", "ticker", "productCode")
PX_KEYS = ("currentPrice", "price", "lastPrice", "close", "tradePrice", "last")


def _items(body):
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for k in ("result", "body", "data", "items", "prices", "list"):
            v = body.get(k)
            if isinstance(v, list):
                return v
            if isinstance(v, dict):
                inner = _items(v)
                if inner:
                    return inner
    return []


def _num(v):
    if isinstance(v, dict):
        for k in ("value", "amount", "krw", "usd"):
            if k in v:
                return _num(v[k])
        return None
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def extract_prices(body) -> dict:
    out = {}
    for it in _items(body):
        sym = next((str(it[k]) for k in SYM_KEYS if it.get(k)), None)
        px = next((_num(it[k]) for k in PX_KEYS if it.get(k) is not None), None)
        if sym and px:
            out[sym] = px
    return out


def extract_rate(body) -> float | None:
    if isinstance(body, dict):
        for k in ("rate", "exchangeRate", "basePrice", "usdKrw", "value"):
            if body.get(k) is not None:
                return _num(body[k])
        for v in body.values():
            if isinstance(v, (dict, list)):
                r = extract_rate(v if isinstance(v, dict) else (v[0] if v else {}))
                if r:
                    return r
    return None


def extract_holdings(body) -> list[dict]:
    out = []
    for it in _items(body):
        sym = next((str(it[k]) for k in SYM_KEYS if it.get(k)), None)
        qty = next((_num(it[k]) for k in ("quantity", "qty", "holdingQuantity", "balanceQuantity") if it.get(k) is not None), None)
        avg = next((_num(it[k]) for k in ("averagePrice", "avgPrice", "purchasePrice", "averagePurchasePrice") if it.get(k) is not None), None)
        if sym and qty is not None:
            out.append({"symbol": sym, "qty": qty, "avg": avg})
    return out
