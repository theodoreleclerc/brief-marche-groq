from dataclasses import dataclass, field
from typing import Optional, TYPE_CHECKING
from datetime import date

if TYPE_CHECKING:
    from src.macro import MacroData


@dataclass
class TickerState:
    ticker: str
    nom: str
    prix: Optional[float] = None
    variation_pct: Optional[float] = None
    volume: Optional[str] = None
    news: list[dict] = field(default_factory=list)
    est_position_client: bool = False
    erreur: Optional[str] = None

    @property
    def est_valide(self) -> bool:
        return self.prix is not None and self.variation_pct is not None


@dataclass
class BriefState:
    date: date
    session: str  # "morning" ou "afternoon"
    # Marché européen
    indices_eu: list[TickerState] = field(default_factory=list)
    top_hausse_eu: list[TickerState] = field(default_factory=list)
    top_baisse_eu: list[TickerState] = field(default_factory=list)
    # Marché US
    indices_us: list[TickerState] = field(default_factory=list)
    top_hausse_us: list[TickerState] = field(default_factory=list)
    top_baisse_us: list[TickerState] = field(default_factory=list)
    # Commun
    positions_alertes: list[TickerState] = field(default_factory=list)
    macro: Optional[object] = None   # MacroData
    synthese_texte: str = ""
    dry_run: bool = False
