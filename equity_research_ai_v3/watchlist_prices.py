"""
모듈 1. 관심종목 시세 조회 (개발계획서 4장)

- 한국 종목: pykrx(KRX 공식) 우선, 실패 시 yfinance(.KS/.KQ)
- 미국 종목: yfinance
- 실제 체결 종가 기준(auto_adjust=False), 거래량 0인 날 제외
- 관심종목은 config.yaml 에서 읽는다

실행:  python watchlist_prices.py          (실데이터)
       python watchlist_prices.py --demo   (가상 데이터로 동작 확인)
"""

import argparse
from datetime import datetime

import pandas as pd

from common import KST, NY, load_config, load_ohlc, out_path


def fetch_all(cfg: dict, demo: bool = False) -> pd.DataFrame:
    rows = []
    for it in cfg["watchlist"]:
        try:
            df, src = load_ohlc(it, 14, demo=demo)
        except Exception as e:  # noqa: BLE001
            print(f"[오류] {it['name']} 조회 실패: {e}")
            continue
        if len(df) < 2:
            print(f"[오류] {it['name']} 데이터 부족")
            continue
        last, prev = df.iloc[-1], df.iloc[-2]
        rows.append({"종목": it["name"], "코드": it["code"], "기준일": df.index[-1].strftime("%Y-%m-%d"),
                     "종가": float(last["Close"]), "전일종가": float(prev["Close"]), "거래량": int(last["Volume"]),
                     "통화": it["currency"], "출처": src})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["등락"] = df["종가"] - df["전일종가"]
    df["등락률(%)"] = (df["등락"] / df["전일종가"] * 100).round(2)
    return df[["종목", "코드", "기준일", "종가", "전일종가", "등락", "등락률(%)", "거래량", "통화", "출처"]]


def fmt(row, col):
    v = row[col]
    return f"{v:,.0f}" if row["통화"] == "KRW" else f"{v:,.2f}"


def main(demo: bool = False) -> pd.DataFrame:
    cfg = load_config()
    print(f"조회 시각: {datetime.now(KST):%Y-%m-%d %H:%M} KST / {datetime.now(NY):%Y-%m-%d %H:%M} 뉴욕\n")
    df = fetch_all(cfg, demo)
    if df.empty:
        print("조회된 데이터가 없습니다. 네트워크 또는 KRX 로그인 설정을 확인하세요.")
        return df
    out = df.copy()
    for c in ["종가", "전일종가", "등락"]:
        out[c] = df.apply(lambda r: fmt(r, c), axis=1)
    out["거래량"] = df["거래량"].map("{:,}".format)
    print(out.to_string(index=False))
    path = out_path("watchlist_prices.csv")
    df.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"\n→ {path} 저장 완료")
    return df


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="가상 데이터로 실행")
    main(ap.parse_args().demo)
