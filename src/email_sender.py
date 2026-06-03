import re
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
            sujet TEXT,
            html_contenu TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    # Migration : ajoute les colonnes si elles n'existent pas encore
    for col, typ in [("sujet", "TEXT"), ("html_contenu", "TEXT")]:
        try:
            conn.execute(f"ALTER TABLE envois ADD COLUMN {col} {typ}")
        except sqlite3.OperationalError:
            pass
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


def get_dernier_brief(session: str) -> tuple[str, str] | None:
    """Retourne (sujet, html) du dernier brief envoyé pour cette session, ou None."""
    _init_db()
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute(
        "SELECT sujet, html_contenu FROM envois WHERE session=? AND html_contenu IS NOT NULL ORDER BY created_at DESC LIMIT 1",
        (session,),
    ).fetchone()
    conn.close()
    return (row[0], row[1]) if row else None


def _enregistrer_envoi(date_brief: date, session: str, destinataires: str, sujet: str = "", html: str = ""):
    _init_db()
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "INSERT INTO envois (date, session, envoye_a, sujet, html_contenu) VALUES (?,?,?,?,?)",
        (date_brief.isoformat(), session, destinataires, sujet, html),
    )
    conn.commit()
    conn.close()


def _markdown_vers_html(texte: str) -> str:
    """Convertit markdown → HTML : liens inline, titres, gras, séparateurs."""
    # Liens [texte](url)
    texte = re.sub(
        r'\[([^\]]+)\]\((https?://[^\)]+)\)',
        r'<a href="\2" style="color:#1e3a5f;font-weight:bold">\1</a>',
        texte,
    )
    # Titres ### et ##
    texte = re.sub(r'^### (.+)$', r'<h3 style="color:#1e3a5f;margin-top:20px;margin-bottom:6px">\1</h3>', texte, flags=re.MULTILINE)
    texte = re.sub(r'^## (.+)$',  r'<h2 style="color:#1e3a5f;margin-top:24px">\1</h2>', texte, flags=re.MULTILINE)
    # Séparateurs ---
    texte = re.sub(r'^\s*---+\s*$', '<hr style="border:none;border-top:1px solid #e0e0e0;margin:14px 0">', texte, flags=re.MULTILINE)
    # Gras **texte**
    texte = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', texte)
    # Sauts de ligne
    texte = texte.replace("\n", "<br>")
    return texte


def _construire_html(brief: BriefState) -> str:
    session_label = "Matin" if brief.session == "morning" else "Après-midi"
    date_str = brief.date.strftime("%d/%m/%Y")

    def _lignes_indices(tickers):
        rows = ""
        for t in tickers:
            if t.est_valide:
                couleur = "#16a34a" if t.variation_pct >= 0 else "#dc2626"
                signe = "+" if t.variation_pct >= 0 else ""
                rows += (
                    f"<tr><td>{t.nom}</td>"
                    f"<td style='color:{couleur};font-weight:bold'>{signe}{t.variation_pct:.2f}%</td></tr>"
                )
        return rows

    def bloc_tickers(tickers):
        rows = ""
        for t in tickers:
            if not t.est_valide:
                continue
            couleur = "#16a34a" if t.variation_pct >= 0 else "#dc2626"
            signe = "+" if t.variation_pct >= 0 else ""
            badge = " ⭐" if t.est_position_client else ""
            vol_ratio = t.volume_ratio
            if vol_ratio >= 2.0:
                vol_cell = f"<td style='color:#d97706;font-weight:bold'>{vol_ratio:.1f}x ⚡</td>"
            elif vol_ratio >= 1.2:
                vol_cell = f"<td style='color:#6b7280'>{vol_ratio:.1f}x</td>"
            else:
                vol_cell = "<td style='color:#d1d5db'>—</td>"
            rows += (
                f"<tr>"
                f"<td><b>{t.nom}</b>{badge} ({t.ticker})</td>"
                f"<td>{t.prix:.2f}</td>"
                f"<td style='color:{couleur};font-weight:bold'>{signe}{t.variation_pct:.2f}%</td>"
                f"{vol_cell}"
                f"</tr>"
            )
        return rows

    _entete_movers = (
        "<tr style='font-size:11px;color:#9ca3af;border-bottom:1px solid #e5e7eb'>"
        "<td>Valeur</td><td>Prix</td><td>Var.</td><td>Vol</td>"
        "</tr>"
    )

    def _section_geo(titre, couleur_header, indices, top_hausse, top_baisse, contexte):
        return f"""
<div style="border:1px solid #e0e0e0;border-radius:6px;padding:16px;margin-bottom:20px">
  <h2 style="color:{couleur_header};margin-top:0;border-bottom:2px solid {couleur_header};padding-bottom:6px">{titre}</h2>
  <p style="font-size:12px;color:#666;margin-top:0">{contexte}</p>
  <h4 style="margin-bottom:4px;color:#333">Indices</h4>
  <table border="0" cellpadding="4" style="border-collapse:collapse;margin-bottom:12px">
    {_lignes_indices(indices)}
  </table>
  <div style="display:flex;gap:20px;flex-wrap:wrap">
    <div>
      <h4 style="margin-bottom:4px;color:#16a34a">▲ Top Hausses</h4>
      <table border="0" cellpadding="4" style="border-collapse:collapse;font-size:13px">
        {_entete_movers}{bloc_tickers(top_hausse)}
      </table>
    </div>
    <div>
      <h4 style="margin-bottom:4px;color:#dc2626">▼ Top Baisses</h4>
      <table border="0" cellpadding="4" style="border-collapse:collapse;font-size:13px">
        {_entete_movers}{bloc_tickers(top_baisse)}
      </table>
    </div>
  </div>
</div>"""

    from src.synthese import _CONTEXTES
    ctx = _CONTEXTES.get(brief.session, _CONTEXTES["morning"])

    section_eu = _section_geo(
        titre="🇪🇺 Marché Européen",
        couleur_header="#1e3a5f",
        indices=brief.indices_eu,
        top_hausse=brief.top_hausse_eu,
        top_baisse=brief.top_baisse_eu,
        contexte=ctx["eu"],
    )

    section_us = _section_geo(
        titre="🇺🇸 Marché US",
        couleur_header="#7c3aed",
        indices=brief.indices_us,
        top_hausse=brief.top_hausse_us,
        top_baisse=brief.top_baisse_us,
        contexte=ctx["us"],
    )

    alertes_html = ""
    if brief.positions_alertes:
        alertes_html = (
            "<h3>⚠️ Alertes Positions</h3>"
            "<table border='0' cellpadding='4' style='border-collapse:collapse'>"
            + bloc_tickers(brief.positions_alertes)
            + "</table>"
        )

    # ── Section Macroéconomie ─────────────────────────────────────────────────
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
                f"<b style='font-size:13px'>{titre}</b>"
                f"<table border='0' cellpadding='4' style='border-collapse:collapse;margin-bottom:8px;font-size:13px'>"
                f"{rows}</table>"
            )

        macro_html = (
            "<hr><h3>Macroéconomie — Données temps réel</h3>"
            "<div style='display:flex;flex-wrap:wrap;gap:20px'>"
            f"<div>{_table_macro('Taux souverains US', 'taux')}</div>"
            f"<div>{_table_macro('Devises', 'devises')}</div>"
            f"<div>{_table_macro('Matières premières', 'matieres')}</div>"
            f"<div>{_table_macro('Stress', 'stress')}</div>"
            "</div>"
        )

    synthese_html = _markdown_vers_html(brief.synthese_texte)

    return f"""<!DOCTYPE html>
<html><body style="font-family:Arial,sans-serif;max-width:720px;margin:auto;line-height:1.6">
<h2 style="color:#1e3a5f">Brief Marché — {session_label} — {date_str}</h2>
<hr>
{section_eu}
{section_us}
{alertes_html}
{macro_html}
<hr>
<h3>Analyse</h3>
{synthese_html}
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
    session_label = "Matin" if brief.session == "morning" else "Après-midi"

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
        _enregistrer_envoi(brief.date, brief.session, destinataires_str, sujet=msg["Subject"], html=html)
        logger.info(f"Email envoyé à {destinataires_str}")
        return True
    except Exception as e:
        logger.error(f"Erreur SMTP: {e}")
        raise


def renvoyer_dernier_brief(session: str) -> bool:
    """Renvoie le dernier brief stocké sans régénérer le contenu."""
    dernier = get_dernier_brief(session)
    if not dernier:
        logger.error(f"Aucun brief stocké pour la session '{session}'.")
        return False

    sujet, html = dernier
    destinataires_str = os.environ["EMAIL_DESTINATAIRES"]
    destinataires = [e.strip() for e in destinataires_str.split(",")]

    msg = MIMEMultipart("alternative")
    msg["Subject"] = sujet
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = ", ".join(destinataires)
    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ["SMTP_PORT"])) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.sendmail(os.environ["SMTP_USER"], destinataires, msg.as_string())
        logger.info(f"Dernier brief renvoyé à {destinataires_str}")
        return True
    except Exception as e:
        logger.error(f"Erreur SMTP: {e}")
        raise
