import asyncio
import logging
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import yfinance as yf
from ddgs import DDGS
from src.state import TickerState

logger = logging.getLogger(__name__)

NEWS_MAX_AGE_HOURS = 24  # couvre le plus grand écart entre deux briefs (matin → matin ~17h)
NEWS_MAX_RESULTS = 5


# ── Source 1 : yfinance (taggé par ticker) ───────────────────────────────────

def _fetch_yfinance_news(ticker: str) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=NEWS_MAX_AGE_HOURS)
    results = []
    try:
        for n in yf.Ticker(ticker).news:
            c = n.get("content", {})
            title = c.get("title", "")
            if not title:
                continue
            pub_str = c.get("pubDate", "")
            pub_dt = None
            if pub_str:
                try:
                    pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                except ValueError:
                    pass
            if pub_dt and pub_dt < cutoff:
                continue
            results.append({
                "titre": title,
                "url": (c.get("canonicalUrl") or {}).get("url", ""),
                "extrait": c.get("summary", "")[:400],
                "source": (c.get("provider") or {}).get("displayName", ""),
                "date": pub_str[:10] if pub_str else "",
            })
            if len(results) >= NEWS_MAX_RESULTS:
                break
    except Exception as e:
        logger.warning(f"[{ticker}] yfinance news: {e}")
    return results


# ── Source 2 : DuckDuckGo News (remplace Tavily) ─────────────────────────────

def _fetch_ddg_news(ticker: TickerState) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=NEWS_MAX_AGE_HOURS)
    query = f"{ticker.nom} {ticker.ticker} bourse actualité financière résultats"
    try:
        results = []
        for r in DDGS().news(query, max_results=6, timelimit="d"):
            titre = r.get("title", "")
            if not titre:
                continue
            date_str = r.get("date", "")
            if date_str:
                try:
                    pub_dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                    if pub_dt.tzinfo is None:
                        pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                    if pub_dt < cutoff:
                        continue
                except ValueError:
                    pass
            results.append({
                "titre": titre,
                "url": r.get("url", ""),
                "extrait": r.get("body", "")[:400],
                "source": r.get("source", ""),
                "date": date_str[:10],
            })
        return results
    except Exception as e:
        logger.warning(f"[{ticker.ticker}] DuckDuckGo news: {e}")
        return []


# ── Source 3 : Google News RSS (fallback) ────────────────────────────────────

def _fetch_google_news_rss(nom: str) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=NEWS_MAX_AGE_HOURS)
    query = urllib.parse.quote(f"{nom} bourse action")
    url = f"https://news.google.com/rss/search?q={query}&hl=fr&gl=FR&ceid=FR:fr"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            root = ET.fromstring(resp.read())
        results = []
        for item in root.findall("./channel/item")[:NEWS_MAX_RESULTS]:
            title = item.findtext("title", "")
            link = item.findtext("link", "")
            pub = item.findtext("pubDate", "")
            pub_dt = None
            try:
                pub_dt = parsedate_to_datetime(pub)
            except Exception:
                pass
            if pub_dt and pub_dt < cutoff:
                continue
            date_str = pub_dt.strftime("%Y-%m-%d") if pub_dt else ""
            results.append({
                "titre": title,
                "url": link,
                "extrait": "",
                "source": "Google News",
                "date": date_str,
            })
        return results
    except Exception as e:
        logger.warning(f"[{nom}] Google News RSS: {e}")
        return []


# ── Combinaison des sources ───────────────────────────────────────────────────

def _fetch_news_sync(ticker: TickerState) -> TickerState:
    vus = set()
    news = []

    # Source 1 : yfinance (ticker-specific, très fiable)
    for n in _fetch_yfinance_news(ticker.ticker):
        if n["url"] not in vus:
            vus.add(n["url"])
            news.append(n)

    # Source 2 : DuckDuckGo (remplace Tavily, gratuit, sans limite)
    for n in _fetch_ddg_news(ticker):
        if n["url"] not in vus:
            vus.add(n["url"])
            news.append(n)

    # Source 3 : Google News RSS si toujours insuffisant
    if len(news) < 2:
        logger.info(f"[{ticker.ticker}] Fallback Google News RSS")
        for n in _fetch_google_news_rss(ticker.nom):
            if n["url"] not in vus:
                vus.add(n["url"])
                news.append(n)

    ticker.news = news[:NEWS_MAX_RESULTS + 3]
    return ticker


async def fetch_news_ticker(ticker: TickerState) -> TickerState:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: _fetch_news_sync(ticker))


async def fetch_news_selection(tickers: list[TickerState]) -> list[TickerState]:
    tasks = [fetch_news_ticker(t) for t in tickers]
    return await asyncio.gather(*tasks)
