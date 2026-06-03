"""
Fetch des prix via Financial Modeling Prep (FMP).

Un seul appel batch par zone géographique → données temps réel fiables,
price + changesPercentage + volume confirmé.
"""
import os
import math
import asyncio
import logging
import requests
from src.state import TickerState

logger = logging.getLogger(__name__)

FMP_BASE = "https://financialmodelingprep.com/api/v3"
BATCH_SIZE = 50  # limite conservative par appel FMP


def _valide(val) -> bool:
    try:
        return val is not None and not math.isnan(float(val))
    except (TypeError, ValueError):
        return False


def _fetch_fmp_batch_sync(tickers: list[TickerState], api_key: str) -> list[TickerState]:
    symbols = ",".join(t.ticker for t in tickers)
    nom_map = {t.ticker: t.nom for t in tickers}

    try:
        resp = requests.get(
            f"{FMP_BASE}/quote/{symbols}",
            params={"apikey": api_key},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.HTTPError as e:
        logger.error(f"FMP HTTP {e.response.status_code}: {e.response.text[:200]}")
        return [TickerState(ticker=t.ticker, nom=t.nom, erreur=f"http_{e.response.status_code}") for t in tickers]
    except Exception as e:
        logger.error(f"FMP batch error: {e}")
        return [TickerState(ticker=t.ticker, nom=t.nom, erreur=str(e)) for t in tickers]

    if not isinstance(data, list):
        # FMP renvoie un dict en cas d'erreur ex: {"Error Message": "..."}
        msg = data.get("Error Message", str(data))[:200] if isinstance(data, dict) else str(data)[:200]
        logger.error(f"FMP réponse inattendue: {msg}")
        return [TickerState(ticker=t.ticker, nom=t.nom, erreur="fmp_error") for t in tickers]

    data_map = {item["symbol"]: item for item in data}

    results = []
    for t in tickers:
        state = TickerState(ticker=t.ticker, nom=t.nom)
        item = data_map.get(t.ticker)

        if not item:
            state.erreur = "ticker_non_trouvé"
            logger.warning(f"[{t.ticker}] Absent de la réponse FMP — vérifier le format du ticker")
            results.append(state)
            continue

        price = item.get("price")
        change_pct = item.get("changesPercentage")
        volume = item.get("volume")
        avg_volume = item.get("avgVolume")

        if _valide(price):
            state.prix = round(float(price), 2)
        if _valide(change_pct):
            state.variation_pct = round(float(change_pct), 2)
        if volume is not None:
            state.volume = str(int(volume))
        if avg_volume is not None and avg_volume > 0:
            state.avg_volume = int(avg_volume)

        if not state.est_valide:
            state.erreur = "données_incomplètes"
            logger.warning(
                f"[{t.ticker}] FMP données incomplètes — "
                f"price={price}, changesPercentage={change_pct}"
            )

        results.append(state)

    valides = sum(1 for r in results if r.est_valide)
    logger.debug(f"FMP batch: {valides}/{len(tickers)} valides ({symbols[:60]}...)")
    return results


async def fetch_prix_univers(tickers: list[TickerState]) -> list[TickerState]:
    """Fetch FMP en batch — 1 appel HTTP par tranche de BATCH_SIZE tickers."""
    if not tickers:
        return []

    api_key = os.environ["FMP_API_KEY"]
    loop = asyncio.get_event_loop()

    batches = [tickers[i:i + BATCH_SIZE] for i in range(0, len(tickers), BATCH_SIZE)]
    tasks = [
        loop.run_in_executor(None, _fetch_fmp_batch_sync, batch, api_key)
        for batch in batches
    ]
    batch_results = await asyncio.gather(*tasks)

    all_results = []
    for res in batch_results:
        all_results.extend(res)
    return all_results
