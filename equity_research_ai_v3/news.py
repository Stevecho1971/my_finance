"""
모듈 2. 포트폴리오 뉴스 수집 (개발계획서 5장)

- 해외 종목: yfinance Ticker.news
- 국내 종목: 구글 뉴스 RSS 검색 (yfinance에 국내 뉴스가 거의 없어 대체)
- 각 기사에 매체명, 게재 일시(한국 시간), 링크를 붙여 news_briefing.md 로 저장

실행:  python news.py
"""

from __future__ import annotations

import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime

from common import KST, load_config, out_path


def _to_kst(value) -> str:
    if value is None:
        return ""
    try:
        if isinstance(value, (int, float)):
            dt = datetime.fromtimestamp(value, tz=KST)
        elif "T" in str(value):
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(KST)
        else:
            dt = parsedate_to_datetime(str(value)).astimezone(KST)
        return dt.strftime("%Y-%m-%d %H:%M KST")
    except Exception:  # noqa: BLE001
        return str(value)


def us_news(ticker: str, n: int) -> list[dict]:
    import yfinance as yf
    out = []
    for item in (yf.Ticker(ticker).news or [])[:n]:
        c = item.get("content", item)  # 버전에 따라 구조가 다름 (개발계획서 5.3)
        link = (c.get("canonicalUrl") or {}).get("url") if isinstance(c.get("canonicalUrl"), dict) else c.get("link")
        provider = (c.get("provider") or {}).get("displayName") if isinstance(c.get("provider"), dict) else c.get("publisher")
        out.append({"title": c.get("title"), "source": provider or "", "time": _to_kst(c.get("pubDate") or c.get("providerPublishTime")),
                    "link": link or ""})
    return out


def kr_news(query: str, n: int) -> list[dict]:
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": f"{query} when:1d", "hl": "ko", "gl": "KR", "ceid": "KR:ko"})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        root = ET.fromstring(resp.read())
    out = []
    for item in root.iter("item"):
        src = item.find("source")
        out.append({"title": item.findtext("title"), "source": src.text if src is not None else "",
                    "time": _to_kst(item.findtext("pubDate")), "link": item.findtext("link")})
        if len(out) >= n:
            break
    return out


def collect(cfg: dict, demo: bool = False) -> dict[str, list[dict]]:
    n = cfg.get("news", {}).get("per_stock", 2)
    result = {}
    for it in cfg["watchlist"]:
        if demo:
            result[it["name"]] = [{"title": f"(데모) {it['name']} 관련 기사 예시", "source": "데모", "time": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"), "link": ""}]
            continue
        try:
            result[it["name"]] = us_news(it["code"], n) if it["market"] == "US" else kr_news(it["name"], n)
        except Exception as e:  # noqa: BLE001
            print(f"[알림] {it['name']} 뉴스 수집 실패: {e}")
            result[it["name"]] = []
    return result


def write_markdown(news: dict[str, list[dict]]) -> str:
    lines = [f"# 관심종목 뉴스 브리핑", "", f"생성: {datetime.now(KST):%Y-%m-%d %H:%M} KST", "",
             "> 기사 속 수치(주가·실적)는 그대로 쓰지 말고 시세 스크립트 결과로 다시 확인하세요.", ""]
    for name, items in news.items():
        lines.append(f"## {name}")
        if not items:
            lines.append("- 수집된 기사 없음")
        for a in items:
            link = f" — [링크]({a['link']})" if a.get("link") else ""
            lines.append(f"- {a['title']} · {a['source']} · {a['time']}{link}")
        lines.append("")
    path = out_path("news_briefing.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    path = write_markdown(collect(load_config(), ap.parse_args().demo))
    print(f"→ {path} 저장 완료")
