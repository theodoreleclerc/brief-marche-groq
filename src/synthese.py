import logging
import os
from google import genai
from src.state import BriefState, TickerState

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Tu es un analyste de marché senior qui rédige des briefs détaillés pour un fonds d'investissement.

Règles absolues :
- Tu ne fais JAMAIS de recommandation d'achat ou de vente.
- CHAQUE action doit avoir une explication : utilise la news directe si disponible. Si aucune news directe, explique par le contexte sectoriel, macro ou technique en le précisant clairement ("mouvement sectoriel", "dans le sillage de X", "contexte macro défavorable").
- Tu cites les sources avec des liens markdown inline : [titre de la news](url) — directement après le paragraphe concerné.
- Tu ne spécules jamais sans appui : news, contexte sectoriel ou macro documenté seulement.
- La section macro doit être COMPLÈTE et DÉVELOPPÉE : chaque sous-section listée doit être traitée avec les données chiffrées disponibles et leur implication.
- Ton ton est factuel, précis, professionnel. Pas d'intro, pas d'outro."""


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
        "\n\nRédige un brief structuré en 4 parties :\n\n"
        "## 1. Contexte général\n"
        "2-3 phrases sur les indices et le sentiment général.\n\n"
        "## 2. Mouvements notables\n"
        "Pour CHAQUE valeur des top hausses ET top baisses :\n"
        "- **Nom (ticker) : +X% ou -X%** — Explication en 2-3 phrases. Si news directe disponible, cite-la avec [titre](url). "
        "Si aucune news directe, explique par le contexte ('dans le sillage du secteur tech', 'pression macro sur les valeurs de croissance', etc.).\n\n"
        "## 3. Points d'attention positions ⭐\n"
        "Uniquement si alertes. Même format que section 2, mais souligne l'impact sur le portefeuille.\n\n"
        "## 4. Analyse Macro\n"
        "Développe chacune de ces sous-sections avec les données chiffrées disponibles et leur implication marché :\n"
        "- **Banques centrales** : biais actuel Fed/BCE/BoJ, dernière décision, prochaine réunion\n"
        "- **Taux souverains** : niveaux US 10Y/30Y/3M, variation du jour, pente de courbe, implications\n"
        "- **Inflation & croissance** : derniers chiffres CPI/PCE/PIB/PMI disponibles, surprise vs consensus\n"
        "- **Emploi** : dernières données NFP/chômage/jobless claims disponibles\n"
        "- **Devises & matières premières** : DXY, EUR/USD, USD/JPY, Brent, Or, Cuivre — mouvements et implications\n"
        "- **Stress de marché** : VIX, interprétation du niveau actuel\n"
        "- **Calendrier** : publications importantes des prochaines 24-48h\n"
        "- **Synthèse macro** : 3-5 lignes sur ce qui pilote les marchés et l'implication actions\n"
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
                max_output_tokens=12000,
            ),
        )
        return response.text.strip()
    except Exception as e:
        logger.error(f"Erreur Gemini: {e}")
        return f"[Erreur de synthèse: {e}]"
