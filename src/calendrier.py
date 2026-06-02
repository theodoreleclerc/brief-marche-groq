import exchange_calendars as xcals
from datetime import date, datetime
import pytz
import logging

logger = logging.getLogger(__name__)

TZ_PARIS = pytz.timezone("Europe/Paris")
XPAR = xcals.get_calendar("XPAR")
XNYS = xcals.get_calendar("XNYS")


def est_jour_bourse(d: date | None = None) -> bool:
    if d is None:
        d = date.today()
    d_str = d.isoformat()
    ouvert_paris = XPAR.is_session(d_str)
    ouvert_ny = XNYS.is_session(d_str)
    return ouvert_paris or ouvert_ny


def est_session_morning() -> bool:
    """True si on est avant 12h heure Paris."""
    now = datetime.now(TZ_PARIS)
    return now.hour < 12


def prochain_jour_bourse(depuis: date | None = None) -> date:
    if depuis is None:
        depuis = date.today()
    d = depuis
    while not est_jour_bourse(d):
        from datetime import timedelta
        d = d + timedelta(days=1)
    return d
