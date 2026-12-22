"""
Open DART 재무제표 연동 (통합계획서 6장)

- 종목코드 → 8자리 고유번호: corpCode.xml(zip)을 받아 data/dart_corpcode.json 으로 캐시
- 사업보고서(11011) 주요 계정(fnlttSinglAcnt): 연결(CFS) 우선, 없으면 별도(OFS)
- 계산: 자기자본비율 = 자본총계/자산총계, 부채비율 = 부채총계/자본총계, 영업이익률 = 영업이익/매출액
키는 .env 의 DART_API_KEY 에만 둔다.
"""

from __future__ import annotations

import io
import json
import os
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime

BASE = "https://opendart.fss.or.kr/api"
ACCOUNTS = {
    "revenue": ["매출액", "수익(매출액)", "영업수익"],
    "op_income": ["영업이익", "영업이익(손실)"],
    "net_income": ["당기순이익", "당기순이익(손실)"],
    "assets": ["자산총계"],
    "liabilities": ["부채총계"],
    "equity": ["자본총계"],
}


def _amount(s) -> float | None:
    if s in (None, "", "-"):
        return None
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None


def parse_corpcode_zip(raw: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name = next(n for n in z.namelist() if n.upper().endswith(".XML"))
        root = ET.fromstring(z.read(name))
    out = {}
    for el in root.iter("list"):
        sc = (el.findtext("stock_code") or "").strip()
        if sc:
            out[sc] = el.findtext("corp_code").strip()
    return out


def parse_accounts(data: dict) -> dict | None:
    """fnlttSinglAcnt 응답 → 계정 값과 비율. status 000 이 아니면 None"""
    if str(data.get("status")) != "000":
        return None
    rows = data.get("list") or []
    for fs in ("CFS", "OFS"):
        picked = [r for r in rows if r.get("fs_div") == fs]
        if not picked:
            continue
        v = {}
        for key, names in ACCOUNTS.items():
            for r in picked:
                if (r.get("account_nm") or "").strip() in names:
                    v[key] = _amount(r.get("thstrm_amount"))
                    break
        if not v:
            continue
        out = {**v, "fs_div": fs, "year": picked[0].get("bsns_year")}
        if v.get("equity") and v.get("assets"):
            out["eq"] = v["equity"] / v["assets"] * 100
        if v.get("liabilities") is not None and v.get("equity"):
            out["debt_ratio"] = v["liabilities"] / v["equity"] * 100
        if v.get("op_income") is not None and v.get("revenue"):
            out["opm"] = v["op_income"] / v["revenue"] * 100
        return out
    return None


class DartClient:
    def __init__(self, api_key: str, data_dir: str, refresh_days: int = 30, http_get=None):
        self.key, self.dir, self.refresh_days = api_key, data_dir, refresh_days
        self._get = http_get or self._httpx_get
        self.cache_path = os.path.join(data_dir, "dart_cache.json")
        self.code_path = os.path.join(data_dir, "dart_corpcode.json")

    @staticmethod
    def _httpx_get(url: str, params: dict):
        import httpx
        r = httpx.get(url, params=params, timeout=30)
        return r.status_code, r.content

    def _load(self, path, default):
        try:
            return json.load(open(path, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return default

    def corp_codes(self) -> dict:
        cache = self._load(self.code_path, {})
        if cache.get("codes") and time.time() - cache.get("at", 0) < self.refresh_days * 86400:
            return cache["codes"]
        status, raw = self._get(f"{BASE}/corpCode.xml", {"crtfc_key": self.key})
        if status != 200:
            raise RuntimeError(f"corpCode.xml HTTP {status}")
        codes = parse_corpcode_zip(raw)
        with open(self.code_path, "w", encoding="utf-8") as f:
            json.dump({"at": time.time(), "codes": codes}, f)
        return codes

    def financials(self, stock_code: str) -> dict | None:
        cache = self._load(self.cache_path, {})
        hit = cache.get(stock_code)
        if hit and time.time() - hit.get("at", 0) < self.refresh_days * 86400:
            return hit["v"]
        corp = self.corp_codes().get(stock_code)
        if not corp:
            return None
        y = datetime.now().year
        result = None
        for year in (y - 1, y - 2):
            status, raw = self._get(f"{BASE}/fnlttSinglAcnt.json",
                                    {"crtfc_key": self.key, "corp_code": corp, "bsns_year": str(year), "reprt_code": "11011"})
            if status == 200:
                result = parse_accounts(json.loads(raw))
                if result:
                    break
        cache[stock_code] = {"at": time.time(), "v": result}
        with open(self.cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
        return result
