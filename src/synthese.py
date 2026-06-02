import logging
import os
from google import genai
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


def _formater_macro(macro) -> str:
    if not macro:
        return ""
    lignes = ["\n=== MACROÉCONOMIE ==="]

    par_groupe = {}
    for ind in macro.indicateurs:
        par_groupe.setdefault(ind.groupe, []).append(ind)

    labels = {
        "taux": "Taux souverains",
        "stress": "Stress de marché",
        "devises": "Devises",
        "matieres": "Matières premières",
    }
    for groupe, label in labels.items():
        inds = par_groupe.get(groupe, [])
        lignes.append(f"\n{label}:")
        for ind in inds:
            if ind.est_valide:
                var = f" ({'+' if ind.variation_pct >= 0 else ''}{ind.variation_pct:.2f}%)" if ind.variation_pct is not None else ""
                lignes.append(f"  {ind.nom}: {ind.valeur:.4g}{' ' + ind.unite if ind.unite else ''}{var}")
            else:
                lignes.append(f"  {ind.nom}: indisponible")

    if macro.narratif_bc:
        lignes.append(f"\nBanques centrales (sources web):\n{macro.narratif_bc[:600]}")
    if macro.narratif_eco:
        lignes.append(f"\nDonnées macro récentes (sources web):\n{macro.narratif_eco[:600]}")
    if macro.calendrier:
        lignes.append(f"\nCalendrier économique:\n{macro.calendrier[:400]}")

    return "\n".join(lignes)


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

    sections.append(_formater_macro(brief.macro))

    sections.append(
        "\nRédige un brief structuré en 4 parties :\n"
        "1. Contexte général (2-3 phrases sur les indices)\n"
        "2. Mouvements notables — pour CHAQUE valeur listée :\n"
        "   - Cite le mouvement (+X%)\n"
        "   - Explique en 2-3 phrases le catalyseur s'il est documenté dans les news, ou écris 'Pas de catalyseur clair identifié'\n"
        "   - Cite le titre de la news entre parenthèses si pertinent\n"
        "3. Points d'attention positions (uniquement si alertes, même format détaillé)\n"
        "4. Synthèse macro (3-5 lignes) : ce qui bouge dans les taux/devises/matières premières, pourquoi, et l'implication pour les marchés actions\n"
        "\nLongueur cible : 500-700 mots. Sois honnête : mieux vaut 'Pas de catalyseur' que forcer un lien inexact."
    )

    return "\n".join(sections)


def rediger_synthese(brief: BriefState, client=None) -> str:
    prompt = _construire_prompt(brief)
    logger.debug(f"Prompt envoyé à Gemini ({len(prompt)} chars)")

    try:
        gemini = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        response = gemini.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=genai.types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.2,
                max_output_tokens=2500,
            ),
        )
        return response.text.strip()
    except Exception as e:
        logger.error(f"Erreur Gemini: {e}")
        return f"[Erreur de synthèse: {e}]"
