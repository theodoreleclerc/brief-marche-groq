"""
Récupère les données macroéconomiques :
- Taux souverains, FX, matières premières, VIX via yfinance
- Narratif banques centrales + calendrier économique via Google News RSS
"""
import asyncio
import logging
import math
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from typing import Optional

import yfinance as yf

logger = logging.getLogger(__name__)

# ── Tickers yfinance ──────────────────────────────────────────────────────────

MACRO_TICKERS = [
    # Taux souverains US
    {"ticker": "^TNX",     "nom": "US 10Y",  "groupe": "taux",     "unite": "%"},
    {"ticker": "^TYX",     "nom": "US 30Y",  "groupe": "taux",     "unite": "%"},
    {"ticker": "^IRX",     "nom": "US 3M",   "groupe": "taux",     "unite": "%"},
    # Stress
    {"ticker": "^VIX",     "nom": "VIX",     "groupe": "stress",   "unite": ""},
    # Devises
    {"ticker": "EURUSD=X", "nom": "EUR/USD", "groupe": "devises",  "unite": ""},
    {"ticker": "USDJPY=X", "nom": "USD/JPY", "groupe": "devises",  "unite": ""},
    {"ticker": "DX-Y.NYB", "nom": "DXY",     "groupe": "devises",  "unite": ""},
    # Matières premières
    {"ticker": "BZ=F",     "nom": "Brent",   "groupe": "matieres", "unite": "$/b"},
    {"ticker": "CL=F",     "nom": "WTI",     "groupe": "matieres", "unite": "$/b"},
    {"ticker": "GC=F",     "nom": "Or",      "groupe": "matieres", "unite": "$/oz"},
    {"ticker": "HG=F",     "nom": "Cuivre",  "groupe": "matieres", "unite": "$/lb"},
]

# ── Queries Google News RSS (remplace Tavily) ─────────────────────────────────

QUERIES_RSS = {
    "narratif_bc":  "Fed ECB BoJ central bank interest rate decision hawkish dovish",
    "narratif_eco": "US CPI PCE inflation GDP PMI NFP employment macroeconomic data",
    "calendrier":   "economic calendar Fed meeting CPI NFP inflation release schedule",
}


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
    narratif_bc: str = ""
    narratif_eco: str = ""
    calendrier: str = ""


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


# ── Fetch Google News RSS (remplace Tavily) ───────────────────────────────────

def _fetch_rss_macro(query: str) -> str:
    encoded = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded}&hl=en&gl=US&ceid=US:en"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            root = ET.fromstring(resp.read())
        extraits = []
        for item in root.findall("./channel/item")[:5]:
            title = item.findtext("title", "")
            pub = item.findtext("pubDate", "")
            date_str = ""
            try:
                date_str = parsedate_to_datetime(pub).strftime("%Y-%m-%d")
            except Exception:
                pass
            if title:
                extraits.append(f"[{date_str}] {title}")
        return "\n".join(extraits)
    except Exception as e:
        logger.error(f"[macro/rss] {e}")
        return ""


async def fetch_narratif(loop) -> dict[str, str]:
    results = {}
    for cle, query in QUERIES_RSS.items():
        results[cle] = await loop.run_in_executor(None, _fetch_rss_macro, query)
    return results


# ── Fonction principale ───────────────────────────────────────────────────────

async def fetch_macro() -> MacroData:
    loop = asyncio.get_event_loop()
    indicateurs, narratif = await asyncio.gather(
        fetch_indicateurs(loop),
        fetch_narratif(loop),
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
