import asyncio
import logging
import math
import yfinance as yf
from src.state import TickerState

logger = logging.getLogger(__name__)


def _valide(val) -> bool:
    try:
        return val is not None and not math.isnan(float(val)) and float(val) > 0
    except (TypeError, ValueError):
        return False


def _fetch_sync(t: TickerState) -> TickerState:
    state = TickerState(ticker=t.ticker, nom=t.nom)
    try:
        info = yf.Ticker(t.ticker).fast_info
        prix = info.last_price
        prev_close = info.previous_close

        if _valide(prix):
            state.prix = round(float(prix), 2)
        if _valide(prix) and _valide(prev_close):
            state.variation_pct = round((float(prix) / float(prev_close) - 1) * 100, 2)

        if not state.est_valide:
            logger.warning(f"[{t.ticker}] Données incomplètes — prix={prix}, prev_close={prev_close}")
            state.erreur = "données_incomplètes"
    except Exception as e:
        logger.error(f"[{t.ticker}] Erreur yfinance: {e}")
        state.erreur = str(e)
    return state


async def fetch_prix_ticker(client, ticker: TickerState) -> TickerState:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: _fetch_sync(ticker))


async def fetch_prix_univers(client, tickers: list[TickerState]) -> list[TickerState]:
    tasks = [fetch_prix_ticker(client, t) for t in tickers]
    return await asyncio.gather(*tasks)
