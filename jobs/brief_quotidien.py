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

    if not est_jour_bourse(aujourd_hui):
        logger.info("Aujourd'hui n'est pas un jour de bourse — arrêt.")
        return

    if not dry_run and not force and deja_envoye(aujourd_hui, session):
        logger.info("Brief déjà envoyé aujourd'hui pour cette session — arrêt.")
        return

    brief = BriefState(date=aujourd_hui, session=session, dry_run=dry_run)

    import os
    tavily_client = TavilyClient(api_key=os.environ["TAVILY_API_KEY"])

    univers = charger_univers()
    positions = charger_positions()

    tickers_eu = univers.get("cac40", [])
    tickers_us = univers.get("sp500_top20", [])

    # ── Étape 1 : Fetch indices + univers EU et US en parallèle ──────────────
    logger.info(f"Fetch prix ({len(tickers_eu)} EU + {len(tickers_us)} US + indices)...")

    (
        indices_eu_states,
        indices_us_states,
        eu_states,
        us_states,
    ) = await asyncio.gather(
        fetch_prix_univers(tavily_client, univers.get("indices_eu", [])),
        fetch_prix_univers(tavily_client, univers.get("indices_us", [])),
        fetch_prix_univers(tavily_client, tickers_eu),
        fetch_prix_univers(tavily_client, tickers_us),
    )

    brief.indices_eu = indices_eu_states
    brief.indices_us = indices_us_states

    logger.info("Indices EU :")
    for idx in indices_eu_states:
        if idx.est_valide:
            signe = "+" if idx.variation_pct >= 0 else ""
            logger.info(f"  {idx.nom}: {signe}{idx.variation_pct:.2f}%")
        else:
            logger.warning(f"  {idx.nom}: données manquantes")

    logger.info("Indices US :")
    for idx in indices_us_states:
        if idx.est_valide:
            signe = "+" if idx.variation_pct >= 0 else ""
            logger.info(f"  {idx.nom}: {signe}{idx.variation_pct:.2f}%")
        else:
            logger.warning(f"  {idx.nom}: données manquantes")

    valides_eu = sum(1 for t in eu_states if t.est_valide)
    valides_us = sum(1 for t in us_states if t.est_valide)
    logger.info(f"  EU: {valides_eu}/{len(tickers_eu)} valides | US: {valides_us}/{len(tickers_us)} valides")

    # ── Étape 2 : Sélection movers EU et US ──────────────────────────────────
    logger.info("Sélection des top movers...")

    top_hausse_eu, top_baisse_eu, alertes_eu = selectionner_movers(eu_states, positions)
    top_hausse_us, top_baisse_us, alertes_us = selectionner_movers(us_states, positions)

    brief.top_hausse_eu = top_hausse_eu
    brief.top_baisse_eu = top_baisse_eu
    brief.top_hausse_us = top_hausse_us
    brief.top_baisse_us = top_baisse_us

    logger.info(f"  EU hausses: {[t.ticker for t in top_hausse_eu]}")
    logger.info(f"  EU baisses: {[t.ticker for t in top_baisse_eu]}")
    logger.info(f"  US hausses: {[t.ticker for t in top_hausse_us]}")
    logger.info(f"  US baisses: {[t.ticker for t in top_baisse_us]}")

    # Alertes positions (dédupliquées EU + US)
    vus = set()
    alertes = []
    for t in alertes_eu + alertes_us:
        if t.ticker not in vus:
            vus.add(t.ticker)
            alertes.append(t)
    brief.positions_alertes = alertes
    if alertes:
        logger.info(f"  Alertes positions: {[t.ticker for t in alertes]}")

    # ── Étape 3 : Fetch news ciblé ────────────────────────────────────────────
    selection_news = deduire_selection(brief)
    logger.info(f"Fetch news ({len(selection_news)} valeurs)...")
    selection_avec_news = await fetch_news_selection(tavily_client, selection_news)

    news_map = {t.ticker: t.news for t in selection_avec_news}
    toutes_listes = (
        brief.top_hausse_eu + brief.top_baisse_eu
        + brief.top_hausse_us + brief.top_baisse_us
        + brief.positions_alertes
    )
    for t in toutes_listes:
        if t.ticker in news_map:
            t.news = news_map[t.ticker]
            logger.info(f"  {t.ticker}: {len(t.news)} news")

    # ── Étape 4 : Macro ───────────────────────────────────────────────────────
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
