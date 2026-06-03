"""
Fetch des prix via yfinance.download() — méthode batch officielle.

Utilise les données OHLCV sur 5 jours (close-to-close) contrairement à
fast_info.last_price qui retournait des prix pré/post-marché erronés pour
les stocks européens. Une seule requête par batch, variation correcte.
"""
import math
import asyncio
import logging
import pandas as pd
import yfinance as yf
from src.state import TickerState

logger = logging.getLogger(__name__)


def _valide(val) -> bool:
    try:
        f = float(val)
        return val is not None and not math.isnan(f) and f > 0
    except (TypeError, ValueError):
        return False


def _fetch_batch_sync(tickers: list[TickerState]) -> list[TickerState]:
    symbols = [t.ticker for t in tickers]

    try:
        raw = yf.download(
            tickers=symbols,
            period="5d",
            interval="1d",
            auto_adjust=True,
            progress=False,
        )
    except Exception as e:
        logger.error(f"yfinance download error: {e}")
        return [TickerState(ticker=t.ticker, nom=t.nom, erreur=str(e)) for t in tickers]

    results = []
    for t in tickers:
        state = TickerState(ticker=t.ticker, nom=t.nom)
        try:
            # yf.download retourne des colonnes MultiIndex quand plusieurs tickers
            # et des colonnes plates quand un seul
            if len(symbols) == 1:
                closes  = raw["Close"].dropna()
                volumes = raw["Volume"].dropna() if "Volume" in raw.columns else pd.Series(dtype=float)
            else:
                closes  = raw["Close"][t.ticker].dropna()
                volumes = raw["Volume"][t.ticker].dropna() if "Volume" in raw.columns else pd.Series(dtype=float)

            if len(closes) < 2:
                state.erreur = "historique_insuffisant"
                logger.warning(f"[{t.ticker}] seulement {len(closes)} jour(s) disponible(s)")
                results.append(state)
                continue

            current = float(closes.iloc[-1])
            prev    = float(closes.iloc[-2])

            if not _valide(current) or not _valide(prev):
                state.erreur = "données_invalides"
                logger.warning(f"[{t.ticker}] close invalide — current={current}, prev={prev}")
                results.append(state)
                continue

            state.prix         = round(current, 2)
            state.variation_pct = round((current / prev - 1) * 100, 2)

            if len(volumes) > 0:
                vol = volumes.iloc[-1]
                avg = volumes.mean()
                if _valide(vol):
                    state.volume = str(int(vol))
                if _valide(avg):
                    state.avg_volume = int(avg)

        except Exception as e:
            state.erreur = str(e)
            logger.warning(f"[{t.ticker}] extraction error: {e}")

        results.append(state)

    valides = sum(1 for r in results if r.est_valide)
    logger.debug(f"yfinance batch: {valides}/{len(tickers)} valides")
    return results


async def fetch_prix_univers(tickers: list[TickerState]) -> list[TickerState]:
    if not tickers:
        return []
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _fetch_batch_sync, tickers)
