"""
공통 모듈: 설정 읽기, 시세·재무 데이터 수집, 기술적 지표 계산, 데모(가상) 데이터

데이터 수집 원칙 (개발계획서 2.1)
- 국내: pykrx(KRX 공식) 먼저, 실패하면 yfinance(.KS / .KQ)
- 해외: yfinance
- 시세·이동평균·ATR: 실제 체결가(비수정) / 수익률 분석: 수정주가
- 거래량 0인 날(휴장·거래정지) 제외
"""

from __future__ import annotations

import math
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# pykrx는 import 시점에 KRX 로그인을 시도하므로 .env를 먼저 읽는다 (개발계획서 3.3)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import numpy as np
import pandas as pd
import yaml

KST = ZoneInfo("Asia/Seoul")
NY = ZoneInfo("America/New_York")
BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, "output")


# ═══════════════ 설정 ═══════════════
def load_config(path: str | None = None) -> dict:
    with open(path or os.path.join(BASE, "config.yaml"), encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    for it in cfg["watchlist"]:
        it["code"] = str(it["code"])
        it.setdefault("exchange", "KOSPI" if it["market"] == "KR" else "")
        it["currency"] = "KRW" if it["market"] == "KR" else "USD"
    return cfg


def yf_symbol(it: dict) -> str:
    if it["market"] == "KR":
        return it["code"] + (".KQ" if it.get("exchange") == "KOSDAQ" else ".KS")
    return it["code"]


def out_path(name: str) -> str:
    os.makedirs(OUT_DIR, exist_ok=True)
    return os.path.join(OUT_DIR, name)


# ═══════════════ 시세 ═══════════════
def _ohlc_pykrx(code: str, start: datetime, end: datetime) -> pd.DataFrame:
    from pykrx import stock
    df = stock.get_market_ohlcv(start.strftime("%Y%m%d"), end.strftime("%Y%m%d"), code)
    df = df.rename(columns={"시가": "Open", "고가": "High", "저가": "Low", "종가": "Close", "거래량": "Volume"})
    df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    df = df[df["Volume"] > 0]
    if len(df) < 2:
        raise ValueError("pykrx 데이터 부족")
    df.index = pd.to_datetime(df.index).normalize()
    return df


def _ohlc_yf(symbol: str, start: datetime, end: datetime, adjusted: bool) -> pd.DataFrame:
    import yfinance as yf
    df = yf.Ticker(symbol).history(start=start, end=end + timedelta(days=1), auto_adjust=adjusted)
    if df.empty:
        raise ValueError(f"{symbol} yfinance 데이터 없음")
    df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    df = df[df["Volume"] > 0]
    df.index = df.index.tz_localize(None).normalize()
    return df


def load_ohlc(it: dict, days: int, adjusted: bool = False, demo: bool = False, log=print) -> tuple[pd.DataFrame, str]:
    """(OHLCV DataFrame, 출처) 반환. adjusted=True면 수정주가(수익률 분석용)."""
    if demo:
        return demo_ohlc(it, days), "demo"
    end = datetime.now(KST).replace(tzinfo=None)
    start = end - timedelta(days=days)
    if it["market"] == "KR" and not adjusted:
        try:
            return _ohlc_pykrx(it["code"], start, end), "pykrx"
        except Exception as e:  # noqa: BLE001
            log(f"[알림] {it['name']} pykrx 실패({e}) → yfinance로 재시도")
    if it["market"] == "KR" and adjusted:
        # 수익률 분석은 수정주가가 필요해 yfinance를 먼저 쓰고, 실패하면 pykrx(비수정)로 대체
        try:
            return _ohlc_yf(yf_symbol(it), start, end, True), "yfinance"
        except Exception as e:  # noqa: BLE001
            log(f"[알림] {it['name']} yfinance 실패({e}) → pykrx(비수정주가)로 대체")
            return _ohlc_pykrx(it["code"], start, end), "pykrx"
    return _ohlc_yf(yf_symbol(it), start, end, adjusted), "yfinance"


def load_close(symbol: str, days: int, demo: bool = False) -> pd.Series:
    """벤치마크·환율 등 단일 티커 종가 (수정주가)"""
    if demo:
        return demo_ohlc({"code": symbol, "name": symbol, "market": "IDX"}, days)["Close"]
    end = datetime.now(KST).replace(tzinfo=None)
    return _ohlc_yf(symbol, end - timedelta(days=days), end, True)["Close"]


# ═══════════════ 기술적 지표 ═══════════════
def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - prev).abs(), (df["Low"] - prev).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def technicals(df: pd.DataFrame) -> dict:
    """방법론에 필요한 차트 지표: 현재가, 60·120일선, 12개월 수익률(%), RSI14, ATR14"""
    c = df["Close"]
    last = lambda s: float(s.iloc[-1]) if len(s) and pd.notna(s.iloc[-1]) else None
    ret12 = (c.iloc[-1] / c.iloc[-253] - 1) * 100 if len(c) > 252 else None
    return {
        "px": float(c.iloc[-1]),
        "prev": float(c.iloc[-2]) if len(c) > 1 else None,
        "date": c.index[-1].strftime("%Y-%m-%d"),
        "m60": last(c.rolling(60).mean()),
        "m120": last(c.rolling(120).mean()),
        "ret": ret12,
        "rsi": last(rsi(c)),
        "atr": last(atr(df)),
        "high52": float(c.iloc[-252:].max()),
        "low52": float(c.iloc[-252:].min()),
    }


# ═══════════════ 재무 지표 ═══════════════
def _first(series_like, keys):
    for k in keys:
        if k in series_like.index:
            v = series_like.loc[k]
            v = v.dropna() if hasattr(v, "dropna") else v
            if hasattr(v, "iloc"):
                if len(v):
                    return float(v.iloc[0])
            elif v is not None and not (isinstance(v, float) and math.isnan(v)):
                return float(v)
    return None


def dividend_history(divs: pd.Series, today: datetime) -> dict:
    """연도별 주당배당금으로 연속 증배 연수와 최근 삭감 여부를 계산"""
    if divs is None or len(divs) == 0:
        return {"yr": 0, "cut": False, "dps_ttm": 0.0}
    divs = divs.copy()
    divs.index = pd.to_datetime(divs.index).tz_localize(None) if divs.index.tz is not None else pd.to_datetime(divs.index)
    ttm = float(divs[divs.index > today - timedelta(days=365)].sum())
    annual = divs[divs.index.year < today.year].groupby(divs.index.year).sum()
    annual = annual[annual > 0]
    yr, cut = 0, False
    vals = annual.values.tolist()
    if len(vals) >= 2:
        cut = vals[-1] < vals[-2] * 0.95
        for i in range(len(vals) - 1, 0, -1):
            if vals[i] > vals[i - 1] * 1.001:
                yr += 1
            else:
                break
    return {"yr": yr, "cut": bool(cut), "dps_ttm": ttm}


def fundamentals(it: dict, px: float, demo: bool = False, log=print) -> tuple[dict, list[str]]:
    """방법론용 재무 지표: dy(%), po(%), pbr, per, eq(%), opm(%), yr, cut. (값, 출처 메모) 반환"""
    if demo:
        return demo_fundamentals(it), ["demo"]
    out: dict = {}
    notes: list[str] = []
    eps = bps = dps = None

    if it["market"] == "KR":
        try:
            from pykrx import stock
            end = datetime.now(KST)
            f = stock.get_market_fundamental((end - timedelta(days=14)).strftime("%Y%m%d"), end.strftime("%Y%m%d"), it["code"])
            f = f[(f["BPS"] > 0) | (f["EPS"] != 0)]
            if len(f):
                row = f.iloc[-1]
                eps, bps, dps = float(row["EPS"]), float(row["BPS"]), float(row["DPS"])
                notes.append("pykrx 재무")
        except Exception as e:  # noqa: BLE001
            log(f"[알림] {it['name']} pykrx 재무 실패({e}) → yfinance")

    try:
        import yfinance as yf
        t = yf.Ticker(yf_symbol(it))
        info = {}
        try:
            info = t.info or {}
        except Exception:  # noqa: BLE001
            pass
        if eps is None and info.get("trailingEps"):
            eps = float(info["trailingEps"])
        if bps is None and info.get("bookValue"):
            bps = float(info["bookValue"])
        try:
            bs = t.balance_sheet
            eqv = _first(bs, ["Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"])
            ta = _first(bs, ["Total Assets"])
            if eqv and ta:
                out["eq"] = eqv / ta * 100
        except Exception:  # noqa: BLE001
            pass
        if "eq" not in out and info.get("debtToEquity") is not None:
            out["eq"] = 100 / (1 + float(info["debtToEquity"]) / 100)
            notes.append("자기자본비율은 D/E로 근사")
        try:
            inc = t.income_stmt
            op = _first(inc, ["Operating Income", "Total Operating Income As Reported"])
            rev = _first(inc, ["Total Revenue", "Operating Revenue"])
            if op is not None and rev:
                out["opm"] = op / rev * 100
        except Exception:  # noqa: BLE001
            pass
        if "opm" not in out and info.get("operatingMargins") is not None:
            out["opm"] = float(info["operatingMargins"]) * 100
        dh = dividend_history(t.dividends, datetime.now())
        out["yr"], out["cut"] = dh["yr"], dh["cut"]
        if dps is None or dps == 0:
            dps = dh["dps_ttm"]
        notes.append("yfinance 재무")
    except Exception as e:  # noqa: BLE001
        log(f"[오류] {it['name']} yfinance 재무 실패: {e}")

    if eps:
        out["per"] = px / eps if eps > 0 else -1.0
    if bps and bps > 0:
        out["pbr"] = px / bps
    if dps is not None and px:
        out["dy"] = dps / px * 100
        if eps and eps > 0:
            out["po"] = dps / eps * 100
    return out, notes


# ═══════════════ 데모(가상) 데이터 ═══════════════
# 실제 시세에 접속할 수 없는 환경에서 전체 흐름을 검증하기 위한 값 (개발계획서 7장 '가상 시세(GBM)')
_DEMO_FUND = {
    "005930": dict(dy=1.0, po=6, pbr=1.91, per=5.59, eq=75, opm=45, yr=1, cut=False, px=178100),
    "000660": dict(dy=0.25, po=1, pbr=7.13, per=4.66, eq=70, opm=70, yr=1, cut=False, px=1225000),
    "005380": dict(dy=3.77, po=34, pbr=0.62, per=9.59, eq=36, opm=6, yr=4, cut=False, px=274500),
    "012450": dict(dy=1.10, po=25, pbr=3.38, per=22.3, eq=31, opm=11.6, yr=3, cut=False, px=636000),
    "053800": dict(dy=0.43, po=35, pbr=7.59, per=80.2, eq=80, opm=8, yr=0, cut=False, px=322500),
    "NVDA": dict(dy=0.03, po=1, pbr=40, per=45, eq=70, opm=60, yr=1, cut=False, px=180),
    "AAPL": dict(dy=0.45, po=15, pbr=55, per=35, eq=20, opm=31, yr=10, cut=False, px=270),
    "TSLA": dict(dy=0.0, po=0, pbr=15, per=180, eq=65, opm=6, yr=0, cut=False, px=430),
    "IONQ": dict(dy=0.0, po=0, pbr=6, per=-1, eq=85, opm=-300, yr=0, cut=False, px=45),
    "MSFT": dict(dy=0.7, po=25, pbr=10, per=33, eq=55, opm=45, yr=10, cut=False, px=450),
    "GOOGL": dict(dy=0.45, po=8, pbr=7, per=22, eq=70, opm=32, yr=1, cut=False, px=180),
    "AMZN": dict(dy=0.0, po=0, pbr=7, per=35, eq=50, opm=11, yr=0, cut=False, px=220),
    "105560": dict(dy=3.6, po=30, pbr=0.75, per=8.5, eq=7, opm=30, yr=4, cut=False, px=120000),
}


def _seed(s: str) -> int:
    return sum(ord(ch) * (i + 1) for i, ch in enumerate(s)) % (2 ** 31)


def demo_ohlc(it: dict, days: int) -> pd.DataFrame:
    rng = np.random.default_rng(_seed(it["code"]))
    n = int(days * 252 / 365)
    end_px = _DEMO_FUND.get(it["code"], {}).get("px") or {"^KS11": 5150, "^GSPC": 6800, "^KQ11": 1000, "KRW=X": 1450}.get(it["code"], 100)
    vol = 0.03 if it.get("market") in ("KR", "US") else 0.008
    r = rng.normal(0.0004, vol, n)
    path = np.exp(np.cumsum(r))
    close = end_px * path / path[-1]
    idx = pd.bdate_range(end=datetime.now().date(), periods=n)
    hi = close * (1 + np.abs(rng.normal(0, vol / 2, n)))
    lo = close * (1 - np.abs(rng.normal(0, vol / 2, n)))
    op = np.r_[close[0], close[:-1]]
    return pd.DataFrame({"Open": op, "High": np.maximum.reduce([hi, op, close]), "Low": np.minimum.reduce([lo, op, close]),
                         "Close": close, "Volume": rng.integers(1e5, 1e7, n).astype(float)}, index=idx)


def demo_fundamentals(it: dict) -> dict:
    d = dict(_DEMO_FUND.get(it["code"], dict(dy=1, po=20, pbr=2, per=15, eq=50, opm=10, yr=2, cut=False)))
    d.pop("px", None)
    return d
