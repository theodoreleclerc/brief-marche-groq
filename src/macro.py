"""
Récupère les données macroéconomiques :
- Taux souverains, FX, matières premières, VIX via yfinance (même pattern que donnees_marche.py)
- Narratif banques centrales + calendrier économique via Tavily (même pattern que donnees_news.py)
"""
import asyncio
import logging
import math
from dataclasses import dataclass, field
from typing import Optional

import yfinance as yf
from tavily import TavilyClient

logger = logging.getLogger(__name__)

# ── Tickers yfinance ──────────────────────────────────────────────────────────

MACRO_TICKERS = [
    # Taux souverains US
    {"ticker": "^TNX",     "nom": "US 10Y",  "groupe": "taux",        "unite": "%"},
    {"ticker": "^TYX",     "nom": "US 30Y",  "groupe": "taux",        "unite": "%"},
    {"ticker": "^IRX",     "nom": "US 3M",   "groupe": "taux",        "unite": "%"},
    # Stress
    {"ticker": "^VIX",     "nom": "VIX",     "groupe": "stress",      "unite": ""},
    # Devises
    {"ticker": "EURUSD=X", "nom": "EUR/USD", "groupe": "devises",     "unite": ""},
    {"ticker": "USDJPY=X", "nom": "USD/JPY", "groupe": "devises",     "unite": ""},
    {"ticker": "DX-Y.NYB", "nom": "DXY",     "groupe": "devises",     "unite": ""},
    # Matières premières
    {"ticker": "BZ=F",     "nom": "Brent",   "groupe": "matieres",    "unite": "$/b"},
    {"ticker": "CL=F",     "nom": "WTI",     "groupe": "matieres",    "unite": "$/b"},
    {"ticker": "GC=F",     "nom": "Or",      "groupe": "matieres",    "unite": "$/oz"},
    {"ticker": "HG=F",     "nom": "Cuivre",  "groupe": "matieres",    "unite": "$/lb"},
]

# ── Dataclass ─────────────────────────────────────────────────────────────────

@dataclass
class IndicateurMacro:
    nom: str
    groupe: str
    unite: str
    valeur: Optional[float] = None
    variation_pct: Optional[float] = None
    erreur: Optional[str] = None

    @property
    def est_valide(self) -> bool:
        return self.valeur is not None


@dataclass
class MacroData:
    indicateurs: list[IndicateurMacro] = field(default_factory=list)
    narratif_bc: str = ""       # banques centrales
    narratif_eco: str = ""      # données macro récentes
    calendrier: str = ""        # prochaines publications


# ── Fetch yfinance ────────────────────────────────────────────────────────────

def _valide(val) -> bool:
    try:
        return val is not None and not math.isnan(float(val)) and float(val) > 0
    except (TypeError, ValueError):
        return False


def _fetch_indicateur(cfg: dict) -> IndicateurMacro:
    ind = IndicateurMacro(nom=cfg["nom"], groupe=cfg["groupe"], unite=cfg["unite"])
    try:
        info = yf.Ticker(cfg["ticker"]).fast_info
        prix = info.last_price
        prev = info.previous_close
        if _valide(prix):
            ind.valeur = round(float(prix), 4)
        if _valide(prix) and _valide(prev):
            ind.variation_pct = round((float(prix) / float(prev) - 1) * 100, 2)
    except Exception as e:
        ind.erreur = str(e)
        logger.warning(f"[macro/{cfg['nom']}] {e}")
    return ind


async def fetch_indicateurs(loop) -> list[IndicateurMacro]:
    tasks = [
        loop.run_in_executor(None, _fetch_indicateur, cfg)
        for cfg in MACRO_TICKERS
    ]
    return list(await asyncio.gather(*tasks))


# ── Fetch Tavily ──────────────────────────────────────────────────────────────

QUERIES_NARRATIF = {
    "narratif_bc":  "Fed BCE BoJ BoE banque centrale taux directeur décision hawkish dovish",
    "narratif_eco": "US CPI PCE inflation GDP PMI NFP emploi données macroéconomiques récentes",
    "calendrier":   "economic calendar next week CPI NFP Fed meeting inflation release schedule",
}


def _fetch_tavily(client: TavilyClient, query: str) -> str:
    try:
        r = client.search(
            query=query,
            max_results=4,
            search_depth="advanced",
            topic="news",
            days=3,
        )
        extraits = []
        for res in r.get("results", []):
            titre = res.get("title", "")
            contenu = res.get("content", "")[:300]
            date = res.get("published_date", "")[:10]
            if titre:
                extraits.append(f"[{date}] {titre} : {contenu}")
        return "\n".join(extraits)
    except Exception as e:
        logger.error(f"[macro/tavily] {e}")
        return ""


async def fetch_narratif(client: TavilyClient, loop) -> dict[str, str]:
    results = {}
    for cle, query in QUERIES_NARRATIF.items():
        results[cle] = await loop.run_in_executor(None, _fetch_tavily, client, query)
    return results


# ── Fonction principale ───────────────────────────────────────────────────────

async def fetch_macro(client: TavilyClient) -> MacroData:
    loop = asyncio.get_event_loop()
    indicateurs, narratif = await asyncio.gather(
        fetch_indicateurs(loop),
        fetch_narratif(client, loop),
    )
    macro = MacroData(
        indicateurs=indicateurs,
        narratif_bc=narratif.get("narratif_bc", ""),
        narratif_eco=narratif.get("narratif_eco", ""),
        calendrier=narratif.get("calendrier", ""),
    )
    valides = sum(1 for i in indicateurs if i.est_valide)
    logger.info(f"  Macro : {valides}/{len(indicateurs)} indicateurs valides")
    return macro
