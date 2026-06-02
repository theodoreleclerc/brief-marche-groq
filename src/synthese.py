import logging
from groq import Groq
from src.state import BriefState, TickerState

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Tu es un analyste de marché senior qui rédige des briefs factuels pour un fonds d'investissement.

Règles absolues :
- Tu ne fais JAMAIS de recommandation d'achat ou de vente.
- Une news n'est un catalyseur valide QUE si elle mentionne EXPLICITEMENT le nom de la société ou son ticker. Une news sur un concurrent, un client, ou le secteur en général n'est PAS un catalyseur direct.
- Si les news disponibles ne mentionnent pas explicitement la société, tu écris : "Pas de catalyseur clair identifié."
- Tu ne spécules JAMAIS sur des causes non documentées.
- Tu vérifies la date des news : une news de plus de 3 jours n'explique pas un mouvement du jour.
- Tu cites uniquement le titre de la news entre parenthèses, sans inventer de lien causal forcé.
- Ton ton est factuel, concis, professionnel."""


def _formater_ticker(t: TickerState) -> str:
    signe = "+" if t.variation_pct >= 0 else ""
    news_texte = ""
    if t.news:
        news_texte = "\n  News récentes :\n" + "\n".join(
            f"  - [{n.get('date', 'date?')}] {n['titre']} | {n['extrait'][:300]}"
            for n in t.news[:5]
        )
    else:
        news_texte = "\n  News : aucune trouvée."
    return (
        f"{t.nom} ({t.ticker}): {t.prix:.2f} | {signe}{t.variation_pct:.2f}%"
        + news_texte
    )


def _construire_prompt(brief: BriefState) -> str:
    from datetime import date
    session_label = "ouverture de marché" if brief.session == "morning" else "mi-séance"
    date_str = brief.date.strftime("%d/%m/%Y")

    sections = [f"Brief marché — {date_str} — {session_label}\n"]
    sections.append(f"Date du jour : {date_str}\n")

    if brief.indices:
        sections.append("=== INDICES ===")
        for t in brief.indices:
            if t.est_valide:
                signe = "+" if t.variation_pct >= 0 else ""
                sections.append(f"{t.nom}: {signe}{t.variation_pct:.2f}%")

    if brief.top_hausse:
        sections.append("\n=== TOP HAUSSES ===")
        for t in brief.top_hausse:
            sections.append(_formater_ticker(t))

    if brief.top_baisse:
        sections.append("\n=== TOP BAISSES ===")
        for t in brief.top_baisse:
            sections.append(_formater_ticker(t))

    if brief.positions_alertes:
        sections.append("\n=== ALERTES POSITIONS CLIENTS ===")
        for t in brief.positions_alertes:
            sections.append(_formater_ticker(t))

    sections.append(
        "\nRédige un brief structuré en 3 parties :\n"
        "1. Contexte général (2-3 phrases sur les indices)\n"
        "2. Mouvements notables (une ligne par valeur avec le catalyseur EXPLICITEMENT lié à cette société, ou 'Pas de catalyseur clair identifié')\n"
        "3. Points d'attention positions (uniquement si alertes)\n"
        "\nLongueur cible : 250-400 mots. Sois honnête : mieux vaut 'Pas de catalyseur' que forcer un lien inexact."
    )

    return "\n".join(sections)


def rediger_synthese(brief: BriefState, client: Groq) -> str:
    prompt = _construire_prompt(brief)
    logger.debug(f"Prompt envoyé à Groq ({len(prompt)} chars)")

    try:
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=1000,
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Erreur Groq: {e}")
        return f"[Erreur de synthèse: {e}]"
