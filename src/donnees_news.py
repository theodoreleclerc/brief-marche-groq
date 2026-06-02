import asyncio
import logging
from datetime import datetime, timezone, timedelta
import yfinance as yf
from src.state import TickerState

logger = logging.getLogger(__name__)

NEWS_MAX_AGE_DAYS = 7
NEWS_MAX_RESULTS = 5


def _fetch_news_sync(ticker: TickerState) -> TickerState:
    try:
        raw_news = yf.Ticker(ticker.ticker).news
        cutoff = datetime.now(timezone.utc) - timedelta(days=NEWS_MAX_AGE_DAYS)
        results = []
        for n in raw_news:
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
        ticker.news = results
    except Exception as e:
        logger.error(f"[{ticker.ticker}] Erreur fetch news: {e}")
        ticker.news = []
    return ticker


async def fetch_news_ticker(client, ticker: TickerState) -> TickerState:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: _fetch_news_sync(ticker))


async def fetch_news_selection(client, tickers: list[TickerState]) -> list[TickerState]:
    tasks = [fetch_news_ticker(client, t) for t in tickers]
    return await asyncio.gather(*tasks)
