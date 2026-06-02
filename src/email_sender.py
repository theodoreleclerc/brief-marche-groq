import sqlite3
import smtplib
import logging
import os
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import date
from pathlib import Path
from src.state import BriefState

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent.parent / "data" / "etat.sqlite"


def _init_db():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS envois (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            session TEXT NOT NULL,
            envoye_a TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    conn.commit()
    conn.close()


def deja_envoye(date_brief: date, session: str) -> bool:
    _init_db()
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute(
        "SELECT 1 FROM envois WHERE date=? AND session=?",
        (date_brief.isoformat(), session),
    ).fetchone()
    conn.close()
    return row is not None


def _enregistrer_envoi(date_brief: date, session: str, destinataires: str):
    _init_db()
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "INSERT INTO envois (date, session, envoye_a) VALUES (?,?,?)",
        (date_brief.isoformat(), session, destinataires),
    )
    conn.commit()
    conn.close()


def _construire_html(brief: BriefState) -> str:
    session_label = "Ouverture" if brief.session == "morning" else "Mi-séance"
    date_str = brief.date.strftime("%d/%m/%Y")

    lignes_indices = ""
    for t in brief.indices:
        if t.est_valide:
            couleur = "#16a34a" if t.variation_pct >= 0 else "#dc2626"
            signe = "+" if t.variation_pct >= 0 else ""
            lignes_indices += (
                f"<tr><td>{t.nom}</td>"
                f"<td style='color:{couleur};font-weight:bold'>{signe}{t.variation_pct:.2f}%</td></tr>"
            )

    def bloc_tickers(tickers):
        rows = ""
        for t in tickers:
            if not t.est_valide:
                continue
            couleur = "#16a34a" if t.variation_pct >= 0 else "#dc2626"
            signe = "+" if t.variation_pct >= 0 else ""
            badge = " ⭐" if t.est_position_client else ""
            rows += (
                f"<tr><td><b>{t.nom}</b>{badge} ({t.ticker})</td>"
                f"<td>{t.prix:.2f}</td>"
                f"<td style='color:{couleur}'>{signe}{t.variation_pct:.2f}%</td></tr>"
            )
        return rows

    def bloc_sources(tickers):
        toutes = [t for t in tickers if t.est_valide and t.news]
        if not toutes:
            return ""
        html = ""
        for t in toutes:
            signe = "+" if t.variation_pct >= 0 else ""
            couleur = "#16a34a" if t.variation_pct >= 0 else "#dc2626"
            liens = ""
            for n in t.news:
                url = n.get("url", "")
                titre = n.get("titre", "")
                date = n.get("date", "")
                date_str = f" <span style='color:#888'>({date})</span>" if date else ""
                if url:
                    liens += f"<li><a href='{url}' style='color:#1e3a5f'>{titre}</a>{date_str}</li>"
                else:
                    liens += f"<li>{titre}{date_str}</li>"
            html += (
                f"<div style='margin-bottom:10px'>"
                f"<b>{t.nom}</b> <span style='color:{couleur}'>{signe}{t.variation_pct:.2f}%</span>"
                f"<ul style='margin:4px 0 0 0;padding-left:18px;font-size:13px'>{liens}</ul>"
                f"</div>"
            )
        return html

    synthese_html = brief.synthese_texte.replace("\n", "<br>")

    toutes_valeurs = brief.top_hausse + brief.top_baisse + brief.positions_alertes
    sources_html = bloc_sources(toutes_valeurs)

    # ── Section Macroéconomie ──────────────────────────────────────────────────
    macro_html = ""
    if brief.macro:
        def _lignes_groupe(groupe):
            rows = ""
            for ind in brief.macro.indicateurs:
                if ind.groupe != groupe:
                    continue
                if ind.est_valide:
                    couleur = "#16a34a" if (ind.variation_pct or 0) >= 0 else "#dc2626"
                    signe = "+" if (ind.variation_pct or 0) >= 0 else ""
                    var = f"<span style='color:{couleur}'>{signe}{ind.variation_pct:.2f}%</span>" if ind.variation_pct is not None else ""
                    unite = f" {ind.unite}" if ind.unite else ""
                    rows += f"<tr><td>{ind.nom}</td><td><b>{ind.valeur:.4g}{unite}</b></td><td>{var}</td></tr>"
                else:
                    rows += f"<tr><td>{ind.nom}</td><td colspan='2' style='color:#888'>indisponible</td></tr>"
            return rows

        def _table_macro(titre, groupe):
            rows = _lignes_groupe(groupe)
            if not rows:
                return ""
            return (
                f"<b>{titre}</b>"
                f"<table border='0' cellpadding='4' style='border-collapse:collapse;margin-bottom:8px'>"
                f"{rows}</table>"
            )

        macro_html = (
            "<hr><h3>Macroéconomie</h3>"
            "<div style='display:flex;flex-wrap:wrap;gap:20px'>"
            f"<div>{_table_macro('Taux souverains US', 'taux')}</div>"
            f"<div>{_table_macro('Devises', 'devises')}</div>"
            f"<div>{_table_macro('Matières premières', 'matieres')}</div>"
            f"<div>{_table_macro('Stress', 'stress')}</div>"
            "</div>"
        )

    return f"""<!DOCTYPE html>
<html><body style="font-family:Arial,sans-serif;max-width:700px;margin:auto">
<h2 style="color:#1e3a5f">Brief Marché — {session_label} — {date_str}</h2>
<hr>
<h3>Indices</h3>
<table border="0" cellpadding="4" style="border-collapse:collapse">
{lignes_indices}
</table>
<h3>Top Hausses</h3>
<table border="0" cellpadding="4" style="border-collapse:collapse">
{bloc_tickers(brief.top_hausse)}
</table>
<h3>Top Baisses</h3>
<table border="0" cellpadding="4" style="border-collapse:collapse">
{bloc_tickers(brief.top_baisse)}
</table>
{"<h3>⚠️ Alertes Positions</h3><table>" + bloc_tickers(brief.positions_alertes) + "</table>" if brief.positions_alertes else ""}
{macro_html}
<hr>
<h3>Synthèse</h3>
<p>{synthese_html}</p>
{f'<hr><h3>Sources</h3>{sources_html}' if sources_html else ''}
<hr>
<p style="font-size:11px;color:#888">Ce brief est fourni à titre informatif uniquement. Il ne constitue pas un conseil en investissement.</p>
</body></html>"""


def envoyer_brief(brief: BriefState, force: bool = False) -> bool:
    destinataires_str = os.environ["EMAIL_DESTINATAIRES"]
    destinataires = [e.strip() for e in destinataires_str.split(",")]

    if not force and deja_envoye(brief.date, brief.session):
        logger.info(f"Brief {brief.session} du {brief.date} déjà envoyé — skip")
        return False

    html = _construire_html(brief)
    session_label = "Ouverture" if brief.session == "morning" else "Mi-séance"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"Brief Marché — {session_label} — {brief.date.strftime('%d/%m/%Y')}"
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = ", ".join(destinataires)
    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ["SMTP_PORT"])) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.sendmail(os.environ["SMTP_USER"], destinataires, msg.as_string())
        _enregistrer_envoi(brief.date, brief.session, destinataires_str)
        logger.info(f"Email envoyé à {destinataires_str}")
        return True
    except Exception as e:
        logger.error(f"Erreur SMTP: {e}")
        raise
