"""
모듈 3. 관심종목 퀀트 분석 (개발계획서 6장)

[개별 종목]
  수익률     : 1M / 3M / 6M / 12M, 12-1 모멘텀(최근 1개월 제외 12개월)
  위험       : 연환산 변동성, 최대낙폭(MDD), 일간 VaR(95%)
  위험조정   : 샤프, 소르티노, 칼마 비율
  시장 민감도: 베타 / 연환산 알파 (국내 → KOSPI, 미국 → S&P500)
  기술적 신호: RSI(14), 50·200일 이동평균(골든/데드크로스), 볼린저 %B
  종합점수   : 모멘텀·샤프·추세·저변동성 순위 합산 (0~100)

[포트폴리오]  (미국 종목은 USD/KRW 환율로 원화 환산)
  상관관계 행렬, 동일가중 vs 역변동성가중(리스크 패리티 근사) 성과 비교

출력: 콘솔 표 + output/quant_metrics.csv + output/quant_report.html (차트 포함)
※ 분석 결과는 과거 데이터 기반 참고 지표이며 투자 권유가 아닙니다.

실행:  python quant_analysis.py  [--demo]
"""

import base64
import io
from datetime import datetime

import numpy as np
import pandas as pd

from common import KST, load_close, load_config, load_ohlc, out_path, rsi


# ═══════════════ 데이터 수집 ═══════════════
def load_data(cfg: dict, demo: bool = False):
    """종가(DataFrame, 열=코드), 벤치마크 종가(dict), 환율(Series) 반환. 수정주가 기준."""
    q = cfg["quant"]
    prices = {}
    for it in cfg["watchlist"]:
        try:
            df, _ = load_ohlc(it, q["lookback_days"], adjusted=True, demo=demo)
            prices[it["code"]] = df["Close"]
        except Exception as e:  # noqa: BLE001
            print(f"[오류] {it['name']} 데이터 실패: {e}")
    bench = {}
    for mkt, t in q["benchmark"].items():
        try:
            bench[mkt] = load_close(t, q["lookback_days"], demo)
        except Exception as e:  # noqa: BLE001
            print(f"[오류] 벤치마크 {t} 실패: {e}")
    try:
        fx = load_close(q["fx_ticker"], q["lookback_days"], demo)
    except Exception as e:  # noqa: BLE001
        print(f"[오류] 환율 실패: {e} → 포트폴리오는 현지통화 수익률로 계산")
        fx = None
    return pd.DataFrame(prices).sort_index(), bench, fx


# ═══════════════ 지표 계산 ═══════════════
def period_return(s, days):
    s = s.dropna()
    return s.iloc[-1] / s.iloc[-days - 1] - 1 if len(s) > days else np.nan


def max_drawdown(s):
    return (s / s.cummax() - 1).min()


def stock_metrics(s, bench_s, rf, td):
    s = s.dropna()
    r = s.pct_change().dropna()
    r1y = r.iloc[-td:]
    ann_ret = (1 + r1y).prod() ** (td / len(r1y)) - 1
    vol = r1y.std() * np.sqrt(td)
    downside = r1y[r1y < 0].std() * np.sqrt(td)
    mdd = max_drawdown(s.iloc[-td:])

    beta = alpha = np.nan
    if bench_s is not None:
        br = bench_s.pct_change()
        j = pd.concat([r1y, br], axis=1, join="inner").dropna()
        if len(j) > 60:
            cov = np.cov(j.iloc[:, 0], j.iloc[:, 1])
            beta = cov[0, 1] / cov[1, 1]
            alpha = (j.iloc[:, 0].mean() - beta * j.iloc[:, 1].mean()) * td

    ma50, ma200 = s.rolling(50).mean(), s.rolling(200).mean()
    mid, sd = s.rolling(20).mean(), s.rolling(20).std()
    pct_b = (s.iloc[-1] - (mid.iloc[-1] - 2 * sd.iloc[-1])) / (4 * sd.iloc[-1])

    if np.isnan(ma200.iloc[-1]):
        trend = "데이터부족"
    else:
        cross = np.sign(ma50 - ma200).dropna()
        recent = cross.iloc[-20:]
        if (recent.diff() > 0).any():
            trend = "골든크로스(최근)"
        elif (recent.diff() < 0).any():
            trend = "데드크로스(최근)"
        else:
            trend = "상승추세" if cross.iloc[-1] > 0 else "하락추세"

    rsi_v = rsi(s).iloc[-1]
    return {
        "현재가": s.iloc[-1],
        "1M": period_return(s, 21), "3M": period_return(s, 63),
        "6M": period_return(s, 126), "12M": period_return(s, 252),
        "12-1모멘텀": (s.iloc[-22] / s.iloc[-253] - 1) if len(s) > 253 else np.nan,
        "변동성": vol,
        "샤프": (ann_ret - rf) / vol if vol else np.nan,
        "소르티노": (ann_ret - rf) / downside if downside else np.nan,
        "MDD": mdd,
        "칼마": ann_ret / abs(mdd) if mdd else np.nan,
        "VaR95(일)": np.percentile(r1y, 5),
        "베타": beta, "알파": alpha,
        "RSI": rsi_v,
        "RSI상태": "과매수" if rsi_v >= 70 else "과매도" if rsi_v <= 30 else "중립",
        "MA추세": trend,
        "MA50대비": s.iloc[-1] / ma50.iloc[-1] - 1,
        "볼린저%B": pct_b,
    }


def composite_score(m):
    """순위 기반 종합점수(0~100): 모멘텀 35%, 샤프 30%, 추세 20%, 저변동성 15%"""
    rk = lambda x, asc=True: x.rank(pct=True, ascending=asc)
    mom = m["12-1모멘텀"].fillna(m["6M"])
    score = (0.35 * rk(mom) + 0.30 * rk(m["샤프"]) + 0.20 * rk(m["MA50대비"]) + 0.15 * rk(m["변동성"], asc=False))
    return (score * 100).round(0)


def portfolio_analysis(prices, fx, watchlist, rf, td):
    px = prices.copy()
    us = [it["code"] for it in watchlist if it["market"] == "US" and it["code"] in px]
    if fx is not None:
        px = px.join(fx.rename("FX"), how="left")
        px["FX"] = px["FX"].ffill()
        for c in us:
            px[c] = px[c] * px["FX"]
        px = px.drop(columns="FX")
    # 한·미 휴장일 차이 → 직전 가격으로 채움
    rets = px.ffill().pct_change().dropna(how="all").iloc[-td:].fillna(0)
    corr = rets.corr()
    n = rets.shape[1]
    w_eq = pd.Series(1 / n, index=rets.columns)
    inv_vol = 1 / rets.std()
    w_iv = inv_vol / inv_vol.sum()
    out, curves = {}, {}
    for label, w in [("동일가중", w_eq), ("역변동성가중", w_iv)]:
        pr = rets @ w
        curve = (1 + pr).cumprod()
        ann = curve.iloc[-1] ** (td / len(pr)) - 1
        vol = pr.std() * np.sqrt(td)
        out[label] = {"연수익률": ann, "변동성": vol, "샤프": (ann - rf) / vol, "MDD": max_drawdown(curve)}
        curves[label] = curve
    return corr, pd.DataFrame(out).T, w_iv, pd.DataFrame(curves)


# ═══════════════ 리포트 ═══════════════
def _fig_to_b64(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    return base64.b64encode(buf.getvalue()).decode()


def make_charts(prices, corr, curves, watchlist, td):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    en = {it["code"]: it["en"] for it in watchlist}
    imgs = {}
    last = prices.ffill().iloc[-td:]

    fig, ax = plt.subplots(figsize=(10, 4.5))
    (last / last.iloc[0] * 100).rename(columns=en).plot(ax=ax, lw=1.4)
    ax.set_title("1Y Normalized Price (start = 100)"); ax.grid(alpha=.3)
    imgs["price"] = _fig_to_b64(fig); plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 3.8))
    (last / last.cummax() - 1).rename(columns=en).plot(ax=ax, lw=1.2)
    ax.set_title("Drawdown (1Y)"); ax.grid(alpha=.3)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1))
    imgs["dd"] = _fig_to_b64(fig); plt.close(fig)

    c = corr.rename(index=en, columns=en)
    fig, ax = plt.subplots(figsize=(6.5, 5.5))
    im = ax.imshow(c, cmap="RdBu_r", vmin=-1, vmax=1)
    ax.set_xticks(range(len(c))); ax.set_xticklabels(c.columns, rotation=45, ha="right")
    ax.set_yticks(range(len(c))); ax.set_yticklabels(c.index)
    for i in range(len(c)):
        for j in range(len(c)):
            ax.text(j, i, f"{c.iloc[i, j]:.2f}", ha="center", va="center", fontsize=8)
    fig.colorbar(im, ax=ax, shrink=.8); ax.set_title("Return Correlation (1Y, KRW)")
    imgs["corr"] = _fig_to_b64(fig); plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 3.8))
    curves.plot(ax=ax, lw=1.6)
    ax.legend(["Equal weight", "Inverse-vol weight"]); ax.grid(alpha=.3)
    ax.set_title("Portfolio Growth of 1 (1Y, KRW)")
    imgs["port"] = _fig_to_b64(fig); plt.close(fig)
    return imgs


def format_table(m):
    t = m.copy()
    for c in ["1M", "3M", "6M", "12M", "12-1모멘텀", "변동성", "MDD", "VaR95(일)", "알파", "MA50대비"]:
        t[c] = m[c].map(lambda v: "-" if pd.isna(v) else f"{v:+.1%}")
    for c in ["샤프", "소르티노", "칼마", "베타", "볼린저%B"]:
        t[c] = m[c].map(lambda v: "-" if pd.isna(v) else f"{v:.2f}")
    t["RSI"] = m["RSI"].map("{:.0f}".format)
    t["현재가"] = [f"{v:,.0f}" if mk == "KR" else f"{v:,.2f}" for v, mk in zip(m["현재가"], m["시장"])]
    t["종합점수"] = m["종합점수"].astype(int)
    return t


def write_html(table, port, w_iv, imgs, watchlist, rf, path):
    names = {it["code"]: it["name"] for it in watchlist}
    pt = port.copy()
    for c in ["연수익률", "변동성", "MDD"]:
        pt[c] = port[c].map("{:+.1%}".format)
    pt["샤프"] = port["샤프"].map("{:.2f}".format)
    wt = w_iv.rename(index=names).map("{:.1%}".format).to_frame("역변동성 비중")
    img = lambda k: f'<img src="data:image/png;base64,{imgs[k]}">'
    html = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>관심종목 퀀트 리포트</title>
<style>body{{font-family:-apple-system,'Malgun Gothic',sans-serif;max-width:1100px;margin:auto;padding:16px;color:#222}}
table{{border-collapse:collapse;font-size:13px;margin:8px 0 20px;display:block;overflow-x:auto}}
th,td{{border:1px solid #ddd;padding:5px 8px;text-align:right;white-space:nowrap}}th{{background:#f4f4f6}}
img{{max-width:100%}}.note{{color:#777;font-size:12px}}</style></head><body>
<h1>관심종목 퀀트 리포트</h1><p class="note">생성: {datetime.now(KST):%Y-%m-%d %H:%M} KST · 무위험수익률 {rf:.0%} 가정 · 과거 데이터 기반 참고 지표이며 투자 권유가 아닙니다.</p>
<h2>개별 종목 지표</h2>{table.to_html(escape=True)}
<h2>가격 추이 · 낙폭</h2>{img("price")}{img("dd")}
<h2>포트폴리오 (원화 환산)</h2>{pt.to_html()}{wt.to_html()}{img("port")}{img("corr")}
</body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return path


def run(prices, bench, fx, cfg, verbose=True):
    q, wl = cfg["quant"], [it for it in cfg["watchlist"] if it["code"] in prices]
    rf, td = q["risk_free"], q["trading_days"]
    rows = {}
    for it in wl:
        m = stock_metrics(prices[it["code"]], bench.get(it["market"]), rf, td)
        rows[it["name"]] = {"코드": it["code"], "시장": it["market"], **m}
    m = pd.DataFrame(rows).T
    num = m.columns.drop(["코드", "시장", "RSI상태", "MA추세"])
    m[num] = m[num].astype(float)
    m["종합점수"] = composite_score(m)
    m = m.sort_values("종합점수", ascending=False)

    corr, port, w_iv, curves = portfolio_analysis(prices, fx, wl, rf, td)
    table = format_table(m)
    if verbose:
        pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
        print("\n■ 수익률·위험")
        print(table[["현재가", "1M", "3M", "6M", "12M", "12-1모멘텀", "변동성", "MDD", "샤프", "소르티노", "베타", "알파"]].to_string())
        print("\n■ 기술적 신호 · 종합점수")
        print(table[["RSI", "RSI상태", "MA추세", "MA50대비", "볼린저%B", "VaR95(일)", "종합점수"]].to_string())
        print("\n■ 포트폴리오(원화 환산, 1년)")
        print(port.round(3).to_string())
        print("\n■ 상관관계")
        print(corr.round(2).to_string())
    m.to_csv(out_path("quant_metrics.csv"), encoding="utf-8-sig")
    path = write_html(table, port, w_iv, make_charts(prices, corr, curves, wl, td), wl, rf, out_path("quant_report.html"))
    if verbose:
        print(f"\n→ output/quant_metrics.csv, {path} 저장 완료")
    return m, port


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="가상 데이터로 실행")
    demo = ap.parse_args().demo
    cfg = load_config()
    prices, bench, fx = load_data(cfg, demo)
    if prices.empty:
        print("데이터를 가져오지 못했습니다. 네트워크/KRX 로그인 설정을 확인하세요.")
    else:
        run(prices, bench, fx, cfg)
