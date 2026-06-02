#!/usr/bin/env python3
"""
Orchestrateur principal du brief marché quotidien.
Usage:
    python jobs/brief_quotidien.py morning [--dry-run] [--force]
    python jobs/brief_quotidien.py afternoon [--dry-run] [--force]
"""
import sys
import asyncio
import logging
import argparse
from datetime import date
from pathlib import Path
from dotenv import load_dotenv

# Ajoute la racine du projet au PYTHONPATH
sys.path.insert(0, str(Path(__file__).parent.parent))

load_dotenv(Path(__file__).parent.parent / ".env")

from tavily import TavilyClient

from src.state import BriefState
from src.univers import charger_univers, charger_positions
from src.donnees_marche import fetch_prix_univers
from src.donnees_news import fetch_news_selection
from src.selection import selectionner_movers, deduire_selection
from src.synthese import rediger_synthese
from src.email_sender import envoyer_brief, deja_envoye, renvoyer_dernier_brief
from src.calendrier import est_jour_bourse
from src.macro import fetch_macro

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("brief_quotidien")


async def run(session: str, dry_run: bool, force: bool):
    aujourd_hui = date.today()

    logger.info(f"=== Brief Marché — {aujourd_hui} — {session} ===")

    # Vérification jour ouvré
    if not est_jour_bourse(aujourd_hui):
        logger.info("Aujourd'hui n'est pas un jour de bourse — arrêt.")
        return

    # Déduplication
    if not dry_run and not force and deja_envoye(aujourd_hui, session):
        logger.info("Brief déjà envoyé aujourd'hui pour cette session — arrêt.")
        return

    brief = BriefState(date=aujourd_hui, session=session, dry_run=dry_run)

    # Clés API
    import os
    tavily_client = TavilyClient(api_key=os.environ["TAVILY_API_KEY"])

    # ── Étape 1 : Chargement univers ──────────────────────────────────────────
    logger.info("Chargement de l'univers...")
    univers = charger_univers()
    positions = charger_positions()

    tous_tickers = (
        univers.get("cac40", []) + univers.get("sp500_top20", [])
    )
    logger.info(f"  {len(tous_tickers)} actions + {len(univers.get('indices', []))} indices")

    # ── Étape 2 : Fetch prix en parallèle ────────────────────────────────────
    logger.info("Fetch prix indices...")
    indices_states = await fetch_prix_univers(tavily_client, univers.get("indices", []))
    brief.indices = indices_states

    for idx in indices_states:
        if idx.est_valide:
            signe = "+" if idx.variation_pct >= 0 else ""
            logger.info(f"  {idx.nom}: {signe}{idx.variation_pct:.2f}%")
        else:
            logger.warning(f"  {idx.nom}: données manquantes")

    logger.info(f"Fetch prix univers ({len(tous_tickers)} tickers)...")
    tous_states = await fetch_prix_univers(tavily_client, tous_tickers)

    valides = [t for t in tous_states if t.est_valide]
    logger.info(f"  {len(valides)}/{len(tous_tickers)} tickers avec données valides")

    # ── Étape 3 : Sélection movers ────────────────────────────────────────────
    logger.info("Sélection des top movers...")
    top_hausse, top_baisse, alertes = selectionner_movers(tous_states, positions)
    brief.top_hausse = top_hausse
    brief.top_baisse = top_baisse
    brief.positions_alertes = alertes

    logger.info(f"  Top hausses : {[t.ticker for t in top_hausse]}")
    logger.info(f"  Top baisses : {[t.ticker for t in top_baisse]}")
    if alertes:
        logger.info(f"  Alertes positions : {[t.ticker for t in alertes]}")

    # ── Étape 4 : Fetch news ciblé ────────────────────────────────────────────
    selection_news = deduire_selection(brief)
    logger.info(f"Fetch news ({len(selection_news)} valeurs)...")
    selection_avec_news = await fetch_news_selection(tavily_client, selection_news)

    # Réinjecter les news dans top_hausse / top_baisse / alertes
    news_map = {t.ticker: t.news for t in selection_avec_news}
    for liste in [brief.top_hausse, brief.top_baisse, brief.positions_alertes]:
        for t in liste:
            if t.ticker in news_map:
                t.news = news_map[t.ticker]
                logger.info(f"  {t.ticker}: {len(t.news)} news")

    # ── Étape 4.5 : Macro ────────────────────────────────────────────────────
    logger.info("Fetch données macro...")
    brief.macro = await fetch_macro(tavily_client)

    # ── Étape 5 : Synthèse Gemini ─────────────────────────────────────────────
    logger.info("Rédaction de la synthèse (Gemini)...")
    texte = rediger_synthese(brief)
    brief.synthese_texte = texte

    logger.info("\n" + "─" * 60)
    logger.info("SYNTHÈSE GÉNÉRÉE :")
    logger.info("─" * 60)
    print(texte)
    logger.info("─" * 60 + "\n")

    # ── Étape 6 : Email ───────────────────────────────────────────────────────
    if dry_run:
        logger.info("MODE DRY-RUN — email non envoyé.")
    else:
        logger.info("Envoi de l'email...")
        envoyer_brief(brief, force=force)
        logger.info("Email envoyé.")

    logger.info("=== Brief terminé ===")


def main():
    parser = argparse.ArgumentParser(description="Brief marché quotidien")
    parser.add_argument("session", choices=["morning", "afternoon"])
    parser.add_argument("--dry-run", action="store_true", help="Pas d'envoi email")
    parser.add_argument("--force", action="store_true", help="Ignore la déduplication")
    parser.add_argument("--resend", action="store_true", help="Renvoie le dernier brief sans régénérer")
    args = parser.parse_args()

    if args.resend:
        renvoyer_dernier_brief(args.session)
    else:
        asyncio.run(run(args.session, args.dry_run, args.force))


if __name__ == "__main__":
    main()
