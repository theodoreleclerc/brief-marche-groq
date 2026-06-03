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
    avg_volume: Optional[int] = None
    news: list[dict] = field(default_factory=list)
    est_position_client: bool = False
    erreur: Optional[str] = None

    @property
    def est_valide(self) -> bool:
        return self.prix is not None and self.variation_pct is not None

    @property
    def volume_ratio(self) -> float:
        """Volume du jour / volume moyen. > 1 = activité anormale."""
        try:
            v = int(self.volume)
            if v > 0 and self.avg_volume and self.avg_volume > 0:
                return v / self.avg_volume
        except (TypeError, ValueError):
            pass
        return 1.0

    @property
    def score_interet(self) -> float:
        """
        Combine magnitude de la variation et confirmation par le volume.
        Une variation de 5% avec 2x le volume moyen est plus intéressante
        qu'une variation de 5% sur un volume anémique (potentiel artefact).
        """
        if not self.est_valide:
            return 0.0
        return abs(self.variation_pct) * min(max(self.volume_ratio, 0.1), 3.0)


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
