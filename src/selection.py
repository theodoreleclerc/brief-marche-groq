from src.state import TickerState, BriefState

TOP_N = 5               # top movers par direction par zone géographique
SEUIL_ALERTE_DEFAULT = 2.0


def selectionner_movers(
    tickers: list[TickerState],
    positions: dict[str, dict],
    top_n: int = TOP_N,
) -> tuple[list[TickerState], list[TickerState], list[TickerState]]:
    valides = [t for t in tickers if t.est_valide]

    for t in valides:
        if t.ticker in positions:
            t.est_position_client = True

    # Séparation hausse / baisse puis tri par score d'intérêt (variation × volume)
    hausse = sorted(
        [t for t in valides if t.variation_pct > 0],
        key=lambda t: t.score_interet,
        reverse=True,
    )
    baisse = sorted(
        [t for t in valides if t.variation_pct < 0],
        key=lambda t: t.score_interet,
        reverse=True,
    )

    top_hausse = hausse[:top_n]
    top_baisse = baisse[:top_n]

    # Alertes positions : dépassement du seuil (indépendant du top_n)
    alertes = []
    for t in valides:
        if t.est_position_client:
            seuil = positions[t.ticker].get("seuil_alerte_pct", SEUIL_ALERTE_DEFAULT)
            if abs(t.variation_pct) >= seuil:
                alertes.append(t)

    return top_hausse, top_baisse, alertes


def deduire_selection(brief: BriefState) -> list[TickerState]:
    """Retourne la liste unique de tickers pour lesquels fetcher les news."""
    vus = set()
    selection = []
    toutes = (
        brief.top_hausse_eu + brief.top_baisse_eu
        + brief.top_hausse_us + brief.top_baisse_us
        + brief.positions_alertes
    )
    for t in toutes:
        if t.ticker not in vus:
            vus.add(t.ticker)
            selection.append(t)
    return selection
