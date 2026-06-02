import asyncio
import logging
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import yfinance as yf
from src.state import TickerState

logger = logging.getLogger(__name__)

NEWS_MAX_AGE_DAYS = 7
NEWS_MAX_RESULTS = 5


def _fetch_yfinance_news(ticker: str) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=NEWS_MAX_AGE_DAYS)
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
        logger.warning(f"yfinance news error for {ticker}: {e}")
    return results


def _fetch_google_news_rss(nom: str) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=NEWS_MAX_AGE_DAYS)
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
        logger.warning(f"Google News RSS error for {nom}: {e}")
        return []


def _fetch_news_sync(ticker: TickerState) -> TickerState:
    news = _fetch_yfinance_news(ticker.ticker)
    if not news:
        logger.info(f"[{ticker.ticker}] Pas de news yfinance — fallback Google News RSS")
        news = _fetch_google_news_rss(ticker.nom)
    ticker.news = news
    return ticker


async def fetch_news_ticker(client, ticker: TickerState) -> TickerState:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: _fetch_news_sync(ticker))


async def fetch_news_selection(client, tickers: list[TickerState]) -> list[TickerState]:
    tasks = [fetch_news_ticker(client, t) for t in tickers]
    return await asyncio.gather(*tasks)
